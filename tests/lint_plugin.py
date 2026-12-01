#!/usr/bin/env python3
"""
Offline stand-in for `make lint` of the os-pig plugin.

Upstream lints a plugin with php, phpcs, parallel-lint and xmllint (see
Mk/lint.mk in the opnsense/plugins tree). None of those are installed here, so
this script re-checks the rules that actually break a build or the UI, using
nothing but the Python standard library:

  xml      every XML file parses
  model    the lint-model rules: <Default> only on a required field, the
           attribute and tag values upstream rejects, ValidationMessage style,
           option key != label, the mount point, and the model class next to it
  form     every field id resolves to an item the model declares, the widget
           type suits that item, and grid columns have unique order numbers
  shell    shebang present and `sh -n` clean (what lint-shell does)
  exec     files in rc.d / rc.syshook.d / scripts are executable unless they
           are data files (what lint-exec does)
  python   scripts parse
  php      no exec()/system()/passthru()/shell_exec() (what lint-exec greps)
  configd  +TARGETS lists exactly the templates present, actions files parse
  wiring   internalModelClass / internalServiceTemplate / getForm() / partial()
           all point at something that ships
  package  Makefile keys, pkg-descr, and no build droppings in src/

Run from the opensense_plugin directory:

    python3 -I tests/lint_plugin.py

Exit status is 0 when there are no errors; warnings are reported only. Set
OPNSENSE_CORE to a checkout of opnsense/core to also resolve the core view
partials instead of warning about them.
"""

import ast
import os
import re
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ElementTree

PLUGIN = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                       os.pardir, "net", "pig"))
SRC = os.path.join(PLUGIN, "src")
CORE = os.environ.get("OPNSENSE_CORE")

errors = []
warnings = []

# Values lint-model rejects outright: they are the defaults, so writing them
# out only makes the model harder to read.
FORBIDDEN_ATTRS = {"Required": "N", "Multiple": "N", "AsList": "N"}
FORBIDDEN_TAGS = {"FieldSeparator": ",", "BlankDesc": "None"}

# File types that never need the executable bit inside a service directory.
DATA_SUFFIXES = (".xml", ".csv", ".sql", ".md", ".conf", ".toml", ".json")

# Model field type -> widgets that make sense for it in a form.
WIDGET_OK = {
    "BooleanField": ("checkbox", "textbox"),
    "OptionField": ("dropdown", "select", "radio"),
    "IntegerField": ("text", "textbox", "number"),
    "NetworkField": ("text", "textbox"),
    "HostnameField": ("text", "textbox"),
    "TextField": ("text", "textbox", "password"),
    "PasswordField": ("password", "text", "textbox"),
    "CSVListField": ("text", "textbox"),
    "JsonKeyValueStoreField": ("text", "textbox"),
    # A read-only note rendered by the form, never submitted.
    "DescriptionField": ("text", "textbox"),
}


def fail(path, message):
    errors.append("%s: %s" % (path, message))


def warn(path, message):
    warnings.append("%s: %s" % (path, message))


def rel(path):
    return os.path.relpath(path, os.path.dirname(PLUGIN))


def read(path):
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read()


def walk_tree():
    """Every file under net/pig, in a stable order."""
    for dirpath, dirnames, filenames in os.walk(PLUGIN):
        dirnames.sort()
        for name in sorted(filenames):
            yield os.path.join(dirpath, name)


def under(path, directory):
    """True when path lives inside src/<directory>."""
    return ("%s/" % os.path.join(SRC, directory).replace(os.sep, "/")) \
        in rel(path).replace(os.sep, "/")


# --------------------------------------------------------------------------
# xml
# --------------------------------------------------------------------------

def check_xml():
    parsed = {}
    for path in walk_tree():
        if not path.endswith(".xml"):
            continue
        try:
            parsed[path] = ElementTree.parse(path).getroot()
        except ElementTree.ParseError as exc:
            fail(rel(path), "malformed XML: %s" % exc)
    return parsed


# --------------------------------------------------------------------------
# model
# --------------------------------------------------------------------------

def is_model_file(path):
    """A model is an XML file with a generated class of the same stem next to it.

    That is what separates Pig/Pig.xml from the ACL/ACL.xml and Menu/Menu.xml
    that live in the same tree: those describe permissions and the menu and
    have no <items>, no <mount> and no class file.
    """
    return ("/models/" in rel(path).replace(os.sep, "/")
            and os.path.isfile("%s.php" % path[:-4]))


def check_model_fields(path, node, where, required_default):
    """Apply the lint-model rules to one nesting level, then recurse."""
    for child in node:
        # <Required>Y</Required> is a child tag. The attribute spelling turns up
        # in older plugins too, so read both.
        required = (child.findtext("Required") or child.attrib.get("Required")
                    or required_default)
        label = "%s%s" % (where, child.tag)

        if child.find("Default") is not None and required != "Y":
            fail(path, "<%s> declares <Default> but is not Required=\"Y\"" % label)

        for key, bad in FORBIDDEN_ATTRS.items():
            if child.attrib.get(key) == bad or (child.findtext(key) or "").strip() == bad:
                fail(path, "<%s> sets %s to \"%s\"; that is the default, drop it"
                          % (label, key, bad))

        for tag, bad in FORBIDDEN_TAGS.items():
            value = child.findtext(tag)
            if value is not None and value.strip() == bad:
                fail(path, "<%s> sets <%s>%s</%s>, which is the default"
                          % (label, tag, value, tag))

        if child.attrib.get("type") == "CSVListField" and child.find("Mask") is None:
            fail(path, "<%s> is a CSVListField and needs a <Mask>" % label)

        message = child.findtext("ValidationMessage")
        if message is not None:
            message = message.strip()
            if message[:1].islower() or message[:1] == " ":
                fail(path, "<%s> ValidationMessage must not start lower case: %r"
                          % (label, message))
            if message and not message.endswith("."):
                fail(path, "<%s> ValidationMessage must end with a period" % label)

        description = child.findtext("description")
        if description is not None and description.strip().count("\n"):
            fail(path, "<%s> <description/> must be a single line" % label)

        options = child.find("OptionValues")
        if options is not None:
            for option in options:
                if (option.text or "").strip() == option.tag:
                    warn(path, "<%s> option <%s> repeats its key as its label"
                              % (label, option.tag))
                if (option.text or "").strip() == "":
                    fail(path, "<%s> option <%s> has no label" % (label, option.tag))

        if len(child):
            check_model_fields(path, child, label + "/", required)


def index_model(root):
    """{root item: type} plus {array name: {row item: type}}."""
    root_fields, arrays = {}, {}
    for child in root.find("items"):
        root_fields[child.tag] = child.attrib.get("type", "")
        if child.attrib.get("type") == "ArrayField":
            arrays[child.tag] = dict(
                (row.tag, row.attrib.get("type", "")) for row in child
            )
    return root_fields, arrays


def check_models(parsed):
    """Return the {field id head: {allowed key: type}} map used by forms."""
    index = {}
    for path, root in sorted(parsed.items()):
        if not is_model_file(path):
            continue

        items = root.find("items")
        if items is None:
            fail(rel(path), "model has no <items> node")
            continue
        check_model_fields(rel(path), items, "", None)

        mount = root.findtext("mount") or ""
        name = os.path.basename(os.path.dirname(path))
        if mount != "//OPNsense/%s" % name:
            fail(rel(path), "<mount>%s</mount>, expected //OPNsense/%s" % (mount, name))

        php = "%s.php" % path[:-4]
        if not os.path.isfile(php):
            fail(rel(path), "missing generated model class %s" % rel(php))
        elif "class %s extends" % name not in read(php):
            fail(rel(php), "no `class %s extends` in the model class" % name)

        root_fields, arrays = index_model(root)
        index[name.lower()] = root_fields
        for array_name, row_fields in arrays.items():
            index[array_name.lower()] = row_fields
    return index


# --------------------------------------------------------------------------
# forms
# --------------------------------------------------------------------------

def check_forms(parsed, index):
    for path, root in sorted(parsed.items()):
        if root.tag != "form":
            continue
        if "/forms/" not in rel(path).replace(os.sep, "/"):
            fail(rel(path), "a <form> belongs under the controller's forms/ directory")

        sequences = {}
        for field in root.findall("field"):
            field_id = (field.findtext("id") or "").strip()
            label = (field.findtext("label") or "").strip()
            widget = field.attrib.get("type", "") or (field.findtext("type") or "").strip()

            if not field_id:
                fail(rel(path), "field without <id>")
                continue
            if not label:
                fail(rel(path), "field %s has no <label>" % field_id)
            if not widget:
                fail(rel(path), "field %s has no <type>" % field_id)

            head, _, tail = field_id.partition(".")
            fields = index.get(head.lower())
            if fields is None:
                fail(rel(path), "field %s: no model item or ArrayField named %r"
                          % (field_id, head))
            elif tail not in fields:
                fail(rel(path), "field %s: %s has no item %r in the model"
                          % (field_id, head, tail))
            else:
                kind = fields[tail]
                if widget and widget not in WIDGET_OK.get(kind, ()):
                    warn(rel(path), "field %s uses type=%s for a model %s"
                              % (field_id, widget, kind))

            grid = field.find("grid_view")
            if grid is None:
                continue
            if (grid.findtext("ignore") or "").strip().lower() == "true":
                continue
            sequence = (grid.findtext("sequence") or "").strip()
            if sequence:
                if sequence in sequences:
                    fail(rel(path), "grid column %s reuses sequence %s (also %s)"
                              % (field_id, sequence, sequences[sequence]))
                sequences[sequence] = field_id

        # A grid needs at least one visible column or the table renders empty.
        visible = [f for f in root.findall("field")
                   if f.find("grid_view") is not None
                   and (f.find("grid_view").findtext("ignore") or "").strip().lower() != "true"]
        if visible and not sequences:
            warn(rel(path), "grid columns carry no <sequence>, the order is arbitrary")


# --------------------------------------------------------------------------
# shell, exec bits, python, php
# --------------------------------------------------------------------------

def check_exec_bits():
    for directory in ("etc/rc.d", "etc/rc.syshook.d", "opnsense/scripts"):
        base = os.path.join(SRC, directory)
        if not os.path.isdir(base):
            continue
        for path in walk_tree():
            if not under(path, directory) or path.endswith(DATA_SUFFIXES):
                continue
            if not os.stat(path).st_mode & stat.S_IXUSR:
                fail(rel(path), "must be executable (chmod 755)")


def check_shell():
    for path in walk_tree():
        if path.endswith(DATA_SUFFIXES + (".py", ".php", ".inc", ".volt")):
            continue
        is_script = under(path, "etc/rc.d") or under(path, "etc/rc.syshook.d") \
            or path.endswith(".sh")
        if not is_script:
            continue
        first = read(path).split("\n", 1)[0]
        if not first.startswith("#!"):
            fail(rel(path), "missing shebang")
            continue
        if not re.match(r"^#!(/bin/sh|/bin/bash|/usr/local/bin/bash)$", first):
            warn(rel(path), "unusual interpreter %r" % first)
        if shutil.which("sh"):
            proc = subprocess.run(["sh", "-n", path], capture_output=True, text=True)
            if proc.returncode:
                fail(rel(path), "sh -n: %s" % proc.stderr.strip())


def check_python():
    for path in walk_tree():
        if not path.endswith(".py"):
            continue
        try:
            ast.parse(read(path), filename=path)
        except SyntaxError as exc:
            fail(rel(path), "does not parse: line %d: %s" % (exc.lineno, exc.msg))
        if not read(path).startswith("#!"):
            warn(rel(path), "no shebang")


def check_php():
    for path in walk_tree():
        if not path.endswith((".php", ".inc")):
            continue
        text = read(path)
        # Exactly the four calls lint-exec greps for.
        for call in ("exec(", "system(", "passthru(", "shell_exec("):
            for match in re.finditer(r"(?<![\w>])%s" % re.escape(call), text):
                line = text[:match.start()].count("\n") + 1
                fail("%s:%d" % (rel(path), line),
                     "lint-exec rejects %s; use configd or a script" % call)
        if not text.startswith("<?php"):
            fail(rel(path), "PHP file must start with <?php")


# --------------------------------------------------------------------------
# configd
# --------------------------------------------------------------------------

ACTION_KEYS = ("command", "parameters", "type", "message", "errors", "socket",
               "priority", "response")


def check_configd(parsed):
    actions = {}
    for path in walk_tree():
        if os.path.basename(path) == "+TARGETS":
            directory = os.path.dirname(path)
            listed = set()
            for line in read(path).splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if ":" not in line:
                    fail(rel(path), "bad line %r, want template:target" % line)
                    continue
                source = line.split(":", 1)[0].strip()
                listed.add(source)
                if not os.path.isfile(os.path.join(directory, source)):
                    fail(rel(path), "+TARGETS references missing template %r" % source)
                target = line.split(":", 1)[1].strip()
                if not target.startswith("/"):
                    fail(rel(path), "target %r must be an absolute path" % target)
            for orphan in sorted(set(os.listdir(directory)) - listed - {"+TARGETS"}):
                fail(rel(path), "template %r is not listed in +TARGETS" % orphan)

        if not path.endswith(".conf") or "/actions.d/" not in rel(path).replace(os.sep, "/"):
            continue
        section = None
        for number, line in enumerate(read(path).splitlines(), 1):
            line = line.strip()
            if not line or line.startswith(("#", ";")):
                continue
            if line.startswith("["):
                if not line.endswith("]"):
                    fail(rel(path), "line %d: unterminated section header" % number)
                    continue
                section = line[1:-1]
                actions.setdefault(rel(path), set()).add(section)
                if not re.match(r"^[a-z][a-z0-9_]*$", section):
                    fail(rel(path), "line %d: section %r must be lower case" % (number, section))
                continue
            if section is None:
                fail(rel(path), "line %d: key outside of a section" % number)
                continue
            # configd action files use "key:value", not "key = value".
            key = line.split(":", 1)[0].strip()
            if ":" not in line or key not in ACTION_KEYS:
                fail(rel(path), "line %d: expected one of %s, got %r"
                          % (number, "/".join(ACTION_KEYS), line))

    return actions


def check_action_sections(available):
    """The service widget and configctl need start/stop/restart to exist.

    `pig restart` is what the apply button ends up calling, and the rc script's
    own status output is what core's service widget parses, so [status] too.
    """
    if not available:
        fail(rel(PLUGIN), "no actions.d file ships, so configd cannot control the service")
        return
    for name in sorted(available):
        sections = available[name]
        for action in ("start", "stop", "restart"):
            if action not in sections:
                fail(name, "action [%s] is missing" % action)
        for action in ("status", "reload"):
            if action not in sections:
                warn(name, "action [%s] is missing" % action)


# --------------------------------------------------------------------------
# wiring
# --------------------------------------------------------------------------

def check_wiring():
    controllers = os.path.join(SRC, "opnsense", "mvc", "app", "controllers")
    for path in walk_tree():
        if not path.endswith(".php") or not path.startswith(controllers):
            continue
        text = read(path)
        namespace = re.search(r"^namespace\s+([\w\\]+);", text, re.M)
        cls = re.search(r"^class\s+(\w+)", text, re.M)
        if not namespace or not cls:
            fail(rel(path), "missing namespace or class declaration")
            continue
        # PSR-4: OPNsense\Pig\Api\GeneralController -> <controllers>/OPNsense/Pig/Api/...
        expected = os.path.join(controllers, *namespace.group(1).split("\\"))
        if os.path.normpath(expected) != os.path.normpath(os.path.dirname(path)):
            fail(rel(path), "namespace %s does not match its directory" % namespace.group(1))
        if cls.group(1) != os.path.basename(path)[:-4]:
            fail(rel(path), "class %s does not match the file name" % cls.group(1))

        for model in re.finditer(r"internalModelClass\s*=\s*'([^']+)'", text):
            target = os.path.join(SRC, "opnsense", "mvc", "app", "models",
                                  *model.group(1).lstrip("\\").split("\\")) + ".php"
            if not os.path.isfile(target):
                fail(rel(path), "internalModelClass %s has no file %s"
                          % (model.group(1), rel(target)))

        for service in re.finditer(r"internalServiceTemplate\s*=\s*'([^']+)'", text):
            target = os.path.join(SRC, "opnsense", "service", "templates",
                                  *service.group(1).split("/"))
            if not os.path.isdir(target):
                fail(rel(path), "internalServiceTemplate %s has no template directory"
                          % service.group(1))

        for form in re.finditer(r"getForm(?:Grid)?\(\s*'([^']+)'", text):
            name = form.group(1)
            if not os.path.isfile(os.path.join(os.path.dirname(path), "forms", "%s.xml" % name)):
                fail(rel(path), "getForm('%s') has no forms/%s.xml" % (name, name))

        for view in re.finditer(r"pick\('([^']+)'\)", text):
            target = os.path.join(SRC, "opnsense", "mvc", "app", "views",
                                  "%s.volt" % view.group(1))
            if not os.path.isfile(target):
                fail(rel(path), "pick('%s') has no view %s" % (view.group(1), rel(target)))

    for path in walk_tree():
        if not path.endswith(".volt"):
            continue
        # Volt code spells the name with either quote style.
        for partial in re.finditer(r"partial\(\s*[\"']([^\"']+)[\"']", read(path)):
            name = partial.group(1)
            views = os.path.join(SRC, "opnsense", "mvc", "app", "views")
            if os.path.isfile(os.path.join(views, name + ".volt")):
                continue
            if CORE and os.path.isfile(os.path.join(CORE, "src", "opnsense", "mvc",
                                                    "app", "views", name + ".volt")):
                continue
            if name.startswith("layout_partials/"):
                warn(rel(path), "core partial %r not verified (set OPNSENSE_CORE)" % name)
                continue
            fail(rel(path), "partial %r does not resolve" % name)


# --------------------------------------------------------------------------
# packaging
# --------------------------------------------------------------------------

def check_package():
    makefile = os.path.join(PLUGIN, "Makefile")
    if not os.path.isfile(makefile):
        fail(rel(makefile), "missing")
    else:
        text = read(makefile)
        # plugins.mk reads the PLUGIN_ prefixed spelling; plain COMMENT and
        # MAINTAINER are the ports spelling and work as well.
        for key in ("NAME", "VERSION", "COMMENT", "MAINTAINER"):
            if not re.search(r"^(PLUGIN_)?%s\s*=" % key, text, re.M):
                fail(rel(makefile), "missing %s" % key)
        if "example.com" in text:
            warn(rel(makefile), "MAINTAINER is still a placeholder address")
        if 'include "../../Mk/plugins.mk"' not in text:
            fail(rel(makefile), "does not include ../../Mk/plugins.mk")
        # The version is not a free string: PLUGIN_VERSION is the pig release the
        # package carries and PLUGIN_REVISION this plugin's build number inside it
        # (both explained at the top of that Makefile). release-pkg.yml reads the
        # tag out of the version to fetch that binary, so a version that is not a
        # pig release names nothing to download, and a sub-number written with a
        # dash instead of pkg's underscore breaks the cut that recovers the plugin
        # name from the file name. Checked here rather than only in CI because the
        # FreeBSD path (scripts/build-package.sh) never runs the Python packager.
        version = re.search(r"^PLUGIN_VERSION\s*=\s*(\S+)", text, re.M)
        if version and not re.match(r"^[0-9]+\.[0-9]+\.[0-9]+$", version.group(1)):
            fail(rel(makefile),
                 "PLUGIN_VERSION %r is not a pig release spelled x.y.z, which is what"
                 " the package version claims to carry" % version.group(1))
        revision = re.search(r"^PLUGIN_REVISION\s*=\s*(\S+)", text, re.M)
        if revision and not re.match(r"^[0-9]+$", revision.group(1)):
            fail(rel(makefile),
                 "PLUGIN_REVISION %r is not a number; it is the build number within"
                 " PLUGIN_VERSION and pkg compares it numerically" % revision.group(1))

    if not os.path.isfile(os.path.join(PLUGIN, "pkg-descr")):
        fail(rel(PLUGIN), "missing pkg-descr")
    if os.path.isfile(os.path.join(PLUGIN, "pkg-plist")):
        warn(rel(PLUGIN), "pkg-plist is checked in; `make plist` generates it")

    for path in walk_tree():
        name = os.path.basename(path)
        if name in ("__pycache__",) or "__pycache__" in path \
           or name.endswith((".pyc", ".orig", ".bak", ".swp")) \
           or (name.startswith(".") and under(path, "src")):
            fail(rel(path), "build droppings must not ship in the plugin")


# --------------------------------------------------------------------------

def main():
    if not os.path.isdir(PLUGIN):
        print("plugin tree not found at %s" % PLUGIN, file=sys.stderr)
        return 2

    parsed = check_xml()
    index = check_models(parsed)
    if not index:
        fail(rel(PLUGIN), "no model found under src/opnsense/mvc/app/models")
    check_forms(parsed, index)
    check_exec_bits()
    check_shell()
    check_python()
    check_php()
    check_action_sections(check_configd(parsed))
    check_wiring()
    check_package()

    for message in errors:
        print("ERROR   %s" % message)
    for message in warnings:
        print("warning %s" % message)
    print("\n%d error(s), %d warning(s)" % (len(errors), len(warnings)))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
