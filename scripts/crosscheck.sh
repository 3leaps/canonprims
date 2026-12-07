#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
# Rust, Go and Python must agree byte for byte. (TypeScript is compared with
# the same Rust outputs, generator, seeds and helper operations by
# scripts/ts-check.sh, which needs its npm-built package.)
#
# 1. Every corpus harness writes one result line per case
#    (docs/spec/jcs-rfc8785.md, "Conformance harness protocol"); the files
#    must be identical.
# 2. Every differential driver reads the same generated inputs; their outputs
#    must be identical.
# 3. The same, for each composition helper (vectors, NDJSON prefixes and
#    canonical sets) over inputs shaped for them.
#
# A failure in any implementation fails the check. The Python package is
# standard library only and runs from its source tree.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
python="${PYTHON:-python3}"
seeds="${CROSSCHECK_SEEDS:-20261022 20261023}"
count="${CROSSCHECK_COUNT:-5000}"
work="$(mktemp -d "${TMPDIR:-/tmp}/canonprims-crosscheck.XXXXXX")"
trap 'rm -rf "${work}"' EXIT

cd "${root}"
py_src="${root}/bindings/python/src"
py_tests="${root}/bindings/python/tests"
py() { env PYTHONPATH="${py_src}" PYTHONDONTWRITEBYTECODE=1 "${python}" -s "$@"; }

# Each harness writes its result lines before asserting, so a disagreement is
# reported here even when one side also fails its own corpus test.
run() {
  local name="$1"; shift
  if ! "$@" > "${work}/${name}.log" 2>&1; then
    echo "crosscheck: ${name} corpus test failed:" >&2
    tail -40 "${work}/${name}.log" >&2
    status=1
  fi
}
status=0
run rust env CANONPRIMS_RESULTS_OUT="${work}/rust.results" cargo test --locked -p canonprims-json --test corpus corpus
run go bash -c "GOWORK=off CGO_ENABLED=0 CANONPRIMS_RESULTS_OUT=\"${work}/go.results\" go test -count=1 -run '^TestCorpus$' ./canon"
run python env CANONPRIMS_RESULTS_OUT="${work}/python.results" PYTHONPATH="${py_src}" PYTHONDONTWRITEBYTECODE=1 \
  "${python}" -s -m unittest discover -s "${py_tests}" -t "${py_tests}" -p test_corpus.py
if [ ! -s "${work}/rust.results" ] || [ ! -s "${work}/go.results" ] || [ ! -s "${work}/python.results" ]; then
  echo "crosscheck: a harness wrote no result lines" >&2
  exit 1
fi
if ! cmp -s "${work}/rust.results" "${work}/go.results"; then
  echo "crosscheck: corpus results differ (rust vs go):" >&2
  diff "${work}/rust.results" "${work}/go.results" | head -20 >&2
  exit 1
fi
if ! cmp -s "${work}/rust.results" "${work}/python.results"; then
  echo "crosscheck: corpus results differ (rust vs python):" >&2
  diff "${work}/rust.results" "${work}/python.results" | head -20 >&2
  exit 1
fi
if [ "${status}" -ne 0 ]; then
  exit 1
fi
echo "crosscheck: corpus agrees ($(wc -l < "${work}/rust.results" | tr -d ' ') cases)" >&2

rust_driver="$(cargo build --quiet --locked --release -p canonprims-json --example canon-diff --message-format=json \
  | "${python}" -I -c 'import json,sys
for line in sys.stdin:
    m = json.loads(line)
    if m.get("reason") == "compiler-artifact" and m.get("target", {}).get("name") == "canon-diff" and m.get("executable"):
        print(m["executable"])')"
go_driver="${work}/canon-diff-go"
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) go_driver="${go_driver}.exe" ;; esac
GOWORK=off CGO_ENABLED=0 go build -o "${go_driver}" ./canon/internal/difftool
py_driver="${work}/canon-diff-py"
printf '#!/usr/bin/env bash\nexec env PYTHONPATH=%q PYTHONDONTWRITEBYTECODE=1 %q -s %q "$@"\n' \
  "${py_src}" "${python}" "${py_tests}/canon_diff.py" > "${py_driver}"
chmod +x "${py_driver}"

# Every driver must refuse uppercase hex, leading signs, odd length and CR with exit 2.
for bad in '7B7D\n' '+17b\n' '7b7\n' '7b7d\r\n'; do
  for drv in "${rust_driver}" "${go_driver}" "${py_driver}"; do
    rc=0
    printf "${bad}" | "${drv}" >/dev/null 2>&1 || rc=$?
    if [ "${rc}" -ne 2 ]; then
      echo "crosscheck: ${drv##*/} exited ${rc} (want 2) on invalid hex ${bad}" >&2
      exit 1
    fi
  done
done

for seed in ${seeds}; do
  "${python}" -I scripts/crosscheck-gen.py "${seed}" "${count}" > "${work}/in.${seed}"
  "${rust_driver}" < "${work}/in.${seed}" > "${work}/rust.${seed}"
  "${go_driver}" < "${work}/in.${seed}" > "${work}/go.${seed}"
  "${py_driver}" < "${work}/in.${seed}" > "${work}/python.${seed}"
  for other in go python; do
    if ! cmp -s "${work}/rust.${seed}" "${work}/${other}.${seed}"; then
      echo "crosscheck: drivers differ (rust vs ${other}) for seed ${seed}; first differing input:" >&2
      line="$(cmp "${work}/rust.${seed}" "${work}/${other}.${seed}" | awk '{print $NF}')"
      sed -n "${line}p" "${work}/in.${seed}" >&2
      echo "rust: $(sed -n "${line}p" "${work}/rust.${seed}" | cut -c1-200)" >&2
      echo "${other}: $(sed -n "${line}p" "${work}/${other}.${seed}" | cut -c1-200)" >&2
      exit 1
    fi
  done
  ok="$(grep -c '^ok ' "${work}/rust.${seed}" || true)"
  echo "crosscheck: seed ${seed} agrees (${count} inputs, ${ok} accepted)" >&2
done

compose_ops="vector vector-canonical sort-set check-set ndjson ndjson:1 ndjson:3 ndjson-set ndjson-set:2"
for seed in ${seeds}; do
  "${python}" -I scripts/crosscheck-gen.py "${seed}" "${count}" compose > "${work}/compose.${seed}"
  for op in ${compose_ops}; do
    "${rust_driver}" "${op}" < "${work}/compose.${seed}" > "${work}/rust.${op}.${seed}"
    "${go_driver}" "${op}" < "${work}/compose.${seed}" > "${work}/go.${op}.${seed}"
    "${py_driver}" "${op}" < "${work}/compose.${seed}" > "${work}/python.${op}.${seed}"
    for other in go python; do
      if ! cmp -s "${work}/rust.${op}.${seed}" "${work}/${other}.${op}.${seed}"; then
        echo "crosscheck: drivers differ (rust vs ${other}) for ${op}, seed ${seed}; first differing input:" >&2
        line="$(cmp "${work}/rust.${op}.${seed}" "${work}/${other}.${op}.${seed}" | awk '{print $NF}')"
        sed -n "${line}p" "${work}/compose.${seed}" >&2
        echo "rust: $(sed -n "${line}p" "${work}/rust.${op}.${seed}" | cut -c1-200)" >&2
        echo "${other}: $(sed -n "${line}p" "${work}/${other}.${op}.${seed}" | cut -c1-200)" >&2
        exit 1
      fi
    done
  done
  summary=""
  for op in ${compose_ops}; do
    summary="${summary} ${op}=$(grep -c '^ok ' "${work}/rust.${op}.${seed}" || true)"
  done
  echo "crosscheck: compose seed ${seed} agrees (${count} inputs; accepted:${summary})" >&2
done
