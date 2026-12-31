"""Tests for the reverse-engineered v1.3 Gala multicast protocol."""

from __future__ import annotations

import errno
import socket
import struct
import time

import pytest

from multicast_upgrade.gala import (
    GALA_BOOTBASE,
    GALA_CHUNK_SIZE,
    GALA_DEFAULT_INTERVAL,
    GALA_DESTINATION_PORT,
    GALA_EXTRA,
    GALA_FRAME_SIZE,
    GALA_HEADER_SIZE,
    GALA_IMAGEBIN,
    GALA_MAGIC,
    GALA_MASK_BOOTBASE,
    GALA_MASK_EXTRA,
    GALA_MASK_IMAGEBIN,
    GALA_MULTICAST_ADDRESS,
    GALA_MULTICAST_TTL,
    GALA_SOURCE_PORT,
    GALA_TYPE_BOOTBASE,
    GALA_TYPE_EXTRA,
    GALA_TYPE_IMAGEBIN,
    GalaFile,
    GalaFrame,
    GalaSender,
    build_gala_frame,
    gala_checksum,
    load_gala_file,
    next_gala_file_type,
    parse_gala_frame,
)


def test_constants_match_reverse_engineering():
    assert GALA_MAGIC == b"gala"
    assert GALA_MULTICAST_ADDRESS == "225.0.0.0"
    assert GALA_DESTINATION_PORT == 9999
    assert GALA_SOURCE_PORT == 999
    assert GALA_DEFAULT_INTERVAL == 0.020
    assert GALA_MULTICAST_TTL == 2
    assert GALA_CHUNK_SIZE == 1024
    assert GALA_HEADER_SIZE == 38
    assert GALA_FRAME_SIZE == 1062
    assert GALA_TYPE_BOOTBASE == 0x100
    assert GALA_TYPE_IMAGEBIN == 0x200
    assert GALA_TYPE_EXTRA == 0x400
    assert GALA_MASK_BOOTBASE == 1
    assert GALA_MASK_IMAGEBIN == 2
    assert GALA_MASK_EXTRA == 4


def test_checksum_folds_sum_once():
    assert gala_checksum(b"") == 0
    assert gala_checksum(b"\x01\x02\x03") == 6
    # 258 * 0xff = 0x100fe -> low 0x00fe + high 1 = 0xff
    assert gala_checksum(b"\xff" * 258) == 0xFF
    # Maximum payload: 1024 * 0xff = 261120 = 0x3fc00 -> 0xfc00 + 3
    assert gala_checksum(b"\xff" * 1024) == 0xFC03


def test_next_file_type_cycles_like_original():
    assert next_gala_file_type(0x100, 0x1) == 0x100
    assert next_gala_file_type(0x100, 0x3) == 0x200
    assert next_gala_file_type(0x200, 0x3) == 0x100
    assert next_gala_file_type(0x200, 0x2) == 0x200
    assert next_gala_file_type(0x100, 0x5) == 0x400
    assert next_gala_file_type(0x200, 0x6) == 0x400
    assert next_gala_file_type(0x400, 0x6) == 0x200
    assert next_gala_file_type(0x400, 0x5) == 0x100
    assert next_gala_file_type(0x400, 0x4) == 0x400
    assert next_gala_file_type(0x000, 0x3) == 0


def test_build_and_parse_frame_layout():
    payload = bytes(range(256)) + b"A" * 100
    frame = build_gala_frame(
        sequence=0x01020304,
        file_length=0x11223344,
        file_type=0x100,
        mask=0x3,
        payload=payload,
    )
    assert len(frame) == 1062
    assert frame[:4] == b"gala"
    assert struct.unpack_from(">H", frame, 4)[0] == gala_checksum(payload)
    assert struct.unpack_from(">I", frame, 6)[0] == 0x01020304
    assert struct.unpack_from(">I", frame, 10)[0] == len(payload)
    assert struct.unpack_from(">I", frame, 14)[0] == 0x11223344
    assert struct.unpack_from(">I", frame, 18)[0] == 0x103
    assert frame[22:38] == b"\x00" * 16
    assert frame[38 : 38 + len(payload)] == payload
    assert frame[38 + len(payload) :] == b"\x00" * (1024 - len(payload))

    parsed = parse_gala_frame(frame)
    assert isinstance(parsed, GalaFrame)
    assert parsed.sequence == 0x01020304
    assert parsed.file_length == 0x11223344
    assert parsed.file_type_mask == 0x103
    assert parsed.payload == payload
    assert parsed.checksum_ok


def test_build_frame_rejects_oversized_payload():
    with pytest.raises(ValueError):
        build_gala_frame(
            sequence=0,
            file_length=0,
            file_type=0x100,
            mask=1,
            payload=b"x" * 1025,
        )


def test_parse_frame_rejects_bad_magic_or_truncation():
    good = build_gala_frame(
        sequence=0, file_length=1, file_type=0x100, mask=1, payload=b"x"
    )
    bad = b"nope" + good[4:]
    with pytest.raises(ValueError):
        parse_gala_frame(bad)
    with pytest.raises(ValueError):
        parse_gala_frame(good[:20])
    with pytest.raises(ValueError):
        parse_gala_frame(good[:GALA_HEADER_SIZE])


def test_load_gala_file(tmp_path):
    path = tmp_path / "bootbase.bin"
    path.write_bytes(b"\x01\x02")
    item = load_gala_file(GALA_BOOTBASE, str(path))
    assert item.size == 2
    assert item.name == "bootbase.bin"
    assert item.kind is GALA_BOOTBASE
    with pytest.raises(FileNotFoundError):
        load_gala_file(GALA_IMAGEBIN, str(tmp_path / "missing.bin"))
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    with pytest.raises(ValueError):
        load_gala_file(GALA_IMAGEBIN, str(empty))


class FakeSocket:
    def __init__(self):
        self.sent = []

    def sendto(self, data, addr):
        self.sent.append((bytes(data), addr))
        return len(data)


def wait_until(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


def test_sender_cycles_bootbase_and_imagebin():
    bootbase = GalaFile(GALA_BOOTBASE, "/tmp/boot.bin", b"B" * 1500)
    imagebin = GalaFile(GALA_IMAGEBIN, "/tmp/image.bin", b"I" * 100)
    fake = FakeSocket()
    progress = []
    states = []
    sender = GalaSender(
        [imagebin, bootbase],
        local_ip="192.0.2.10",
        interface="en7",
        interval=0.0,
        max_packets=6,
        sock=fake,
        on_progress=progress.append,
        on_state=states.append,
    )
    assert sender.mask == 3
    assert sender.start() is True
    assert wait_until(lambda: not sender.is_running)
    sender.stop()
    assert states == [True, False]
    assert len(fake.sent) == 6
    parsed = [parse_gala_frame(data) for data, _addr in fake.sent]
    for data, addr in fake.sent:
        assert len(data) == GALA_FRAME_SIZE
        assert addr == ("225.0.0.0", 9999)
    assert [(p.file_type_mask, p.sequence, len(p.payload)) for p in parsed] == [
        (0x103, 0, 1024),
        (0x103, 1, 476),
        (0x203, 0, 100),
        (0x103, 0, 1024),
        (0x103, 1, 476),
        (0x203, 0, 100),
    ]
    assert all(p.checksum_ok for p in parsed)
    assert parsed[0].payload == b"B" * 1024
    assert parsed[1].payload == b"B" * 476
    assert parsed[2].payload == b"I" * 100
    assert all(p.file_length == 1500 for p in parsed[:2])
    assert all(p.file_length == 100 for p in parsed[2:3])
    assert progress
    final = progress[-1]
    assert final["packets"] == 6
    assert final["payload_bytes"] == 1024 + 476 + 100 + 1024 + 476 + 100
    assert final["files_completed"] == 4
    assert final["mask"] == 3
    assert final["type_mask"] == 0x103
    assert sender.snapshot()["file"] == "bootbase"


def test_sender_single_file_repeats_and_resets_sequence():
    bootbase = GalaFile(GALA_BOOTBASE, "/tmp/boot.bin", b"B" * 1024 + b"C" * 10)
    fake = FakeSocket()
    sender = GalaSender(
        [bootbase], local_ip="192.0.2.10", interval=0.0, max_packets=4, sock=fake
    )
    sender.start()
    assert wait_until(lambda: not sender.is_running)
    parsed = [parse_gala_frame(data) for data, _ in fake.sent]
    assert [(p.file_type_mask, p.sequence, len(p.payload)) for p in parsed] == [
        (0x101, 0, 1024),
        (0x101, 1, 10),
        (0x101, 0, 1024),
        (0x101, 1, 10),
    ]
    assert sender.mask == 1


def test_sender_retries_transient_send_errors():
    class FlakySocket:
        def __init__(self, failures):
            self.failures = list(failures)
            self.sent = []

        def sendto(self, data, addr):
            if self.failures:
                error = self.failures.pop(0)
                if error is not None:
                    raise error
            self.sent.append((bytes(data), addr))
            return len(data)

    errors = []
    states = []
    item = GalaFile(GALA_IMAGEBIN, "/tmp/image.img", b"I" * 10)
    flaky = FlakySocket([OSError(49, "Can't assign requested address"), None, OSError("link down")])
    sender = GalaSender(
        [item],
        local_ip="192.0.2.10",
        interval=0.0,
        retry_delay=0.01,
        max_packets=2,
        sock=flaky,
        on_error=errors.append,
        on_state=states.append,
    )
    sender.start()
    assert wait_until(lambda: not sender.is_running)
    assert errors == []
    assert sender.error is None
    assert states == [True, False]
    parsed = [parse_gala_frame(data) for data, _ in flaky.sent]
    assert [(p.file_type_mask, p.sequence, p.payload) for p in parsed] == [
        (0x202, 0, b"I" * 10),
        (0x202, 0, b"I" * 10),
    ]
    snap = sender.snapshot()
    assert snap["packets"] == 2
    assert snap["send_errors"] == 2
    assert snap["retrying"] is False
    assert snap["last_error"] == ""


def test_sender_can_stop_while_retrying():
    class BrokenSocket:
        def sendto(self, data, addr):
            raise OSError(49, "Can't assign requested address")

    errors = []
    states = []
    item = GalaFile(GALA_BOOTBASE, "/tmp/boot.bin", b"B" * 10)
    sender = GalaSender(
        [item],
        local_ip="192.0.2.10",
        interval=0.0,
        retry_delay=0.02,
        sock=BrokenSocket(),
        on_error=errors.append,
        on_state=states.append,
    )
    sender.start()
    assert wait_until(lambda: sender.retrying)
    assert sender.snapshot()["retrying"] is True
    assert errors == []
    sender.stop(wait=True)
    assert wait_until(lambda: not sender.is_running)
    assert errors == []
    assert sender.error is None
    assert states == [True, False]
    assert sender.snapshot()["send_errors"] >= 1
    assert sender.snapshot()["retrying"] is False


def test_sender_requires_enabled_file():
    with pytest.raises(ValueError):
        GalaSender([], local_ip="192.0.2.10")


def test_sender_real_udp_transport():
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(2.0)
    port = receiver.getsockname()[1]
    data = b"hello gala" * 200
    item = GalaFile(GALA_BOOTBASE, "/tmp/boot.bin", data)
    sender = GalaSender(
        [item],
        local_ip="127.0.0.1",
        multicast_address="127.0.0.1",
        destination_port=port,
        source_port=0,
        ttl=1,
        interval=0.001,
        max_packets=2,
    )
    try:
        sender.start()
        first, addr = receiver.recvfrom(2048)
        second, _ = receiver.recvfrom(2048)
        assert wait_until(lambda: not sender.is_running)
        parsed = parse_gala_frame(first)
        assert parsed.payload == data[:1024]
        assert parsed.checksum_ok
        assert parsed.sequence == 0
        second_parsed = parse_gala_frame(second)
        assert second_parsed.payload == data[1024:]
        assert second_parsed.sequence == 1
        assert addr[0] == "127.0.0.1"
        assert sender.source_port > 0
    finally:
        sender.stop()
        receiver.close()


def test_sender_prefers_wildcard_bind_to_keep_source_port_999(monkeypatch):
    """macOS denies IP:999 but allows 0.0.0.0:999; keep port 999 that way."""
    import multicast_upgrade.gala as gala_module

    attempts = []

    class FakeBoundSocket:
        def __init__(self, *args, **kwargs):
            self.bound = None

        def setsockopt(self, *args):
            return None

        def bind(self, address):
            attempts.append(address)
            if address[1] == 999 and address[0] != "0.0.0.0":
                raise PermissionError("low port on a specific IP requires root")
            self.bound = address

        def getsockname(self):
            return self.bound

        def close(self):
            return None

    fake = FakeBoundSocket()
    monkeypatch.setattr(gala_module.socket, "socket", lambda *a, **k: fake)
    item = GalaFile(GALA_BOOTBASE, "/tmp/boot.bin", b"x")
    sender = GalaSender([item], local_ip="127.0.0.1", interval=0.0, max_packets=1)
    sock = sender._open_socket()
    assert sock is fake
    assert attempts == [("127.0.0.1", 999), ("0.0.0.0", 999)]
    assert sender.source_port == 999
    assert fake.bound == ("0.0.0.0", 999)


def test_sender_falls_back_to_ephemeral_when_wildcard_port_denied(monkeypatch):
    """When both specific and wildcard port 999 binds are denied, use 0."""
    item = GalaFile(GALA_BOOTBASE, "/tmp/boot.bin", b"x")
    sender = GalaSender([item], local_ip="127.0.0.1", interval=0.0, max_packets=1)
    attempts = []
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(2.0)
    try:
        sender.destination_port = receiver.getsockname()[1]
        sender.multicast_address = "127.0.0.1"

        # Simulate EACCES for every bind on port 999 by wrapping bind.
        import multicast_upgrade.gala as gala_module

        real_socket = gala_module.socket.socket

        class BindDeniedSocket(real_socket):
            def bind(self, address):
                attempts.append(address)
                if address[1] == 999:
                    raise PermissionError("port 999 requires root")
                return super().bind(address)

        monkeypatch.setattr(gala_module.socket, "socket", BindDeniedSocket)
        sender.start()
        frame, addr = receiver.recvfrom(2048)
        assert wait_until(lambda: not sender.is_running)
        assert len(frame) == GALA_FRAME_SIZE
        assert attempts[0] == ("127.0.0.1", 999)
        assert attempts[1] == ("0.0.0.0", 999)
        assert attempts[2] == ("127.0.0.1", 0)
        assert sender.source_port != 999
        assert addr[1] == sender.source_port
    finally:
        sender.stop()
        receiver.close()

class BoundFakeSocket:
    def __init__(self, port=999, fail_first=False):
        self.port = port
        self.fail_first = fail_first
        self.sent = []
        self.closed = False

    def getsockname(self):
        return ("192.0.2.10", self.port)

    def sendto(self, data, addr):
        if self.fail_first:
            self.fail_first = False
            raise OSError(errno.EADDRNOTAVAIL, "Can't assign requested address")
        self.sent.append((bytes(data), addr))
        return len(data)

    def close(self):
        self.closed = True


def test_sender_start_refreshes_stale_interface_ip(monkeypatch):
    item = GalaFile(GALA_BOOTBASE, "/tmp/boot.bin", b"x" * 10)
    sender = GalaSender(
        [item],
        local_ip="192.0.2.10",
        interface="en7",
        interval=0.0,
        max_packets=1,
    )
    fake = BoundFakeSocket()
    calls = {"open": 0}

    def fake_open(self):
        calls["open"] += 1
        if calls["open"] == 1:
            raise OSError(errno.EADDRNOTAVAIL, "Can't assign requested address")
        return fake

    monkeypatch.setattr(GalaSender, "_open_socket", fake_open)
    monkeypatch.setattr(
        GalaSender, "_resolve_interface_ipv4", lambda self: "192.0.2.55"
    )
    assert sender.start() is True
    assert wait_until(lambda: not sender.is_running)
    assert sender.local_ip == "192.0.2.55"
    assert len(fake.sent) == 1
    assert sender.error is None
    assert sender.snapshot()["packets"] == 1
    assert fake.closed is True


def test_sender_start_waits_for_missing_interface_ip(monkeypatch):
    item = GalaFile(GALA_BOOTBASE, "/tmp/boot.bin", b"y" * 10)
    sender = GalaSender(
        [item],
        local_ip="192.0.2.10",
        interface="en7",
        interval=0.0,
        retry_delay=0.01,
        max_packets=1,
    )
    state = {"address": None}
    fake = BoundFakeSocket(fail_first=False)

    def fake_open(self):
        if not state["address"]:
            raise OSError(errno.EADDRNOTAVAIL, "Can't assign requested address")
        return fake

    monkeypatch.setattr(GalaSender, "_open_socket", fake_open)
    monkeypatch.setattr(
        GalaSender, "_resolve_interface_ipv4", lambda self: state["address"]
    )
    # Start must not raise while the ONU LAN link has no IPv4 yet.
    assert sender.start() is True
    assert wait_until(lambda: sender.retrying)
    assert sender.snapshot()["retrying"] is True
    time.sleep(0.025)
    assert fake.sent == []
    state["address"] = "192.168.50.20"
    assert wait_until(lambda: not sender.is_running)
    assert sender.error is None
    assert sender.local_ip == "192.168.50.20"
    assert sender.retrying is False
    assert len(fake.sent) == 1
    assert parse_gala_frame(fake.sent[0][0]).payload == b"y" * 10
    assert sender.snapshot()["send_errors"] >= 1


def test_sender_rebinds_when_interface_ip_changes_mid_run(monkeypatch):
    item = GalaFile(GALA_BOOTBASE, "/tmp/boot.bin", b"z" * 10)
    sender = GalaSender(
        [item],
        local_ip="192.0.2.10",
        interface="en7",
        interval=0.0,
        retry_delay=0.01,
        max_packets=1,
    )
    first = BoundFakeSocket(port=999, fail_first=True)
    second = BoundFakeSocket(port=9999)
    sockets = [first, second]
    state = {"current": "192.0.2.10"}

    def fake_open(self):
        return sockets.pop(0)

    def fake_resolve(self):
        return state["current"]

    monkeypatch.setattr(GalaSender, "_open_socket", fake_open)
    monkeypatch.setattr(GalaSender, "_resolve_interface_ipv4", fake_resolve)

    # Simulate DHCP handing out a new address after the first send error.
    original_rebind = sender._rebind_if_address_changed

    def rebind_hook(last_errno):
        state["current"] = "192.0.2.77"
        return original_rebind(last_errno)

    monkeypatch.setattr(sender, "_rebind_if_address_changed", rebind_hook)
    assert sender.start() is True
    assert wait_until(lambda: not sender.is_running)
    assert sender.error is None
    assert sender.local_ip == "192.0.2.77"
    assert first.closed is True
    assert second.closed is True
    assert len(second.sent) == 1
    assert sender.snapshot()["packets"] == 1
    assert sender.snapshot()["send_errors"] == 1
