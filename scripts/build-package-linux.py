#!/usr/bin/env python3
"""Build the os-pig package without FreeBSD.

The plugins build system is the only thing that has ever produced an os-pig
package, and it wants FreeBSD make and pkg create. Neither one is actually
load-bearing for this plugin: the manifest wildcard-grades the ABI because a
plugin carries no compiled code, the package declares no dependency so the one
pkg call that reaches for a repository never runs, and what pkg create
contributes is a JSON manifest and a zstd tar. Both are reproducible here, and
this script does it - then you can diff its output against a FreeBSD build with
--compare and see that the two agree.

--pig-binary is the one option that breaks that reasoning, because a package
holding a Go binary is not code-free any more. What is still reproducible is
the container around it.

That makes the check the interesting part, not the build. Run --compare against
a package a real pkg create wrote; the golden artifact is what keeps this
script honest as upstream drifts.

Usage:
    scripts/build-package-linux.py                     # -> dist/os-pig-<version>.pkg
    scripts/build-package-linux.py --compare gold.pkg  # and diff it
    scripts/build-package-linux.py --devel             # upstream's -devel name
    scripts/build-package-linux.py --pig-binary pig    # carries /usr/local/bin/pig

The last one is the difference between a package that needs the pig binary
placed beside it and one that is the whole install on a box with no uplink:
see README.md and INSTALL.md. It makes the package architecture-specific, which
is a claim this script checks (read_pig_binary) because the manifest's wildcard
ABI would otherwise let pkg install an amd64 binary on a box that cannot run it.

The plugin's Makefile is read for its PLUGIN_* variables; the defaults applied
here are the ones Mk/plugins.mk and Mk/defaults.mk apply, restated as Python.
Two of them, product_hash and product_tree, describe the plugins *checkout*
rather than the plugin, so outside one they are approximations - see
--plugins-checkout.
"""

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
from collections import OrderedDict

LOCALBASE = "/usr/local"
ALPHA = "ybndrfg8ejkmcpqxot1uwisza345h769"  # z-base-32

# Mk/plugins.mk assembles the install scripts from files in Templates/. These
# are those bodies, verbatim, with %%ARG%% left in place.
TEMPLATES = {
    "actions.d": "if [ -f /usr/local/etc/rc.d/configd ]; then "
                 "/usr/local/etc/rc.d/configd restart; fi\n",
    "rc.loader.d": "if [ -f /usr/local/etc/rc.configure_firmware ]; then "
                   "echo \"Reloading firmware configuration\"; "
                   "/usr/local/etc/rc.configure_firmware; fi\n",
    "models": "if [ -f /usr/local/opnsense/mvc/script/run_migrations.php ]; then "
              "/usr/local/opnsense/mvc/script/run_migrations.php %%ARG%%; fi\n",
    "configure": "if [ -f /usr/local/etc/rc.configure_plugins ]; then "
                 "echo \"Reloading plugin configuration\"; "
                 "/usr/local/etc/rc.configure_plugins %%ARG%%; fi\n",
    "templates": "if [ -f /usr/local/sbin/configctl ]; then "
                 "echo -n \"Reloading template %%ARG%%: \"; "
                 "/usr/local/sbin/configctl template reload %%ARG%%; fi\n",
}

# The version template, Templates/version, as a key order. json.dumps with a
# 4-space indent reproduces the file byte for byte.
ANNOTATION_KEYS = [
    "product_abi", "product_arch", "product_conflicts", "product_email",
    "product_hash", "product_id", "product_name", "product_tier",
    "product_tree", "product_version", "product_website",
]

# Fields that describe the build rather than the plugin, so a Linux build and a
# FreeBSD build of the same tree are expected to differ on them.
EXPECTED_DIFFS = {
    "annotations.product_hash", "annotations.product_tree",
    "annotations.product_abi", "annotations.product_arch",
    "annotations.product_tier", "mtime", "tar.uid", "tar.gid",
}

# Where the binary goes when one is embedded, and what pkg-descr says about it
# when one is not. Swapping the paragraph rather than editing pkg-descr keeps
# the upstream-shaped build reading like the upstream-shaped build; the swap
# fails loudly if the wording there ever moves, because a manifest that
# describes the wrong package is worse than a build error.
BINARY_PATH = LOCALBASE + "/bin/pig"
BINARY_ABSENT = """The pig binary itself is not part of this package and is not fetched at
install time; see the plugin README for how to place it."""
BINARY_PRESENT = """This package also carries the pig binary, built for FreeBSD/amd64, and
installs it as /usr/local/bin/pig. Nothing else has to be downloaded and no
package repository is needed on the box: one file is the whole install."""

# The ELF header fields that say what machine a binary belongs to. A package
# that carries one is a claim about the machine it runs on, and this plugin
# deliberately wildcard-grades its ABI (net/pig/Makefile), so pkg(8) cannot
# check that claim for us. Read from the header rather than from file(1), so
# the check works wherever this script does.
ELF_MAGIC = b"\x7fELF"
ELFCLASS64 = 2
ELFDATA2LSB = 1
ELFOSABI_SYSV = 0       # what a Linux toolchain leaves it at
ELFOSABI_FREEBSD = 9
ET_EXEC, ET_DYN = 2, 3
EM_X86_64 = 0x3E


def pkgsum(data):
    """pkg 2.x's per-file digest: BLAKE2b-512 read little-endian, five bits per
    character, z-base-32 alphabet, tagged "2$". The 103rd character carries the
    last two bits of the 512."""
    n = int.from_bytes(hashlib.blake2b(data).digest(), "little")
    return "2$" + "".join(ALPHA[(n >> 5 * i) & 31] for i in range(103))


def read_make_vars(makefile):
    """PLUGIN_* assignments from a plugin Makefile. Defaults live in the .mk
    files it includes and are applied by the caller, not here."""
    vars_ = {}
    with open(makefile, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("#") or not line.strip():
                continue
            match = re.match(r"^([A-Z][A-Z0-9_]*)\s*\??=\s*(.*?)\s*$", line)
            if match:
                vars_[match.group(1)] = match.group(2)
    return vars_


def plugin_metadata(plugin, devel):
    """Resolve the plugin's Makefile into the fields the manifest needs."""
    if not os.path.isdir(os.path.join(plugin, "src")):
        fail("%s has no src/ directory" % plugin)
    makefile = os.path.join(plugin, "Makefile")
    if not os.path.isfile(makefile):
        fail("%s has no Makefile" % plugin)
    mk = read_make_vars(makefile)

    for required in ("PLUGIN_NAME", "PLUGIN_VERSION", "PLUGIN_COMMENT"):
        if required not in mk:
            fail("Makefile does not set %s (plugins.mk requires it)" % required)

    name = mk["PLUGIN_NAME"]
    suffix = "" if not devel else mk.get("PLUGIN_SUFFIX", "-devel")
    pkgname = "os-%s%s" % (name, suffix)
    revision = mk.get("PLUGIN_REVISION", "0")
    pkgversion = mk["PLUGIN_VERSION"]
    if revision and revision != "0":
        pkgversion = "%s_%s" % (pkgversion, revision)

    if "PLUGIN_DEPENDS" in mk:
        fail("Makefile declares PLUGIN_DEPENDS (%s).\n"
             "  A dependency is resolved by `pkg install -yA`, which needs a\n"
             "  working pkg and a repository, so this build cannot do it. Build\n"
             "  the package on FreeBSD (FREEBSD-VM.md) instead." % mk["PLUGIN_DEPENDS"])
    if mk.get("PLUGIN_NO_ABI", "no") != "yes":
        fail("PLUGIN_NO_ABI is not yes, so the manifest needs this box's real\n"
             "  ABI (`pkg config abi`), which a Linux build cannot know.")

    category = os.path.basename(os.path.dirname(os.path.abspath(plugin)))
    descr = os.path.join(plugin, "pkg-descr")
    if not os.path.isfile(descr):
        fail("no pkg-descr; plugins.mk reads the manifest's desc from it")
    with open(descr, encoding="utf-8") as handle:
        desc = handle.read().rstrip("\n")

    return {
        "name": pkgname,
        "origin": "opnsense/%s" % pkgname,
        "version": pkgversion,
        "comment": mk["PLUGIN_COMMENT"],
        "maintainer": mk.get("PLUGIN_MAINTAINER", "N/A"),
        "www": mk.get("PLUGIN_WWW", "https://opnsense.org/"),
        # plugins.mk chooses the variant on PLUGIN_DEVEL, not on the name, and
        # two other fields follow from it (Mk/plugins.mk:104-112): the devel
        # build is os-<name>-devel and conflicts with os-<name>, the release
        # build is os-<name> and conflicts with os-<name>-devel. Conflicts are
        # then prefixed with os- and sorted, so a release package must not
        # name itself - core reads product_conflicts as "this package is
        # obsolete" and unregisters whatever it finds there, which is how a
        # self-conflict makes the plugins page say "(misconfigured)" for good.
        # PLUGIN_TIER ?= 3 (plugins.mk:49); the devel branch forces 4.
        "conflicts": "os-%s" % name if devel else "os-%s-devel" % name,
        "licenses": [mk.get("PLUGIN_LICENSE", "BSD2CLAUSE")],
        "categories": [category],
        "desc": desc,
        "tier": "4" if devel else mk.get("PLUGIN_TIER", "3"),
        "plugin_name": name,
    }


def read_pig_binary(path):
    """The bytes of a pig binary, once it is known to run on FreeBSD/amd64.
    Read once and returned whole, because the payload holds these same bytes.

    Worth more than it looks: the package wildcard-grades its own ABI so that
    it installs on any release, which also means nothing in pkg(8) will object
    to an aarch64 or a Linux binary sitting inside it. Those install cleanly and
    fail at exec, on a box that may have no way to look up why."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(64)
            data = head + handle.read()
    except OSError as exc:
        fail("cannot read the pig binary %s: %s" % (path, exc))
    if not data:
        fail("%s is empty" % path)
    if len(head) < 64 or head[:4] != ELF_MAGIC:
        fail("%s is not an ELF binary.\n"
             "  It has to be a FreeBSD/amd64 build of pig: `make pig-freebsd`\n"
             "  in the pig repository, or that release's pig-freebsd-amd64.zip.\n"
             "  scripts/build-pig-freebsd.sh does the cross-build from any\n"
             "  machine with Go." % path)
    e_class, e_data, osabi = head[4], head[5], head[7]
    e_type, e_machine = struct.unpack_from("<HH", head, 16)
    if e_class != ELFCLASS64 or e_data != ELFDATA2LSB:
        fail("%s is not a little-endian 64-bit ELF (EI_CLASS %d, EI_DATA %d).\n"
             "  This plugin's binary is built GOARCH=amd64."
             % (path, e_class, e_data))
    if e_machine != EM_X86_64:
        fail("%s is built for machine 0x%x, not x86-64 (0x%x).\n"
             "  A package carrying a binary belongs to one architecture, so build\n"
             "  one package per architecture rather than embedding this one."
             % (path, e_machine, EM_X86_64))
    if osabi != ELFOSABI_FREEBSD:
        # Worth the strictness. A Linux toolchain leaves this byte at 0, and so
        # does a FreeBSD binary linked without the OS tag, so 0 on its own says
        # nothing - but the failure it hides is the expensive one, a Linux
        # binary that installs cleanly and then will not exec. Every toolchain
        # that targets FreeBSD sets 9, the base linker and Go both.
        hint = ("\n  A Linux toolchain leaves this byte at 0, so this reads like a\n"
                "  Linux build of pig: it installs happily and fails at exec.\n"
                "  Cross-build it with GOOS=freebsd GOARCH=amd64\n"
                "  (scripts/build-pig-freebsd.sh)."
                if osabi == ELFOSABI_SYSV else
                "\n  Only a FreeBSD binary (OS/ABI %d) belongs in this package."
                % ELFOSABI_FREEBSD)
        fail("%s is an ELF for OS/ABI %d, not FreeBSD (%d).%s"
             % (path, osabi, ELFOSABI_FREEBSD, hint))
    if e_type not in (ET_EXEC, ET_DYN):
        fail("%s has ELF type %d, which is not an executable." % (path, e_type))
    return data


def desc_with_binary(desc):
    """pkg-descr's paragraph about the missing binary, replaced by the one
    describing the embedded one."""
    if BINARY_ABSENT not in desc:
        fail("pkg-descr no longer holds the paragraph this script swaps when\n"
             "  --pig-binary is used. Either restore it or update BINARY_ABSENT\n"
             "  in scripts/build-package-linux.py to match the new wording.")
    return desc.replace(BINARY_ABSENT, BINARY_PRESENT)


def stage(plugin, mtime=None):
    """The payload: src/ mapped onto /usr/local, plus the generated version
    file. Mirrors plugins.mk's install target, including the .shadow and man
    rules. Returns [(abs path, mode, mtime, bytes)] sorted."""
    src = os.path.join(plugin, "src")
    out = []
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames.sort()
        for filename in sorted(filenames):
            full = os.path.join(dirpath, filename)
            rel = os.path.relpath(full, src).replace(os.sep, "/")
            if rel.endswith(".in"):
                fail("%s needs the framework's SED_REPLACE to build; a Linux\n"
                     "  build does not have those substitutions. Remove the .in\n"
                     "  suffix or build on FreeBSD." % rel)
            mode = os.stat(full).st_mode & 0o7777
            stamp = mtime if mtime is not None else int(os.stat(full).st_mtime)
            if rel.endswith(".shadow"):
                rel = rel[: -len(".shadow")] + ".sample"
            data = open(full, "rb").read()
            if rel.split("/")[0] == "man":
                data = gzip.compress(data, 9, mtime=0)
                rel += ".gz"
            out.append(("%s/%s" % (LOCALBASE, rel), mode, stamp, data))

    # The framework adds this one; it is not in src/. The caller fills in the
    # bytes once the annotations are known, so it is left to do_package().
    out.sort()
    return out


def model_names(plugin):
    """src/opnsense/mvc/app/models is scanned two directories deep, sorted."""
    return _dirs_two_deep(os.path.join(plugin, "src/opnsense/mvc/app/models"))


def template_names(plugin):
    return _dirs_two_deep(os.path.join(plugin, "src/opnsense/service/templates"))


def _dirs_two_deep(root):
    if not os.path.isdir(root):
        return []
    found = []
    for entry in sorted(os.listdir(root)):
        first = os.path.join(root, entry)
        if not os.path.isdir(first):
            continue
        for second in sorted(os.listdir(first)):
            if os.path.isdir(os.path.join(first, second)):
                found.append("%s/%s" % (entry, second))
    return found


def build_scripts(plugin):
    """The +POST_INSTALL and +POST_DEINSTALL bodies, assembled the way
    plugins.mk's scripts-auto target does it, in that order."""
    src = os.path.join(plugin, "src")
    post_install, post_deinstall = [], []

    if os.path.isdir(os.path.join(src, "etc/rc.syshook.d")):
        for stage_name in ("early", "start"):
            hookdir = os.path.join(src, "etc/rc.syshook.d")
            for dirpath, _, filenames in os.walk(hookdir):
                for filename in sorted(filenames):
                    if filename.endswith("." + stage_name):
                        rel = os.path.relpath(os.path.join(dirpath, filename), src)
                        post_install.append("%s/etc/rc.syshook.d/%s" % (LOCALBASE, rel))

    if os.path.isdir(os.path.join(src, "opnsense/service/conf/actions.d")):
        post_install.append(TEMPLATES["actions.d"])
    if os.path.isdir(os.path.join(src, "etc/rc.loader.d")):
        post_install.append(TEMPLATES["rc.loader.d"])
        post_deinstall.append(TEMPLATES["rc.loader.d"])

    for model in model_names(plugin):
        post_install.append(TEMPLATES["models"].replace("%%ARG%%", model))
        post_install.append(TEMPLATES["configure"].replace("%%ARG%%", "POST_INSTALL"))
        post_deinstall.append(TEMPLATES["configure"].replace("%%ARG%%", "POST_DEINSTALL"))

    for tmpl in template_names(plugin):
        post_install.append(TEMPLATES["templates"].replace("%%ARG%%", tmpl))

    repos = os.path.join(src, "opnsense/scripts/firmware/repos")
    if os.path.isdir(repos):
        for dirpath, _, filenames in os.walk(repos):
            for filename in sorted(filenames):
                rel = os.path.relpath(os.path.join(dirpath, filename), src)
                post_install.append("%s/%s" % (LOCALBASE, rel))

    def render(parts):
        # pkg create stores the script without its final newline.
        return "".join(parts).rstrip("\n")

    scripts = OrderedDict()
    if post_install:
        scripts["post-install"] = render(post_install)
    if post_deinstall:
        scripts["post-deinstall"] = render(post_deinstall)
    return scripts


def annotations(meta, opts):
    ann = OrderedDict()
    ann["product_abi"] = opts.product_abi
    ann["product_arch"] = opts.product_arch
    ann["product_conflicts"] = meta["conflicts"]
    ann["product_email"] = meta["maintainer"]
    ann["product_hash"] = opts.product_hash
    ann["product_id"] = meta["name"]
    ann["product_name"] = meta["plugin_name"]
    ann["product_tier"] = meta["tier"]
    ann["product_tree"] = opts.product_tree
    ann["product_version"] = meta["version"]
    ann["product_website"] = meta["www"]
    return ann


def git_product_fields(checkout):
    """Scripts/version.sh, which is what the framework actually runs:
    the checkout's short HEAD and its root tree."""
    def git(*args):
        proc = subprocess.run(["git", "-C", checkout] + list(args),
                              capture_output=True, text=True)
        if proc.returncode:
            return ""
        return proc.stdout.strip()

    if not os.path.isdir(os.path.join(checkout, ".git")):
        fail("%s is not a git checkout" % checkout)
    short = git("rev-parse", "--short=9", "HEAD")
    tree = git("rev-parse", "HEAD^{tree}")
    if not short or not tree:
        fail("git rev-parse in %s produced nothing" % checkout)
    return short, tree


def content_tree_hash(paths):
    """A stand-in for product_tree outside a plugins checkout: a hash over the
    payload's paths and contents, so it still moves when the plugin moves."""
    digest = hashlib.sha1()
    for path, mode, _stamp, data in paths:
        digest.update(path.encode())
        digest.update(b"\0%o\0" % mode)
        digest.update(hashlib.sha1(data).digest())
    return digest.hexdigest()


def zstd_compress(payload, level):
    try:
        from compression import zstd
        return zstd.compress(payload, level=level)
    except ImportError:
        pass
    try:
        import zstandard
        return zstandard.ZstdCompressor(level=level).compress(payload)
    except ImportError:
        pass
    cli = shutil.which("zstd")
    if not cli:
        fail("no zstd: need Python 3.14's compression.zstd, the zstandard\n"
             "  module, or the zstd command on PATH")
    proc = subprocess.run([cli, "-q", "-%d" % level, "-c"], input=payload,
                          capture_output=True)
    if proc.returncode:
        fail("zstd failed: %s" % proc.stderr.decode(errors="replace").strip())
    return proc.stdout


def zstd_decompress(payload):
    try:
        from compression import zstd
        return zstd.decompress(payload)
    except ImportError:
        pass
    try:
        import zstandard
        return zstandard.ZstdDecompressor().decompress(payload)
    except Exception:
        pass
    cli = shutil.which("zstd")
    proc = subprocess.run([cli, "-q", "-d", "-c"], input=payload, capture_output=True)
    if proc.returncode:
        fail("zstd -d failed: %s" % proc.stderr.decode(errors="replace").strip())
    return proc.stdout


def tar_member(name, mode, uid, gid, mtime, data, uname="root", gname="wheel"):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = mode
    info.type = tarfile.REGTYPE
    info.uid, info.gid = uid, gid
    info.uname, info.gname = uname, gname
    info.mtime = mtime
    return info, data


def make_tar(members):
    """ustar, as pkg create writes it: magic "ustar\\0" version "00"."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for info, data in members:
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def json_bytes(obj):
    """pkg writes the manifest as one line with no spaces after the separators
    and no trailing newline."""
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()


def do_package(plugin, opts):
    meta = plugin_metadata(plugin, opts.devel)
    if opts.tier:
        meta["tier"] = opts.tier
    payload = stage(plugin, opts.mtime)

    # Added before the tree hash so the binary is part of what product_tree
    # describes: an embedded package's identity covers the binary inside it.
    if opts.pig_binary:
        meta["desc"] = desc_with_binary(meta["desc"])
        binary = read_pig_binary(opts.pig_binary)
        payload.append((BINARY_PATH, 0o755,
                        opts.mtime if opts.mtime is not None
                        else int(os.stat(opts.pig_binary).st_mtime), binary))

    product_hash, product_tree = opts.product_hash, opts.product_tree
    if opts.plugins_checkout:
        product_hash, product_tree = git_product_fields(opts.plugins_checkout)
    if not product_hash:
        product_hash = content_tree_hash(payload)[:9]
    if not product_tree:
        product_tree = content_tree_hash(payload)
    opts.product_hash, opts.product_tree = product_hash, product_tree

    version_file = (json.dumps(annotations(meta, opts), indent=4) + "\n").encode()
    payload.append(("%s/opnsense/version/%s" % (LOCALBASE, meta["plugin_name"]),
                    0o644, opts.mtime if opts.mtime is not None else
                    int(os.stat(os.path.join(plugin, "Makefile")).st_mtime),
                    version_file))
    payload.sort()

    files = OrderedDict()
    for path, mode, stamp, data in payload:
        files[path] = OrderedDict((("sum", pkgsum(data)), ("uname", "root"),
                                   ("gname", "wheel"),
                                   ("perm", "%04o" % mode), ("mtime", stamp)))

    manifest = OrderedDict()
    for key in ("name", "origin", "version", "comment", "maintainer", "www"):
        manifest[key] = meta[key]
    manifest["abi"] = opts.abi
    manifest["arch"] = opts.arch
    manifest["prefix"] = LOCALBASE
    manifest["flatsize"] = sum(len(data) for _, _, _, data in payload)
    manifest["licenselogic"] = "single"
    manifest["licenses"] = meta["licenses"]
    manifest["desc"] = meta["desc"]
    manifest["categories"] = meta["categories"]
    manifest["annotations"] = annotations(meta, opts)
    manifest["files"] = files
    scripts = build_scripts(plugin)
    if scripts:
        manifest["scripts"] = scripts

    compact = OrderedDict((k, v) for k, v in manifest.items()
                          if k not in ("files", "scripts"))

    members = [tar_member("+COMPACT_MANIFEST", 0o644, 0, 0, 0, json_bytes(compact)),
               tar_member("+MANIFEST", 0o644, 0, 0, 0, json_bytes(manifest))]
    for path, mode, stamp, data in payload:
        members.append(tar_member(path, mode, opts.tar_uid, opts.tar_gid, stamp, data))

    blob = zstd_compress(make_tar(members), opts.level)
    return manifest, blob


def fail(message):
    sys.stderr.write("FAIL: %s\n" % message)
    raise SystemExit(1)


def read_pkg(path):
    with open(path, "rb") as handle:
        blob = zstd_decompress(handle.read())
    tar = tarfile.open(fileobj=io.BytesIO(blob))
    out = {}
    for name in ("+MANIFEST", "+COMPACT_MANIFEST"):
        member = tar.extractfile(name)
        out[name] = json.loads(member.read().decode(), object_pairs_hook=OrderedDict)
    out["tar"] = {m.name: m for m in tar.getmembers()}
    out["data"] = {}
    for name, info in out["tar"].items():
        if name.startswith(LOCALBASE):
            out["data"][name] = tar.extractfile(info).read()
    return out


def compare(built_pkg, golden_path, embedded=False, binary_size=0):
    """Diff a build against a package a real pkg create wrote. Differences in
    EXPECTED_DIFFS are reported but do not fail the run. Both arguments go
    through read_pkg, so this also proves this script's own output parses.

    embedded=True says this build carries a pig binary and the golden one was
    built without. That is not a licence to wave fields through: the binary, the
    description that describes it and the flatsize it adds are each checked
    against what embedding is supposed to produce, so an embedded build still
    has to agree with the golden package everywhere else."""
    built, golden = read_pkg(built_pkg), read_pkg(golden_path)
    bman, gman = built["+MANIFEST"], golden["+MANIFEST"]
    problems, noted = [], []

    # What embedding should make these two fields say. The golden package is
    # usually the previous release, which may well have been built with a binary
    # of its own, so both directions are worked out from what it holds rather
    # than assumed: desc is expected to be swapped only when it still says the
    # binary is missing, and the size is expected to grow only when it has no
    # /usr/local/bin/pig to grow from.
    expected = {}
    if embedded:
        gold_desc = gman.get("desc", "")
        expected["desc"] = (desc_with_binary(gold_desc) if BINARY_ABSENT in gold_desc
                            else gold_desc)
        expected["flatsize"] = (gman.get("flatsize") or 0) + (
            0 if BINARY_PATH in gman.get("files", {}) else binary_size)

    def diff(label, mine, theirs):
        if mine == theirs:
            return
        if label in expected and mine == expected[label]:
            noted.append("%-28s as an embedded build should" % label)
        elif label in EXPECTED_DIFFS:
            noted.append("%-28s %r != %r" % (label, mine, theirs))
        else:
            problems.append("%-28s %r != %r" % (label, mine, theirs))

    bfiles, gfiles = bman["files"], gman["files"]
    # The version file is generated, and its bytes are the annotations, two of
    # which describe the plugins checkout rather than the plugin. Normalise
    # those two out of the golden copy: what is left has to be byte-identical,
    # or the difference is real and not the one we came here to excuse.
    generated = [p for p in gfiles if p.startswith(LOCALBASE + "/opnsense/version/")]
    for path in sorted(set(bfiles) - set(gfiles)):
        if embedded and path == BINARY_PATH:
            noted.append("embedded %s, which the golden package does not carry" % path)
            continue
        problems.append("extra file                 %s" % path)
    for path in sorted(set(gfiles) - set(bfiles)):
        problems.append("missing file               %s" % path)
    for path in sorted(set(bfiles) & set(gfiles)):
        mine, theirs = bfiles[path], gfiles[path]
        fields = ["perm", "uname", "gname"]
        if path in generated:
            gold = golden["data"][path]
            for key in ("product_hash", "product_tree"):
                # Matched on the key as well as the value, and that is not only
                # tidier: product_hash is the first nine characters of
                # product_tree, so replacing the bare value rewrites the prefix
                # inside the tree too and the two never line up again. Outside a
                # plugins checkout both come from the same hash, so the two
                # builds agree and nothing notices - the trap only opens when
                # one side's payload moves, which is what --pig-binary does.
                gold = gold.replace(
                    ('"%s": "%s"' % (key, gman["annotations"][key])).encode(),
                    ('"%s": "%s"' % (key, bman["annotations"][key])).encode())
            if gold == built["data"][path]:
                noted.append("generated %s: only product_hash/product_tree differ"
                             % path)
            else:
                problems.append("generated %s differs beyond those two fields" % path)
        else:
            fields.insert(0, "sum")
        for field in fields:
            if mine[field] != theirs[field]:
                problems.append("%-4s %-8s %s != %s  %s"
                                % ("file", field, path, mine[field], theirs[field]))
        if mine["mtime"] != theirs["mtime"]:
            noted.append("file    mtime    %s differs" % path)

    for key in ("name", "origin", "version", "comment", "maintainer", "www",
                "abi", "arch", "prefix", "flatsize", "licenselogic", "licenses",
                "desc", "categories"):
        diff(key, bman.get(key), gman.get(key))

    for key in ANNOTATION_KEYS:
        diff("annotations.%s" % key,
             bman.get("annotations", {}).get(key),
             gman.get("annotations", {}).get(key))

    for name in set(bman.get("scripts", {})) | set(gman.get("scripts", {})):
        diff("scripts.%s" % name, bman.get("scripts", {}).get(name),
             gman.get("scripts", {}).get(name))

    print("payload files : %d built, %d golden" % (len(bfiles), len(gfiles)))
    print("flatsize      : %s built, %s golden"
          % (bman.get("flatsize"), gman.get("flatsize")))
    for line in noted:
        print("  differs (expected): %s" % line)
    if problems:
        print("\ndifferences that are not expected:")
        for line in problems:
            print("  %s" % line)
        return 1
    print("\nmatches the FreeBSD-built package on every field that is not\n"
          "build-specific (%d noted above)" % len(noted))
    return 0


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--plugin", default=os.path.join(root, "net/pig"),
                        help="the plugin directory (default: net/pig)")
    parser.add_argument("-o", "--out", default=None,
                        help="output .pkg (default: dist/<pkgname>-<version>.pkg)")
    parser.add_argument("--devel", action="store_true",
                        help="keep upstream's -devel package name")
    parser.add_argument("--abi", default="FreeBSD:*:*")
    parser.add_argument("--arch", default="freebsd:*:*")
    parser.add_argument("--pig-binary", default=None, metavar="PATH",
                        help="also ship this FreeBSD/amd64 pig binary as "
                             "/usr/local/bin/pig, for a package that installs on "
                             "an offline box with nothing else to download. "
                             "Without it the package is the plugin only, and the "
                             "binary is placed separately (INSTALL.md)")
    parser.add_argument("--mtime", type=int, default=None,
                        help="pin every payload mtime for a reproducible build")
    parser.add_argument("--level", type=int, default=3, help="zstd level")
    parser.add_argument("--tier", default=None, help="override product_tier")
    parser.add_argument("--product-hash", default=None,
                        help="the plugins checkout's short HEAD")
    parser.add_argument("--product-tree", default=None,
                        help="the plugins checkout's root tree")
    parser.add_argument("--product-abi", default="26.7",
                        help="the OPNsense release this targets (opnsense-version -a)")
    parser.add_argument("--product-arch", default="amd64")
    parser.add_argument("--plugins-checkout", default=None,
                        help="an opnsense/plugins checkout: run Scripts/version.sh "
                             "there for product_hash and product_tree")
    parser.add_argument("--compare", default=None, metavar="GOLDEN.pkg",
                        help="diff the build against a FreeBSD-built package")
    parser.add_argument("--print-pkgname", action="store_true",
                        help="print <name>-<version> and exit: what CI names the "
                             "artifact and the release tag after")
    parser.add_argument("--tar-uid", type=int, default=0,
                        help="numeric uid in the tar; pkg create wrote 65534")
    parser.add_argument("--tar-gid", type=int, default=0)
    opts = parser.parse_args()

    plugin = os.path.abspath(opts.plugin)

    if opts.print_pkgname:
        meta = plugin_metadata(plugin, opts.devel)
        print("%s-%s" % (meta["name"], meta["version"]))
        return 0

    manifest, blob = do_package(plugin, opts)

    if opts.out:
        out = opts.out
    else:
        # A distinct default, so an embedded build cannot quietly overwrite the
        # slim one sitting in dist/. The manifest inside is what pkg installs
        # from; the name is only for whoever is choosing a file to copy.
        tail = "-with-binary-amd64" if opts.pig_binary else ""
        out = os.path.join(root, "dist",
                           "%s-%s%s.pkg" % (manifest["name"], manifest["version"],
                                            tail))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "wb") as handle:
        handle.write(blob)

    print("package built (no FreeBSD):")
    print("  %s  (%d bytes)" % (out, len(blob)))
    print("  payload files: %d" % len(manifest["files"]))
    print("  abi %s  arch %s  flatsize %s"
          % (manifest["abi"], manifest["arch"], manifest["flatsize"]))
    print("  %s" % manifest["maintainer"])

    if opts.pig_binary:
        print("  embeds %s as %s (%d bytes)"
              % (opts.pig_binary, BINARY_PATH,
                 os.path.getsize(opts.pig_binary)))
        if "*" in manifest["abi"] or "*" in manifest["arch"]:
            print()
            print("note: abi and arch are still wildcards (%s / %s), which is honest\n"
                  "      only while a package carries no compiled code. A box of\n"
                  "      another architecture installs this and finds out at start,\n"
                  "      when /usr/local/etc/rc.d/os-pig rejects the binary. Pass\n"
                  "      --arch the way `pkg config abi` prints on the box you\n"
                  "      target and pkg refuses it at install instead, but it then\n"
                  "      refuses other FreeBSD releases on that architecture too."
                  % (manifest["abi"], manifest["arch"]))

    if opts.compare:
        print()
        print("comparing against %s:" % opts.compare)
        return compare(out, opts.compare, embedded=bool(opts.pig_binary),
                       binary_size=(os.path.getsize(opts.pig_binary)
                                    if opts.pig_binary else 0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
