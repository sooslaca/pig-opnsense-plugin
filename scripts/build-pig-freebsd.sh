#!/bin/sh
#
# Build the FreeBSD pig binary the plugin manages at /usr/local/bin/pig, and
# report what the port still does not do at runtime.
#
# Usage:
#   ./scripts/build-pig-freebsd.sh [path-to-pig-source]   # default: the repo above
#
# The build itself is ordinary cross-compilation: no cgo, no FreeBSD host, no
# cross-toolchain. What this script adds is the part a successful build cannot
# tell you - whether pkg/route has a FreeBSD backend yet, and what interface
# mode the tun comes up in - because both change what the plugin's route
# settings actually do. The checks read the source, so they update themselves as
# the port improves. See FREEBSD-STATUS.md.

set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
SRC=${1:-$(CDPATH= cd -- "$ROOT/.." && pwd)}
OUT=${TMPDIR:-/tmp}/pig-freebsd

[ -f "$SRC/go.mod" ] || { printf 'FAIL: %s has no go.mod\n' "$SRC" >&2; exit 1; }
command -v go >/dev/null 2>&1 || { printf 'FAIL: go not found\n' >&2; exit 1; }

if ! GOOS=freebsd GOARCH=amd64 CGO_ENABLED=0 go build -C "$SRC" -o "$OUT" ./cmd/pig; then
    printf '\nThe FreeBSD build fails. It is expected to succeed: the port is in\n'
    printf 'the tree (pkg/adapter/*_freebsd.go, pkg/network/sockopt_freebsd.go).\n'
    printf 'Nothing in .github/workflows builds GOOS=freebsd, so a regression is\n'
    printf 'only ever noticed here.\n'
    exit 1
fi

printf 'ok   built %s\n' "$OUT"
if command -v file >/dev/null 2>&1; then
    printf '     %s\n' "$(file -b "$OUT")"
fi

# --- what the binary cannot do yet, read from the tree -----------------------

ROUTES=$(ls "$SRC"/pkg/route/route_freebsd.go 2>/dev/null || true)
if [ -n "$ROUTES" ]; then
    printf 'ok   pkg/route has a FreeBSD backend: routes in the GUI are installed\n'
else
    printf 'note pkg/route has no FreeBSD backend, so pig installs no kernel routes.\n'
    printf '     Each tunnel keeps its own network (the connected route from\n'
    printf '     SIOCAIFADDR); every other network in the GUI needs a\n'
    printf '     System -> Routes entry. Check with: netstat -rn\n'
fi

if grep -q 'TUNSIFMODE.*IFF_\(NOARP\|POINTOPOINT\)' "$SRC/pkg/adapter/config_freebsd.go" 2>/dev/null; then
    printf 'ok   the tun comes up without address resolution\n'
else
    printf 'note the tun is asked for in broadcast mode and pig has no ARP responder,\n'
    printf '     so in-subnet traffic may stall on neighbour resolution. Check with:\n'
    printf '       ifconfig tun0; arp -n\n'
    printf '     FREEBSD-STATUS.md has the fix for each outcome.\n'
fi

printf '\nThree ways to use it:\n'
printf '  - copy it to the box as /usr/local/bin/pig, or run scripts/install-on-box.sh\n'
printf '  - pack it into the package: scripts/build-package-linux.py --pig-binary %s\n' "$OUT"
printf '    (that makes a FreeBSD/amd64-only package, so build one per architecture)\n'
