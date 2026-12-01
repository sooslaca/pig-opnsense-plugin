#!/usr/local/bin/python3
"""
Generate a pig configuration file from OPNsense settings.

Reads the os-pig model (by default the //OPNsense/Pig node of the OPNsense
configuration database) and writes a TOML file suitable for `pig -config`.

The generated configuration is deliberately air-gapped:

  * no [tunnels.ice] block          -> pig never contacts a STUN server and
                                       never dials an MQTT broker
                                       (see pkg/config/initialize.go,
                                       InitializeICE() returns early when ICE
                                       is absent or disabled)
  * no stun_global / mqtt_global    -> the built-in public defaults are never
                                       used because ICE is off
  * no [tunnels.auth] block         -> authentication stays at its default
                                       ("none"), so no OIDC / OAuth / JWT
                                       identity provider is required
  * trust is expressed with local PEM file paths only, so there is no
    dependency on any external PKI or ACME service

Only the Python standard library is used: the plugin must work on a machine
with no package repository reachable.
"""

import argparse
import ipaddress
import os
import platform
import re
import sys
import xml.etree.ElementTree as ElementTree

DEFAULT_CONFIG_DB = "/conf/config.xml"
DEFAULT_OUTPUT = "/usr/local/etc/pig/pig.toml"

VALID_DIRECTIONS = ("listen", "connect")
# Same order as Pig.xml's OptionValues: this tuple is quoted to the operator in the
# unsupported-proto warning below, so it should read like the dropdown they used.
VALID_PROTOS = ("ws", "tls", "quic", "dtls")
VALID_ROUTE_TYPES = ("tunnel", "bypass", "static")
VALID_LOG_LEVELS = ("error", "warn", "info", "debug", "trace")

DEFAULT_LOG_LEVEL = "info"
DEFAULT_MTU = 1420
DEFAULT_RECONNECT_INTERVAL = 5
# ws is what pig itself picks for a tunnel that leaves proto unset (pkg/config/
# initialize.go: DefaultICEProtocol = TransportWS), and it is not the plaintext
# option: pig builds a TLS config for ws exactly as it does for tls
# (pkg/controller/listen.go, dial.go). Defaulting to it here means a tunnel with no
# proto stored - a config.xml from an older plugin, say - gets the same transport a
# new one does, rather than whatever this script happened to prefer.
DEFAULT_PROTO = "ws"

# pig owns this file: it opens it once and rotates it itself when it reaches
# LOG_ROTATE_SIZE, so newsyslog must stay away from it (see INSTALL.md).
LOG_FILE = "/var/log/pig.log"
LOG_ROTATE_SIZE = "10m"

# pkg/route has a backend for darwin, linux and windows only, so a FreeBSD pig
# relies on the connected route each tunnel gets from SIOCAIFADDR and installs
# no others. This generator runs on the box pig will run on, so the platform
# here is the platform that decides whether a route in the GUI becomes a route
# in the kernel. See FREEBSD-STATUS.md.
PIG_INSTALLS_ROUTES = platform.system() != "FreeBSD"

# What a tun device may be called, as one shape used in three places: the model
# mask, the warning below and the interface name OPNsense will list.
#
# 15 characters because that is IFNAMSIZ - 1, the longest name the kernel stores,
# and a letter first because the kernel derives the driver from the leading
# letters of a name; a name of only digits is not a name. Letters and digits only
# so that no separator is mistaken for a unit number: "tun0" and "pig0" both read
# as driver tun or pig plus unit 0 to anything that splits names that way, and
# OPNsense is one of those - it hides every device whose leading letters are on
# its list of virtual device types, tun among them, which is the whole reason to
# choose a name here. See FREEBSD-STATUS.md and INSTALL.md.
DEVICE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,14}$")

# Where the model is mounted. The first hit wins; the rest are kept so the
# generator keeps working on a config written by an older layout.
SECTION_PATHS = (
    "OPNsense/Pig",     # current mount: //OPNsense/Pig
    "OPNsense/pig",
    "service/pig",      # pre-MVC layout
    "pig",
)

TUNNEL_FIELD = "tunnel"

# Tags that belong to a tunnel row. Used to tell "this element is a row" from
# "this element is the ArrayField container holding rows".
ROW_TAGS = (
    "enabled", "name", "direction", "proto",
    "listen_address", "listen_port", "cert_file", "key_file", "client_ca",
    "connect_address", "connect_port", "reconnect_interval",
    "ca_file", "client_cert", "client_key", "insecure",
    "tunnel_address", "mtu", "adapter_name", "tunnel_routes", "bypass_routes", "description",
)

warnings = []


def warn(message):
    warnings.append(message)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def text(node, tag, default=""):
    """First non-empty text of <tag> below node, else default."""
    if node is None:
        return default
    child = node.find(tag)
    if child is None or child.text is None:
        return default
    value = child.text.strip()
    return value if value != "" else default


def texts(node, tag):
    """All non-empty texts of every <tag> below node, in document order.

    A list field (AsList="Y") is stored as one comma separated node, but older
    layouts wrote one node per entry, so both are read here.
    """
    if node is None:
        return []
    values = []
    for child in node.findall(tag):
        if child.text is None:
            continue
        value = child.text.strip()
        if value != "":
            values.append(value)
    return values


def as_int(value, field, minimum, maximum, default):
    if value == "":
        return default
    try:
        number = int(value)
    except ValueError:
        warn("%s '%s' is not a number, using %s" % (field, value, default))
        return default
    if number < minimum or number > maximum:
        warn("%s %d out of range %d..%d, using %d" % (field, number, minimum, maximum, default))
        return default
    return number


def device_name(value, label, taken):
    """Interface name to ask the kernel for, or "" to let the kernel name it.

    The GUI masks the same shape, so this is the second look: the value reaches
    the kernel through an ioctl, and a name the kernel rejects fails the tunnel
    at startup instead of failing the form. A name already claimed is dropped for
    the same reason - two adapters asking for one name cannot both come up, and
    which of them wins is not worth guessing at.
    """
    if value == "":
        return ""
    if not DEVICE_NAME.match(value):
        warn("%s: '%s' is not a usable interface name (one letter, then letters and "
             "digits, at most 15 characters), so the kernel will name this adapter"
             % (label, value))
        return ""
    if value in taken:
        warn("%s: another adapter already claims the name '%s', so the kernel will "
             "name this adapter; two adapters with one name cannot both come up"
             % (label, value))
        return ""
    taken.add(value)
    return value


def is_ip_literal(host):
    """True when host needs no DNS resolution to reach."""
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def covered_networks(values):
    """Networks the kernel already knows about, from the addresses in values.

    Assigning an address to an interface gives the kernel the route for its
    network. That is the only route a FreeBSD pig can install by itself, so it
    is what a route has to fall inside to be worth configuring. Entries that do
    not parse are skipped: pig reports those on its own.
    """
    networks = []
    for value in values:
        try:
            networks.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            continue
    return networks


def outside_covered(destination, covered):
    """True when no covered network contains destination."""
    try:
        network = ipaddress.ip_network(destination, strict=False)
    except ValueError:
        return False              # read_routes already warned about it
    for own in covered:
        try:
            if network.subnet_of(own):
                return False
        except TypeError:
            continue              # different address families
    return True


def warn_routes_pig_cannot_install(tunnels, global_address):
    """Name the routes this platform's pig will leave uninstalled.

    A tunnel always has a connected route for its own network, so only routes
    outside it are affected. Warning is the whole remedy: the operator adds
    those under System -> Routes, which core installs itself.
    """
    for spec in tunnels:
        covered = covered_networks(list(spec["tunnel_address"]) + list(global_address))
        for route in spec["routes"]:
            if not outside_covered(route["destination"], covered):
                continue
            if route["type"] == "bypass":
                warn("tunnel '%s': %s cannot be bypassed by pig on FreeBSD, so it "
                     "follows the route already in the kernel table, which may be "
                     "the tunnel itself; add a System -> Routes entry for it"
                     % (spec["name"], route["destination"]))
            else:
                warn("tunnel '%s': pig on FreeBSD does not install %s routes, so %s "
                     "needs a System -> Routes entry (see FREEBSD-STATUS.md)"
                     % (spec["name"], route["type"], route["destination"]))


def split_list(values):
    """Accept space, comma or newline separated lists coming from the UI."""
    items = []
    for value in values:
        for separator in (",", "\n"):
            value = value.replace(separator, " ")
        items.extend(item for item in value.split() if item != "")
    return items


def toml_string(value):
    return '"%s"' % value.replace('\\', '\\\\').replace('"', '\\"')


def toml_array(values):
    return "[%s]" % ", ".join(toml_string(item) for item in values)


def comment_block(comment):
    return ["# %s" % line.strip() for line in comment.splitlines() if line.strip()]


# --------------------------------------------------------------------------
# config extraction
# --------------------------------------------------------------------------

def read_pig_section(path):
    """Return the os-pig settings node, or an empty one."""
    root = ElementTree.parse(path).getroot()
    for candidate in SECTION_PATHS:
        node = root.find(candidate)
        if node is not None:
            return node
    return ElementTree.Element("pig")


def read_rows(pig, field):
    """Tunnel rows, tolerant of every shape the model may serialise to.

      <tunnel><item uuid="..">fields</item></tunnel>  ArrayField
      <tunnel><fields/></tunnel>                      one row per container
      <instance><fields/></instance>                  pre-MVC layout
    """
    rows = []
    for container in pig.findall(field):
        children = list(container)
        tagged = [child for child in children if child.tag in ROW_TAGS]
        if len(tagged) == len(children) and children:
            rows.append(container)          # the container carries the fields
        else:
            rows.extend(children)           # children are the rows
    return rows


def read_routes(row, name):
    """Routes of one tunnel: list fields first, nested <routes> second."""
    routes = []
    for tag, kind in (("tunnel_routes", "tunnel"), ("bypass_routes", "bypass")):
        for destination in split_list(texts(row, tag)):
            try:
                ipaddress.ip_network(destination, strict=False)
            except ValueError:
                warn("tunnel '%s': ignoring '%s' in %s, it is not a network"
                     % (name, destination, tag))
                continue
            routes.append({"destination": destination, "type": kind})

    container = row.find("routes")
    if container is None:
        return routes
    for route in container.findall("route"):
        destination = text(route, "destination")
        if destination == "":
            continue
        kind = text(route, "type", "tunnel")
        if kind not in VALID_ROUTE_TYPES:
            warn("route '%s' has unknown type '%s', using 'tunnel'" % (destination, kind))
            kind = "tunnel"
        entry = {"destination": destination, "type": kind}
        gateway = text(route, "gateway")
        interface = text(route, "interface")
        if kind == "static" and gateway != "":
            entry["gateway"] = gateway
        if kind == "static" and interface != "":
            entry["interface"] = interface
        if kind != "static" and (gateway != "" or interface != ""):
            warn("route '%s': gateway/interface are only used by static routes and were ignored"
                 % destination)
        routes.append(entry)
    return routes


def read_tunnels(pig):
    tunnels = []
    rows = read_rows(pig, TUNNEL_FIELD) + read_rows(pig, "instance")
    for row in rows:
        if text(row, "enabled", text(row, "enable", "1")) != "1":
            continue
        name = text(row, "name")
        direction = text(row, "direction", "connect")
        proto = text(row, "proto", DEFAULT_PROTO)

        if name == "":
            warn("skipping a tunnel without a name")
            continue
        if direction not in VALID_DIRECTIONS:
            warn("tunnel '%s': invalid direction '%s', using 'connect'" % (name, direction))
            direction = "connect"
        if proto not in VALID_PROTOS:
            warn("tunnel '%s': unsupported proto '%s', using '%s'. Air-gapped pig supports: %s"
                 % (name, proto, DEFAULT_PROTO, ", ".join(VALID_PROTOS)))
            proto = DEFAULT_PROTO

        spec = {
            "name": name,
            "direction": direction,
            "proto": proto,
            "description": text(row, "description"),
            "tunnel_address": split_list(texts(row, "tunnel_address")),
            "mtu": as_int(text(row, "mtu"), "tunnel '%s' mtu" % name, 576, 9000, None),
            # Validated in render(), where the names already claimed are known.
            "adapter_name": text(row, "adapter_name"),
            "routes": read_routes(row, name),
        }

        if direction == "listen":
            spec["listen_address"] = text(row, "listen_address", "::")
            spec["listen_port"] = as_int(text(row, "listen_port"),
                                         "tunnel '%s' listen_port" % name, 1, 65535, 0)
            spec["cert_file"] = text(row, "cert_file")
            spec["key_file"] = text(row, "key_file")
            spec["client_ca"] = text(row, "client_ca")
            if spec["listen_port"] == 0:
                warn("tunnel '%s': listen tunnel has no port, it will not be started" % name)
        else:
            spec["connect_address"] = text(row, "connect_address")
            spec["connect_port"] = as_int(text(row, "connect_port"),
                                          "tunnel '%s' connect_port" % name, 1, 65535, 0)
            spec["reconnect_interval"] = as_int(
                text(row, "reconnect_interval"),
                "tunnel '%s' reconnect_interval" % name, 0, 3600,
                DEFAULT_RECONNECT_INTERVAL)
            spec["ca_file"] = text(row, "ca_file")
            spec["client_cert"] = text(row, "client_cert")
            spec["client_key"] = text(row, "client_key")
            spec["insecure"] = text(row, "insecure", "0") == "1"

            if spec["connect_address"] == "":
                warn("tunnel '%s': connect tunnel has no peer address and will be skipped" % name)
                continue
            if not is_ip_literal(spec["connect_address"]):
                warn("tunnel '%s': peer address '%s' is a hostname. In an air-gapped network "
                     "there may be no DNS resolver; prefer an IP address."
                     % (name, spec["connect_address"]))
            if spec["connect_port"] == 0:
                warn("tunnel '%s': connect tunnel has no port and will be skipped" % name)
                continue
            if (spec["client_cert"] == "") != (spec["client_key"] == ""):
                warn("tunnel '%s': client certificate and client key must be set together, "
                     "both were ignored" % name)
                spec["client_cert"] = ""
                spec["client_key"] = ""

        for path_field in ("cert_file", "key_file", "client_ca",
                           "ca_file", "client_cert", "client_key"):
            value = spec.get(path_field, "")
            if value != "" and not os.path.isfile(value):
                warn("tunnel '%s': %s points to '%s' which does not exist"
                     % (name, path_field, value))

        tunnels.append(spec)
    return tunnels


# --------------------------------------------------------------------------
# TOML rendering
# --------------------------------------------------------------------------

def render(pig):
    """Return (toml_text, number of tunnels, enabled flag)."""
    enabled = text(pig, "enabled", text(pig, "enable", "0")) == "1"
    log_level = text(pig, "log_level", DEFAULT_LOG_LEVEL)
    if log_level not in VALID_LOG_LEVELS:
        warn("unknown log level '%s', using '%s'" % (log_level, DEFAULT_LOG_LEVEL))
        log_level = DEFAULT_LOG_LEVEL
    global_mtu = as_int(text(pig, "mtu"), "mtu", 576, 9000, DEFAULT_MTU)
    global_address = split_list(texts(pig, "tunnel_address"))
    global_name = text(pig, "adapter_name")

    tunnels = read_tunnels(pig)
    if not PIG_INSTALLS_ROUTES:
        warn_routes_pig_cannot_install(tunnels, global_address)

    lines = [
        "# Generated by the os-pig OPNsense plugin - do not edit by hand.",
        "#",
        "# This configuration is self contained: no ICE/STUN, no MQTT signalling,",
        "# no external authentication provider, no DNS lookup is required at",
        "# startup. Change it only from Services -> Packet Insertion Gear.",
        "",
        "[log]",
        "level = %s" % toml_string(log_level),
        "file = %s" % toml_string(LOG_FILE),
        "rotate_size = %s" % toml_string(LOG_ROTATE_SIZE),
        "",
    ]

    # The top-level adapter is the shared adapter used by connect tunnels.
    # Emitting it only when a connect tunnel exists keeps listen-only setups
    # from getting an unused adapter (a listen tunnel always carries its own).
    connect_tunnels = [spec for spec in tunnels if spec["direction"] == "connect"]

    # Names are handed out here rather than where they are read, so that the
    # order of claim is the order of the file: the shared adapter first, then
    # the tunnels. A name dropped for being unusable leaves that adapter on the
    # kernel default, which is what a build without the adapter_name option does
    # for every adapter, so the warning is the whole difference.
    claimed = set()
    if connect_tunnels:
        shared_name = device_name(global_name, "adapter_name", claimed)
    elif global_name != "":
        shared_name = ""
        warn("adapter_name '%s' was ignored: only connect tunnels share an adapter, "
             "and no enabled connect tunnel was found, so no adapter could carry it"
             % global_name)
    else:
        shared_name = ""

    for spec in tunnels:
        spec["adapter_name"] = device_name(spec["adapter_name"],
                                           "tunnel '%s' adapter_name" % spec["name"], claimed)
        if (spec["adapter_name"] and spec["direction"] == "connect"
                and not spec["tunnel_address"]):
            warn("tunnel '%s': the device name gives the tunnel an adapter of its own, and "
                 "with no tunnel address of its own that adapter takes a generated address "
                 "at every start instead of the default one; set a tunnel address to keep "
                 "the address predictable" % spec["name"])

    if connect_tunnels:
        lines.append("[adapter]")
        lines.append("adapter_type = %s" % toml_string("tun"))
        lines.append("")
        # Settings belong in adapter_config: pig's decoder reads only
        # adapter_type and adapter_config out of the adapter table and ignores
        # every other key there, so a tunnel_address written directly under
        # [adapter] is silently discarded and the adapter gets a generated
        # address instead of the one from the GUI.
        lines.append("[adapter.adapter_config]")
        if global_address:
            lines.append("tunnel_address = %s" % toml_array(global_address))
        lines.append("mtu = %d" % global_mtu)
        if shared_name:
            lines.append("adapter_name = %s" % toml_string(shared_name))
        lines.append("")

    for spec in tunnels:
        lines.append("[[tunnels]]")
        lines.append("name = %s" % toml_string(spec["name"]))
        lines.append("direction = %s" % toml_string(spec["direction"]))
        lines.append("proto = %s" % toml_string(spec["proto"]))
        if spec["direction"] == "connect":
            lines.append("reconnect_interval = %d" % spec["reconnect_interval"])
        if spec["description"]:
            lines.append("")
            lines.extend(comment_block(spec["description"]))
        lines.append("")

        if spec["direction"] == "listen":
            lines.append("[tunnels.listen]")
            lines.append("address = %s" % toml_string(spec["listen_address"]))
            lines.append("port = %d" % spec["listen_port"])
            lines.append("")
            # A listen tunnel must have its own adapter: the pool of addresses
            # handed out to connecting peers is taken from this subnet.
            lines.append("[tunnels.adapter]")
            lines.append("adapter_type = %s" % toml_string("tun"))
            lines.append("")
            lines.append("[tunnels.adapter.adapter_config]")
            if spec["tunnel_address"]:
                lines.append("tunnel_address = %s" % toml_array(spec["tunnel_address"]))
            lines.append("mtu = %d" % (spec["mtu"] or global_mtu))
            if spec["adapter_name"]:
                lines.append("adapter_name = %s" % toml_string(spec["adapter_name"]))
            lines.append("")
            if spec["cert_file"] and spec["key_file"]:
                lines.append("[tunnels.tls]")
                lines.append("cert_file = %s" % toml_string(spec["cert_file"]))
                lines.append("key_file = %s" % toml_string(spec["key_file"]))
                lines.append("")
            if spec["client_ca"]:
                # A CA here makes the hub require client certificates: mTLS.
                lines.append("[tunnels.trust.mtls]")
                lines.append("trust_pem = %s" % toml_string(spec["client_ca"]))
                lines.append("")
        else:
            lines.append("[tunnels.connect]")
            lines.append("address = %s" % toml_string(spec["connect_address"]))
            lines.append("port = %d" % spec["connect_port"])
            lines.append("")
            # An address, an MTU or a device name of its own means an adapter of
            # its own, which overrides the shared [adapter] above. A device name
            # is what makes the difference visible: the adapter is the tun device,
            # so naming it is what gives the tunnel an interface that survives a
            # restart and that OPNsense will list for a firewall rule.
            if spec["tunnel_address"] or spec["mtu"] or spec["adapter_name"]:
                lines.append("[tunnels.adapter]")
                lines.append("adapter_type = %s" % toml_string("tun"))
                lines.append("")
                lines.append("[tunnels.adapter.adapter_config]")
                if spec["tunnel_address"]:
                    lines.append("tunnel_address = %s" % toml_array(spec["tunnel_address"]))
                lines.append("mtu = %d" % (spec["mtu"] or global_mtu))
                if spec["adapter_name"]:
                    lines.append("adapter_name = %s" % toml_string(spec["adapter_name"]))
                lines.append("")
            if spec["insecure"]:
                lines.append("[tunnels.tls]")
                lines.append("insecure = true")
                lines.append("")

            trust = []
            if spec["ca_file"]:
                trust.append("trust_pem = %s" % toml_string(spec["ca_file"]))
            if spec["client_cert"] and spec["client_key"]:
                # Client certificates for a connecting tunnel belong to the
                # trust block, NOT to [tunnels.tls]: [tunnels.tls] describes
                # the certificate a *listening* tunnel presents.
                trust.append("cert_file = %s" % toml_string(spec["client_cert"]))
                trust.append("key_file = %s" % toml_string(spec["client_key"]))
            if trust:
                lines.append("[tunnels.trust.mtls]")
                lines.extend(trust)
                lines.append("")

        for route in spec["routes"]:
            lines.append("[[tunnels.routes]]")
            lines.append("destination = %s" % toml_string(route["destination"]))
            lines.append("type = %s" % toml_string(route["type"]))
            if "gateway" in route:
                lines.append("gateway = %s" % toml_string(route["gateway"]))
            if "interface" in route:
                lines.append("interface = %s" % toml_string(route["interface"]))
            lines.append("")

    return "\n".join(lines).rstrip("\n") + "\n", len(tunnels), enabled


def main():
    parser = argparse.ArgumentParser(description="Generate a pig config from OPNsense settings")
    parser.add_argument("-c", "--config", default=DEFAULT_CONFIG_DB,
                        help="OPNsense config database to read (default: %s)" % DEFAULT_CONFIG_DB)
    parser.add_argument("-o", "--output", default=DEFAULT_OUTPUT,
                        help="file to write (default: %s)" % DEFAULT_OUTPUT)
    parser.add_argument("-p", "--print", action="store_true",
                        help="write to stdout instead of a file")
    parser.add_argument("--check", action="store_true",
                        help="only validate the settings, write nothing")
    args = parser.parse_args()

    try:
        pig = read_pig_section(args.config)
    except OSError as exc:
        print("cannot read %s: %s" % (args.config, exc), file=sys.stderr)
        return 1
    except ElementTree.ParseError as exc:
        print("cannot parse %s: %s" % (args.config, exc), file=sys.stderr)
        return 1

    content, tunnels, enabled = render(pig)

    if tunnels == 0:
        warn("no enabled tunnel found under Services -> Packet Insertion Gear")
    if enabled and tunnels == 0:
        warn("pig is enabled but has no enabled tunnel")

    for message in warnings:
        print("WARNING: %s" % message, file=sys.stderr)

    if args.check:
        print("%d tunnel(s) parsed from %s" % (tunnels, args.config))
        return 0

    if args.print:
        sys.stdout.write(content)
        return 0

    directory = os.path.dirname(args.output)
    if directory and not os.path.isdir(directory):
        try:
            os.makedirs(directory, mode=0o750, exist_ok=True)
        except OSError as exc:
            print("cannot create %s: %s" % (directory, exc), file=sys.stderr)
            return 1

    # Write atomically: pig may be running against the previous file and must
    # never observe a half written configuration.
    temporary = args.output + ".tmp"
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(temporary, 0o640)
        os.replace(temporary, args.output)
    except OSError as exc:
        print("cannot write %s: %s" % (args.output, exc), file=sys.stderr)
        if os.path.exists(temporary):
            os.unlink(temporary)
        return 1

    print("wrote %s (%d tunnel)" % (args.output, tunnels))
    return 0


if __name__ == "__main__":
    sys.exit(main())
