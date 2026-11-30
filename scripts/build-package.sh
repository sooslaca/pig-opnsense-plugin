#!/bin/sh
#
# Build the os-pig package inside an opnsense/plugins checkout.
#
# The plugin is a plain directory in this repository; a package is only ever
# produced by the plugins build system (Mk/plugins.mk), which needs the rest of
# the checkout around it. This script copies the plugin into a checkout and
# runs the build there, then tells you where the .pkg landed.
#
# Usage:
#   ./scripts/build-package.sh /path/to/plugins
#
# Run it on a machine that can build FreeBSD packages - normally the OPNsense
# box itself or a jail of the same OPNsense release. Nothing here talks to a
# package repository: see INSTALL.md for the cases where that is not true and
# what to do about it.
#
# No FreeBSD to hand? scripts/build-package-linux.py writes the same container on
# any machine with Python 3 and zstd, and its --compare mode diffs against what
# this script produces, so the two can be kept honest against each other.

set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PLUGIN="$ROOT/net/pig"

[ $# -eq 1 ] || { printf 'usage: %s /path/to/plugins\n' "$0" >&2; exit 2; }
CHECKOUT=$(CDPATH= cd -- "$1" 2>/dev/null && pwd) \
    || { printf 'FAIL: %s is not a directory\n' "$1" >&2; exit 1; }

[ -f "$CHECKOUT/Mk/plugins.mk" ] \
    || { printf 'FAIL: %s is not an opnsense/plugins checkout (no Mk/plugins.mk)\n' "$CHECKOUT" >&2; exit 1; }
[ -f "$PLUGIN/Makefile" ] || { printf 'FAIL: plugin not found at %s\n' "$PLUGIN" >&2; exit 1; }

printf 'copying %s -> %s/net/pig\n' "$PLUGIN" "$CHECKOUT"
rm -rf "$CHECKOUT/net/pig"
cp -a "$PLUGIN" "$CHECKOUT/net/pig"

# make lint is the upstream style gate, and the cheapest thing that catches a
# bad model before the packaging step. What it needs is not what it looks like:
# Mk/lint.mk in a plugins checkout is a one-line shim that .-includes
# ../core/Mk/lint.mk from an opnsense/core checkout sitting beside the plugins
# one. The include is silent, so without core there is no lint target at all
# and make says "don't know how to make lint" - which reads like a broken plugin
# and is not one. The rules themselves then want php and xmllint.
CORE_LINT="$CHECKOUT/../core/Mk/lint.mk"
if [ "${SKIP_LINT:-0}" = "1" ]; then
    printf 'skipping make lint (SKIP_LINT=1)\n'
    printf '  run %s/tests/lint_plugin.py instead if you have not linted yet\n' "$ROOT"
elif [ ! -f "$CORE_LINT" ]; then
    printf 'no lint target: %s does not exist\n' "$CORE_LINT"
    printf '  upstream lint rules live in opnsense/core, which a plugins-only\n'
    printf '  checkout does not have. Clone it beside this checkout, or run\n'
    printf '  %s/tests/lint_plugin.py, which needs neither.\n' "$ROOT"
else
    printf 'linting\n'
    (cd "$CHECKOUT/net/pig" && make lint) || {
        printf 'FAIL: make lint rejected the plugin.\n' >&2
        printf '      Fix it, or re-run with SKIP_LINT=1 if lint itself is missing\n' >&2
        printf '      tools on this box (see tests/lint_plugin.py for an offline check).\n' >&2
        exit 1
    }
fi

# plugins.mk builds the development variant by default (PLUGIN_DEVEL is yes on
# the plugins repository's development branch), which names the package
# os-pig-devel-<version> and sets product_conflicts: os-pig, product_tier: 4.
# Clearing PLUGIN_DEVEL builds the release variant: os-pig-<version>,
# product_conflicts: os-pig-devel, product_tier 3.
#
# Clear the flag, not PLUGIN_SUFFIX. Forcing the suffix empty renames the
# package but keeps the rest of the development variant, and the result is
# os-pig declaring a conflict with os-pig - which OPNsense reads as "os-pig is
# obsolete" and drops from its plugin list, so the GUI calls the plugin
# misconfigured however often you re-register it. DEVEL=1 keeps the default.
printf 'packaging\n'
if [ "${DEVEL:-0}" = "1" ]; then
    (cd "$CHECKOUT/net/pig" && make package)
    WANTED="os-pig-devel-*.pkg"
else
    (cd "$CHECKOUT/net/pig" && make PLUGIN_DEVEL= package)
    WANTED="os-pig-[0-9]*.pkg"
fi

PKG=$(ls -1t "$CHECKOUT/net/pig/work/pkg/"$WANTED 2>/dev/null | head -n 1 || true)
[ -n "$PKG" ] || { printf 'FAIL: make package produced no %s\n' "$WANTED" >&2; exit 1; }

# pkg 2.x has no `pkg read`; a .pkg is a zstd tar, so the manifest is one tar
# read away. These are the fields that depend on the build machine rather than
# on this tree, which is why they are worth looking at before shipping.
printf '\npackage built:\n  %s\n' "$PKG"
printf '  payload files: %s\n' "$(tar -tf "$PKG" | grep -c '^/')"
tar -xOf "$PKG" +COMPACT_MANIFEST 2>/dev/null \
    | tr ',' '\n' | grep '"\(abi\|arch\|version\|maintainer\)"' | sed 's/^ */  /' || true

printf '\ninstall it on the box with:\n  %s %s\n' \
    "$ROOT/scripts/install-on-box.sh" "$PKG"
