#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
# canonprims is a leaf: it imports no other prim and no fulmen library
# (rsfulmen or any other package whose name contains "fulmen"). The Go
# module uses the standard library only, and the Python and TypeScript
# packages have no runtime dependencies at all.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "${root}"
fail=0

# The policy, shared by the three checks below. A name is forbidden when it
# contains "fulmen" anywhere (any case, any script; no exemption), or when it
# names a prim (a "prims" segment) other than this repository's own packages.
# An own package name is accepted only from its own directory in this
# repository: a path or workspace dependency, never a registry or git one.
policy='
import os, re
OWN = {
    "canonprims-core": "crates/canonprims-core",
    "canonprims-json": "crates/canonprims-json",
    "canonprims-cli": "crates/canonprims-cli",
}
# Paths compare in one form on every platform: resolved, with the native
# separator and, where the file system ignores case, case folded.
def canon(path):
    return os.path.normcase(os.path.realpath(path))
ROOT = canon(os.getcwd())
def forbidden(name):
    n = name.casefold()
    if "fulmen" in n:
        return True
    if n in OWN:
        return False
    return re.search(r"prims(?:$|[-_])", n) is not None
def own_dir(name):
    d = OWN.get(name.casefold())
    # Normalized but not resolved: a symlink at the own directory points
    # somewhere else, and the resolved side then differs.
    return None if d is None else os.path.normcase(os.path.normpath(os.path.join(ROOT, *d.split("/"))))
'

# No dependency of any kind (normal, dev, build, target-specific, workspace)
# on another prim or on a fulmen crate, by package name, in any manifest of
# the workspace.
manifests=(Cargo.toml crates/*/Cargo.toml)
if ! python3 -I -c "${policy}"'
import sys, tomllib
# Cargo accepts the underscore spellings as aliases.
KEYS = ("dependencies", "dev-dependencies", "dev_dependencies", "build-dependencies", "build_dependencies")
bad = []
def tables(doc):
    for key in KEYS:
        yield key, doc.get(key, {})
    for target, spec in doc.get("target", {}).items():
        for key in KEYS:
            yield f"target.{target}.{key}", spec.get(key, {})
for path in sys.argv[1:]:
    doc = tomllib.load(open(path, "rb"))
    sources = list(tables(doc)) + [(f"workspace.{k}", v) for k, v in tables(doc.get("workspace", {}))]
    for table, deps in sources:
        for alias, spec in deps.items():
            name = spec.get("package", alias) if isinstance(spec, dict) else alias
            if forbidden(name):
                bad.append(f"{path}: [{table}] {alias}")
                continue
            home = own_dir(name)
            if home is None:
                continue
            ok = isinstance(spec, dict) and (
                spec.get("workspace") is True
                or ("path" in spec and "git" not in spec and "registry" not in spec
                    and canon(os.path.join(os.path.dirname(path), spec["path"])) == home)
            )
            if not ok:
                bad.append(f"{path}: [{table}] {alias} (an own package from outside its directory)")
for line in bad:
    print(line)
sys.exit(1 if bad else 0)
' ${manifests[@]+"${manifests[@]}"}; then
  echo "deps-check: a canonprims crate depends on another prim or on a fulmen crate" >&2
  fail=1
fi
# Every locked package of the workspace, and the resolved graph with all
# features: each package, and each dependency every package declares, active
# or not (an optional dependency that no feature enables appears in neither
# the lockfile nor the graph). Local path packages other than this
# repository's own are refused. Failing to read either fails the check.
# Scope: the dependencies of a crates.io package that is declared but never
# selected are not in the lockfile or the graph and are not inspected; a
# change that selects such a package brings them into both and is refused.
for manifest in Cargo.toml; do
  lock="$(dirname "$manifest")/Cargo.lock"
  if ! python3 -I -c "${policy}"'
import sys, tomllib
bad = []
for p in tomllib.load(open(sys.argv[1], "rb")).get("package", []):
    name = p["name"]
    if forbidden(name) or (own_dir(name) is not None and "source" in p):
        bad.append(name)
print("\n".join(bad))
sys.exit(1 if bad else 0)
' "$lock"; then
    echo "deps-check: a prim or a fulmen crate is locked in ${lock}, or the lockfile could not be read" >&2
    fail=1
  fi
  if ! metadata="$(cargo metadata --locked --all-features --format-version 1 --manifest-path "$manifest" 2>/dev/null)"; then
    echo "deps-check: cargo metadata failed for ${manifest}; its dependency graph was not checked" >&2
    fail=1
  elif ! printf '%s' "$metadata" | python3 -I -c "${policy}"'
import json, sys
bad = []
for p in json.load(sys.stdin)["packages"]:
    name = p["name"]
    if forbidden(name):
        bad.append(name)
    elif own_dir(name) is not None and (
        p.get("source") is not None
        or canon(os.path.dirname(p.get("manifest_path") or "/")) != own_dir(name)
    ):
        bad.append(f"{name} (an own package from outside its directory)")
    elif own_dir(name) is None and p.get("source") is None:
        # A local path package outside the repository packages: its inactive
        # declarations would escape the lockfile and the graph.
        bad.append(f"{name} (a local path package that is not a repository package)")
    # Every declared dependency of every package, active or not (an optional
    # dependency no feature enables is in neither the lockfile nor the graph).
    for d in p.get("dependencies", []):
        dep = d.get("name", "")
        if forbidden(dep):
            bad.append(f"{name} declares {dep}")
        elif own_dir(dep) is not None and (
            d.get("source") is not None
            or canon(d.get("path") or "/") != own_dir(dep)
        ):
            bad.append(f"{name} declares {dep} (an own package from outside its directory)")
print("\n".join(sorted(bad)))
sys.exit(1 if bad else 0)'; then
    echo "deps-check: a prim or a fulmen crate appears in the resolved dependency graph of ${manifest}, or the graph could not be read" >&2
    fail=1
  fi
done
# Python and TypeScript: no runtime dependency of any kind, and no prim or
# fulmen package among the build and development tools or the npm lockfile.
if ! python3 -I -c "${policy}"'
import json, sys, tomllib
bad = []
py = tomllib.load(open("bindings/python/pyproject.toml", "rb"))
project = py.get("project", {})
if project.get("dependencies") != []:
    bad.append("bindings/python/pyproject.toml: [project] dependencies must be []")
if project.get("optional-dependencies"):
    bad.append("bindings/python/pyproject.toml: [project.optional-dependencies] must be empty")
if "dependencies" in project.get("dynamic", []) or "optional-dependencies" in project.get("dynamic", []):
    bad.append("bindings/python/pyproject.toml: dependencies must not be dynamic")
for req in py.get("build-system", {}).get("requires", []):
    if forbidden(re.split(r"[\s<>=!~;\[@(]", req.strip(), maxsplit=1)[0]):
        bad.append(f"bindings/python/pyproject.toml: [build-system] requires {req}")
pkg = json.load(open("bindings/typescript/package.json"))
for key in ("dependencies", "optionalDependencies", "peerDependencies", "bundleDependencies", "bundledDependencies"):
    if pkg.get(key):
        bad.append(f"bindings/typescript/package.json: {key} must be empty")
for name in pkg.get("devDependencies", {}):
    if forbidden(name):
        bad.append(f"bindings/typescript/package.json: devDependencies {name}")
lock = json.load(open("bindings/typescript/package-lock.json"))
for where, entry in lock.get("packages", {}).items():
    if not where:
        continue
    name = entry.get("name") or where.rsplit("node_modules/", 1)[-1]
    if forbidden(name):
        bad.append(f"bindings/typescript/package-lock.json: {where}")
for line in bad:
    print(line)
sys.exit(1 if bad else 0)
'; then
  echo "deps-check: the Python or TypeScript package has a runtime dependency, or names a prim or a fulmen package" >&2
  fail=1
fi
if grep -nE '^[[:space:]]*(require|replace)\b' go.mod; then
  echo "deps-check: go.mod must have no require or replace directives" >&2
  fail=1
fi
# The Go module is standard library only on every platform CI builds, with
# and without cgo, and including test files: each cell lists the full import
# graph with -test, and a failed go list (an unresolvable import, a broken
# module, an import "C" when cgo is off) is a refusal, never an empty result.
# Only the module's own packages and their test variants may be non-standard.
own='github.com/3leaps/canonprims(/[A-Za-z0-9_./-]*)?'
own_line="^${own}(\.test)?( \[${own}\.test\])?$"
for platform in linux/amd64 linux/arm64 darwin/arm64 darwin/amd64 windows/amd64 windows/arm64; do
  for cgo in 0 1; do
    cell="GOOS=${platform%/*} GOARCH=${platform#*/} CGO_ENABLED=${cgo}"
    if ! go_deps="$(env GOWORK=off GOFLAGS=-mod=readonly GOOS="${platform%/*}" GOARCH="${platform#*/}" CGO_ENABLED="${cgo}" \
      go list -deps -test -f '{{if not .Standard}}{{.ImportPath}}{{end}}' ./... 2>&1)"; then
      echo "deps-check: go list failed under ${cell}; the Go dependency graph could not be read" >&2
      printf '%s\n' "$go_deps" | head -5 >&2
      fail=1
    elif [ -n "$(printf '%s\n' "$go_deps" | grep -Ev "${own_line}" | grep -v '^$' || true)" ]; then
      echo "deps-check: the Go module imports a non-standard package under ${cell}" >&2
      printf '%s\n' "$go_deps" | grep -Ev "${own_line}" | grep -v '^$' | head -5 >&2
      fail=1
    fi
    # cgo-free: no package of the module uses import "C" in any cell.
    if cgo_files="$(env GOWORK=off GOFLAGS=-mod=readonly GOOS="${platform%/*}" GOARCH="${platform#*/}" CGO_ENABLED="${cgo}" \
      go list -test -f '{{if .CgoFiles}}{{.ImportPath}}: {{join .CgoFiles " "}}{{end}}' ./... 2>/dev/null)" &&
      [ -n "$(printf '%s' "$cgo_files" | tr -d '[:space:]')" ]; then
      echo "deps-check: the Go module uses cgo (import \"C\") under ${cell}" >&2
      printf '%s\n' "$cgo_files" | grep -v '^$' | head -5 >&2
      fail=1
    fi
  done
done
exit "${fail}"
