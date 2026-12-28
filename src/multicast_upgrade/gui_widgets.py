"""Reusable Tkinter widgets for the Multicast Upgrade Tool GUI."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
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
            ("selected", T.TEXT),
        ],
        indicatorcolor=[
            ("disabled", T.NEUTRAL_SOFT),
            ("selected", T.PRIMARY),
            ("active", T.PRIMARY_SOFT),
        ],
    )
    style.configure(
        "TCombobox",
        fieldbackground="#FBFBFD",
        background=T.CARD,
        foreground=T.TEXT,
        arrowcolor=T.MUTED,
        bordercolor=T.BORDER,
        lightcolor=T.BORDER,
        darkcolor=T.BORDER,
        padding=(9, 7),
        arrowsize=13,
        relief="flat",
    )
    style.map(
        "TCombobox",
        fieldbackground=[
            ("disabled", T.NEUTRAL_SOFT),
            ("readonly", "#FBFBFD"),
        ],
        foreground=[("disabled", T.SUBTLE), ("readonly", T.TEXT)],
        arrowcolor=[("disabled", T.SUBTLE), ("active", T.PRIMARY)],
        bordercolor=[("focus", T.PRIMARY), ("hover", "#C7C7CC")],
    )
    style.configure(
        "Vertical.TScrollbar",
        troughcolor=T.CARD,
        background="#D2D2D7",
        bordercolor=T.CARD,
        lightcolor="#D2D2D7",
        darkcolor="#D2D2D7",
        arrowcolor=T.SUBTLE,
        gripcount=0,
        arrowsize=11,
        width=10,
    )
    style.map("Vertical.TScrollbar", background=[("active", "#B8B8BF")])
    root.option_add("*TCombobox*Listbox.font", T.FONT_SMALL)
    root.option_add("*TCombobox*Listbox.background", T.CARD)
    root.option_add("*TCombobox*Listbox.foreground", T.TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", T.PRIMARY_SOFT)
    root.option_add("*TCombobox*Listbox.selectForeground", T.PRIMARY)
    return style


# --------------------------------------------------------------------------
# Rounded push button drawn on a canvas (Apple-style capsule corners)
# --------------------------------------------------------------------------

_BUTTON_KINDS: Dict[str, Dict[str, object]] = {
    "primary": {
        "fill": T.PRIMARY,
        "hover": T.PRIMARY_HOVER,
        "active": T.PRIMARY_ACTIVE,
        "fg": "#FFFFFF",
        "outline": T.PRIMARY,
        "disabled_fill": "#DCDCE1",
        "disabled_fg": "#A1A1A6",
        "radius": 8,
    },
    "danger": {
        "fill": T.DANGER,
        "hover": T.DANGER_HOVER,
        "active": T.DANGER_ACTIVE,
        "fg": "#FFFFFF",
        "outline": T.DANGER,
        "disabled_fill": "#F2F2F7",
        "disabled_fg": "#A1A1A6",
        "radius": 8,
    },
    "secondary": {
        "fill": "#F5F5F7",
        "hover": "#EBEBF0",
        "active": "#E2E2E7",
        "fg": T.TEXT,
        "outline": "#E0E0E5",
        "disabled_fill": "#F7F7F9",
        "disabled_fg": "#B8B8BD",
        "radius": 8,
    },
    "ghost": {
        "fill": T.CARD,
        "hover": T.NEUTRAL_SOFT,
        "active": "#E8E8ED",
        "fg": T.PRIMARY,
        "outline": T.CARD,
        "disabled_fill": T.CARD,
        "disabled_fg": T.SUBTLE,
        "radius": 7,
    },
}


class RoundButton(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], None],
        kind: str = "primary",
        height: int = 32,
        pad_x: int = 16,
        font: Optional[Tuple] = None,
    ) -> None:
        self._palette = _BUTTON_KINDS.get(kind, _BUTTON_KINDS["primary"])
        self._text = text
        self._command = command
        self._height = height
        self._pad_x = pad_x
        self._font = font or T.FONT_SMALL_BOLD
        self._enabled = True
        self._hover = False
        self._pressed = False
        measured = tkfont.Font(root=parent, font=self._font).measure(text)
        width = int(measured + pad_x * 2)
        try:
            bg = parent.cget("bg")
        except tk.TclError:
            bg = T.CARD
        super().__init__(
            parent, width=width, height=height, bg=bg,
            highlightthickness=0, bd=0, cursor="pointinghand",
        )
        self._bg = bg
        self.bind("<Configure>", self._redraw)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if not enabled:
            self._hover = False
            self._pressed = False
        self.configure(cursor="pointinghand" if enabled else "arrow")
        self._redraw()

    def set_text(self, text: str) -> None:
        if text == self._text:
            return
        self._text = text
        measured = tkfont.Font(root=self, font=self._font).measure(text)
        self.configure(width=int(measured + self._pad_x * 2))
        self._redraw()

    def _on_enter(self, _event=None) -> None:
        if self._enabled:
            self._hover = True
            self._redraw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._pressed = False
        self._redraw()

    def _on_press(self, _event=None) -> None:
        if not self._enabled:
            return
        self._pressed = True
        self._redraw()

    def _on_release(self, event) -> None:
        if not self._enabled or not self._pressed:
            return
        self._pressed = False
        self._redraw()
        inside = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        if inside and self._command is not None:
            self._command()

    def _redraw(self, _event=None) -> None:
        self.delete("all")
        p = self._palette
        width = max(self.winfo_width(), 2)
        height = max(self.winfo_height(), 2)
        if not self._enabled:
            fill = p["disabled_fill"]
            fg = p["disabled_fg"]
            outline = fill
        elif self._pressed:
            fill = p["active"]
            fg = p["fg"]
            outline = fill
        elif self._hover:
            fill = p["hover"]
            fg = p["fg"]
            outline = fill
        else:
            fill = p["fill"]
            fg = p["fg"]
            outline = p["outline"]
        inset = 1
        draw_round_rect(
            self, inset, inset, width - inset, height - inset,
            float(p["radius"]), fill=fill, outline=outline, width=1,
        )
        self.create_text(
            width / 2, height / 2, text=self._text, fill=fg, font=self._font,
        )


# --------------------------------------------------------------------------
# Header
# --------------------------------------------------------------------------

class HeaderBar(tk.Canvas):
    def __init__(self, parent: tk.Misc, **kwargs) -> None:
        super().__init__(
            parent, height=76, highlightthickness=0, bd=0, bg=T.HEADER_BG, **kwargs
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
        height = max(self.winfo_height(), 76)
        self.configure(bg=T.HEADER_BG)
        self.create_rectangle(0, 0, width, height, fill=T.HEADER_BG, outline="")
        self.create_line(0, height - 1, width, height - 1, fill=T.BORDER)

        # App icon tile: rounded blue square with the transfer glyph.
        tile_y = (height - 38) / 2
        draw_round_rect(
            self, 20, tile_y, 58, tile_y + 38, 10,
            fill=T.PRIMARY, outline=T.PRIMARY,
        )
        self.create_text(
            39, height / 2 - 1, text="⇅", fill="#FFFFFF",
            font=(T.FONT_FAMILY, 18, "bold"),
        )
        self.create_text(
            72, 29, text="Multicast Upgrade Tool", anchor="w",
            fill=T.TEXT, font=T.FONT_TITLE,
        )
        self.create_text(
            73, 52,
            text="ONU firmware upgrade & factory reset  ·  EtherType 0x88be",
            anchor="w", fill=T.HEADER_SUB, font=T.FONT_SUBTITLE,
        )

        palette = {
            "idle": (T.CHIP_BG, T.MUTED, T.SUBTLE),
            "scanning": (T.PRIMARY_SOFT, T.PRIMARY, T.PRIMARY),
            "running": (T.PRIMARY_SOFT, T.PRIMARY, T.PRIMARY),
            "success": (T.SUCCESS_SOFT, T.SUCCESS, T.SUCCESS),
            "error": (T.DANGER_SOFT, T.DANGER, T.DANGER),
        }
        fill, fg, dot = palette.get(self._status_kind, palette["idle"])
        text = self._status_text
        pill_h = 28
        pill_y = height // 2
        text_w = max(46, len(text) * 7 + 18)
        pill_w = text_w + 28
        x2 = width - 24
        x1 = x2 - pill_w
        draw_round_rect(
            self, x1, pill_y - pill_h / 2, x2, pill_y + pill_h / 2,
            pill_h / 2, fill=fill, outline=fill,
        )
        self.create_oval(
            x1 + 13, pill_y - 3, x1 + 19, pill_y + 3, fill=dot, outline=""
        )
        self.create_text(
            x1 + 27, pill_y, text=text, anchor="w", fill=fg,
            font=(T.FONT_FAMILY, 12, "bold"),
        )
        self.create_text(
            x1 - 14, pill_y, text=f"Version {__version__}", anchor="e",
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
        self.body.pack(fill="both", expand=True, padx=16, pady=14)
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
        inner = tk.Frame(self, bg=soft)
        inner.pack(side="left", fill="both", expand=True, padx=12, pady=9)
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
        draw_round_rect(c, 0, y1, width, y2, 6, fill=T.TRACK, outline="")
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

        sn_display = T.truncate_middle(T.sanitize_text(device.sn, "Unknown"), 14)
        labels = {
            "device": tk.Label(
                frame, text=sn_display, bg=bg, fg=T.TEXT,
                font=T.FONT_VALUE_SMALL, anchor="w", padx=10,
            ),
            "sn": tk.Label(
                frame, text=T.truncate_middle(T.sanitize_text(device.sn, "-"), 15),
                bg=bg, fg=T.TEXT, font=T.FONT_TABLE_SMALL,
                anchor="w", padx=10,
            ),
            "mac": tk.Label(
                frame, text=device.mac, bg=bg, fg=T.TEXT,
                font=(T.FONT_MONO, 10), anchor="w", padx=10,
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
        sn_short = T.truncate_middle(sn, 14)
        row.cells["device"].configure(text=sn_short)
        row.cells["sn"].configure(text=T.truncate_middle(T.sanitize_text(device.sn, "-"), 15))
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
