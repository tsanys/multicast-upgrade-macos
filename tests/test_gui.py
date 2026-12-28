"""Tests for GUI presentation helpers and the Tkinter main window."""

from __future__ import annotations

import hashlib

import pytest

from multicast_upgrade.communication import DeviceState
from multicast_upgrade.firmware import FirmwareInfo
from multicast_upgrade.protocol import DeviceStatus
from multicast_upgrade.gui_theme import (
    format_size,
    sanitize_text,
    status_title,
    truncate_middle,
)


def test_format_size():
    assert format_size(0) == "0 B"
    assert format_size(512) == "512 B"
    assert format_size(1024) == "1.00 KB"
    assert format_size(30720) == "30.00 KB"
    assert format_size(10 * 1024 * 1024) == "10.00 MB"


def test_status_title_and_helpers():
    assert status_title(DeviceStatus.UPGRADE_SUCCESS) == "Upgrade Success"
    assert status_title(DeviceStatus.RESTORE_FACTORY_FAILED) == "Restore Failed"
    assert sanitize_text("abc\x00def ") == "abc.def"
    assert sanitize_text("") == "-"
    assert truncate_middle("short", 10) == "short"
    assert truncate_middle("abcdefghij", 5) == "ab…ij"


def make_firmware(tmp_path):
    path = tmp_path / "firmware.bin"
    path.write_bytes(b"\x5a" * 2500)
    data = path.read_bytes()
    return FirmwareInfo(
        path=str(path),
        name=path.name,
        size=2500,
        md5=hashlib.md5(data).hexdigest(),
        crc32=0x12345678,
        version="1.2.3",
        file_type="Preset",
        data=data,
    )


def test_package_details_and_mode_hint(tmp_path, monkeypatch):
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except Exception as exc:  # no display / Tk not installed
        pytest.skip(f"Tk unavailable: {exc}")
    root.withdraw()
    from multicast_upgrade import gui as gui_module
    from multicast_upgrade.gui import MulticastUpgradeApp

    firmware = make_firmware(tmp_path)
    monkeypatch.setattr(
        gui_module.filedialog, "askopenfilename", lambda **kwargs: firmware.path
    )
    app = MulticastUpgradeApp(root)
    try:
        root.update_idletasks()
        app._browse_package()
        labels = app.view.pkg_labels
        assert labels["name"].cget("text") == "firmware.bin"
        assert labels["md5"].cget("text") == firmware.md5
        assert labels["size"].cget("text") == "2.44 KB"
        assert labels["type"].cget("text") == "Preset"
        assert labels["total_pieces"].cget("text") == "3"

        view = app.view
        view.upgrade_var.set(True)
        view._on_mode_toggle()
        assert "0x04" in view.mode_hint.cget("text")

        view.reset_var.set(True)
        view._on_mode_toggle()
        assert "0x14" in view.mode_hint.cget("text")

        view.upgrade_var.set(False)
        view._on_mode_toggle()
        assert "0x10" in view.mode_hint.cget("text")

        view.reset_var.set(False)
        view._on_mode_toggle()
        assert "Select Upgrade" in view.mode_hint.cget("text")
    finally:
        app._on_close()


def test_device_table_and_statistics():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except Exception as exc:
        pytest.skip(f"Tk unavailable: {exc}")
    root.withdraw()
    from multicast_upgrade.gui import MulticastUpgradeApp

    app = MulticastUpgradeApp(root)
    try:
        view = app.view
        devices = [
            DeviceState("aa:bb:cc:dd:ee:01", "SN-ONE", DeviceStatus.UPGRADE_SUCCESS, 5, 10),
            DeviceState("aa:bb:cc:dd:ee:02", "SN-TWO", DeviceStatus.UPGRADE_FAILED, 4, 2),
            DeviceState("aa:bb:cc:dd:ee:03", "SN-THREE", DeviceStatus.UPGRADING, 3, 5),
            DeviceState("aa:bb:cc:dd:ee:04", "SN-FOUR", DeviceStatus.UPGRADE_TIMEOUT, 3, 5),
        ]
        for device in devices:
            view.table.update_device(device)
        view.update_stats(devices)
        values = {key: tile.value_label.cget("text") for key, tile in view.stat_tiles.items()}
        assert values == {
            "total": "4", "success": "1", "failed": "1", "upgrading": "1", "timeout": "1",
        }
        assert len(view.table._rows) == 4
        assert view.table._rows["aa:bb:cc:dd:ee:01"].status_label.cget("text") == "Upgrade Success"
        assert view.table._rows["aa:bb:cc:dd:ee:03"].status_label.cget("text") == "Upgrading"

        view.table.clear()
        assert len(view.table._rows) == 0
        view.update_stats([])
        assert view.stat_tiles["total"].value_label.cget("text") == "0"
    finally:
        app._on_close()
