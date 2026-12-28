"""Wire format and status semantics for the ONU multicast upgrade protocol.

All packets are raw Ethernet II frames with EtherType 0x88be. Integers are
big-endian. This module is independent of Scapy so it can be unit-tested.
"""

from __future__ import annotations

import binascii
import struct
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Tuple

ETHER_TYPE = 0x88BE
MULTICAST_MAC = "03:00:88:be:00:00"
PROTOCOL_VERSION = 0x01

PACKET_GET_STATUS = 0x01
PACKET_STATUS = 0x02
PACKET_CHECK = 0x03
PACKET_UPGRADE = 0x04
PACKET_RESTORE = 0x10
PACKET_RESTORE_UPGRADE = 0x14

CHUNK_SIZE = 1024
DEFAULT_BATCH_SIZE = 20
STATUS_FRAME_SIZE = 79

# protocol_version, packet_type, session_id, device_mac, sn[64],
# onu_status, received_blocks
STATUS_STRUCT = struct.Struct(">BBH6s64sBI")

# protocol_version, packet_type, file_crc, file_size, total_chunks, offset,
# chunk_num, chunk_size, chunk_crc
UPGRADE_HEADER_STRUCT = struct.Struct(">BBIIIIIHI")

assert STATUS_STRUCT.size == STATUS_FRAME_SIZE
assert UPGRADE_HEADER_STRUCT.size == 28


class DeviceStatus(str, Enum):
    NOT_UPGRADED = "not_upgraded"
    STATUS_TRANSMITTING = "transmitting"
    STATUS_TRANSMITTING_DONE = "transmitting_done"
    STATUS_TRANSMITTING_FAILED = "transmitting_failed"
    UPGRADING = "upgrading"
    UPGRADE_SUCCESS = "upgrade_success"
    UPGRADE_FAILED = "upgrade_failed"
    CHECK_FAILED = "check_failed"
    UPGRADE_TIMEOUT = "upgrade_timeout"
    RESTORING_FACTORY = "restoring_factory"
    RESTORE_FACTORY_SUCCESS = "restore_factory_success"
    RESTORE_FACTORY_FAILED = "restore_factory_failed"


STATUS_LABELS = {
    DeviceStatus.NOT_UPGRADED: "Not upgraded",
    DeviceStatus.STATUS_TRANSMITTING: "Transmitting",
    DeviceStatus.STATUS_TRANSMITTING_DONE: "Transmission done",
    DeviceStatus.STATUS_TRANSMITTING_FAILED: "Transmission failed",
    DeviceStatus.UPGRADING: "Upgrading",
    DeviceStatus.UPGRADE_SUCCESS: "Upgrade success",
    DeviceStatus.UPGRADE_FAILED: "Upgrade failed",
    DeviceStatus.CHECK_FAILED: "Check failed",
    DeviceStatus.UPGRADE_TIMEOUT: "Upgrade timeout",
    DeviceStatus.RESTORING_FACTORY: "Restoring factory",
    DeviceStatus.RESTORE_FACTORY_SUCCESS: "Restore factory success",
    DeviceStatus.RESTORE_FACTORY_FAILED: "Restore factory failed",
}

SUCCESS_STATUSES = frozenset(
    {DeviceStatus.UPGRADE_SUCCESS, DeviceStatus.RESTORE_FACTORY_SUCCESS}
)
FAILURE_STATUSES = frozenset(
    {
        DeviceStatus.STATUS_TRANSMITTING_FAILED,
        DeviceStatus.UPGRADE_FAILED,
        DeviceStatus.CHECK_FAILED,
        DeviceStatus.UPGRADE_TIMEOUT,
        DeviceStatus.RESTORE_FACTORY_FAILED,
    }
)
ACTIVE_ONU_STATUSES = frozenset({1, 3, 6, 8})


@dataclass(frozen=True)
class StatusFrame:
    protocol_version: int
    packet_type: int
    session_id: int
    device_mac: str
    sn: str
    onu_status: int
    received_blocks: int


def mac_bytes_to_str(raw: bytes) -> str:
    if len(raw) != 6:
        raise ValueError("MAC address must be 6 bytes")
    return ":".join(f"{byte:02x}" for byte in raw)


def normalize_mac(value: str) -> str:
    """Return a lowercase colon-separated MAC, or raise ValueError."""
    cleaned = value.strip().replace("-", ":")
    parts = cleaned.split(":")
    if len(parts) != 6:
        raise ValueError(f"Invalid MAC address: {value!r}")
    try:
        numbers = [int(part, 16) for part in parts]
    except ValueError as exc:
        raise ValueError(f"Invalid MAC address: {value!r}") from exc
    if any(not 0 <= number <= 0xFF for number in numbers):
        raise ValueError(f"Invalid MAC address: {value!r}")
    return ":".join(f"{number:02x}" for number in numbers)


def is_usable_mac(value: str) -> bool:
    try:
        mac = normalize_mac(value)
    except ValueError:
        return False
    if mac in {"00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff", "02:00:00:00:00:00"}:
        return False
    first_octet = int(mac[:2], 16)
    return (first_octet & 0x01) == 0


def next_session_id(now: float, session_count: int) -> Tuple[int, int]:
    """Reproduce the tool's session id scheme: timestamp byte + counter."""
    cur_timestamp = (int(now) & 0xFF) << 8
    session_count = (session_count + 1) & 0xFF
    return cur_timestamp | session_count, session_count


def build_query_payload(session_id: int) -> bytes:
    return bytes((PROTOCOL_VERSION, PACKET_GET_STATUS)) + struct.pack(
        ">H", session_id & 0xFFFF
    )


def build_check_payload(session_id: int) -> bytes:
    return bytes((PROTOCOL_VERSION, PACKET_CHECK)) + struct.pack(
        ">H", session_id & 0xFFFF
    )


def build_restore_payload() -> bytes:
    return bytes((PROTOCOL_VERSION, PACKET_RESTORE))


def parse_status_frame(data: bytes) -> StatusFrame:
    if len(data) < STATUS_FRAME_SIZE:
        raise ValueError(
            f"Status frame too short: {len(data)} < {STATUS_FRAME_SIZE}"
        )
    (
        protocol_version,
        packet_type,
        session_id,
        mac_raw,
        sn_raw,
        onu_status,
        received_blocks,
    ) = STATUS_STRUCT.unpack_from(data, 0)
    if packet_type != PACKET_STATUS:
        raise ValueError(f"Not a status frame: packet_type=0x{packet_type:02x}")
    sn = sn_raw.decode("utf-8", errors="ignore").strip("\x00")
    return StatusFrame(
        protocol_version=protocol_version,
        packet_type=packet_type,
        session_id=session_id,
        device_mac=mac_bytes_to_str(mac_raw),
        sn=sn,
        onu_status=onu_status,
        received_blocks=received_blocks,
    )


def build_upgrade_payload(
    packet_type: int,
    file_crc: int,
    file_size: int,
    total_chunks: int,
    offset: int,
    chunk_num: int,
    chunk: bytes,
    chunk_crc: Optional[int] = None,
) -> bytes:
    if packet_type not in (PACKET_UPGRADE, PACKET_RESTORE_UPGRADE):
        raise ValueError(f"Unsupported upgrade packet type: 0x{packet_type:02x}")
    if chunk_crc is None:
        chunk_crc = binascii.crc32(chunk) & 0xFFFFFFFF
    header = UPGRADE_HEADER_STRUCT.pack(
        PROTOCOL_VERSION,
        packet_type,
        file_crc & 0xFFFFFFFF,
        file_size & 0xFFFFFFFF,
        total_chunks & 0xFFFFFFFF,
        offset & 0xFFFFFFFF,
        chunk_num & 0xFFFFFFFF,
        len(chunk) & 0xFFFF,
        chunk_crc & 0xFFFFFFFF,
    )
    return header + chunk


def status_from_onu(onu_status: int, upgrade_flag: bool) -> DeviceStatus:
    if onu_status == 8:
        return DeviceStatus.STATUS_TRANSMITTING_DONE
    if onu_status == 7:
        return DeviceStatus.CHECK_FAILED
    if onu_status == 6:
        return DeviceStatus.RESTORING_FACTORY
    if onu_status == 5:
        return (
            DeviceStatus.UPGRADE_SUCCESS
            if upgrade_flag
            else DeviceStatus.RESTORE_FACTORY_SUCCESS
        )
    if onu_status == 4:
        return (
            DeviceStatus.UPGRADE_FAILED
            if upgrade_flag
            else DeviceStatus.RESTORE_FACTORY_FAILED
        )
    if onu_status == 3:
        return (
            DeviceStatus.UPGRADING
            if upgrade_flag
            else DeviceStatus.RESTORING_FACTORY
        )
    if onu_status == 2:
        return DeviceStatus.STATUS_TRANSMITTING_FAILED
    if onu_status == 1:
        return DeviceStatus.STATUS_TRANSMITTING
    return DeviceStatus.NOT_UPGRADED


def status_label(status: DeviceStatus) -> str:
    return STATUS_LABELS.get(status, status.value)
