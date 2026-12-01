PLUGIN_NAME=		pig
PLUGIN_VERSION=		1.0
PLUGIN_REVISION=	0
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
