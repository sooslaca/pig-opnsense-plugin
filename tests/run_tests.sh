#!/bin/sh
#
# Offline self-test for the os-pig OPNsense plugin.
#
# OPNsense is not needed: this exercises the one plugin component that carries
# real logic - generate_config.py - against fixtures shaped like a rendered
# OPNsense configuration database, and checks the output byte for byte against
# tests/expected/. When a pig binary is available its parser is used too, so
# the generated file is proven acceptable by pig itself.
#
# Usage:
#   ./tests/run_tests.sh                 # XML -> TOML comparison, then lint
#   PIG=/path/to/pig ./tests/run_tests.sh # also validate with pig -to-cfg
#   GOLDEN=os-pig-1.0.pkg ./tests/run_tests.sh  # diff the package build against
#                                               # one a real pkg create wrote
#   SKIP_LINT=1 ./tests/run_tests.sh      # generator tests only
#   SKIP_PKG=1  ./tests/run_tests.sh      # skip the package build
#
# After the comparison it runs tests/lint_plugin.py, the offline stand-in for
# the plugins tree's `make lint`, so this one command is both gates.
#
# Everything happens in a temporary directory that is removed on exit.

set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
GEN="$ROOT/net/pig/src/opnsense/scripts/OPNsense/Pig/generate_config.py"
PY=${PYTHON:-python3}
PIG=${PIG:-}

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT INT TERM

fail() {
    printf 'FAIL: %s\n' "$1" >&2
    exit 1
}

[ -f "$GEN" ] || fail "generator not found: $GEN"
command -v "$PY" >/dev/null 2>&1 || fail "python3 not found"
command -v openssl >/dev/null 2>&1 || fail "openssl not found"

# --------------------------------------------------------------------------
# throw-away PKI: the generator only stores paths, but pig needs to be able to
# load the material, so real PEMs are created here (same commands as PKI.md).
# --------------------------------------------------------------------------
Certs="$WORK/certs"
mkdir -p "$Certs"

openssl req -x509 -newkey rsa:2048 -nodes -days 1 \
    -keyout "$Certs/ca-key.pem" -out "$Certs/ca.pem" \
    -subj "/CN=os-pig test CA" >/dev/null 2>&1 || fail "cannot create the CA"

for leaf in hub client; do
    openssl req -newkey rsa:2048 -nodes \
        -keyout "$Certs/$leaf-key.pem" -out "$WORK/$leaf.csr" \
        -subj "/CN=$leaf" >/dev/null 2>&1 || fail "cannot create the $leaf CSR"
    printf 'subjectAltName=IP:127.0.0.1\n' >"$WORK/$leaf.ext"
    openssl x509 -req -in "$WORK/$leaf.csr" -CA "$Certs/ca.pem" \
        -CAkey "$Certs/ca-key.pem" -days 1 -CAcreateserial \
        -extfile "$WORK/$leaf.ext" \
        -out "$Certs/$leaf-cert.pem" >/dev/null 2>&1 || fail "cannot sign the $leaf CSR"
done

# --------------------------------------------------------------------------
# generate and compare
# --------------------------------------------------------------------------
check_case() {
    fixture=$1
    expected=$2
    label=$3

    config="$WORK/$(basename "$fixture" .xml).xml"
    sed "s|@CERTDIR@|$Certs|g" "$fixture" >"$config"

    "$PY" -I "$GEN" --check -c "$config" >/dev/null || fail "$label: --check failed"

    out="$WORK/$label.toml"
    "$PY" -I "$GEN" -c "$config" -o "$out" >/dev/null || fail "$label: generation failed"

    want="$WORK/$label.expected.toml"
    sed "s|@CERTDIR@|$Certs|g" "$expected" >"$want"

    if ! cmp -s "$out" "$want"; then
        printf 'FAIL: %s output differs from %s\n' "$label" "$expected" >&2
        diff -u "$want" "$out" >&2 || true
        exit 1
    fi

    # Air-gap guarantee: no live setting may reference STUN, an MQTT broker or
    # an external identity provider. The header comment is excluded because it
    # is the one place those words appear on purpose, to say they are absent.
    if grep -v '^#' "$out" | grep -Ei 'stun|mqtt|broker|nextcloud|hivemq|oidc|oauth|jwt|auth'; then
        printf 'FAIL: %s output mentions an external dependency:\n' "$label" >&2
        exit 1
    fi

    if [ -n "$PIG" ]; then
        [ -x "$PIG" ] || fail "PIG=$PIG is not executable"
        # -config is the subcommand, -to-cfg the option: pig dispatches on argv[1]
        "$PIG" -config "$out" -to-cfg json >"$WORK/$label.json" 2>"$WORK/$label.err" \
            || { cat "$WORK/$label.err" >&2; fail "$label: pig rejected the config"; }
        grep -q '"name"' "$WORK/$label.json" || fail "$label: pig echoed no tunnel"
        printf 'ok   %s (pig parsed it)\n' "$label"
    else
        printf 'ok   %s\n' "$label"
    fi
}

check_case "$ROOT/tests/fixtures/config_hub.xml"    "$ROOT/tests/expected/hub.toml"    hub
check_case "$ROOT/tests/fixtures/config_client.xml" "$ROOT/tests/expected/client.toml" client

# an empty database must not blow up: it renders a config with no tunnel
printf '<?xml version="1.0"?>\n<opnsense/>\n' >"$WORK/empty.xml"
"$PY" -I "$GEN" --check -c "$WORK/empty.xml" >/dev/null 2>&1 \
    || fail "an empty config database must not be an error"
printf 'ok   empty database\n'

# --------------------------------------------------------------------------
# packaging: scripts/build-package-linux.py writes the .pkg without FreeBSD by
# reproducing what pkg create writes. The whole claim of that script is that
# agreement, so this checks the payload against src/, and against a real
# FreeBSD-built package when GOLDEN names one. Needs zstd in some form.
# --------------------------------------------------------------------------
PACKAGER="$ROOT/scripts/build-package-linux.py"
have_zstd() {
    "$PY" -c 'import compression.zstd' 2>/dev/null \
        || "$PY" -c 'import zstandard' 2>/dev/null \
        || command -v zstd >/dev/null 2>&1
}
if [ "${SKIP_PKG:-0}" = "1" ]; then
    printf 'skipping the package build (SKIP_PKG=1)\n'
elif [ ! -f "$PACKAGER" ]; then
    printf 'no packager at %s\n' "$PACKAGER"
elif ! have_zstd; then
    printf 'skipping the package build: no zstd (Python 3.14, the zstandard module, or the zstd command)\n'
else
    printf '\npackaging without FreeBSD\n'
    OUT="$WORK/os-pig.pkg"
    if [ -n "${GOLDEN:-}" ]; then
        "$PY" -I "$PACKAGER" --out "$OUT" --compare "$GOLDEN" \
            || fail "the Linux-built package disagrees with $GOLDEN"
    else
        BUILD=$("$PY" -I "$PACKAGER" --out "$OUT" 2>&1) \
            || fail "the package build failed: $BUILD"
        N=$(printf '%s\n' "$BUILD" | sed -n 's/^  payload files: //p')
        WANT=$(find "$ROOT/net/pig/src" -type f | wc -l | tr -d ' ')
        [ "$N" = "$((WANT + 1))" ] || fail "the package holds $N files, expected $((WANT + 1)): src plus the generated version file"
        printf 'ok   %s payload files (%d from src/ plus the generated version file)\n' \
            "$N" "$WANT"
        printf 'note: GOLDEN=/path/to/os-pig-1.0.pkg also diffs it against a FreeBSD build\n'
    fi
fi

# --------------------------------------------------------------------------
# style: the same rules Mk/lint.mk enforces upstream, without needing php,
# phpcs, parallel-lint or xmllint. Set SKIP_LINT=1 to run only the generator
# tests. OPNSENSE_CORE=/path/to/core lets it resolve the view partials too.
# --------------------------------------------------------------------------
LINT="$ROOT/tests/lint_plugin.py"
if [ "${SKIP_LINT:-0}" = "1" ]; then
    printf 'skipping lint (SKIP_LINT=1)\n'
elif [ -f "$LINT" ]; then
    printf '\nlinting the plugin tree\n'
    "$PY" -I "$LINT" || fail "lint reported errors (see tests/lint_plugin.py)"
fi

if [ -z "$PIG" ]; then
    printf '\nnote: set PIG=/path/to/pig to also validate the output with pig itself\n'
fi
printf '\nall checks passed\n'
