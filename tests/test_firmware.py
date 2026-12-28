import binascii
import hashlib
import io
import tarfile

import pytest

from multicast_upgrade.firmware import (
    FirmwareInfo,
    detect_file_type,
    get_total_blocks,
    iter_chunks,
    iter_upgrade_payloads,
    load_firmware,
    packet_type_for_flags,
)
from multicast_upgrade.protocol import (
    PACKET_RESTORE,
    PACKET_RESTORE_UPGRADE,
    PACKET_UPGRADE,
)


def test_detect_file_type_thresholds():
    assert detect_file_type(30719) == "Preset"
    assert detect_file_type(30720) == "Unknown"
    assert detect_file_type(4096000) == "Unknown"
    assert detect_file_type(4096001) == "Firmware"


def test_load_firmware_non_tar(tmp_path):
    path = tmp_path / "fw.bin"
    data = bytes(range(256)) * 10  # 2560 bytes
    path.write_bytes(data)
    info = load_firmware(str(path))
    assert info.size == len(data)
    assert info.md5 == hashlib.md5(data).hexdigest()
    assert info.crc32 == binascii.crc32(data) & 0xFFFFFFFF
    assert info.version == "1.0"
    assert info.file_type == "Preset"
    assert info.total_chunks == 3
    assert info.chunk_size == 1024


def test_load_firmware_tar_with_version(tmp_path):
    path = tmp_path / "fw.tar"
    payload = {"fwu_ver": b"1.2.3-build42\n", "image.bin": b"\x00" * 200000}
    with tarfile.open(path, "w") as tar:
        for name, content in payload.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    info = load_firmware(str(path))
    assert info.version == "1.2.3"
    assert info.file_type == "Unknown"
    assert info.total_chunks == (path.stat().st_size + 1023) // 1024


def test_load_firmware_large_file_is_firmware_type(tmp_path):
    path = tmp_path / "fw.bin"
    path.write_bytes(b"\x00" * 4_200_000)
    info = load_firmware(str(path))
    assert info.file_type == "Firmware"
    assert info.total_chunks == (4_200_000 + 1023) // 1024


def test_load_firmware_tar_without_version(tmp_path):
    path = tmp_path / "fw.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        content = b"abc"
        info = tarfile.TarInfo("image.bin")
        info.size = len(content)
        tar.addfile(info, io.BytesIO(content))
    info = load_firmware(str(path))
    assert info.version == "1.0"


def test_load_firmware_errors(tmp_path):
    missing = tmp_path / "missing.bin"
    with pytest.raises(FileNotFoundError):
        load_firmware(str(missing))
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    with pytest.raises(ValueError):
        load_firmware(str(empty))


def test_iter_chunks_and_payloads():
    data = b"A" * 1024 + b"B" * 33
    chunks = list(iter_chunks(data))
    assert [(num, offset, len(chunk)) for num, offset, chunk in chunks] == [
        (0, 0, 1024),
        (1, 1024, 33),
    ]
    info = FirmwareInfo(
        path="/tmp/x",
        name="x",
        size=len(data),
        md5=hashlib.md5(data).hexdigest(),
        crc32=binascii.crc32(data) & 0xFFFFFFFF,
        version="1.0",
        file_type="Preset",
        data=data,
    )
    payloads = list(iter_upgrade_payloads(info, PACKET_UPGRADE))
    assert len(payloads) == 2
    first = payloads[0]
    second = payloads[1]
    assert first[0] == 0 and first[1] == 0 and first[3] == 1024
    assert second[0] == 1 and second[1] == 1024 and second[3] == 33
    assert first[2][1] == PACKET_UPGRADE
    assert second[2][28:] == b"B" * 33
    assert len(second[2]) == 28 + 33


def test_packet_type_for_flags():
    assert packet_type_for_flags(False, True) == PACKET_UPGRADE
    assert packet_type_for_flags(True, False) == PACKET_RESTORE
    assert packet_type_for_flags(True, True) == PACKET_RESTORE_UPGRADE


def test_get_total_blocks():
    assert get_total_blocks(None, False) == 1

    dummy = FirmwareInfo(
        path="x",
        name="x",
        size=2049,
        md5="",
        crc32=0,
        version="1",
        file_type="Preset",
        data=b"",
    )
    assert get_total_blocks(dummy, True) == 3
