PLUGIN_NAME=		pig
# The version names the pig binary this package carries. PLUGIN_VERSION is the pig
# release inside it, PLUGIN_REVISION is our build number within that release, and
# plugins.mk joins them the way FreeBSD ports do, so this pair builds
# os-pig-<version>.pkg. Bump the revision for every release; reset it to 1 when
# PLUGIN_VERSION moves to a new pig release. A package's version is then enough to
# say which binary is in it, which a build date or a file size cannot.
#
# Two reasons the separator is pkg's `_` and not a `-`:
#   - pkg treats `_N` as its revision field, so it compares numerically:
#     0.2.4_2 < 0.2.4_3 < 0.2.5_1. Nothing publishes a bare version, since the
#     revision starts at 1, so the one ambiguous comparison (no revision versus
#     revision 1) never comes up.
#   - a semver reader would take 0.2.4-1 as a pre-release of 0.2.4, meaning older
#     than it, which is the opposite of what the number says here. The places that
#     cut the plugin name back out of the file name (scripts/install-on-box.sh and
#     the register call in the workflow) anchor on the first dash followed by a
#     digit, so they survive either spelling; pkg and the ports conventions that
#     write the name do not.
#
# tests/lint_plugin.py holds both fields to this: a plain x.y.z and a plain number.
#
# A version is issued once. release-pkg.yml takes the binary to embed from the tag
# this version names rather than from a form field, so a PLUGIN_VERSION naming a pig
# release that was never published fails the run rather than shipping a package that
# misreports itself, and it refuses to publish over a GitHub release that already
# exists: a second build behind one published version is a different binary answering
# to a name boxes were already told about, and they would never be offered the
# replacement. Rebuild the same pig release as _2, not as _1 again.
PLUGIN_VERSION=		0.2.6
PLUGIN_REVISION=	1
PLUGIN_COMMENT=		Packet Insertion Gear tunnel frontend
# GitHub's privacy address for the sooslaca account, so the package metadata
# names the maintainer without publishing a personal mailbox. Swap it for a
# plain address if you would rather it did.
PLUGIN_MAINTAINER=	sooslaca@users.noreply.github.com
PLUGIN_NO_ABI=		yes

# No PLUGIN_DEPENDS on purpose: the pig binary is not in the FreeBSD ports
# collection and the plugin must install on a machine that cannot reach any
# package repository. See README.md for how to place /usr/local/bin/pig.
#
# scripts/build-package-linux.py --pig-binary packs that binary in instead, which
# is not this Makefile's doing: it copies src/, and a binary is not in src/. That
# is deliberate, because a build through plugins.mk would then depend on a Go
# checkout sitting where the packager says it is, and upstream wants no compiled
# code in a plugin at all. So the embedded package is a distribution format, not a
# second plugin variant.

.include "../../Mk/plugins.mk"
