"""Visual tokens and presentation helpers for the Tkinter GUI."""

from __future__ import annotations

from typing import Dict, Tuple

from .protocol import DeviceStatus, status_label

# --------------------------------------------------------------------------
# Palette
# --------------------------------------------------------------------------

BG = "#F2F3FA"
CARD = "#FFFFFF"
BORDER = "#E2E5F0"
DIVIDER = "#EDEFF6"
TEXT = "#22243A"
MUTED = "#7A7F98"
SUBTLE = "#A2A7BD"

PRIMARY = "#5B3FD6"
PRIMARY_HOVER = "#6C52E4"
PRIMARY_ACTIVE = "#4930BD"
PRIMARY_SOFT = "#EEEAFB"
HEADER_LEFT = "#3524A2"
HEADER_RIGHT = "#6949E0"
HEADER_SUB = "#C9BFF2"

SUCCESS = "#2F9E55"
SUCCESS_SOFT = "#E7F6EC"
DANGER = "#DC3E45"
DANGER_SOFT = "#FDEBEC"
WARNING = "#D97B16"
WARNING_SOFT = "#FFF2E2"
INFO = "#2F74D8"
INFO_SOFT = "#E8F1FE"
NEUTRAL = "#7C8199"
NEUTRAL_SOFT = "#F0F1F6"

ROW_ALT = "#FAFAFD"
TABLE_HEADER = "#F6F7FB"

# --------------------------------------------------------------------------
# Typography (Helvetica Neue / Menlo exist on macOS; Tk falls back elsewhere)
# --------------------------------------------------------------------------

FONT_FAMILY = "Helvetica Neue"
FONT_MONO = "Menlo"

FONT_BASE = (FONT_FAMILY, 12)
FONT_BASE_BOLD = (FONT_FAMILY, 12, "bold")
FONT_SMALL = (FONT_FAMILY, 10)
FONT_SMALL_BOLD = (FONT_FAMILY, 10, "bold")
FONT_TINY = (FONT_FAMILY, 9)
FONT_SECTION = (FONT_FAMILY, 13, "bold")
FONT_CARD_TITLE = (FONT_FAMILY, 11, "bold")
FONT_TITLE = (FONT_FAMILY, 22, "bold")
FONT_SUBTITLE = (FONT_FAMILY, 11)
FONT_STAT = (FONT_FAMILY, 20, "bold")
FONT_STAT_LABEL = (FONT_FAMILY, 9, "bold")
FONT_VALUE = (FONT_FAMILY, 11, "bold")
FONT_VALUE_SMALL = (FONT_FAMILY, 10)
FONT_MONO_SMALL = (FONT_MONO, 10)
FONT_LOG = (FONT_MONO, 10)
FONT_TABLE_SMALL = (FONT_FAMILY, 10)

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
