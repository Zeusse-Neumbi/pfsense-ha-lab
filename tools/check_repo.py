#!/usr/bin/env python3
"""Offline repository sanity checks (stdlib only, no downloads).

- KVM domain XML templates are well-formed and match the contract in
  infra/kvm/README.en.md: domain name fw1/fw2, exactly 3 bridge NICs in
  order (br-cloud, br-lan, br-sync) with expected unique MACs on PCI
  bus 0 slots 4/5/6, one virtio disk on bus 0 slot 7, and a serial device.
  PCI addresses and MACs must be unique within a domain.
- Experiments E01..E08 exist with both language files.
- Required top-level paths exist.
"""
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAILURES: list[str] = []

BRIDGES = ("br-cloud", "br-lan", "br-sync")  # WAN, LAN, SYNC (contractual order)
NIC_SLOTS = ("4", "5", "6")


@dataclass(frozen=True)
class DomainExpectation:
    name: str
    macs: tuple[str, str, str]
    bridges: tuple[str, str, str] = BRIDGES
    nic_slots: tuple[str, str, str] = NIC_SLOTS
    disk_slot: str = "7"
    disk_bus: str = "0"


DOMAIN_EXPECTATIONS: dict[str, DomainExpectation] = {
    "domain-fw1.xml": DomainExpectation(
        "fw1", ("52:54:00:20:01:01", "52:54:00:20:01:02", "52:54:00:20:01:03")
    ),
    "domain-fw2.xml": DomainExpectation(
        "fw2", ("52:54:00:20:02:01", "52:54:00:20:02:02", "52:54:00:20:02:03")
    ),
}
EXPECTATIONS = DOMAIN_EXPECTATIONS
Expectation = DomainExpectation


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]  # tolerate a default XML namespace


def _children(el: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in el if _local(child.tag) == name]


def _child(el: ET.Element, name: str) -> ET.Element | None:
    found = _children(el, name)
    return found[0] if found else None


def _pci(el: ET.Element) -> tuple[str | None, ...] | None:
    address = _child(el, "address")
    if address is None or address.get("type") != "pci":
        return None
    return tuple(address.get(key) for key in ("domain", "bus", "slot", "function"))


def require(path: Path, label: str) -> None:
    if not path.exists():
        FAILURES.append(f"missing {label}: {path.relative_to(ROOT)}")


def validate_domain_xml(
    path: Path, expectation: DomainExpectation | None = None
) -> list[str]:
    """Structural errors for one domain XML template ([] = valid)."""
    label = path.name
    if expectation is None:
        expectation = DOMAIN_EXPECTATIONS.get(path.name)
    if expectation is None:
        return [f"{label}: no structural expectation for this template"]
    errors: list[str] = []

    def err(message: str) -> None:
        errors.append(f"{label}: {message}")

    try:
        root_el = ET.parse(path).getroot()
    except ET.ParseError as exc:
        return [f"{label}: malformed XML: {exc}"]
    except OSError as exc:
        return [f"{label}: cannot read XML: {exc}"]
    if _local(root_el.tag) != "domain" or root_el.get("type") != "kvm":
        err(f"root must be <domain type='kvm'>, got <{_local(root_el.tag)}>")
    name_el = _child(root_el, "name")
    actual = (name_el.text or "").strip() if name_el is not None else ""
    if actual != expectation.name:
        err(f"domain name must be {expectation.name!r}, got {actual!r}")
    devices = _child(root_el, "devices")
    if devices is None:
        return errors + [f"{label}: missing <devices> element"]

    interfaces = _children(devices, "interface")
    if len(interfaces) != 3:
        err(f"must have exactly 3 interfaces, got {len(interfaces)}")
    macs: list[str] = []
    pci_addrs: list[tuple[str | None, ...]] = []
    for pos, (iface, bridge_exp, mac_exp, slot_exp) in enumerate(
        zip(interfaces, expectation.bridges, expectation.macs, expectation.nic_slots), 1
    ):
        mac_el = _child(iface, "mac")
        mac = (mac_el.get("address") or "").lower() if mac_el is not None else ""
        macs.append(mac)
        pci = _pci(iface)
        if pci is not None:
            pci_addrs.append(pci)
        if iface.get("type") != "bridge":
            err(f"interface {pos} must be type 'bridge', got {iface.get('type')!r}")
        source = _child(iface, "source")
        bridge = source.get("bridge") if source is not None else None
        if bridge != bridge_exp:
            err(f"interface {pos} bridge must be {bridge_exp!r} "
                f"(order br-cloud, br-lan, br-sync), got {bridge!r}")
        if mac != mac_exp:
            err(f"interface {pos} MAC must be {mac_exp}, got {mac!r}")
        if pci is None or pci[1] != "0" or pci[2] != slot_exp:
            err(f"interface {pos} PCI must be bus 0 slot {slot_exp}, got {pci!r}")

    disks = [
        d for d in _children(devices, "disk")
        if d.get("device") == "disk"
        and (t := _child(d, "target")) is not None and t.get("bus") == "virtio"
    ]
    if len(disks) != 1:
        err(f"must have exactly 1 virtio disk (device='disk'), got {len(disks)}")
    else:
        pci = _pci(disks[0])
        if pci is not None:
            pci_addrs.append(pci)
        if pci is None or pci[1] != expectation.disk_bus or pci[2] != expectation.disk_slot:
            err(f"virtio disk PCI must be bus {expectation.disk_bus} "
                f"slot {expectation.disk_slot}, got {pci!r}")
    if len(macs) != len(set(macs)):
        err(f"MAC addresses must be unique, got {macs}")
    if len(pci_addrs) != len(set(pci_addrs)):
        err(f"PCI addresses must be unique, got {pci_addrs}")
    if _child(devices, "serial") is None:
        err("must have a <serial> device present")
    return errors


def check_root(root: Path) -> list[str]:
    """All structural errors for a repository root (pure)."""
    failures: list[str] = []
    for filename in DOMAIN_EXPECTATIONS:
        path = root / "infra" / "kvm" / filename
        if not path.exists():
            failures.append(f"missing domain template: infra/kvm/{filename}")
        else:
            failures.extend(validate_domain_xml(path))
    for i in range(1, 9):
        exp = root / "experiments" / f"E{i:02d}"
        for lang in ("README.en.md", "README.fr.md"):
            if not (exp / lang).exists():
                failures.append(f"missing E{i:02d} protocol: experiments/E{i:02d}/{lang}")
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
        for failure in FAILURES:
            print(f"  - {failure}")
        return 1
    print("check-repo: OK (XML templates structurally valid; E01-E08 present in EN+FR)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
