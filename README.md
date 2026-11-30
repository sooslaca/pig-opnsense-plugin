# os-pig: an OPNsense plugin for pig

A service plugin for [pig](https://github.com/riraccuia/pig) — the tunnel
frontend in this repository — in the shape
[opnsense/plugins](https://github.com/opnsense/plugins) uses: a model, a GUI
page, REST endpoints, a configd action set and an rc script. It covers only
what pig needs to be configured, and the configuration it writes runs with no
network access at all.

> **Before anything else:** the binary is a download — release `v0.2.2` carries
> `pig-freebsd-amd64.zip`, and `make pig-freebsd` builds it from any machine with
> Go if you would rather — but the port does not install kernel routes, so the
> route fields in the GUI are the thing to read about first:
> **[FREEBSD-STATUS.md](FREEBSD-STATUS.md)**.

## Start here

| | |
| --- | --- |
| [INSTALL.md](INSTALL.md) | build the package, install it on a production box offline, verify, remove |
| [PKI.md](PKI.md) | CA and leaf certificates with `openssl`, no network |
| [FREEBSD-STATUS.md](FREEBSD-STATUS.md) | what the port implements, the two runtime gaps left, and the commands that settle each one |
| [FREEBSD-VM.md](FREEBSD-VM.md) | build the `.pkg` in a QEMU FreeBSD guest on Ubuntu, and which manifest fields vary by builder |
| `scripts/build-package-linux.py` | build the `.pkg` with no FreeBSD at all, and diff it against a FreeBSD-built one |
| `.github/workflows/release-pkg.yml` | build it on demand and publish the result as a GitHub release; the version comes from `net/pig/Makefile` |
| `tests/run_tests.sh` | generator → TOML → parsed by a real pig binary, then the package build |
| `tests/lint_plugin.py` | offline stand-in for `make lint` (no php/xmllint needed) |

## Layout

```
net/pig/                      the plugin, as a plugins checkout expects it
  Makefile                    PLUGIN_NAME=pig -> package os-pig
  src/etc/rc.d/os-pig         start/stop/status; regenerates the config first
  src/etc/inc/plugins.inc.d/pig.inc   service + XMLRPC hooks core calls
  src/opnsense/mvc/app/
    models/OPNsense/Pig/      Pig.xml (the schema), ACL, Menu
    controllers/OPNsense/Pig/ page, general/tunnel/service APIs, two forms
    views/OPNsense/Pig/       index.volt: Settings and Tunnels tabs
    service/conf/actions.d/   actions_pig.conf -> configctl pig start|stop|...
    service/templates/        ospig -> /etc/rc.conf.d/os-pig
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
       start: pig -config ..., pid in /var/run/os-pig.pid
```

Nothing is written to `/usr/local/etc/pig/pig.toml` by hand. It is generated
from the database on every start, so what runs is what the GUI shows, and a
config restore regenerates it correctly on next start.

`ospig_enable` in `/etc/rc.conf.d/os-pig` comes from the same `enabled` flag,
rendered by the configd template, so boot follows the GUI too.

## Air-gapped by construction

`generate_config.py` emits no `[tunnels.ice]` (so no STUN server and no MQTT
signalling broker), no `[tunnels.auth]` (so no OIDC/OAuth/JWT provider), and
trust is expressed only as local PEM paths. There is no DNS requirement: the
generator warns when a peer address is a hostname, precisely because a
closed network may have no resolver. The plugin needs no repository to install
and no ports to run — no `PLUGIN_DEPENDS`, standard-library-only Python, and
`pkg install --no-repo-update`. `tests/run_tests.sh` fails the build if any
live line of the output mentions any of those systems.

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
* **No kernel routes, and a warning about it.** pig's FreeBSD build has no
  routing-socket backend, so only the connected route for each tunnel's own
  network exists. Two things say so: the generator warns on stderr whenever a
  tunnel asks for a route outside that network, and pig logs
  `route management not implemented for this platform` for each route it cannot
  add - that second one only from this tree, not from the `v0.2.2` binary, which
  announces the route and then stays quiet. **System → Routes** is where those
  belong instead. See [FREEBSD-STATUS.md](FREEBSD-STATUS.md).
* **No `pkg-plist`.** The plugins build system generates it from `src`.

Everything the plugin needs lives in this folder. The one exception is a bug
the testing found and that had to be fixed where it was: pig panicked on a nil
logger when `[log] file` was set without the optional `rotate_size`. Committed
upstream as `63eac13`, two files in `pkg/log` and `pkg/controller` plus tests —
see [FREEBSD-STATUS.md](FREEBSD-STATUS.md).

## Checking it without OPNsense

Neither checker needs an OPNsense box, a network or a FreeBSD host:

```sh
sh tests/run_tests.sh                                    # generator, byte-exact
PIG=/path/to/pig sh tests/run_tests.sh                   # + pig parses the result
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
