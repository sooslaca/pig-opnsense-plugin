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

.include "../../Mk/plugins.mk"
