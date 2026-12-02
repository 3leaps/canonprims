#!/usr/bin/env bash
# SPDX-License-Identifier: MIT OR Apache-2.0
# The leaf-dependency guard refuses another *prims crate or a fulmen crate
# (any name containing "fulmen") however it is declared, and accepts the
# workspace's own crates. The root Go module must stay standard-library
# only, and the Python and TypeScript packages have no runtime dependency.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd -P)"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
git -C "$root" archive HEAD Cargo.toml Cargo.lock crates go.mod canon \
	bindings/python/pyproject.toml bindings/typescript/package.json bindings/typescript/package-lock.json | tar -x -C "$scratch"
mkdir -p "$scratch/scripts"
cp "$root/scripts/deps-check.sh" "$scratch/scripts/"
manifest="$scratch/crates/canonprims-json/Cargo.toml"
cp "$manifest" "$scratch/json.toml"
check() { (cd "$scratch" && scripts/deps-check.sh) >"$scratch/out" 2>&1; }
check || { cat "$scratch/out" >&2; echo 'error: pristine tree refused' >&2; exit 1; }
refused() {
	cp "$scratch/json.toml" "$manifest"
	printf '%s\n' "$1" >>"$manifest"
	if check; then
		echo "error: accepted: $1" >&2
		exit 1
	fi
	grep -q 'depends on another prim or on a fulmen crate' "$scratch/out" || { echo "error: refused for another reason: $1" >&2; cat "$scratch/out" >&2; exit 1; }
}
refused $'[dev-dependencies.rsfulmen]\nversion = "1" # : canonprims-'
refused $'[dev-dependencies.other-prims]\nversion = "1"'
refused $'[dev-dependencies.other_prims]\nversion = "1"'
refused $'[dev-dependencies.x]\npackage = "sysprims"\nversion = "1"'
refused $'[build-dependencies.examplprims-core]\nversion = "1"'
refused $'[target.\'cfg(unix)\'.dependencies.someprims]\nversion = "1"'
refused $'[dev_dependencies.other-prims]\nversion = "1"'
refused $'[build_dependencies.rsfulmen]\nversion = "1"'
refused $'[target.\'cfg(unix)\'.dev_dependencies.someprims]\nversion = "1"'
refused $'[dependencies.fulmen-core]\nversion = "1"'
refused $'[dev-dependencies.gofulmen_bridge]\nversion = "1"'
refused $'[dependencies.x]\npackage = "rsfulmen-sys"\nversion = "1"'
refused $'[build-dependencies.myfulmenlib]\nversion = "1"'
refused $'[dependencies.canonprims-fulmen]\npath = "../canonprims-fulmen"'
refused $'[dependencies."fulmen-\xce\xbb"]\nversion = "1"'
refused $'[dependencies.FulMen]\nversion = "1"'
refused $'[dependencies."\xce\xbbprims"]\nversion = "1"'
refused $'[dev-dependencies.canonprims-core]\nversion = "0.1"'
refused $'[dev-dependencies.x]\npackage = "canonprims-core"\npath = "../../vendor/canonprims-core"'
refused $'[dev-dependencies.x]\npackage = "canonprims-core"\ngit = "https://example.invalid/canonprims"'
# The Python and TypeScript packages (the crate manifest is pristine, so only
# the package can be the cause). Each edit is a small Python program over a
# copy of the pristine file.
cp "$scratch/json.toml" "$manifest"
pkg_refused() {
	local file="$scratch/$1" edit="$2" expect="$3"
	cp "$file" "$scratch/pkg.orig"
	python3 -I -c "$edit" "$file"
	if check; then echo "error: accepted: $1 after: $edit" >&2; exit 1; fi
	grep -qF "$expect" "$scratch/out" || { echo "error: $1 refused for another reason: $edit" >&2; cat "$scratch/out" >&2; exit 1; }
	cp "$scratch/pkg.orig" "$file"
}
py_set='import re,sys; p=sys.argv[1]; s=open(p).read()'
pkg_refused bindings/python/pyproject.toml "$py_set"'; open(p,"w").write(re.sub(r"(?m)^dependencies = \[\]$", "dependencies = [\"requests\"]", s))' 'dependencies must be []'
pkg_refused bindings/python/pyproject.toml "$py_set"'; open(p,"w").write(re.sub(r"(?m)^dependencies = \[\]\n", "", s))' 'dependencies must be []'
pkg_refused bindings/python/pyproject.toml "$py_set"'; open(p,"w").write(s + "\n[project.optional-dependencies]\nx = [\"rsfulmen\"]\n")' 'optional-dependencies] must be empty'
pkg_refused bindings/python/pyproject.toml "$py_set"'; open(p,"w").write(re.sub(r"(?m)^requires = \[", "requires = [\"pyfulmen>=1\", ", s, count=1))' '[build-system] requires pyfulmen>=1'
js_set='import json,sys; p=sys.argv[1]; d=json.load(open(p))'
for key in dependencies optionalDependencies peerDependencies bundleDependencies; do
	pkg_refused bindings/typescript/package.json "$js_set""; d['$key']={'left-pad':'1'}; json.dump(d,open(p,'w'))" "$key must be empty"
done
pkg_refused bindings/typescript/package.json "$js_set""; d.setdefault('devDependencies',{})['@fulmenhq/tsfulmen']='1'; json.dump(d,open(p,'w'))" 'devDependencies @fulmenhq/tsfulmen'
pkg_refused bindings/typescript/package-lock.json "$js_set""; d['packages']['node_modules/@acme/jsonprims']={'version':'1.0.0'}; json.dump(d,open(p,'w'))" 'package-lock.json: node_modules/@acme/jsonprims'
check || { cat "$scratch/out" >&2; echo 'error: pristine tree refused after the package controls' >&2; exit 1; }
# The resolved graph cannot be read (a lockfile that no longer matches): the
# check fails rather than skipping the graph.
cp "$scratch/json.toml" "$manifest"
printf '%s\n' '[dev-dependencies.serde]' 'version = "1"' >>"$manifest"
if check; then
	echo 'error: accepted with an unreadable dependency graph' >&2
	exit 1
fi
grep -q 'cargo metadata failed' "$scratch/out" || { echo 'error: graph failure not reported' >&2; cat "$scratch/out" >&2; exit 1; }
cp "$scratch/json.toml" "$manifest"
# A readable graph that names a forbidden package (a transitive dependency the
# manifests do not show) is refused.
mkdir -p "$scratch/bin"
real_cargo="$(command -v cargo)"
# Own packages as cargo metadata reports them: path packages in their own
# directories.
core="{\"name\":\"canonprims-core\",\"source\":null,\"manifest_path\":\"$scratch/crates/canonprims-core/Cargo.toml\"}"
# shellcheck disable=SC2016 # expands in the stub
printf '#!/bin/bash\nif [[ "$1" == metadata ]]; then echo %q; exit 0; fi\nexec %q "$@"\n' \
	"{\"packages\":[$core,{\"name\":\"other-prims\"}]}" "$real_cargo" >"$scratch/bin/cargo"
chmod +x "$scratch/bin/cargo"
if (cd "$scratch" && PATH="$scratch/bin:$PATH" scripts/deps-check.sh) >"$scratch/out" 2>&1; then
	echo 'error: accepted a forbidden package in the resolved graph' >&2
	exit 1
fi
grep -q 'appears in the resolved dependency graph' "$scratch/out" || { echo 'error: graph refusal not reported' >&2; cat "$scratch/out" >&2; exit 1; }
# shellcheck disable=SC2016 # expands in the stub
printf '#!/bin/bash\nif [[ "$1" == metadata ]]; then echo %q; exit 0; fi\nexec %q "$@"\n' \
	"{\"packages\":[$core,{\"name\":\"serde\",\"source\":\"registry+https://github.com/rust-lang/crates.io-index\",\"manifest_path\":\"/registry/serde/Cargo.toml\"}]}" "$real_cargo" >"$scratch/bin/cargo"
(cd "$scratch" && PATH="$scratch/bin:$PATH" scripts/deps-check.sh) >"$scratch/out" 2>&1 || { echo 'error: refused a clean graph' >&2; cat "$scratch/out" >&2; exit 1; }
# An own package name from a registry, or from another directory, is not
# the repository's own package.
for impostor in \
	'{"name":"canonprims-core","source":"registry+https://github.com/rust-lang/crates.io-index","manifest_path":"/registry/canonprims-core/Cargo.toml"}' \
	"{\"name\":\"canonprims-core\",\"source\":null,\"manifest_path\":\"$scratch/vendor/canonprims-core/Cargo.toml\"}" \
	'{"name":"canonprims-core","source":null}'; do
	# shellcheck disable=SC2016 # expands in the stub
	printf '#!/bin/bash\nif [[ "$1" == metadata ]]; then echo %q; exit 0; fi\nexec %q "$@"\n' \
		"{\"packages\":[$impostor]}" "$real_cargo" >"$scratch/bin/cargo"
	if (cd "$scratch" && PATH="$scratch/bin:$PATH" scripts/deps-check.sh) >"$scratch/out" 2>&1; then
		echo "error: accepted an impostor own package: $impostor" >&2
		exit 1
	fi
	grep -q 'canonprims-core (an own package from outside its directory)' "$scratch/out" || { echo 'error: impostor refusal not reported' >&2; cat "$scratch/out" >&2; exit 1; }
done
rm "$scratch/bin/cargo"
# A package locked only behind a feature (an optional dependency) is still
# checked: every lockfile entry counts.
lockfile="$scratch/Cargo.lock"
cp "$lockfile" "$scratch/lock.orig"
printf '\n[[package]]\nname = "fulmen-hidden"\nversion = "1.0.0"\nsource = "registry+https://github.com/rust-lang/crates.io-index"\n' >>"$lockfile"
if check; then echo 'error: accepted a locked fulmen crate' >&2; exit 1; fi
grep -q 'is locked in ./Cargo.lock' "$scratch/out" || { echo 'error: lockfile refusal not reported' >&2; cat "$scratch/out" >&2; exit 1; }
cp "$scratch/lock.orig" "$lockfile"
check || { cat "$scratch/out" >&2; echo 'error: pristine tree refused after the graph controls' >&2; exit 1; }
# Declared dependencies of packages in the graph, as cargo metadata reports
# them: an inactive optional declaration of a forbidden name, and an own name
# declared from a registry, are refused even when no feature selects them.
for declared in \
	'{"name":"fulmen-hidden","source":"registry+https://github.com/rust-lang/crates.io-index","optional":true}' \
	'{"name":"canonprims-core","source":"registry+https://github.com/rust-lang/crates.io-index","optional":true}' \
	'{"name":"canonprims-core","source":null,"path":"/elsewhere/canonprims-core","optional":true}'; do
	reg="{\"name\":\"helper\",\"source\":\"registry+https://github.com/rust-lang/crates.io-index\",\"manifest_path\":\"/registry/helper/Cargo.toml\",\"dependencies\":[$declared]}"
	# shellcheck disable=SC2016 # expands in the stub
	printf '#!/bin/bash\nif [[ "$1" == metadata ]]; then echo %q; exit 0; fi\nexec %q "$@"\n' \
		"{\"packages\":[$core,$reg]}" "$real_cargo" >"$scratch/bin/cargo"
	chmod +x "$scratch/bin/cargo"
	if (cd "$scratch" && PATH="$scratch/bin:$PATH" scripts/deps-check.sh) >"$scratch/out" 2>&1; then
		echo "error: accepted a declared dependency: $declared" >&2
		exit 1
	fi
	grep -q 'helper declares ' "$scratch/out" || { echo 'error: declared-dependency refusal not reported' >&2; cat "$scratch/out" >&2; exit 1; }
done
# The accepted scope (docs/decisions/PDR-0002): a registry package that is
# declared but never selected is not inspected. Once a change selects it, it
# is in the graph, and its own declaration of a fulmen crate is refused.
reg='{"name":"helper","source":"registry+https://github.com/rust-lang/crates.io-index","manifest_path":"/registry/helper/Cargo.toml","dependencies":[{"name":"dormant","source":"registry+https://github.com/rust-lang/crates.io-index","optional":true}]}'
dormant='{"name":"dormant","source":"registry+https://github.com/rust-lang/crates.io-index","manifest_path":"/registry/dormant/Cargo.toml","dependencies":[{"name":"fulmen-hidden","source":"registry+https://github.com/rust-lang/crates.io-index","optional":false}]}'
# shellcheck disable=SC2016 # expands in the stub
printf '#!/bin/bash\nif [[ "$1" == metadata ]]; then echo %q; exit 0; fi\nexec %q "$@"\n' \
	"{\"packages\":[$core,$reg,$dormant]}" "$real_cargo" >"$scratch/bin/cargo"
chmod +x "$scratch/bin/cargo"
if (cd "$scratch" && PATH="$scratch/bin:$PATH" scripts/deps-check.sh) >"$scratch/out" 2>&1; then
	echo 'error: accepted a selected registry package that declares a fulmen crate' >&2
	exit 1
fi
grep -q 'dormant declares fulmen-hidden' "$scratch/out" || { echo 'error: selected dormant chain not reported' >&2; cat "$scratch/out" >&2; exit 1; }
rm "$scratch/bin/cargo"
# Real Cargo fixtures (no stubs), with path crates outside the workspace so
# that Cargo does not adopt them as members. Each regenerates the lockfiles
# offline, then restores the pristine manifest and lockfiles.
vendor="$(mktemp -d)"
trap 'rm -rf "$scratch" "$vendor"' EXIT
lock_manifests=(Cargo.toml)
for m in ${lock_manifests[@]+"${lock_manifests[@]}"}; do cp "$scratch/$(dirname "$m")/Cargo.lock" "$scratch/$(dirname "$m")/Cargo.lock.orig"; done
crate() {
	mkdir -p "$vendor/$1/src"
	: >"$vendor/$1/src/lib.rs"
	printf '[package]\nname = "%s"\nversion = "0.1.0"\nedition = "2021"\n%s' "$2" "$3" >"$vendor/$1/Cargo.toml"
}
relock() {
	local m
	for m in ${lock_manifests[@]+"${lock_manifests[@]}"}; do
		(cd "$scratch" && CARGO_NET_OFFLINE=true cargo metadata --format-version 1 --manifest-path "$m" >/dev/null 2>&1) || {
			echo "error: could not relock $m for a fixture" >&2
			exit 1
		}
	done
}
restore() {
	local m
	cp "$scratch/json.toml" "$manifest"
	for m in ${lock_manifests[@]+"${lock_manifests[@]}"}; do cp "$scratch/$(dirname "$m")/Cargo.lock.orig" "$scratch/$(dirname "$m")/Cargo.lock"; done
}
crate hidden fulmen-hidden ''
crate bridge bridge $'\n[dependencies]\nghost = { package = "fulmen-hidden", path = "../hidden", optional = true }\n'
crate bridge2 bridge2 ''
# A: a path crate whose optional dependency on a fulmen crate no feature
# selects (it is in neither the lockfile nor the graph).
cp "$scratch/json.toml" "$manifest"
printf '\n[dependencies.bridge]\npath = "%s"\n' "$vendor/bridge" >>"$manifest"
relock
if check; then echo 'error: accepted an inactive transitive fulmen dependency' >&2; exit 1; fi
grep -q 'bridge declares fulmen-hidden' "$scratch/out" || { echo 'error: inactive declaration not reported' >&2; cat "$scratch/out" >&2; exit 1; }
grep -q 'bridge (a local path package that is not a repository package)' "$scratch/out" || { echo 'error: foreign path package not reported' >&2; cat "$scratch/out" >&2; exit 1; }
restore
# B: an optional dependency of a workspace crate that only a feature selects:
# found only because the graph is read with all features.
printf '\n[dependencies.bridge2]\npath = "%s"\noptional = true\n\n[features]\nextra = ["dep:bridge2"]\n' "$vendor/bridge2" >>"$manifest"
relock
if check; then echo 'error: accepted a feature-gated foreign path package' >&2; exit 1; fi
grep -q 'bridge2 (a local path package that is not a repository package)' "$scratch/out" || { echo 'error: feature-gated package not reported' >&2; cat "$scratch/out" >&2; exit 1; }
restore
# C: an own package directory replaced by a symlink to a copy elsewhere is
# not that package's own directory.
mv "$scratch/crates/canonprims-core" "$vendor/core-real"
ln -s "$vendor/core-real" "$scratch/crates/canonprims-core"
if check; then echo 'error: accepted an own package through a symlinked directory' >&2; exit 1; fi
grep -q 'canonprims-core (an own package from outside its directory)' "$scratch/out" || { echo 'error: symlinked own directory not reported' >&2; cat "$scratch/out" >&2; exit 1; }
rm "$scratch/crates/canonprims-core"
mv "$vendor/core-real" "$scratch/crates/canonprims-core"
check || { cat "$scratch/out" >&2; echo 'error: pristine tree refused after the Cargo fixtures' >&2; exit 1; }
# Go: a require or replace directive in go.mod is refused, and so is any
# non-standard import, while the module's own packages are accepted.
cp "$scratch/go.mod" "$scratch/go.mod.orig"
printf 'require example.com/other v1.0.0\n' >>"$scratch/go.mod"
check && { echo 'error: accepted a go.mod require' >&2; exit 1; }
grep -q 'go.mod must have no require or replace directives' "$scratch/out" || { cat "$scratch/out" >&2; exit 1; }
cp "$scratch/go.mod.orig" "$scratch/go.mod"
mkdir -p "$scratch/canon/internal/probe"
# An import the module cannot resolve: go list fails, which is a refusal.
printf 'package probe\n\nimport _ "example.com/other"\n' >"$scratch/canon/internal/probe/probe.go"
check && { echo 'error: accepted an unresolvable Go import' >&2; exit 1; }
grep -q 'go list failed' "$scratch/out" || { cat "$scratch/out" >&2; exit 1; }
# A non-standard import that resolves (a stub go list reporting it): refused.
mkdir -p "$scratch/gobin"
real_go="$(command -v go)"
# shellcheck disable=SC2016 # expands in the stub
printf '#!/bin/bash\nif [[ "$1" == list && " $* " == *" -deps "* ]]; then printf "%%s\\n" github.com/3leaps/canonprims/canon example.com/other; exit 0; fi\nexec %q "$@"\n' \
	"$real_go" >"$scratch/gobin/go"
chmod +x "$scratch/gobin/go"
rm -rf "$scratch/canon/internal/probe"
if (cd "$scratch" && PATH="$scratch/gobin:$PATH" scripts/deps-check.sh) >"$scratch/out" 2>&1; then
	echo 'error: accepted a non-standard Go import' >&2
	exit 1
fi
grep -q 'imports a non-standard package' "$scratch/out" || { cat "$scratch/out" >&2; exit 1; }
# A look-alike module path is not the module's own.
printf '#!/bin/bash\nif [[ "$1" == list && " $* " == *" -deps "* ]]; then echo github.com/3leaps/canonprims-evil/x; exit 0; fi\nexec %q "$@"\n' \
	"$real_go" >"$scratch/gobin/go"
if (cd "$scratch" && PATH="$scratch/gobin:$PATH" scripts/deps-check.sh) >"$scratch/out" 2>&1; then
	echo 'error: accepted a look-alike module path' >&2
	exit 1
fi
grep -q 'imports a non-standard package' "$scratch/out" || { cat "$scratch/out" >&2; exit 1; }
# A foreign package's test variant is not the module's own.
printf '#!/bin/bash\nif [[ "$1" == list && " $* " == *" -deps "* ]]; then echo "example.com/other [github.com/3leaps/canonprims/canon.test]"; exit 0; fi\nexec %q "$@"\n' \
	"$real_go" >"$scratch/gobin/go"
if (cd "$scratch" && PATH="$scratch/gobin:$PATH" scripts/deps-check.sh) >"$scratch/out" 2>&1; then
	echo 'error: accepted a foreign test-variant package' >&2
	exit 1
fi
grep -q 'imports a non-standard package' "$scratch/out" || { cat "$scratch/out" >&2; exit 1; }
# Imports outside the default build: a test-only import, an import behind a
# build tag for another platform, and an import only reachable with cgo on.
# Each is a go list failure in at least one cell (nothing here resolves).
controls() {
	local name="$1" file="$2" body="$3" reason="$4"
	printf '%b' "$body" >"$scratch/canon/$file"
	if check; then rm -f "$scratch/canon/$file"; echo "error: accepted $name" >&2; exit 1; fi
	grep -q -- "$reason" "$scratch/out" || { echo "error: $name refused for another reason" >&2; cat "$scratch/out" >&2; exit 1; }
	rm -f "$scratch/canon/$file"
}
controls 'a test-only import' zz_probe_test.go 'package canon\n\nimport _ "golang.org/x/crypto/sha3"\n' 'go list failed under GOOS=linux GOARCH=amd64 CGO_ENABLED=0'
controls 'a windows-tagged import' zz_win.go '//go:build windows\n\npackage canon\n\nimport _ "golang.org/x/sys/windows"\n' 'go list failed under GOOS=windows'
controls 'an arm64-tagged import' zz_tagged.go '//go:build arm64\n\npackage canon\n\nimport _ "golang.org/x/sys/cpu"\n' 'GOARCH=arm64'
controls 'a cgo-only import' zz_cgo.go 'package canon\n\n// #include <stdio.h>\nimport "C"\nimport _ "golang.org/x/sys/unix"\n' 'CGO_ENABLED=1'
# cgo itself, with no non-standard import, is refused: the module is cgo-free.
controls 'import "C" behind a cgo tag' zz_cgo2.go '//go:build cgo\n\npackage canon\n\n// #include <stdio.h>\nimport "C"\n' 'uses cgo (import "C")'
check || { cat "$scratch/out" >&2; echo 'error: pristine Go tree refused after controls' >&2; exit 1; }
echo '[ok] leaf-dependency guard: fulmen names (any case or script), own-package provenance, locked optional packages, inactive and feature-gated declarations (real Cargo fixtures), foreign path packages, symlinked own directories, Python and TypeScript runtime and tool dependencies, comments, dev/build/target tables and aliases, renames, separators, unreadable graph, Go require, failed go list, imports, look-alike paths, test-only, platform-tagged and cgo imports, and cgo itself'
