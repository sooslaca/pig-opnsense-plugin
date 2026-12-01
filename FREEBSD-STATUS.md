# pig on FreeBSD: what the port covers, and the two things to check first

**The binary builds.** `make pig-freebsd` on any machine with a Go toolchain
produces the `/usr/local/bin/pig` the plugin manages; nothing here needs a
FreeBSD host. What the port did not do - install kernel routes, which matters for
the route fields in the plugin's GUI - has a backend now, but only on the
unreleased branch `feat/freebsd-route-and-more`, so the `v0.2.3` download still
installs none. Everything below is measured on this machine (Linux, Go 1.27,
x/sys v0.48.0), not inferred from docs.

```
$ make pig-freebsd
GOOS=freebsd GOARCH=amd64 PIG_BINNAME=pig-freebsd-amd64 make pig
CGO_ENABLED=0 GOOS=freebsd GOARCH=amd64 go build -ldflags='-s -w' \
    -o bin/pig-freebsd-amd64 ./cmd/pig

$ file bin/pig-freebsd-amd64
ELF 64-bit LSB executable, x86-64, version 1 (FreeBSD), statically linked,
... for FreeBSD 12.3, FreeBSD-style, not stripped
```

That target stamps no version, so the result answers `pig -version` with
`v0.0.0-localdev` (`cmd/pig/main.go:31`) - which is a useful thing to see, because
it says the binary came from this tree rather than from a release. The release
workflow is what injects the tag with `-X main.Version`.

`go build ./...` and `go vet ./...` are clean for `GOOS=freebsd`, and `cmd/pig`
also cross-builds for `386`, `arm`, `arm64` and `riscv64`. There is no cgo in
the tree, so cross-compiling needs no toolchain beyond Go.

It is in a release: `v0.2.3`, tagged at `af346b132`, published 2026-11-30,
carries `pig-freebsd-amd64.zip` - 6,266,463 bytes, sha256
`709aa7147f00b525b576e26e4fc30231f95fc83e71f7c4c0c53260a0414afd10`, which is what
the release publishes and what the download hashed to here. Unpacked it holds one
file of 15,847,594 bytes, and `file(1)` calls it `ELF 64-bit LSB executable,
x86-64, version 1 (FreeBSD), statically linked, ... for FreeBSD 12.3,
FreeBSD-style, stripped`. The tag is stamped into it
(`-X main.Version=${{ github.ref_name }}` in the workflow, and the string
`v0.2.3` is in the binary), so `pig -version` answers `v0.2.3` - not something run
here, since this machine is Linux and the binary is not. The plugin needs no build
step for the binary either way; INSTALL.md step 2 is the download.

Two things to know about that asset. Neither of the two changes below is in it: it
describes routes as installed and asks the tun to come up broadcast, exactly as
`v0.2.2` did, which is checkable without a FreeBSD box
because a stripped Go binary keeps its string literals - `strings` finds no
`not implemented for this platform` in it. And `af346b132` is not in this clone at
all: this checkout sits at `8e608c6`, so the release line has moved ahead of the
commit everything above was measured on. Fetch before comparing a local build
against a release build.

What the release does not have is a check on every push. `release-tag.yml` is the
only workflow in the repository and it fires on a tag, so nothing builds
`GOOS=freebsd` between releases and the port can regress silently. See the CI
section at the end.

## What landed

| Was | Now |
| --- | --- |
| `pkg/route/route_others.go` stub did not satisfy `Manager`, so every non-darwin/linux/windows platform failed to compile | stub methods match the interface (`applyRoute`/`deleteRoute`/`loadRoutes`/`startWatch`), so the platform builds |
| `pkg/network/sockopt_others.go` used `IP_PMTUDISC_PROBE`, which x/sys defines only for Linux | `pkg/network/sockopt_freebsd.go` sets `IPV6_DONTFRAG`, plus `SO_REUSEADDR`/`SO_REUSEPORT` |
| no `newAdapter` for FreeBSD | `pkg/adapter/adapter_freebsd.go` + `config_freebsd.go`: `/dev/tun`, `TUNSIFHEAD`, `TUNSIFMODE`, `TUNSIFPID`, `SIOCAIFADDR`/`SIOCAIFADDR_IN6`, `SIOCSIFMTU`, hand-rolled ioctl numbers for what x/sys does not export |
| OAuth wanted a browser launcher | `pkg/auth/oauth/browser_freebsd.go` (unused by this plugin: the generated config has no `[tunnels.auth]`) |

The adapter reads and writes 4-byte address-family-prefixed frames, which is
what `TUNSIFHEAD` mode requires, and `Write()` accepts IPv4 and IPv6 only.

## Three changes upstream, in no release yet

Found by reading, not by hitting them, and none needs a FreeBSD host to write.
Two are in the branch `feat/freebsd-route-and-more`, which was cut at `af346b1` -
the commit `v0.2.3` is tagged at - so the branch *is* the release plus three
commits, and the next release will be that content unless more lands first. **None
of it is in this checkout**, which sits behind the release: `applyRoute` still
returns `nil` (`pkg/route/route_others.go:40-42`) and the `TUNSIFMODE` call still
asks for broadcast (`config_freebsd.go:167`). A `make pig-freebsd` run on this
tree therefore reproduces the release behaviour, gaps included - building does not
get any of the three for you:

| Change | Where it stands |
| --- | --- |
| `pkg/route`: a routing-socket backend for FreeBSD | `2878b19` on the branch. `pkg/route/route_bsd.go` holds the socket (`AF_ROUTE`, `SOCK_RAW`), the `RTM_ADD`/`RTM_DELETE` message builder and the watch, with `route_bsd_darwin.go` and `route_bsd_freebsd.go` for what differs; `route_others.go` keeps the stub for the rest. This is the fix the `b844dfb` message promised ("currently lacking support for OS routing which will come in as another PR soon"). Gap 1 is closed by it - see the note there for what the plugin then has to change |
| `pkg/route/route_others.go`: `applyRoute` and `deleteRoute` return `errRoutesUnsupported` instead of `nil` | [PR #25](https://github.com/riraccuia/pig/pull/25), one file, +4-2, so the log reports the route as *not* added instead of leaving it looking added. Merged into that branch as `fe08054`, and on the branch it only ever speaks for the platforms the new backend does not cover. Gap 1 shows what that changes and what it does not |
| `pkg/adapter/config_freebsd.go`: `IFF_NOARP` added to the `TUNSIFMODE` request | still nowhere. It came in [PR #23](https://github.com/riraccuia/pig/pull/23) ("freebsd route err; noarp"), which was closed **unmerged** and whose branch is gone - its file list is empty now - and the branch above does not carry it either. Gap 2 |

The branch also renames the tun to a name from the configuration (`6ee4049`, TOML
key `adapter_name`), which is what the plugin's Interface name field is for; the
kernel rules that field is written against are in the naming section below. The
branch cross-builds clean here - `CGO_ENABLED=0 GOOS=freebsd GOARCH=amd64 go build
./cmd/pig` and `go vet` on `pkg/route` and `pkg/adapter`, both quiet - which is as
far as a Linux machine can take it: `AF_ROUTE` message formats are only proven on
a box.

## Gap 1 - pig does not install kernel routes on FreeBSD (certain, from the code)

`pkg/route` still has real backends for three platforms only:

```
$ grep -m1 "go:build" pkg/route/route_*.go
pkg/route/route_windows.go://go:build windows
pkg/route/route_others.go://go:build !darwin && !linux && !windows

$ ls pkg/route/route_*.go
route_darwin.go   route_linux.go   route_others.go   route_windows.go
```

`darwin` and `linux` need no tag - the file name selects them. `route_others.go`
is therefore FreeBSD's, and it holds no routing at all: `applyRoute` and
`deleteRoute` return `errRoutesUnsupported`, and `loadRoutes` returns nothing.
The other three backends are netlink (linux), a routing socket (darwin) and
`iphlpapi.dll` (windows).

FreeBSD gets the stub, and `loadRoutes` returns nothing, so the manager's
in-memory table is empty too. What that means per route type, following
`pkg/controller/route.go` into `pkg/route/manager.go:179`:

| GUI field | route type | on FreeBSD |
| --- | --- | --- |
| Tunnel networks (`tunnel_address`) | - | **works.** `addAdapterAddressV4` (`pkg/adapter/config_freebsd.go:295`) assigns the address with `SIOCAIFADDR`, and that creates the connected route for the subnet |
| Tunnel routes outside that subnet | `tunnel` | **not installed, and the log says so.** The route has a gateway, so `applyRoute` runs and returns `errRoutesUnsupported`: the Info line announcing it (`Routing 10.66.9.0/24 to 10.66.0.1 via tun0`, `pkg/controller/route.go:108`) is followed by `Failed to add tunnel route for 10.66.9.0/24: route management not implemented for this platform` (`pkg/controller/route.go:128`) |
| Static routes (gateway + interface) | `static` | **not installed**, same path, announced as `Adding static route 10.66.9.0/24 via interface <igb0>, gateway <192.168.1.1>` (`pkg/controller/route.go:116`) and then failed the same way |
| Bypass routes | `bypass` | **fails visibly.** Gateway is nil, so `AddRoute` calls `FindBestRoute` first, the empty table answers `no route found for <net>`, and `pkg/controller/route.go:128` logs `Failed to add bypass route for <net>: ...`. No route, no tunnel failure |

Nothing here stops pig from starting. A failed route comes back `nil` from
`RouteAdd` and `RouteAddBulk` drops the nils (`pkg/controller/route.go:76`), so
teardown never chases a route that was never installed, and an uninstalled route
is never tracked, so `Cleanup` has nothing to delete at shutdown. The three places
that do see the error - add, remove and `Cleanup` - all log it with `Errorf`
instead of exiting. `route.NewManager` cannot fail on the stub backend at all, and
the only consumer of the routing table for dialing is the bypass dialer, which is
attached to the ICE signalling dialer
(`pkg/controller/dial_ice.go:49`, `pkg/controller/listen_ice.go:51`). The
air-gapped configuration this plugin writes emits no `[tunnels.ice]`, so that
path is never taken.

**So, on `v0.2.3`: a hub and a client whose tunnel networks are the ones in the
GUI carry traffic; a topology that needs a route outside them does not.** The fix
was to port the routing-socket manager - the darwin backend as the base, with
`AF_ROUTE`, `RTM_ADD` and `RTM_DELETE` from `golang.org/x/sys/unix` - and
`2878b19` on the branch is that port, so once it is released the table above
describes the release only. Until then, OPNsense can do it instead: **System →
Routes** entries survive reboots and config sync, and `netstat -rn` shows them.

The plugin takes the same view, and it is one line to undo when the release
lands: `PIG_INSTALLS_ROUTES = platform.system() != "FreeBSD"`
(`generate_config.py`) is what makes a FreeBSD box warn about every route field
in the GUI, and `warn_routes_pig_cannot_install()` is the warning it prints.
Flipping it against a binary built from the branch would hide the warning from a
`v0.2.3` box, so it goes with the version check the Interface name help text
already asks the operator to make by eye.

## Gap 2 - the tun came up broadcast with nothing behind it to answer ARP (a closed PR fixes it, verify on the box)

`pkg/adapter/config_freebsd.go:167` sets the interface mode explicitly, in the
release and in this checkout alike:

```go
if err = unix.IoctlSetPointerInt(fd, TUNSIFMODE, unix.IFF_BROADCAST|unix.IFF_MULTICAST); err != nil {
```

`IFF_NOARP` is what PR #23 added to that list, and it is defined for FreeBSD in
x/sys v0.48.0. What follows is why the call needed it as `v0.2.3` stands. On Linux
the same adapter
sets only `IFF_TUN|IFF_NO_PI` (`pkg/adapter/config_linux.go:70`) and leaves the
rest to the driver, which is why any Linux tun device reports
`POINTOPOINT,NOARP`: nothing ever has to be resolved. There is no ARP code in
pig at all - the only case-insensitive match in the whole tree is the word
"Ramp" in a test name, `grep -ril arp pkg` - and this adapter could not carry an
ARP frame even if it had one: `Write()` maps only first nibbles 4 and 6 to an
address family (`adapter_freebsd.go:99-106`).

`SIOCAIFADDR` is also called with `Dest` equal to `Addr`
(`config_freebsd.go:315-317`), so there is no point-to-point destination either.

That adds up to: with the `v0.2.3` binary on a FreeBSD hub the kernel will want to
resolve `10.66.0.x` on the tun, nothing will answer, and in-subnet traffic will
stall even though the connected route is there. **That is inference from the
source, not a measured failure**, and `IFF_NOARP` only *asks* the kernel to stop
resolving - whether `if_tun` honours every flag in a `TUNSIFMODE` request is
something only a box can settle - so this is still the first thing to look at:

```sh
ifconfig tun0        # NOARP in the flags? or BROADCAST without it?
arp -an              # anything INCOMPLETE for the tunnel network?
ping -c 3 <peer tunnel address>
```

`NOARP` there means the request took and nothing needs resolving. `BROADCAST`
without it means `if_tun` filtered the flag and the stall is still real, which is
worth reporting upstream; until it is fixed, a /32 tunnel address per end plus
**System → Routes** entries keep the traffic off the resolution path entirely. A
hub serving many peers from one subnet wants `IFF_POINTOPOINT` per peer or an ARP
responder inside pig either way, and that is a larger change than a flag.

`arp -s` is not the escape hatch: a static entry needs a link-layer address for
the peer, and a `tun` in IP mode has none to give it. The shape that does work
without touching pig is a /32 tunnel address per end plus a **System → Routes**
entry per far network, which turns this into Gap 1, where the remedy is already
known.

## Naming the tun: what the kernel allows

The plugin offers an Interface name per tunnel - `adapter_name` in the generated
TOML, `renameTUN()` in `pkg/adapter/config_freebsd.go` on the branch - so that a
tunnel can be given a name OPNsense will list for firewall rules, which is
INSTALL.md step 7. The kernel's rules are what that field is written against, and
they are looser than `ifconfig(8)` makes them sound. From `sys/net/if.c`
(`freebsd-src` at `main`, fetched here rather than recalled):

```c
case SIOCSIFNAME:
        error = priv_check(td, PRIV_NET_SETIFNAME);
        ...
        error = copyinstr(ifr_data_get_ptr(ifr), new_name, IFNAMSIZ, NULL);
        ...
        error = if_rename(ifp, new_name);
```

Two consequences. The new name arrives through `ifr_data` **as a pointer**, not
through `ifr_ifru.ifr_newname`, which is the slot a `SIOCSIFNAME` on Linux reads:
the branch is right to fill an `ifreq` whose union holds
`uintptr(unsafe.Pointer(&newnp[0]))`, and a port that copied Linux's
`ifr_newname` would hand the kernel a name where it expects an address.
`copyinstr` also means the name must be NUL-terminated within `IFNAMSIZ`, which is
what the branch's `len(newName) >= unix.IFNAMSIZ` guard is for.

`if_rename()` then takes anything non-empty:

```c
        if (new_name[0] == '\0')
                return (EINVAL);
        if (strcmp(new_name, ifp->if_xname) == 0)
                return (0);
        if (ifunit(new_name) != NULL)
                return (EEXIST);
```

No driver-name prefix is required and no trailing unit number, so `tun0` renames
to `pighub`, not only to `pighub0`. The renaming-with-alias behaviour the man page
describes - a `defvar` so that `lan1` finds `em1` - is `ifconfig(8)` userland, and
nothing here goes through it. What does bind a name is `ifunit()`: one name, one
interface, so the second tunnel to ask for a name gets `EEXIST`, and a name a real
interface already holds takes that tunnel down at startup. Which is why
`generate_config.py` refuses a duplicate before writing the file and why
`pig_devices()` re-checks the same shape before offering a device to core - and
why the kernel being lenient is not the end of it: a name with a space or a slash
is accepted here and then behaves badly in every userland tool that splits a name
from its unit, so the model masks the field to one letter then letters and digits,
at most 15 characters.

Two things the branch leaves on the table, worth a note on the pull request that
carries it:

* `renameTUN()` announces itself with `fmt.Printf("renameTUN: netfd=%d, oldName=%s,
  newName=%s\n", ...)`, so a start writes to stdout - into `/var/log/pig.out`,
  beside the rc script's own output - rather than through the logger the rest of
  the package uses. It is the only `Printf` in `pkg/adapter`.
* Length is the only validation, and `unix.ByteSliceFromString(config.Name)` on
  Linux discards its error, so a name carrying an embedded NUL truncates silently
  there. The GUI cannot produce either case; a hand-edited `/usr/local/etc/pig/pig.toml`
  can.

## What is proven without a FreeBSD box

| Claim | Evidence |
| --- | --- |
| The generated configuration is what pig accepts | `PIG=/path/to/pig tests/run_tests.sh` feeds fixtures through the generator and then through `pig -config <file> -to-cfg json`, hub and client both, against the current tree |
| ... and what the release accepts | the same harness against a build of the `v0.2.3` tag: exit 0, and `adapter_name` is *absent* from its `-to-cfg json` echo. A key the adapter table does not know is dropped without a word - `AdapterConfig.UnmarshalTOML` (`pkg/config/marshal.go:55`) reads `adapter_type` and `adapter_config` only, and nothing in the tree consults `Undecoded()` - so a `v0.2.3` box keeps the `tun` naming and says nothing about it. The nested `[adapter.adapter_config]` shape is the one it does read, which is why the generator writes it nested |
| ... and what the branch accepts | the same harness against a branch build, whose echo carries `"adapter_name": "pighub"` next to the address and the MTU |
| A name the kernel would refuse never reaches it | `tests/run_tests.sh` renders a database whose tunnels claim a duplicate name and a name with a dash, and asserts each is dropped from the TOML with a warning on stderr; `tests/pig_devices_test.php` asserts `pig_devices()` offers only the names that survived |
| It runs | hub `listen` + client `connect` over `tun` (10.66.0.1/24 ↔ 10.66.0.2/24), 3/3 pings in a network namespace with no default route |
| It is air-gapped | the harness greps the output for `stun|mqtt|broker|nextcloud|hivemq|oidc|oauth|jwt|auth` outside comments and fails on a hit |
| The plugin tree passes the upstream style rules | `tests/lint_plugin.py`, an offline stand-in for `make lint`: 0 errors, and the 4 warnings it does print are all "set OPNSENSE_CORE" notes about view partials it cannot resolve without a core checkout |

## The runtime pitfall found while testing, now merged

With `[log] file` set and `rotate_size` absent, pig panicked on a nil logger in
`pkg/controller.(*Controller).doStartServer` (`pkg/controller/server.go:37`)
instead of logging at the default destination. `rotate_size` is optional, so a
config that leaves it out decodes to a nil `any`, which
`RotateSizeFromRotateString` rejected as invalid input; `setupLogger` returned
that error and `Controller.WithConfig` - a builder step, so it has no error to
return - discarded it, leaving `c.logger` nil for the first `Infof` to
dereference.

Fixed upstream in `63eac13` ("guard nil logger; defaultRotateSize"), which
`v0.2.3` contains: an absent
value now takes the documented 5 MB default, and `WithConfig` falls back to a
stderr logger and says why, so an unusable `log.file` or a malformed
`rotate_size` degrades logging instead of killing the tunnel. `pkg/log/rotate_test.go`
and `pkg/controller/controller_test.go` cover both halves and fail against the
unfixed tree.

The generator still emits `rotate_size = "10m"` explicitly and the fixtures
assert it - the plugin should state its own log size rather than inherit a
default that may change.

## CI

The FreeBSD asset came out of cross-compiling: `TARGETS` in
`release-tag.yml` names the runner that builds each target, one job per runner
OS, and the FreeBSD line reads

```
freebsd-amd64|ubuntu-latest|freebsd|amd64||
```

with `CGO_ENABLED: "0"` set for the whole workflow. Every build that
`ubuntu-latest` leg asks for was run here first - `pig` and `signtool` for
linux/amd64, linux/arm64, linux/arm with `GOARM`, darwin/amd64, darwin/arm64 and
freebsd/amd64 - and all of them compile from Linux because the tree has no cgo.

Three defects stood between that commit and a published asset, all in the same
file, and each one fails the whole *release* rather than just the FreeBSD build,
because `release` is `needs: [build]` and a failed matrix leg fails the build
job:

* The new target asked for `os: freebsd-latest`. GitHub hosts no FreeBSD runner,
  so that job gets no runner at all. `7a3d133` switched it to `ubuntu-latest`.
* `matrix.os` still listed `macos-latest` after every target had been given a
  runner, and no target names it: that job builds nothing, hits its own
  empty-target guard and exits 1.
* The loop matched on `RUNNER_OS`, which is GitHub's own reserved variable
  (`Linux`, `Windows`, `macOS`) and never equals `ubuntu-latest`. It only worked
  because the step re-declared that name. `8e608c6` dropped the dead matrix
  entry and renamed the variable to `MATRIX_OS`.

What is still missing is a check on every push: `release-tag.yml` is the only
workflow in the repository and it fires on a tag, so nothing builds
`GOOS=freebsd` between releases and the port can regress silently. The check is
`GOOS=freebsd go build ./cmd/pig`; `scripts/build-pig-freebsd.sh` runs it and
prints what the port still does not do at runtime.
