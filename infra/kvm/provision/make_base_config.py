#!/usr/bin/python3
"""Generate per-node pfSense base configs from an exported FW1 config.

Reconstructed from the Dec 15 helper that lived in /tmp and was lost on
reboot. It takes one exported (fresh-install) FW1 ``config.xml`` and
derives the FW1/FW2 base configs recorded in ``docs/en/03-build-log.md``:

- hostname ``fw1``/``fw2``, domain ``lab.local``
- WAN 10.10.10.11/12 (/24, gateway 10.10.10.1 = cloud-shim), blockpriv,
  blockbogons and dhcphostname removed from WAN
- LAN 10.10.20.252/253 (/24)
- OPT1 (= SYNC) enabled, descr ``SYNC``, 172.16.20.1/2 (/30)
- DNS 1.1.1.1 and 8.8.8.8, default gateway ``WAN_GW`` (10.10.10.1)
- SSH enabled (empty ``<enable/>`` element, as pfSense represents it)

Outputs go to a directory *outside* the repository (default
``~/.local/share/pfsense-ha-lab/configs/``) with mode 0600: a pfSense
config contains password hashes and other secrets and must never be
committed. Refusing to write inside the repo enforces that. Only the
output paths and SHA-256 hashes are printed.

Examples:
    /usr/bin/python3 make_base_config.py ~/.local/share/pfsense-ha-lab/configs/fw1-config.xml
    /usr/bin/python3 make_base_config.py --source fw1-config.xml --node fw2 \
        --output-dir ~/.local/share/pfsense-ha-lab/configs
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
STATE_DIR = Path(
    os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
) / "pfsense-ha-lab"

# Lab address plan (docs/en/02-address-plan.md); interface order is fixed.
NODES = {
    "fw1": {
        "hostname": "fw1",
        "wan": "10.10.10.11",
        "lan": "10.10.20.252",
        "sync": "172.16.20.1",
    },
    "fw2": {
        "hostname": "fw2",
        "wan": "10.10.10.12",
        "lan": "10.10.20.253",
        "sync": "172.16.20.2",
    },
}
GATEWAY_NAME = "WAN_GW"


def set_text(parent: ET.Element, tag: str, value: str | None) -> ET.Element:
    """Set ``parent/tag`` text, creating the element if needed."""
    element = parent.find(tag)
    if element is None:
        element = ET.SubElement(parent, tag)
    element.text = value
    return element


def is_inside(path: Path, directory: Path) -> bool:
    """Return True when the resolved ``path`` is under ``directory``."""
    try:
        path.resolve().relative_to(directory.resolve())
    except ValueError:
        return False
    return True


def require_child(
    parent: ET.Element, tag: str, path_label: str
) -> ET.Element:
    """Return a required child element or raise ValueError."""
    element = parent.find(tag)
    if element is None:
        raise ValueError(f"source config is missing <{path_label}>")
    return element


def make_node_config(
    source: Path,
    node: str,
    *,
    domain: str,
    dns_servers: list[str],
    gateway: str,
) -> ET.ElementTree:
    """Build one node's config tree from the exported source config."""
    params = NODES[node]
    tree = ET.parse(source)
    root = tree.getroot()

    system = require_child(root, "system", "system")
    set_text(system, "hostname", params["hostname"])
    set_text(system, "domain", domain)
    for element in system.findall("dnsserver"):
        system.remove(element)
    for dns in dns_servers:
        element = ET.SubElement(system, "dnsserver")
        element.text = dns
    set_text(system, "defaultgw4", GATEWAY_NAME)
    ssh = system.find("ssh")
    if ssh is None:
        ssh = ET.SubElement(system, "ssh")
    # pfSense represents an enabled SSH service as an empty <enable/>.
    set_text(ssh, "enable", None)

    interfaces = require_child(root, "interfaces", "interfaces")
    wan = require_child(interfaces, "wan", "interfaces/wan")
    set_text(wan, "ipaddr", params["wan"])
    set_text(wan, "subnet", "24")
    set_text(wan, "gateway", GATEWAY_NAME)
    for tag in ("blockpriv", "blockbogons", "dhcphostname"):
        element = wan.find(tag)
        if element is not None:
            wan.remove(element)

    lan = require_child(interfaces, "lan", "interfaces/lan")
    set_text(lan, "ipaddr", params["lan"])
    set_text(lan, "subnet", "24")

    opt1 = require_child(interfaces, "opt1", "interfaces/opt1")
    set_text(opt1, "enable", None)
    set_text(opt1, "descr", "SYNC")
    set_text(opt1, "ipaddr", params["sync"])
    set_text(opt1, "subnet", "30")

    gateways = root.find("gateways")
    if gateways is None:
        gateways = ET.SubElement(root, "gateways")
    # Drop a stale copy so re-running on a derived config stays idempotent.
    for item in gateways.findall("gateway_item"):
        if item.findtext("name") == GATEWAY_NAME:
            gateways.remove(item)
    set_text(gateways, "default4", GATEWAY_NAME)
    item = ET.SubElement(gateways, "gateway_item")
    for tag, value in [
        ("interface", "wan"),
        ("gateway", gateway),
        ("name", GATEWAY_NAME),
        ("weight", "1"),
        ("ipprotocol", "inet"),
        ("monitor", gateway),
        ("descr", "Cloud gateway (host shim)"),
        ("monitor_disable", ""),
    ]:
        element = ET.SubElement(item, tag)
        element.text = value or None
    return tree


def ensure_private_parent(path: Path) -> Path:
    """Create ``path.parent`` (and missing ancestors) with mode 0700.

    The parent is resolved first, so ``..`` components (or symlinks)
    cannot make a pre-existing directory look missing and get it
    chmodded: only directories that are genuinely created here are
    chmodded, and only ancestors at/above the resolved parent.
    Returns the resolved destination path; callers must write to
    that returned path, not the original, so a path such as
    ``missing/../configs/file`` (with ``missing`` absent) writes
    into the directory actually created instead of raising
    ``FileNotFoundError`` on the un-normalized path.
    """
    parent = path.parent.resolve()
    missing = []
    cursor = parent
    while not cursor.exists():
        missing.append(cursor)
        if cursor.parent == cursor:
            break
        cursor = cursor.parent
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    for directory in missing:
        directory.chmod(0o700)
    return parent / path.name


def write_private(path: Path, data: bytes) -> None:
    """Write ``data`` mode 0600 from creation (``fchmod`` before writing)."""
    resolved = ensure_private_parent(path)
    fd = os.open(resolved, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            if written == 0:
                raise OSError(f"short write to {resolved}")
            view = view[written:]
    finally:
        os.close(fd)


def write_config(tree: ET.ElementTree, output: Path) -> str:
    """Write a config tree with mode 0600; return its SHA-256 hex digest.

    Serializes in memory first, so the file is created 0600 and written
    via :func:`write_private` with no permissive window (the previous
    code wrote with the umask default and only chmodded afterwards).
    """
    buffer = io.BytesIO()
    tree.write(buffer, xml_declaration=True, encoding="UTF-8")
    data = buffer.getvalue()
    write_private(output, data)
    return hashlib.sha256(data).hexdigest()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Derive per-node pfSense base configs (fw1/fw2) from an "
            "exported fresh-install FW1 config.xml."
        ),
        epilog=(
            "config.xml contains secrets: outputs default to "
            "~/.local/share/pfsense-ha-lab/configs/ and writing inside "
            "the repository is refused. Export the source config with "
            "pfdownload.py."
        ),
    )
    parser.add_argument(
        "source",
        type=Path,
        nargs="?",
        default=None,
        help="exported FW1 config.xml to derive from (or use --source)",
    )
    parser.add_argument(
        "--source",
        dest="source_option",
        type=Path,
        default=None,
        help="exported FW1 config.xml (alternative to the positional)",
    )
    parser.add_argument(
        "--node",
        choices=("fw1", "fw2", "both"),
        default="both",
        help="node(s) to generate (default: both)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=STATE_DIR / "configs",
        help=(
            "directory for <node>-base.xml outputs, outside the repo "
            "(default: %(default)s)"
        ),
    )
    parser.add_argument(
        "--domain",
        default="lab.local",
        help="pfSense system domain (default: %(default)s)",
    )
    parser.add_argument(
        "--dns",
        action="append",
        dest="dns_servers",
        default=None,
        metavar="IP",
        help=(
            "DNS server to set; repeatable "
            "(default: 1.1.1.1 then 8.8.8.8)"
        ),
    )
    parser.add_argument(
        "--gateway",
        default="10.10.10.1",
        help="WAN gateway / cloud-shim address (default: %(default)s)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.source is not None and args.source_option is not None:
        parser.error("give the source config positionally or with --source, not both")
    source = args.source_option or args.source
    if source is None:
        parser.error("a source config path is required (positional or --source)")
    if not source.is_file():
        parser.error(f"source config not found: {source}")
    if is_inside(args.output_dir, REPO_ROOT):
        parser.error(
            "--output-dir is inside the repository; pfSense configs "
            "contain secrets and must be kept outside it "
            f"(e.g. {STATE_DIR / 'configs'})"
        )

    nodes = ("fw1", "fw2") if args.node == "both" else (args.node,)
    dns_servers = args.dns_servers or ["1.1.1.1", "8.8.8.8"]

    for node in nodes:
        try:
            tree = make_node_config(
                source,
                node,
                domain=args.domain,
                dns_servers=dns_servers,
                gateway=args.gateway,
            )
        except (ET.ParseError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        output = args.output_dir / f"{node}-base.xml"
        digest = write_config(tree, output)
        print(f"wrote {output} sha256={digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
