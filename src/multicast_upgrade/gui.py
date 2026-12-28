"""Tkinter desktop application for the ONU multicast upgrade tool."""

from __future__ import annotations

import logging
import os
import queue
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Dict, List, Optional, Tuple

from . import __version__
from .communication import DeviceEvent, DeviceState, MulticastSession
from .firmware import FirmwareInfo, load_firmware, packet_type_for_flags
from .gui_panels import MainView
from .gui_theme import (
    BG, DANGER, FAILED_SET, MUTED, NEUTRAL, PRIMARY, SUCCESS,
    SUCCESS_SET, WARNING, format_size, sanitize_text, status_color,
    status_title,
)
from .gui_widgets import setup_styles
from .interfaces import (
    InterfaceInfo, collect_interfaces, has_raw_access, raw_access_help,
)
from .protocol import DeviceStatus

TICK_MS = 1000
PUMP_MS = 80


class _QueueLogHandler(logging.Handler):
    def __init__(self, events: "queue.Queue[Tuple]", generation: int) -> None:
        super().__init__()
        self.events = events
        self.generation = generation
        self.setFormatter(logging.Formatter("%(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = self.format(record)
        except Exception:
            return
        if record.levelno >= logging.ERROR:
            level = "error"
        elif record.levelno >= logging.WARNING:
            level = "warning"
        else:
            level = "info"
        self.events.put(("log", self.generation, message, level))


class MulticastUpgradeApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.events: "queue.Queue[Tuple]" = queue.Queue()
        self.interfaces: List[InterfaceInfo] = []
        self.session: Optional[MulticastSession] = None
        self.bound_interface: Optional[InterfaceInfo] = None
        self.firmware: Optional[FirmwareInfo] = None
        self.devices: Dict[str, DeviceState] = {}
        self._generation = 0
        self._running = False
        self._closing = False
        self._discovery_ready_logged = False
        self._all_success_announced = False
        self._send_started_at = 0.0
        self._last_send_pct_logged = -1
        self._last_error: Optional[Tuple[str, float]] = None
        self._pump_after: Optional[str] = None
        self._tick_after: Optional[str] = None
        self._active_logger: Optional[logging.Logger] = None
        self._active_handler: Optional[_QueueLogHandler] = None

        self.root.title("Multicast Upgrade Tool")
        self.root.configure(bg=BG)
        self.root.geometry("1380x900")
        self.root.minsize(1200, 820)
        setup_styles(self.root)

        callbacks = {
            "bind": self._bind_interface,
            "refresh": self._refresh_interfaces_clicked,
            "browse": self._browse_package,
            "start": self._start_operation,
            "stop": self._stop_operation,
            "mode": self._mode_changed,
            "clear_log": self._clear_log,
        }
        self.view = MainView(self.root, callbacks)
        self.view.set_header_status("Idle", "idle")

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Command-q>", lambda _e: self._on_close())
        try:
            self.root.createcommand("tk::mac::Quit", self._on_close)
        except tk.TclError:
            pass

        self._refresh_interfaces(initial=True, write_log=False)
        if has_raw_access():
            self._log(
                f"Multicast Upgrade Tool v{__version__} ready. "
                "Select a wired Ethernet interface and click Bind Interface.",
                "info",
            )
        else:
            self._log(
                "Raw packet access is unavailable. Run with sudo or grant BPF "
                "access before binding an interface.",
                "warning",
            )
        self._schedule_pump()
        self._schedule_tick()

    # ------------------------------------------------------------ utilities
    def _log(self, message: str, level: str = "info") -> None:
        self.view.append_log(message, level)

    def _schedule_pump(self) -> None:
        self._pump_after = self.root.after(PUMP_MS, self._pump_events)

    def _schedule_tick(self) -> None:
        self._tick_after = self.root.after(TICK_MS, self._tick)

    def _clear_log(self) -> None:
        self.view.clear_log()

    def _interface_label(self, iface: InterfaceInfo) -> str:
        description = iface.description or ("Wi-Fi" if iface.is_wifi else "Ethernet")
        parts = [iface.name, description]
        if iface.is_wifi:
            parts.append("Wi-Fi")
        elif iface.is_up is False:
            parts.append("link down")
        elif iface.ip:
            parts.append(iface.ip)
        return " · ".join(parts)

    def _selected_interface(self) -> Optional[InterfaceInfo]:
        index = self.view.selected_interface_index()
        if 0 <= index < len(self.interfaces):
            return self.interfaces[index]
        return None

    def _refresh_interfaces_clicked(self) -> None:
        if self._running:
            return
        self._refresh_interfaces(initial=False, write_log=True)

    def _refresh_interfaces(self, *, initial: bool, write_log: bool) -> None:
        previous = self._selected_interface()
        if previous is None and self.bound_interface is not None:
            previous = self.bound_interface
        previous_name = previous.name if previous is not None else None
        self.interfaces = collect_interfaces()
        labels = [self._interface_label(iface) for iface in self.interfaces]
        selected = 0
        if self.interfaces:
            if previous_name:
                for index, iface in enumerate(self.interfaces):
                    if iface.name == previous_name:
                        selected = index
                        break
            else:
                for index, iface in enumerate(self.interfaces):
                    if not iface.is_wifi:
                        selected = index
                        break
        self.view.set_interfaces(labels, selected)
        if write_log:
            self._log(
                f"Interface list refreshed ({len(self.interfaces)} interface(s) found).",
                "info",
            )

    def _new_session_logger(self, generation: int) -> Tuple[logging.Logger, _QueueLogHandler]:
        logger = logging.getLogger(f"multicast_upgrade.gui_session.{generation}")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        for existing in list(logger.handlers):
            logger.removeHandler(existing)
        handler = _QueueLogHandler(self.events, generation)
        logger.addHandler(handler)
        return logger, handler

    def _teardown_session(self) -> None:
        session = self.session
        self.session = None
        if session is not None:
            try:
                session.stop_sending(wait=True)
            except Exception:
                pass
            try:
                session.stop_discovery(wait=True)
            except Exception:
                pass
        if self._active_logger is not None and self._active_handler is not None:
            self._active_logger.removeHandler(self._active_handler)
        self._active_logger = None
        self._active_handler = None

    # -------------------------------------------------------------- binding
    def _bind_interface(self) -> None:
        if self._running:
            return
        iface = self._selected_interface()
        if iface is None:
            messagebox.showwarning(
                "Warning", "Please select a network interface first.", parent=self.root
            )
            return
        if not has_raw_access():
            self._log(f"Raw packet access unavailable: {raw_access_help()}", "error")
            messagebox.showerror("Raw packet access required", raw_access_help(), parent=self.root)
            return

        self._teardown_session()
        self._generation += 1
        generation = self._generation
        logger, handler = self._new_session_logger(generation)
        restore_flag = self.view.reset_selected
        upgrade_flag = self.view.upgrade_selected
        session = MulticastSession(
            iface,
            restore_flag=restore_flag,
            upgrade_flag=upgrade_flag,
            logger=logger,
            on_device_update=lambda event, g=generation: self.events.put(("device", g, event)),
            on_upgrade_progress=lambda info, g=generation: self.events.put(("send_progress", g, info)),
            on_error=lambda exc, g=generation: self.events.put(("error", g, exc)),
        )
        self.session = session
        self.bound_interface = iface
        self._active_logger = logger
        self._active_handler = handler
        self._discovery_ready_logged = False
        self._all_success_announced = False
        self.devices = {}
        self.view.table.clear()
        self.view.update_stats([])
        self._refresh_all_progress()

        self.view.set_bound(f"Binding {iface.name} ({iface.mac})...", PRIMARY)
        self.view.set_discovery_state(f"Discovery: binding {iface.name}...", PRIMARY)
        self.view.set_header_status("Binding...", "scanning")
        self._log(f"Binding interface {iface.name} ({iface.mac})...", "info")
        if iface.is_wifi:
            self._log(
                f"Warning: {iface.name} is a Wi-Fi interface; raw EtherType 0x88be "
                "frames usually do not pass over Wi-Fi. Use a wired adapter.",
                "warning",
            )
        if iface.is_up is False:
            self._log(
                f"Warning: {iface.name} link is not active (cable disconnected?).",
                "warning",
            )
        try:
            session.start_discovery()
        except Exception as exc:
            self._handle_error(generation, exc)

    # ------------------------------------------------------------- package
    def _browse_package(self) -> None:
        if self._running:
            return
        initial_dir = os.path.dirname(self.firmware.path) if self.firmware else os.path.expanduser("~")
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Select Upgrade Package",
            initialdir=initial_dir,
            filetypes=[
                ("Firmware packages", "*.tar *.tar.gz *.tgz *.tar.bz2 *.bin *.img *.fw *.zip"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        try:
            firmware = load_firmware(path)
        except (OSError, ValueError) as exc:
            self._log(f"Error reading package: {exc}", "error")
            messagebox.showerror("Error reading package", str(exc), parent=self.root)
            return
        self.firmware = firmware
        self.view.update_package(firmware)
        self._refresh_all_progress()
        self._log(
            f"Selected package: {firmware.name} · {format_size(firmware.size)} "
            f"({firmware.size} bytes) · type {firmware.file_type}",
            "success",
        )
        self._log(
            f"Package details: version {firmware.version} · "
            f"{firmware.total_chunks} pieces (1024-byte chunks) · "
            f"CRC32 0x{firmware.crc32:08x}",
            "info",
        )
        self._log(f"MD5: {firmware.md5}", "info")

    # ------------------------------------------------------------- operation
    def _mode_changed(self) -> None:
        if self._running:
            return
        session = self.session
        if session is not None:
            session.set_operation_mode(
                self.view.reset_selected, self.view.upgrade_selected
            )
            self._sync_devices_from_session()

    def _sync_devices_from_session(self) -> None:
        session = self.session
        if session is None:
            return
        snapshot = session.devices_snapshot()
        self.devices = {device.mac: device for device in snapshot}
        for device in snapshot:
            self.view.table.update_device(device)
            self._update_row_progress(device)
        self.view.update_stats(snapshot)
        self._refresh_header_idle()

    def _refresh_header_idle(self) -> None:
        if self._running:
            return
        if self.session is not None and self.session.discovery_ready.is_set() and self.session.is_discovering:
            self.view.set_header_status("Scanning", "scanning")
        else:
            self.view.set_header_status("Idle", "idle")

    def _start_operation(self) -> None:
        if self._running:
            return
        upgrade = self.view.upgrade_selected
        reset = self.view.reset_selected
        if not upgrade and not reset:
            self._log("Please select at least one option: Upgrade and/or Reset to Factory.", "warning")
            messagebox.showwarning(
                "Warning", "Please select at least one option: Upgrade and/or Reset to Factory.",
                parent=self.root,
            )
            return
        if self.bound_interface is None or self.session is None:
            self._log("No network interface is bound. Bind an interface first.", "warning")
            messagebox.showwarning(
                "Warning", "Please bind a network interface first.", parent=self.root
            )
            return
        if upgrade and self.firmware is None:
            self._log("No upgrade package selected. Click Browse... to choose a package.", "warning")
            messagebox.showwarning(
                "Warning", "Please select an upgrade package first.", parent=self.root
            )
            return
        if not has_raw_access():
            self._log(f"Raw packet access unavailable: {raw_access_help()}", "error")
            messagebox.showerror("Raw packet access required", raw_access_help(), parent=self.root)
            return

        session = self.session
        firmware = self.firmware if upgrade else None
        self._send_started_at = time.monotonic()
        self._last_send_pct_logged = -1
        self._all_success_announced = False
        try:
            session.set_operation_mode(reset, upgrade)
            if not session.is_discovering:
                started_discovery = session.start_discovery()
                if not started_discovery:
                    raise RuntimeError("Device discovery could not be started")
                self._discovery_ready_logged = False
            started = session.start_sending(firmware)
        except Exception as exc:
            self._handle_error(self._generation, exc)
            return
        if not started:
            message = "The sender is already running. Stop it and try again."
            self._log(message, "error")
            messagebox.showerror("Error", message, parent=self.root)
            return

        self._running = True
        self.view.set_running(True)
        self.view.set_send_progress("Starting transmission...")
        self.view.set_header_status("Sending · 0%", "running")
        if firmware is None:
            self.view.set_header_status("Sending reset...", "running")
        packet_type = packet_type_for_flags(reset, upgrade)
        if upgrade and reset:
            mode_text = "Restore factory defaults + firmware upgrade"
        elif upgrade:
            mode_text = "Firmware upgrade"
        else:
            mode_text = "Factory reset"
        self._log(
            f"Started {mode_text} on {self.bound_interface.name} "
            f"(packet type 0x{packet_type:02x}).",
            "success",
        )
        if firmware is not None:
            self._log(
                f"Transmitting {firmware.name}: {format_size(firmware.size)} · "
                f"{firmware.total_chunks} pieces · CRC32 0x{firmware.crc32:08x}",
                "info",
            )

    def _stop_operation(self) -> None:
        if not self._running or self.session is None:
            return
        session = self.session
        self._running = False
        try:
            session.stop_sending(wait=True)
        except Exception as exc:
            self._log(f"Error stopping sender: {exc}", "error")
        self.view.set_running(False)
        self.view.set_send_progress("")
        self._log("Operation stopped.", "info")
        if session.discovery_ready.is_set() and session.is_discovering:
            self.view.set_discovery_state("Discovery: listening", SUCCESS)
            self.view.set_header_status("Scanning", "scanning")
        else:
            self.view.set_header_status("Idle", "idle")

    # ------------------------------------------------------------ table/progress
    def _progress_color(self, status: DeviceStatus) -> str:
        if status in SUCCESS_SET:
            return SUCCESS
        if status in FAILED_SET:
            return DANGER
        if status == DeviceStatus.UPGRADE_TIMEOUT:
            return WARNING
        if status in {
            DeviceStatus.UPGRADING, DeviceStatus.RESTORING_FACTORY,
            DeviceStatus.STATUS_TRANSMITTING, DeviceStatus.STATUS_TRANSMITTING_DONE,
        }:
            return "#2F74D8"
        return NEUTRAL

    def _update_row_progress(self, device: DeviceState) -> None:
        total = self.firmware.total_chunks if self.firmware is not None else 0
        if total > 0:
            fraction = min(1.0, device.received_blocks / float(total))
            text = f"{min(100, int(device.received_blocks * 100 / total))}%"
        else:
            fraction = 0.0
            text = "--"
        color = self._progress_color(device.status)
        self.view.table.set_progress_map({device.mac: (fraction, color, text)})

    def _refresh_all_progress(self) -> None:
        for device in self.devices.values():
            self._update_row_progress(device)

    # ------------------------------------------------------------- events
    def _pump_events(self) -> None:
        if self._closing:
            return
        processed = 0
        while processed < 250:
            try:
                item = self.events.get_nowait()
            except queue.Empty:
                break
            processed += 1
            kind = item[0]
            generation = item[1]
            if generation != self._generation:
                continue
            if kind == "device":
                self._handle_device_event(item[2])
            elif kind == "send_progress":
                self._handle_send_progress(item[2])
            elif kind == "error":
                self._handle_error(generation, item[2])
            elif kind == "log":
                self._log(item[2], item[3])
        self._schedule_pump()

    def _handle_device_event(self, event: DeviceEvent) -> None:
        device = event.device
        self.devices[device.mac] = device
        self.view.table.update_device(device)
        self._update_row_progress(device)
        self.view.update_stats(list(self.devices.values()))
        sn = sanitize_text(device.sn, "Unknown")
        if event.kind == "discovered":
            self._log(
                f"New device discovered: SN={sn} · MAC={device.mac} · "
                f"status {status_title(device.status)}",
                "success",
            )
        elif event.kind == "timeout":
            timeout = self.session.device_timeout if self.session is not None else 30.0
            self._log(
                f"Device timeout: SN={sn} · MAC={device.mac} "
                f"(no status frame for {timeout:.0f}s)",
                "error",
            )
        elif event.kind == "changed" and event.previous_status is not None:
            level = "info"
            if device.status in SUCCESS_SET:
                level = "success"
            elif device.status in FAILED_SET or device.status == DeviceStatus.UPGRADE_TIMEOUT:
                level = "error"
            self._log(
                f"{device.mac} ({sn}): {status_title(event.previous_status)} → "
                f"{status_title(device.status)} · blocks {device.received_blocks}",
                level,
            )

    def _handle_send_progress(self, info: Dict[str, int]) -> None:
        if not self._running:
            return
        percentage = int(info.get("percentage", 0))
        chunk = int(info.get("chunk_num", 0))
        total = int(info.get("total_chunks", 0))
        self.view.set_send_progress(f"Sending pass {percentage}% · chunk {chunk}/{total}")
        self.view.set_header_status(f"Sending · {percentage}%", "running")
        if chunk <= 1:
            self._last_send_pct_logged = -1
        if percentage >= self._last_send_pct_logged + 25 or (
            percentage == 100 and self._last_send_pct_logged < 100
        ):
            self._last_send_pct_logged = percentage
            self._log(
                f"Sending pass progress: {percentage}% (chunk {chunk}/{total})",
                "info",
            )

    def _handle_error(self, generation: int, exc: BaseException) -> None:
        if generation != self._generation:
            return
        message = str(exc) or exc.__class__.__name__
        now = time.monotonic()
        self._log(f"Error: {message}", "error")
        if self._running:
            self._running = False
            self.view.set_running(False)
            self.view.set_send_progress("")
            if self.session is not None:
                try:
                    self.session.stop_sending(wait=False)
                except Exception:
                    pass
        still_listening = bool(
            self.session is not None
            and self.session.discovery_ready.is_set()
            and self.session.is_discovering
        )
        if still_listening:
            self.view.set_discovery_state("Discovery: listening", SUCCESS)
            self.view.set_header_status("Scanning", "scanning")
        else:
            self._teardown_session()
            self._generation += 1
            self.bound_interface = None
            self.view.set_bound("Not bound · last attempt failed", DANGER)
            self.view.set_discovery_state("Discovery: error", DANGER)
            self.view.set_header_status("Error", "error")
        duplicate = (
            self._last_error is not None
            and self._last_error[0] == message
            and now - self._last_error[1] < 2.0
        )
        self._last_error = (message, now)
        if not duplicate:
            messagebox.showerror("Error", message, parent=self.root)

    def _tick(self) -> None:
        if self._closing:
            return
        try:
            session = self.session
            if session is not None:
                if not self._discovery_ready_logged and session.discovery_ready.is_set():
                    self._discovery_ready_logged = True
                    iface = self.bound_interface or session.interface
                    self.view.set_bound(
                        f"Bound: {iface.name} · {iface.mac}", SUCCESS
                    )
                    self.view.set_discovery_state(
                        f"Discovery: listening on {iface.name}", SUCCESS
                    )
                    self.view.set_header_status("Scanning", "scanning")
                    self._log(
                        f"Interface {iface.name} bound. Listening for ONU status replies "
                        f"(filter: ether proto 0x88be and ether dst host {session.src_mac}).",
                        "success",
                    )
                if session.discovery_ready.is_set() and session.is_discovering:
                    session.check_timeouts()
                if self._running:
                    if (
                        not self._all_success_announced
                        and self.devices
                        and session.all_devices_succeeded()
                    ):
                        self._all_success_announced = True
                        self._log(
                            "All tracked devices report success. Click Stop when you are done.",
                            "success",
                        )
                    if not self.view.upgrade_selected:
                        elapsed = int(time.monotonic() - self._send_started_at)
                        self.view.set_send_progress(
                            f"Sending reset packets... {elapsed // 60:02d}:{elapsed % 60:02d}"
                        )
        finally:
            self._schedule_tick()

    # --------------------------------------------------------------- closing
    def _on_close(self) -> None:
        if self._closing:
            return
        if self._running:
            quit_now = messagebox.askyesno(
                "Quit", "An operation is in progress. Stop it and quit?",
                parent=self.root,
            )
            if not quit_now:
                return
        self._closing = True
        try:
            if self._pump_after is not None:
                self.root.after_cancel(self._pump_after)
            if self._tick_after is not None:
                self.root.after_cancel(self._tick_after)
        except tk.TclError:
            pass
        self._running = False
        self._teardown_session()
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def run_gui() -> int:
    """Launch the desktop GUI. Returns a process exit code."""
    try:
        root = tk.Tk()
    except Exception as exc:
        print(
            "Error: cannot start the graphical interface "
            f"({exc}). Tkinter is required; on macOS use the python.org "
            "or Homebrew python-tk build.",
            file=sys.stderr,
        )
        return 1
    MulticastUpgradeApp(root)
    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass
    return 0
