# Building the package in a FreeBSD VM

The `.pkg` needs an `opnsense/plugins` checkout and FreeBSD `make` - see
[INSTALL.md](INSTALL.md) step 3. No FreeBSD hardware and no FreeBSD cloud runner
is needed for that: a QEMU guest on a stock Ubuntu box builds it, and this page
records exactly what that takes, measured on WSL2 with QEMU 10.2.1.

There is a third way that needs neither, once you know what the container holds:
`scripts/build-package-linux.py` writes it directly and `--compare` diffs its
output against a build like the one below. See *What a `.pkg` actually is*.

The result is a real package, not a hand-rolled tar. The file name carries the
plugin version, so read the size here rather than the name - and see
`net/pig/Makefile` for what the version means:

```
$ ssh -p 2222 root@localhost 'ls -l ~/plugins/net/pig/work/pkg/'
-rw-r--r--  1 root  wheel  16581 os-pig-1.0.pkg
```

## 1. The image

`https://download.freebsd.org/releases/VM-IMAGES/15.1-RELEASE/amd64/Latest/` -
match the box with `pkg config abi` first (an OPNsense 26.7 box reports
`FreeBSD:15:amd64`). 15.1 dropped the old plain `-amd64.qcow2` name; the
choices are `FreeBSD-15.1-RELEASE-amd64-zfs.qcow2.xz` and `...-ufs.qcow2.xz`.
**Both boot**, and the choice does not affect the package: the manifest
wildcards the ABI anyway (see *What varies* below). Uncompress with `unxz`.

## 2. Boot it

```sh
qemu-system-x86_64 -enable-kvm -m 2048 -smp 2 \
  -drive file=$HOME/fbsd/FreeBSD-15.1-RELEASE-amd64-ufs.qcow2,if=virtio,format=qcow2 \
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2222-:22 \
  -device virtio-net-pci,netdev=n0 \
  -display none -serial file:/tmp/fbsd.log
```

Add `snapshot=on` to the `-drive` line for throwaway runs: nothing is written to
the image and every boot starts pristine, which is what you want while
provisioning, and not what you want for a build you intend to keep.

Two things about the console, because they cost a long detour:

* **A stock FreeBSD VM image prints nothing on the serial line.** It ships no
  `/boot/loader.conf`, so the kernel console stays on the video device, and
  `/etc/ttys` gates the serial login behind `onifconsole`, which then never
  matches. `-nographic` appears to fix this only because it *removes* the VGA
  device, which forces the kernel onto the serial port. With any video device
  present the guest boots perfectly quietly and looks hung while it is logging
  in. Ask the image instead:

  ```sh
  echo console=comconsole > /boot/loader.conf
  ```

* `CPUID...svm [bit 2]` warnings are normal under WSL2's nested hypervisor and
  unrelated to any of this: they appear with and without `-cpu host`.

To see the screen of a running guest without a display, read the VGA buffer
back through the monitor: boot with
`-monitor unix:/tmp/fbsd.mon,server,nowait` and send
`xp/4000b 0xb8000`, which is 80x25 cell/attribute pairs.

## 3. Get root, over ssh

The console login is `root` with **no password**. `sshd` is off and refuses root
once started, so from the console:

```sh
ssh-keygen -A
sysrc sshd_enable=YES
echo PermitRootLogin yes >> /etc/ssh/sshd_config
echo PermitEmptyPasswords yes >> /etc/ssh/sshd_config
service sshd start
```

Without the last two the log says `ROOT LOGIN REFUSED FROM 10.0.2.2`, which
looks like a key problem and is not one: an empty root password is what
`sshd_config`'s defaults reject. Put your public key in `/root/.ssh/authorized_keys`
- `fetch` it rather than pasting it, since 70 characters of base64 typed through
a console is where a stray keystroke hides.

## 4. Build

`scripts/build-in-vm.sh` does all of it (installs `git`, clones
[opnsense/plugins](https://github.com/opnsense/plugins) once, fetches the plugin
tree from the host, runs `scripts/build-package.sh`). Serve this folder from the
host - QEMU user-mode networking gives the guest the host at `10.0.2.2`:

```sh
tar -C ~/pig -cf /tmp/opensense_plugin.tar opensense_plugin
cp ~/pig/opensense_plugin/scripts/build-in-vm.sh /tmp
(cd /tmp && python3 -m http.server 8000) &
```

```sh
# in the guest
fetch -o - http://10.0.2.2:8000/build-in-vm.sh | sh
```

Then take the artifact out from the host:

```sh
scp -P 2222 root@localhost:plugins/net/pig/work/pkg/os-pig-<version>.pkg .
```

The base image has `make` (bmake), `pkg`, `tar`, `zstd`, `file` and `fetch`. It
has no `git`, no `python3` and no `curl`, and `pkg install` covers what is
missing.

## What varies between builds

Read the manifest before shipping anything - `pkg read` is gone in pkg 2.x, and
a `.pkg` is a zstd tar, so:

```sh
tar -xOf os-pig-<version>.pkg +COMPACT_MANIFEST
```

Measured on the build above:

| Field | Value | Comes from |
| --- | --- | --- |
| `abi`, `arch` | `FreeBSD:*:*`, `freebsd:*:*` | wildcarded by the framework: a plugin has no compiled code, so the build machine's release does not lock the package. This is the build that claim belongs to — a package carrying the pig binary (`--pig-binary`, see README.md) keeps the wildcards and guards the architecture in the rc script instead |
| `annotations.product_abi` | `26.7` | `opnsense-version -a` when that binary exists, otherwise a literal `26.7` in `Mk/defaults.mk` - a stock FreeBSD VM takes the fallback |
| `annotations.product_hash` | `fb8518af` | `git` on the plugins checkout, so a tarball build without `.git` differs |
| `annotations.product_tree` | `52093a6e...` | a hash of the plugin tree contents: changes when any file content changes |
| `PLUGIN_PHP`, `PLUGIN_PYTHON` | empty on a bare box | `php -v` and `python3 -V` under `/usr/local`; absent tools produce two warnings per make level and no dependency strings |
| payload mtimes | source mtimes | `cp -a` preserves them, so a fresh `git clone` of this repository will not reproduce the bytes; it reproduces the file set |

Two more things the framework does differently on a stock FreeBSD box than on an
OPNsense one, both from `Mk/defaults.mk`:

* `PKG = /usr/local/sbin/pkg` **if it exists, else `true`**. OPNsense keeps `pkg`
  under `/usr/local`, so that is where `defaults.mk` looks, and a box without it
  gets `true` - the build then runs and quietly no-ops its `pkg` calls. Check
  before trusting a build: `ls -l /usr/local/sbin/pkg`. The VM here had it, so
  `pkg create` really ran (`plugins.mk` calls `${PKG} info` / `install -yA` per
  `PLUGIN_DEPENDS`, then `${PKG} create` to write the archive).
* `PLUGIN_DEVEL` selects the variant, and it moves three fields at once
  (`Mk/plugins.mk:104-112`): the development build is
  `os-pig-devel-<version>` with `product_conflicts: os-pig` and
  `product_tier: 4`; the release build is `os-pig-<version>` with
  `product_conflicts: os-pig-devel` and `product_tier: 3`. The plugins
  repository's development branch carries an `Mk/devel.mk` that sets
  `PLUGIN_DEVEL?= yes`, so an unmodified checkout builds the development
  variant. `make PLUGIN_DEVEL=` builds the release one, which is what
  `scripts/build-package.sh` does (`DEVEL=1` keeps the default).
* Do **not** force the suffix instead: `make PLUGIN_SUFFIX=` renames the
  package while keeping the development variant's conflicts, so `os-pig` ends up
  declaring that it conflicts with `os-pig`. OPNsense reads
  `product_conflicts` as a list of packages that are gone, and drops anything it
  finds there from its plugin list - which is how a hand-installed package ends
  up listed as "(misconfigured)" for good. See INSTALL.md step 4.

## What a `.pkg` actually is

Three things, in a zstd tar: `+COMPACT_MANIFEST`, `+MANIFEST`, and the payload -
whose members carry **absolute** paths (`/usr/local/...`, not `./...`). The keys
this package's manifest has, and nothing else:

```
abi annotations arch categories comment desc files flatsize licenselogic
licenses maintainer name origin prefix scripts version www
```

There is **no `deps` key**, because the plugin declares no dependency: nothing in
this package needs a repository. Each `files` entry is `{gname, mtime, perm, sum,
uname}`, and `sum` is not the hex sha256 that older pkg wrote:

```python
import hashlib

ALPHA = "ybndrfg8ejkmcpqxot1uwisza345h769"          # z-base-32

def pkgsum(data):
    n = int.from_bytes(hashlib.blake2b(data).digest(), "little")
    return "2$" + "".join(ALPHA[(n >> 5 * i) & 31] for i in range(103))
```

BLAKE2b-512 over the file's bytes, read as a **little-endian** integer, five bits
per character from the low end, z-base-32 alphabet, `2$` as the scheme tag; the
103rd character carries the final two bits. `flatsize` is the plain sum of the
payload byte counts, and `mtime` is the source file's own, kept by `cp -a`.

Run that against the artifact above and it matches on all 18 files and on
`flatsize` - computed on a Linux box, from a package `pkg create` wrote on
FreeBSD. `pkg create` also takes `-t timestamp` to pin mtimes, which the framework
does not pass.

That is the whole container, and it is why
[scripts/build-package-linux.py](scripts/build-package-linux.py) can write it
with no FreeBSD involved: it recomputes every field above from `net/pig`, and
`--compare` diffs the result against a build like the one here. The one
difference that survives is `product_hash` and `product_tree`, which describe the
plugins *checkout* - `git rev-parse --short=9 HEAD` and its root tree, per
`Scripts/version.sh` - and mean nothing outside one. Pass `--plugins-checkout`
to take them from a real checkout. What settled the question was installing the
result: `pkg install --no-repo-update` in the guest above, then `pkg check -s
os-pig` clean, which is pkg validating those digests rather than taking them on
trust.

## What this build does not prove

No `opnsense/core` beside the checkout means no upstream `lint` target -
`Mk/lint.mk` is a one-line `.-include` of `../core/Mk/lint.mk` and the include is
silent - and it means no `configctl`, no GUI and no model migrations. What the
VM proves is that the plugin packages cleanly: 18 files, `0755` on
`rc.d/os-pig` and `generate_config.py`, and a `post-install` that runs the
migrations, the template reload and the configd restart. Installing it is still
the box's job: [INSTALL.md](INSTALL.md) step 4, with `--no-repo-update`.
