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
#   GOLDEN=os-pig-<version>.pkg ./tests/run_tests.sh  # diff the package build against
#                                               # one a real pkg create wrote
#   PIG_FREEBSD=/path/to/pig-freebsd-amd64 ./tests/run_tests.sh
#                                       # also pack a real FreeBSD binary in; the
#                                       # embedding tests otherwise use headers
#                                       # this script writes, so they run anywhere
#   SKIP_LINT=1 ./tests/run_tests.sh      # generator tests only
#   SKIP_PKG=1  ./tests/run_tests.sh      # skip the package build
#
# It also checks the two things a byte comparison cannot see: that a bad
# interface name is refused with a warning instead of reaching the kernel, and
# - when php is installed, which the plugins tree needs for its own lint anyway -
# that the pig_devices() hook returns what OPNsense core expects of it, which is
# what makes a firewall rule for a tunnel possible at all.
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
# interface names: a name the kernel would refuse, or one two adapters both
# claim, is dropped with a warning here rather than passed on, where it would
# fail the tunnel at startup instead of the form.
# --------------------------------------------------------------------------
cat >"$WORK/names.xml" <<'EOF'
<?xml version="1.0"?>
<opnsense><OPNsense><Pig version="1.0.0">
  <enabled>1</enabled>
  <adapter_name>pigshare</adapter_name>
  <tunnel>
    <item uuid="a"><enabled>1</enabled><name>one</name><direction>listen</direction>
      <listen_port>4444</listen_port><adapter_name>pig0</adapter_name></item>
    <item uuid="b"><enabled>1</enabled><name>two</name><direction>listen</direction>
      <listen_port>4445</listen_port><adapter_name>pig0</adapter_name></item>
    <item uuid="c"><enabled>1</enabled><name>three</name><direction>listen</direction>
      <listen_port>4446</listen_port><adapter_name>has-dash</adapter_name></item>
  </tunnel>
</Pig></OPNsense></opnsense>
EOF
names_err="$WORK/names.err"
names_out="$WORK/names.toml"
"$PY" -I "$GEN" -c "$WORK/names.xml" -o "$names_out" >/dev/null 2>"$names_err" \
    || fail "a config with unusable interface names must still render"

expect_warning() {
    if ! grep -q "$1" "$names_err"; then
        printf 'FAIL: no warning matching "%s" on stderr:\n' "$1" >&2
        cat "$names_err" >&2
        exit 1
    fi
}
expect_warning "already claims the name 'pig0'"
expect_warning "is not a usable interface name"
expect_warning "adapter_name 'pigshare' was ignored"

if [ "$(grep -c 'adapter_name = "pig0"' "$names_out")" != "1" ]; then
    printf 'FAIL: one name must be handed to one adapter:\n' >&2
    cat "$names_out" >&2
    exit 1
fi
if grep -q 'has-dash' "$names_out"; then
    fail "an unusable interface name reached the configuration"
fi
printf 'ok   unusable and duplicate interface names are refused with a warning\n'

# --------------------------------------------------------------------------
# the shared adapter: pig builds the top-level adapter only for connect tunnels
# that do not bring one of their own, and a tunnel brings one as soon as it sets
# an address, an MTU or an interface name. Name every connect tunnel and there is
# no shared adapter left, so the interface name in the general settings has
# nothing to apply to - which is said out loud here, because a GUI setting that
# silently does nothing reads as a broken plugin.
# --------------------------------------------------------------------------
cat >"$WORK/shared.xml" <<'EOF'
<?xml version="1.0"?>
<opnsense><OPNsense><Pig version="1.0.0">
  <enabled>1</enabled>
  <adapter_name>pigshare</adapter_name>
  <tunnel>
    <item uuid="a"><enabled>1</enabled><name>one</name><direction>connect</direction>
      <connect_address>127.0.0.1</connect_address><connect_port>4444</connect_port>
      <adapter_name>pig0</adapter_name></item>
    <item uuid="b"><enabled>1</enabled><name>two</name><direction>connect</direction>
      <connect_address>127.0.0.1</connect_address><connect_port>4445</connect_port>
      <adapter_name>pig1</adapter_name></item>
  </tunnel>
</Pig></OPNsense></opnsense>
EOF
shared_err="$WORK/shared.err"
shared_out="$WORK/shared.toml"
"$PY" -I "$GEN" -c "$WORK/shared.xml" -o "$shared_out" >/dev/null 2>"$shared_err" \
    || fail "a config with no shared adapter must still render"

if ! grep -q 'no shared adapter is left' "$shared_err"; then
    printf 'FAIL: no warning about the unused general settings:\n' >&2
    cat "$shared_err" >&2
    exit 1
fi
if grep -q '^\[adapter\]' "$shared_out"; then
    printf 'FAIL: a shared adapter was written that pig will never create:\n' >&2
    cat "$shared_out" >&2
    exit 1
fi
if grep -q 'pigshare' "$shared_out"; then
    fail "the shared interface name reached a configuration with no shared adapter"
fi
if [ "$(grep -c 'adapter_name = ' "$shared_out")" != "2" ]; then
    printf 'FAIL: both named tunnels must keep their own adapter:\n' >&2
    cat "$shared_out" >&2
    exit 1
fi
printf 'ok   a shared adapter nothing uses is not written, and the reason is reported\n'

# one connect tunnel left unnamed still takes the shared adapter, name and all:
# the tests/expected/client.toml fixture covers the same thing byte for byte.
cat >"$WORK/shared_used.xml" <<'EOF'
<?xml version="1.0"?>
<opnsense><OPNsense><Pig version="1.0.0">
  <enabled>1</enabled>
  <adapter_name>pigshare</adapter_name>
  <tunnel>
    <item uuid="a"><enabled>1</enabled><name>one</name><direction>connect</direction>
      <connect_address>127.0.0.1</connect_address><connect_port>4444</connect_port>
      <adapter_name>pig0</adapter_name></item>
    <item uuid="b"><enabled>1</enabled><name>two</name><direction>connect</direction>
      <connect_address>127.0.0.1</connect_address><connect_port>4445</connect_port></item>
  </tunnel>
</Pig></OPNsense></opnsense>
EOF
used_out="$WORK/shared_used.toml"
"$PY" -I "$GEN" -c "$WORK/shared_used.xml" -o "$used_out" >/dev/null 2>&1 \
    || fail "a config that uses the shared adapter must render"
grep -q '^\[adapter\]' "$used_out" || fail "the shared adapter must be written when a tunnel takes it"
grep -q 'adapter_name = "pigshare"' "$used_out" \
    || fail "the shared interface name must reach the shared adapter"
printf 'ok   a tunnel left unnamed still takes the shared adapter, name and all\n'

# --------------------------------------------------------------------------
# the core contract: pig_devices() is what puts a tunnel on OPNsense's
# interface assignment list, and its return shape is defined by core
# (plugins_devices()). Needs php, which the plugins tree also needs for its own
# lint, so this is skipped rather than failed when php is absent.
# --------------------------------------------------------------------------
DEVICES_TEST="$ROOT/tests/pig_devices_test.php"
if command -v php >/dev/null 2>&1; then
    php "$DEVICES_TEST" || fail "pig_devices() does not hold up (see tests/pig_devices_test.php)"
else
    printf 'note: no php on this machine, tests/pig_devices_test.php was not run\n'
fi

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
        printf 'note: GOLDEN=/path/to/os-pig-<version>.pkg also diffs it against a FreeBSD build\n'
    fi

    # --pig-binary puts the binary inside the package, which makes it the whole
    # install on a box with no uplink. Tested against synthesised ELF headers
    # rather than a real build of pig: what is under test is the packager's own
    # rules - what it accepts, where it writes it, what the manifest then says -
    # and those have to hold on this machine, which could not exec a FreeBSD
    # binary if it had one. PIG_FREEBSD= re-runs the accept path with the real
    # thing.
    printf '\npackaging a binary into the package\n'
    "$PY" -I - "$WORK/pig-fbsd" "$WORK/pig-linux" "$WORK/pig-aarch64" <<'PYEOF'
import struct, sys
def elf(osabi=9, machine=0x3E, note=b''):
    h = bytearray(80)
    h[0:4] = b'\x7fELF'
    h[4], h[5], h[6], h[7] = 2, 1, 1, osabi      # ELFCLASS64, little-endian, OS/ABI
    struct.pack_into('<H', h, 16, 2)             # e_type = ET_EXEC
    struct.pack_into('<H', h, 18, machine)       # e_machine
    return bytes(h) + note
# FreeBSD/amd64 (OS/ABI 9), Linux/amd64 (a Linux toolchain leaves the byte at 0),
# and the amd64 header with an aarch64 machine field.
open(sys.argv[1], 'wb').write(elf(note=b'the payload the package must carry verbatim\n'))
open(sys.argv[2], 'wb').write(elf(osabi=0))
open(sys.argv[3], 'wb').write(elf(machine=0xB7))
PYEOF
    [ -s "$WORK/pig-fbsd" ] || fail "could not write the test binaries"

    BUILD=$("$PY" -I "$PACKAGER" --pig-binary "$WORK/pig-fbsd" \
        --out "$WORK/embed.pkg" 2>&1) \
        || fail "the build with an embedded binary failed: $BUILD"
    SRC_N=$(find "$ROOT/net/pig/src" -type f | wc -l | tr -d ' ')
    N=$(printf '%s\n' "$BUILD" | sed -n 's/^  payload files: //p')
    [ "$N" = "$((SRC_N + 2))" ] \
        || fail "with a binary the package holds $N files, expected $((SRC_N + 2))"
    printf 'ok   the binary joins the %d from src/ and the version file\n' "$SRC_N"

    "$PY" -I - "$WORK/embed.pkg" "$WORK/pig-fbsd" "$PACKAGER" <<'PYEOF' \
        || fail "the embedded binary is not where and what the package claims"
import importlib.util, sys
pkgfile, binary, packager = sys.argv[1:4]
spec = importlib.util.spec_from_file_location("bp", packager)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

built = mod.read_pkg(pkgfile)
man = built["+MANIFEST"]
src = open(binary, "rb").read()
try:
    assert mod.BINARY_PATH in man["files"], "the manifest does not list %s" % mod.BINARY_PATH
    entry = man["files"][mod.BINARY_PATH]
    assert entry["perm"] == "0755", "it is installed mode %s, not 0755" % entry["perm"]
    data = built["data"][mod.BINARY_PATH]
    assert data == src, "the payload differs from the binary (%d bytes vs %d)" % (len(data), len(src))
    assert entry["sum"] == mod.pkgsum(src), "the recorded sum is not the binary's"
    assert man["flatsize"] >= len(src), "flatsize does not count the binary"
    assert mod.BINARY_PRESENT in man["desc"], "the description never mentions the binary"
    assert mod.BINARY_ABSENT not in man["desc"], "the description still says the binary is elsewhere"
except AssertionError as exc:
    sys.exit(str(exc))
PYEOF
    printf 'ok   at /usr/local/bin/pig mode 0755, byte-identical, and described as included\n'

    for bad in "$WORK/pig-linux" "$WORK/pig-aarch64" "$ROOT/net/pig/pkg-descr"; do
        if "$PY" -I "$PACKAGER" --pig-binary "$bad" --out "$WORK/reject.pkg" \
                >/dev/null 2>"$WORK/reject.err"; then
            fail "$(basename "$bad") was accepted as a FreeBSD/amd64 pig binary"
        fi
        printf 'ok   refuses %s: %s\n' "$(basename "$bad")" \
            "$(head -n 1 "$WORK/reject.err" | sed 's/^FAIL: //')"
    done
    if [ -n "${PIG_FREEBSD:-}" ]; then
        [ -f "$PIG_FREEBSD" ] || fail "PIG_FREEBSD=$PIG_FREEBSD is not a file"
        "$PY" -I "$PACKAGER" --pig-binary "$PIG_FREEBSD" \
            --out "$WORK/embed-real.pkg" >/dev/null \
            || fail "the real FreeBSD binary was refused: $PIG_FREEBSD"
        printf 'ok   accepts the real FreeBSD build (%s bytes)\n' \
            "$(wc -c <"$PIG_FREEBSD" | tr -d ' ')"
    else
        printf 'note: PIG_FREEBSD=/path/to/pig-freebsd-amd64 repeats this with a real binary\n'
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
