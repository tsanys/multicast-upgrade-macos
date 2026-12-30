"""Tests for the JSON-lines IPC backend used by the SwiftUI front-end."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from multicast_upgrade.communication import DeviceEvent, DeviceState
from multicast_upgrade.gala import GALA_BOOTBASE, GALA_IMAGEBIN
from multicast_upgrade.interfaces import InterfaceInfo
from multicast_upgrade.ipc import BackendServer
from multicast_upgrade.protocol import DeviceStatus


def _parse_lines(output: io.StringIO):
    rows = []
    for line in output.getvalue().splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _requests(rows):
    return [row for row in rows if "event" not in row]


def _events(rows, name=None):
    events = [row for row in rows if "event" in row]
    if name is None:
        return events
    return [row for row in events if row["event"] == name]


def test_backend_ping_and_unknown_command():
    output = io.StringIO()
    server = BackendServer(io.StringIO(""), output)
    reply = server.handle_line(json.dumps({"id": 1, "cmd": "ping"}))
    assert reply["ok"] is True
    assert reply["id"] == 1
    assert reply["version"]
    assert reply["gala"]["multicast_address"] == "225.0.0.0"
    assert reply["gala"]["destination_port"] == 9999
    assert reply["gala"]["frame_size"] == 1062

    bad = server.handle_line(json.dumps({"id": 2, "cmd": "nope"}))
    assert bad["ok"] is False
    assert "Unknown command" in bad["error"]

    invalid = server.handle_line("{not json")
    assert invalid is None
    rows = _parse_lines(output)
    assert rows[-1]["ok"] is False
    assert rows[-1]["id"] is None


def test_backend_interfaces_shape():
    output = io.StringIO()
    server = BackendServer(io.StringIO(""), output)
    reply = server.handle_line(json.dumps({"id": 1, "cmd": "interfaces"}))
    assert reply["ok"] is True
    assert isinstance(reply["interfaces"], list)
    assert isinstance(reply["raw_access"], bool)
    for interface in reply["interfaces"]:
        assert {"name", "mac", "ip", "ipv4s", "is_wifi"} <= set(interface)


class FakeGalaSender:
    instances = []

    def __init__(
        self,
        files,
        *,
        local_ip,
        interface="",
        interval=0.020,
        logger=None,
        on_progress=None,
        on_state=None,
        on_error=None,
        **kwargs,
    ):
        self.files = list(files)
        self.local_ip = local_ip
        self.interface = interface
        self.interval = interval
        self.on_progress = on_progress
        self.on_state = on_state
        self.on_error = on_error
        self.is_running = False
        self.packets = 0
        self.error = None
        FakeGalaSender.instances.append(self)

    def start(self):
        self.is_running = True
        self.on_state(True)
        self.packets = 1
        self.on_progress(self.snapshot())
        return True

    def stop(self, wait=True):
        if not self.is_running:
            return
        self.is_running = False
        self.on_state(False)

    def snapshot(self):
        current = self.files[0]
        return {
            "packets": self.packets,
            "payload_bytes": 10 * self.packets,
            "wire_bytes": 1062 * self.packets,
            "files_completed": 0,
            "sequence": 0,
            "mask": current.kind.mask_bit,
            "file_type": current.kind.file_type,
            "type_mask": current.kind.file_type + current.kind.mask_bit,
            "file": current.kind.key,
            "file_label": current.kind.label,
            "file_size": current.size,
            "elapsed": 0.0,
            "local_ip": self.local_ip,
            "source_port": 999,
            "destination": "225.0.0.0:9999",
        }


def test_backend_gala_start_status_stop(tmp_path, monkeypatch):
    import multicast_upgrade.ipc as ipc_module

    FakeGalaSender.instances = []
    monkeypatch.setattr(ipc_module, "GalaSender", FakeGalaSender)
    boot = tmp_path / "boot.bin"
    boot.write_bytes(b"B" * 100)
    image = tmp_path / "image.bin"
    image.write_bytes(b"I" * 50)

    output = io.StringIO()
    server = BackendServer(io.StringIO(""), output)

    missing = server.handle_line(
        json.dumps({"id": 1, "cmd": "gala_start", "local_ip": "192.0.2.10"})
    )
    assert missing["ok"] is False
    assert "at least one file" in missing["error"].lower()

    bad_ip = server.handle_line(
        json.dumps(
            {
                "id": 2,
                "cmd": "gala_start",
                "local_ip": "not-an-ip",
                "bootbase": str(boot),
            }
        )
    )
    assert bad_ip["ok"] is False

    started = server.handle_line(
        json.dumps(
            {
                "id": 3,
                "cmd": "gala_start",
                "local_ip": "192.0.2.10",
                "interface": "en7",
                "bootbase": str(boot),
                "imagebin": str(image),
                "interval": 0.0,
            }
        )
    )
    assert started["ok"] is True
    assert started["running"] is True
    assert {item["key"] for item in started["files"]} == {"bootbase", "imagebin"}
    assert started["local_ip"] == "192.0.2.10"
    [sender] = FakeGalaSender.instances
    assert sender.mask if hasattr(sender, "mask") else True
    assert [item.kind for item in sender.files] == [GALA_BOOTBASE, GALA_IMAGEBIN]

    duplicate = server.handle_line(
        json.dumps(
            {
                "id": 4,
                "cmd": "gala_start",
                "local_ip": "192.0.2.10",
                "bootbase": str(boot),
            }
        )
    )
    assert duplicate["ok"] is False
    assert "already running" in duplicate["error"].lower()

    status = server.handle_line(json.dumps({"id": 5, "cmd": "gala_status"}))
    assert status["ok"] is True
    assert status["running"] is True
    assert status["packets"] == 1

    stopped = server.handle_line(json.dumps({"id": 6, "cmd": "gala_stop"}))
    assert stopped["ok"] is True
    assert stopped["stopped"] is True
    assert stopped["running"] is False
    assert sender.is_running is False

    rows = _parse_lines(output)
    states = _events(rows, "gala_state")
    assert [row["running"] for row in states][0] is True
    assert any(row["running"] is False for row in states)
    progress = _events(rows, "gala_progress")
    assert progress and progress[0]["packets"] >= 1


class FakeSession:
    instances = []

    def __init__(
        self,
        interface,
        *,
        restore_flag=False,
        upgrade_flag=True,
        batch_size=20,
        device_timeout=30.0,
        query_interval=1.0,
        restore_interval=0.5,
        logger=None,
        on_device_update=None,
        on_upgrade_progress=None,
        on_error=None,
    ):
        self.interface = interface
        self.src_mac = interface.mac
        self.restore_default_flag = restore_flag
        self.upgrade_flag = upgrade_flag
        self.batch_size = batch_size
        self.device_timeout = float(device_timeout)
        self.query_interval = float(query_interval)
        self.restore_interval = float(restore_interval)
        self.logger = logger
        self.on_device_update = on_device_update
        self.on_upgrade_progress = on_upgrade_progress
        self.on_error = on_error
        self.discovery_ready = threading.Event()
        self.is_running = False
        self.is_discovering = False
        self.error = None
        self.devices = {}
        self.started_firmware = None
        self.stopped = False
        FakeSession.instances.append(self)

    def start_discovery(self):
        self.is_discovering = True
        self.discovery_ready.set()
        return True

    def stop_discovery(self, wait=True):
        self.is_discovering = False
        self.discovery_ready.clear()

    def stop_sending(self, wait=True):
        self.stopped = True
        self.is_running = False

    def set_operation_mode(self, restore_flag, upgrade_flag):
        self.restore_default_flag = bool(restore_flag)
        self.upgrade_flag = bool(upgrade_flag)

    def start_sending(self, firmware=None):
        self.started_firmware = firmware
        self.is_running = True
        self.devices = {
            "aa:bb:cc:dd:ee:ff": DeviceState(
                "aa:bb:cc:dd:ee:ff",
                "SN-1",
                DeviceStatus.UPGRADING,
                3,
                5,
            )
        }
        event = DeviceEvent(
            "discovered",
            next(iter(self.devices.values())),
            previous_status=None,
        )
        if self.on_device_update:
            self.on_device_update(event)
        if self.on_upgrade_progress:
            self.on_upgrade_progress(
                {
                    "chunk_num": 5,
                    "total_chunks": 10,
                    "percentage": 50,
                    "file_size": 10240,
                    "offset": 4096,
                }
            )
        return True

    def check_timeouts(self):
        return []

    def devices_snapshot(self):
        return list(self.devices.values())

    def all_devices_succeeded(self):
        return bool(self.devices) and all(
            device.status == DeviceStatus.UPGRADE_SUCCESS
            for device in self.devices.values()
        )


def test_backend_legacy_bind_start_stop_unbind(tmp_path, monkeypatch):
    import multicast_upgrade.ipc as ipc_module

    FakeSession.instances = []
    interface = InterfaceInfo(
        name="en7",
        mac="02:11:22:33:44:55",
        ip="192.0.2.20",
        description="USB Ethernet",
        is_wifi=False,
        is_up=True,
        ipv4s=("192.0.2.20",),
    )
    monkeypatch.setattr(ipc_module, "MulticastSession", FakeSession)
    monkeypatch.setattr(ipc_module, "resolve_interface", lambda name: interface)
    monkeypatch.setattr(ipc_module, "has_raw_access", lambda: True)
    firmware_path = tmp_path / "firmware.bin"
    firmware_path.write_bytes(b"\x5a" * 2500)

    output = io.StringIO()
    server = BackendServer(io.StringIO(""), output)

    unbound = server.handle_line(
        json.dumps({"id": 1, "cmd": "legacy_start", "upgrade": True})
    )
    assert unbound["ok"] is False
    assert "bind" in unbound["error"].lower()

    bound = server.handle_line(
        json.dumps({"id": 2, "cmd": "legacy_bind", "interface": "en7"})
    )
    assert bound["ok"] is True
    assert bound["bound"] is True
    assert bound["interface"]["name"] == "en7"
    [session] = FakeSession.instances
    assert session.is_discovering is True
    assert session.discovery_ready.wait(0.5)
    # The monitor thread announces readiness asynchronously.
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        if _events(_parse_lines(output), "legacy_ready"):
            break
        time.sleep(0.02)
    assert _events(_parse_lines(output), "legacy_ready")

    bad_start = server.handle_line(
        json.dumps({"id": 3, "cmd": "legacy_start", "upgrade": False, "reset": False})
    )
    assert bad_start["ok"] is False

    start = server.handle_line(
        json.dumps(
            {
                "id": 4,
                "cmd": "legacy_start",
                "upgrade": True,
                "reset": True,
                "firmware": str(firmware_path),
            }
        )
    )
    assert start["ok"] is True
    assert start["packet_type"] == 0x14
    assert start["firmware"]["name"] == "firmware.bin"
    assert session.started_firmware is not None
    assert session.started_firmware.total_chunks == 3

    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        rows = _parse_lines(output)
        if _events(rows, "legacy_device") and _events(rows, "legacy_progress"):
            break
        time.sleep(0.02)
    rows = _parse_lines(output)
    device_event = _events(rows, "legacy_device")[-1]
    assert device_event["device"]["mac"] == "aa:bb:cc:dd:ee:ff"
    assert device_event["device"]["status_label"] == "Upgrading"
    assert _events(rows, "legacy_progress")[-1]["percentage"] == 50

    snap = server.handle_line(json.dumps({"id": 5, "cmd": "legacy_snapshot"}))
    assert snap["ok"] is True
    assert snap["sending"] is True
    assert snap["devices"][0]["sn"] == "SN-1"

    mode = server.handle_line(
        json.dumps({"id": 6, "cmd": "legacy_set_mode", "upgrade": False, "reset": False})
    )
    assert mode["ok"] is False  # running operations lock the mode

    stopped = server.handle_line(json.dumps({"id": 7, "cmd": "legacy_stop"}))
    assert stopped["ok"] is True
    assert stopped["state"]["sending"] is False
    assert session.stopped is True

    mode = server.handle_line(
        json.dumps({"id": 8, "cmd": "legacy_set_mode", "upgrade": False, "reset": True})
    )
    assert mode["ok"] is True
    assert session.restore_default_flag is True
    assert session.upgrade_flag is False

    unbound = server.handle_line(json.dumps({"id": 9, "cmd": "legacy_unbind"}))
    assert unbound["ok"] is True
    assert unbound["bound"] is False
    assert session.is_discovering is False


def test_serve_subcommand_smoke():
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root / "src") + os.pathsep + env.get("PYTHONPATH", "")
    payload = (
        json.dumps({"id": 1, "cmd": "ping"})
        + "\n"
        + json.dumps({"id": 2, "cmd": "interfaces"})
        + "\n"
    )
    completed = subprocess.run(
        [sys.executable, "-m", "multicast_upgrade.cli", "serve"],
        input=payload,
        capture_output=True,
        text=True,
        timeout=20,
        cwd=str(root),
        env=env,
    )
    assert completed.returncode == 0, completed.stderr
    rows = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
    replies = {row.get("id"): row for row in rows if "id" in row}
    assert replies[1]["ok"] is True
    assert replies[2]["ok"] is True
    assert "interfaces" in replies[2]
