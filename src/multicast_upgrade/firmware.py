"""Firmware loading, metadata extraction and chunk iteration."""

from __future__ import annotations

import binascii
import hashlib
import os
import tarfile
from dataclasses import dataclass
from typing import Iterator, Optional, Tuple

from .protocol import (
    CHUNK_SIZE,
    PACKET_RESTORE,
    PACKET_RESTORE_UPGRADE,
    PACKET_UPGRADE,
    build_upgrade_payload,
)

PRESET_SIZE_LIMIT = 30720
FIRMWARE_SIZE_LIMIT = 4096000


@dataclass(frozen=True)
class FirmwareInfo:
    path: str
    name: str
    size: int
    md5: str
    crc32: int
    version: str
    file_type: str
    data: bytes

    @property
    def total_chunks(self) -> int:
        return (self.size + CHUNK_SIZE - 1) // CHUNK_SIZE

    @property
    def chunk_size(self) -> int:
        return CHUNK_SIZE


def detect_file_type(size: int) -> str:
    if size < PRESET_SIZE_LIMIT:
        return "Preset"
    if size > FIRMWARE_SIZE_LIMIT:
        return "Firmware"
    return "Unknown"


def extract_version(path: str) -> str:
    """Read fwu_ver from a tar archive when present; otherwise return 1.0."""
    if not tarfile.is_tarfile(path):
        return "1.0"
    try:
        with tarfile.open(path, "r:*") as tar:
            if "fwu_ver" not in tar.getnames():
                return "1.0"
            member = tar.extractfile("fwu_ver")
            if member is None:
                return "1.0"
            content = member.read().decode("utf-8")
            return content.split("-")[0]
    except Exception:
        return "1.0"


def load_firmware(path: str) -> FirmwareInfo:
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Firmware file not found: {path}")
    with open(path, "rb") as handle:
        data = handle.read()
    if not data:
        raise ValueError(f"Firmware file is empty: {path}")
    return FirmwareInfo(
        path=os.path.abspath(path),
        name=os.path.basename(path),
        size=len(data),
        md5=hashlib.md5(data).hexdigest(),
        crc32=binascii.crc32(data) & 0xFFFFFFFF,
        version=extract_version(path),
        file_type=detect_file_type(len(data)),
        data=data,
    )


def iter_chunks(
    data: bytes, chunk_size: int = CHUNK_SIZE
) -> Iterator[Tuple[int, int, bytes]]:
    total = (len(data) + chunk_size - 1) // chunk_size
    for chunk_num in range(total):
        offset = chunk_num * chunk_size
        chunk = data[offset : offset + chunk_size]
        yield chunk_num, offset, chunk


def iter_upgrade_payloads(
    firmware: FirmwareInfo,
    packet_type: int = PACKET_UPGRADE,
    chunk_size: int = CHUNK_SIZE,
) -> Iterator[Tuple[int, int, bytes, int]]:
    """Yield (chunk_num, offset, payload, chunk_len) for one firmware pass."""
    total_chunks = (firmware.size + chunk_size - 1) // chunk_size
    for chunk_num, offset, chunk in iter_chunks(firmware.data, chunk_size):
        payload = build_upgrade_payload(
            packet_type=packet_type,
            file_crc=firmware.crc32,
            file_size=firmware.size,
            total_chunks=total_chunks,
            offset=offset,
            chunk_num=chunk_num,
            chunk=chunk,
        )
        yield chunk_num, offset, payload, len(chunk)


def packet_type_for_flags(restore_flag: bool, upgrade_flag: bool) -> int:
    if restore_flag and upgrade_flag:
        return PACKET_RESTORE_UPGRADE
    if restore_flag:
        return PACKET_RESTORE
    return PACKET_UPGRADE


def get_total_blocks(
    firmware_info: Optional[FirmwareInfo], upgrade_flag: bool
) -> int:
    """Mirror the original _get_total_blocks helper."""
    if firmware_info is None:
        return 1
    if firmware_info.size > 0:
        return (firmware_info.size + CHUNK_SIZE - 1) // CHUNK_SIZE
    return 1 if upgrade_flag else 1
