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
# It installs the package, registers it with OPNsense, places the binary,
# regenerates the configd templates and restarts configd so the new actions show
# up. It does not enable the service and it does not open a firewall port: both
# are done in the GUI, see INSTALL.md. Nothing here contacts a package
# repository, and nothing here needs to: see INSTALL.md step 4 for what the
# plugins page will say afterwards, and step 10 for how to take it out again.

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

# OPNsense keeps its own list of plugin names in config.xml, under
# <system><firmware><plugins>, and reinstalls from that list after a firmware
# update. The GUI maintains it; `pkg install` does not touch it, which is why a
# hand-installed package shows as "(misconfigured)" on the plugins page.
# register.php is core's own tool for it, called here the way
# firmware/install.sh calls it. It only accepts a name whose files are on disk,
# hence running it after the install rather than before.
BASE=$(basename "$PKG" .pkg)
PLUGIN=${BASE%-*}
# A file named with no version (os-pig.pkg) must not lose a second field.
case $PLUGIN in os-*) ;; *) PLUGIN=$BASE ;; esac
REGISTER=/usr/local/opnsense/scripts/firmware/register.php
if [ -f "$REGISTER" ]; then
    printf 'registering %s with OPNsense\n' "$PLUGIN"
    "$REGISTER" install "$PLUGIN" \
        || printf 'warning: registration failed, do it by hand: see INSTALL.md\n' >&2
    if grep -q "<plugins>.*$PLUGIN" /conf/config.xml 2>/dev/null; then
        printf '  it is in /conf/config.xml\n'
    else
        printf 'warning: %s is not in /conf/config.xml; the plugins page will say\n' "$PLUGIN" >&2
        printf '         "(misconfigured)" and a firmware update will drop the plugin.\n' >&2
        printf '         See INSTALL.md step 4 before relying on it.\n' >&2
    fi
else
    printf 'note: %s is missing, so this is not an OPNsense box: no registration\n' "$REGISTER" >&2
fi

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

printf 'To take it out again: "configctl pig stop", then\n\n  sh %s remove %s\n\n' \
    "$REGISTER" "$PLUGIN"
printf 'not "pkg delete %s" on its own, which leaves the name registered: the\n' "$PLUGIN"
printf 'plugins page would say "(missing)" and the next firmware update would try\n'
printf 'to install it from a repository this box may not have. INSTALL.md step 10.\n'
