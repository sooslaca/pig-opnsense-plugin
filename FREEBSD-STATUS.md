# pig on FreeBSD: what the port covers, and the two things to check first

**The binary builds.** `make pig-freebsd` on any machine with a Go toolchain
produces the `/usr/local/bin/pig` the plugin manages; nothing here needs a
FreeBSD host. What the port does *not* yet do is install kernel routes, which
matters for the route fields in the plugin's GUI. Everything below is measured
on this machine (Linux, Go 1.27, x/sys v0.48.0), not inferred from docs.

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

## Two changes upstream, in no release yet

Found by reading, not by hitting them, and neither needs a FreeBSD host to write.
Both were submitted upstream, and **neither is in this checkout**: both files are
clean here, `applyRoute` still returns `nil` (`pkg/route/route_others.go:40-42`)
and the `TUNSIFMODE` call still asks for broadcast (`config_freebsd.go:167`). So a
`make pig-freebsd` run on this tree reproduces the release behaviour, gaps
included - building does not get either change for you:

| Change | Where it stands |
| --- | --- |
| `pkg/route/route_others.go`: `applyRoute` and `deleteRoute` return `errRoutesUnsupported` instead of `nil` | open as [PR #25](https://github.com/riraccuia/pig/pull/25), one file, +4-2, so the log reports the route as *not* added instead of leaving it looking added. Gap 1 shows what that changes and what it does not |
| `pkg/adapter/config_freebsd.go:167`: `IFF_NOARP` added to the `TUNSIFMODE` request | submitted in [PR #23](https://github.com/riraccuia/pig/pull/23) ("freebsd route err; noarp"), which was closed **unmerged** and whose branch is gone - its file list is empty now - so nothing open carries it: #25 touches `route_others.go` only. Gap 2 |

The routing-socket port that `b844dfb`'s own message promises ("currently lacking
support for OS routing which will come in as another PR soon") is the real fix for
the first one; this just stops the log from describing a route as installed until
that lands.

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

**So: a hub and a client whose tunnel networks are the ones in the GUI carry
traffic; a topology that needs a route outside them does not.** The fix is to
port the routing-socket manager - the darwin backend is the base, and
`golang.org/x/sys/unix` has `AF_ROUTE`, `RTM_ADD` and `RTM_DELETE` for
FreeBSD. Until then, OPNsense can do it instead: **System → Routes** entries
survive reboots and config sync, and `netstat -rn` shows them.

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

## What is proven without a FreeBSD box

| Claim | Evidence |
| --- | --- |
| The generated configuration is what pig accepts | `PIG=/path/to/pig tests/run_tests.sh` feeds fixtures through the generator and then through `pig -config <file> -to-cfg json`, hub and client both, against the current tree |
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
