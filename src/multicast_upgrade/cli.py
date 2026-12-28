"""Command line interface for the ONU multicast upgrade tool."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
from datetime import datetime
from typing import List, Optional

from . import __version__
from .communication import DeviceEvent, DeviceState, MulticastSession
from .firmware import FirmwareInfo, load_firmware, packet_type_for_flags
from .interfaces import (
    InterfaceInfo,
    collect_interfaces,
    has_raw_access,
    raw_access_help,
    resolve_interface,
)
from .protocol import (
    DEFAULT_BATCH_SIZE,
    SUCCESS_STATUSES,
    DeviceStatus,
    status_label,
)

SCAN_DURATION_DEFAULT = 0.0
UPGRADE_DURATION_DEFAULT = 300.0


def _positive_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid number: {value!r}") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return parsed


def _non_negative_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid number: {value!r}") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be 0 or greater")
    return parsed


def _batch_size(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid integer: {value!r}") from exc
    if not 1 <= parsed <= 999:
        raise argparse.ArgumentTypeError("must be between 1 and 999")
    return parsed


def _add_interface_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "-i",
        "--interface",
        required=True,
        metavar="NAME",
        help="Ethernet interface name, for example en7 (see 'list')",
    )


def _add_runtime_arguments(
    parser: argparse.ArgumentParser, *, duration_default: float
) -> None:
    parser.add_argument(
        "--duration",
        type=_non_negative_float,
        default=duration_default,
        metavar="SECONDS",
        help=(
            "maximum run time in seconds; 0 means until Ctrl-C "
            f"(default: {duration_default:g})"
        ),
    )
    parser.add_argument(
        "--device-timeout",
        type=_positive_float,
        default=30.0,
        metavar="SECONDS",
        help="mark active devices timed out after this long without a status "
        "frame (default: 30)",
    )
    parser.add_argument(
        "--query-interval",
        type=_positive_float,
        default=1.0,
        metavar="SECONDS",
        help="status query interval (default: 1.0)",
    )
    parser.add_argument(
        "--restore-interval",
        type=_positive_float,
        default=0.5,
        metavar="SECONDS",
        help="factory-reset packet interval (default: 0.5)",
    )
    parser.add_argument(
        "--batch-size",
        type=_batch_size,
        default=DEFAULT_BATCH_SIZE,
        metavar="N",
        help=f"upgrade frames per batch, 1..999 (default: {DEFAULT_BATCH_SIZE})",
    )
    parser.add_argument(
        "--no-auto-stop",
        action="store_true",
        help="keep sending after all tracked devices report success",
    )
    parser.add_argument(
        "--log",
        metavar="FILE",
        help="write debug log to FILE",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="show debug logs on stderr",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="multicast-upgrade",
        description=(
            "ONU multicast firmware upgrade / factory reset tool for macOS "
            "and Unix (raw Ethernet, EtherType 0x88be)."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    list_parser = sub.add_parser(
        "list", help="list Ethernet interfaces with usable MAC addresses"
    )
    list_parser.add_argument(
        "--json", action="store_true", help="output JSON"
    )

    sub.add_parser(
        "gui",
        help="launch the graphical interface (default when run without arguments)",
    )

    scan_parser = sub.add_parser(
        "scan", help="discover ONUs and show their status"
    )
    _add_interface_argument(scan_parser)
    _add_runtime_arguments(scan_parser, duration_default=SCAN_DURATION_DEFAULT)

    upgrade_parser = sub.add_parser(
        "upgrade", help="send firmware to ONUs (optionally restore first)"
    )
    _add_interface_argument(upgrade_parser)
    upgrade_parser.add_argument(
        "-f",
        "--firmware",
        required=True,
        metavar="FILE",
        help="firmware file (tar, bin, img, ...)",
    )
    upgrade_parser.add_argument(
        "--restore",
        action="store_true",
        help="also request factory reset before upgrade (packet type 0x14)",
    )
    _add_runtime_arguments(
        upgrade_parser, duration_default=UPGRADE_DURATION_DEFAULT
    )

    reset_parser = sub.add_parser(
        "reset", help="send factory reset packets only"
    )
    _add_interface_argument(reset_parser)
    _add_runtime_arguments(
        reset_parser, duration_default=UPGRADE_DURATION_DEFAULT
    )
    return parser


def _setup_logging(args: argparse.Namespace) -> None:
    console_level = logging.DEBUG if args.verbose else logging.WARNING
    handlers: List[logging.Handler] = []
    console = logging.StreamHandler(sys.stderr)
    console.setLevel(console_level)
    handlers.append(console)
    if args.log:
        log_path = os.path.abspath(args.log)
        parent = os.path.dirname(log_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        file_handler = logging.FileHandler(log_path, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG if args.verbose else logging.INFO)
        handlers.append(file_handler)
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def _sanitize_sn(sn: str) -> str:
    return "".join(ch if ch.isprintable() else "." for ch in sn).strip()


class ConsoleReporter:
    def __init__(
        self,
        *,
        firmware: Optional[FirmwareInfo] = None,
        upgrade_flag: bool = False,
    ) -> None:
        self.firmware = firmware
        self.upgrade_flag = upgrade_flag
        self._lock = threading.RLock()

    def print_line(self, text: str, *, error: bool = False) -> None:
        stream = sys.stderr if error else sys.stdout
        with self._lock:
            print(text, file=stream, flush=True)

    def print_header(
        self,
        interface: InterfaceInfo,
        *,
        mode: str,
        packet_type: Optional[int],
        batch_size: int,
        query_interval: float,
        restore_interval: float,
        device_timeout: float,
        duration: float,
        auto_stop: bool,
    ) -> None:
        lines = [
            f"Interface : {interface.name} ({interface.mac})"
            + (f"  ip={interface.ip}" if interface.ip else "")
        ]
        if packet_type is not None:
            lines.append(f"Mode      : {mode} (packet_type=0x{packet_type:02x})")
        else:
            lines.append(f"Mode      : {mode}")
        if self.firmware is not None:
            fw = self.firmware
            lines.append(
                f"Firmware  : {fw.name}  size={fw.size} bytes  "
                f"version={fw.version}  type={fw.file_type}"
            )
            lines.append(
                f"            md5={fw.md5}  crc32=0x{fw.crc32:08x}  "
                f"chunks={fw.total_chunks}  chunk_size={fw.chunk_size}"
            )
            lines.append(f"Batch     : {batch_size} frames per send call")
        duration_text = (
            "unlimited (Ctrl-C to stop)" if duration <= 0 else f"{duration:g}s"
        )
        lines.append(
            "Discovery : "
            f"query every {query_interval:g}s, device timeout "
            f"{device_timeout:g}s, restore packet every "
            f"{restore_interval:g}s"
        )
        lines.append(
            f"Run       : duration={duration_text}, auto-stop="
            f"{'on' if auto_stop else 'off'}"
        )
        for line in lines:
            self.print_line(line)
        self.print_line("")

    def _blocks_text(self, device: DeviceState) -> str:
        if self.firmware is not None:
            total = self.firmware.total_chunks
            text = f"{device.received_blocks}/{total}"
            if self.upgrade_flag:
                percent = min(100, device.received_blocks * 100 // max(1, total))
                text += f" ({percent}%)"
            return text
        return str(device.received_blocks)

    def handle_event(self, event: DeviceEvent) -> None:
        device = event.device
        stamp = datetime.now().strftime("%H:%M:%S")
        if event.kind == "discovered":
            marker = "NEW"
        elif event.kind == "timeout":
            marker = "TIMEOUT"
        elif (
            event.previous_status is not None
            and event.previous_status != device.status
        ):
            marker = "STATUS"
        else:
            marker = "PROGRESS"
        sn = _sanitize_sn(device.sn) or "-"
        line = (
            f"[{stamp}] {marker:<8} {device.mac}  SN={sn}  "
            f"status={status_label(device.status)} "
            f"(onu_status={device.onu_status})  "
            f"blocks={self._blocks_text(device)}"
        )
        self.print_line(line)

    def print_summary(self, devices: List[DeviceState]) -> None:
        self.print_line("")
        self.print_line(f"Summary ({len(devices)} device(s)):")
        if not devices:
            self.print_line("  No devices discovered.")
            return
        for device in devices:
            sn = _sanitize_sn(device.sn) or "-"
            self.print_line(
                f"  {device.mac}  SN={sn}  "
                f"status={status_label(device.status)} "
                f"(onu_status={device.onu_status})  "
                f"blocks={self._blocks_text(device)}"
            )


def cmd_list(args: argparse.Namespace) -> int:
    interfaces = collect_interfaces()
    if args.json:
        print(
            json.dumps(
                [interface.as_dict() for interface in interfaces], indent=2
            )
        )
        return 0 if interfaces else 1
    if not interfaces:
        print(
            "No usable Ethernet interfaces found. Connect a wired, USB or "
            "Thunderbolt Ethernet adapter.",
            file=sys.stderr,
        )
        return 1
    rows = []
    for interface in interfaces:
        kind = "Wi-Fi" if interface.is_wifi else "Ethernet"
        if interface.is_up is True:
            link = "up"
        elif interface.is_up is False:
            link = "down"
        else:
            link = "unknown"
        rows.append(
            (
                interface.name,
                interface.mac,
                interface.ip or "-",
                kind,
                link,
                interface.description or "-",
            )
        )
    headers = ("NAME", "MAC", "IP", "TYPE", "LINK", "DESCRIPTION")
    widths = [
        max(len(headers[index]), *(len(row[index]) for row in rows))
        for index in range(len(headers))
    ]
    fmt = "  ".join("{:<" + str(width) + "}" for width in widths)
    print(fmt.format(*headers))
    for row in rows:
        print(fmt.format(*row))
    return 0


def _wait_for_discovery(session: MulticastSession, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if session.error is not None:
            return False
        if session.discovery_ready.is_set():
            return True
        time.sleep(0.05)
    return session.discovery_ready.is_set() and session.error is None


def _run_session(
    session: MulticastSession,
    reporter: ConsoleReporter,
    args: argparse.Namespace,
    *,
    send_mode: bool,
) -> int:
    try:
        session.start_discovery()
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if not _wait_for_discovery(session):
        session.stop()
        error = session.error or RuntimeError(
            "Packet capture did not become ready"
        )
        print(f"Error: {error}", file=sys.stderr)
        return 1

    if send_mode:
        try:
            session.start_sending(session.firmware)
        except Exception as exc:
            session.stop()
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    start = time.monotonic()
    last_timeout_check = 0.0
    interrupted = False
    try:
        while True:
            if session.error is not None:
                reporter.print_line(
                    f"Error: {session.error}", error=True
                )
                break
            now = time.monotonic()
            if now - last_timeout_check >= 1.0:
                session.check_timeouts()
                last_timeout_check = now
            if (
                send_mode
                and not args.no_auto_stop
                and session.all_devices_succeeded()
            ):
                reporter.print_line(
                    "All tracked devices reported success; stopping."
                )
                break
            if args.duration > 0 and (now - start) >= args.duration:
                reporter.print_line(
                    f"Duration limit reached ({args.duration:g}s); stopping."
                )
                break
            time.sleep(0.1)
    except KeyboardInterrupt:
        interrupted = True
        reporter.print_line("Interrupted; stopping...")
    finally:
        session.stop()

    devices = session.devices_snapshot()
    reporter.print_summary(devices)

    if interrupted:
        return 130
    if session.error is not None:
        return 1
    if not send_mode:
        return 0
    if devices and all(
        device.status in SUCCESS_STATUSES for device in devices
    ):
        return 0
    if not devices:
        print(
            "No ONU devices responded. Check the interface, cable and that "
            "the ONU is powered/booting.",
            file=sys.stderr,
        )
    else:
        pending = ", ".join(
            f"{device.mac}={status_label(device.status)}"
            for device in devices
            if device.status not in SUCCESS_STATUSES
        )
        print(
            f"Operation did not finish successfully for: {pending}",
            file=sys.stderr,
        )
    return 1


def cmd_scan(args: argparse.Namespace, interface: InterfaceInfo) -> int:
    reporter = ConsoleReporter()
    session = MulticastSession(
        interface,
        batch_size=args.batch_size,
        device_timeout=args.device_timeout,
        query_interval=args.query_interval,
        restore_interval=args.restore_interval,
        on_device_update=reporter.handle_event,
    )
    reporter.print_header(
        interface,
        mode="scan",
        packet_type=None,
        batch_size=session.batch_size,
        query_interval=session.query_interval,
        restore_interval=session.restore_interval,
        device_timeout=session.device_timeout,
        duration=args.duration,
        auto_stop=False,
    )
    return _run_session(session, reporter, args, send_mode=False)


def cmd_upgrade(args: argparse.Namespace, interface: InterfaceInfo) -> int:
    try:
        firmware = load_firmware(args.firmware)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    restore_flag = bool(args.restore)
    upgrade_flag = True
    packet_type = packet_type_for_flags(restore_flag, upgrade_flag)
    mode = "restore + upgrade" if restore_flag else "upgrade"
    reporter = ConsoleReporter(firmware=firmware, upgrade_flag=upgrade_flag)
    session = MulticastSession(
        interface,
        restore_flag=restore_flag,
        upgrade_flag=upgrade_flag,
        batch_size=args.batch_size,
        device_timeout=args.device_timeout,
        query_interval=args.query_interval,
        restore_interval=args.restore_interval,
        on_device_update=reporter.handle_event,
    )
    session.firmware = firmware
    reporter.print_header(
        interface,
        mode=mode,
        packet_type=packet_type,
        batch_size=session.batch_size,
        query_interval=session.query_interval,
        restore_interval=session.restore_interval,
        device_timeout=session.device_timeout,
        duration=args.duration,
        auto_stop=not args.no_auto_stop,
    )
    return _run_session(session, reporter, args, send_mode=True)


def cmd_reset(args: argparse.Namespace, interface: InterfaceInfo) -> int:
    reporter = ConsoleReporter(upgrade_flag=False)
    session = MulticastSession(
        interface,
        restore_flag=True,
        upgrade_flag=False,
        batch_size=args.batch_size,
        device_timeout=args.device_timeout,
        query_interval=args.query_interval,
        restore_interval=args.restore_interval,
        on_device_update=reporter.handle_event,
    )
    reporter.print_header(
        interface,
        mode="restore factory defaults",
        packet_type=0x10,
        batch_size=session.batch_size,
        query_interval=session.query_interval,
        restore_interval=session.restore_interval,
        device_timeout=session.device_timeout,
        duration=args.duration,
        auto_stop=not args.no_auto_stop,
    )
    return _run_session(session, reporter, args, send_mode=True)


def main(argv: Optional[List[str]] = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if not raw_args:
        from .gui import run_gui

        return run_gui()

    parser = build_parser()
    args = parser.parse_args(raw_args)

    if args.command == "list":
        return cmd_list(args)
    if args.command == "gui":
        from .gui import run_gui

        return run_gui()

    _setup_logging(args)

    try:
        interface = resolve_interface(args.interface)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if not has_raw_access():
        print(f"Error: {raw_access_help()}", file=sys.stderr)
        return 2

    if interface.is_wifi:
        print(
            f"Warning: {interface.name} is a Wi-Fi interface; raw EtherType "
            "0x88be frames usually do not pass over Wi-Fi. A wired, USB or "
            "Thunderbolt Ethernet adapter is strongly recommended.",
            file=sys.stderr,
        )
    if interface.is_up is False:
        print(
            f"Warning: {interface.name} link is not active "
            "(cable disconnected?).",
            file=sys.stderr,
        )

    if args.command == "scan":
        return cmd_scan(args, interface)
    if args.command == "upgrade":
        return cmd_upgrade(args, interface)
    if args.command == "reset":
        return cmd_reset(args, interface)
    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
