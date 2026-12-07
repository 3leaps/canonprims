// SPDX-License-Identifier: MIT OR Apache-2.0

//! Differential driver (docs/spec/jcs-rfc8785.md, "Conformance harness
//! protocol"): one hex-encoded input per stdin line, one result per stdout
//! line, default limits.
//!
//! An optional argument selects the operation, exactly as the Go driver
//! (`canon/internal/difftool`) does: `jcs` (default), `vector`,
//! `vector-canonical`, `sort-set`, `check-set`, `ndjson[:N]`,
//! `ndjson-set[:N]`. An unknown one exits 2.

use std::io::{self, BufRead, BufWriter, Write};
use std::num::NonZeroUsize;
use std::process::ExitCode;

use canonprims_json::canonprims_core::{Limits, Refusal};

type Operation = Box<dyn Fn(&[u8], &Limits) -> Result<Vec<u8>, Refusal>>;

/// `name` or `name:N` with N plain decimal digits, at least 1.
fn head_of(mode: &str, name: &str) -> Option<Option<NonZeroUsize>> {
    if mode == name {
        return Some(None);
    }
    let rest = mode.strip_prefix(name)?.strip_prefix(':')?;
    if rest.is_empty() || !rest.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    Some(Some(rest.parse::<NonZeroUsize>().ok()?))
}

fn operation(mode: &str) -> Option<Operation> {
    match mode {
        "" | "jcs" => return Some(Box::new(canonprims_json::canonicalize)),
        "vector" => {
            return Some(Box::new(|i, l| {
                canonprims_json::vector(i, l).map(|v| v.to_json())
            }))
        }
        "vector-canonical" => {
            return Some(Box::new(|i, l| {
                canonprims_json::Vector::from_canonical(i.to_vec(), l).map(|v| v.to_json())
            }))
        }
        "sort-set" => return Some(Box::new(canonprims_json::sort_canonical_set)),
        "check-set" => {
            return Some(Box::new(|i, l| {
                canonprims_json::check_canonical_set(i, l).map(|()| i.to_vec())
            }))
        }
        _ => {}
    }
    if let Some(head) = head_of(mode, "ndjson") {
        return Some(Box::new(move |i, l| {
            canonprims_json::canonicalize_ndjson(i, head, l)
        }));
    }
    if let Some(head) = head_of(mode, "ndjson-set") {
        return Some(Box::new(move |i, l| {
            let elements = canonprims_json::ndjson_elements(i, head, l)?;
            // As the command does: the lines were bounded when selected.
            let unbounded = Limits {
                max_bytes: usize::MAX,
                ..*l
            };
            canonprims_json::assemble_canonical_set(&elements, &unbounded)
        }));
    }
    None
}

fn unhex(line: &str) -> Option<Vec<u8>> {
    let bytes = line.as_bytes();
    if !bytes.len().is_multiple_of(2)
        || !bytes.iter().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
    {
        return None;
    }
    (0..bytes.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(line.get(i..i + 2)?, 16).ok())
        .collect()
}

fn main() -> ExitCode {
    let mode = std::env::args().nth(1).unwrap_or_default();
    let Some(op) = operation(&mode) else {
        eprintln!("canon-diff: unknown operation {mode:?}");
        return ExitCode::from(2);
    };
    let limits = Limits::default();
    let mut stdin = io::stdin().lock();
    let mut out = BufWriter::new(io::stdout().lock());
    let mut raw = Vec::new();
    loop {
        raw.clear();
        match stdin.read_until(b'\n', &mut raw) {
            Ok(0) => break,
            Ok(_) => {}
            Err(_) => return ExitCode::from(2),
        }
        // LF-terminated only: a CR is not hex and is refused, as in Go.
        if raw.last() == Some(&b'\n') {
            raw.pop();
        }
        let Ok(line) = std::str::from_utf8(&raw) else {
            eprintln!("canon-diff: line is not hex");
            return ExitCode::from(2);
        };
        let Some(input) = unhex(line) else {
            eprintln!("canon-diff: line is not hex");
            return ExitCode::from(2);
        };
        let written = match op(&input, &limits) {
            Ok(bytes) => {
                let mut hex = String::with_capacity(bytes.len() * 2 + 4);
                hex.push_str("ok ");
                for b in bytes {
                    hex.push_str(&format!("{b:02x}"));
                }
                writeln!(out, "{hex}")
            }
            Err(r) => writeln!(out, "{}", r.code),
        };
        if written.is_err() {
            return ExitCode::from(5);
        }
    }
    if out.flush().is_err() {
        return ExitCode::from(5);
    }
    ExitCode::SUCCESS
}
