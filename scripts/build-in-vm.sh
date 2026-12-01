#!/bin/sh
#
# Run the package build inside a freshly booted FreeBSD VM.
#
# This is the guest half of scripts/../FREEBSD-VM.md: it pulls the plugin tree
# from the host over QEMU's user-mode network (the host is 10.0.2.2), gets a
# plugins checkout, and hands the work to build-package.sh. Safe to re-run.
#
# Usage, as root in the guest:
#   fetch -o - http://10.0.2.2:8000/build-in-vm.sh | sh
#
# The host must be serving this repository's opensense_plugin directory and this
# script on port 8000 - any static server does, e.g. from /tmp:
#   tar -C ~/pig -cf /tmp/opensense_plugin.tar opensense_plugin
#   cp opensense_plugin/scripts/build-in-vm.sh /tmp
#   python3 -m http.server 8000 --directory /tmp

set -eu

HOST=${HOST:-10.0.2.2:8000}
CHECKOUT=${CHECKOUT:-$HOME/plugins}
TARBALL=opensense_plugin.tar

command -v pkg >/dev/null || { printf 'FAIL: no pkg, is this FreeBSD?\n' >&2; exit 1; }

if [ ! -d "$CHECKOUT/net" ] || [ ! -f "$CHECKOUT/Mk/plugins.mk" ]; then
    if ! command -v git >/dev/null; then
        printf 'installing git\n'
        pkg install -y git
    fi
    printf 'cloning opnsense/plugins (once)\n'
    rm -rf "$CHECKOUT"
    git clone --depth=1 https://github.com/opnsense/plugins "$CHECKOUT"
fi
[ -f "$CHECKOUT/Mk/plugins.mk" ] || { printf 'FAIL: clone has no Mk/plugins.mk\n' >&2; exit 1; }

printf 'fetching the plugin tree from %s\n' "$HOST"
fetch -o "$HOME/$TARBALL" "http://$HOST/$TARBALL"
rm -rf "$HOME/opensense_plugin"
tar -xf "$HOME/$TARBALL" -C "$HOME"

SKIP_LINT=${SKIP_LINT:-1} \
    sh "$HOME/opensense_plugin/scripts/build-package.sh" "$CHECKOUT"

# The package name carries the version, so it is a glob here rather than a literal
# that goes stale on the next release: build-package.sh printed the exact path, and
# the directory is what scp needs either way.
printf '\npull it back to the host with:\n'
printf '  scp -P <forwarded port> "root@localhost:%s/*.pkg" %s\n' \
    "$CHECKOUT/net/pig/work/pkg" "$CHECKOUT/net/pig/work/pkg/"
