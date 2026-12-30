"""Network interface discovery and raw-socket privilege checks."""

from __future__ import annotations

import glob
import os
import re
import socket
import subprocess
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .protocol import ETHER_TYPE, is_usable_mac, normalize_mac


@dataclass(frozen=True)
class InterfaceInfo:
    name: str
    mac: str
    ip: str = ""
    description: str = ""
    is_wifi: bool = False
    is_up: Optional[bool] = None
    ipv4s: Tuple[str, ...] = ()

    def ipv4_addresses(self) -> Tuple[str, ...]:
        if self.ipv4s:
            return self.ipv4s
        return (self.ip,) if self.ip else ()

    def as_dict(self) -> Dict[str, object]:
        return {
            "name": self.name,
            "mac": self.mac,
            "ip": self.ip,
            "ipv4s": list(self.ipv4_addresses()),
            "description": self.description,
            "is_wifi": self.is_wifi,
            "is_up": self.is_up,
        }


def _run_command(args: List[str]) -> str:
    try:
        completed = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return completed.stdout
    except Exception:
        return ""


def _parse_networksetup_hardware_ports() -> Dict[str, Tuple[str, str]]:
    """Map device name -> (hardware port, MAC) from networksetup."""
    output = _run_command(["networksetup", "-listallhardwareports"])
    ports: Dict[str, Tuple[str, str]] = {}
    current_port = ""
    current_device = ""
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("Hardware Port:"):
            current_port = stripped.split(":", 1)[1].strip()
            current_device = ""
        elif stripped.startswith("Device:"):
            current_device = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Ethernet Address:") and current_device:
            address = stripped.split(":", 1)[1].strip()
            ports[current_device] = (current_port, address)
    return ports


def _parse_ifconfig_macos() -> Dict[str, Dict[str, str]]:
    output = _run_command(["ifconfig", "-a"])
    entries: Dict[str, Dict[str, str]] = {}
    current: Optional[str] = None
    for line in output.splitlines():
        header = re.match(r"^([^\s:]+): flags=", line)
        if header:
            current = header.group(1)
            entries[current] = {"flags": line}
            continue
        if current is None:
            continue
        stripped = line.strip()
        if stripped.startswith("inet "):
            match = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", stripped)
            if match:
                entries[current].setdefault("ips", []).append(match.group(1))
                entries[current]["ip"] = entries[current]["ips"][0]
        elif stripped.startswith("ether "):
            entries[current]["mac"] = stripped.split()[1]
        elif stripped.startswith("status:"):
            entries[current]["status"] = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("media:"):
            entries[current]["media"] = stripped.split(":", 1)[1].strip()
    return entries


def interface_ipv4_addresses(name: str) -> Tuple[str, ...]:
    """Return the IPv4 addresses currently assigned to one interface.

    Used by the Gala sender while waiting for a flapping link or a DHCP lease,
    so it runs a single lightweight ``ifconfig <name>`` query instead of full
    interface enumeration.
    """
    if not name:
        return ()
    if sys.platform == "darwin":
        output = _run_command(["ifconfig", name])
        addresses: List[str] = []
        for line in output.splitlines():
            stripped = line.strip()
            if not stripped.startswith("inet "):
                continue
            match = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", stripped)
            if match:
                addresses.append(match.group(1))
        return tuple(addresses)
    if sys.platform.startswith("linux"):
        output = _run_command(["ip", "-4", "-o", "addr", "show", "dev", name])
        return tuple(re.findall(r"inet (\d+\.\d+\.\d+\.\d+)/", output))
    return ()


def _accepts_interface_name(name: str) -> bool:
    return name.startswith("en") or name.startswith("eth") or name.startswith("usb")


def collect_interfaces_macos() -> List[InterfaceInfo]:
    ifconfig = _parse_ifconfig_macos()
    hardware = _parse_networksetup_hardware_ports()
    names = sorted(set(ifconfig) | set(hardware))
    results: List[InterfaceInfo] = []
    for name in names:
        if not _accepts_interface_name(name):
            continue
        hw_port, hw_mac = hardware.get(name, ("", ""))
        details = ifconfig.get(name, {})
        mac_candidates = [hw_mac, details.get("mac", "")]
        mac = ""
        for candidate in mac_candidates:
            try:
                if candidate and is_usable_mac(candidate):
                    mac = normalize_mac(candidate)
                    break
            except ValueError:
                continue
        if not mac:
            continue
        description = hw_port or "Ethernet"
        is_wifi = "wi-fi" in description.lower() or "wifi" in description.lower()
        status = details.get("status", "").lower()
        is_up = None
        if status:
            is_up = status == "active"
        elif "flags=" in details.get("flags", ""):
            flags = details["flags"]
            is_up = "UP" in flags and "inactive" not in flags
        ips = details.get("ips", [])
        results.append(
            InterfaceInfo(
                name=name,
                mac=mac,
                ip=ips[0] if ips else "",
                description=description,
                is_wifi=is_wifi,
                is_up=is_up,
                ipv4s=tuple(ips),
            )
        )
    results.sort(key=lambda item: (item.name[:2], _natural_key(item.name)))
    return results


def _natural_key(value: str) -> Tuple[object, ...]:
    return tuple(
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", value)
    )


def _skip_linux_interface(name: str) -> bool:
    if name == "lo":
        return True
    prefixes = (
        "docker",
        "veth",
        "br-",
        "virbr",
        "tun",
        "tap",
        "wg",
        "tailscale",
        "zt",
        "dummy",
        "bond",
    )
    return name.startswith(prefixes)


def collect_interfaces_linux() -> List[InterfaceInfo]:
    sys_net = "/sys/class/net"
    if not os.path.isdir(sys_net):
        return []
    results: List[InterfaceInfo] = []
    for name in sorted(os.listdir(sys_net), key=_natural_key):
        if _skip_linux_interface(name):
            continue
        base = os.path.join(sys_net, name)
        try:
            with open(os.path.join(base, "type"), "r", encoding="ascii") as handle:
                if handle.read().strip() != "1":
                    continue
        except OSError:
            continue
        if os.path.isdir(os.path.join(base, "bridge")):
            continue
        try:
            with open(os.path.join(base, "address"), "r", encoding="ascii") as handle:
                mac = normalize_mac(handle.read().strip())
        except (OSError, ValueError):
            continue
        if not is_usable_mac(mac):
            continue
        is_wifi = os.path.isdir(os.path.join(base, "wireless"))
        is_up: Optional[bool] = None
        try:
            with open(os.path.join(base, "operstate"), "r", encoding="ascii") as handle:
                is_up = handle.read().strip() == "up"
        except OSError:
            pass
        ip = ""
        try:
            ip = socket.gethostbyname(name)
        except OSError:
            pass
        results.append(
            InterfaceInfo(
                name=name,
                mac=mac,
                ip=ip,
                description="Wi-Fi" if is_wifi else "Ethernet",
                is_wifi=is_wifi,
                is_up=is_up,
            )
        )
    return results


def _collect_interfaces_scapy() -> List[InterfaceInfo]:
    try:
        from scapy.all import get_if_addr, get_if_hwaddr, get_if_list
    except Exception:
        return []
    results: List[InterfaceInfo] = []
    for name in sorted(get_if_list(), key=_natural_key):
        if not _accepts_interface_name(name):
            continue
        try:
            mac = normalize_mac(get_if_hwaddr(name))
        except Exception:
            continue
        if not is_usable_mac(mac):
            continue
        try:
            ip = get_if_addr(name)
        except Exception:
            ip = ""
        if ip == "0.0.0.0":
            ip = ""
        results.append(InterfaceInfo(name=name, mac=mac, ip=ip))
    return results


def collect_interfaces() -> List[InterfaceInfo]:
    if sys.platform == "darwin":
        interfaces = collect_interfaces_macos()
        if interfaces:
            return interfaces
    elif sys.platform.startswith("linux"):
        interfaces = collect_interfaces_linux()
        if interfaces:
            return interfaces
    return _collect_interfaces_scapy()


def resolve_interface(value: str) -> InterfaceInfo:
    interfaces = collect_interfaces()
    for interface in interfaces:
        if interface.name == value:
            return interface
    available = ", ".join(interface.name for interface in interfaces) or "(none)"
    raise ValueError(
        f"Interface {value!r} not found with a usable Ethernet MAC. "
        f"Available: {available}"
    )


def has_raw_access() -> bool:
    """Check whether this process can open a raw packet capture descriptor."""
    if os.name == "nt":
        return True
    if sys.platform == "darwin":
        if os.geteuid() == 0:
            return True
        for path in sorted(glob.glob("/dev/bpf*")):
            try:
                fd = os.open(path, os.O_RDWR)
            except OSError:
                continue
            os.close(fd)
            return True
        return False
    if sys.platform.startswith("linux"):
        try:
            raw = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(ETHER_TYPE))
        except OSError:
            return False
        raw.close()
        return True
    return os.geteuid() == 0


def raw_access_help() -> str:
    if sys.platform == "darwin":
        return (
            "Raw Ethernet access on macOS needs root or BPF permissions. "
            "Run with sudo, or install Wireshark's ChmodBPF and add your user "
            "to the access_bpf group, then log in again."
        )
    if sys.platform.startswith("linux"):
        return (
            "Raw Ethernet access needs root or CAP_NET_RAW. "
            "Run with sudo or grant the capability to python."
        )
    return "Administrator privileges are required for raw Ethernet access."
