#!/bin/sh
#
# Install os-pig on an OPNsense box with no network access.
#
# Copy the .pkg built by scripts/build-package.sh onto the box (scp, USB stick,
# whatever you have), copy a FreeBSD pig binary alongside it, then run this
# script as root:
#
#   sh install-on-box.sh /tmp/os-pig-1.0.pkg /tmp/pig
#
# It installs the package, places the binary, regenerates the configd templates
# and restarts configd so the new actions show up. It does not enable the
# service and it does not open a firewall port: both are done in the GUI, see
# INSTALL.md. Nothing here contacts a package repository.

set -eu

[ "$(id -u)" -eq 0 ] || { printf 'run as root\n' >&2; exit 1; }
[ $# -eq 2 ] || { printf 'usage: %s <os-pig-<version>.pkg> <pig-binary>\n' "$0" >&2; exit 2; }

PKG=$1
BINARY=$2

[ -f "$PKG" ] || { printf 'FAIL: no such package: %s\n' "$PKG" >&2; exit 1; }
[ -f "$BINARY" ] || { printf 'FAIL: no such binary: %s\n' "$BINARY" >&2; exit 1; }

# A Linux binary installs happily and then fails to exec, which is a confusing
# way to find out. FreeBSD is tier1/amd64 for the plugins we care about.
if command -v file >/dev/null 2>&1; then
    if ! file "$BINARY" | grep -q 'FreeBSD'; then
        printf 'FAIL: %s is not a FreeBSD binary:\n      %s\n' "$BINARY" "$(file -b "$BINARY")" >&2
        printf '      build it with "make pig-freebsd" on any machine with Go; see INSTALL.md.\n' >&2
        exit 1
    fi
else
    printf 'warning: file(1) is unavailable, cannot check the binary belongs to FreeBSD\n' >&2
fi

printf 'installing %s\n' "$PKG"
# --no-repo-update: a box with no uplink would otherwise spend a minute timing
# out before installing anyway.
pkg install --yes --no-repo-update "$PKG" || {
    printf 'FAIL: pkg install failed\n' >&2
    exit 1
}

printf 'installing the pig binary as /usr/local/bin/pig\n'
install -m 0755 -o root -g wheel "$BINARY" /usr/local/bin/pig

printf 'checking the binary runs\n'
/usr/local/bin/pig -version 2>/dev/null || /usr/local/bin/pig -h >/dev/null 2>&1 \
    || printf 'warning: pig did not answer -version or -h, check it with: pig -h\n' >&2

printf 'regenerating configd templates\n'
configctl template reload OPNsense/Pig || printf 'warning: template reload failed\n' >&2
configctl configd actions 2>/dev/null | grep -q '^pig start$' \
    || printf 'warning: configd does not list "pig start" yet; restart configd (see INSTALL.md)\n' >&2

cat <<'END'

Installed. Now, in the GUI:

  1. Services -> Packet Insertion Gear: add tunnels, save, then Apply.
  2. Firewall -> Rules: allow the underlink port on the WAN/lan interface.
     The plugin never writes firewall rules for you.
  3. Service status: check "Packet Insertion Gear" starts and stays running.

Logs: /var/log/pig.log (pig's own, self-rotating) and /var/log/pig.out
(startup failures, panics, and the generator's warnings). See INSTALL.md
and PKI.md.

One FreeBSD caveat: pig keeps the connected route for each tunnel's own
network and installs no others, so a network listed in "Tunnel routes"
that is outside that address needs a System -> Routes entry. Run
"configctl pig restart" afterwards and watch /var/log/pig.out for the
generator saying so. FREEBSD-STATUS.md explains why.
END
