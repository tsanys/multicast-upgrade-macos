"""JSON-lines IPC backend used by the native SwiftUI front-end.

The front-end launches the bundled Python executable with ``serve`` and
exchanges one JSON object per line over stdin/stdout:

* requests carry an ``id`` and a ``cmd`` plus optional parameters;
* replies carry the same ``id``, ``ok`` and either result fields or ``error``;
* asynchronous events carry ``event`` and no ``id``.

All output is line-delimited JSON on stdout; nothing else may be written
there. Log messages are forwarded as ``log`` events instead.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import sys
import threading
import time
from typing import Any, Callable, Dict, IO, List, Optional

from . import __version__
from .communication import DeviceEvent, DeviceState, MulticastSession
from .firmware import FirmwareInfo, load_firmware, packet_type_for_flags
from .gala import (
    GALA_IMAGEBIN,
    GALA_BOOTBASE,
    GALA_DEFAULT_INTERVAL,
    GALA_EXTRA,
    GalaFile,
    GalaSender,
    load_gala_file,
)
from .interfaces import (
    InterfaceInfo,
    collect_interfaces,
    has_raw_access,
    raw_access_help,
    resolve_interface,
)
from .protocol import DeviceStatus, status_label

RequestHandler = Callable[[Dict[str, Any]], Dict[str, Any]]


def _device_to_dict(device: DeviceState) -> Dict[str, Any]:
    return {
        "mac": device.mac,
        "sn": device.sn,
        "status": device.status.value,
        "status_label": status_label(device.status),
        "onu_status": device.onu_status,
        "received_blocks": device.received_blocks,
        "last_seen": device.last_seen,
    }


def _interface_to_dict(interface: InterfaceInfo) -> Dict[str, Any]:
    return interface.as_dict()


def _firmware_to_dict(firmware: FirmwareInfo) -> Dict[str, Any]:
    return {
        "path": firmware.path,
        "name": firmware.name,
        "size": firmware.size,
        "version": firmware.version,
        "file_type": firmware.file_type,
        "md5": firmware.md5,
        "crc32": firmware.crc32,
        "total_chunks": firmware.total_chunks,
        "chunk_size": firmware.chunk_size,
    }


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _as_float(value: Any, default: float, *, name: str) -> float:
    if value is None or value == "":
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {name}: {value!r}") from exc
    return parsed


def _as_int(value: Any, default: int, *, name: str) -> int:
    if value is None or value == "":
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {name}: {value!r}") from exc
    return parsed


def _require_str(args: Dict[str, Any], key: str, *, label: Optional[str] = None) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing required parameter: {label or key}")
    return value.strip()


def _optional_str(args: Dict[str, Any], key: str) -> str:
    value = args.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"Invalid {key}: expected string")
    return value.strip()


class _EventLogHandler(logging.Handler):
    def __init__(
        self, emit: Callable[[str, str, str], None], scope: str
    ) -> None:
        super().__init__()
        self._emit_event = emit
        self._scope = scope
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
        self._emit_event(level, message, self._scope)


class BackendServer:
    """Process JSON-lines requests until stdin closes."""

    def __init__(
        self,
        infile: IO[str],
        outfile: IO[str],
        *,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.infile = infile
        self.outfile = outfile
        self._out_lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._logger = logger or logging.getLogger("multicast_upgrade.ipc")
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False
        self._gala: Optional[GalaSender] = None
        self._gala_last: Dict[str, Any] = {}
        self._gala_interface = ""
        self._session: Optional[MulticastSession] = None
        self._session_interface: Optional[InterfaceInfo] = None
        self._session_generation = 0
        self._monitor_stop = threading.Event()
        self._monitor_thread: Optional[threading.Thread] = None
        self._monitor_sending = False
        self._monitor_sender_error: Optional[str] = None
        self._last_log_message = ""
        self._last_log_time = 0.0
        self._closing = False
        self._cleaned_up = False
        self._running = True
        self._handlers: Dict[str, RequestHandler] = {
            "ping": self._cmd_ping,
            "interfaces": self._cmd_interfaces,
            "firmware_inspect": self._cmd_firmware_inspect,
            "gala_start": self._cmd_gala_start,
            "gala_stop": self._cmd_gala_stop,
            "gala_status": self._cmd_gala_status,
            "legacy_bind": self._cmd_legacy_bind,
            "legacy_unbind": self._cmd_legacy_unbind,
            "legacy_start": self._cmd_legacy_start,
            "legacy_stop": self._cmd_legacy_stop,
            "legacy_set_mode": self._cmd_legacy_set_mode,
            "legacy_set_params": self._cmd_legacy_set_params,
            "legacy_snapshot": self._cmd_legacy_snapshot,
            "quit": self._cmd_quit,
        }

    # ------------------------------------------------------------- transport
    def _send(self, payload: Dict[str, Any]) -> None:
        line = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        with self._out_lock:
            try:
                self.outfile.write(line + "\n")
                self.outfile.flush()
            except (BrokenPipeError, ValueError, OSError):
                self._closing = True

    def emit(self, event: str, **fields: Any) -> None:
        payload: Dict[str, Any] = {"event": event}
        payload.update(fields)
        self._send(payload)

    def emit_log(self, level: str, message: str, scope: str = "app") -> None:
        if not message:
            return
        # Collapse duplicate log bursts from threaded loops.
        now = time.monotonic()
        if (
            message == self._last_log_message
            and now - self._last_log_time < 0.5
        ):
            return
        self._last_log_message = message
        self._last_log_time = now
        self.emit("log", level=level, message=message, scope=scope)

    def log(self, message: str, level: str = "info", scope: str = "app") -> None:
        self.emit_log(level, message, scope=scope)

    def _make_logger(
        self, name: str, *, scope: str, quiet: bool = False
    ) -> logging.Logger:
        logger = logging.getLogger(name)
        logger.setLevel(logging.INFO)
        logger.propagate = False
        for existing in list(logger.handlers):
            logger.removeHandler(existing)
        if not quiet:
            logger.addHandler(
                _EventLogHandler(
                    lambda level, message, log_scope: self.emit_log(
                        level, message, scope=log_scope
                    ),
                    scope,
                )
            )
        return logger

    # ---------------------------------------------------------------- server
    def serve_forever(self) -> int:
        try:
            for raw_line in self.infile:
                if self._closing:
                    break
                line = raw_line.strip()
                if not line:
                    continue
                self.handle_line(line)
                if not self._running:
                    break
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()
        return 0

    def handle_line(self, line: str) -> Optional[Dict[str, Any]]:
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            self._send(
                {"ok": False, "error": f"Invalid JSON: {exc}", "id": None}
            )
            return None
        if not isinstance(request, dict):
            self._send(
                {
                    "ok": False,
                    "error": "Request must be a JSON object",
                    "id": None,
                }
            )
            return None
        return self.handle_request(request)

    def handle_request(self, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        request_id = request.get("id")
        command = request.get("cmd") or request.get("command")
        if not isinstance(command, str) or not command:
            reply = {
                "id": request_id,
                "ok": False,
                "error": "Missing command ('cmd')",
            }
            self._send(reply)
            return reply
        handler = self._handlers.get(command)
        if handler is None:
            reply = {
                "id": request_id,
                "ok": False,
                "error": f"Unknown command: {command}",
            }
            self._send(reply)
            return reply
        try:
            result = handler(request) or {}
            reply = {"id": request_id, "ok": True}
            reply.update(result)
        except Exception as exc:  # surface user-facing errors
            reply = {
                "id": request_id,
                "ok": False,
                "error": str(exc) or exc.__class__.__name__,
            }
        self._send(reply)
        return reply

    # ------------------------------------------------------------- lifecycle
    def shutdown(self) -> None:
        self._closing = True
        self._running = False
        if self._cleaned_up:
            return
        self._cleaned_up = True
        try:
            self._stop_gala(wait=True)
        except Exception:
            self._logger.debug("Error stopping Gala on shutdown", exc_info=True)
        try:
            self._teardown_legacy()
        except Exception:
            self._logger.debug("Error tearing down legacy session", exc_info=True)

    # ------------------------------------------------------------------- ping
    def _cmd_ping(self, _request: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "version": __version__,
            "gala": {
                "multicast_address": "225.0.0.0",
                "destination_port": 9999,
                "source_port": 999,
                "frame_size": 1062,
                "chunk_size": 1024,
                "ttl": 2,
            },
        }

    def _cmd_interfaces(self, _request: Dict[str, Any]) -> Dict[str, Any]:
        try:
            interfaces = collect_interfaces()
        except Exception as exc:
            self._logger.warning("Interface enumeration failed: %s", exc)
            interfaces = []
        raw_ok = has_raw_access()
        return {
            "interfaces": [_interface_to_dict(item) for item in interfaces],
            "raw_access": raw_ok,
            "raw_access_help": "" if raw_ok else raw_access_help(),
        }

    def _cmd_firmware_inspect(self, request: Dict[str, Any]) -> Dict[str, Any]:
        path = _require_str(request, "path", label="firmware file")
        try:
            firmware = load_firmware(path)
        except (OSError, ValueError) as exc:
            raise ValueError(f"Error reading package: {exc}") from exc
        return {"firmware": _firmware_to_dict(firmware)}

    def _cmd_quit(self, _request: Dict[str, Any]) -> Dict[str, Any]:
        self._running = False
        self._closing = True
        return {"bye": True}

    # ------------------------------------------------------------------- gala
    def _gala_snapshot(self) -> Dict[str, Any]:
        with self._state_lock:
            sender = self._gala
            interface = self._gala_interface
            last = dict(self._gala_last)
        if sender is not None:
            snapshot = sender.snapshot()
            snapshot["running"] = sender.is_running
            snapshot["interface"] = interface
            return snapshot
        if last:
            last.setdefault("running", False)
            last.setdefault("interface", interface)
            return last
        return {"running": False, "interface": interface, "packets": 0, "payload_bytes": 0}

    def _cmd_gala_start(self, request: Dict[str, Any]) -> Dict[str, Any]:
        local_ip = _optional_str(request, "local_ip")
        interface_name = _optional_str(request, "interface")
        interval = _as_float(
            request.get("interval"), GALA_DEFAULT_INTERVAL, name="interval"
        )
        if interval < 0:
            raise ValueError("interval must be 0 or greater")

        if not local_ip:
            if not interface_name:
                raise ValueError(
                    "Select a network interface or provide a local IPv4 address"
                )
            try:
                iface = resolve_interface(interface_name)
            except ValueError as exc:
                raise ValueError(str(exc)) from exc
            addresses = iface.ipv4_addresses()
            if not addresses:
                raise ValueError(
                    f"Interface {interface_name} has no IPv4 address; "
                    "assign one or use a wired interface with an IP address"
                )
            local_ip = addresses[0]
        try:
            ipaddress.IPv4Address(local_ip)
        except ValueError as exc:
            raise ValueError(f"Invalid local IPv4 address: {local_ip!r}") from exc

        files: List[GalaFile] = []
        for key, kind in (
            ("bootbase", GALA_BOOTBASE),
            ("imagebin", GALA_IMAGEBIN),
            ("extra", GALA_EXTRA),
        ):
            path = _optional_str(request, key)
            if path:
                files.append(load_gala_file(kind, path))
        if not files:
            raise ValueError(
                "Select at least one file (BootBase or ImageBin) before starting"
            )

        with self._state_lock:
            existing = self._gala
            if existing is not None and existing.is_running:
                raise RuntimeError("Gala sender is already running")
            generation = self._session_generation
            logger = self._make_logger(
                f"multicast_upgrade.ipc_gala.{time.time_ns()}", scope="gala"
            )
            sender = GalaSender(
                files,
                local_ip=local_ip,
                interface=interface_name,
                interval=interval,
                logger=logger,
                on_progress=lambda snapshot, g=generation: self._emit_gala_progress(
                    snapshot
                ),
                on_state=lambda running, g=generation: self._emit_gala_state(running),
                on_error=lambda exc, g=generation: self.emit(
                    "gala_error", message=str(exc) or exc.__class__.__name__
                ),
            )
            self._gala = sender
            self._gala_interface = interface_name
            self._gala_last = {}
        try:
            started = sender.start()
            if not started:
                raise RuntimeError("Gala sender is already running")
        except Exception:
            with self._state_lock:
                if self._gala is sender:
                    self._gala = None
            raise
        snapshot = sender.snapshot()
        snapshot["running"] = sender.is_running
        snapshot["interface"] = interface_name
        snapshot["files"] = [
            {
                "key": item.kind.key,
                "label": item.kind.label,
                "name": item.name,
                "path": item.path,
                "size": item.size,
                "type": item.kind.file_type,
                "mask_bit": item.kind.mask_bit,
            }
            for item in sender.files
        ]
        with self._state_lock:
            self._gala_last = dict(snapshot)
        return snapshot

    def _emit_gala_progress(self, snapshot: Dict[str, Any]) -> None:
        with self._state_lock:
            sender = self._gala
            interface = self._gala_interface
            if sender is not None:
                self._gala_last = dict(snapshot)
            elif self._gala_last:
                snapshot = dict(self._gala_last)
        payload = dict(snapshot)
        payload["running"] = bool(sender is not None and sender.is_running)
        payload["interface"] = interface
        self.emit("gala_progress", **payload)

    def _emit_gala_state(self, running: bool) -> None:
        payload = self._gala_snapshot()
        payload["running"] = running
        self.emit("gala_state", **payload)

    def _stop_gala(self, wait: bool = True) -> bool:
        with self._state_lock:
            sender = self._gala
        if sender is None:
            return False
        sender.stop(wait=wait)
        with self._state_lock:
            snapshot = sender.snapshot()
            snapshot["running"] = False
            snapshot["interface"] = self._gala_interface
            self._gala_last = dict(snapshot)
            if self._gala is sender:
                self._gala = None
        return True

    def _cmd_gala_stop(self, _request: Dict[str, Any]) -> Dict[str, Any]:
        stopped = self._stop_gala(wait=True)
        snapshot = self._gala_snapshot()
        snapshot["stopped"] = stopped
        return snapshot

    def _cmd_gala_status(self, _request: Dict[str, Any]) -> Dict[str, Any]:
        snapshot = self._gala_snapshot()
        with self._state_lock:
            sender = self._gala
        snapshot["running"] = bool(sender is not None and sender.is_running)
        return snapshot

    # ----------------------------------------------------------------- legacy
    def _teardown_legacy(self) -> None:
        self._monitor_stop.set()
        monitor = self._monitor_thread
        with self._state_lock:
            session = self._session
            self._session = None
            self._session_interface = None
            self._monitor_thread = None
        if session is not None:
            try:
                session.stop_sending(wait=True)
            except Exception:
                pass
            try:
                session.stop_discovery(wait=True)
            except Exception:
                pass
        if (
            monitor is not None
            and monitor is not threading.current_thread()
            and monitor.is_alive()
        ):
            monitor.join(timeout=2.0)

    def _legacy_state(self) -> Dict[str, Any]:
        with self._state_lock:
            session = self._session
            interface = self._session_interface
        if session is None:
            return {
                "bound": False,
                "interface": None,
                "sending": False,
                "discovering": False,
                "ready": False,
                "error": None,
                "all_success": False,
            }
        error = session.error
        return {
            "bound": True,
            "interface": (
                _interface_to_dict(interface) if interface is not None else None
            ),
            "sending": bool(session.is_running),
            "discovering": bool(session.is_discovering),
            "ready": bool(session.discovery_ready.is_set()),
            "error": str(error) if error is not None else None,
            "all_success": bool(session.devices and session.all_devices_succeeded()),
            "mode": {
                "restore": bool(session.restore_default_flag),
                "upgrade": bool(session.upgrade_flag),
            },
        }

    def _emit_legacy_state(self) -> None:
        self.emit("legacy_state", **self._legacy_state())

    def _monitor_legacy(self, session: MulticastSession, generation: int) -> None:
        ready_announced = False
        last_snapshot: Optional[Dict[str, Any]] = None
        while not self._monitor_stop.is_set():
            with self._state_lock:
                if self._session is not session or self._session_generation != generation:
                    break
            if session.discovery_ready.is_set() and not ready_announced:
                ready_announced = True
                state = self._legacy_state()
                self.emit("legacy_ready", **state)
                self.log(
                    f"Interface {session.interface.name} bound. Listening for ONU "
                    f"status replies (filter: ether proto 0x88be and ether dst "
                    f"host {session.src_mac}).",
                    "success",
                    scope="legacy",
                )
            if session.discovery_ready.is_set() and session.is_discovering:
                try:
                    session.check_timeouts()
                except Exception:
                    self._logger.debug("Timeout check failed", exc_info=True)
            state = self._legacy_state()
            # Include a compact state signature so idle loops stay quiet.
            signature = {
                "sending": state["sending"],
                "discovering": state["discovering"],
                "ready": state["ready"],
                "error": state["error"],
                "all_success": state["all_success"],
            }
            if signature != last_snapshot:
                if last_snapshot is not None or state["ready"]:
                    self.emit("legacy_state", **state)
                last_snapshot = signature
            if self._monitor_stop.wait(0.4):
                break

    def _cmd_legacy_bind(self, request: Dict[str, Any]) -> Dict[str, Any]:
        interface_name = _require_str(request, "interface")
        upgrade = _as_bool(request.get("upgrade"), True)
        reset = _as_bool(request.get("reset"), False)
        batch_size = _as_int(request.get("batch_size"), 20, name="batch_size")
        device_timeout = _as_float(
            request.get("device_timeout"), 30.0, name="device_timeout"
        )
        query_interval = _as_float(
            request.get("query_interval"), 1.0, name="query_interval"
        )
        restore_interval = _as_float(
            request.get("restore_interval"), 0.5, name="restore_interval"
        )
        if not 1 <= batch_size <= 999:
            raise ValueError("batch_size must be between 1 and 999")
        if device_timeout <= 0:
            raise ValueError("device_timeout must be greater than 0")
        if query_interval <= 0:
            raise ValueError("query_interval must be greater than 0")
        if restore_interval <= 0:
            raise ValueError("restore_interval must be greater than 0")
        if not has_raw_access():
            raise RuntimeError(raw_access_help())
        interface = resolve_interface(interface_name)

        self._teardown_legacy()
        self._monitor_stop.clear()
        self._session_generation += 1
        generation = self._session_generation
        logger = self._make_logger(
            f"multicast_upgrade.ipc_legacy.{generation}", scope="legacy"
        )
        session = MulticastSession(
            interface,
            restore_flag=reset,
            upgrade_flag=upgrade,
            batch_size=batch_size,
            device_timeout=device_timeout,
            query_interval=query_interval,
            restore_interval=restore_interval,
            logger=logger,
            on_device_update=lambda event, g=generation: self._on_legacy_device(
                event, g
            ),
            on_upgrade_progress=lambda info, g=generation: self.emit(
                "legacy_progress", generation=g, **info
            ),
            on_error=lambda exc, g=generation: self._on_legacy_error(exc, g),
        )
        with self._state_lock:
            self._session = session
            self._session_interface = interface
        if interface.is_wifi:
            self.log(
                f"Warning: {interface.name} is a Wi-Fi interface; raw EtherType "
                "0x88be frames usually do not pass over Wi-Fi. Use a wired adapter.",
                "warning",
                scope="legacy",
            )
        if interface.is_up is False:
            self.log(
                f"Warning: {interface.name} link is not active (cable disconnected?).",
                "warning",
                scope="legacy",
            )
        self.log(
            f"Binding interface {interface.name} ({interface.mac})...",
            "info",
            scope="legacy",
        )
        try:
            session.start_discovery()
        except Exception:
            self._teardown_legacy()
            raise
        monitor = threading.Thread(
            target=self._monitor_legacy,
            args=(session, generation),
            name="ipc-legacy-monitor",
            daemon=True,
        )
        with self._state_lock:
            self._monitor_thread = monitor
        monitor.start()
        state = self._legacy_state()
        state["generation"] = generation
        return state

    def _on_legacy_device(self, event: DeviceEvent, generation: int) -> None:
        with self._state_lock:
            if self._session_generation != generation:
                return
        device = event.device
        payload = {
            "generation": generation,
            "kind": event.kind,
            "device": _device_to_dict(device),
            "previous_status": (
                event.previous_status.value
                if event.previous_status is not None
                else None
            ),
            "previous_label": (
                status_label(event.previous_status)
                if event.previous_status is not None
                else None
            ),
            "devices": [
                _device_to_dict(item)
                for item in (
                    self._session.devices_snapshot()
                    if self._session is not None
                    else []
                )
            ],
        }
        self.emit("legacy_device", **payload)

    def _on_legacy_error(self, exc: BaseException, generation: int) -> None:
        with self._state_lock:
            if self._session_generation != generation:
                return
        message = str(exc) or exc.__class__.__name__
        self.emit("legacy_error", generation=generation, message=message)
        self.emit_log("error", f"Error: {message}", scope="legacy")

    def _cmd_legacy_unbind(self, _request: Dict[str, Any]) -> Dict[str, Any]:
        self._teardown_legacy()
        with self._state_lock:
            self._session_generation += 1
        self._emit_legacy_state()
        return self._legacy_state()

    def _require_session(self) -> MulticastSession:
        with self._state_lock:
            session = self._session
        if session is None:
            raise RuntimeError("Bind a network interface first")
        return session

    def _cmd_legacy_start(self, request: Dict[str, Any]) -> Dict[str, Any]:
        session = self._require_session()
        if session.is_running:
            raise RuntimeError("The sender is already running")
        upgrade = _as_bool(request.get("upgrade"), session.upgrade_flag)
        reset = _as_bool(request.get("reset"), session.restore_default_flag)
        if not upgrade and not reset:
            raise ValueError(
                "Select at least one option: Upgrade and/or Reset to Factory"
            )
        firmware: Optional[FirmwareInfo] = None
        if upgrade:
            path = _require_str(request, "firmware", label="firmware file")
            try:
                firmware = load_firmware(path)
            except (OSError, ValueError) as exc:
                raise ValueError(f"Error reading package: {exc}") from exc
        session.set_operation_mode(reset, upgrade)
        if not session.is_discovering:
            if not session.start_discovery():
                raise RuntimeError("Device discovery could not be started")
        session.start_sending(firmware)
        if upgrade and reset:
            mode_text = "restore factory defaults + firmware upgrade"
        elif upgrade:
            mode_text = "firmware upgrade"
        else:
            mode_text = "factory reset"
        packet_type = packet_type_for_flags(reset, upgrade)
        self.log(
            f"Started {mode_text} on {session.interface.name} "
            f"(packet type 0x{packet_type:02x}).",
            "success",
            scope="legacy",
        )
        if firmware is not None:
            self.log(
                f"Transmitting {firmware.name}: {firmware.size} bytes · "
                f"{firmware.total_chunks} pieces · CRC32 0x{firmware.crc32:08x}",
                "info",
                scope="legacy",
            )
        self._emit_legacy_state()
        return {
            "mode": {"restore": reset, "upgrade": upgrade},
            "packet_type": packet_type,
            "firmware": _firmware_to_dict(firmware) if firmware is not None else None,
            "state": self._legacy_state(),
        }

    def _cmd_legacy_stop(self, _request: Dict[str, Any]) -> Dict[str, Any]:
        with self._state_lock:
            session = self._session
        if session is not None:
            session.stop_sending(wait=True)
            self.log("Operation stopped.", "info", scope="legacy")
        self._emit_legacy_state()
        return {"state": self._legacy_state()}

    def _cmd_legacy_set_mode(self, request: Dict[str, Any]) -> Dict[str, Any]:
        session = self._require_session()
        if session.is_running:
            raise RuntimeError("Stop the operation before changing the mode")
        restore = _as_bool(request.get("reset"), session.restore_default_flag)
        upgrade = _as_bool(request.get("upgrade"), session.upgrade_flag)
        session.set_operation_mode(restore, upgrade)
        devices = [
            _device_to_dict(device) for device in session.devices_snapshot()
        ]
        self.emit("legacy_devices", devices=devices)
        self._emit_legacy_state()
        return {
            "mode": {"restore": restore, "upgrade": upgrade},
            "devices": devices,
        }

    def _cmd_legacy_set_params(self, request: Dict[str, Any]) -> Dict[str, Any]:
        session = self._require_session()
        if "restore_interval" in request and request["restore_interval"] is not None:
            value = _as_float(
                request.get("restore_interval"),
                session.restore_interval,
                name="restore_interval",
            )
            if value <= 0:
                raise ValueError("restore_interval must be greater than 0")
            session.restore_interval = value
        if "query_interval" in request and request["query_interval"] is not None:
            value = _as_float(
                request.get("query_interval"),
                session.query_interval,
                name="query_interval",
            )
            if value <= 0:
                raise ValueError("query_interval must be greater than 0")
            session.query_interval = value
        if "device_timeout" in request and request["device_timeout"] is not None:
            value = _as_float(
                request.get("device_timeout"),
                session.device_timeout,
                name="device_timeout",
            )
            if value <= 0:
                raise ValueError("device_timeout must be greater than 0")
            session.device_timeout = value
        return {
            "query_interval": session.query_interval,
            "restore_interval": session.restore_interval,
            "device_timeout": session.device_timeout,
        }

    def _cmd_legacy_snapshot(self, _request: Dict[str, Any]) -> Dict[str, Any]:
        with self._state_lock:
            session = self._session
        devices: List[Dict[str, Any]] = []
        if session is not None:
            devices = [
                _device_to_dict(device) for device in session.devices_snapshot()
            ]
        state = self._legacy_state()
        state["devices"] = devices
        return state


def run_server() -> int:
    # Logging must never write to stdout: it carries the JSON-lines stream.
    logging.basicConfig(
        level=logging.WARNING,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        force=True,
    )
    server = BackendServer(sys.stdin, sys.stdout)
    return server.serve_forever()
