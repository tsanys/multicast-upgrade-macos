import struct

import pytest

from multicast_upgrade.communication import MulticastSession
from multicast_upgrade.firmware import FirmwareInfo
from multicast_upgrade.interfaces import InterfaceInfo
from multicast_upgrade.protocol import (
    ETHER_TYPE,
    MULTICAST_MAC,
    PACKET_CHECK,
    PACKET_RESTORE,
    PACKET_STATUS,
    PACKET_UPGRADE,
    DeviceStatus,
    build_upgrade_payload,
)

pytest.importorskip("scapy")
from scapy.all import Ether, Raw  # noqa: E402


DEVICE_MAC = "aa:bb:cc:dd:ee:ff"
HOST_MAC = "e6:56:3e:0e:a9:c6"


def make_interface():
    return InterfaceInfo(
        name="en7",
        mac=HOST_MAC,
        description="Ethernet",
        is_wifi=False,
        is_up=True,
    )


def make_status_packet(
    *,
    src=DEVICE_MAC,
    dst=HOST_MAC,
    sn=b"CDATA12345678",
    onu_status=3,
    received_blocks=0,
    session_id=0x1234,
):
    payload = struct.pack(
        ">BBH6s64sBI",
        1,
        PACKET_STATUS,
        session_id,
        bytes.fromhex(DEVICE_MAC.replace(":", "")),
        sn.ljust(64, b"\x00"),
        onu_status,
        received_blocks,
    )
    return Ether(src=src, dst=dst, type=ETHER_TYPE) / Raw(load=payload)


def make_session(**kwargs):
    events = []
    session = MulticastSession(
        make_interface(),
        on_device_update=events.append,
        **kwargs,
    )
    return session, events


def test_handle_status_packet_updates_device_and_sends_check():
    session, events = make_session(upgrade_flag=True)
    sent = []
    session._send_single = lambda dst, payload: sent.append((dst, payload)) or True
    session.session_id = 0xABCD

    session._handle_packet(make_status_packet(onu_status=3, received_blocks=10))
    assert len(events) == 1
    assert events[0].kind == "discovered"
    device = events[0].device
    assert device.mac == DEVICE_MAC
    assert device.sn == "CDATA12345678"
    assert device.status == DeviceStatus.UPGRADING
    assert device.received_blocks == 10
    assert sent == [(DEVICE_MAC, b"\x01\x03\xab\xcd")]
    assert session.spotted_devices == [{"mac": DEVICE_MAC}]

    # Same onu_status, newer block count -> progress event while status stays.
    session._handle_packet(make_status_packet(onu_status=3, received_blocks=20))
    assert events[-1].kind == "progress"
    assert events[-1].device.received_blocks == 20

    # Same payload again -> no duplicate event, ACK still sent.
    session._handle_packet(make_status_packet(onu_status=3, received_blocks=20))
    assert len(events) == 2
    assert len(sent) == 3

    # Success status -> changed event.
    session._handle_packet(make_status_packet(onu_status=5, received_blocks=30))
    assert events[-1].kind == "changed"
    assert events[-1].previous_status == DeviceStatus.UPGRADING
    assert events[-1].device.status == DeviceStatus.UPGRADE_SUCCESS
    assert session.all_devices_succeeded()


def test_handle_status_packet_ignores_other_types_and_short():
    session, events = make_session()
    sent = []
    session._send_single = lambda dst, payload: sent.append((dst, payload)) or True

    query = Ether(src=DEVICE_MAC, dst=HOST_MAC, type=ETHER_TYPE) / Raw(
        load=b"\x01\x01\x00\x01"
    )
    session._handle_packet(query)
    assert events == []
    assert sent == []

    short = Ether(src=DEVICE_MAC, dst=HOST_MAC, type=ETHER_TYPE) / Raw(
        load=b"\x01\x02"
    )
    session._handle_packet(short)
    assert events == []

    other_type = Ether(src=DEVICE_MAC, dst=HOST_MAC, type=0x0800) / Raw(
        load=b"\x00" * 79
    )
    session._handle_packet(other_type)
    assert events == []


def test_handle_packet_uses_device_mac_when_source_missing():
    session, events = make_session()
    sent = []
    session._send_single = lambda dst, payload: sent.append((dst, payload)) or True
    pkt = make_status_packet(src=DEVICE_MAC)
    pkt[Ether].src = ""
    session._handle_packet(pkt)
    assert len(events) == 1
    # Scapy may serialize empty source as 00:00:00:00:00:00; fallback to status MAC.
    assert sent[0][0] == DEVICE_MAC


def test_restore_mode_status_mapping():
    session, events = make_session(restore_flag=True, upgrade_flag=False)
    session._send_single = lambda dst, payload: True
    session._handle_packet(make_status_packet(onu_status=5, received_blocks=1))
    assert events[-1].device.status == DeviceStatus.RESTORE_FACTORY_SUCCESS
    assert session.all_devices_succeeded()


def test_check_timeouts_only_for_active_statuses():
    session, events = make_session(upgrade_flag=True, device_timeout=30.0)
    session._send_single = lambda dst, payload: True
    session._handle_packet(make_status_packet(onu_status=3))
    base = session.devices_snapshot()[0].last_seen

    timeout_events = session.check_timeouts(now=base + 10)
    assert timeout_events == []

    timeout_events = session.check_timeouts(now=base + 31)
    assert len(timeout_events) == 1
    assert timeout_events[0].kind == "timeout"
    assert timeout_events[0].device.status == DeviceStatus.UPGRADE_TIMEOUT
    assert events[-1].kind == "timeout"

    # Repeated check does not duplicate timeout events.
    assert session.check_timeouts(now=base + 40) == []

    # New frame recovers status.
    session._handle_packet(make_status_packet(onu_status=5))
    assert events[-1].device.status == DeviceStatus.UPGRADE_SUCCESS


def test_success_status_does_not_timeout():
    session, events = make_session()
    session._send_single = lambda dst, payload: True
    session._handle_packet(make_status_packet(onu_status=5))
    base = session.devices_snapshot()[0].last_seen
    assert session.check_timeouts(now=base + 100) == []


def test_send_getstatus_session_and_frame():
    session, _events = make_session()
    recorded = []
    session._send_single = lambda dst, payload: recorded.append((dst, payload)) or True
    session.send_getstatus_packet()
    assert recorded[0][0] == MULTICAST_MAC
    assert recorded[0][1][:2] == b"\x01\x01"
    assert len(recorded[0][1]) == 4
    assert session.session_count == 1
    assert (session.session_id & 0xFF) == 1

    frame = session._make_frame(MULTICAST_MAC, recorded[0][1])
    assert frame[Ether].type == ETHER_TYPE
    assert frame[Ether].dst.lower() == MULTICAST_MAC
    assert frame[Ether].src.lower() == HOST_MAC
    assert bytes(frame[Raw].load) == recorded[0][1]


def test_start_sending_validates_flags_and_firmware():
    session, _events = make_session()
    with pytest.raises(ValueError):
        session.start_sending(None)

    session_upgrade, _ = make_session(upgrade_flag=True)
    with pytest.raises(ValueError):
        session_upgrade.start_sending(None)


def test_set_operation_mode_remaps_existing_statuses():
    session, events = make_session(restore_flag=True, upgrade_flag=False)
    session._send_single = lambda dst, payload: True
    session._handle_packet(make_status_packet(onu_status=5, received_blocks=4))
    assert events[-1].device.status == DeviceStatus.RESTORE_FACTORY_SUCCESS

    session.set_operation_mode(restore_flag=False, upgrade_flag=True)
    device = session.devices_snapshot()[0]
    assert device.status == DeviceStatus.UPGRADE_SUCCESS

    session.set_operation_mode(restore_flag=True, upgrade_flag=False)
    device = session.devices_snapshot()[0]
    assert device.status == DeviceStatus.RESTORE_FACTORY_SUCCESS


def test_set_operation_mode_preserves_timeout_and_unknown():
    session, events = make_session(upgrade_flag=True)
    session._send_single = lambda dst, payload: True
    session._handle_packet(make_status_packet(onu_status=3))
    base = session.devices_snapshot()[0].last_seen
    session.check_timeouts(now=base + 31)
    assert session.devices_snapshot()[0].status == DeviceStatus.UPGRADE_TIMEOUT

    session.set_operation_mode(restore_flag=True, upgrade_flag=False)
    assert session.devices_snapshot()[0].status == DeviceStatus.UPGRADE_TIMEOUT


def test_reset_devices_clears_state():
    session, events = make_session(upgrade_flag=True)
    session._send_single = lambda dst, payload: True
    session._handle_packet(make_status_packet(onu_status=3))
    assert session.has_devices()
    session.reset_devices()
    assert not session.has_devices()
    assert session.devices_snapshot() == []
    assert session.spotted_devices == []


def test_batch_size_fallback():
    assert MulticastSession(make_interface(), batch_size=0).batch_size == 20
    assert MulticastSession(make_interface(), batch_size=1000).batch_size == 20
    assert MulticastSession(make_interface(), batch_size=7).batch_size == 7


def test_upgrade_loop_batching_and_progress():
    data = bytes(range(256)) * 100  # 25600 bytes -> 25 chunks
    firmware = FirmwareInfo(
        path="/tmp/fw.bin",
        name="fw.bin",
        size=len(data),
        md5="0" * 32,
        crc32=0x12345678,
        version="1.0",
        file_type="Preset",
        data=data,
    )
    progress = []
    session, _events = make_session(
        upgrade_flag=True, batch_size=20, on_upgrade_progress=progress.append
    )
    batches = []

    def fake_send_frames(frames):
        batches.append(list(frames))
        if sum(len(batch) for batch in batches) >= firmware.total_chunks:
            session._send_stop.set()

    session._send_frames = fake_send_frames
    session.start_sending_for_test = None
    session.is_running = True
    session.firmware = firmware
    session.upgrade_file_info = {"size": firmware.size}
    session._run_upgrade_loop()

    assert [len(batch) for batch in batches] == [20, 5]
    # Original tool invokes the callback when zero-based chunk_num % 100 == 0.
    assert len(progress) == 1
    assert progress[0]["chunk_num"] == 1
    assert progress[0]["total_chunks"] == 25
    assert progress[0]["percentage"] == 4
    assert progress[0]["offset"] == 0

    first_payload = bytes(batches[0][0][Raw].load)
    assert first_payload[1] == PACKET_UPGRADE
    total_chunks = struct.unpack(">I", first_payload[10:14])[0]
    assert total_chunks == 25
    last_payload = bytes(batches[-1][-1][Raw].load)
    assert struct.unpack(">I", last_payload[18:22])[0] == 24
    assert last_payload[28:] == data[24 * 1024 :]


def test_restore_loop_sends_payload_every_interval():
    session, _events = make_session(restore_flag=True, restore_interval=0.01)
    frames = []
    import multicast_upgrade.communication as comm

    original_sendp = comm.sendp
    original_make = session._make_frame

    def fake_sendp(frame, iface=None, verbose=False):
        frames.append(bytes(frame[Raw].load))
        if len(frames) >= 2:
            session._send_stop.set()

    comm.sendp = fake_sendp
    try:
        session.is_running = True
        session._run_restore_loop()
    finally:
        comm.sendp = original_sendp
    assert len(frames) == 2
    assert frames[0] == bytes([1, PACKET_RESTORE])
    assert original_make(MULTICAST_MAC, frames[0])[Ether].type == ETHER_TYPE
