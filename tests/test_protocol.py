import struct

import pytest

from multicast_upgrade.protocol import (
    ETHER_TYPE,
    MULTICAST_MAC,
    PACKET_CHECK,
    PACKET_GET_STATUS,
    PACKET_RESTORE,
    PACKET_RESTORE_UPGRADE,
    PACKET_STATUS,
    PACKET_UPGRADE,
    STATUS_FRAME_SIZE,
    DeviceStatus,
    build_check_payload,
    build_query_payload,
    build_restore_payload,
    build_upgrade_payload,
    next_session_id,
    normalize_mac,
    parse_status_frame,
    status_from_onu,
)


def status_bytes(
    *,
    packet_type=PACKET_STATUS,
    session_id=0x1234,
    mac=b"\xaa\xbb\xcc\xdd\xee\xff",
    sn=b"CDATA12345678",
    onu_status=3,
    received_blocks=42,
    protocol_version=1,
):
    return struct.pack(
        ">BBH6s64sBI",
        protocol_version,
        packet_type,
        session_id,
        mac,
        sn.ljust(64, b"\x00"),
        onu_status,
        received_blocks,
    )


def test_constants():
    assert ETHER_TYPE == 0x88BE
    assert MULTICAST_MAC == "03:00:88:be:00:00"
    assert STATUS_FRAME_SIZE == 79


def test_session_id_generation():
    session_id, count = next_session_id(1700000000.9, 0)
    assert (1700000000 & 0xFF) == 0x00
    assert session_id == 0x0001
    assert count == 1
    session_id, count = next_session_id(1700000000.1, 255)
    assert session_id == 0x0000
    assert count == 0


def test_query_check_restore_payloads():
    assert build_query_payload(0x1234) == b"\x01\x01\x12\x34"
    assert build_check_payload(0xABCD) == b"\x01\x03\xab\xcd"
    assert build_restore_payload() == b"\x01\x10"
    assert build_query_payload(0x12)[1] == PACKET_GET_STATUS
    assert build_check_payload(0x12)[1] == PACKET_CHECK


def test_parse_status_frame():
    raw = status_bytes(onu_status=5, received_blocks=0x01020304)
    assert len(raw) == 79
    frame = parse_status_frame(raw)
    assert frame.protocol_version == 1
    assert frame.packet_type == PACKET_STATUS
    assert frame.session_id == 0x1234
    assert frame.device_mac == "aa:bb:cc:dd:ee:ff"
    assert frame.sn == "CDATA12345678"
    assert frame.onu_status == 5
    assert frame.received_blocks == 0x01020304


def test_parse_status_frame_rejects_short_and_wrong_type():
    with pytest.raises(ValueError):
        parse_status_frame(b"\x01\x02")
    raw = status_bytes(packet_type=PACKET_GET_STATUS)
    with pytest.raises(ValueError):
        parse_status_frame(raw)


def test_parse_status_frame_ignores_invalid_utf8_and_strips_nulls():
    raw = status_bytes(sn=b"\xffAB\x00\x00")
    frame = parse_status_frame(raw)
    assert frame.sn == "AB"


def test_build_upgrade_payload_header():
    chunk = b"hello"
    payload = build_upgrade_payload(
        packet_type=PACKET_UPGRADE,
        file_crc=0x11223344,
        file_size=123456,
        total_chunks=121,
        offset=2048,
        chunk_num=2,
        chunk=chunk,
    )
    assert len(payload) == 28 + len(chunk)
    assert payload[0] == 1
    assert payload[1] == PACKET_UPGRADE
    (
        file_crc,
        file_size,
        total_chunks,
        offset,
        chunk_num,
        chunk_size,
        chunk_crc,
    ) = struct.unpack(">IIIIIHI", payload[2:28])
    assert file_crc == 0x11223344
    assert file_size == 123456
    assert total_chunks == 121
    assert offset == 2048
    assert chunk_num == 2
    assert chunk_size == 5
    assert chunk_crc == 0x3610A686  # zlib.crc32(b"hello")
    assert payload[28:] == chunk


def test_build_upgrade_payload_restore_upgrade_type_and_validation():
    payload = build_upgrade_payload(
        PACKET_RESTORE_UPGRADE, 0, 1, 1, 0, 0, b"x"
    )
    assert payload[1] == PACKET_RESTORE_UPGRADE
    with pytest.raises(ValueError):
        build_upgrade_payload(PACKET_RESTORE, 0, 1, 1, 0, 0, b"x")


@pytest.mark.parametrize(
    "onu_status,upgrade_flag,expected",
    [
        (0, True, DeviceStatus.NOT_UPGRADED),
        (1, True, DeviceStatus.STATUS_TRANSMITTING),
        (2, True, DeviceStatus.STATUS_TRANSMITTING_FAILED),
        (3, True, DeviceStatus.UPGRADING),
        (3, False, DeviceStatus.RESTORING_FACTORY),
        (4, True, DeviceStatus.UPGRADE_FAILED),
        (4, False, DeviceStatus.RESTORE_FACTORY_FAILED),
        (5, True, DeviceStatus.UPGRADE_SUCCESS),
        (5, False, DeviceStatus.RESTORE_FACTORY_SUCCESS),
        (6, True, DeviceStatus.RESTORING_FACTORY),
        (7, True, DeviceStatus.CHECK_FAILED),
        (8, True, DeviceStatus.STATUS_TRANSMITTING_DONE),
        (99, True, DeviceStatus.NOT_UPGRADED),
    ],
)
def test_status_mapping(onu_status, upgrade_flag, expected):
    assert status_from_onu(onu_status, upgrade_flag) == expected


def test_normalize_mac():
    assert normalize_mac("AA-BB-CC-DD-EE-FF") == "aa:bb:cc:dd:ee:ff"
    assert normalize_mac("aa:bb:cc:dd:ee:ff") == "aa:bb:cc:dd:ee:ff"
    with pytest.raises(ValueError):
        normalize_mac("not-a-mac")
