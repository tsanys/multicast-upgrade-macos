"""Main window layout for the Multicast Upgrade Tool GUI."""

from __future__ import annotations

import tkinter as tk
from datetime import datetime
from tkinter import ttk
from typing import Callable, Dict, List, Optional

from .communication import DeviceState
from .firmware import FirmwareInfo
from .gui_theme import (
    ACTIVE_SET, BG, BORDER, CARD, DANGER, DIVIDER, FAILED_SET, FONT_BASE,
    FONT_BASE_BOLD, FONT_CARD_TITLE, FONT_LOG, FONT_MONO_SMALL, FONT_SECTION,
    FONT_SMALL, FONT_SMALL_BOLD, FONT_STAT_LABEL, FONT_TABLE_SMALL, FONT_TINY,
    FONT_VALUE,
    FONT_VALUE_SMALL, MUTED, NEUTRAL, NEUTRAL_SOFT, PRIMARY, PRIMARY_ACTIVE,
    PRIMARY_SOFT, SUBTLE, SUCCESS, SUCCESS_SOFT, TEXT, WARNING, WARNING_SOFT,
    format_size, sanitize_text, truncate_middle,
)
from .gui_widgets import (
    Card, DeviceTable, HeaderBar, StatTile, setup_styles,
)
from .protocol import DeviceStatus


LeftCallbacks = Dict[str, Callable[[], None]]


class MainView(tk.Frame):
    def __init__(self, master: tk.Misc, callbacks: LeftCallbacks) -> None:
        super().__init__(master, bg=BG)
        self.callbacks = callbacks
        self.pack(fill="both", expand=True)
        self.log_line_count = 0

        self.header = HeaderBar(self)
        self.header.pack(fill="x")

        self.content = tk.Frame(self, bg=BG)
        self.content.pack(fill="both", expand=True, padx=16, pady=14)
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=0, minsize=360)
        self.content.grid_columnconfigure(1, weight=1, minsize=620)

        self.left = tk.Frame(self.content, bg=BG, width=360)
        self.left.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        self.left.grid_propagate(False)

        self.right = tk.Frame(self.content, bg=BG)
        self.right.grid(row=0, column=1, sticky="nsew")
        self.right.grid_columnconfigure(0, weight=1)
        self.right.grid_rowconfigure(0, weight=1)
        self.right.grid_rowconfigure(1, weight=0)
        self.right.grid_rowconfigure(2, weight=0)

        self._build_interface_card()
        self._build_upgrade_file_card()
        self._build_package_card()
        self._build_stats_card()
        self._build_device_card()
        self._build_operation_card()
        self._build_log_card()

    # ------------------------------------------------------------- left side
    def _build_interface_card(self) -> None:
        card = Card(self.left, "Network Interface")
        card.pack(fill="x", pady=(0, 12))
        self.interface_combo = ttk.Combobox(
            card.body, state="readonly", font=FONT_SMALL
        )
        self.interface_combo.pack(fill="x", ipady=1)
        row = tk.Frame(card.body, bg=CARD)
        row.pack(fill="x", pady=(9, 0))
        self.btn_bind = ttk.Button(
            row, text="Bind Interface", style="Primary.TButton",
            command=self._call("bind"),
        )
        self.btn_bind.pack(side="left")
        self.btn_refresh = ttk.Button(
            row, text="Refresh Interface", style="Secondary.TButton",
            command=self._call("refresh"),
        )
        self.btn_refresh.pack(side="left", padx=(8, 0))
        self.bound_label = tk.Label(
            card.body, text="No interface bound", bg=CARD, fg=MUTED,
            font=FONT_TINY, anchor="w", justify="left",
        )
        self.bound_label.pack(fill="x", pady=(8, 0))

    def _build_upgrade_file_card(self) -> None:
        card = Card(self.left, "Upgrade File")
        card.pack(fill="x", pady=(0, 12))
        row = tk.Frame(card.body, bg=CARD)
        row.pack(fill="x")
        self.file_label = tk.Label(
            row, text="No package selected", bg="#F8F8FC", fg=MUTED,
            font=FONT_SMALL, anchor="w", padx=9, pady=7, width=22,
            highlightbackground=BORDER, highlightthickness=1,
        )
        self.file_label.pack(side="left", fill="x", expand=True)
        self.btn_browse = ttk.Button(
            row, text="Browse...", style="Secondary.TButton",
            command=self._call("browse"),
        )
        self.btn_browse.pack(side="right", padx=(8, 0))

    def _package_row(self, parent: tk.Misc, label: str, row: int,
                     mono: bool = False) -> tk.Label:
        tk.Label(
            parent, text=label, bg=CARD, fg=MUTED, font=FONT_SMALL,
            anchor="w", width=12,
        ).grid(row=row, column=0, sticky="w", pady=2)
        value = tk.Label(
            parent, text="-", bg=CARD, fg=TEXT,
            font=FONT_MONO_SMALL if mono else FONT_VALUE_SMALL,
            anchor="w",
        )
        value.grid(row=row, column=1, sticky="w", pady=2)
        return value

    def _build_package_card(self) -> None:
        card = Card(self.left, "Package Details")
        card.pack(fill="x", pady=(0, 12))
        grid = tk.Frame(card.body, bg=CARD)
        grid.pack(fill="x")
        grid.grid_columnconfigure(1, weight=1)
        self.pkg_labels: Dict[str, tk.Label] = {
            "name": self._package_row(grid, "Name", 0),
            "md5": self._package_row(grid, "MD5", 1, mono=True),
            "size": self._package_row(grid, "Size", 2),
            "type": self._package_row(grid, "Type", 3),
            "total_pieces": self._package_row(grid, "Total Pieces", 4),
        }

    def _build_stats_card(self) -> None:
        card = Card(self.left, "Statistics")
        card.pack(fill="x")
        grid = tk.Frame(card.body, bg=CARD)
        grid.pack(fill="x")
        for col in range(3):
            grid.grid_columnconfigure(col, weight=1, uniform="stats")
        self.stat_tiles: Dict[str, StatTile] = {
            "total": StatTile(grid, "Total Devices", PRIMARY, PRIMARY_SOFT),
            "success": StatTile(grid, "Success", SUCCESS, SUCCESS_SOFT),
            "failed": StatTile(grid, "Failed", DANGER, "#FDEBEC"),
            "upgrading": StatTile(grid, "Upgrading", "#2F74D8", "#E8F1FE"),
            "timeout": StatTile(grid, "Timeout", WARNING, WARNING_SOFT),
        }
        self.stat_tiles["total"].grid(row=0, column=0, sticky="nsew", padx=(0, 4), pady=(0, 4))
        self.stat_tiles["success"].grid(row=0, column=1, sticky="nsew", padx=4, pady=(0, 4))
        self.stat_tiles["failed"].grid(row=0, column=2, sticky="nsew", padx=(4, 0), pady=(0, 4))
        self.stat_tiles["upgrading"].grid(row=1, column=0, sticky="nsew", padx=(0, 4), pady=(4, 0))
        self.stat_tiles["timeout"].grid(
            row=1, column=1, columnspan=2, sticky="nsew", padx=(4, 0), pady=(4, 0)
        )

    # ------------------------------------------------------------ right side
    def _build_device_card(self) -> None:
        card = Card(self.right, "Device Status", "Live ONU status and firmware progress")
        card.grid(row=0, column=0, sticky="nsew", pady=(0, 12))
        self.device_count_label = tk.Label(
            card.header, text="0 devices", bg=CARD, fg=PRIMARY,
            font=FONT_SMALL_BOLD,
        )
        self.device_count_label.pack(side="right")
        self.table = DeviceTable(card.body)
        self.table.pack(fill="both", expand=True)
        footer = tk.Frame(card.body, bg=CARD)
        footer.pack(fill="x", pady=(8, 0))
        self.total_items_label = tk.Label(
            footer, text="Total 0 items", bg=CARD, fg=MUTED, font=FONT_TINY
        )
        self.total_items_label.pack(side="left")
        self.discovery_label = tk.Label(
            footer, text="Discovery: not bound", bg=CARD, fg=MUTED, font=FONT_TINY
        )
        self.discovery_label.pack(side="right")

    def _build_operation_card(self) -> None:
        card = Card(self.right, "Operation")
        card.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        top = tk.Frame(card.body, bg=CARD)
        top.pack(fill="x")

        checks = tk.Frame(top, bg=CARD)
        checks.pack(side="left")
        self.upgrade_var = tk.BooleanVar(value=False)
        self.reset_var = tk.BooleanVar(value=False)
        self.chk_upgrade = ttk.Checkbutton(
            checks, text="Upgrade", variable=self.upgrade_var,
            style="Card.TCheckbutton", command=self._on_mode_toggle,
        )
        self.chk_upgrade.pack(side="left", padx=(0, 18))
        self.chk_reset = ttk.Checkbutton(
            checks, text="Reset to Factory", variable=self.reset_var,
            style="Card.TCheckbutton", command=self._on_mode_toggle,
        )
        self.chk_reset.pack(side="left")

        buttons = tk.Frame(top, bg=CARD)
        buttons.pack(side="right")
        self.btn_start = ttk.Button(
            buttons, text="Start", style="Primary.TButton",
            command=self._call("start"),
        )
        self.btn_start.pack(side="left", ipadx=10)
        self.btn_stop = ttk.Button(
            buttons, text="Stop", style="Danger.TButton",
            command=self._call("stop"), state="disabled",
        )
        self.btn_stop.pack(side="left", padx=(8, 0), ipadx=10)

        info = tk.Frame(card.body, bg=CARD)
        info.pack(fill="x", pady=(9, 0))
        self.mode_hint = tk.Label(
            info, text="", bg=CARD, fg=MUTED, font=FONT_TINY, anchor="w"
        )
        self.mode_hint.pack(side="left")
        self.send_progress_label = tk.Label(
            info, text="", bg=CARD, fg=PRIMARY, font=FONT_TINY, anchor="e"
        )
        self.send_progress_label.pack(side="right")
        self.update_mode_hint()

    def _build_log_card(self) -> None:
        card = Card(self.right, "Log Output")
        card.grid(row=2, column=0, sticky="ew")
        self.btn_clear_log = ttk.Button(
            card.header, text="Clear", style="Link.TButton",
            command=self._call("clear_log"),
        )
        self.btn_clear_log.pack(side="right")
        self.log_text = tk.Text(
            card.body, height=8, wrap="word", bg="#FBFBFE", fg="#3A3F57",
            font=FONT_LOG, relief="flat", borderwidth=0, padx=8, pady=6,
            highlightthickness=1, highlightbackground=BORDER,
            highlightcolor=BORDER, state="disabled", cursor="arrow",
        )
        self.log_text.pack(fill="both", expand=True)
        self.log_text.tag_configure("time", foreground=SUBTLE)
        self.log_text.tag_configure("info", foreground="#3A3F57")
        self.log_text.tag_configure("success", foreground=SUCCESS)
        self.log_text.tag_configure("warning", foreground=WARNING)
        self.log_text.tag_configure("error", foreground=DANGER)

    # ------------------------------------------------------------- helpers
    def _call(self, name: str) -> Callable[[], None]:
        def handler() -> None:
            callback = self.callbacks.get(name)
            if callback is not None:
                callback()
        return handler

    def _on_mode_toggle(self) -> None:
        self.update_mode_hint()
        callback = self.callbacks.get("mode")
        if callback is not None:
            callback()

    @property
    def upgrade_selected(self) -> bool:
        return bool(self.upgrade_var.get())

    @property
    def reset_selected(self) -> bool:
        return bool(self.reset_var.get())

    def update_mode_hint(self) -> None:
        upgrade = self.upgrade_selected
        reset = self.reset_selected
        if upgrade and reset:
            text = "Restore defaults then upgrade  ·  packet type 0x14"
        elif reset:
            text = "Factory reset only  ·  packet type 0x10"
        elif upgrade:
            text = "Firmware upgrade only  ·  packet type 0x04"
        else:
            text = "Select Upgrade and/or Reset to Factory"
        self.mode_hint.configure(text=text)

    def set_running(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        self.btn_start.configure(state=state)
        self.btn_stop.configure(state="normal" if running else "disabled")
        self.interface_combo.configure(state="disabled" if running else "readonly")
        self.btn_bind.configure(state=state)
        self.btn_refresh.configure(state=state)
        self.btn_browse.configure(state=state)
        self.chk_upgrade.configure(state=state)
        self.chk_reset.configure(state=state)
        self.btn_clear_log.configure(state="normal")
        if running:
            self.btn_stop.state(["!disabled"])
        else:
            self.btn_stop.state(["disabled"])

    def set_bound(self, text: str, color: str = MUTED) -> None:
        self.bound_label.configure(text=text, fg=color)

    def set_discovery_state(self, text: str, color: str = MUTED) -> None:
        self.discovery_label.configure(text=text, fg=color)

    def set_send_progress(self, text: str) -> None:
        self.send_progress_label.configure(text=text)

    def set_header_status(self, text: str, kind: str = "idle") -> None:
        self.header.set_status(text, kind)

    def set_interfaces(self, labels: List[str], selected: int = 0) -> None:
        self.interface_combo.configure(values=labels or ["No interfaces found"])
        if labels:
            self.interface_combo.current(max(0, min(selected, len(labels) - 1)))
        else:
            self.interface_combo.set("No interfaces found")

    def selected_interface_index(self) -> int:
        try:
            return int(self.interface_combo.current())
        except (ValueError, tk.TclError):
            return -1

    def update_package(self, firmware: Optional[FirmwareInfo]) -> None:
        if firmware is None:
            self.file_label.configure(text="No package selected", fg=MUTED)
            for key in self.pkg_labels:
                self.pkg_labels[key].configure(text="-")
            return
        name = truncate_middle(firmware.name, 26)
        self.file_label.configure(text=name, fg=TEXT)
        self.pkg_labels["name"].configure(text=truncate_middle(firmware.name, 30))
        self.pkg_labels["md5"].configure(text=firmware.md5)
        self.pkg_labels["size"].configure(text=format_size(firmware.size))
        self.pkg_labels["type"].configure(text=firmware.file_type)
        self.pkg_labels["total_pieces"].configure(text=str(firmware.total_chunks))

    def update_stats(self, devices: List[DeviceState]) -> None:
        total = len(devices)
        success = sum(1 for d in devices if d.status in {
            DeviceStatus.UPGRADE_SUCCESS, DeviceStatus.RESTORE_FACTORY_SUCCESS,
        })
        failed = sum(1 for d in devices if d.status in FAILED_SET)
        timeout = sum(1 for d in devices if d.status == DeviceStatus.UPGRADE_TIMEOUT)
        upgrading = max(0, total - success - failed - timeout)
        self.stat_tiles["total"].set_value(total)
        self.stat_tiles["success"].set_value(success)
        self.stat_tiles["failed"].set_value(failed)
        self.stat_tiles["upgrading"].set_value(upgrading)
        self.stat_tiles["timeout"].set_value(timeout)
        self.device_count_label.configure(text=f"{total} device" + ("" if total == 1 else "s"))
        self.total_items_label.configure(text=f"Total {total} item" + ("" if total == 1 else "s"))

    def append_log(self, message: str, level: str = "info") -> None:
        level = level if level in {"info", "success", "warning", "error"} else "info"
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{stamp}] ", "time")
        self.log_text.insert("end", message + "\n", level)
        self.log_line_count += 1
        if self.log_line_count > 600:
            self.log_text.delete("1.0", "100.0")
            self.log_line_count -= 100
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        self.log_line_count = 0
