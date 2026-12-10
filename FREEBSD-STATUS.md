# pig on FreeBSD: what the port covers, and the two things to check first

**The binary builds.** `make pig-freebsd` on any machine with a Go toolchain
produces the `/usr/local/bin/pig` the plugin manages; nothing here needs a
FreeBSD host. What the port did not do -
install kernel routes, which matters for the route fields in the plugin's GUI -
has a backend since `v0.2.4`, which also brought
`adapter_name`, the interface name this plugin adds firewall rules through. Every
release since has carried both; the measurements below were taken against `v0.2.6`
(`b1b26a5`, published 2026-12-10), and `PLUGIN_VERSION` in `net/pig/Makefile` is what
says which release this package is built for.
**The plugin needs 0.2.4 or newer** and carries no compatibility path for `v0.2.3` or
any older binary: an old one accepts the configuration, ignores the name and installs
no routes, and complains about neither, so `pig -version` is the only thing that tells
them apart. Everything below is measured on this machine (Linux, Go 1.27, x/sys
v0.48.0), not inferred from docs.

```
$ make pig-freebsd
GOOS=freebsd GOARCH=amd64 PIG_BINNAME=pig-freebsd-amd64 make pig
CGO_ENABLED=0 GOOS=freebsd GOARCH=amd64 go build -ldflags='-s -w' \
    -o bin/pig-freebsd-amd64 ./cmd/pig

$ file bin/pig-freebsd-amd64
ELF 64-bit LSB executable, x86-64, version 1 (FreeBSD), statically linked,
... for FreeBSD 12.3, FreeBSD-style, stripped
```

Re-measured at the `v0.2.6` tag, in a worktree of it rather than this clone (which
sits two releases behind - see below). The target stamps no version, so the result
answers `pig -version` with
`v0.0.0-localdev` (`cmd/pig/main.go:31`) - which is a useful thing to see, because
it says the binary came from this tree rather than from a release. The release
workflow is what injects the tag with `-X main.Version`.

That build is 15,917,226 bytes; the release asset of the same source is 15,958,186.
Both figures moved: at `v0.2.5` the same pair was 15,888,554 against 15,909,034,
identical to the `v0.2.4` measurement to the byte, so the only thing stable about
these numbers is that they are not stable. The gap even changed, from 20,480 bytes to
40,960 - the workflow pins Go `1.27` and lets the runner pick the patch level, while
this machine has 1.27.4, so the two builds are not expected to agree.
A byte count therefore does not identify a build, which is why INSTALL.md checks
`pig -version` rather than `ls -l` when it asks whether the box has the binary this
plugin needs.

`go build ./...` and `go vet ./...` are clean for `GOOS=freebsd`, and `cmd/pig`
also cross-builds for `386`, `arm`, `arm64` and `riscv64`. There is no cgo in
the tree, so cross-compiling needs no toolchain beyond Go.

It is in every release since, and in the newest one measured here: `v0.2.6`, tagged at
`b1b26a5`, published 2026-12-10, carries `pig-freebsd-amd64.zip` - 6,310,911 bytes,
sha256
`ef9d683900197dfbf415d9645407c371e1cba1c8ad8ac8f71ac48882202f5a56`, which is what the
download hashed to here. Unpacked it holds one file of 15,958,186 bytes, sha256
`ef1920c522a74fb9693ca16d32084edbdda0f14913dc3f80dd1b8a30fc619a1c`, and `file(1)`
calls it `ELF 64-bit LSB executable, x86-64, version 1 (FreeBSD), statically linked,
... for FreeBSD 12.3, FreeBSD-style, stripped` - which is also how it described the
`v0.2.4` and `v0.2.5` binaries. Keep those two for the byte counts: `v0.2.5` at
`64b501c` published 2026-12-02 was a 6,293,724-byte zip, sha256
`8c4b572a4bf5bb327c9282fffbba034f2028e6319ce2d17afa87f1655ecbd077`, and `v0.2.4` at
`f76a38e` published 2026-12-01 a 6,293,420-byte one, sha256
`431a4eaf37876b528ed63ecfd4c54d70f8ff6308c8960386fe6d92558c6a597f`, and both unpacked
to the same 15,909,034 bytes under different digests - two releases, one unpacked
size, until `v0.2.6` moved it by 49,152 bytes.

**The release attaches no checksum file** - its sixteen assets are all zips - and its
notes name no digest. What is published is GitHub's own sha256 per asset, which the
API reports and which matched the download for all three releases above; that is the
host hashing what was uploaded, not the project signing it, so it catches a truncated
download and nothing subtler. Worth knowing before an install is called corrupt.

The tag is stamped into the binary (`-X main.Version=${{ github.ref_name }}` in the
workflow), and that half is testable here: the same tag's `pig-linux-amd64` asset
runs on this Linux machine and answers `pig -version` with `v0.2.6`. The plugin's
whole harness passes against that binary, and the same run packs the FreeBSD asset of
that tag into a package, so the FreeBSD binary is known to carry the parser this
plugin writes for - the parser that reads
`adapter_name`, which is what `v0.2.4`'s notes promised ("OS routing is now available
on freebsd" and a custom adapter name) and every release since still ships.

`v0.2.6`'s notes are longer than `v0.2.5`'s one line about the CLI (refusing to start
with two adapters asked for at once, `-nc` beside `-http-proxy`, which cannot happen
here - the rc script passes `pig` exactly one argument, `-config`). They are worth
reading, and none of what they describe reaches the configuration this plugin writes:

* **FreeBSD is in the notes.** `v0.2.6` repeats what `v0.2.4` first said - "Pig now
  runs on FreeBSD with OS-level routing support. Release binaries are currently
  provided for FreeBSD amd64." - which is the premise this whole file argues for, now
  stated by upstream rather than inferred from a changelog.
* **Post-quantum defaults.** Certificates pig generates itself move from RSA 2048 to
  ML-DSA-87 (`DefaultKeyType` and `MLDSAKeyParams = mldsa.MLDSA87()` in
  `pkg/certificate/cert.go`), with `RSAKeySize = 3072` on the path the notes call
  "transports that do not support ML-DSA" (`ForDTLS` asks for RSA, `ForGoTLS` for
  ML-DSA). That generator runs only for a tunnel that names no certificate -
  `buildTLSConfig` returns the base config untouched once it has one - so a tunnel
  whose certificate and key the GUI points at is untouched by it: those files come
  from the OPNsense store, and PKI.md shows `openssl req -newkey rsa:2048` writing
  them. What changes is a `tls` tunnel left with no certificate, which gets an
  ML-DSA-87 one from `v0.2.6` where `v0.2.5` gave it RSA 2048. Worth knowing when two
  ends on different releases cannot agree.
* **"(D)TLS versions prior to 1.3 are now disabled by default"** is not a change for
  anything the generator writes: `pkg/controller/tls.go` already pinned
  `tls.VersionTLS13` at `v0.2.5`, so the `proto = "tls"` tunnels this plugin produces
  have had that floor for one release already.
* **Batched-FIFO packet queues, and shutdown that drains** queued packets before the
  tunnels and the adapter close. The drain is about `-nc`/stdio transfers, which is
  not how the plugin starts pig. The queue rework is the largest core change in the
  release and has no configuration surface, which is why nothing under `src/` moves
  for it.
* **ML-DSA JWT token framing** applies to `[tunnels.auth]`, of which the generator
  writes no part - the harness fails on the word `auth` appearing in its own output.
* **Custom tunnel adapter names on Windows** - the same `adapter_name` key, honoured
  there now too. Nothing to widen: the Interface name field is checked against
  FreeBSD's naming rules, and a Windows box does not run this plugin.

The plugin needs no build step for the binary either way; INSTALL.md step 2 is the
download.

Two things to know about that asset, and neither needs a FreeBSD box, because a
stripped Go binary keeps its string literals. Both changes below **are** in it: the
shipped `pig-freebsd-amd64` carries the `adapter_name` key, the `renameTUN` that
installs it and the routing-socket code, where the `v0.2.3` asset carries none of
them. This clone sits at `f76a38e` - the `v0.2.4` tag, two releases behind `v0.2.6` -
so it carries all three of those itself, and a `make pig-freebsd` run here produces
what the plugin needs and not what `v0.2.5` and `v0.2.6` added on top. Fetch, or build
from the tag, before comparing a local build against a release one.

What the release does not have is a check on every push. `v0.2.6` changed one line of
one workflow - `check-latest: true` on `setup-go` in `release-tag.yml` - and the tree
still has exactly two: `release-tag.yml`, which fires on a tag, and
`release-docker.yml`, which `v0.2.5` added, which only runs when somebody starts it by
hand, and whose `PLATFORMS` are still `linux/amd64,linux/arm64`. Neither builds
`GOOS=freebsd` off a push, so the port can still regress silently between releases.
See the CI section at the end.

## What landed

| Was | Now |
| --- | --- |
| `pkg/route/route_others.go` stub did not satisfy `Manager`, so every non-darwin/linux/windows platform failed to compile | stub methods match the interface (`applyRoute`/`deleteRoute`/`loadRoutes`/`startWatch`), so the platform builds |
| `pkg/network/sockopt_others.go` used `IP_PMTUDISC_PROBE`, which x/sys defines only for Linux | `pkg/network/sockopt_freebsd.go` sets `IPV6_DONTFRAG`, plus `SO_REUSEADDR`/`SO_REUSEPORT` |
| no `newAdapter` for FreeBSD | `pkg/adapter/adapter_freebsd.go` + `config_freebsd.go`: `/dev/tun`, `TUNSIFHEAD`, `TUNSIFMODE`, `TUNSIFPID`, `SIOCAIFADDR`/`SIOCAIFADDR_IN6`, `SIOCSIFMTU`, hand-rolled ioctl numbers for what x/sys does not export |
| OAuth wanted a browser launcher | `pkg/auth/oauth/browser_freebsd.go` (unused by this plugin: the generated config has no `[tunnels.auth]`) |

The adapter reads and writes 4-byte address-family-prefixed frames, which is
what `TUNSIFHEAD` mode requires, and `Write()` accepts IPv4 and IPv6 only.

## Three changes upstream, released in 0.2.4

Found by reading, not by hitting them, and none needs a FreeBSD host to write. All
three are in `v0.2.4`, which was cut from the branch `feat/freebsd-route-and-more`
and merged squashed as `f76a38e`, so the branch's commit SHAs do not appear in the
release's history - the content does, and the diff between the reviewed branch and
the tag is two lines of a debug print removed. **Two of the three are in this
checkout**, which sits at that tag: the routing backend is here, and `applyRoute`
returns `errRoutesUnsupported` for the platforms it does not cover
(`pkg/route/route_others.go:42-43`). The third is the one that was rejected rather
than left pending, so no tree has it - the `TUNSIFMODE` call still asks for broadcast
and nothing else (`config_freebsd.go:182`, Gap 2).

| Change | Where it stands |
| --- | --- |
| `pkg/route`: a routing-socket backend for FreeBSD | `2878b19`, released in `f76a38e`. `pkg/route/route_bsd.go` holds the socket (`AF_ROUTE`, `SOCK_RAW`), the `RTM_ADD`/`RTM_DELETE` message builder and the watch, with `route_bsd_darwin.go` and `route_bsd_freebsd.go` for what differs; `route_others.go` keeps the stub for the rest. This is the fix the `b844dfb` message promised ("currently lacking support for OS routing which will come in as another PR soon"). Gap 1 is closed by it, and the plugin's FreeBSD route warning went away with the news |
| `pkg/route/route_others.go`: `applyRoute` and `deleteRoute` return `errRoutesUnsupported` instead of `nil` | [PR #25](https://github.com/riraccuia/pig/pull/25), one file, +4-2, so the log reports the route as *not* added instead of leaving it looking added. Merged as `fe08054`, an ancestor of the `v0.2.4` tag rather than part of the squash, and in the release it only ever speaks for the platforms the new backend does not cover. Gap 1 shows what that changes and what it does not |
| `pkg/adapter/config_freebsd.go`: `IFF_NOARP` added to the `TUNSIFMODE` request | **rejected, not pending.** It came in [PR #23](https://github.com/riraccuia/pig/pull/23) ("freebsd route err; noarp"), whose branch is gone and whose file list is now empty, and it was closed unmerged because the maintainer's own test failed: "pig consistently got stuck (e.g. deadlocked) at the adapter creation phase. Removing the `unix.IFF_NOARP` flag got it working again." The kernel agrees that request cannot work - `TUNSIFMODE` takes exactly `IFF_POINTOPOINT` or `IFF_BROADCAST` and answers `EINVAL` to anything else, Gap 2. `git grep IFF_NOARP` is empty at `v0.2.4`, at `v0.2.5` and at `v0.2.6`, and no release will grow it quietly |

The release also renames the tun to a name from the configuration (`6ee4049` on the
branch, TOML key `adapter_name`), which is what the plugin's Interface name field is
for; the kernel rules that field is written against are in the naming section below.
What a Linux machine can prove about it has been done, and the release improves the
evidence: the tag's `pig-linux-amd64` asset runs here, so the plugin's harness can be
run against the release parser itself rather than a local build, and the generated
config comes back with `"adapter_name": "pighub"` beside the address and the MTU.
What is left is what only a kernel can say - `AF_ROUTE` message formats, and whether
`SIOCSIFNAME` accepts the name at the moment the adapter asks.

## Gap 1 - `v0.2.3` installs no kernel routes on FreeBSD (certain, from the code; closed in `v0.2.4`)

At `v0.2.3`, `pkg/route` had real backends for three platforms only:

```
$ grep -m1 "go:build" pkg/route/route_*.go       # at the v0.2.3 tag
pkg/route/route_windows.go://go:build windows
pkg/route/route_others.go://go:build !darwin && !linux && !windows

$ ls pkg/route/route_*.go
route_darwin.go   route_linux.go   route_others.go   route_windows.go
```

`darwin` and `linux` need no tag - the file name selects them. `route_others.go`
was therefore FreeBSD's, and it held no routing at all: `applyRoute` and
`deleteRoute` return `errRoutesUnsupported`, and `loadRoutes` returned nothing.
The other three backends were netlink (linux), a routing socket (darwin) and
`iphlpapi.dll` (windows). `v0.2.4` split the BSD half out, and the same two commands
on the current tree answer `route_bsd.go` (`darwin || freebsd`),
`route_bsd_darwin.go` and `route_bsd_freebsd.go`, with `route_others.go` retagged
`!darwin && !linux && !windows && !freebsd` - a stub for everything else now, which
is all `errRoutesUnsupported` speaks for today.

On `v0.2.3` FreeBSD got that stub, and `loadRoutes` returned nothing, so the
manager's in-memory table was empty too. What that means per route type, following
`pkg/controller/route.go` into `pkg/route/manager.go:190`:

| GUI field | route type | on FreeBSD |
| --- | --- | --- |
| Tunnel networks (`tunnel_address`) | - | **works.** `addAdapterAddressV4` (`pkg/adapter/config_freebsd.go:344`) assigns the address with `SIOCAIFADDR`, and that creates the connected route for the subnet |
| Tunnel routes outside that subnet | `tunnel` | **not installed, and the log says so.** The route has a gateway, so `applyRoute` runs and returns `errRoutesUnsupported`: the Info line announcing it (`Routing 10.66.9.0/24 to 10.66.0.1 via tun0`, `pkg/controller/route.go:108`) is followed by `Failed to add tunnel route for 10.66.9.0/24: route management not implemented for this platform` (`pkg/controller/route.go:128`) |
| Static routes (gateway + interface) | `static` | **not installed**, same path, announced as `Adding static route 10.66.9.0/24 via interface <igb0>, gateway <192.168.1.1>` (`pkg/controller/route.go:116`) and then failed the same way |
| Bypass routes | `bypass` | **fails visibly.** Gateway is nil, so `AddRoute` calls `FindBestRoute` first, the empty table answers `no route found for <net>`, and `pkg/controller/route.go:128` logs `Failed to add bypass route for <net>: ...`. No route, no tunnel failure |

Nothing here stops pig from starting. A failed route comes back `nil` from
`RouteAdd` and `RouteAddBulk` drops the nils (`pkg/controller/route.go:75-78`), so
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
`2878b19` is that port, so on 0.2.4 the table above describes the release before
it. On an older binary, OPNsense can do it instead: **System → Routes** entries
survive reboots and config sync, and `netstat -rn` shows them.

The plugin targets 0.2.4 or newer and carries no compatibility path, so the FreeBSD
special-casing is gone from `generate_config.py`: it used to warn about every
route field on a FreeBSD box (`PIG_INSTALLS_ROUTES`, with
`warn_routes_pig_cannot_install()` printing it), which on 0.2.4 would simply be a
wrong warning. What is left is the version, and `pig -version` answers it. A route
field that appears to do nothing on a box is that check away from an explanation,
because the release binary logs `Routing <net> to <gw> via tun0` and never takes
the claim back.

## Gap 2 - the tun came up broadcast with nothing behind it to answer ARP (the one-line fix was tried on a box and broke the tunnel)

`pkg/adapter/config_freebsd.go:182` sets the interface mode explicitly, in the
release and in this checkout alike:

```go
if err = unix.IoctlSetPointerInt(fd, TUNSIFMODE, unix.IFF_BROADCAST|unix.IFF_MULTICAST); err != nil {
```

`IFF_NOARP` is what PR #23 added to that list, and it is defined for FreeBSD in
x/sys v0.48.0. What follows is why the call wanted it. On Linux
the same adapter
sets only `IFF_TUN|IFF_NO_PI` (`pkg/adapter/config_linux.go:70`) and leaves the
rest to the driver, which is why any Linux tun device reports
`POINTOPOINT,NOARP`: nothing ever has to be resolved. There is no ARP code in
pig at all - the only case-insensitive match in the whole tree is the word
"Ramp" in a test name, `grep -ril arp pkg` - and this adapter could not carry an
ARP frame even if it had one: `Write()` maps only first nibbles 4 and 6 to an
address family (`adapter_freebsd.go:102-110`). The pull request put it the same way:
"a tun in IP mode carries no link-layer frames, so a broadcast interface without it
leaves the kernel resolving neighbours that can never reply, and in-subnet traffic
stalls with the connected route present."

**It was tried on a box, and it broke the tunnel.** The maintainer tested it and
closed the pull request unmerged: "I tried these changes and pig consistently got
stuck (e.g. deadlocked) at the adapter creation phase. Removing the
`unix.IFF_NOARP` flag got it working again." The kernel says why. `TUNSIFMODE` does
not add flags to an interface; it *selects a mode*, and it validates the request
before accepting it (`sys/net/if_tuntap.c` - the case is byte-identical on
`stable/13`, `stable/14` and `main`, so it holds for every branch an OPNsense box
runs):

```c
        switch (*(int *)data & ~IFF_MULTICAST) {
        case IFF_POINTOPOINT:
        case IFF_BROADCAST:
                ...
        default:
                return (EINVAL);
        }
```

Mask off `IFF_MULTICAST` and what is left has to be *exactly* one of
`IFF_POINTOPOINT` or `IFF_BROADCAST`. `IFF_BROADCAST|IFF_MULTICAST|IFF_NOARP` masks
down to `IFF_BROADCAST|IFF_NOARP`, matches neither case, and the ioctl returns
`EINVAL` - the extra flag is not quietly filtered out, the call asking for it fails,
which is a plausible shape for a setup that never finishes. The same case answers
`EBUSY` once the interface is `IFF_UP`, so any future fix has to keep this call where
pig keeps it, ahead of the address assignment that brings the tun up (`TUNSIFMODE` at
`config_freebsd.go:182`, `SIOCAIFADDR` at 372).

Two things follow. The flag is not a patch waiting on a reviewer - it is a rejected
approach, and no release will grow it on its own. And the stall below is *not* proven
to occur, because every release the plugin supports sends the one request of this
shape the kernel accepts: `BROADCAST|MULTICAST`.

`SIOCAIFADDR` is also called with `Dest` equal to `Addr`
(`config_freebsd.go:360-366`), so there is no point-to-point destination either.

That adds up to: with this binary on a FreeBSD hub the kernel will want to
resolve `10.66.0.x` on the tun, nothing will answer, and in-subnet traffic will
stall even though the connected route is there. **That is inference from the
source, not a measured failure** - and it is inference about a flag that was never
sent, so the question on a box is whether the stall happens at all, not whether a
request took:

```sh
ifconfig <the tunnel's interface>   # BROADCAST, and no NOARP: exactly what it asks for
arp -an                             # anything INCOMPLETE for the tunnel network?
ping -c 3 <peer tunnel address>
```

An `INCOMPLETE` entry with the connected route present is the stall. Report it
upstream as a design question rather than a flag: a hub serving many peers from one
subnet wants `IFF_POINTOPOINT` per peer or an ARP responder inside pig, and either is
a larger change than adding a constant. Setting `IFF_NOARP` afterwards, on the same
control socket the renaming already opens (`SIOCSIFFLAGS`, while the interface is
still down), is the one route the `TUNSIFMODE` gate above does not block - the
generic setter in `sys/net/if.c` takes the flags as it is given them - but that is a
thing to try on a box, not a fix to document as one.

`arp -s` is not the escape hatch: a static entry needs a link-layer address for
the peer, and a `tun` in IP mode has none to give it. The shape that does work
without touching pig is a /32 tunnel address per end plus a **System → Routes**
entry per far network, which turns this into Gap 1, where the remedy is already
known.

## Naming the tun: what the kernel allows

The plugin offers an Interface name per tunnel - `adapter_name` in the generated
TOML, `renameTUN()` in `pkg/adapter/config_freebsd.go`, 0.2.4 onward - so that a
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
the release is right to fill an `ifreq` whose union holds
`uintptr(unsafe.Pointer(&newnp[0]))`, and a port that copied Linux's
`ifr_newname` would hand the kernel a name where it expects an address.
`copyinstr` also means the name must be NUL-terminated within `IFNAMSIZ`, which is
what the release's `len(newName) >= unix.IFNAMSIZ` guard is for.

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

One thing the release settled, and one it left on the table:

* `renameTUN()` used to announce itself with `fmt.Printf("renameTUN: netfd=%d,
  oldName=%s, newName=%s\n", ...)`, so a start wrote to stdout - into
  `/var/log/pig.out`, beside the rc script's own output - rather than through the
  logger the rest of the package uses. That is gone: the diff between the reviewed
  branch and the tag is exactly that print coming out, and the string is absent from
  the shipped FreeBSD binary.
* Length is still the only validation (`len(newName) >= unix.IFNAMSIZ`), and
  `unix.ByteSliceFromString(config.Name)` on Linux discards its error, so a name
  carrying an embedded NUL truncates silently there. The GUI cannot produce either
  case; a hand-edited `/usr/local/etc/pig/pig.toml` can. Worth a note on the next
  pull request that touches the file.

## What is proven without a FreeBSD box

| Claim | Evidence |
| --- | --- |
| The generated configuration is what pig accepts | `PIG=/path/to/pig tests/run_tests.sh` feeds fixtures through the generator and then through `pig -config <file> -to-cfg json`, hub and client both - most recently against the `v0.2.6` release's own `pig-linux-amd64` asset, which is the same parser the FreeBSD asset carries. The same run packed that release's `pig-freebsd-amd64` into a package (`PIG_FREEBSD=...`) and the packager took it as the real FreeBSD/amd64 ELF it is, at 15,958,186 bytes |
| Why an old binary fails silently, which is why the requirement is a version | the same harness against a build of the `v0.2.3` tag: exit 0, and `adapter_name` is *absent* from its `-to-cfg json` echo. A key the adapter table does not know is dropped without a word - `AdapterConfig.UnmarshalTOML` (`pkg/config/marshal.go:55`) reads `adapter_type` and `adapter_config` only, and nothing in the tree consults `Undecoded()` - so nothing in a log or a status page will ever tell the operator that the binary is too old. It is also what proves the nested `[adapter.adapter_config]` shape is the right one to write: that is the table both `v0.2.3` and `v0.2.4` read |
| ... and what the release this package names accepts | that `v0.2.6` asset, not a local build: `pig -version` answers `v0.2.6`, and its echo of the generated hub config carries `"adapter_name": "pighub"` inside `[tunnels.adapter.adapter_config]`, next to the address and the MTU. `v0.2.4` answers it the same way, which is why the requirement is a floor and not a pin |
| Both features are in the shipped FreeBSD binary | a stripped Go binary keeps its string literals, so `grep -a` on the release's `pig-freebsd-amd64` is a check without a box: `adapter_name` and `renameTUN` are there, the routing-socket code is there, and the `renameTUN: netfd=` debug print is *not*; that print is the entire difference between the reviewed branch and the tag. Re-checked on the `v0.2.6` asset on 2026-12-10 |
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

What is still missing is a check on every push. `v0.2.5` added `release-docker.yml`,
but it is `workflow_dispatch` only and its `PLATFORMS` are
`linux/amd64,linux/arm64`, so between the two workflows nothing builds
`GOOS=freebsd` off a push and the port can still regress silently - still the state of
it at `v0.2.6`, whose only change to either file is `check-latest: true` on `setup-go`.
The check is
`GOOS=freebsd go build ./cmd/pig`; `scripts/build-pig-freebsd.sh` runs it and
prints what the port still does not do at runtime.
