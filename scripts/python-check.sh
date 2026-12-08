#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
# Build the pure-Python package as a wheel with the pinned flit_core, install
# it into a throwaway virtual environment, and test the installed package:
#
# 0. the wheel is py3-none-any, named for VERSION, holds only the package's
#    Python sources, py.typed and both licenses, and declares no dependency;
# 1. bindings/python/tests (the API tests and the canonical-json/v0 corpus,
#    no skips);
# 2. its corpus result lines equal Rust's, byte for byte;
# 3. its differential driver equals Rust's on the crosscheck seeds, for
#    canonicalize and for every composition helper.
#
# The tests run from outside the source tree with -I, so they import the
# installed wheel, never bindings/python/src.
# PYTHON names the interpreter the wheel is installed into (>= 3.10).
# PYTHON_CHECK_KEEP=<dir> copies the wheel that passed every check into an
# existing directory (the tag workflow's release wheel).
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
python="${PYTHON:-python3}"
seeds="${CROSSCHECK_SEEDS:-20261022 20261023}"
count="${CROSSCHECK_COUNT:-5000}"
compose_ops="vector vector-canonical sort-set check-set ndjson ndjson:1 ndjson:3 ndjson-set ndjson-set:2"
work="$(mktemp -d "${TMPDIR:-/tmp}/canonprims-python.XXXXXX")"
trap 'rm -rf "${work}"' EXIT
cd "${root}"
version="$(cat VERSION)"

# The wheel's license and notice files are copies of the root ones.
for license in LICENSE-MIT LICENSE-APACHE NOTICE; do
  cmp -s "${license}" "bindings/python/${license}" ||
    { echo "python-check: bindings/python/${license} differs from ${license}" >&2; exit 1; }
done
"${python}" -I -c 'import sys; sys.exit(sys.version_info < (3, 10))' ||
  { echo "python-check: Python 3.10 or later required" >&2; exit 1; }
"${python}" -I -m venv "${work}/venv"
venv_python="${work}/venv/bin/python"
[ -x "${venv_python}" ] || venv_python="${work}/venv/Scripts/python.exe"
"${venv_python}" -I -m pip install --quiet --disable-pip-version-check --require-hashes \
  --only-binary :all: -r config/python-build-requirements.txt
# flit_core builds from the working directory. SOURCE_DATE_EPOCH fixes the
# archive timestamps (the commit time, or 0 outside a checkout).
epoch="$(git log -1 --format=%ct 2>/dev/null || echo 0)"
mkdir -p "${work}/wheels"
(cd bindings/python && SOURCE_DATE_EPOCH="${epoch}" "${venv_python}" -I -c \
  'import sys; from flit_core import buildapi; print(buildapi.build_wheel(sys.argv[1]))' "${work}/wheels") >/dev/null
wheels=("${work}"/wheels/*.whl)
[ "${#wheels[@]}" -eq 1 ] && [ -f "${wheels[0]}" ] || { echo "python-check: expected one wheel" >&2; exit 1; }
[ "${wheels[0]##*/}" = "canonprims-${version}-py3-none-any.whl" ] ||
  { echo "python-check: unexpected wheel ${wheels[0]##*/} (want canonprims-${version}-py3-none-any.whl)" >&2; exit 1; }
"${venv_python}" -I - "${wheels[0]}" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    names = sorted(z.namelist())
    meta = z.read(next(n for n in names if n.endswith(".dist-info/METADATA"))).decode()
package = {n for n in names if not n.split("/", 1)[0].endswith(".dist-info")}
want = {"canonprims/__init__.py", "canonprims/_compose.py", "canonprims/_jcs.py", "canonprims/py.typed"}
if package != want:
    raise SystemExit(f"python-check: wheel package files {sorted(package)}, want {sorted(want)}")
if any(line.startswith("Requires-Dist:") for line in meta.splitlines()):
    raise SystemExit("python-check: the wheel declares a dependency")
PY
here="$(pwd -P)"
"${venv_python}" -I scripts/host-path-check.py "${wheels[0]}" "${here}" "${HOME}" ||
  { echo "python-check: the wheel embeds a build-host path" >&2; exit 1; }
"${venv_python}" -I -m pip install --quiet --disable-pip-version-check --no-index --no-deps "${wheels[0]}"
"${venv_python}" -I - "${version}" <<'PY'
import importlib.metadata as md
import sys
import canonprims
files = {str(f).rsplit("/", 1)[-1] for f in md.files("canonprims") or []}
missing = {"LICENSE-MIT", "LICENSE-APACHE", "NOTICE", "py.typed"} - files
if missing:
    raise SystemExit(f"python-check: wheel lacks {sorted(missing)}")
if canonprims.__version__ != sys.argv[1] or md.version("canonprims") != sys.argv[1]:
    raise SystemExit(f"python-check: version {canonprims.__version__} / {md.version('canonprims')}, VERSION {sys.argv[1]}")
PY

tests="${root}/bindings/python/tests"
corpus="${root}/conformance/canonical-json/v0"
(cd "${work}" && CANONPRIMS_CORPUS_DIR="${corpus}" CANONPRIMS_RESULTS_OUT="${work}/py.results" \
  "${venv_python}" -I -m unittest discover -v -s "${tests}" -t "${tests}") 2>"${work}/unittest.log" ||
  { cat "${work}/unittest.log" >&2; exit 1; }
if grep -q 'skipped' "${work}/unittest.log"; then
  echo "python-check: the Python tests must not skip" >&2
  exit 1
fi

CANONPRIMS_RESULTS_OUT="${work}/rust.results" cargo test --quiet --locked -p canonprims-json --test corpus corpus >/dev/null
if [ ! -s "${work}/py.results" ] || ! cmp -s "${work}/rust.results" "${work}/py.results"; then
  echo "python-check: corpus results differ (rust vs python):" >&2
  diff "${work}/rust.results" "${work}/py.results" | head -20 >&2 || true
  exit 1
fi
echo "python-check: corpus agrees with Rust ($(wc -l < "${work}/py.results" | tr -d ' ') cases)" >&2

rust_driver="$(cargo build --quiet --locked --release -p canonprims-json --example canon-diff --message-format=json \
  | "${python}" -I -c 'import json,sys
for line in sys.stdin:
    m = json.loads(line)
    if m.get("reason") == "compiler-artifact" and m.get("target", {}).get("name") == "canon-diff" and m.get("executable"):
        print(m["executable"])')"
# Compare one operation over one input file; on a difference, show the first
# differing input and both results.
agree() {
  local op="$1" input="$2" label="$3"
  "${rust_driver}" ${op:+"${op}"} < "${input}" > "${work}/rust.out"
  (cd "${work}" && "${venv_python}" -I "${tests}/canon_diff.py" ${op:+"${op}"} < "${input}" > "${work}/py.out")
  if ! cmp -s "${work}/rust.out" "${work}/py.out"; then
    line="$(cmp "${work}/rust.out" "${work}/py.out" | awk '{print $NF}')"
    echo "python-check: drivers differ for ${label} (rust vs python); first differing input:" >&2
    sed -n "${line}p" "${input}" | cut -c1-200 >&2
    echo "rust:   $(sed -n "${line}p" "${work}/rust.out" | cut -c1-200)" >&2
    echo "python: $(sed -n "${line}p" "${work}/py.out" | cut -c1-200)" >&2
    exit 1
  fi
}
for seed in ${seeds}; do
  "${python}" -I scripts/crosscheck-gen.py "${seed}" "${count}" > "${work}/in.${seed}"
  agree "" "${work}/in.${seed}" "seed ${seed}"
  echo "python-check: seed ${seed} agrees with Rust (${count} inputs)" >&2
  "${python}" -I scripts/crosscheck-gen.py "${seed}" "${count}" compose > "${work}/compose.${seed}"
  for op in ${compose_ops}; do
    agree "${op}" "${work}/compose.${seed}" "${op}, seed ${seed}"
  done
  echo "python-check: compose seed ${seed} agrees with Rust (${count} inputs; ${compose_ops})" >&2
done
if [ -n "${PYTHON_CHECK_KEEP:-}" ]; then
  [ -d "${PYTHON_CHECK_KEEP}" ] || { echo "python-check: PYTHON_CHECK_KEEP is not a directory" >&2; exit 1; }
  cp "${wheels[0]}" "${PYTHON_CHECK_KEEP}/"
fi
echo "[ok] python-check"
