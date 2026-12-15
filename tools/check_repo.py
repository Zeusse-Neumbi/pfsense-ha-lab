#!/usr/bin/env python3
"""Offline repository sanity checks (stdlib only, no downloads).

- KVM domain XML templates are well-formed and structurally match the
  contract: domain name fw1/fw2, exactly 3 bridge interfaces in order
  (br-cloud, br-lan, br-sync) with the expected MACs, NIC PCI slots
  4/5/6, a virtio disk on PCI bus 0 slot 7, and a serial device.
- Experiments E01..E08 exist with both language files.
- Required top-level paths exist.
"""
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAILURES: list[str] = []


@dataclass(frozen=True)
class DomainExpectation:
    name: str
    macs: tuple[str, str, str]
    bridges: tuple[str, str, str] = ("br-cloud", "br-lan", "br-sync")
    nic_slots: tuple[str, str, str] = ("4", "5", "6")
    disk_slot: str = "7"
    disk_bus: str = "0"


DOMAIN_EXPECTATIONS: dict[str, DomainExpectation] = {
    "domain-fw1.xml": DomainExpectation(
        name="fw1",
        macs=("52:54:00:20:01:01", "52:54:00:20:01:02", "52:54:00:20:01:03"),
    ),
    "domain-fw2.xml": DomainExpectation(
        name="fw2",
        macs=("52:54:00:20:02:01", "52:54:00:20:02:02", "52:54:00:20:02:03"),
    ),
}


def require(path: Path, label: str) -> None:
    if not path.exists():
        FAILURES.append(f"missing {label}: {path.relative_to(ROOT)}")


def validate_domain_xml(path: Path, expectation: DomainExpectation) -> list[str]:
    """Structural errors for one domain XML template ([] = valid)."""
    label = path.name
    errors: list[str] = []

    def err(message: str) -> None:
        errors.append(f"{label}: {message}")

    try:
        tree = ET.parse(path)
    except ET.ParseError as e:
        return [f"{label}: malformed XML: {e}"]
    except OSError as e:
        return [f"{label}: cannot read XML: {e}"]
    root_el = tree.getroot()
    devices = root_el.find("devices")
    if devices is None:
        return [f"{label}: missing <devices> element"]

    name_el = root_el.find("name")
    actual_name = (name_el.text or "").strip() if name_el is not None else ""
    if actual_name != expectation.name:
        err(f"domain name must be {expectation.name!r}, got {actual_name!r}")

    interfaces = devices.findall("interface")
    if len(interfaces) != 3:
        err(f"must have exactly 3 interfaces, got {len(interfaces)}")
    for index, iface in enumerate(interfaces):
        position = index + 1
        if index >= len(expectation.bridges):
            break
        expected_bridge = expectation.bridges[index]
        expected_mac = expectation.macs[index]
        expected_slot = expectation.nic_slots[index]
        if iface.get("type") != "bridge":
            err(
                f"interface {position} must be type 'bridge', "
                f"got {iface.get('type')!r}"
            )
        source = iface.find("source")
        bridge = source.get("bridge") if source is not None else None
        if bridge != expected_bridge:
            err(
                f"interface {position} bridge must be {expected_bridge!r} "
                f"(order br-cloud, br-lan, br-sync), got {bridge!r}"
            )
        mac_el = iface.find("mac")
        mac = (mac_el.get("address") or "").lower() if mac_el is not None else ""
        if mac != expected_mac.lower():
            err(
                f"interface {position} MAC must be {expected_mac}, got {mac!r}"
            )
        address = iface.find("address")
        slot = address.get("slot") if address is not None else None
        bus = address.get("bus") if address is not None else None
        if slot != expected_slot or bus != "0":
            err(
                f"interface {position} PCI address must be bus 0 slot "
                f"{expected_slot} (NIC slots 4/5/6), got bus={bus!r} slot={slot!r}"
            )

    virtio_disks = []
    for disk in devices.findall("disk"):
        if disk.get("device") != "disk":
            continue
        target = disk.find("target")
        if target is not None and target.get("bus") == "virtio":
            virtio_disks.append(disk)
    if len(virtio_disks) != 1:
        err(f"must have exactly 1 virtio disk (device='disk'), got {len(virtio_disks)}")
    else:
        disk = virtio_disks[0]
        address = disk.find("address")
        slot = address.get("slot") if address is not None else None
        bus = address.get("bus") if address is not None else None
        if slot != expectation.disk_slot or bus != expectation.disk_bus:
            err(
                "virtio disk PCI address must be bus 0 slot 7, "
                f"got bus={bus!r} slot={slot!r}"
            )

    if devices.find("serial") is None:
        err("must have a <serial> device present")

    return errors


def check_root(root: Path) -> list[str]:
    """All structural errors for a repository root (pure)."""
    failures: list[str] = []
    for filename, expectation in DOMAIN_EXPECTATIONS.items():
        p = root / "infra" / "kvm" / filename
        if not p.exists():
            failures.append(f"missing domain template: infra/kvm/{filename}")
            continue
        failures.extend(validate_domain_xml(p, expectation))

    for i in range(1, 9):
        exp = root / "experiments" / f"E{i:02d}"
        for lang in ("README.en.md", "README.fr.md"):
            if not (exp / lang).exists():
                failures.append(
                    f"missing E{i:02d} protocol: experiments/E{i:02d}/{lang}"
                )

    for rel in ("docs/en", "docs/fr", "infra/kvm", "infra/docker", "infra/ansible",
                "harness", "results/raw", "report", "tools"):
        if not (root / rel).exists():
            failures.append(f"missing directory: {rel}")
    return failures


def main() -> int:
    FAILURES.clear()
    FAILURES.extend(check_root(ROOT))
    if FAILURES:
        print("check-repo: FAILED")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("check-repo: OK (XML templates parse; E01-E08 present in EN+FR)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
