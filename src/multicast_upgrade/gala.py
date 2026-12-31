"""Reverse-engineered v1.3 "Gala" multicast upgrade protocol.

MulticastUpgradeTool.exe v1.3 (native MFC, 2020) does not use the raw
EtherType 0x88be protocol implemented in :mod:`multicast_upgrade.protocol`.
Instead it sends UDP datagrams of a fixed 1062-byte size to the multicast
group 225.0.0.0 port 9999, from a socket bound to the selected adapter's IPv4
address and local port 999, with IP_MULTICAST_TTL set to 2.

Every datagram is a 38-byte big-endian header followed by up to 1024 bytes of
file data (zero padded here; the original reuses stale bytes past the valid
length, which the receiver must ignore)::

    offset  size  field
    0x00    4     magic "gala"
    0x04    2     checksum of the valid payload bytes (sum of bytes, folded)
    0x06    4     sequence number inside the active file, reset to 0 on switch
    0x0a    4     valid payload length in this datagram (0..1024)
    0x0e    4     low 32 bits of the active file's total length
    0x12    4     active file type + bitmask of enabled files
    0x16    16    zero padding
    0x26    1024  payload

File types are 0x100 (BootBase), 0x200 (ImageBin / RAS) and 0x400 (third
slot, unreachable from the original UI).  When a file's final (short) chunk
has been sent, the sender switches to the next enabled file type and resets
the sequence number.  With both files enabled the stream alternates
BootBase -> ImageBin -> BootBase -> ... forever until stopped.

All of the layout above was recovered from the disassembly of
MulticastUpgradeTool.exe (functions 0x444990, 0x446c00, 0x446cc0, 0x4454c0).
"""

from __future__ import annotations

import errno
import logging
import socket
import struct
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Sequence

GALA_MAGIC = b"gala"
GALA_MULTICAST_ADDRESS = "225.0.0.0"
GALA_DESTINATION_PORT = 9999
GALA_SOURCE_PORT = 999
GALA_MULTICAST_TTL = 2
GALA_CHUNK_SIZE = 1024

GALA_TYPE_BOOTBASE = 0x100
GALA_TYPE_IMAGEBIN = 0x200
GALA_TYPE_EXTRA = 0x400

GALA_MASK_BOOTBASE = 0x1
GALA_MASK_IMAGEBIN = 0x2
GALA_MASK_EXTRA = 0x4

GALA_HEADER_STRUCT = struct.Struct(">4sHIIII16s")
GALA_HEADER_SIZE = GALA_HEADER_STRUCT.size
GALA_FRAME_SIZE = GALA_HEADER_SIZE + GALA_CHUNK_SIZE

# The Windows tool calls Sleep(12) per datagram (handler 0x444990), but its
# default 15.6 ms timer granularity plus per-packet UI work yields ~50 datagrams
# per second in practice (observed field run: 61,152 packets in ~20 minutes).
GALA_DEFAULT_INTERVAL = 0.020

assert GALA_HEADER_SIZE == 38
assert GALA_FRAME_SIZE == 1062


@dataclass(frozen=True)
class GalaKind:
    key: str
    label: str
    file_type: int
    mask_bit: int


GALA_BOOTBASE = GalaKind("bootbase", "BootBase", GALA_TYPE_BOOTBASE, GALA_MASK_BOOTBASE)
GALA_IMAGEBIN = GalaKind("imagebin", "ImageBin", GALA_TYPE_IMAGEBIN, GALA_MASK_IMAGEBIN)
GALA_EXTRA = GalaKind("extra", "Extra", GALA_TYPE_EXTRA, GALA_MASK_EXTRA)

GALA_KINDS: Dict[str, GalaKind] = {
    GALA_BOOTBASE.key: GALA_BOOTBASE,
    GALA_IMAGEBIN.key: GALA_IMAGEBIN,
    GALA_EXTRA.key: GALA_EXTRA,
}
# Order used by the original tool when choosing the first file and cycling.
GALA_KIND_ORDER: Sequence[GalaKind] = (GALA_BOOTBASE, GALA_IMAGEBIN, GALA_EXTRA)


def gala_checksum(payload: bytes) -> int:
    """16-bit checksum used by the v1.3 tool (function 0x446c00).

    Sums every valid payload byte as an unsigned value, then folds the
    accumulator once: ``(sum & 0xffff) + (sum >> 16)`` truncated to 16 bits.
    """
    total = 0
    for byte in payload:
        total += byte
    return ((total & 0xFFFF) + (total >> 16)) & 0xFFFF


def next_gala_file_type(current_type: int, mask: int) -> int:
    """Return the next active file type (function 0x446cc0)."""
    base = current_type & 0xFF00
    if base == GALA_TYPE_BOOTBASE:
        if mask & GALA_MASK_EXTRA:
            return GALA_TYPE_EXTRA
        if mask & GALA_MASK_IMAGEBIN:
            return GALA_TYPE_IMAGEBIN
        return GALA_TYPE_BOOTBASE
    if base == GALA_TYPE_IMAGEBIN:
        if mask & GALA_MASK_BOOTBASE:
            return GALA_TYPE_BOOTBASE
        if mask & GALA_MASK_EXTRA:
            return GALA_TYPE_EXTRA
        return GALA_TYPE_IMAGEBIN
    if base == GALA_TYPE_EXTRA:
        if mask & GALA_MASK_IMAGEBIN:
            return GALA_TYPE_IMAGEBIN
        if mask & GALA_MASK_BOOTBASE:
            return GALA_TYPE_BOOTBASE
        return GALA_TYPE_EXTRA
    return 0


def build_gala_frame(
    *,
    sequence: int,
    file_length: int,
    file_type: int,
    mask: int,
    payload: bytes,
) -> bytes:
    """Build one 1062-byte Gala datagram."""
    if len(payload) > GALA_CHUNK_SIZE:
        raise ValueError(
            f"Payload too large: {len(payload)} > {GALA_CHUNK_SIZE}"
        )
    header = GALA_HEADER_STRUCT.pack(
        GALA_MAGIC,
        gala_checksum(payload),
        sequence & 0xFFFFFFFF,
        len(payload),
        file_length & 0xFFFFFFFF,
        (file_type + mask) & 0xFFFFFFFF,
        b"\x00" * 16,
    )
    return header + payload + b"\x00" * (GALA_CHUNK_SIZE - len(payload))


@dataclass(frozen=True)
class GalaFrame:
    sequence: int
    file_length: int
    file_type_mask: int
    payload: bytes
    checksum: int

    @property
    def checksum_ok(self) -> bool:
        return gala_checksum(self.payload) == self.checksum


def parse_gala_frame(data: bytes) -> GalaFrame:
    """Decode and validate a Gala datagram (useful for tests and tooling)."""
    if len(data) < GALA_HEADER_SIZE:
        raise ValueError(f"Gala frame too short: {len(data)}")
    magic, checksum, sequence, chunk_len, file_length, type_mask, _pad = (
        GALA_HEADER_STRUCT.unpack_from(data, 0)
    )
    if magic != GALA_MAGIC:
        raise ValueError(f"Bad Gala magic: {magic!r}")
    if chunk_len > GALA_CHUNK_SIZE:
        raise ValueError(f"Invalid payload length: {chunk_len}")
    if len(data) < GALA_HEADER_SIZE + chunk_len:
        raise ValueError("Gala frame truncated")
    payload = bytes(data[GALA_HEADER_SIZE : GALA_HEADER_SIZE + chunk_len])
    return GalaFrame(
        sequence=sequence,
        file_length=file_length,
        file_type_mask=type_mask,
        payload=payload,
        checksum=checksum,
    )


@dataclass(frozen=True)
class GalaFile:
    kind: GalaKind
    path: str
    data: bytes

    @property
    def name(self) -> str:
        import os

        return os.path.basename(self.path)

    @property
    def size(self) -> int:
        return len(self.data)

    @property
    def enabled_mask(self) -> int:
        return self.kind.mask_bit


def load_gala_file(kind: GalaKind, path: str) -> GalaFile:
    import os

    if not os.path.isfile(path):
        raise FileNotFoundError(f"{kind.label} file not found: {path}")
    with open(path, "rb") as handle:
        data = handle.read()
    if not data:
        raise ValueError(f"{kind.label} file is empty: {path}")
    return GalaFile(kind=kind, path=os.path.abspath(path), data=data)


GalaProgressCallback = Callable[[Dict[str, object]], None]
GalaErrorCallback = Callable[[BaseException], None]


class GalaSender:
    """Continuously transmits enabled Gala files to 225.0.0.0:9999."""

    def __init__(
        self,
        files: Iterable[GalaFile],
        *,
        local_ip: str,
        interface: str = "",
        multicast_address: str = GALA_MULTICAST_ADDRESS,
        destination_port: int = GALA_DESTINATION_PORT,
        source_port: int = GALA_SOURCE_PORT,
        ttl: int = GALA_MULTICAST_TTL,
        interval: float = GALA_DEFAULT_INTERVAL,
        retry_delay: float = 0.25,
        max_packets: int = 0,
        logger: Optional[logging.Logger] = None,
        on_progress: Optional[GalaProgressCallback] = None,
        on_error: Optional[GalaErrorCallback] = None,
        on_state: Optional[Callable[[bool], None]] = None,
        sock: Optional[socket.socket] = None,
    ) -> None:
        ordered = self._order_files(files)
        if not ordered:
            raise ValueError("At least one file must be enabled")
        self.local_ip = local_ip
        self.interface = interface
        self.multicast_address = multicast_address
        self.destination_port = int(destination_port)
        self.requested_source_port = int(source_port)
        self.source_port = int(source_port)
        self.ttl = int(ttl)
        self.interval = max(0.0, float(interval))
        self.retry_delay = max(0.01, float(retry_delay))
        self.max_packets = max(0, int(max_packets))
        self.logger = logger or logging.getLogger("multicast_upgrade.gala")
        self.on_progress = on_progress
        self.on_error = on_error
        self.on_state = on_state

        self.files: List[GalaFile] = ordered
        self.files_by_type: Dict[int, GalaFile] = {
            item.kind.file_type: item for item in ordered
        }
        self.mask = 0
        for item in ordered:
            self.mask |= item.enabled_mask

        self._injected_sock = sock
        self._sock: Optional[socket.socket] = sock
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._control = threading.Lock()
        self._error: Optional[BaseException] = None
        self.packets = 0
        self.payload_bytes = 0
        self.files_completed = 0
        self.send_errors = 0
        self.retrying = False
        self.last_send_error = ""
        self.current_type = ordered[0].kind.file_type
        self.sequence = 0
        self._positions: Dict[int, int] = {item.kind.file_type: 0 for item in ordered}
        self._started_at = 0.0

    @staticmethod
    def _order_files(files: Iterable[GalaFile]) -> List[GalaFile]:
        by_kind: Dict[str, GalaFile] = {}
        for item in files:
            if item.kind.key not in GALA_KINDS:
                raise ValueError(f"Unsupported Gala file kind: {item.kind.key}")
            by_kind[item.kind.key] = item
        ordered: List[GalaFile] = []
        for kind in GALA_KIND_ORDER:
            if kind.key in by_kind:
                ordered.append(by_kind[kind.key])
        return ordered

    # ------------------------------------------------------------- transport
    def _resolve_interface_ipv4(self) -> Optional[str]:
        """Return the interface's current IPv4 address, or ``None`` if absent."""
        if not self.interface:
            return None
        try:
            from .interfaces import interface_ipv4_addresses

            addresses = interface_ipv4_addresses(self.interface)
        except Exception:
            self.logger.debug(
                "Could not query IPv4 address for %s",
                self.interface,
                exc_info=True,
            )
            return None
        if not addresses:
            return None
        if self.local_ip in addresses:
            return self.local_ip
        return addresses[0]

    def _bind_socket(self, sock: socket.socket) -> None:
        self.source_port = self.requested_source_port
        try:
            sock.bind((self.local_ip, self.source_port))
            return
        except PermissionError:
            if self.source_port == 0:
                raise
            # macOS denies binding a specific unicast IP on a privileged port
            # (<1024), but allows binding the wildcard address on the same
            # port. IP_MULTICAST_IF already pins the egress interface, so the
            # wildcard bind still sends from the selected adapter's IPv4 and
            # keeps source port 999 exactly like the Windows tool.
            try:
                sock.bind(("0.0.0.0", self.source_port))
                self.logger.debug(
                    "Bound wildcard source port %d for %s via IP_MULTICAST_IF.",
                    self.source_port,
                    self.local_ip,
                )
                return
            except OSError:
                pass
            self.logger.warning(
                "Cannot bind local source port %d on %s without privileges on "
                "macOS (wildcard fallback also failed); using an ephemeral "
                "port instead.",
                self.source_port,
                self.local_ip,
            )
            self.source_port = 0
            sock.bind((self.local_ip, 0))
            return
        except OSError as exc:
            if exc.errno == errno.EADDRNOTAVAIL or self.source_port == 0:
                raise
            # The original port may already be in use by another sender
            # (e.g. a second instance); retry with an ephemeral port.
            self.logger.warning(
                "Local source port %d is unavailable; using an ephemeral "
                "port instead.",
                self.source_port,
            )
            self.source_port = 0
            sock.bind((self.local_ip, 0))

    def _open_socket(self) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            reuse_port = getattr(socket, "SO_REUSEPORT", None)
            if reuse_port is not None:
                try:
                    sock.setsockopt(socket.SOL_SOCKET, reuse_port, 1)
                except OSError:
                    pass
            sock.setsockopt(
                socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, self.ttl
            )
            try:
                sock.setsockopt(
                    socket.IPPROTO_IP,
                    socket.IP_MULTICAST_IF,
                    socket.inet_aton(self.local_ip),
                )
            except OSError:
                self.logger.debug(
                    "Could not set IP_MULTICAST_IF to %s", self.local_ip
                )
            self._bind_socket(sock)
            return sock
        except OSError as exc:
            try:
                sock.close()
            except OSError:
                pass
            if exc.errno == errno.EADDRNOTAVAIL:
                raise OSError(
                    errno.EADDRNOTAVAIL,
                    f"Local IPv4 address {self.local_ip} is not assigned to an "
                    "active interface (ONU LAN link down or adapter IP changed)",
                ) from exc
            raise
        except Exception:
            try:
                sock.close()
            except OSError:
                pass
            raise

    # -------------------------------------------------------------- lifecycle
    def start(self) -> bool:
        with self._control:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop.clear()
            self._error = None
            self._injected = self._injected_sock is not None
            self.retrying = False
            self.last_send_error = ""
            if self._injected_sock is None:
                try:
                    self._sock = self._open_socket()
                    self.source_port = self._sock.getsockname()[1]
                except OSError as exc:
                    # EADDRNOTAVAIL means the cached IPv4 address vanished
                    # (link flap, DHCP lease change). When an interface was
                    # given, try the fresh address first and otherwise let
                    # the worker wait/retry instead of failing Start.
                    if exc.errno != errno.EADDRNOTAVAIL or not self.interface:
                        raise
                    fresh = self._resolve_interface_ipv4()
                    opened = False
                    if fresh:
                        if fresh != self.local_ip:
                            self.logger.warning(
                                "Interface %s IPv4 address changed from %s to "
                                "%s; using %s for Gala sender.",
                                self.interface,
                                self.local_ip,
                                fresh,
                                fresh,
                            )
                        self.local_ip = fresh
                        try:
                            self._sock = self._open_socket()
                            self.source_port = self._sock.getsockname()[1]
                            opened = True
                        except OSError as retry_exc:
                            if retry_exc.errno != errno.EADDRNOTAVAIL:
                                raise
                    if not opened:
                        self._sock = None
            else:
                self._sock = self._injected_sock
            self._thread = threading.Thread(
                target=self._run, name="gala-sender", daemon=True
            )
            self._thread.start()
            return True

    def stop(self, wait: bool = True) -> None:
        self._stop.set()
        with self._control:
            thread = self._thread
        if wait and thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)

    @property
    def is_running(self) -> bool:
        thread = self._thread
        return bool(thread is not None and thread.is_alive())

    def _notify_state(self, running: bool) -> None:
        if self.on_state is None:
            return
        try:
            self.on_state(running)
        except Exception:
            self.logger.exception("Gala state callback failed")

    def _snapshot(self) -> Dict[str, object]:
        elapsed = max(0.0, time.monotonic() - self._started_at) if self._started_at else 0.0
        current = self.files_by_type.get(self.current_type)
        return {
            "packets": self.packets,
            "payload_bytes": self.payload_bytes,
            "wire_bytes": self.packets * GALA_FRAME_SIZE,
            "files_completed": self.files_completed,
            "sequence": self.sequence,
            "mask": self.mask,
            "file_type": self.current_type,
            "type_mask": (self.current_type + self.mask) & 0xFFFFFFFF,
            "file": current.kind.key if current is not None else "",
            "file_label": current.kind.label if current is not None else "",
            "file_size": current.size if current is not None else 0,
            "elapsed": elapsed,
            "send_errors": self.send_errors,
            "retrying": self.retrying,
            "last_error": self.last_send_error,
            "local_ip": self.local_ip,
            "source_port": self.source_port,
            "destination": f"{self.multicast_address}:{self.destination_port}",
        }

    def _emit_progress(self) -> None:
        if self.on_progress is None:
            return
        try:
            self.on_progress(self._snapshot())
        except Exception:
            self.logger.exception("Gala progress callback failed")

    def _ensure_socket(self) -> bool:
        """Open the socket for a deferred start; False while the IP is absent."""
        if self._sock is not None:
            return True
        if self._injected or not self.interface:
            raise RuntimeError("Gala socket is not open")
        fresh = self._resolve_interface_ipv4()
        if not fresh:
            self.last_send_error = (
                f"Waiting for IPv4 address on {self.interface}"
            )
            return False
        previous_ip = self.local_ip
        self.local_ip = fresh
        try:
            sock = self._open_socket()
        except OSError as exc:
            self.local_ip = previous_ip
            self.last_send_error = str(exc)
            if exc.errno != errno.EADDRNOTAVAIL:
                raise
            return False
        self._sock = sock
        self.source_port = sock.getsockname()[1]
        self.last_send_error = ""
        if fresh != previous_ip:
            self.logger.warning(
                "Interface %s IPv4 address changed from %s to %s; Gala "
                "sender is now using %s:%d.",
                self.interface,
                previous_ip or "(none)",
                fresh,
                fresh,
                self.source_port,
            )
        return True

    def _rebind_if_address_changed(self, last_errno: Optional[int]) -> bool:
        """Recreate the UDP socket after a link flap or DHCP address change."""
        if self._injected or not self.interface:
            return False
        fresh = self._resolve_interface_ipv4()
        if not fresh:
            return False
        if fresh == self.local_ip and last_errno != errno.EADDRNOTAVAIL:
            return False
        previous_ip = self.local_ip
        previous_sock = self._sock
        self.local_ip = fresh
        try:
            new_sock = self._open_socket()
        except OSError:
            self.local_ip = previous_ip
            return False
        self._sock = new_sock
        self.source_port = new_sock.getsockname()[1]
        if previous_sock is not None:
            try:
                previous_sock.close()
            except OSError:
                pass
        if fresh != previous_ip:
            self.logger.warning(
                "Interface %s IPv4 address changed from %s to %s; Gala "
                "sender rebound to %s:%d.",
                self.interface,
                previous_ip,
                fresh,
                fresh,
                self.source_port,
            )
        else:
            self.logger.info(
                "Gala sender rebound to %s:%d on %s after an address error.",
                fresh,
                self.source_port,
                self.interface,
            )
        return True

    def _run(self) -> None:
        self._started_at = time.monotonic()
        self._notify_state(True)
        current_type = self.current_type
        sequence = self.sequence
        positions = dict(self._positions)
        packets = 0
        payload_bytes = 0
        files_completed = 0
        send_errors = 0
        episode_errors = 0
        retrying = False
        last_emit = 0.0
        last_rebind_check = 0.0
        current_kind = self.files_by_type[current_type].kind
        if self._sock is None and not self._injected:
            self.logger.info(
                "Gala sender starting on %s (waiting for an IPv4 address; "
                "destination %s:%d, TTL %d, files: %s, mask 0x%x)",
                self.interface or "interface",
                self.multicast_address,
                self.destination_port,
                self.ttl,
                ", ".join(
                    f"{item.kind.label} ({item.size} bytes)" for item in self.files
                ),
                self.mask,
            )
        else:
            self.logger.info(
                "Gala sender started on %s (local %s:%d -> %s:%d, TTL %d, files: %s, mask 0x%x)",
                self.interface or "interface",
                self.local_ip,
                self.source_port,
                self.multicast_address,
                self.destination_port,
                self.ttl,
                ", ".join(
                    f"{item.kind.label} ({item.size} bytes)" for item in self.files
                ),
                self.mask,
            )
        try:
            while not self._stop.is_set():
                if self._sock is None:
                    if not self._ensure_socket():
                        send_errors += 1
                        episode_errors += 1
                        self.send_errors = send_errors
                        if not retrying:
                            retrying = True
                            self.retrying = True
                            self.logger.warning(
                                "Interface %s is not available yet (%s); "
                                "waiting for an IPv4 address and retrying "
                                "every %.2f s.",
                                self.interface,
                                self.last_send_error,
                                self.retry_delay,
                            )
                            self._emit_progress()
                        if self._stop.wait(self.retry_delay):
                            break
                        continue
                if self.interval > 0 and self._stop.wait(self.interval):
                    break
                if self.max_packets and packets >= self.max_packets:
                    break
                item = self.files_by_type[current_type]
                offset = positions.get(current_type, 0)
                payload = item.data[offset : offset + GALA_CHUNK_SIZE]
                frame = build_gala_frame(
                    sequence=sequence,
                    file_length=item.size,
                    file_type=current_type,
                    mask=self.mask,
                    payload=payload,
                )
                if self._sock is None:
                    raise RuntimeError("Gala socket is not open")
                try:
                    self._sock.sendto(
                        frame, (self.multicast_address, self.destination_port)
                    )
                except OSError as exc:
                    # Like the original tool (SendTo(-1) rewinds and retries),
                    # transient link/address failures do not abort the sender.
                    send_errors += 1
                    episode_errors += 1
                    self.send_errors = send_errors
                    self.last_send_error = str(exc)
                    if not retrying:
                        retrying = True
                        self.retrying = True
                        self.logger.warning(
                            "Gala send error: %s; retrying every %.2f s until "
                            "the interface is available",
                            exc,
                            self.retry_delay,
                        )
                        self._emit_progress()
                    now = time.monotonic()
                    if (
                        not self._injected
                        and self.interface
                        and now - last_rebind_check >= 2.0
                    ):
                        last_rebind_check = now
                        try:
                            self._rebind_if_address_changed(
                                getattr(exc, "errno", None)
                            )
                        except Exception:
                            self.logger.debug(
                                "Could not rebind Gala sender",
                                exc_info=True,
                            )
                    if self._stop.wait(self.retry_delay):
                        break
                    continue
                if retrying:
                    retrying = False
                    self.retrying = False
                    self.last_send_error = ""
                    self.logger.info(
                        "Gala sender resumed after %d failed send attempt(s)",
                        episode_errors,
                    )
                    episode_errors = 0
                    self._emit_progress()
                packets += 1
                payload_bytes += len(payload)
                sequence = (sequence + 1) & 0xFFFFFFFF
                previous_kind = item.kind
                if len(payload) < GALA_CHUNK_SIZE:
                    positions[current_type] = 0
                    files_completed += 1
                    next_type = next_gala_file_type(current_type, self.mask)
                    if next_type != current_type:
                        current_type = next_type
                        sequence = 0
                        self.logger.debug(
                            "Finished %s (%d packets total); switching to %s",
                            previous_kind.label,
                            packets,
                            self.files_by_type[current_type].kind.label,
                        )
                    else:
                        sequence = 0
                else:
                    positions[current_type] = offset + len(payload)
                # Publish counters atomically enough for the progress snapshot.
                self.packets = packets
                self.payload_bytes = payload_bytes
                self.files_completed = files_completed
                self.send_errors = send_errors
                self.sequence = sequence
                self.current_type = current_type
                self._positions = positions
                now = time.monotonic()
                switched = self.files_by_type[current_type].kind is not previous_kind
                if now - last_emit >= 0.1 or switched:
                    last_emit = now
                    self._emit_progress()
            if self.max_packets and packets >= self.max_packets:
                self.logger.info(
                    "Gala sender reached max packet limit (%d packets).", packets
                )
        except Exception as exc:
            self._error = exc
            self.logger.error("Gala send error: %s", exc)
            if self.on_error is not None:
                try:
                    self.on_error(exc)
                except Exception:
                    self.logger.exception("Gala error callback failed")
        finally:
            self.packets = packets
            self.payload_bytes = payload_bytes
            self.files_completed = files_completed
            self.send_errors = send_errors
            self.retrying = False
            self.sequence = sequence
            self.current_type = current_type
            self._positions = positions
            if self._injected_sock is None and self._sock is not None:
                try:
                    self._sock.close()
                except OSError:
                    pass
            self._sock = None
            self._started_at = self._started_at or time.monotonic()
            self.logger.info(
                "Gala sender stopped after %d packets (%d payload bytes, %d files completed)",
                packets,
                payload_bytes,
                files_completed,
            )
            self._emit_progress()
            self._notify_state(False)

    @property
    def error(self) -> Optional[BaseException]:
        return self._error

    def snapshot(self) -> Dict[str, object]:
        return self._snapshot()
