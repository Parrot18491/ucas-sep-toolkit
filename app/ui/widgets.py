"""护眼极简风格公共 Tkinter 组件（支持实时主题切换）。"""

from __future__ import annotations

import tkinter as tk
from typing import Callable

from ..theme import FONTS, ThemePalette


class Card(tk.Frame):
    """带 1px 细线边框与舒适留白的极简纸面卡片。"""

    def __init__(
        self,
        parent: tk.Misc,
        palette: ThemePalette,
        title: str = "",
        subtitle: str = "",
        padding: tuple[int, int] = (20, 16),
    ):
        super().__init__(
            parent,
            bg=palette.surface,
            highlightthickness=1,
            highlightbackground=palette.border,
            highlightcolor=palette.border,
            bd=0,
        )
        self._palette = palette
        self._pad_x, self._pad_y = padding
        self._title_label: tk.Label | None = None
        self._subtitle_label: tk.Label | None = None
        self._header: tk.Frame | None = None

        self.inner = tk.Frame(self, bg=palette.surface)
        self.inner.pack(fill="both", expand=True, padx=self._pad_x, pady=self._pad_y)

        if title or subtitle:
            self._header = tk.Frame(self.inner, bg=palette.surface)
            self._header.pack(fill="x", pady=(0, 12))
            if title:
                self._title_label = tk.Label(
                    self._header,
                    text=title,
                    font=FONTS["h2"],
                    fg=palette.ink,
                    bg=palette.surface,
                    anchor="w",
                )
                self._title_label.pack(fill="x")
            if subtitle:
                self._subtitle_label = tk.Label(
                    self._header,
                    text=subtitle,
                    font=FONTS["small"],
                    fg=palette.ink_secondary,
                    bg=palette.surface,
                    anchor="w",
                    justify="left",
                )
                self._subtitle_label.pack(fill="x", pady=(3, 0))

        self.body = tk.Frame(self.inner, bg=palette.surface)
        self.body.pack(fill="both", expand=True)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.configure(
            bg=palette.surface,
            highlightbackground=palette.border,
            highlightcolor=palette.border,
        )
        self.inner.configure(bg=palette.surface)
        self.body.configure(bg=palette.surface)
        if self._header is not None:
            self._header.configure(bg=palette.surface)
        if self._title_label is not None:
            self._title_label.configure(fg=palette.ink, bg=palette.surface)
        if self._subtitle_label is not None:
            self._subtitle_label.configure(fg=palette.ink_secondary, bg=palette.surface)


class FlatButton(tk.Frame):
    """极简扁平按钮，支持 primary / secondary / ghost / danger 四种语义样式。"""

    def __init__(
        self,
        parent: tk.Misc,
        palette: ThemePalette,
        text: str,
        command: Callable[[], None] | None = None,
        variant: str = "secondary",
        padx: int = 14,
        pady: int = 7,
        font: tuple | None = None,
    ):
        super().__init__(parent, bd=0, highlightthickness=1)
        self._palette = palette
        self._variant = variant
        self._command = command
        self._enabled = True
        self._hovered = False

        self._label = tk.Label(
            self,
            text=text,
            font=font or (FONTS["body_bold"] if variant == "primary" else FONTS["body"]),
            padx=padx,
            pady=pady,
            cursor="hand2",
        )
        self._label.pack(fill="both", expand=True)

        for widget in (self, self._label):
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)
            widget.bind("<ButtonRelease-1>", self._on_click)

        self.apply_theme(palette)

    def _colors(self) -> tuple[str, str, str]:
        p = self._palette
        if not self._enabled:
            return p.surface_subtle, p.ink_muted, p.border
        if self._variant == "primary":
            bg = p.accent_hover if self._hovered else p.accent
            return bg, p.accent_fg, bg
        if self._variant == "danger":
            bg = p.danger_bg if self._hovered else p.surface
            return bg, p.danger, p.danger if self._hovered else p.border_strong
        if self._variant == "ghost":
            bg = p.surface_subtle if self._hovered else p.surface
            return bg, p.ink_secondary if not self._hovered else p.ink, bg
        # secondary
        bg = p.surface_subtle if self._hovered else p.surface
        border = p.border_strong if self._hovered else p.border
        return bg, p.ink, border

    def _refresh(self) -> None:
        bg, fg, border = self._colors()
        cursor = "hand2" if self._enabled else "arrow"
        self.configure(
            bg=bg,
            highlightbackground=border,
            highlightcolor=border,
            cursor=cursor,
        )
        self._label.configure(bg=bg, fg=fg, cursor=cursor)

    def _on_enter(self, _event: tk.Event) -> None:
        if self._enabled:
            self._hovered = True
            self._refresh()

    def _on_leave(self, _event: tk.Event) -> None:
        self._hovered = False
        self._refresh()

    def _on_click(self, _event: tk.Event) -> None:
        if self._enabled and self._command:
            self._command()

    def set_text(self, text: str) -> None:
        self._label.configure(text=text)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self._hovered = False
        self._refresh()

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._refresh()


class StatusPill(tk.Frame):
    """低饱和状态胶囊（neutral / success / warn / danger）。"""

    def __init__(
        self,
        parent: tk.Misc,
        palette: ThemePalette,
        text: str = "未检测",
        tone: str = "neutral",
    ):
        super().__init__(parent, bd=0, highlightthickness=1)
        self._palette = palette
        self._tone = tone
        self._text = text

        self._dot = tk.Label(self, text="●", font=(FONTS["caption"][0], 7))
        self._dot.pack(side="left", padx=(8, 3), pady=3)
        self._label = tk.Label(self, text=text, font=FONTS["small"])
        self._label.pack(side="left", padx=(0, 9), pady=3)
        self._refresh()

    def set_state(self, text: str, tone: str = "neutral") -> None:
        self._text = text
        self._tone = tone
        self._label.configure(text=text)
        self._refresh()

    def _refresh(self) -> None:
        p = self._palette
        if self._tone == "success":
            bg, fg, border = p.success_bg, p.success, p.success_bg
        elif self._tone == "warn":
            bg, fg, border = p.warn_bg, p.warn, p.warn_bg
        elif self._tone == "danger":
            bg, fg, border = p.danger_bg, p.danger, p.danger_bg
        else:
            bg, fg, border = p.surface_subtle, p.ink_secondary, p.border
        self.configure(bg=bg, highlightbackground=border, highlightcolor=border)
        self._dot.configure(bg=bg, fg=fg)
        self._label.configure(bg=bg, fg=fg)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._refresh()


class ScrollableFrame(tk.Frame):
    """自适应宽度的平滑滚动容器，用于主工作区内容。"""

    def __init__(self, parent: tk.Misc, palette: ThemePalette):
        super().__init__(parent, bg=palette.bg, bd=0, highlightthickness=0)
        self._palette = palette

        self.canvas = tk.Canvas(
            self,
            bg=palette.bg,
            bd=0,
            highlightthickness=0,
            yscrollincrement=20,
        )
        self.scrollbar = tk.Scrollbar(
            self, orient="vertical", command=self.canvas.yview, width=10
        )
        self.content = tk.Frame(self.canvas, bg=palette.bg)

        self._window_id = self.canvas.create_window((0, 0), window=self.content, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        self.content.bind("<Configure>", self._on_content_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

    def _on_content_configure(self, _event: tk.Event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._window_id, width=event.width)

    def _on_mousewheel(self, event: tk.Event) -> None:
        if self.content.winfo_reqheight() <= self.canvas.winfo_height():
            return
        delta = int(-1 * (event.delta / 120))
        if delta != 0:
            self.canvas.yview_scroll(delta * 2, "units")

    def _bind_wheel(self, _event: tk.Event) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _unbind_wheel(self, _event: tk.Event) -> None:
        self.canvas.unbind_all("<MouseWheel>")

    def scroll_to_top(self) -> None:
        self.canvas.yview_moveto(0.0)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.configure(bg=palette.bg)
        self.canvas.configure(bg=palette.bg)
        self.content.configure(bg=palette.bg)


class LogDrawer(tk.Frame):
    """底部极简状态条 + 可折叠运行日志抽屉。"""

    def __init__(
        self,
        parent: tk.Misc,
        palette: ThemePalette,
        on_cancel: Callable[[], None],
        on_toggle: Callable[[bool], None] | None = None,
        initial_expanded: bool = False,
    ):
        super().__init__(parent, bg=palette.surface, bd=0, highlightthickness=0)
        self._palette = palette
        self._on_toggle = on_toggle
        self._expanded = initial_expanded
        self._progress_value: float | None = 0.0
        self._running = False
        self._pulse_pos = 0.0
        self._pulse_job: str | None = None

        self._top_line = tk.Frame(self, height=1, bg=palette.border)
        self._top_line.pack(fill="x")

        self._bar = tk.Frame(self, bg=palette.surface)
        self._bar.pack(fill="x", padx=18, pady=9)

        self._status_dot = tk.Label(
            self._bar, text="●", font=(FONTS["caption"][0], 7), fg=palette.ink_muted, bg=palette.surface
        )
        self._status_dot.pack(side="left", padx=(0, 6))

        self._status_label = tk.Label(
            self._bar,
            text="就绪",
            font=FONTS["small"],
            fg=palette.ink_secondary,
            bg=palette.surface,
            anchor="w",
        )
        self._status_label.pack(side="left", fill="x", expand=True)

        self._progress_canvas = tk.Canvas(
            self._bar, width=130, height=5, bg=palette.surface_subtle, bd=0, highlightthickness=0
        )
        self._progress_canvas.pack(side="left", padx=(10, 12))
        self._progress_canvas.pack_forget()

        self._cancel_btn = FlatButton(
            self._bar,
            palette,
            text="取消",
            command=on_cancel,
            variant="danger",
            padx=10,
            pady=3,
            font=FONTS["small"],
        )
        self._cancel_btn.pack(side="left", padx=(0, 8))
        self._cancel_btn.pack_forget()

        self._clear_btn = FlatButton(
            self._bar,
            palette,
            text="清空",
            command=self.clear_logs,
            variant="ghost",
            padx=8,
            pady=3,
            font=FONTS["small"],
        )

        self._toggle_btn = FlatButton(
            self._bar,
            palette,
            text="收起日志 ▾" if self._expanded else "运行日志 ▴",
            command=self.toggle,
            variant="ghost",
            padx=9,
            pady=3,
            font=FONTS["small"],
        )
        self._toggle_btn.pack(side="right")
        if self._expanded:
            self._clear_btn.pack(side="right", padx=(0, 4))

        self._drawer = tk.Frame(self, bg=palette.log_bg)
        self._drawer_line = tk.Frame(self._drawer, height=1, bg=palette.border)
        self._drawer_line.pack(fill="x")

        self._text_wrap = tk.Frame(self._drawer, bg=palette.log_bg)
        self._text_wrap.pack(fill="both", expand=True, padx=16, pady=(8, 10))

        self._text = tk.Text(
            self._text_wrap,
            height=7,
            wrap="word",
            bd=0,
            highlightthickness=0,
            font=FONTS["mono"],
            bg=palette.log_bg,
            fg=palette.ink_secondary,
            insertbackground=palette.ink,
            state="disabled",
        )
        self._text_scroll = tk.Scrollbar(
            self._text_wrap, orient="vertical", command=self._text.yview, width=10
        )
        self._text.configure(yscrollcommand=self._text_scroll.set)
        self._text.pack(side="left", fill="both", expand=True)
        self._text_scroll.pack(side="right", fill="y")

        self._configure_log_tags()
        if self._expanded:
            self._drawer.pack(fill="x")

    def _configure_log_tags(self) -> None:
        p = self._palette
        self._text.tag_configure("time", foreground=p.ink_muted)
        self._text.tag_configure("info", foreground=p.ink_secondary)
        self._text.tag_configure("success", foreground=p.success)
        self._text.tag_configure("warn", foreground=p.warn)
        self._text.tag_configure("error", foreground=p.danger)
        self._text.tag_configure("debug", foreground=p.ink_muted)

    def toggle(self) -> None:
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        if self._expanded:
            self._toggle_btn.set_text("收起日志 ▾")
            self._clear_btn.pack(side="right", padx=(0, 4))
            self._drawer.pack(fill="x")
        else:
            self._toggle_btn.set_text("运行日志 ▴")
            self._clear_btn.pack_forget()
            self._drawer.pack_forget()
        if self._on_toggle:
            self._on_toggle(self._expanded)

    def set_status(self, message: str, tone: str = "neutral") -> None:
        self._status_label.configure(text=message)
        p = self._palette
        color_map = {
            "neutral": p.ink_muted,
            "running": p.accent,
            "success": p.success,
            "warn": p.warn,
            "danger": p.danger,
        }
        self._status_dot.configure(fg=color_map.get(tone, p.ink_muted))

    def set_running(self, running: bool) -> None:
        self._running = running
        if running:
            self._progress_canvas.pack(side="left", padx=(10, 12))
            self._cancel_btn.pack(side="left", padx=(0, 8))
            self.set_progress(None)
        else:
            self._stop_pulse()
            self._progress_canvas.pack_forget()
            self._cancel_btn.pack_forget()

    def set_progress(self, value: float | None) -> None:
        self._progress_value = value
        self._stop_pulse()
        if value is None:
            if self._running:
                self._animate_pulse()
            return
        clamped = max(0.0, min(1.0, float(value)))
        self._draw_bar(0.0, clamped)

    def _draw_bar(self, start_ratio: float, end_ratio: float) -> None:
        w = 130
        h = 5
        self._progress_canvas.delete("all")
        self._progress_canvas.create_rectangle(
            0, 0, w, h, fill=self._palette.surface_subtle, outline=""
        )
        self._progress_canvas.create_rectangle(
            int(w * start_ratio),
            0,
            int(w * end_ratio),
            h,
            fill=self._palette.accent,
            outline="",
        )

    def _animate_pulse(self) -> None:
        if not self._running or self._progress_value is not None:
            return
        self._pulse_pos = (self._pulse_pos + 0.06) % 1.35
        start = max(0.0, self._pulse_pos - 0.35)
        end = min(1.0, self._pulse_pos)
        self._draw_bar(start, end)
        self._pulse_job = self.after(60, self._animate_pulse)

    def _stop_pulse(self) -> None:
        if self._pulse_job is not None:
            try:
                self.after_cancel(self._pulse_job)
            except Exception:
                pass
            self._pulse_job = None

    def append_log(self, timestamp: str, message: str, level: str = "info") -> None:
        tag = level if level in ("info", "success", "warn", "error", "debug") else "info"
        self._text.configure(state="normal")
        self._text.insert("end", f"[{timestamp}] ", "time")
        self._text.insert("end", f"{message}\n", tag)
        self._text.see("end")
        self._text.configure(state="disabled")

    def clear_logs(self) -> None:
        self._text.configure(state="normal")
        self._text.delete("1.0", "end")
        self._text.configure(state="disabled")

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.configure(bg=palette.surface)
        self._top_line.configure(bg=palette.border)
        self._bar.configure(bg=palette.surface)
        self._status_dot.configure(bg=palette.surface)
        self._status_label.configure(bg=palette.surface, fg=palette.ink_secondary)
        self._progress_canvas.configure(bg=palette.surface_subtle)
        self._cancel_btn.apply_theme(palette)
        self._clear_btn.apply_theme(palette)
        self._toggle_btn.apply_theme(palette)
        self._drawer.configure(bg=palette.log_bg)
        self._drawer_line.configure(bg=palette.border)
        self._text_wrap.configure(bg=palette.log_bg)
        self._text.configure(
            bg=palette.log_bg,
            fg=palette.ink_secondary,
            insertbackground=palette.ink,
        )
        self._configure_log_tags()
