# os-pig: an OPNsense plugin for pig

A service plugin for [pig](https://github.com/riraccuia/pig) — the tunnel
frontend in this repository — in the shape
[opnsense/plugins](https://github.com/opnsense/plugins) uses: a model, a GUI
page, REST endpoints, a configd action set and an rc script. It covers only
what pig needs to be configured, and the configuration it writes runs with no
network access at all.

> **Before anything else:** the binary is a download — every release from `v0.2.4` up
> carries `pig-freebsd-amd64.zip`, and `make pig-freebsd` builds it from any machine
> with Go if you would rather — though a package can carry it for you, which is what
> `--pig-binary` is for (see [Two packages](#two-packages)). That version is a floor
> and not a preference: an older binary installs no kernel routes on FreeBSD and drops
> a custom interface name without a word, and complains about neither, so
> `pig -version` is the only thing that tells them apart.
> **[FREEBSD-STATUS.md](FREEBSD-STATUS.md)** covers what the port does and does not do.

## Start here

| | |
| --- | --- |
| [INSTALL.md](INSTALL.md) | build the package, install it on a production box offline, verify, remove |
| [PKI.md](PKI.md) | CA and leaf certificates with `openssl`, no network |
| [FREEBSD-STATUS.md](FREEBSD-STATUS.md) | what the port implements, the two runtime gaps left, and the commands that settle each one |
| [FREEBSD-VM.md](FREEBSD-VM.md) | build the `.pkg` in a QEMU FreeBSD guest on Ubuntu, and which manifest fields vary by builder |
| `scripts/build-package-linux.py` | build the `.pkg` with no FreeBSD at all, with or without the binary inside, and diff it against a FreeBSD-built one |
| `.github/workflows/release-pkg.yml` | build both packages on demand and publish them as a GitHub release; the version comes from `net/pig/Makefile` |
| `tests/run_tests.sh` | generator → TOML → parsed by a real pig binary, then the package build |
| `tests/lint_plugin.py` | offline stand-in for `make lint` (no php/xmllint needed) |

## Layout

```
net/pig/                      the plugin, as a plugins checkout expects it
  Makefile                    PLUGIN_NAME=pig -> package os-pig
  src/etc/rc.d/os-pig         start/stop/status; checks the binary's arch, regenerates the config first
  src/etc/inc/plugins.inc.d/pig.inc   service + XMLRPC hooks core calls
  src/opnsense/mvc/app/
    models/OPNsense/Pig/      Pig.xml (the schema), ACL, Menu
    controllers/OPNsense/Pig/ page, general/tunnel/service APIs, two forms
    views/OPNsense/Pig/       index.volt: Settings and Tunnels tabs
    service/conf/actions.d/   actions_pig.conf -> configctl pig start|stop|...
    service/templates/        ospig -> /etc/rc.conf.d/ospig
    scripts/OPNsense/Pig/     generate_config.py: database -> TOML
tests/                        fixtures, expected output, the two checkers
scripts/                      build the package, with or without FreeBSD, install it, build the binary
```

## How a setting reaches the wire

```
GUI (Services -> Packet Insertion Gear)
  -> /api/pig/general/set, /api/pig/tunnel/*    write the model
  -> Apply: /api/pig/service/reconfigure         restart (pig cannot re-read)
  -> configd action "pig restart"                actions_pig.conf
  -> /usr/local/etc/rc.d/os-pig restart
       start_precmd: kldload -n if_tun, then
         generate_config.py -c /conf/config.xml -o /usr/local/etc/pig/pig.toml
       start: pig -config ..., pid in /var/run/ospig.pid
```

Nothing is written to `/usr/local/etc/pig/pig.toml` by hand. It is generated
from the database on every start, so what runs is what the GUI shows, and a
config restore regenerates it correctly on next start.

`ospig_enable` in `/etc/rc.conf.d/ospig` comes from the same `enabled` flag,
rendered by the configd template, so boot follows the GUI too.

## Air-gapped by construction

`generate_config.py` emits no `[tunnels.ice]` (so no STUN server and no MQTT
signalling broker), no `[tunnels.auth]` (so no OIDC/OAuth/JWT provider), and
trust is expressed only as local PEM paths. There is no DNS requirement: the
generator warns when a peer address is a hostname, precisely because a
closed network may have no resolver. The plugin needs no repository to install
and no ports to run — no `PLUGIN_DEPENDS`, standard-library-only Python, and
`pkg install --no-repo-update`. Built with `--pig-binary` it needs no second
file either, so one copy to the box is the whole install.
`tests/run_tests.sh` fails the build if any live line of the output mentions any
of those systems.

## Two packages

The same plugin tree builds two packages, which differ only in whether the pig
binary rides along:

| | plain | with the binary inside |
| --- | --- | --- |
| build | `scripts/build-package-linux.py` | the same, with `--pig-binary /path/to/pig-freebsd-amd64` |
| file | `dist/os-pig-<version>.pkg` | `dist/os-pig-<version>-with-binary-amd64.pkg` |
| size | about 19 KB | about 6 MB |
| installs `/usr/local/bin/pig` | no | yes, mode 0755 |
| what the box still needs | the binary, placed by hand or passed to `install-on-box.sh` | nothing |
| `tests/run_tests.sh` builds it and checks the payload | file count | file count, mode 0755, byte-identity, the description, and three refusals |
| release workflow | always built | built unless `embed: false` is passed |

The second is the one to hand over with one USB stick and no uplink: there is no
second file to lose. Note that both say `os-pig-<version>` inside — that suffix is a file
name, not part of the package's identity — so a package repository holds one of
them at a time, and replacing one with the other is not an upgrade as far as `pkg`
is concerned ([INSTALL.md](INSTALL.md) step 4). What it costs is the obvious thing — a package holding a
Go binary belongs to one architecture, and the plain package has never had to
claim that. Three consequences, each of which fails loudly rather than quietly:

* the packager reads the ELF header and refuses a Linux, an aarch64 or a
  truncated binary before it writes anything (`read_pig_binary`);
* the manifest still wildcard-grades its ABI, because pinning `--arch` would
  refuse other FreeBSD releases on the same architecture along with the other
  architectures, and installing anywhere is worth more here. So
  `src/etc/rc.d/os-pig` reads those same header bytes at start and declines to
  launch a binary that cannot exec, rather than writing a pid file for a process
  that never existed;
* `product_tree` now covers the binary's bytes, so the package's identity moves
  when the pig build moves. It is no longer a hash of this tree alone.

It is also the one place this plugin stops looking like an `opnsense/plugins`
plugin: upstream ships source and configuration, and a binary would come from a
port via `PLUGIN_DEPENDS` instead. The plain build is that shape; the embedded
one is a distribution format, and that is worth knowing before sending it
upstream.

## Deliberately absent

* **No firewall rules.** Opening a port on a production firewall is an
  operator's decision, so the hub's `listen_port` is documented in INSTALL.md
  instead of being automated.
* **No newsyslog fragment.** pig owns `/var/log/pig.log` and rotates it itself;
  it never reopens the file, so external rotation would strand its writes. See
  INSTALL.md.
* **No proxy adapters.** pig's `adapter_type` also accepts `http_proxy`,
  `socks_proxy` and `stdio`, for a host that cannot create a tun. The plugin
  leaves it at the default `tun`: routing traffic through a gateway is the
  entire point of running this on OPNsense.
* **No route checking of its own.** The plugin writes the *Tunnel routes* fields into
  the TOML and leaves installing them to pig, which has been able to do it on FreeBSD
  since `v0.2.4` — `pkg/route/route_bsd.go`, an `AF_ROUTE` routing socket. Nothing in
  the plugin reads the kernel table back, because on a supported binary there is
  nothing to report; on an older one there is, and it is silent. A `v0.2.3` binary
  logs `Routing <net> to <gw> via tun0` and never takes the claim back, so the check
  is `netstat -rn` together with `pig -version`, and on a box that cannot move, the
  routes belong in **System → Routes**, which core installs itself and which survives
  reboots and config sync. The FreeBSD special-casing that used to warn about every
  route field on this platform is gone from the generator, because on 0.2.4 the
  warning would be the wrong one. See [FREEBSD-STATUS.md](FREEBSD-STATUS.md).
* **No `pkg-plist`.** The plugins build system generates it from `src`.

Everything the plugin needs lives in this folder. The one exception is a bug
the testing found and that had to be fixed where it was: pig panicked on a nil
logger when `[log] file` was set without the optional `rotate_size`. Committed
upstream as `63eac13`, two files in `pkg/log` and `pkg/controller` plus tests, and
it is in `v0.2.3` — so the download, and a package built with `--pig-binary` from
it, already carry the fix. See [FREEBSD-STATUS.md](FREEBSD-STATUS.md).

## Checking it without OPNsense

Neither checker needs an OPNsense box, a network or a FreeBSD host:

```sh
sh tests/run_tests.sh                                    # generator, byte-exact
PIG=/path/to/pig sh tests/run_tests.sh                   # + pig parses the result
PIG_FREEBSD=/path/to/pig-freebsd-amd64 sh tests/run_tests.sh  # + a real binary packed in
python3 -I tests/lint_plugin.py                          # make-lint rules, offline
OPNSENSE_CORE=/path/to/core python3 -I tests/lint_plugin.py   # also resolve view partials
```

`lint_plugin.py` asserts the rule families upstream enforces (model XML style,
form vs model cross-references, shell syntax, executable bits, configd action and
template wiring, PSR-4 namespaces, packaging metadata) because those upstream
checks need php, phpcs, parallel-lint and xmllint, none of which are on this
machine. Read it as a re-derivation rather than a copy: building the package
showed that `Mk/lint.mk` in a plugins checkout is a one-line silent `.-include`
of `../core/Mk/lint.mk`, so the file that actually holds those rules belongs to
opnsense/core, it is not in this tree, and upstream `make lint` has not been run
against this plugin yet. Both checks here are clean: `all checks passed`, and 0
errors. The 4 warnings
the linter prints are all "set OPNSENSE_CORE" notes about view partials it
cannot resolve without a core checkout. `PLUGIN_MAINTAINER` is set to the
`sooslaca` GitHub address, so nothing in the tree is left as a placeholder
before you build the package.
