"""Scapy transport, discovery loop, status tracking and upgrade sender."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, replace
from typing import Callable, Dict, List, Optional

from .firmware import (
    FirmwareInfo,
    iter_upgrade_payloads,
    packet_type_for_flags,
)
from .interfaces import InterfaceInfo
from .protocol import (
    ACTIVE_ONU_STATUSES,
    DEFAULT_BATCH_SIZE,
    ETHER_TYPE,
    MULTICAST_MAC,
    PACKET_GET_STATUS,
    PACKET_STATUS,
    SUCCESS_STATUSES,
    DeviceStatus,
    StatusFrame,
    build_check_payload,
    build_query_payload,
    build_restore_payload,
    next_session_id,
    normalize_mac,
    parse_status_frame,
    status_from_onu,
)

try:
    from scapy.all import AsyncSniffer, Ether, Raw, sendp

    HAS_SCAPY = True
except Exception:  # pragma: no cover - exercised only without scapy
    AsyncSniffer = None  # type: ignore[assignment]
    Ether = None  # type: ignore[assignment]
    Raw = None  # type: ignore[assignment]
    sendp = None  # type: ignore[assignment]
    HAS_SCAPY = False


@dataclass
class DeviceState:
    mac: str
    sn: str = ""
    status: DeviceStatus = DeviceStatus.NOT_UPGRADED
    onu_status: int = -1
    received_blocks: int = 0
    last_seen: float = 0.0


@dataclass(frozen=True)
class DeviceEvent:
    kind: str  # discovered | changed | progress | timeout
    device: DeviceState
    previous_status: Optional[DeviceStatus] = None


DeviceCallback = Callable[[DeviceEvent], None]
ProgressCallback = Callable[[Dict[str, int]], None]
ErrorCallback = Callable[[BaseException], None]


class MulticastSession:
    def __init__(
        self,
        interface: InterfaceInfo,
        *,
        restore_flag: bool = False,
        upgrade_flag: bool = False,
        batch_size: int = DEFAULT_BATCH_SIZE,
        device_timeout: float = 30.0,
        query_interval: float = 1.0,
        restore_interval: float = 0.5,
        on_device_update: Optional[DeviceCallback] = None,
        on_upgrade_progress: Optional[ProgressCallback] = None,
        on_error: Optional[ErrorCallback] = None,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.interface = interface
        self.iface = interface.name
        self.src_mac = normalize_mac(interface.mac)
        self.restore_default_flag = bool(restore_flag)
        self.upgrade_flag = bool(upgrade_flag)
        self.device_timeout = float(device_timeout)
        self.query_interval = float(query_interval)
        self.restore_interval = float(restore_interval)
        try:
            parsed_batch = int(batch_size)
        except (TypeError, ValueError):
            parsed_batch = 0
        self.batch_size = (
            parsed_batch if 0 < parsed_batch < 1000 else DEFAULT_BATCH_SIZE
        )
        self.logger = logger or logging.getLogger("multicast_upgrade")
        self.on_device_update = on_device_update
        self.on_upgrade_progress = on_upgrade_progress
        self.on_error = on_error

        self.current_interface = interface.as_dict()
        self.devices: Dict[str, DeviceState] = {}
        self.spotted_devices: List[Dict[str, str]] = []
        self.session_id = 0
        self.session_count = 0
        self.cur_timestamp = 0

        self.is_running = False
        self.discovery_running = False
        self.error: Optional[BaseException] = None
        self.firmware: Optional[FirmwareInfo] = None
        self.upgrade_file_info: Optional[Dict[str, object]] = None
        self.rounds_sent = 0

        self._lock = threading.RLock()
        self._send_lock = threading.RLock()
        self._discovery_control = threading.Lock()
        self._sender_control = threading.Lock()
        self._query_stop = threading.Event()
        self._send_stop = threading.Event()
        self.discovery_ready = threading.Event()
        self._sniffer = None
        self._discovery_thread: Optional[threading.Thread] = None
        self._sender_thread: Optional[threading.Thread] = None
        self._discovery_active = False

    # ------------------------------------------------------------------ utils
    def _require_scapy(self) -> None:
        if not HAS_SCAPY:
            raise RuntimeError(
                "Scapy is required for raw Ethernet I/O. Install it with: "
                "python3 -m pip install scapy"
            )

    def _make_frame(self, dst_mac: str, payload: bytes):
        self._require_scapy()
        return Ether(dst=dst_mac, src=self.src_mac, type=ETHER_TYPE) / Raw(
            load=payload
        )

    def _send_single(self, dst_mac: str, payload: bytes) -> bool:
        self._require_scapy()
        frame = self._make_frame(normalize_mac(dst_mac), payload)
        with self._send_lock:
            sendp(frame, iface=self.iface, verbose=False)
        return True

    def _send_frames(self, frames: list) -> None:
        self._require_scapy()
        if not frames:
            return
        with self._send_lock:
            sendp(frames, iface=self.iface, verbose=False)

    def _report_error(self, exc: BaseException, message: str) -> None:
        self.error = exc
        self.logger.error("%s: %s", message, exc)
        callback = self.on_error
        if callback is not None:
            try:
                callback(exc)
            except Exception:
                self.logger.exception("Error callback failed")

    # -------------------------------------------------------------- discovery
    def start_discovery(self) -> bool:
        self._require_scapy()
        with self._discovery_control:
            if (
                self._discovery_thread is not None
                and self._discovery_thread.is_alive()
            ):
                self.logger.info("Discovery is already running")
                return False
            self.error = None
            self._query_stop.clear()
            self.discovery_ready.clear()
            self.discovery_running = True
            self._discovery_active = True
            thread = threading.Thread(
                target=self._main_worker_loop,
                name="multicast-discovery",
                daemon=True,
            )
            self._discovery_thread = thread
            thread.start()
            return True

    def _main_worker_loop(self) -> None:
        sniffer = None
        try:
            self.discovery_running = True
            capture_filter = (
                f"ether proto 0x88be and ether dst host {self.src_mac}"
            )
            sniffer = AsyncSniffer(
                prn=self._handle_packet,
                filter=capture_filter,
                iface=self.iface,
                store=False,
                stop_filter=lambda _pkt: not self.discovery_running,
            )
            self._sniffer = sniffer
            sniffer.start()

            # AsyncSniffer.start() returns before the socket is opened; surface
            # permission/filter errors instead of silently running blind.
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                if sniffer.running:
                    break
                exc = getattr(sniffer, "exception", None)
                if exc is not None:
                    raise exc
                thread = getattr(sniffer, "thread", None)
                if thread is not None and not thread.is_alive():
                    raise RuntimeError("Packet sniffer failed to start")
                time.sleep(0.05)
            if not sniffer.running:
                exc = getattr(sniffer, "exception", None)
                if exc is not None:
                    raise exc
                raise RuntimeError("Packet sniffer did not start in time")
            self.discovery_ready.set()

            while self._discovery_active and not self._query_stop.is_set():
                try:
                    self.send_getstatus_packet()
                except Exception as exc:
                    self.logger.error("Failed to send query packet: %s", exc)
                if self._query_stop.wait(self.query_interval):
                    break
        except Exception as exc:
            self._report_error(exc, "Main work loop error")
        finally:
            self._discovery_active = False
            self.discovery_running = False
            self.discovery_ready.clear()
            if sniffer is not None:
                try:
                    if sniffer.running:
                        sniffer.stop()
                except Exception:
                    self.logger.debug("Sniffer stop error", exc_info=True)
            self._sniffer = None

    def stop_discovery(self, wait: bool = True) -> None:
        with self._discovery_control:
            self._discovery_active = False
            self.discovery_running = False
            self.discovery_ready.clear()
            self._query_stop.set()
            thread = self._discovery_thread
        if wait and thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)
            if not thread.is_alive():
                with self._discovery_control:
                    if self._discovery_thread is thread:
                        self._discovery_thread = None

    def send_getstatus_packet(self) -> bool:
        now = time.time()
        session_id, count = next_session_id(now, self.session_count)
        self.cur_timestamp = session_id & 0xFF00
        self.session_count = count
        self.session_id = session_id
        payload = build_query_payload(session_id)
        return self._send_single(MULTICAST_MAC, payload)

    def send_check_packet(self, device_mac: str) -> bool:
        payload = build_check_payload(self.session_id)
        try:
            return self._send_single(device_mac, payload)
        except Exception as exc:
            self.logger.debug("Failed to send check packet: %s", exc)
            return False

    # -------------------------------------------------------------- receiving
    def _handle_packet(self, pkt) -> None:
        try:
            if Ether is None:
                return
            ether = pkt.getlayer(Ether)
            if ether is None or ether.type != ETHER_TYPE:
                return
            raw = bytes(ether.payload)
            if len(raw) < 2 or raw[1] != PACKET_STATUS:
                return
            try:
                status = parse_status_frame(raw)
            except ValueError as exc:
                self.logger.debug("Ignoring malformed status frame: %s", exc)
                return

            source_mac = ""
            if ether.src:
                try:
                    source_mac = normalize_mac(ether.src)
                except ValueError:
                    source_mac = ""
            event = self._apply_status(status)
            destination = source_mac or status.device_mac
            self.send_check_packet(destination)
            with self._lock:
                self.spotted_devices.append({"mac": status.device_mac})
            if event is not None:
                self._emit_device_event(event)
        except Exception:
            self.logger.exception("Error while handling packet")

    def _apply_status(self, status: StatusFrame) -> Optional[DeviceEvent]:
        now = time.time()
        event: Optional[DeviceEvent] = None
        new_status = status_from_onu(status.onu_status, self.upgrade_flag)
        with self._lock:
            existing = self.devices.get(status.device_mac)
            if existing is None:
                device = DeviceState(
                    mac=status.device_mac,
                    sn=status.sn,
                    status=new_status,
                    onu_status=status.onu_status,
                    received_blocks=status.received_blocks,
                    last_seen=now,
                )
                self.devices[status.device_mac] = device
                event = DeviceEvent("discovered", replace(device))
            else:
                old_status = existing.status
                old_blocks = existing.received_blocks
                old_sn = existing.sn
                existing.last_seen = now
                if status.sn:
                    existing.sn = status.sn
                existing.onu_status = status.onu_status
                existing.received_blocks = status.received_blocks
                existing.status = new_status
                status_changed = existing.status != old_status
                blocks_changed = existing.received_blocks != old_blocks
                sn_changed = bool(status.sn) and existing.sn != old_sn
                if status_changed or blocks_changed or sn_changed:
                    kind = "changed" if status_changed else "progress"
                    event = DeviceEvent(
                        kind,
                        replace(existing),
                        previous_status=old_status if status_changed else None,
                    )
        return event

    def _emit_device_event(self, event: DeviceEvent) -> None:
        callback = self.on_device_update
        if callback is None:
            return
        try:
            callback(event)
        except Exception:
            self.logger.exception("Device update callback failed")

    def check_timeouts(self, now: Optional[float] = None) -> List[DeviceEvent]:
        if now is None:
            now = time.time()
        events: List[DeviceEvent] = []
        with self._lock:
            for device in self.devices.values():
                expired = (now - device.last_seen) > self.device_timeout
                if not expired:
                    continue
                if device.onu_status not in ACTIVE_ONU_STATUSES:
                    continue
                if device.status == DeviceStatus.UPGRADE_TIMEOUT:
                    continue
                previous = device.status
                device.status = DeviceStatus.UPGRADE_TIMEOUT
                event = DeviceEvent("timeout", replace(device), previous)
                events.append(event)
                self.logger.info(
                    "Device timeout: MAC=%s, SN=%s, onu_status=%s",
                    device.mac,
                    device.sn,
                    device.onu_status,
                )
        for event in events:
            self._emit_device_event(event)
        return events

    def reset_devices(self) -> None:
        with self._lock:
            self.devices.clear()
            self.spotted_devices.clear()

    def set_operation_mode(self, restore_flag: bool, upgrade_flag: bool) -> None:
        """Update operation flags and remap existing status labels."""
        with self._lock:
            self.restore_default_flag = bool(restore_flag)
            self.upgrade_flag = bool(upgrade_flag)
            for device in self.devices.values():
                if device.onu_status < 0:
                    continue
                if device.status == DeviceStatus.UPGRADE_TIMEOUT:
                    continue
                device.status = status_from_onu(
                    device.onu_status, self.upgrade_flag
                )

    @property
    def is_discovering(self) -> bool:
        thread = self._discovery_thread
        return bool(thread is not None and thread.is_alive())

    @property
    def is_sending(self) -> bool:
        thread = self._sender_thread
        return bool(thread is not None and thread.is_alive())

    def devices_snapshot(self) -> List[DeviceState]:
        with self._lock:
            return [replace(device) for device in self.devices.values()]

    def all_devices_succeeded(self) -> bool:
        with self._lock:
            if not self.devices:
                return False
            return all(
                device.status in SUCCESS_STATUSES
                for device in self.devices.values()
            )

    def has_devices(self) -> bool:
        with self._lock:
            return bool(self.devices)

    # ---------------------------------------------------------------- sending
    def start_sending(self, firmware: Optional[FirmwareInfo] = None) -> bool:
        self._require_scapy()
        with self._sender_control:
            if (
                self._sender_thread is not None
                and self._sender_thread.is_alive()
            ):
                self.logger.info("Sender is already running")
                return False
            if not self.restore_default_flag and not self.upgrade_flag:
                raise ValueError("Select upgrade and/or restore mode first")
            if self.upgrade_flag:
                if firmware is None:
                    raise ValueError("Firmware file is required for upgrade")
                self.firmware = firmware
                self.upgrade_file_info = {
                    "name": firmware.name,
                    "version": firmware.version,
                    "size": firmware.size,
                    "md5": firmware.md5,
                    "type": firmware.file_type,
                }
            else:
                self.firmware = None
                self.upgrade_file_info = None
            self.error = None
            self._send_stop.clear()
            self.is_running = True
            self.rounds_sent = 0
            thread = threading.Thread(
                target=self._sender_worker,
                name="multicast-sender",
                daemon=True,
            )
            self._sender_thread = thread
            thread.start()
            return True

    def _sender_worker(self) -> None:
        try:
            if self.restore_default_flag and not self.upgrade_flag:
                self._run_restore_loop()
            else:
                self._run_upgrade_loop()
        except Exception as exc:
            self._report_error(exc, "Upgrade sender error")
        finally:
            self.is_running = False

    def _run_restore_loop(self) -> None:
        payload = build_restore_payload()
        frame = self._make_frame(MULTICAST_MAC, payload)
        while self.is_running and not self._send_stop.is_set():
            with self._send_lock:
                sendp(frame, iface=self.iface, verbose=False)
            self.logger.debug("Factory reset packet sent")
            if self._send_stop.wait(self.restore_interval):
                break

    def _run_upgrade_loop(self) -> None:
        firmware = self.firmware
        if firmware is None:
            raise RuntimeError("Firmware information not loaded")
        packet_type = packet_type_for_flags(
            self.restore_default_flag, self.upgrade_flag
        )
        self.logger.info("Starting to send firmware: %s", firmware.name)
        self.logger.info("File size: %d bytes", firmware.size)
        self.logger.info("MD5: %s", firmware.md5)
        self.logger.info("CRC32: 0x%08x", firmware.crc32)
        self.logger.info("Total chunks: %d", firmware.total_chunks)
        self.logger.info("Batch size: %d", self.batch_size)

        last_log = 0.0
        while self.is_running and not self._send_stop.is_set():
            frames = []
            for chunk_num, offset, payload, _chunk_len in iter_upgrade_payloads(
                firmware, packet_type
            ):
                if not self.is_running or self._send_stop.is_set():
                    break
                frames.append(self._make_frame(MULTICAST_MAC, payload))
                if (
                    len(frames) >= self.batch_size
                    or chunk_num == firmware.total_chunks - 1
                ):
                    self._send_frames(frames)
                    frames = []
                    current = time.time()
                    if current - last_log >= 2.0:
                        last_log = current
                        self.logger.debug(
                            "Sent pass progress: chunk %d/%d",
                            chunk_num + 1,
                            firmware.total_chunks,
                        )
                progress_info = {
                    "chunk_num": chunk_num + 1,
                    "total_chunks": firmware.total_chunks,
                    "percentage": int(
                        (chunk_num + 1) * 100 / firmware.total_chunks
                    ),
                    "file_size": firmware.size,
                    "offset": offset,
                }
                if chunk_num % 100 == 0 and self.on_upgrade_progress:
                    try:
                        self.on_upgrade_progress(progress_info)
                    except Exception:
                        self.logger.exception("Progress callback failed")
            if not self.is_running or self._send_stop.is_set():
                break
            self.rounds_sent += 1

    def stop_sending(self, wait: bool = True) -> None:
        self.is_running = False
        self._send_stop.set()
        with self._sender_control:
            thread = self._sender_thread
        if wait and thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5.0)
            if not thread.is_alive():
                with self._sender_control:
                    if self._sender_thread is thread:
                        self._sender_thread = None

    def stop(self) -> None:
        self.stop_sending(wait=True)
        self.stop_discovery(wait=True)

    # Original GUI/protocol helper: total blocks for progress display.
    def get_total_blocks(self) -> int:
        info = self.upgrade_file_info
        if info:
            size = int(info.get("size", 0) or 0)
            if size > 0:
                return (size + 1023) // 1024
        return 1
