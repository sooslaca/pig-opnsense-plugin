# Installing os-pig on a production OPNsense box

**Read [FREEBSD-STATUS.md](FREEBSD-STATUS.md) first.** This plugin needs **pig
0.2.4 or newer**: that release brought the FreeBSD routing backend and the tun
renaming that step 7 runs on. An older binary has neither and does not complain
about either: `v0.2.3` installs no routes outside a tunnel's own network and drops
an interface name without a word, so a box running it looks configured and is not.
`pig -version` is the only thing that separates the two, so run it after installing
- step 2.

You need the package on the box, and the binary too unless the package was built
with `--pig-binary`, which carries it (step 3). Nothing below needs a repository on
a network, a CDN or an API: no install wants one, and the only repository step 4
describes is a local `file://` directory that runs without an uplink.

**On the prompt.** OPNsense gives root `/bin/csh`, not `sh` - `echo $0` confirms
it. Everything below is written for `sh`, and the two differences that bite are
command substitution and `&&`: use backticks instead of `$(...)`, and split
`a && b` onto two lines. The files in `scripts/` carry a `#!/bin/sh` line, so
they run under `sh` whatever your prompt is.

---

## 1. What the plugin installs

`/usr/local/opnsense/...` (models, controllers, views, forms, configd actions
and templates), `/usr/local/etc/rc.d/os-pig`, `/usr/local/etc/inc/plugins.inc.d/pig.inc`
and `/usr/local/opnsense/scripts/OPNsense/Pig/generate_config.py`.

It installs a pig binary only if the package was built with `--pig-binary`
(step 3), and then as `/usr/local/bin/pig`, mode `0755`. The plain package does
not — that is not a FreeBSD port, and a dependency on one would need a
repository. See step 2.

## 2. Get the binary onto the box

Skip this step when the package carries the binary, because the package puts it
there and step 4 has nothing else to place. Otherwise the target is
`/usr/local/bin/pig`, mode `0755`. The release carries it, so this is a download
and no toolchain is involved. The `latest` alias is GitHub's rather than a pig
feature, which is what lets this command go without editing when pig ships again:

```sh
curl -LO https://github.com/riraccuia/pig/releases/latest/download/pig-freebsd-amd64.zip
sha256 pig-freebsd-amd64.zip          # FreeBSD's own tool; the number to expect is below
unzip pig-freebsd-amd64.zip           # one file: pig-freebsd-amd64
install -m 0755 -o root -g wheel pig-freebsd-amd64 /usr/local/bin/pig
pig -version                          # prints the tag it came from
```

Measured on `v0.2.6`, which `latest` pointed at on 2026-12-10: the zip is
6,310,911 bytes, sha256
`ef9d683900197dfbf415d9645407c371e1cba1c8ad8ac8f71ac48882202f5a56`, and holds a
single file of 15,958,186 bytes, sha256
`ef1920c522a74fb9693ca16d32084edbdda0f14913dc3f80dd1b8a30fc619a1c` - an ELF for
FreeBSD, statically linked and stripped, so nothing on the box has to match libc or
a kernel version. The two releases before it unpacked to exactly the same 15,909,034
bytes under different digests, a coincidence `v0.2.6` broke. A size identifies
nothing, which is why the check below is the version the binary prints and not
`ls -l`.

**No checksum file ships with the release** and its notes name no digest, so the
only published number is the sha256 GitHub's own API reports for each asset - which
matched the download for the three releases checked here. That is the host hashing
what was uploaded, not the project signing it, so it catches a truncated download and
nothing subtler; write your own number down when you download. And the check that
actually matters for this plugin is still `pig -version`, because the release stamps
its tag into the binary: from `v0.2.4` up a binary can name an interface and install
routes, and anything older cannot, silently, from a configuration that looks correct.

Build it when there is no uplink to fetch from. Releases are cut from `main`, so a
plain clone is the release's content or newer (`git describe --tags` says which), and
the tree is pure Go, so any machine with a Go toolchain cross-compiles it and no
FreeBSD host is involved:

```sh
git clone https://github.com/riraccuia/pig pig
cd pig && make pig-freebsd  # bin/pig-freebsd-amd64, statically linked
```

A binary from `make` answers `pig -version` with `v0.0.0-localdev` because that
target stamps no version - the build-it-yourself answer, not a fault, but it does
mean `git describe --tags` is the only thing that version is written down in.
`scripts/build-pig-freebsd.sh` does the same build and prints what the port does
not do at runtime.

`scripts/install-on-box.sh` installs both artifacts and refuses a binary that
is not a FreeBSD ELF. It reads the package first, so a package that carries the
binary needs no second argument — passing one anyway replaces what the package
installed, which is how you ship a newer build inside an older package. Transfer
by scp or USB stick; both are offline. `pkg add` on a FreeBSD box of the same
release is the only `pkg` you need.

## 3. Build the package

The download does not replace this. The `.pkg` is the OPNsense half: the model,
the GUI page, the REST endpoints, the configd actions and templates, the rc
script and the `plugins.inc` hook. A box with only `/usr/local/bin/pig` has a
working tunnel frontend and nothing that configures it - no page under
**Services**, no `configctl pig start`, no generator writing
`/usr/local/etc/pig/pig.toml`. There is also nothing to `pkg install`: `os-pig`
is not in the OPNsense repository, which is exactly why the plugin is a
directory you build rather than a package you fetch.

The plugin is a plain directory, and there are three ways to turn it into a
`.pkg`.

**Without FreeBSD.** `scripts/build-package-linux.py` needs Python 3 and zstd and
nothing else - no FreeBSD, no plugins checkout, no network:

```sh
scripts/build-package-linux.py                      # -> dist/os-pig-<version>.pkg
scripts/build-package-linux.py --compare freebsd.pkg  # agree with a pkg create build?
scripts/build-package-linux.py --pig-binary bin/pig-freebsd-amd64  # -> dist/os-pig-<version>-with-binary-amd64.pkg
```

That last one is about 6 MB and is the whole install in one file, so there is no
step 2 for it: one stick, no uplink, nothing else to lose. It reads the binary's ELF header and refuses
anything that is not a FreeBSD/amd64 executable — a Linux build of pig, an
aarch64 one, a truncated download — so the check you would otherwise do by hand
with `file(1)` happens before the package exists. The cost is that the package
now belongs to amd64: the manifest still wildcard-grades its ABI (pinning it
would refuse other FreeBSD releases as well as other architectures), so the rc
script reads the same header bytes at start and declines to launch a binary that
cannot exec. `README.md` has the table of what differs between the two builds.

It writes the container itself: the manifest, the per-file BLAKE2b digests pkg 2.x
records, the staged payload, the install scripts, assembled by the same rules
`Mk/plugins.mk` uses. `--compare` is the point of it - it diffs the build against
a package a real `pkg create` wrote and reports every field where they disagree.
Measured: its output installs on a FreeBSD 15.1 guest (`pkg install --no-repo-update`)
and `pkg check -s os-pig` passes, which is pkg verifying the digests we computed.
It refuses to run when the Makefile declares `PLUGIN_DEPENDS`, because resolving a
dependency is the one thing here that needs pkg and a repository - the plugin has
no dependencies on purpose.

**With FreeBSD,** use the plugins build system, which is what upstream runs and
what to prefer for a release. It needs an
[opnsense/plugins](https://github.com/opnsense/plugins) checkout around the
plugin, on any FreeBSD: the box itself, a jail, or a QEMU guest, which
[FREEBSD-VM.md](FREEBSD-VM.md) walks through end to end. Which release built it
does not restrict where it installs, because the manifest wildcards the ABI -
see below.

```sh
git clone https://github.com/opnsense/plugins ~/plugins    # on a networked machine
# copy the plugin in as net/pig, then build:
scripts/build-package.sh ~/plugins                         # run on the FreeBSD host
```

The output is `net/pig/work/pkg/os-pig-<version>.pkg`. Copy that to the box.

**By CI,** `.github/workflows/release-pkg.yml` runs the Linux packager on an
Ubuntu runner and publishes the result as a GitHub release. It has no automatic
trigger - you start it from the Actions tab - and it does not take a version as
input either: the version is `PLUGIN_VERSION` in `net/pig/Makefile`, so a release
is a commit that bumps that file followed by one button press. The run gates on
`tests/run_tests.sh`, then diffs its own build against the package the previous
release shipped, which is the check that nothing about the container moved.

**What the version says.** `PLUGIN_VERSION` is the pig release the embedded package
carries, `PLUGIN_REVISION` this plugin's build number inside that release, and
`plugins.mk` joins them the way FreeBSD ports do - so `x.y.z` and `N` build
`os-pig-x.y.z_N.pkg`, which is what `os-pig-<version>.pkg` means wherever these
pages write it, the next rebuild of the same binary is `_N+1`, and a new pig
release resets it to `1`. The version alone then answers "which binary is in this",
which a build date, a file size or a commit hash only answers if you kept the log.
The workflow fetches the binary from the tag that version names rather than from a
form field, so it is a claim CI checks and not one somebody keeps in sync: a
`PLUGIN_VERSION` naming a pig release that was never published fails the run, and
`tests/lint_plugin.py` refuses a version that is not a plain `x.y.z` or a revision
that is not a plain number, so both mistakes die at the gates rather than at the
download. `_N` is `pkg`'s own revision field, compared numerically, so
`0.2.4_2 < 0.2.4_3 < 0.2.5_1`; a `-` there would read as a semver pre-release
instead, which sorts the other way. The two places that cut the plugin name back
out of the file name (`scripts/install-on-box.sh` and the register call in the
workflow) anchor on the first dash followed by a digit, so they survive either
spelling - but `pkg` and the ports conventions would not.
The release tag defaults to the package name, so under this scheme every release
gets a tag to itself instead of two builds competing for `os-pig-1.0`.

**And a version is released once.** The run stops before building if the GitHub
release it would publish already exists, rather than uploading over it: publishing
`os-pig-<version>` twice puts two different binaries behind one name, and the boxes
that took the first are never offered the second, because `pkg` is right that
nothing newer exists - they would keep running the old binary while their version
number promised the new one. So the answer to "I want to ship this build" is a
`PLUGIN_REVISION` bump, which is the case the scheme exists for. The `overwrite`
input is the opt-out, for the one situation where reusing the version is honest: a
release whose assets never finished uploading.

It publishes two assets, the plain one and the one with the binary inside, and
the binary is *downloaded* from the pig release the package's own version names -
there is no input to point at a different one, which is what keeps the two from
drifting apart - rather than built on the runner: the runner's Go would have to match pig's
`go.mod`, and a package holding whatever this runner's toolchain produced is not
the file somebody placing `/usr/local/bin/pig` by hand would put there. Pass
`embed: false` for the plain one alone. Each asset is then diffed against the
previous release's asset of the same kind - an embedded build against a plain
golden would excuse the binary and everything that follows from it.

Two things that build does which are worth knowing, both measured on a stock
FreeBSD 15.1 guest. It passes `PLUGIN_DEVEL=`: the plugins repository's
development branch carries an `Mk/devel.mk` that turns the development variant
on, so a build straight out of a checkout produces `os-pig-devel-<version>.pkg` with
`product_conflicts: os-pig` and `product_tier: 4`. Clearing that flag is what
makes a release build, and step 4 explains why the flag rather than
`PLUGIN_SUFFIX`. And it runs
`make lint` only when there is something to run: `Mk/lint.mk` in a plugins
checkout is a one-line silent `.-include` of `../core/Mk/lint.mk` from an
[opnsense/core](https://github.com/opnsense/core) checkout *beside* the plugins
one, so without core there is no `lint` target and `make` says `don't know how to
make lint` - about the checkout, not about the plugin. `SKIP_LINT=1` skips it
wherever it cannot run; `tests/lint_plugin.py` checks the rules this repository
can check offline and reports 0 errors here.

`PLUGIN_MAINTAINER` in `net/pig/Makefile` is set to the `sooslaca` GitHub
address (`sooslaca@users.noreply.github.com`), so nothing in the tree is left as
a placeholder; change it if the package should name someone else. The offline
linter checks it along with the rest of the `Mk/lint.mk` rules.

What the manifest says about compatibility is not what the build machine's OS
suggests. A plugin carries no compiled code, so `plugins.mk` wildcard-stamps it,
and this is the check that matters (a package built with `--pig-binary` is the
one exception, and the rc script is what guards it — see step 3):

```sh
tar -xOf os-pig-<version>.pkg +COMPACT_MANIFEST
#  "abi":"FreeBSD:*:*", "arch":"freebsd:*:*", ...
#  "annotations":{"product_abi":"26.7", "product_hash":"fb8518af", ...}
```

`pkg read` used to print that and is gone from pkg 2.x, which answers `unknown
command: read` - hence reading the tar, since a `.pkg` is a zstd tar. Those
wildcards mean the release the build ran on does not restrict where the package
installs. `pkg config abi` on the box is still worth knowing (OPNsense 26.7.10
reports `FreeBSD:15:amd64`; older pkg spelled it `pkg conf`, which on 2.x prints
a usage line), but it does not gate a plugin. The OPNsense compatibility marker
is the `product_abi` annotation, and where
`/usr/local/sbin/opnsense-version` is absent it comes from a literal in
`Mk/defaults.mk` rather than from the OS. [FREEBSD-VM.md](FREEBSD-VM.md) lists
every field that varies by builder, including the git- and content-derived hashes
that make an exact byte-for-byte rebuild need a pinned checkout.

If you would rather not build a package at all, the files can be copied into
place by hand: everything under `src/` maps onto `/usr/local/` unchanged
(`src/etc/rc.d/os-pig` to `/usr/local/etc/rc.d/os-pig`, `src/opnsense/...` to
`/usr/local/opnsense/...`). Run step 5 yourself afterwards, because that is what
the package's `+POST_INSTALL` would have done. It works, and it is harder to
undo - `pkg delete` will not know what to remove.

## 4. Install

```sh
sh install-on-box.sh /tmp/os-pig-<version>.pkg /tmp/pig-freebsd-amd64
```

With a package that carries the binary there is nothing to pass, and the script
says so instead of placing a second copy over the package's own:

```sh
sh install-on-box.sh /tmp/os-pig-<version>-with-binary-amd64.pkg
```

or by hand:

```sh
pkg install --yes --no-repo-update /tmp/os-pig-<version>.pkg
install -m 0755 -o root -g wheel /tmp/pig-freebsd-amd64 /usr/local/bin/pig
```

`--no-repo-update` matters: without an uplink, `pkg` would otherwise stall on a
repository fetch first. The hand route needs the second line only for a plain
package; check either way with `pig -version`, which is also what the script
does before it declares the install good.

### What the plugins page will say about it

The status column is built from two facts and nothing else: whether the package
is named in `<system><firmware><plugins>` in config.xml (the page's
`configured`), and whether any configured repository offers it (`provided`, from
`pkg rquery`). Four combinations, from `firmware.volt`:

| the page says | it means | act? |
| --- | --- | --- |
| (installed) | registered, and a repository offers it | no |
| (orphaned) | registered, no repository offers it | no - see below |
| (misconfigured) | installed, not registered | **yes: register it** |
| (missing) | registered, not installed | **yes: reinstall it** |

**"(orphaned)" and a repository of `unknown-repository` are the same fact, and
they are correct.** A package installed from a file belongs to no repository,
and the page reads pkg's own answers (FreeBSD 15.1 guest, pkg 2.x):

```sh
pkg query "name=%n repo=%R automatic=%a" os-pig
#   name=os-pig repo=unknown-repository automatic=0
pkg rquery -U %n | grep -c '^os-pig$'
#   0
```

`%R` names the repository a package arrived from, and a file install has none.
`rquery` searches repositories, finds nothing, so `provided` is 0 and the label
is "(orphaned)". Nothing is broken: the GUI page, the configd actions and the
model are all live. The one thing it costs is described at the end of this
section.

**"(misconfigured)" is the one to fix.** Installing through the GUI adds the
name to that config.xml list (`install.sh` calls `register.php install`);
`pkg install` on the command line does not, so do it once:

```sh
/usr/local/opnsense/scripts/firmware/register.php install os-pig
grep -o '<plugins>[^<]*' /conf/config.xml      # must now contain os-pig
```

If the name is missing again a minute later, the package conflicts with itself.
`register.php` reads every `/usr/local/opnsense/version/*` file and treats
`product_conflicts` as a list of packages that no longer exist, so a release
package naming `os-pig` in that field is unregistered on the next config load,
however often you register it. `product_conflicts` comes from `PLUGIN_DEVEL`,
not from the package name:

| build | package | `product_conflicts` | `product_tier` |
| --- | --- | --- | --- |
| `make PLUGIN_DEVEL= package` | `os-pig` | `os-pig-devel` | 3 |
| `make package` (the default on the development branch) | `os-pig-devel` | `os-pig` | 4 |

A build that only clears the suffix (`make PLUGIN_SUFFIX=`) renames the package
but keeps the development variant's conflicts and tier, and so gets this wrong.

**A tier of 4 on that page is not your annotation.** The controller starts every
plugin row at `$plugin['tier'] = '4'` and replaces it only for a package that the
`OPNsense` or `SunnyValley` repository provides
(`FirmwareController.php:916-922`), so every third-party plugin on every box
reads tier 4 whatever it declares. The real `product_tier` is in the version
file, which is also where the conflicts question is answered:

```sh
cat /usr/local/opnsense/version/pig
#   product_conflicts: os-pig-devel     product_tier: 3
```

`scripts/build-package.sh` and `scripts/build-package-linux.py` both build the
first row of that table; both were checked against the framework's own output.

**What "(orphaned)" actually costs.** That config.xml list is what a firmware
update reinstalls from: `sync.subr.sh` walks it and runs `pkg install -y os-pig`
for anything missing - and `pkg install` needs a repository. With no uplink and
no repository holding the file, that single command is all that fails, so either
reinstall the `.pkg` by hand after a major update, or give the box a repository
of its own, which needs no network:

```sh
mkdir -p /var/db/pkg-local /usr/local/etc/pkg/repos
cp os-pig-<version>.pkg /var/db/pkg-local/
pkg repo /var/db/pkg-local
printf 'local: { url: "file:///var/db/pkg-local", priority: 10, enabled: true }\n' \
    > /usr/local/etc/pkg/repos/os-pig.conf
pkg update -r local && pkg rquery -r local %n-%v
#   os-pig-<version>
```

Measured in the guest: afterwards `pkg rquery` answers with the package name, its
version and `repo=local`, which is exactly what turns the label into "(installed)". Run `pkg repo` again
whenever a new version lands, or the repository will keep offering the older
one - and when the version did *not* move, the next subsection is the reason
nothing else does either. `--no-repo-update` still covers every other install on
the box.

Two details of that recipe. The directory is outside `/var/cache/pkg` because
`pkg clean` walks the cache and sweeps what it decides is unneeded. And a hand-
installed package has `automatic=0` - the `%a` field above - which is what keeps
it out of the reach of the `pkg autoremove` that the same firmware sync runs.

### Dropping a newer file into that repository

Copying a file in is not the whole refresh, and for this package it is not even
the part that matters, because a file is not a version. What identifies a package
to `pkg` is `name` plus `version`, both read out of the archive; the file name is
a label. The two packages this tree builds share one identity:

```sh
python3 -I scripts/build-package-linux.py --print-pkgname
#   os-pig-<version>
python3 -I scripts/build-package-linux.py --pig-binary bin/pig-freebsd-amd64 --print-pkgname
#   os-pig-<version>
```

The `-with-binary-amd64` in the second one's file name is appended to the output
*path* (`scripts/build-package-linux.py:735`), and the version comes from
`PLUGIN_VERSION`, with `_PLUGIN_REVISION` joined on when that is not 0 (same file,
156-159). So a fresh 6 MB file that still says `os-pig-<version>` is not an upgrade to
pkg: the index offers `os-pig-<version>`, `pkg install os-pig` answers that it is already
installed, the page prints `<version>` again and `/usr/local/bin/pig` stays whatever was
there before. In order:

```sh
ls -l /var/db/pkg-local        # one package per identity (see below), and compare
                               # dates: data.pkg older than the .pkg is the whole answer
pkg repo /var/db/pkg-local     # rewrite the index from the files present
pkg update -f -r local         # discard the copy of the index pkg had cached
pkg rquery -r local "%n-%v"    # what the repository offers
pkg query "%n-%v" os-pig       # what the box has installed
```

That `-f` is what makes the second command worth running: without it `pkg update`
compares against what it fetched last and may do nothing at all, and
`--no-repo-update`, which is right for an install, skips the refresh outright.
Measured on a box: `pkg repo` leaves `meta.conf`, `meta`, `data.pkg` and
`packagesite.pkg` beside the packages, and `pkg update -f -r local` fetches
`meta.conf` and `data` and reports `1 packages processed`. Those four files *are*
the repository, which is why the `ls` above tells you so much: a `.pkg` newer than
`data.pkg` is a file pkg has not been told about yet.

The last two lines then decide what is left:

- **the second line is empty** - os-pig is not installed as a package, which is the
  commonest reason a refresh looks like it did nothing: a repository *offers* a
  package, it never installs one. If the GUI page works anyway, the plugin got
  there by hand and `/usr/local/bin/pig` is a hand-placed file no package owns.
  Check nothing sits under a variant name, then install it:

  ```sh
  pkg info | grep -i pig              # another name: os-pig-devel, say
  pkg install --yes -r local os-pig
  pkg query "%n-%v" os-pig            # os-pig-<version>
  ```

  A package built with `--pig-binary` owns `/usr/local/bin/pig`, so the packaged
  copy is what answers `pig -version` afterwards and `pkg which` names `os-pig-<version>`
  as the owner. The running daemon still needs the restart at the end of this
  subsection.
- **the two versions differ** - `pkg install --yes -r local os-pig`, which is
  precisely what a firmware update will now do by itself, and the reason for the
  repository.
- **the two versions are the same** - nothing will move however often you re-index,
  because pkg is right that `os-pig-<version>` is installed. Either give it a new
  identity and rebuild:

  ```
  PLUGIN_REVISION = N + 1  # a rebuild of the same binary
  PLUGIN_VERSION  = x.y.z  # a new pig release, the revision back to 1
  ```

  `_2` compares as newer than `_1`, so a revision bump alone is enough to make a
  new identity, and `--print-pkgname` and `release-pkg.yml` both take it from that
  Makefile - which is also why the workflow's own fetch step refuses a
  `PLUGIN_VERSION` whose pig release does not exist. Or keep
  the version and force it:

  ```sh
  pkg install -f -r local os-pig   # -f: install it even though the version matches
  ```

Two consequences of the same fact, neither of them pkg's fault:

**One identity, one file, one directory.** `pkg repo` indexes every `.pkg` it
finds, each under the name that file has on disk - it records the path as it walked
the tree (`pkg_repo_create.c`: `pkg->repopath = xstrdup(repopath)`) - so the plain
package and the embedded one both land in the index claiming `os-pig-<version>`, in file-name
order, and which one a client resolves is up to that order. Keep the file you mean
to install; move the other out of the directory.

**A replaced file is not a restarted service.** Nothing in `+POST_INSTALL` restarts
pig, whatever else it runs (step 5 lists it), so the daemon keeps using the bytes
that were in place when it started. Restart it, and then check the file rather than
the package, since the version number is the one thing that cannot tell these two
builds apart:

```sh
configctl pig restart
pkg which /usr/local/bin/pig    # "... was installed by package os-pig-<version>"
pig -version                    # the version of whatever the package carries
ls -l /usr/local/bin/pig          # the packaged binary, 15,958,186 B from v0.2.6; absent for the plain package
```

A binary placed by hand in step 2 belongs to no package, which is the other answer
`pkg which` gives - `was not found in the database` - and `pkg delete os-pig`
leaves it where it is. If the box is meant to run the packaged copy, take the
hand-placed one out first so there is no doubt which file answered.

And if **System -> Firmware -> Plugins** still describes the old state after pkg
has the right answer, that page can be reading core's cached update status, which
is one file - `[flush]` in `actions_firmware.conf` is `rm -f /tmp/pkg_upgrade.json`:

```sh
configctl firmware flush
```

The "(installed)"/"(orphaned)" labels themselves come from live `pkg` queries - the
`rquery` and `query` lines above - so those move the moment pkg does.

## 5. Reload

Installing already does this for you. The package's `+POST_INSTALL` script,
generated by `Mk/plugins.mk`, runs the model migrations
(`run_migrations.php OPNsense/Pig`), the template reload
(`configctl template reload OPNsense/Pig`) and `configd restart`, and
`rc.configure_plugins POST_INSTALL` on removal. After a config **restore**, or
if you copied files by hand, do it yourself:

```sh
configctl template reload OPNsense/Pig
/usr/local/etc/rc.d/configd restart
pluginctl -m          # model migrations, verbose
pluginctl -v          # model validations
```

Then check configd knows the service:

```sh
configctl configd actions | grep '^pig '
#  pig reload  pig restart  pig start  pig status  pig stop
```

## 6. Configure in the GUI

**Services → Packet Insertion Gear.** Settings tab: enable, log level, MTU, and
the name of the adapter the connect tunnels share. Tunnels tab: one row per
tunnel — name, direction (`listen` on the hub, `connect` on the client),
protocol, address/port, tunnel network, the certificate paths, the networks each
side should carry, and the name to give that tunnel's interface. Save, then
**Apply**. Apply regenerates `/usr/local/etc/pig/pig.toml` and restarts pig —
a restart, not a reload, because pig cannot re-read its configuration. The names
are what turn a tunnel into something you can write rules for, which is the next
section.

Certificates: [PKI.md](PKI.md) makes a CA and both leaf pairs with `openssl`
and no network.

## 7. Open the port yourself

The plugin never writes firewall rules. On the hub, allow the tunnel's
`listen_port` on the interface the peer arrives at
(**Firewall → Rules**). Expecting a plugin to open a port on a production
firewall is a bad default, so this is deliberate and it is the one thing the
GUI will not do for you.

### Giving a tunnel an interface of its own

That rule is for the underlink. A rule *on* the tunnel - only the far networks
in, say, or the tunnel kept off the LAN - needs the tunnel to be an interface
in its own right, and out of the box it is not.

pig names a tun device `tun0`, `tun1`, …, and core will not let you assign one.
Its list of assignable devices is the hardware it finds minus every device whose
leading letters name a virtual type, and `tun` is on that list
(`interfaces_virtual_patterns()` in `interfaces.lib.inc`), so a `tun` device is
invisible however tidy your configuration is. `ovpnc`, `ovpns`, `tap` and `wg` are
on that same list, so the OpenVPN and WireGuard interfaces you can write rules for
are visible for one reason only: those plugins hand their devices to core by name,
through a hook. So does this one now, for every tunnel you name. The number is a
second reason to name them: it is whatever the kernel had free at startup, so a
rule written for a
`tun0` can find itself attached to a different tunnel the next reboot.

**Services → Packet Insertion Gear → Tunnels → the tunnel → Interface name.**
One name per tunnel: a letter, then letters and digits, at most 15 characters,
unique across tunnels - `pighub`, or `pig0` if you like the way OPNsense names
everything else. The **Settings** tab has the same field, *Shared interface name*,
and it is for **connect tunnels only**: it names the one interface shared by the
connect tunnels that set no tunnel address, MTU or name of their own. A listen
tunnel always has an interface of its own, named by that tunnel, so on a hub there
is nothing to set here. Name every connect tunnel and there is no shared interface
left to name, which the generator reports instead of letting the field look
broken. Then
**Apply**, then **Interfaces → Assignments → Add**, pick the name from the
**Packet Insertion Gear** group, **Save**, **Apply**. The interface now has a
rules tab of its own, the same one an OpenVPN client interface has, and rules
there see the tunnel's traffic with the tunnel addresses as source and
destination.

What the name is not: an address. The tunnels keep the address in the GUI's
*Tunnel address* field, and core refuses to put an IP configuration type on
these devices - "Cannot assign an IP configuration type to a tunnel interface" -
because pig owns that address and sets it itself. Assigning the interface
changes nothing about it, and no rule is written until you write one.

One thing the name does bind: **one name, one interface.** The kernel refuses a
name something already holds and takes that tunnel down at startup, so the plugin
drops a duplicated or unusable name from the generated file and says so in
`/var/log/pig.out` rather than passing it on. A tunnel whose *Interface name* is
empty stays a `tun` device: working, unrulable, and renumbered whenever anything
else opens a tunnel first.

The renaming is pig's job, not the plugin's, which is what the **pig 0.2.4**
requirement in the header is about: an older binary reads the file, drops the key
silently and leaves the tunnel a `tun` device, so the name you typed never reaches
**Assignments** and nothing says why. The kernel's own rules for these names - one
letter then letters and digits, at most 15 characters, no driver prefix and no
trailing unit number required - are written down in
[FREEBSD-STATUS.md](FREEBSD-STATUS.md).

## 8. Verify

```sh
configctl pig status
#  os-pig is running as pid 12345.
ps -p `cat /var/run/ospig.pid` -o args=          # pig -config /usr/local/etc/pig/pig.toml
head -20 /usr/local/etc/pig/pig.toml             # what the model produced
tail -20 /var/log/pig.log                        # tunnels coming up
pluginctl -S | grep -A3 '"name": "pig"'          # service metadata
pluginctl -s pig status                          # same status, via core
```

From a client: `ping` an address the far side carries, then confirm the route
and the `tun` interface exist:

```sh
ifconfig                        # the tun, under its Interface name if you set one
netstat -rn | grep <tunnel-net> # the connected route for your own tunnel network
```

Anything the plugin supports - 0.2.4 or newer - installs the routes the GUI's
*Tunnel routes* asks for, so `netstat -rn`
should show your own tunnel network **and** every network you configured. If it
shows the connected route and nothing else, the binary is older than the plugin:
`v0.2.3` has no FreeBSD routing backend, and its log says
`Routing <net> to <gw> via tun0` and never takes the claim back, so it reads like
success. `pig -version` settles that, and for a box you cannot update the
workaround is **System → Routes**, which core installs itself and which survives
reboots and config sync (see [FREEBSD-STATUS.md](FREEBSD-STATUS.md)). If the
connected route is there but ping still fails, check the interface flags and ARP
with `ifconfig <the tunnel's interface>` and `arp -n` — the same page explains what
each result means, and the one workaround that keeps traffic off neighbour
resolution entirely: a /32 tunnel address per end plus **System → Routes** entries.

## 9. Logs — do not add newsyslog

| File | Owner | Notes |
| --- | --- | --- |
| `/var/log/pig.log` | pig | pig's own log, rotated by pig at 10 MB (`rotate_size`) |
| `/var/log/pig.out` | rc script | stdout/stderr: config-generation failures, panics |

**Add no newsyslog entry for `/var/log/pig.log`.** pig opens that file once and
never reopens it — there is no SIGHUP handler — so an external rotation would
leave pig appending to an unlinked inode while `/var/log/pig.log` stayed empty.
`rotate_size` exists for exactly this; the rc script writes only to
`/var/log/pig.out`.

## 10. Removing it

Stop the service, then remove it the way OPNsense does, with its own script:

```sh
configctl pig stop
/usr/local/opnsense/scripts/firmware/remove.sh os-pig
```

which is three commands in order - `pkg remove -y`, then `register.php remove`,
then `pkg autoremove -y` - and prints each one as it runs. Nothing in it reads a
repository, so it works with no uplink. (Its counterpart `install.sh` is the one
that does not: it insists the core package in the repository be no newer than the
one installed, which an offline box cannot show. That is why step 4 installs by
hand instead of calling it.) The same thing through configd, which is what the
**System → Firmware → Plugins** page calls, detaches and returns at once:

```sh
configctl firmware remove os-pig
```

**Do not stop at `pkg delete os-pig`.** That leaves the name in
`<system><firmware><plugins>`, and it comes back to bite in both directions: the
page lists **os-pig (missing)**, and the next firmware update walks that list and
runs `pkg install -y os-pig` for anything absent - a command with no repository
to install from on a box like this. If you did use `pkg delete`, finish the job:

```sh
/usr/local/opnsense/scripts/firmware/register.php remove os-pig
```

and that order is not a suggestion. `register.php remove` unregisters a name only
when it can no longer find it on disk - it looks for
`/usr/local/opnsense/version/pig` - so unregistering before the package is gone
does nothing at all.

Either path runs `+POST_DEINSTALL`, which drops the service and its
firewall-less state. The generated `/usr/local/etc/pig/pig.toml`, the logs, the
certificates and `/usr/local/bin/pig` stay: `pkg` cannot know they are
theirs. Remove them by hand if you want a clean box. To roll back, remove it as
above and `pkg install --yes --no-repo-update` the previous `.pkg` - the model
version has not moved, so no migration runs against your existing settings.

## 11. High availability / XMLRPC

The plugin registers its settings for **Configuration → High Availability**, so
the tunnel list syncs. The **certificates do not**: a synchronised peer needs
the same PEM files at the same paths before a tunnel it inherited can come up.
The generator warns about missing files, and the warning lands in
`/var/log/pig.out` when a start fails because of one.
