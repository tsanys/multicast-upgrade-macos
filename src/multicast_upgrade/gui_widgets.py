"""Reusable Tkinter widgets for the Multicast Upgrade Tool GUI."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Dict, List, Optional, Tuple

from . import __version__
from .communication import DeviceState
from .protocol import DeviceStatus
from . import gui_theme as T


# --------------------------------------------------------------------------
# Canvas helpers
# --------------------------------------------------------------------------

def _hex_to_rgb(value: str) -> Tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def _rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    return "#%02x%02x%02x" % rgb


def blend_colors(start: str, end: str, ratio: float) -> str:
    a = _hex_to_rgb(start)
    b = _hex_to_rgb(end)
    return _rgb_to_hex(
        tuple(int(round(a[i] + (b[i] - a[i]) * ratio)) for i in range(3))
    )


def draw_round_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float,
                    radius: float, **kwargs) -> int:
    r = max(0.0, min(radius, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    points = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=18, **kwargs)


# --------------------------------------------------------------------------
# ttk styles
# --------------------------------------------------------------------------

def setup_styles(root: tk.Misc) -> ttk.Style:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    base_button = {
        "font": T.FONT_SMALL_BOLD,
        "borderwidth": 0,
        "relief": "flat",
        "focuscolor": "transparent",
        "padding": (14, 7),
    }
    style.configure(
        "Primary.TButton",
        background=T.PRIMARY,
        foreground="#FFFFFF",
        **base_button
    )
    style.map(
        "Primary.TButton",
        background=[
            ("disabled", "#D3CEEE"),
            ("active", T.PRIMARY_HOVER),
            ("pressed", T.PRIMARY_ACTIVE),
        ],
        foreground=[("disabled", "#F8F7FD")],
    )
    style.configure(
        "Danger.TButton",
        background=T.DANGER,
        foreground="#FFFFFF",
        **base_button
    )
    style.map(
        "Danger.TButton",
        background=[
            ("disabled", "#ECECF2"),
            ("active", "#E5545A"),
            ("pressed", "#BE3038"),
        ],
        foreground=[("disabled", T.SUBTLE)],
    )
    style.configure(
        "Secondary.TButton",
        background=T.CARD,
        foreground=T.TEXT,
        bordercolor=T.BORDER,
        lightcolor=T.BORDER,
        darkcolor=T.BORDER,
        borderwidth=1,
        relief="solid",
        focuscolor="transparent",
        font=T.FONT_SMALL_BOLD,
        padding=(11, 6),
    )
    style.map(
        "Secondary.TButton",
        background=[
            ("disabled", T.NEUTRAL_SOFT),
            ("active", T.PRIMARY_SOFT),
            ("pressed", "#E2DBFA"),
        ],
        foreground=[
            ("disabled", T.SUBTLE),
            ("active", T.PRIMARY),
            ("pressed", T.PRIMARY_ACTIVE),
        ],
    )
    style.configure(
        "Link.TButton",
        background=T.CARD,
        foreground=T.PRIMARY,
        borderwidth=0,
        relief="flat",
        focuscolor="transparent",
        font=T.FONT_TINY,
        padding=(6, 2),
    )
    style.map(
        "Link.TButton",
        background=[("active", T.PRIMARY_SOFT), ("pressed", T.PRIMARY_SOFT)],
        foreground=[("disabled", T.SUBTLE)],
    )
    style.configure(
        "Card.TCheckbutton",
        background=T.CARD,
        foreground=T.TEXT,
        font=T.FONT_BASE_BOLD,
        focuscolor="transparent",
        indicatorcolor=T.CARD,
        indicatormargin=(0, 0, 8, 0),
    )
    style.map(
        "Card.TCheckbutton",
        background=[("active", T.CARD)],
        foreground=[
            ("disabled", T.SUBTLE),
            ("selected", T.PRIMARY_ACTIVE),
        ],
        indicatorcolor=[
            ("disabled", T.NEUTRAL_SOFT),
            ("selected", T.PRIMARY),
            ("active", T.PRIMARY_SOFT),
        ],
    )
    style.configure(
        "TCombobox",
        fieldbackground="#F9F9FD",
        background=T.CARD,
        foreground=T.TEXT,
        arrowcolor=T.PRIMARY,
        bordercolor=T.BORDER,
        lightcolor=T.BORDER,
        darkcolor=T.BORDER,
        padding=(8, 6),
        arrowsize=14,
        relief="flat",
    )
    style.map(
        "TCombobox",
        fieldbackground=[
            ("disabled", T.NEUTRAL_SOFT),
            ("readonly", "#F9F9FD"),
        ],
        foreground=[("disabled", T.SUBTLE), ("readonly", T.TEXT)],
        arrowcolor=[("disabled", T.SUBTLE)],
        bordercolor=[("focus", T.PRIMARY), ("hover", "#C9C3E8")],
    )
    style.configure(
        "Vertical.TScrollbar",
        troughcolor=T.CARD,
        background="#D7DAE8",
        bordercolor=T.CARD,
        lightcolor="#D7DAE8",
        darkcolor="#D7DAE8",
        arrowcolor=T.MUTED,
        gripcount=0,
        arrowsize=11,
        width=10,
    )
    style.map("Vertical.TScrollbar", background=[("active", "#BFC3D8")])
    root.option_add("*TCombobox*Listbox.font", T.FONT_SMALL)
    root.option_add("*TCombobox*Listbox.background", T.CARD)
    root.option_add("*TCombobox*Listbox.foreground", T.TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", T.PRIMARY_SOFT)
    root.option_add("*TCombobox*Listbox.selectForeground", T.PRIMARY_ACTIVE)
    return style


# --------------------------------------------------------------------------
# Header
# --------------------------------------------------------------------------

class HeaderBar(tk.Canvas):
    def __init__(self, parent: tk.Misc, **kwargs) -> None:
        super().__init__(
            parent, height=78, highlightthickness=0, bd=0, bg=T.HEADER_LEFT, **kwargs
        )
        self._status_text = "Idle"
        self._status_kind = "idle"
        self.bind("<Configure>", self._redraw)

    def set_status(self, text: str, kind: str = "idle") -> None:
        self._status_text = text
        self._status_kind = kind
        self._redraw()

    def _redraw(self, _event=None) -> None:
        self.delete("all")
        width = max(self.winfo_width(), 1)
        height = max(self.winfo_height(), 78)
        for y in range(0, height, 2):
            ratio = y / max(1, height - 1)
            self.create_line(
                0, y, width, y, fill=blend_colors(T.HEADER_LEFT, T.HEADER_RIGHT, ratio)
            )
        # Soft decorative rings on the right.
        for radius, color in ((120, "#4A35B4"), (78, "#5740C8"), (42, "#6249D4")):
            cx = width - 110
            cy = height // 2
            self.create_oval(
                cx - radius, cy - radius, cx + radius, cy + radius,
                outline=color, width=1,
            )

        # App icon tile
        draw_round_rect(self, 20, 19, 60, 59, 11, fill="#FFFFFF", outline="")
        self.create_text(40, 39, text="⇅", fill=T.PRIMARY, font=(T.FONT_FAMILY, 18, "bold"))
        self.create_text(
            74, 29, text="Multicast Upgrade Tool", anchor="w",
            fill="#FFFFFF", font=T.FONT_TITLE,
        )
        self.create_text(
            75, 53,
            text="ONU firmware upgrade & factory reset  ·  EtherType 0x88be",
            anchor="w", fill=T.HEADER_SUB, font=T.FONT_SUBTITLE,
        )

        palette = {
            "idle": ("#4B39B4", "#7A66D6", "#E9E4FB", "#B7AEE3"),
            "scanning": ("#FFFFFF", "", T.PRIMARY, "#3B82F6"),
            "running": ("#FFFFFF", "", T.PRIMARY, T.PRIMARY),
            "success": ("#E7F6EC", "", "#1F7A42", T.SUCCESS),
            "error": ("#FDEBEC", "", T.DANGER, T.DANGER),
        }
        fill, outline, fg, dot = palette.get(self._status_kind, palette["idle"])
        text = self._status_text
        pill_h = 28
        pill_y = height // 2
        text_w = max(46, len(text) * 7 + 18)
        pill_w = text_w + 28
        x2 = width - 22
        x1 = x2 - pill_w
        draw_round_rect(
            self, x1, pill_y - pill_h / 2, x2, pill_y + pill_h / 2,
            pill_h / 2, fill=fill, outline=outline or fill,
        )
        self.create_oval(
            x1 + 13, pill_y - 3, x1 + 19, pill_y + 3, fill=dot, outline=""
        )
        self.create_text(
            x1 + 27, pill_y, text=text, anchor="w", fill=fg,
            font=(T.FONT_FAMILY, 10, "bold"),
        )
        self.create_text(
            x1 - 14, pill_y, text=f"v{__version__}", anchor="e",
            fill=T.HEADER_SUB, font=T.FONT_SMALL,
        )


# --------------------------------------------------------------------------
# Containers
# --------------------------------------------------------------------------

class Card(tk.Frame):
    def __init__(self, parent: tk.Misc, title: Optional[str] = None,
                 subtitle: Optional[str] = None, **kwargs) -> None:
        super().__init__(
            parent, bg=T.CARD, highlightbackground=T.BORDER,
            highlightcolor=T.BORDER, highlightthickness=1, bd=0, **kwargs
        )
        self.body = tk.Frame(self, bg=T.CARD)
        self.body.pack(fill="both", expand=True, padx=14, pady=12)
        self.header = tk.Frame(self.body, bg=T.CARD)
        if title:
            self.header.pack(fill="x", pady=(0, 9))
            self.title_label = tk.Label(
                self.header, text=title, bg=T.CARD, fg=T.TEXT,
                font=T.FONT_SECTION,
            )
            self.title_label.pack(side="left")
            if subtitle:
                self.subtitle_label = tk.Label(
                    self.header, text=subtitle, bg=T.CARD, fg=T.MUTED,
                    font=T.FONT_SMALL,
                )
                self.subtitle_label.pack(side="left", padx=(8, 0), pady=(2, 0))
        else:
            self.header.pack_forget()


class StatTile(tk.Frame):
    def __init__(self, parent: tk.Misc, title: str, accent: str, soft: str) -> None:
        super().__init__(parent, bg=soft, highlightthickness=0)
        tk.Frame(self, bg=accent, width=3).pack(side="left", fill="y")
        inner = tk.Frame(self, bg=soft)
        inner.pack(side="left", fill="both", expand=True, padx=9, pady=6)
        self.value_label = tk.Label(
            inner, text="0", bg=soft, fg=accent, font=T.FONT_STAT, anchor="w"
        )
        self.value_label.pack(fill="x")
        self.title_label = tk.Label(
            inner, text=title.upper(), bg=soft, fg=T.MUTED,
            font=T.FONT_STAT_LABEL, anchor="w",
        )
        self.title_label.pack(fill="x")

    def set_value(self, value: int) -> None:
        text = str(value)
        if self.value_label.cget("text") != text:
            self.value_label.configure(text=text)


# --------------------------------------------------------------------------
# Device table
# --------------------------------------------------------------------------

TREE_COLUMNS = [
    ("device", "Device Name", 1, 100),
    ("sn", "SN", 1, 100),
    ("mac", "MAC", 1, 100),
    ("status", "Status", 1, 100),
    ("progress", "Progress", 1, 100),
    ("blocks", "Received Blocks", 1, 100),
]


class ProgressCell(tk.Frame):
    def __init__(self, parent: tk.Misc, bg: str) -> None:
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(
            self, height=18, bg=bg, highlightthickness=0, bd=0, width=90
        )
        self.canvas.pack(fill="x", expand=True, padx=(10, 8))
        self._fraction = 0.0
        self._color = T.INFO
        self._text = "0%"
        self.canvas.bind("<Configure>", self._redraw)

    def set_background(self, bg: str) -> None:
        self.configure(bg=bg)
        self.canvas.configure(bg=bg)

    def set_progress(self, fraction: float, color: str, text: str) -> None:
        self._fraction = max(0.0, min(1.0, fraction))
        self._color = color
        self._text = text
        self._redraw()

    def _redraw(self, _event=None) -> None:
        c = self.canvas
        c.delete("all")
        width = max(c.winfo_width(), 1)
        height = max(c.winfo_height(), 18)
        y1 = (height - 12) / 2
        y2 = y1 + 12
        draw_round_rect(c, 0, y1, width, y2, 6, fill="#E9ECF5", outline="")
        fill_w = width * self._fraction
        if fill_w > 0:
            if fill_w < 6:
                fill_w = 6
            draw_round_rect(c, 0, y1, fill_w, y2, 6, fill=self._color, outline="")
        text_color = "#FFFFFF" if self._fraction >= 0.45 else T.TEXT
        c.create_text(
            width / 2, height / 2, text=self._text, fill=text_color,
            font=(T.FONT_FAMILY, 9, "bold"),
        )


class DeviceRow:
    def __init__(self, parent: tk.Misc, mac: str, bg: str) -> None:
        self.mac = mac
        self.bg = bg
        self.frame = tk.Frame(parent, bg=bg)
        self.cells: Dict[str, tk.Widget] = {}
        self.status_label: Optional[tk.Label] = None
        self.progress: Optional[ProgressCell] = None
        self.device: Optional[DeviceState] = None


class DeviceTable(tk.Frame):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, bg=T.CARD)
        self._rows: Dict[str, DeviceRow] = {}
        self._order: List[str] = []

        self.header = tk.Frame(self, bg=T.TABLE_HEADER, height=36)
        self.header.pack(fill="x")
        self.header.grid_propagate(False)
        self.header.grid_rowconfigure(0, weight=1)
        for index, (_key, title, weight, minsize) in enumerate(TREE_COLUMNS):
            self.header.grid_columnconfigure(
                index, weight=weight, minsize=minsize, uniform="table"
            )
            label = tk.Label(
                self.header, text=title, bg=T.TABLE_HEADER, fg=T.MUTED,
                font=T.FONT_SMALL_BOLD, anchor="w", padx=10,
            )
            label.grid(row=0, column=index, sticky="nsew")
        self.header.grid_columnconfigure(len(TREE_COLUMNS), minsize=11)

        self.body = tk.Frame(self, bg=T.CARD)
        self.body.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(
            self.body, bg=T.CARD, highlightthickness=0, bd=0, height=180
        )
        self.scroll = ttk.Scrollbar(
            self.body, orient="vertical", command=self.canvas.yview,
            style="Vertical.TScrollbar",
        )
        self.canvas.configure(yscrollcommand=self._on_scroll_set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scroll.pack(side="right", fill="y")
        self.inner = tk.Frame(self.canvas, bg=T.CARD)
        self._window = self.canvas.create_window(
            (0, 0), window=self.inner, anchor="nw"
        )
        self.inner.bind("<Configure>", self._sync_scrollregion)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

        self.empty_label = tk.Label(
            self.body,
            text="No devices discovered yet\nBind an Ethernet interface to start scanning for ONUs",
            bg=T.CARD, fg=T.MUTED, font=T.FONT_BASE, justify="center",
        )
        self.empty_label.place(relx=0.5, rely=0.47, anchor="center")
        self._header_columns: List[Tuple[int, int]] = []

    # ----------------------------------------------------------- scrolling
    def _on_scroll_set(self, first: str, last: str) -> None:
        self.scroll.set(first, last)

    def _sync_scrollregion(self, _event=None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _bind_wheel(self, _event=None) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _unbind_wheel(self, _event=None) -> None:
        self.canvas.unbind_all("<MouseWheel>")

    def _on_mousewheel(self, event) -> None:
        if not self._rows:
            return
        delta = event.delta
        if abs(delta) >= 120:
            steps = int(-delta / 120)
        else:
            steps = -1 if delta > 0 else 1
        self.canvas.yview_scroll(steps, "units")

    # --------------------------------------------------------------- rows
    def _row_bg(self, index: int) -> str:
        return T.ROW_ALT if index % 2 else T.CARD

    def clear(self) -> None:
        for row in self._rows.values():
            row.frame.destroy()
        self._rows.clear()
        self._order.clear()
        self.empty_label.place(relx=0.5, rely=0.47, anchor="center")
        self.empty_label.lift()
        self._sync_scrollregion()

    def _create_row(self, device: DeviceState) -> DeviceRow:
        index = len(self._order)
        bg = self._row_bg(index)
        row = DeviceRow(self.inner, device.mac, bg)
        frame = row.frame
        frame.pack(fill="x")
        for col, (_key, _title, weight, minsize) in enumerate(TREE_COLUMNS):
            frame.grid_columnconfigure(
                col, weight=weight, minsize=minsize, uniform="table"
            )
        frame.grid_rowconfigure(0, minsize=40)

        sn_display = T.truncate_middle(T.sanitize_text(device.sn, "Unknown"), 20)
        labels = {
            "device": tk.Label(
                frame, text=sn_display, bg=bg, fg=T.TEXT,
                font=T.FONT_VALUE_SMALL, anchor="w", padx=10,
            ),
            "sn": tk.Label(
                frame, text=T.truncate_middle(T.sanitize_text(device.sn, "-"), 22),
                bg=bg, fg=T.TEXT, font=T.FONT_TABLE_SMALL,
                anchor="w", padx=10,
            ),
            "mac": tk.Label(
                frame, text=device.mac, bg=bg, fg=T.TEXT,
                font=T.FONT_MONO_SMALL, anchor="w", padx=10,
            ),
            "blocks": tk.Label(
                frame, text="0", bg=bg, fg=T.TEXT,
                font=T.FONT_SMALL, anchor="w", padx=10,
            ),
        }
        for key, label in labels.items():
            col = [c[0] for c in TREE_COLUMNS].index(key)
            label.grid(row=0, column=col, sticky="nsew")
            row.cells[key] = label

        status_col = 3
        badge_holder = tk.Frame(frame, bg=bg)
        badge_holder.grid(row=0, column=status_col, sticky="w", padx=8)
        badge = tk.Label(
            badge_holder, text="", bg=T.NEUTRAL_SOFT, fg=T.NEUTRAL,
            font=(T.FONT_FAMILY, 9, "bold"), padx=6, pady=2,
        )
        badge.pack()
        row.status_label = badge

        progress_col = 4
        progress = ProgressCell(frame, bg)
        progress.grid(row=0, column=progress_col, sticky="ew")
        row.progress = progress

        self._rows[device.mac] = row
        self._order.append(device.mac)
        self.empty_label.place_forget()
        return row

    def update_device(self, device: DeviceState) -> None:
        row = self._rows.get(device.mac)
        if row is None:
            row = self._create_row(device)
        row.device = device
        sn = T.sanitize_text(device.sn, "Unknown")
        sn_short = T.truncate_middle(sn, 20)
        row.cells["device"].configure(text=sn_short)
        row.cells["sn"].configure(text=T.truncate_middle(T.sanitize_text(device.sn, "-"), 22))
        row.cells["mac"].configure(text=device.mac)
        row.cells["blocks"].configure(text=str(device.received_blocks))

        fg, soft = T.status_color(device.status)
        row.status_label.configure(text=T.status_title(device.status), fg=fg, bg=soft)

        self._sync_scrollregion()

    def set_progress_map(self, info: Dict[str, Tuple[float, str, str]]) -> None:
        for mac, (fraction, color, text) in info.items():
            row = self._rows.get(mac)
            if row is not None and row.progress is not None:
                row.progress.set_progress(fraction, color, text)


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def section_label(parent: tk.Misc, text: str) -> tk.Label:
    return tk.Label(
        parent, text=text, bg=T.CARD, fg=T.MUTED,
        font=T.FONT_STAT_LABEL, anchor="w",
    )


def hline(parent: tk.Misc) -> tk.Frame:
    return tk.Frame(parent, bg=T.DIVIDER, height=1)
