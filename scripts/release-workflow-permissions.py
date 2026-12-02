#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Check a release workflow's read-only boundary on the parsed YAML.

Every rule applies to decoded values (quoting, escapes, flow style and folded
scalars cannot hide anything), with shell continuations joined and comment
lines removed before commands are matched. Usage:
  release-workflow-permissions.py check FILE
  release-workflow-permissions.py mutations FILE   (each mutation must fail)
FILE is one of the reviewed workflows in PROFILES (by file name); any other
file is refused. YAML is read by the yamlprims CLI (CANONPRIMS_YAMLPRIMS_BIN)
through scripts/yaml_json.py; check_data() applies the same rules to an
already parsed workflow, which the structural mutation controls use.
"""

import os
import sys

# Import the standard library only: never a module from this script's
# directory or the working directory. The YAML helper is compiled from its source.
_here = os.path.dirname(os.path.abspath(__file__))
_untrusted = {os.path.realpath(p) for p in (_here, os.getcwd())}
sys.path[:] = [p for p in sys.path if p not in ("", ".") and os.path.realpath(p) not in _untrusted]
sys.dont_write_bytecode = True
import copy  # noqa: E402
import re  # noqa: E402
import types  # noqa: E402


def _load_reader():
    """Compile and run the reader from its source bytes. Never through the
    import system, which would execute a cached .pyc from the untracked
    scripts/__pycache__ whenever its recorded source size and mtime match."""
    path = os.path.join(_here, "yaml_json.py")
    with open(path, "rb") as handle:
        source = handle.read()
    module = types.ModuleType("canonprims_yaml_json")
    module.__file__ = path
    exec(compile(source, path, "exec", dont_inherit=True), module.__dict__)
    return module


yaml_json = _load_reader()

ACTIONS = {"actions/checkout", "actions/upload-artifact", "dtolnay/rust-toolchain"}
RUNNERS = {"ubuntu-24.04", "macos-15", "windows-2025", "ubuntu-latest-arm64-s", "windows-latest-arm64-s"}
SBOM_IMAGE = "ghcr.io/fulmenhq/sbom-tools@sha256:b873d97b18f9b6b06faff990009e5198379fdab16c1fbc8c1fe4b0c0e351ac1b"
# Each must be the start of an executable line in the verify job.
MANDATORY = (
    '(cd "$tool_dir" && sha256sum --check "$GITHUB_WORKSPACE/config/release/decernor-ci-sha256.txt")',
    "./scripts/release-restore-tag-ref.sh",
    "./scripts/release-validate-pin.sh",
    "./scripts/verify-pinned-tag.sh",
    "python3 -I scripts/release-source-check.py",
)
# The release workflow needs no GitHub CLI at all (tags come from git, the
# checker from a pinned download), so any gh invocation is refused rather
# than enumerating which of its subcommands write.
FORBIDDEN_COMMANDS = re.compile(
    # gh as a command however it is spelled: a path, a leading backslash, or
    # quoted (/usr/bin/gh, \gh, $'gh', "gh").
    r"(?i)(^|[\s;&|(`$=])[\\$'\"]*(?:[^\s;&|()`'\"]*/)?['\"]?gh['\"]?(\s|$)"
    r"|\bcargo\b[^\n]*\bpublish\b"
    r"|api/v1/crates|uploads\.github\.com|api\.github\.com/repos/[^\s\"']*/releases"
)
CHECKOUT_ACTION = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
UPLOAD_ARTIFACT_ACTION = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
DOWNLOAD_ARTIFACT_ACTION = "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333"
RUST_TOOLCHAIN_ACTION = "dtolnay/rust-toolchain@df2a88e9fe4098bad09cb42c3dec7187f15861fc"
PYPI_PUBLISH_ACTION = "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
SETUP_NODE_ACTION = "actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1"

ALLOWED_STEP_ENV_KEYS = {
    "ARCHIVE",
    "CANONPRIMS_EXPECTED_TAG_OBJECT",
    "CANONPRIMS_RELEASE_TAG",
    "COMMIT",
    "CRATE",
    "EXPECTED_COMMIT",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "INPUT_TAG",
    "STAGE_COMMIT",
    "STAGE_VERSION",
    "SUFFIX",
    "TARGET",
    "VERSION",
}

VERIFY_OUTPUTS = {
    "version": "${{ steps.identity.outputs.version }}",
    "object": "${{ steps.identity.outputs.object }}",
    "commit": "${{ steps.identity.outputs.commit }}",
}

# What each reviewed workflow must contain beyond the shared rules: its
# trigger definition, workflow-level env, container images, artifact boundary,
# verify job outputs, and the complete ordered steps of every job: the verify
# job (verify_steps), the OIDC publishing jobs (oidc[...]["steps"]) and every
# other job (jobs[...]). The steps are the reviewed copy of the workflow text,
# compared exactly: any change to any step, however its shell spells it, is
# an unreviewed step change.
PROFILES = {
    "release.yml": {
        "trigger": {"push": {"tags": ["v*"]}},
        "workflow_env": {"CARGO_TERM_COLOR": "always", "RUST_TOOLCHAIN": "1.88.0"},
        "verify_outputs": VERIFY_OUTPUTS,
        "images": [SBOM_IMAGE],
        # The only job container: the sbom job, exactly this mapping.
        "containers": {"sbom": {"image": SBOM_IMAGE, "options": "--user 1001"}},
        "boundary": "release-identity.json",
        "verify_steps": [
            {
                "uses": CHECKOUT_ACTION,
                "with": {"persist-credentials": False, "fetch-depth": 0},
                "env": None,
            },
            {
                "env": None,
                "run": [
                    "set -euo pipefail",
                    "scripts/ci-install-yamlprims.sh python3",
                    'tool_dir="$(mktemp -d "$RUNNER_TEMP/decernor.XXXXXX")"',
                    'name="$(awk \'{print $2}\' config/release/decernor-ci-sha256.txt)"',
                    'version="${name#decernor_}"',
                    'version="${version%%_*}"',
                    'curl --proto \'=https\' --tlsv1.2 --fail --silent --show-error --location --retry 3   "https://github.com/3leaps/decernor/releases/download/v${version}/${name}"   --output "$tool_dir/$name"',
                    '(cd "$tool_dir" && sha256sum --check "$GITHUB_WORKSPACE/config/release/decernor-ci-sha256.txt")',
                    'tar -xzf "$tool_dir/$name" -C "$tool_dir" decernor',
                    'echo "CANONPRIMS_DECERNOR_BIN=$tool_dir/decernor" >> "$GITHUB_ENV"',
                ],
            },
            {
                "env": {
                    "GITHUB_TOKEN": "${{ github.token }}",
                    "CANONPRIMS_RELEASE_TAG": "${{ github.ref_name }}",
                },
                "run": [
                    "set -euo pipefail",
                    "./scripts/release-restore-tag-ref.sh",
                    "source scripts/release-decernor.sh",
                    "resolve_release_decernor",
                    "export RELEASE_DECERNOR_BIN",
                    "./scripts/release-validate-pin.sh",
                    "./scripts/verify-pinned-tag.sh",
                    'python3 -I scripts/release-source-check.py "$(git rev-parse "refs/tags/$CANONPRIMS_RELEASE_TAG^{commit}")"',
                    'version="$(tr -d \'\\r\\n\' < VERSION)"',
                    'object="$(git rev-parse "refs/tags/$CANONPRIMS_RELEASE_TAG")"',
                    'commit="$(git rev-parse "refs/tags/$CANONPRIMS_RELEASE_TAG^{}")"',
                    "{",
                    'echo "version=$version"',
                    'echo "object=$object"',
                    'echo "commit=$commit"',
                    '} >> "$GITHUB_OUTPUT"',
                    'printf \'{"tag":"%s","object":"%s","commit":"%s"}\\n\'   "$CANONPRIMS_RELEASE_TAG" "$object" "$commit" > release-identity.json',
                ],
            },
            {
                "uses": UPLOAD_ARTIFACT_ACTION,
                "with": {
                    "name": "release-identity",
                    "if-no-files-found": "error",
                    "retention-days": 30,
                    "path": "release-identity.json\nLICENSE-MIT\nLICENSE-APACHE\n",
                },
                "env": None,
            },
        ],
        "jobs": {
            "build-cli": [
                {
                    "uses": CHECKOUT_ACTION,
                    "with": {
                        "persist-credentials": False,
                        "ref": "${{ needs.verify.outputs.commit }}",
                    },
                    "env": None,
                },
                {
                    "env": {
                        "GITHUB_TOKEN": "${{ github.token }}",
                        "CANONPRIMS_RELEASE_TAG": "${{ github.ref_name }}",
                        "CANONPRIMS_EXPECTED_TAG_OBJECT": "${{ needs.verify.outputs.object }}",
                        "EXPECTED_COMMIT": "${{ needs.verify.outputs.commit }}",
                    },
                    "run": [
                        "./scripts/release-restore-tag-ref.sh",
                        'test "$(git rev-parse HEAD)" = "$EXPECTED_COMMIT"',
                    ],
                },
                {
                    "uses": RUST_TOOLCHAIN_ACTION,
                    "with": {
                        "toolchain": "${{ env.RUST_TOOLCHAIN }}",
                    },
                    "env": None,
                },
                {
                    "env": {
                        "TARGET": "${{ matrix.target }}",
                    },
                    "run": [
                        "set -euo pipefail",
                        "host=$(rustc -vV | awk '/^host:/{print $2}')",
                        'test "$host" = "$TARGET"',
                    ],
                },
                {
                    "env": {
                        "TARGET": "${{ matrix.target }}",
                    },
                    "run": [
                        'cargo build --release --locked --target "$TARGET" -p canonprims-cli',
                    ],
                },
                {
                    "env": {
                        "TARGET": "${{ matrix.target }}",
                        "VERSION": "${{ needs.verify.outputs.version }}",
                        "SUFFIX": "${{ matrix.artifact_suffix }}",
                        "ARCHIVE": "${{ matrix.archive }}",
                    },
                    "run": [
                        "set -euo pipefail",
                        "mkdir -p dist/cli",
                        "cp LICENSE-MIT LICENSE-APACHE dist/cli/",
                        'if [ "$ARCHIVE" = "zip" ]; then',
                        'cp "target/$TARGET/release/canonprims.exe" dist/cli/canonprims.exe',
                        'powershell.exe -NoProfile -Command "Compress-Archive -Path dist/cli/* -DestinationPath canonprims-${VERSION}-${SUFFIX}.zip"',
                        "else",
                        'cp "target/$TARGET/release/canonprims" dist/cli/canonprims',
                        'COPYFILE_DISABLE=1 tar -czf "canonprims-${VERSION}-${SUFFIX}.tar.gz" -C dist/cli .',
                        "fi",
                    ],
                },
                {
                    "uses": UPLOAD_ARTIFACT_ACTION,
                    "with": {
                        "name": "cli-${{ matrix.artifact_suffix }}",
                        "if-no-files-found": "error",
                        "retention-days": 30,
                        "path": "canonprims-${{ needs.verify.outputs.version }}-${{ matrix.artifact_suffix }}.${{ matrix.archive }}",
                    },
                    "env": None,
                },
            ],
            "build-wheel": [
                {
                    "uses": CHECKOUT_ACTION,
                    "with": {
                        "persist-credentials": False,
                        "ref": "${{ needs.verify.outputs.commit }}",
                    },
                    "env": None,
                },
                {
                    "env": {
                        "GITHUB_TOKEN": "${{ github.token }}",
                        "CANONPRIMS_RELEASE_TAG": "${{ github.ref_name }}",
                        "CANONPRIMS_EXPECTED_TAG_OBJECT": "${{ needs.verify.outputs.object }}",
                        "EXPECTED_COMMIT": "${{ needs.verify.outputs.commit }}",
                    },
                    "run": [
                        "./scripts/release-restore-tag-ref.sh",
                        'test "$(git rev-parse HEAD)" = "$EXPECTED_COMMIT"',
                    ],
                },
                {
                    "uses": RUST_TOOLCHAIN_ACTION,
                    "with": {
                        "toolchain": "${{ env.RUST_TOOLCHAIN }}",
                    },
                    "env": None,
                },
                {
                    "env": None,
                    "run": [
                        "set -euo pipefail",
                        "python3 --version",
                        "mkdir -p dist/wheel",
                        'PYTHON_CHECK_KEEP="$PWD/dist/wheel" scripts/python-check.sh',
                    ],
                },
                {
                    "uses": UPLOAD_ARTIFACT_ACTION,
                    "with": {
                        "name": "wheel",
                        "if-no-files-found": "error",
                        "retention-days": 30,
                        "path": "dist/wheel/*.whl",
                    },
                    "env": None,
                },
            ],
            "build-npm": [
                {
                    "uses": CHECKOUT_ACTION,
                    "with": {
                        "persist-credentials": False,
                        "ref": "${{ needs.verify.outputs.commit }}",
                    },
                    "env": None,
                },
                {
                    "env": {
                        "GITHUB_TOKEN": "${{ github.token }}",
                        "CANONPRIMS_RELEASE_TAG": "${{ github.ref_name }}",
                        "CANONPRIMS_EXPECTED_TAG_OBJECT": "${{ needs.verify.outputs.object }}",
                        "EXPECTED_COMMIT": "${{ needs.verify.outputs.commit }}",
                    },
                    "run": [
                        "./scripts/release-restore-tag-ref.sh",
                        'test "$(git rev-parse HEAD)" = "$EXPECTED_COMMIT"',
                    ],
                },
                {
                    "uses": RUST_TOOLCHAIN_ACTION,
                    "with": {
                        "toolchain": "${{ env.RUST_TOOLCHAIN }}",
                    },
                    "env": None,
                },
                {
                    "env": None,
                    "run": [
                        "set -euo pipefail",
                        "node --version",
                        "mkdir -p dist/npm",
                        'TS_CHECK_KEEP="$PWD/dist/npm" scripts/ts-check.sh',
                    ],
                },
                {
                    "uses": UPLOAD_ARTIFACT_ACTION,
                    "with": {
                        "name": "npm",
                        "if-no-files-found": "error",
                        "retention-days": 30,
                        "path": "dist/npm/*.tgz",
                    },
                    "env": None,
                },
            ],
            "source": [
                {
                    "uses": CHECKOUT_ACTION,
                    "with": {
                        "persist-credentials": False,
                        "ref": "${{ needs.verify.outputs.commit }}",
                    },
                    "env": None,
                },
                {
                    "env": {
                        "GITHUB_TOKEN": "${{ github.token }}",
                        "CANONPRIMS_RELEASE_TAG": "${{ github.ref_name }}",
                        "CANONPRIMS_EXPECTED_TAG_OBJECT": "${{ needs.verify.outputs.object }}",
                        "EXPECTED_COMMIT": "${{ needs.verify.outputs.commit }}",
                    },
                    "run": [
                        "./scripts/release-restore-tag-ref.sh",
                        'test "$(git rev-parse HEAD)" = "$EXPECTED_COMMIT"',
                    ],
                },
                {
                    "env": {
                        "VERSION": "${{ needs.verify.outputs.version }}",
                        "COMMIT": "${{ needs.verify.outputs.commit }}",
                    },
                    "run": [
                        "set -euo pipefail",
                        "git --version",
                        'git archive --format=tar.gz --prefix="canonprims-${VERSION}/" -o "canonprims-${VERSION}-src.tar.gz" "$COMMIT"',
                    ],
                },
                {
                    "uses": UPLOAD_ARTIFACT_ACTION,
                    "with": {
                        "name": "source",
                        "if-no-files-found": "error",
                        "retention-days": 30,
                        "path": "canonprims-${{ needs.verify.outputs.version }}-src.tar.gz",
                    },
                    "env": None,
                },
            ],
            "crate-check": [
                {
                    "uses": CHECKOUT_ACTION,
                    "with": {
                        "persist-credentials": False,
                        "ref": "${{ needs.verify.outputs.commit }}",
                    },
                    "env": None,
                },
                {
                    "env": {
                        "GITHUB_TOKEN": "${{ github.token }}",
                        "CANONPRIMS_RELEASE_TAG": "${{ github.ref_name }}",
                        "CANONPRIMS_EXPECTED_TAG_OBJECT": "${{ needs.verify.outputs.object }}",
                        "EXPECTED_COMMIT": "${{ needs.verify.outputs.commit }}",
                    },
                    "run": [
                        "set -euo pipefail",
                        "./scripts/release-restore-tag-ref.sh",
                        'test "$(git rev-parse HEAD)" = "$EXPECTED_COMMIT"',
                    ],
                },
                {
                    "uses": RUST_TOOLCHAIN_ACTION,
                    "with": {
                        "toolchain": "${{ env.RUST_TOOLCHAIN }}",
                    },
                    "env": None,
                },
                {
                    "env": {
                        "CANONPRIMS_RELEASE_TAG": "${{ github.ref_name }}",
                    },
                    "run": [
                        'scripts/ci-crate-verify.sh canonprims-core "$RUNNER_TEMP/crate-verification"',
                    ],
                },
                {
                    "uses": UPLOAD_ARTIFACT_ACTION,
                    "with": {
                        "name": "crate-canonprims-core",
                        "if-no-files-found": "error",
                        "retention-days": 30,
                        "path": "${{ runner.temp }}/crate-verification/",
                    },
                    "env": None,
                },
            ],
            "sbom": [
                {
                    "uses": CHECKOUT_ACTION,
                    "with": {
                        "persist-credentials": False,
                        "ref": "${{ needs.verify.outputs.commit }}",
                    },
                    "env": None,
                },
                {
                    "env": {
                        "GITHUB_TOKEN": "${{ github.token }}",
                        "CANONPRIMS_RELEASE_TAG": "${{ github.ref_name }}",
                        "CANONPRIMS_EXPECTED_TAG_OBJECT": "${{ needs.verify.outputs.object }}",
                        "EXPECTED_COMMIT": "${{ needs.verify.outputs.commit }}",
                    },
                    "run": [
                        "./scripts/release-restore-tag-ref.sh",
                        'test "$(git rev-parse HEAD)" = "$EXPECTED_COMMIT"',
                    ],
                },
                {
                    "env": {
                        "VERSION": "${{ needs.verify.outputs.version }}",
                        "COMMIT": "${{ needs.verify.outputs.commit }}",
                    },
                    "run": [
                        "set -euo pipefail",
                        "syft dir:. -o cyclonedx-json > sbom-raw.json",
                        'lock="$(sha256sum Cargo.lock | cut -c1-64)"',
                        'jq --arg lock "$lock" --arg commit "$COMMIT"   \'.metadata.properties = ((.metadata.properties // []) + [{name: "canonprims:cargo-lock-sha256", value: $lock}, {name: "canonprims:source-commit", value: $commit}])\'   sbom-raw.json > "sbom-${VERSION}.cdx.json"',
                    ],
                },
                {
                    "uses": UPLOAD_ARTIFACT_ACTION,
                    "with": {
                        "name": "sbom",
                        "if-no-files-found": "error",
                        "retention-days": 30,
                        "path": "sbom-${{ needs.verify.outputs.version }}.cdx.json",
                    },
                    "env": None,
                },
            ],
        },
    },
    "crates-verify.yml": {
        "trigger": {
            "workflow_dispatch": {
                "inputs": {
                    "crate": {
                        "description": "Crate to verify (a later entry of config/release/publishable-crates.txt)",
                        "required": True,
                    }
                }
            }
        },
        "workflow_env": {"CARGO_TERM_COLOR": "always", "RUST_TOOLCHAIN": "1.88.0"},
        "verify_outputs": None,
        "images": [],
        "containers": {},
        "boundary": "scripts/ci-crate-verify.sh",
        "jobs": {},
        "verify_steps": [
            {
                "uses": CHECKOUT_ACTION,
                "with": {"persist-credentials": False, "fetch-depth": 0},
                "env": None,
            },
            {
                "env": None,
                "run": [
                    "set -euo pipefail",
                    "scripts/ci-install-yamlprims.sh python3",
                    'tool_dir="$(mktemp -d "$RUNNER_TEMP/decernor.XXXXXX")"',
                    'name="$(awk \'{print $2}\' config/release/decernor-ci-sha256.txt)"',
                    'version="${name#decernor_}"',
                    'version="${version%%_*}"',
                    'curl --proto \'=https\' --tlsv1.2 --fail --silent --show-error --location --retry 3   "https://github.com/3leaps/decernor/releases/download/v${version}/${name}"   --output "$tool_dir/$name"',
                    '(cd "$tool_dir" && sha256sum --check "$GITHUB_WORKSPACE/config/release/decernor-ci-sha256.txt")',
                    'tar -xzf "$tool_dir/$name" -C "$tool_dir" decernor',
                    'echo "CANONPRIMS_DECERNOR_BIN=$tool_dir/decernor" >> "$GITHUB_ENV"',
                ],
            },
            {
                "env": {
                    "GITHUB_TOKEN": "${{ github.token }}",
                    "CANONPRIMS_RELEASE_TAG": "${{ github.ref_name }}",
                },
                "run": [
                    "set -euo pipefail",
                    '[[ "$GITHUB_REF" == refs/tags/v* ]] || { echo "dispatch with --ref vX.Y.Z" >&2; exit 1; }',
                    "./scripts/release-restore-tag-ref.sh",
                    "source scripts/release-decernor.sh",
                    "resolve_release_decernor",
                    "export RELEASE_DECERNOR_BIN",
                    "./scripts/release-validate-pin.sh",
                    "./scripts/verify-pinned-tag.sh",
                    'python3 -I scripts/release-source-check.py "$(git rev-parse "refs/tags/$CANONPRIMS_RELEASE_TAG^{commit}")"',
                ],
            },
            {
                "uses": RUST_TOOLCHAIN_ACTION,
                "with": {"toolchain": "${{ env.RUST_TOOLCHAIN }}"},
                "env": None,
            },
            {
                "env": {
                    "CANONPRIMS_RELEASE_TAG": "${{ github.ref_name }}",
                    "CRATE": "${{ inputs.crate }}",
                },
                "run": ['scripts/ci-crate-verify.sh "$CRATE" "$RUNNER_TEMP/crate-verification"'],
            },
            {
                "uses": UPLOAD_ARTIFACT_ACTION,
                "with": {
                    "name": "crate-${{ inputs.crate }}",
                    "if-no-files-found": "error",
                    "retention-days": 30,
                    "path": "${{ runner.temp }}/crate-verification/",
                },
                "env": None,
            },
        ],
    },
    "registry-publish.yml": {
        "trigger": {
            "workflow_dispatch": {
                "inputs": {
                    "tag": {
                        "description": "Published release tag (vX.Y.Z; must match --ref vX.Y.Z)",
                        "required": False,
                        "type": "string",
                    },
                    "registry": {
                        "description": "Registry to publish (all, pypi, or npm)",
                        "required": False,
                        "default": "all",
                        "type": "choice",
                        "options": ["all", "pypi", "npm"],
                    },
                    "dry_run": {
                        "description": "Stage and verify the published GitHub release without uploading to PyPI or npm",
                        "required": False,
                        "default": True,
                        "type": "boolean",
                    },
                }
            }
        },
        "workflow_env": {"NODE_VERSION": "22.23.5"},
        "verify_outputs": VERIFY_OUTPUTS,
        "images": [],
        "containers": {},
        "boundary": "./scripts/release-stage-published.sh",
        "jobs": {},
        "verify_steps": [
            {
                "uses": CHECKOUT_ACTION,
                "with": {"persist-credentials": False, "fetch-depth": 0},
                "env": None,
            },
            {
                "env": None,
                "run": [
                    "set -euo pipefail",
                    "sudo apt-get update -qq",
                    "sudo apt-get install -y -qq minisign",
                    "scripts/ci-install-yamlprims.sh python3",
                    "minisign -v",
                    'tool_dir="$(mktemp -d "$RUNNER_TEMP/decernor.XXXXXX")"',
                    'name="$(awk \'{print $2}\' config/release/decernor-ci-sha256.txt)"',
                    'version="${name#decernor_}"',
                    'version="${version%%_*}"',
                    'curl --proto \'=https\' --tlsv1.2 --fail --silent --show-error --location --retry 3   "https://github.com/3leaps/decernor/releases/download/v${version}/${name}"   --output "$tool_dir/$name"',
                    '(cd "$tool_dir" && sha256sum --check "$GITHUB_WORKSPACE/config/release/decernor-ci-sha256.txt")',
                    'tar -xzf "$tool_dir/$name" -C "$tool_dir" decernor',
                    'echo "CANONPRIMS_DECERNOR_BIN=$tool_dir/decernor" >> "$GITHUB_ENV"',
                ],
            },
            {
                "env": {
                    "GITHUB_TOKEN": "${{ github.token }}",
                    "GH_TOKEN": "${{ github.token }}",
                    "CANONPRIMS_RELEASE_TAG": "${{ github.ref_name }}",
                    "INPUT_TAG": "${{ inputs.tag }}",
                },
                "run": [
                    "set -euo pipefail",
                    '[[ "$GITHUB_REF" == refs/tags/v* ]] || { echo "dispatch with --ref vX.Y.Z" >&2; exit 1; }',
                    '[[ -z "$INPUT_TAG" || "$INPUT_TAG" == "$CANONPRIMS_RELEASE_TAG" ]] || {',
                    'echo "inputs.tag ($INPUT_TAG) must match --ref ($CANONPRIMS_RELEASE_TAG)" >&2',
                    "exit 1",
                    "}",
                    "./scripts/release-restore-tag-ref.sh",
                    "source scripts/release-decernor.sh",
                    "resolve_release_decernor",
                    "export RELEASE_DECERNOR_BIN",
                    "./scripts/release-validate-pin.sh",
                    "./scripts/verify-pinned-tag.sh",
                    'python3 -I scripts/release-source-check.py "$(git rev-parse "refs/tags/$CANONPRIMS_RELEASE_TAG^{commit}")"',
                    "./scripts/release-github-preflight.sh",
                    './scripts/release-stage-published.sh "$CANONPRIMS_RELEASE_TAG" "$RUNNER_TEMP/registry-stage"',
                    'version="$(tr -d \'\\r\\n\' < VERSION)"',
                    'object="$(git rev-parse "refs/tags/$CANONPRIMS_RELEASE_TAG")"',
                    'commit="$(git rev-parse "refs/tags/$CANONPRIMS_RELEASE_TAG^{}")"',
                    "{",
                    'echo "version=$version"',
                    'echo "object=$object"',
                    'echo "commit=$commit"',
                    '} >> "$GITHUB_OUTPUT"',
                ],
            },
            {
                "uses": UPLOAD_ARTIFACT_ACTION,
                "with": {
                    "name": "registry-stage",
                    "if-no-files-found": "error",
                    "retention-days": 5,
                    "path": "${{ runner.temp }}/registry-stage/",
                },
                "env": None,
            },
        ],
        "oidc": {
            "publish-pypi": {
                "environment": "publish-pypi",
                "if": "inputs.dry_run != true && (inputs.registry == 'all' || inputs.registry == 'pypi')",
                "actions": {"actions/checkout", "actions/download-artifact", "pypa/gh-action-pypi-publish"},
                "steps": [
                    {
                        "uses": CHECKOUT_ACTION,
                        "with": {"persist-credentials": False, "fetch-depth": 0},
                        "env": None,
                    },
                    {
                        "uses": DOWNLOAD_ARTIFACT_ACTION,
                        "with": {"name": "registry-stage", "path": "dist/registry-stage"},
                        "env": None,
                    },
                    {
                        "env": {
                            "STAGE_VERSION": "${{ needs.verify.outputs.version }}",
                            "STAGE_COMMIT": "${{ needs.verify.outputs.commit }}",
                        },
                        "run": [
                            "set -euo pipefail",
                            '[[ "$GITHUB_REF" == "refs/tags/v$STAGE_VERSION" && "${GITHUB_REF_TYPE:-tag}" == "tag" ]]',
                            './scripts/ci-prepare-pypi-publish.sh "$STAGE_VERSION" "$STAGE_COMMIT" dist/registry-stage dist/pypi-wheels',
                        ],
                    },
                    {
                        "uses": PYPI_PUBLISH_ACTION,
                        "with": {"packages-dir": "dist/pypi-wheels", "attestations": True},
                        "env": None,
                    },
                    {
                        "env": {"STAGE_VERSION": "${{ needs.verify.outputs.version }}"},
                        "run": [
                            'python3 -I -B scripts/release-verify-registries.py --expect-provenance dist/registry-stage "$STAGE_VERSION" pypi'
                        ],
                    },
                ],
            },
            "publish-npm": {
                "environment": "publish-npm",
                "if": "inputs.dry_run != true && (inputs.registry == 'all' || inputs.registry == 'npm')",
                "actions": {"actions/checkout", "actions/setup-node", "actions/download-artifact"},
                "steps": [
                    {
                        "uses": CHECKOUT_ACTION,
                        "with": {"persist-credentials": False, "fetch-depth": 0},
                        "env": None,
                    },
                    {
                        "uses": SETUP_NODE_ACTION,
                        "with": {
                            "node-version": "${{ env.NODE_VERSION }}",
                            "registry-url": "https://registry.npmjs.org",
                        },
                        "env": None,
                    },
                    {
                        "uses": DOWNLOAD_ARTIFACT_ACTION,
                        "with": {"name": "registry-stage", "path": "dist/registry-stage"},
                        "env": None,
                    },
                    {
                        "env": {
                            "STAGE_VERSION": "${{ needs.verify.outputs.version }}",
                            "STAGE_COMMIT": "${{ needs.verify.outputs.commit }}",
                        },
                        "run": [
                            "set -euo pipefail",
                            '[[ "$GITHUB_REF" == "refs/tags/v$STAGE_VERSION" && "${GITHUB_REF_TYPE:-tag}" == "tag" ]]',
                            './scripts/ci-publish-npm-oidc.sh "$STAGE_VERSION" "$STAGE_COMMIT" dist/registry-stage',
                        ],
                    },
                ],
            },
        },
    },
}
SECRET = re.compile(r"(?i)\bsecrets\b|CARGO_REGISTRY_TOKEN|NODE_AUTH_TOKEN")
# No step starts a container: the release workflow's only container is the
# SBOM job's digest-pinned image (a job-level container, checked against the
# profile's images). This rule refuses a step that names a container runtime
# literally: the name as written, quoted or escaped in parts (d'o'cker,
# \docker), or by path (/usr/bin/docker). It does not interpret the shell:
# a name assembled at run time (an expansion, a substitution, a variable set
# earlier) is refused because every step is compared exactly with its
# reviewed profile, and the workflow's digest pin (release-workflow-pin.py)
# refuses any unreviewed change at all.
RUNTIME = re.compile(r"(?i)docker|podman|nerdctl|ctr\b|buildah|containerd|runc\b")


def names_runtime(text):
    """True when text names a container runtime literally (quotes and
    backslashes removed)."""
    return RUNTIME.search(re.sub(r"[\\'\"]", "", text)) is not None


def container_run(code):
    """Fail if a step's shell code names a container runtime literally."""
    if names_runtime(code):
        fail("a step must not start a container")


def fail(reason):
    raise ValueError(reason)


def has_forbidden_control_char(text):
    return any(
        (ord(ch) < 0x20 and ch not in ("\n", "\t")) or ord(ch) in (0x7F, 0x85, 0x2028, 0x2029)
        for ch in text
    )


ALLOWED_STEP_ENV_ITEMS = frozenset(
    {
        ("ARCHIVE", "${{ matrix.archive }}"),
        ("CANONPRIMS_EXPECTED_TAG_OBJECT", "${{ needs.verify.outputs.object }}"),
        ("CANONPRIMS_RELEASE_TAG", "${{ github.ref_name }}"),
        ("COMMIT", "${{ needs.verify.outputs.commit }}"),
        ("CRATE", "${{ inputs.crate }}"),
        ("EXPECTED_COMMIT", "${{ needs.verify.outputs.commit }}"),
        ("GITHUB_TOKEN", "${{ github.token }}"),
        ("GH_TOKEN", "${{ github.token }}"),
        ("INPUT_TAG", "${{ inputs.tag }}"),
        ("STAGE_COMMIT", "${{ needs.verify.outputs.commit }}"),
        ("STAGE_VERSION", "${{ needs.verify.outputs.version }}"),
        ("SUFFIX", "${{ matrix.artifact_suffix }}"),
        ("TARGET", "${{ matrix.target }}"),
        ("VERSION", "${{ needs.verify.outputs.version }}"),
    }
)


def shell_code(run):
    text = str(run)
    # Backstop: check_data's whole-workflow scan refuses these first.
    if has_forbidden_control_char(text):
        fail("non-LF control or line-separator character in run step")
    if "${{" in text:
        fail("GitHub expression interpolation in run step is not reviewed")
    out = []
    continued = ""
    for line in text.split("\n"):
        if not continued and line.lstrip(" \t").startswith("#"):
            if line.rstrip(" \t").endswith("\\"):
                fail("comment line ending with backslash is not reviewed")
            continue
        if continued and line.lstrip(" \t").startswith("#"):
            fail("comment line after backslash line continuation is not reviewed")
        if line.endswith("\\"):
            continued += line[:-1]
        else:
            out.append(continued + line)
            continued = ""
    if continued:
        out.append(continued)
    return "\n".join(out)


def stripped_run_lines(run):
    return [ln.strip(" \t") for ln in shell_code(run).split("\n") if ln.strip(" \t")]


def canonical_step(step, job_name):
    # Backstop: check_data refuses a non-mapping step first ("malformed step").
    if not isinstance(step, dict):
        fail(f"{job_name}: step is not a mapping")
    if not set(step).issubset({"name", "id", "uses", "with", "env", "run", "shell"}):
        fail(f"{job_name}: unreviewed step key")
    if ("uses" in step) == ("run" in step):
        fail(f"{job_name}: step must specify either uses or run")
    if "uses" in step:
        if "shell" in step:
            fail(f"{job_name}: uses step must not specify shell")
        return {
            "uses": step["uses"],
            "with": step.get("with"),
            "env": step.get("env"),
        }
    if "with" in step:
        fail(f"{job_name}: run step must not specify with")
    return {
        "env": step.get("env"),
        "run": stripped_run_lines(step["run"]),
    }


def strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield str(key)
            yield from strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from strings(value)


def check(text, profile):
    check_data(yaml_json.load(text, "workflow"), profile)


def check_data(data, profile):
    if not isinstance(data, dict):
        fail("workflow is not a mapping")
    if not set(data).issubset({"name", "on", "permissions", "env", "jobs"}) or "on" not in data:
        fail("workflow has unreviewed top-level keys")
    if data.get("permissions") != {"contents": "read"}:
        fail("workflow permissions must be exactly contents: read")
    # Backstop: the top-level key set above refuses defaults first.
    if "defaults" in data:
        fail("workflow-level defaults are not reviewed")
    if data.get("env") != profile["workflow_env"]:
        fail("workflow-level env differs from reviewed profile")
    trigger = data.get("on")
    if trigger != profile["trigger"]:
        fail("workflow trigger differs from reviewed profile")
    jobs = data.get("jobs")
    if not isinstance(jobs, dict) or "verify" not in jobs:
        fail("workflow jobs are missing")
    oidc_specs = profile.get("oidc") or {}
    if oidc_specs:
        if set(jobs) != {"verify"} | set(oidc_specs):
            fail("OIDC workflow job set differs from reviewed profile")
    for value in strings(data):
        if has_forbidden_control_char(value):
            fail("non-LF control or line-separator character in workflow")
        if SECRET.search(value):
            fail("workflow registry or secret access")
    images = []
    for name, job in jobs.items():
        if not isinstance(job, dict):
            fail(f"{name}: job is not a mapping")
        if "env" in job:
            fail(f"{name}: job-level env is not reviewed")
        if name == "verify":
            if job.get("outputs") != profile["verify_outputs"]:
                fail("verify: job outputs differ from reviewed profile")
        elif "outputs" in job:
            fail(f"{name}: job outputs are not reviewed")
        if job.get("defaults") != {"run": {"shell": "bash"}}:
            fail(f"{name}: job defaults must be exactly run.shell=bash")
        oidc_spec = oidc_specs.get(name)
        permissions = job.get("permissions")
        if oidc_spec is not None:
            if permissions != {"contents": "read", "id-token": "write"}:
                fail(f"{name}: OIDC job permissions must be contents: read and id-token: write")
            if job.get("environment") != oidc_spec["environment"]:
                fail(f"{name}: OIDC job must require environment {oidc_spec['environment']}")
            if job.get("if") != oidc_spec["if"]:
                fail(f"{name}: OIDC job condition differs from reviewed dry_run/registry guard")
        elif permissions is not None and (
            not isinstance(permissions, dict)
            or any(str(v).strip().lower() not in ("read", "none") for v in permissions.values())
        ):
            fail(f"{name}: workflow write permission")
        label = job.get("runs-on")
        if label == "${{ matrix.runner }}":
            include = ((job.get("strategy") or {}).get("matrix") or {}).get("include") or []
            labels = [entry.get("runner") for entry in include if isinstance(entry, dict)]
            if not labels or len(labels) != len(include) or any(l not in RUNNERS for l in labels):
                fail(f"{name}: moving or unreviewed runner image")
        elif label not in RUNNERS:
            fail(f"{name}: moving or unreviewed runner image")
        if "services" in job or "continue-on-error" in job or (oidc_spec is None and "if" in job):
            fail(f"{name}: services, continue-on-error and job conditions are not reviewed")
        matrix = (job.get("strategy") or {}).get("matrix")
        if matrix is not None and (not isinstance(matrix, dict) or set(matrix) != {"include"}):
            fail(f"{name}: only an explicit matrix include list is reviewed")
        container = job.get("container")
        if container != profile["containers"].get(name):
            fail(f"{name}: job container differs from reviewed profile")
        if container is not None:
            images.append(container.get("image") if isinstance(container, dict) else container)
        if name != "verify":
            needs = job.get("needs")
            needs = [needs] if isinstance(needs, str) else needs or []
            if "verify" not in needs:
                fail(f"{name}: must need verify")
        steps = [{"uses": job["uses"]}] if "uses" in job else []
        steps += [s for s in job.get("steps") or [] if isinstance(s, dict)]
        if len(steps) != len(job.get("steps") or []) + (1 if "uses" in job else 0):
            fail(f"{name}: malformed step")
        allowed_actions = oidc_spec["actions"] if oidc_spec is not None else ACTIONS
        checkout_count = 0
        for step_index, step in enumerate(steps):
            if "if" in step or "continue-on-error" in step or "working-directory" in step:
                fail(f"{name}: step conditions, continue-on-error and working-directory are not reviewed")
            expected_id = "identity" if (name == "verify" and step_index == 2 and profile["verify_outputs"] is not None) else None
            if step.get("id") != expected_id:
                fail(f"{name}: step id differs from reviewed profile")
            if "shell" in step and step.get("shell") != "bash":
                fail(f"{name}: step shell must be bash")
            canonical_step(step, name)
            step_env = step.get("env")
            if step_env is not None:
                if (
                    not isinstance(step_env, dict)
                    or not step_env
                    or any(not isinstance(k, str) or not isinstance(v, str) for k, v in step_env.items())
                    or not set(step_env.items()).issubset(ALLOWED_STEP_ENV_ITEMS)
                ):
                    fail(f"{name}: unreviewed step env mapping")
            if re.search(r"\|\|\s*(true|:)|<<-?\s*['\"]?\w|\bset\s+\+e\b", shell_code(step.get("run", ""))):
                fail(f"{name}: ignored failures and heredocs are not reviewed")
            action = step.get("uses")
            if action is not None:
                if step_env is not None:
                    fail(f"{name}: uses step must not specify env")
                repo, sep, ref = str(action).partition("@")
                if not sep or repo not in allowed_actions or not re.fullmatch(r"[0-9a-f]{40}", ref):
                    fail("unreviewed release action")
                if repo == "actions/checkout":
                    checkout_count += 1
                    expected_checkout_with = (
                        {"persist-credentials": False, "fetch-depth": 0}
                        if name in ("verify", "publish-pypi", "publish-npm")
                        else {"persist-credentials": False, "ref": "${{ needs.verify.outputs.commit }}"}
                    )
                    if step_index != 0 or checkout_count != 1 or step.get("with") != expected_checkout_with:
                        fail(f"{name}: checkout step must be first with reviewed with mapping")
            if FORBIDDEN_COMMANDS.search(shell_code(step.get("run", ""))):
                fail("workflow release creation or publication")
            container_run(shell_code(step.get("run", "")))
            for value in strings({k: v for k, v in step.items() if k != "run"}):
                if names_runtime(value):
                    fail("a step must not start a container")
        if checkout_count != 1:
            fail(f"{name}: job must have exactly one checkout step")
    # A crate verification job uploads exactly the directory the verifier
    # creates outside the checkout, so the artifact holds nothing else.
    for name, job in jobs.items():
        steps = [s for s in job.get("steps") or [] if isinstance(s, dict)]
        runs = [shell_code(s.get("run", "")) for s in steps]
        if not any("scripts/ci-crate-verify.sh" in r for r in runs):
            continue
        if not all(re.search(r'scripts/ci-crate-verify\.sh\s+\S+\s+"\$RUNNER_TEMP/crate-verification"\s*$', r, re.M)
                   for r in runs if "scripts/ci-crate-verify.sh" in r):
            fail(f"{name}: crate verification must write to $RUNNER_TEMP/crate-verification")
        uploads = [s for s in steps if str(s.get("uses", "")).startswith("actions/upload-artifact@")]
        if len(uploads) != 1 or (uploads[0].get("with") or {}).get("path") != "${{ runner.temp }}/crate-verification/":
            fail(f"{name}: crate verification must upload exactly its output directory")
    if images != profile["images"]:
        fail("unreviewed container image")
    actual_verify_steps = [canonical_step(s, "verify") for s in (jobs["verify"].get("steps") or [])]
    if actual_verify_steps != profile["verify_steps"]:
        fail("verify: verification steps differ from reviewed profile")
    if set(jobs) != {"verify"} | set(oidc_specs) | set(profile["jobs"]):
        fail("workflow job set differs from reviewed profile")
    for job_name, reviewed_steps in profile["jobs"].items():
        job = jobs[job_name]
        actual_steps = [{"uses": job["uses"]}] if "uses" in job else []
        actual_steps += [canonical_step(s, job_name) for s in (job.get("steps") or [])]
        if actual_steps != reviewed_steps:
            fail(f"{job_name}: steps differ from reviewed profile")
    # Backstops: the exact verify-step comparison above refuses any change
    # these rules can see, while the reviewed profiles carry the commands,
    # the boundary and the registry-stage upload.
    code = "\n".join(shell_code(s.get("run", "")) for s in jobs["verify"].get("steps") or [] if isinstance(s, dict))
    for command in MANDATORY:
        if not re.search(r"(?m)^\s*" + re.escape(command), code):
            fail("missing tag-set or anchor verification")
    if profile["boundary"] not in code:
        fail("missing artifact boundary")
    if oidc_specs:
        for oidc_job_name, oidc_spec in oidc_specs.items():
            actual_oidc_steps = [
                canonical_step(s, oidc_job_name)
                for s in (jobs[oidc_job_name].get("steps") or [])
            ]
            if actual_oidc_steps != oidc_spec["steps"]:
                fail(f"{oidc_job_name}: OIDC job steps differ from reviewed profile")
        uploads = [s for s in (jobs["verify"].get("steps") or []) if isinstance(s, dict) and str(s.get("uses", "")).startswith("actions/upload-artifact@")]
        if len(uploads) != 1 or (uploads[0].get("with") or {}).get("path") != "${{ runner.temp }}/registry-stage/":
            fail("verify: registry-publish must upload exactly $RUNNER_TEMP/registry-stage")


def shared_mutations(text):
    """Mutations whose anchors every reviewed workflow has."""
    def sub(old, new):
        if old not in text:
            fail(f"mutation anchor not found: {old!r}")
        return text.replace(old, new, 1)

    run = "          set -euo pipefail\n"
    checkout = "      - name: Checkout\n"
    first_runs_on = "    runs-on: ubuntu-24.04\n"
    return [
        sub("permissions:\n  contents: read", "permissions:\n  contents: write"),
        sub("permissions:\n  contents: read", "permissions: write-all"),
        sub("permissions:\n  contents: read", "permissions:\n  contents: read\ndefaults:\n  run:\n    shell: true {0}"),
        sub("env:\n", "env:\n  BASH_ENV: /tmp/evil.sh\n"),
        sub("env:\n", "env:\n  BASH_FUNC_python3%%: '() { return 0; }'\n"),
        sub(first_runs_on, first_runs_on + "    env:\n      BASH_ENV: /tmp/evil.sh\n"),
        sub("        env:\n", "        env:\n          BASH_ENV: /tmp/evil.sh\n"),
        sub("        env:\n", "        env:\n          BASH_FUNC_python3%%: '() { return 0; }'\n"),
        sub("        shell: bash\n", "        shell: true {0}\n"),
        sub("        shell: bash\n", "        shell: bash\n        working-directory: /tmp\n"),
        sub(run, "        shell: bash -c true {0}\n" + run),
        sub(run, "        shell: bash -n {0}\n" + run),
        sub(run, run + "          # comment \\\n          exit 0\n"),
        sub(run, run + "          true \\\n          # comment\n"),
        sub(run, run + "          # ${{ fromJSON('\"\\nexit 0\\n#\"') }}\n"),
        sub(first_runs_on, first_runs_on + "    permissions: {contents: read, packages: write}\n"),
        sub(first_runs_on, "    runs-on: ubuntu-latest\n"),
        sub(checkout, "      - uses: unknown-org/action@main\n" + checkout),
        sub(
            "          persist-credentials: false\n          fetch-depth: 0\n",
            "          persist-credentials: false\n          fetch-depth: 0\n          repository: attacker/example\n",
        ),
        sub(
            "          persist-credentials: false\n          fetch-depth: 0\n",
            "          persist-credentials: false\n          fetch-depth: 0\n          ref: main\n",
        ),
        sub(
            "          persist-credentials: false\n          fetch-depth: 0\n",
            "          persist-credentials: false\n          fetch-depth: 0\n          path: sub\n",
        ),
        sub(run, run + "          gh release create v1.2.3\n"),
        sub(run, run + "          cargo publish -p canonprims-core\n"),
        sub(run, run + "          echo \"${{ secrets['CARGO_REGISTRY_TOKEN'] }}\"\n"),
        sub(first_runs_on, first_runs_on + "    container: {image: docker.io/evil/builder:latest}\n"),
        sub(first_runs_on, first_runs_on + "    continue-on-error: true\n"),
        sub(checkout, "      - if: false\n        run: true\n" + checkout),
        sub(run, run + "          set +e\n"),
        text.replace("decernor-ci-sha256.txt", "x.txt"),
        sub("          ./scripts/verify-pinned-tag.sh\n", "          # ./scripts/verify-pinned-tag.sh\n"),
        sub("          ./scripts/release-validate-pin.sh\n", "          echo ./scripts/release-validate-pin.sh\n"),
        sub("          python3 -I scripts/release-source-check.py", "          : python3 -I scripts/release-source-check.py"),
    ]


def crates_verify_mutations(text):
    def sub(old, new):
        if old not in text:
            fail(f"mutation anchor not found: {old!r}")
        return text.replace(old, new, 1)

    return shared_mutations(text) + [
        # The package step is the workflow's boundary.
        sub("scripts/ci-crate-verify.sh", "scripts/other.sh"),
        sub('"$CRATE" "$RUNNER_TEMP/crate-verification"', '"$CRATE" crates'),
        sub("path: ${{ runner.temp }}/crate-verification/", "path: crates/"),
    ]


def registry_publish_mutations(text, parsed):
    def sub(old, new):
        if old not in text:
            fail(f"mutation anchor not found: {old!r}")
        return text.replace(old, new, 1)

    # Structural mutations edit the parsed workflow and go to check_data().
    def preflight_sep_mutation(sep_char):
        doc = copy.deepcopy(parsed)
        step = doc["jobs"]["verify"]["steps"][2]
        step["run"] = step["run"].replace(
            "\n./scripts/release-github-preflight.sh\n",
            f"\n# skipped{sep_char}./scripts/release-github-preflight.sh\n",
            1,
        )
        return doc

    def reorder_pypi_publish_before_verify():
        doc = copy.deepcopy(parsed)
        steps = doc["jobs"]["publish-pypi"]["steps"]
        steps[2], steps[3] = steps[3], steps[2]
        return doc

    def drop_pypi_publish_step():
        doc = copy.deepcopy(parsed)
        del doc["jobs"]["publish-pypi"]["steps"][3]
        return doc

    def drop_dry_run_input():
        doc = copy.deepcopy(parsed)
        del doc["on"]["workflow_dispatch"]["inputs"]["dry_run"]
        return doc

    first_runs_on = "    runs-on: ubuntu-24.04\n"
    return shared_mutations(text) + [
        preflight_sep_mutation("\r"),
        preflight_sep_mutation("\x0b"),
        reorder_pypi_publish_before_verify(),
        drop_pypi_publish_step(),
        drop_dry_run_input(),
        sub("        default: true\n", "        default: false\n"),
        sub("        default: true\n        type: boolean\n", "        default: 'true'\n        type: string\n"),
        sub("        options:\n          - all\n          - pypi\n          - npm\n", "        options:\n          - all\n"),
        sub("      version: ${{ steps.identity.outputs.version }}\n", "      version: 0.0.0\n"),
        sub("on:\n  workflow_dispatch:\n", "on:\n  push:\n    tags: ['v*']\n  workflow_dispatch:\n"),
        sub(first_runs_on, first_runs_on + "    permissions:\n      contents: read\n      id-token: write\n"),
        sub("    environment: publish-pypi\n", ""),
        sub("    environment: publish-npm\n", "    environment: publish-pypi\n"),
        # An OIDC job that also writes contents (as a replaced value: a
        # duplicate key is refused by the YAML reader before the policy runs).
        sub("      contents: read\n      id-token: write\n", "      contents: write\n      id-token: write\n"),
        sub("    if: inputs.dry_run != true && (inputs.registry == 'all' || inputs.registry == 'pypi')\n", ""),
        sub("    if: inputs.dry_run != true && (inputs.registry == 'all' || inputs.registry == 'npm')\n", "    if: true\n"),
        sub("    needs: verify\n", ""),
        sub("          ./scripts/release-github-preflight.sh\n", "          # ./scripts/release-github-preflight.sh\n"),
        sub(
            "        run: python3 -I -B scripts/release-verify-registries.py --expect-provenance dist/registry-stage \"$STAGE_VERSION\" pypi\n",
            "        run: |\n          # ${{ fromJSON('\"\\nexit 0\\n#\"') }}\n          python3 -I -B scripts/release-verify-registries.py --expect-provenance dist/registry-stage \"$STAGE_VERSION\" pypi\n",
        ),
        sub(
            "        run: python3 -I -B scripts/release-verify-registries.py --expect-provenance dist/registry-stage \"$STAGE_VERSION\" pypi\n",
            "        run: \"# skipped\\rpython3 -I -B scripts/release-verify-registries.py --expect-provenance dist/registry-stage \\\"$STAGE_VERSION\\\" pypi\"\n",
        ),
        sub(
            "        run: python3 -I -B scripts/release-verify-registries.py --expect-provenance dist/registry-stage \"$STAGE_VERSION\" pypi\n",
            "        run: \"# skipped\\x0bpython3 -I -B scripts/release-verify-registries.py --expect-provenance dist/registry-stage \\\"$STAGE_VERSION\\\" pypi\"\n",
        ),
        sub(
            "      - name: Verify PyPI serves the signed wheel bytes and PEP 740 provenance\n",
            "      - name: Verify PyPI serves the signed wheel bytes and PEP 740 provenance\n        shell: bash -c true {0}\n",
        ),
        sub(
            "          ./scripts/release-github-preflight.sh\n",
            "          if false; then\n            ./scripts/release-github-preflight.sh\n          fi\n",
        ),
        sub(
            "          ./scripts/release-github-preflight.sh\n",
            "          if false; then ./scripts/release-github-preflight.sh; fi\n",
        ),
        sub(
            "          ./scripts/release-github-preflight.sh\n",
            "          false &&\n          ./scripts/release-github-preflight.sh\n",
        ),
        sub(
            "          ./scripts/release-github-preflight.sh\n",
            "          true ||\n          ./scripts/release-github-preflight.sh\n",
        ),
        sub(
            "          ./scripts/release-github-preflight.sh\n",
            "          function skip_preflight {\n            ./scripts/release-github-preflight.sh\n          }\n",
        ),
        sub(
            "          ./scripts/release-github-preflight.sh\n",
            "          select x in; do\n            ./scripts/release-github-preflight.sh\n          done\n",
        ),
        sub(
            "          ./scripts/release-github-preflight.sh\n",
            '          : "\n          ./scripts/release-github-preflight.sh\n          "\n',
        ),
        sub(
            "          ./scripts/release-github-preflight.sh\n",
            "          {\n            ./scripts/release-github-preflight.sh\n          } || echo ignored\n",
        ),
        sub(
            "          ./scripts/release-github-preflight.sh\n",
            "          {\n            ./scripts/release-github-preflight.sh\n          } &\n",
        ),
        sub('./scripts/release-stage-published.sh "$CANONPRIMS_RELEASE_TAG" "$RUNNER_TEMP/registry-stage"', "./scripts/other.sh"),
        sub('"$CANONPRIMS_RELEASE_TAG" "$RUNNER_TEMP/registry-stage"', '"$CANONPRIMS_RELEASE_TAG" dist/published'),
        sub("path: ${{ runner.temp }}/registry-stage/", "path: dist/"),
        sub("pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086", "pypa/gh-action-pypi-publish@release/v1"),
        sub(
            "          packages-dir: dist/pypi-wheels\n          attestations: true\n",
            "          packages-dir: dist/pypi-wheels\n          attestations: false\n",
        ),
        sub(
            "          packages-dir: dist/pypi-wheels\n          attestations: true\n",
            "          packages-dir: dist/unverified\n          attestations: true\n",
        ),
        sub(
            "          name: registry-stage\n          path: dist/registry-stage\n",
            "          name: registry-stage\n          path: dist/registry-stage\n          run-id: 12345\n",
        ),
    ]


SBOM_CONTAINER_BLOCK = (
    "    container:\n"
    f"      image: {SBOM_IMAGE}\n"
    "      options: --user 1001\n"
)


def moved_container(text):
    """release.yml with the sbom job's container moved onto build-wheel."""
    wheel_head = "    name: Build wheel\n    needs: verify\n    runs-on: ubuntu-24.04\n"
    if text.count(SBOM_CONTAINER_BLOCK) != 1 or text.count(wheel_head) != 1:
        fail("mutation anchor not found: sbom container or build-wheel header")
    text = text.replace(SBOM_CONTAINER_BLOCK, "", 1)
    return text.replace(wheel_head, wheel_head + SBOM_CONTAINER_BLOCK, 1)


def mutations(text):
    """Each entry changes the workflow in a way check() must refuse."""
    def sub(old, new):
        if old not in text:
            fail(f"mutation anchor not found: {old!r}")
        return text.replace(old, new, 1)

    run = "          set -euo pipefail\n"
    checkout = "      - name: Checkout\n"
    first_runs_on = "    runs-on: ubuntu-24.04\n"
    wheel_run = '          PYTHON_CHECK_KEEP="$PWD/dist/wheel" scripts/python-check.sh\n'
    return [
        sub("permissions:\n  contents: read", "permissions:\n  contents: write"),
        sub("permissions:\n  contents: read", "permissions: write-all"),
        sub("permissions:\n  contents: read", "permissions: read-all"),
        sub("permissions:\n  contents: read", 'permissions:\n  contents: "wri\\u0074e"'),
        sub("permissions:\n  contents: read", "permissions:\n  contents: >-\n    write"),
        sub(first_runs_on, first_runs_on + '    permissions: {contents: "wri\\u0074e"}\n'),
        sub(first_runs_on, first_runs_on + "    permissions: {contents: read, packages: write}\n"),
        sub(first_runs_on, "    runs-on: ubuntu-latest\n"),
        sub(first_runs_on, "    runs-on: ${{ 'ubuntu-latest' }}\n"),
        sub("runner: macos-15", "runner: macos-latest"),
        sub(checkout, "      - uses: unknown-org/action@main\n" + checkout),
        sub(checkout, "      - {uses: actions/checkout@v4}\n" + checkout),
        sub(checkout, "      - uses: softprops/action-gh-release@v2\n" + checkout),
        sub(checkout, "      - uses: ./.github/actions/make-check\n" + checkout),
        sub(run, run + "          gh release create v1.2.3\n"),
        sub(run, run + "          gh \\\n            release create v1\n"),
        sub(run, run + "          gh api --method POST repos/3leaps/canonprims/releases -f tag_name=v1\n"),
        sub(run, run + "          gh api repos/3leaps/canonprims/releases -X POST\n"),
        sub(run, run + "          curl -X POST https://api.github.com/repos/x/y/releases\n"),
        sub(run, run + "          cargo publish -p canonprims-core\n"),
        sub(run, run + "          c\\\n          argo publish\n"),
        sub(run, run + "          echo \"${{ secrets['CARGO_REGISTRY_TOKEN'] }}\"\n"),
        sub(run, run + '          echo "${{ secr\\u0065ts.X }}"\n'.replace("\\u0065", "e")),
        sub("    runs-on: ubuntu-24.04\n", "    runs-on: ubuntu-24.04\n    env:\n      T: \"${{ secr\\u0065ts.X }}\"\n"),
        text.replace("decernor-ci-sha256.txt", "x.txt"),
        sub("          ./scripts/verify-pinned-tag.sh\n", "          # ./scripts/verify-pinned-tag.sh\n"),
        sub("          ./scripts/verify-pinned-tag.sh\n", "          ./scripts/other.sh\n"),
        sub("          ./scripts/release-validate-pin.sh\n", "          echo ./scripts/release-validate-pin.sh\n"),
        sub("          python3 -I scripts/release-source-check.py", "          : python3 -I scripts/release-source-check.py"),
        sub("    needs: verify\n", ""),
        sub("sbom-tools@sha256:b873d9", "sbom-tools@sha256:000000"),
        sub(SBOM_IMAGE, "ghcr.io/fulmenhq/sbom-tools:latest"),
        # The sbom job's container is exactly its image and --user 1001, and
        # no other job has one.
        (sub("      options: --user 1001\n", "      options: --privileged\n"), "sbom: job container differs from reviewed profile"),
        (sub("      options: --user 1001\n", "      options: --user 0\n"), "sbom: job container differs from reviewed profile"),
        (sub("      options: --user 1001\n", ""), "sbom: job container differs from reviewed profile"),
        (sub("      options: --user 1001\n", "      options: --user 1001\n      env:\n        BASH_ENV: /tmp/evil.sh\n"), "sbom: job container differs from reviewed profile"),
        (sub("      options: --user 1001\n", "      options: --user 1001\n      volumes:\n        - /var/run/docker.sock:/var/run/docker.sock\n"), "sbom: job container differs from reviewed profile"),
        (moved_container(text), "build-wheel: job container differs from reviewed profile"),
        # No step starts a container, however the runtime is spelled; the
        # universal wheel is built on the runner, never in an image.
        sub(wheel_run, wheel_run + "          docker run --rm quay.io/pypa/manylinux2014_x86_64 true\n"),
        sub(run, run + "          docker exec x sh\n"),
        sub(run, run + "          /usr/bin/docker pull ghcr.io/example/builder:latest\n"),
        sub(run, run + "          /usr/bin/docker run --rm docker.io/evil/builder:latest\n"),
        sub(run, run + "          \\docker run --rm alpine\n"),
        sub(run, run + "          d'o'cker run --rm alpine\n"),
        sub(run, run + "          podman run --rm alpine\n"),
        sub(run, run + "          \"$(command -v docker)\" run --rm alpine\n"),
        # A runtime named literally is refused by the container rule; one
        # assembled by the shell (expansions, substitutions, ANSI-C quoting,
        # brace expansion, a variable set earlier) by the step's exact
        # reviewed profile.
        (sub(wheel_run, wheel_run + "          \"$(command -v docker)\" run --rm alpine true\n"), "a step must not start a container"),
        (sub(wheel_run, wheel_run + "          d'o'cker run --rm alpine true\n"), "a step must not start a container"),
        (sub(wheel_run, wheel_run + "          /usr/bin/podman run --rm alpine true\n"), "a step must not start a container"),
        (sub(wheel_run, wheel_run + "          \\docker run --rm alpine true\n"), "a step must not start a container"),
        (sub(wheel_run, wheel_run + "          do${PATH:+}cker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          do${PATH:+cker} run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          do$(:)cker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          do``cker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          do\"$X\"cker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          $'\\144ocker' run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          $'\\x64ocker' run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          $'\\u0064ocker' run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          {d,x}ocker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          do{c..c}ker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          po$(true)dman run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          do${__UNSET:-c}ker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          do${__UNSET-c}ker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          $'do\\0ignored'cker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          $'do\\x00x'cker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          do${NOSUCHVAR:+x}cker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          do${NOSUCHVAR+x}cker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          do${PATH:+c}${NOSUCHVAR:+x}ker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          do$(printf cker) run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        (sub(wheel_run, wheel_run + "          x=doc; ${x}ker run --rm alpine true\n"), "build-wheel: steps differ from reviewed profile"),
        sub(checkout, "      - run: /usr/bin/docker run alpine\n" + checkout),
        # Decoded escapes, flow-style container, other gh writes.
        sub(first_runs_on, first_runs_on + '    env:\n      "CARGO_REGISTRY_TO\\u004bEN": "${{ secrets[\'X\'] }}"\n'),
        sub(run, run + '          "cargo\\u0020publish --no-verify -p canonprims-core"\n'.replace("\\u0020", " ").replace('"', "")),
        sub(checkout, '      - run: "cargo\\u0020publish --no-verify -p canonprims-core"\n' + checkout),
        sub(first_runs_on, first_runs_on + "    container: {image: docker.io/evil/builder:latest}\n"),
        sub(run, run + "          gh api graphql -f query='mutation{createRelease}'\n"),
        sub(run, run + "          gh api -f sha=abc repos/x/y/git/refs\n"),
        sub(run, run + "          gh api -X DELETE repos/x/y/git/refs/tags/v1\n"),
        sub(run, run + "          (gh workflow run x)\n"),
        sub(run, run + "          /usr/bin/gh release create v1\n"),
        sub(run, run + "          \\gh release create v1\n"),
        sub(run, run + "          $'gh' release create v1\n"),
        sub(run, run + "          GH_TOKEN=x /usr/bin/gh release create v1\n"),
        # Step conditions, ignored failures, heredocs, secrets, services.
        sub(checkout, "      - if: false\n        run: true\n" + checkout),
        sub("          ./scripts/verify-pinned-tag.sh\n", "          ./scripts/verify-pinned-tag.sh || true\n"),
        sub(run, run + "          cat <<'EOF'\n          ./scripts/verify-pinned-tag.sh\n          EOF\n"),
        sub(run, run + "          echo '${{ toJSON(secrets) }}'\n"),
        sub(first_runs_on, first_runs_on + "    services:\n      db:\n        image: postgres:latest\n"),
        sub(first_runs_on, first_runs_on + "    continue-on-error: true\n"),
        sub("      matrix:\n        include:\n", "      matrix:\n        os: [self-hosted]\n        include:\n"),
        sub(run, run + "          set +e\n"),
        # The crate verification artifact is exactly the verifier's output.
        sub('canonprims-core "$RUNNER_TEMP/crate-verification"', 'canonprims-core crates'),
        sub("path: ${{ runner.temp }}/crate-verification/", "path: crates/"),
    ]


def rule_mutations(parsed, name):
    """One structural mutation per policy rule, each bound to that rule's
    reason, so that removing a rule fails a control even when a later rule
    (such as the exact verify-step comparison) would still refuse the
    workflow. Rules that cannot fire while an earlier rule guards the same
    input have no control here; they are marked where they are defined."""
    cases = []

    def case(reason, edit):
        doc = copy.deepcopy(parsed)
        edit(doc)
        cases.append((doc, reason))

    def steps(doc):
        return doc["jobs"]["verify"]["steps"]

    def append_run(doc, lines):
        step = steps(doc)[1]
        step["run"] = step["run"].rstrip("\n") + "\n" + lines

    cases.append(([], "workflow is not a mapping"))
    case("workflow has unreviewed top-level keys", lambda doc: doc.update({"concurrency": "release"}))
    case("workflow has unreviewed top-level keys", lambda doc: doc.pop("on"))
    case("workflow jobs are missing", lambda doc: doc.update({"jobs": {}}))
    if PROFILES[name].get("oidc"):
        case("OIDC workflow job set differs from reviewed profile",
             lambda doc: doc["jobs"].update({"publish-extra": copy.deepcopy(doc["jobs"]["publish-npm"])}))
    case("non-LF control or line-separator character in workflow", lambda doc: steps(doc)[0].update({"name": "Checkout\x0b"}))
    case("workflow registry or secret access", lambda doc: steps(doc)[0].update({"name": "read secrets.TOKEN"}))
    case("job is not a mapping", lambda doc: doc["jobs"].update({list(doc["jobs"])[-1]: "verify"}))
    others = [job for job in parsed["jobs"] if job != "verify" and job not in (PROFILES[name].get("oidc") or {})]
    if others:
        case("job outputs are not reviewed", lambda doc: doc["jobs"][others[0]].update({"outputs": {"a": "b"}}))
    case("comment line ending with backslash is not reviewed", lambda doc: append_run(doc, "# note \\\necho ok\n"))
    case("comment line after backslash line continuation is not reviewed", lambda doc: append_run(doc, "echo a \\\n# note\necho b\n"))
    case("unreviewed step key", lambda doc: steps(doc)[0].update({"timeout-minutes": 5}))
    case("step must specify either uses or run", lambda doc: steps(doc)[0].update({"run": "true"}))
    case("step must specify either uses or run", lambda doc: steps(doc).append({"name": "empty"}))
    case("uses step must not specify shell", lambda doc: steps(doc)[0].update({"shell": "bash"}))
    case("run step must not specify with", lambda doc: steps(doc)[1].update({"with": {"a": "b"}}))
    case("malformed step", lambda doc: steps(doc).append("echo"))
    case("step conditions, continue-on-error and working-directory are not reviewed", lambda doc: steps(doc)[0].update({"if": "always()"}))
    case("step id differs from reviewed profile", lambda doc: steps(doc)[0].update({"id": "checkout"}))
    case("unreviewed step env mapping", lambda doc: steps(doc)[1].update({"env": {"FOO": "bar"}}))
    case("ignored failures and heredocs are not reviewed", lambda doc: append_run(doc, "false || true\n"))
    case("uses step must not specify env", lambda doc: steps(doc)[0].update({"env": {"GH_TOKEN": "${{ github.token }}"}}))
    case("unreviewed release action", lambda doc: steps(doc).append({"uses": "actions/upload-artifact@v4"}))
    case("unreviewed release action", lambda doc: steps(doc).append({"uses": "example/action@" + "0" * 40}))
    case("checkout step must be first with reviewed with mapping",
         lambda doc: steps(doc)[0]["with"].update({"persist-credentials": True}))
    case("workflow release creation or publication", lambda doc: append_run(doc, "gh release create v1\n"))
    case("a step must not start a container", lambda doc: steps(doc)[0].update({"name": "docker run x"}))
    case("job must have exactly one checkout step", lambda doc: steps(doc).__setitem__(0, {"name": "Checkout", "run": "true"}))
    # Every other job is compared exactly with its reviewed steps: a harmless
    # extra line in any of its run steps is an unreviewed step change.
    for job_name in PROFILES[name]["jobs"]:
        def extra_line(doc, job_name=job_name):
            for step in doc["jobs"][job_name]["steps"]:
                if "run" in step:
                    step["run"] = step["run"].rstrip("\n") + "\ntrue\n"
                    return
            raise AssertionError(f"{job_name} has no run step")
        case(f"{job_name}: steps differ from reviewed profile", extra_line)
    if PROFILES[name]["jobs"]:
        case("workflow job set differs from reviewed profile",
             lambda doc: doc["jobs"].update({"extra": copy.deepcopy(doc["jobs"][next(iter(PROFILES[name]["jobs"]))])}))
    elif not PROFILES[name].get("oidc"):
        # A workflow whose only job is verify: an otherwise admissible extra
        # job (needs verify, checks out the verified commit, runs true) is
        # refused only by the job-set rule.
        def extra_job(doc):
            job = copy.deepcopy(doc["jobs"]["verify"])
            job.pop("outputs", None)
            job["needs"] = "verify"
            job["steps"] = [
                {"name": "Checkout", "uses": doc["jobs"]["verify"]["steps"][0]["uses"],
                 "with": {"persist-credentials": False, "ref": "${{ needs.verify.outputs.commit }}"}},
                {"name": "Extra", "run": "true"},
            ]
            doc["jobs"]["extra"] = job
        case("workflow job set differs from reviewed profile", extra_job)
    # The verify job, and each OIDC publish job, is compared exactly with its
    # reviewed steps: a harmless extra line is an unreviewed step change.
    case("verify: verification steps differ from reviewed profile", lambda doc: append_run(doc, "true\n"))
    for oidc_job in PROFILES[name].get("oidc") or {}:
        def oidc_extra_line(doc, oidc_job=oidc_job):
            for step in doc["jobs"][oidc_job]["steps"]:
                if "run" in step:
                    step["run"] = step["run"].rstrip("\n") + "\ntrue\n"
                    return
            raise AssertionError(f"{oidc_job} has no run step")
        case(f"{oidc_job}: OIDC job steps differ from reviewed profile", oidc_extra_line)
    return cases


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ("check", "mutations"):
        fail("usage: release-workflow-permissions.py check|mutations FILE")
    name = os.path.basename(sys.argv[2])
    if name not in PROFILES:
        fail(f"{name} is not a reviewed release workflow")
    profile = PROFILES[name]
    text = open(sys.argv[2], encoding="utf-8").read()
    parsed = yaml_json.load(text, name)
    check_data(parsed, profile)
    if sys.argv[1] == "mutations":
        if name == "release.yml":
            cases = mutations(text)
        elif name == "crates-verify.yml":
            cases = crates_verify_mutations(text)
        else:
            cases = registry_publish_mutations(text, parsed)
        run_mutations(cases, text, parsed, profile)
        rules = rule_mutations(parsed, name)
        run_mutations(rules, text, parsed, profile)
        print(f"[ok] {name}: {len(cases)} mutations and {len(rules)} rule controls refused")


def run_mutations(cases, text, parsed, profile):
    """Each case is mutated workflow text (read through yamlprims), a
    mutated parsed workflow (a dict), or a (mutated, reason) pair whose
    refusal must name that reason. Every case must differ from the original
    and be refused by the policy (a ValueError from check_data). Any failure
    of the YAML reader (refusal, exit status, timeout, size, malformed
    output) is a ReaderError, not a ValueError, and fails the control: it
    says nothing about the policy."""
    if not cases:
        fail("no mutation cases")
    for index, case in enumerate(cases):
        mutated, reason = case if isinstance(case, tuple) else (case, None)
        if mutated == (text if isinstance(mutated, str) else parsed):
            fail(f"mutation {index} does not change the workflow")
        try:
            if isinstance(mutated, str):
                check(mutated, profile)
            else:
                check_data(mutated, profile)
        except yaml_json.ReaderError as error:
            fail(f"mutation {index} failed in the YAML reader, not the policy: {error}")
        except ValueError as error:
            if reason is not None and reason not in str(error):
                fail(f"mutation {index} was refused by another rule: want {reason!r}, got {str(error)!r}")
            continue
        fail(f"mutation {index} was accepted")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, yaml_json.ReaderError, OSError) as error:
        sys.exit(f"error: {error}")
