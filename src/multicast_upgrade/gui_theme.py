"""Visual tokens and presentation helpers for the Tkinter GUI.

The palette follows Apple's macOS system colours: a light grey canvas, white
cards with hairline borders, SF system typography and blue accent controls.
"""

from __future__ import annotations

from typing import Dict, Tuple

from .protocol import DeviceStatus, status_label

# --------------------------------------------------------------------------
# Palette
# --------------------------------------------------------------------------

BG = "#F5F5F7"
CARD = "#FFFFFF"
BORDER = "#E3E3E8"
DIVIDER = "#EFEFF3"
TEXT = "#1D1D1F"
MUTED = "#6E6E73"
SUBTLE = "#A1A1A6"
TRACK = "#E9E9EE"

PRIMARY = "#0071E3"
PRIMARY_HOVER = "#0A7FF2"
PRIMARY_ACTIVE = "#0062CC"
PRIMARY_SOFT = "#E8F3FF"
HEADER_BG = "#FFFFFF"
HEADER_SUB = "#86868B"

SUCCESS = "#1D8A3A"
SUCCESS_HOVER = "#22A046"
SUCCESS_ACTIVE = "#16702E"
SUCCESS_SOFT = "#EAF7EE"
DANGER = "#D70015"
DANGER_HOVER = "#E5192E"
DANGER_ACTIVE = "#B30012"
DANGER_SOFT = "#FDECEC"
WARNING = "#B25000"
WARNING_SOFT = "#FFF4E5"
INFO = "#0071E3"
INFO_SOFT = "#E8F3FF"
NEUTRAL = "#6E6E73"
NEUTRAL_SOFT = "#F2F2F7"

ROW_ALT = "#FBFBFD"
TABLE_HEADER = "#F5F5F7"
CHIP_BG = "#F2F2F7"

# --------------------------------------------------------------------------
# Typography (SF system font on macOS, Helvetica fallback elsewhere)
# --------------------------------------------------------------------------

FONT_FAMILY = ".AppleSystemUIFont"
FONT_MONO = "Menlo"

FONT_BASE = (FONT_FAMILY, 13)
FONT_BASE_BOLD = (FONT_FAMILY, 13, "bold")
FONT_SMALL = (FONT_FAMILY, 12)
FONT_SMALL_BOLD = (FONT_FAMILY, 12, "bold")
FONT_TINY = (FONT_FAMILY, 11)
FONT_TINY_BOLD = (FONT_FAMILY, 11, "bold")
FONT_SECTION = (FONT_FAMILY, 15, "bold")
FONT_CARD_TITLE = (FONT_FAMILY, 13, "bold")
FONT_TITLE = (FONT_FAMILY, 24, "bold")
FONT_SUBTITLE = (FONT_FAMILY, 12)
FONT_STAT = (FONT_FAMILY, 26, "bold")
FONT_STAT_LABEL = (FONT_FAMILY, 10, "bold")
FONT_VALUE = (FONT_FAMILY, 12, "bold")
FONT_VALUE_SMALL = (FONT_FAMILY, 12, "bold")
FONT_MONO_SMALL = (FONT_MONO, 11)
FONT_LOG = (FONT_MONO, 11)
FONT_TABLE_SMALL = (FONT_FAMILY, 12)

# --------------------------------------------------------------------------
# Status presentation
# --------------------------------------------------------------------------

STATUS_TITLES: Dict[DeviceStatus, str] = {
    DeviceStatus.NOT_UPGRADED: "Not Upgraded",
    DeviceStatus.STATUS_TRANSMITTING: "Transmitting",
    DeviceStatus.STATUS_TRANSMITTING_DONE: "Transmission Done",
    DeviceStatus.STATUS_TRANSMITTING_FAILED: "Transmission Failed",
    DeviceStatus.UPGRADING: "Upgrading",
    DeviceStatus.UPGRADE_SUCCESS: "Upgrade Success",
    DeviceStatus.UPGRADE_FAILED: "Upgrade Failed",
    DeviceStatus.CHECK_FAILED: "Check Failed",
    DeviceStatus.UPGRADE_TIMEOUT: "Upgrade Timeout",
    DeviceStatus.RESTORING_FACTORY: "Restoring Factory",
    DeviceStatus.RESTORE_FACTORY_SUCCESS: "Restore Success",
    DeviceStatus.RESTORE_FACTORY_FAILED: "Restore Failed",
}

# (foreground, soft background)
STATUS_COLORS: Dict[DeviceStatus, Tuple[str, str]] = {
    DeviceStatus.NOT_UPGRADED: (NEUTRAL, NEUTRAL_SOFT),
    DeviceStatus.STATUS_TRANSMITTING: (INFO, INFO_SOFT),
    DeviceStatus.STATUS_TRANSMITTING_DONE: (INFO, INFO_SOFT),
    DeviceStatus.STATUS_TRANSMITTING_FAILED: (DANGER, DANGER_SOFT),
    DeviceStatus.UPGRADING: (INFO, INFO_SOFT),
    DeviceStatus.UPGRADE_SUCCESS: (SUCCESS, SUCCESS_SOFT),
    DeviceStatus.UPGRADE_FAILED: (DANGER, DANGER_SOFT),
    DeviceStatus.CHECK_FAILED: (DANGER, DANGER_SOFT),
    DeviceStatus.UPGRADE_TIMEOUT: (WARNING, WARNING_SOFT),
    DeviceStatus.RESTORING_FACTORY: (INFO, INFO_SOFT),
    DeviceStatus.RESTORE_FACTORY_SUCCESS: (SUCCESS, SUCCESS_SOFT),
    DeviceStatus.RESTORE_FACTORY_FAILED: (DANGER, DANGER_SOFT),
}

SUCCESS_SET = frozenset(
    {DeviceStatus.UPGRADE_SUCCESS, DeviceStatus.RESTORE_FACTORY_SUCCESS}
)
FAILED_SET = frozenset(
    {
        DeviceStatus.STATUS_TRANSMITTING_FAILED,
        DeviceStatus.UPGRADE_FAILED,
        DeviceStatus.CHECK_FAILED,
        DeviceStatus.RESTORE_FACTORY_FAILED,
    }
)
ACTIVE_SET = frozenset(
    {
        DeviceStatus.UPGRADING,
        DeviceStatus.RESTORING_FACTORY,
        DeviceStatus.STATUS_TRANSMITTING,
        DeviceStatus.STATUS_TRANSMITTING_DONE,
    }
)


def status_title(status: DeviceStatus) -> str:
    return STATUS_TITLES.get(status, status_label(status))


def status_color(status: DeviceStatus) -> Tuple[str, str]:
    return STATUS_COLORS.get(status, (NEUTRAL, NEUTRAL_SOFT))


def format_size(size_bytes: int) -> str:
    """Human-readable binary size, matching the original tool's style."""
    size = float(max(0, int(size_bytes)))
    if size == 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    index = 0
    while size >= 1024.0 and index < len(units) - 1:
        size /= 1024.0
        index += 1
    if index == 0:
        return f"{int(size)} B"
    return f"{size:.2f} {units[index]}"


def sanitize_text(value: str, fallback: str = "-") -> str:
    cleaned = "".join(ch if ch.isprintable() else "." for ch in (value or "")).strip()
    return cleaned or fallback


def truncate_middle(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    if limit <= 3:
        return value[:limit]
    head = (limit - 1) // 2
    tail = limit - 1 - head
    return value[:head] + "…" + value[-tail:]
