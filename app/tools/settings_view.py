"""偏好设置页面：护眼主题切换、浏览器运行模式、导出目录与会话清理。"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

from ..config import BROWSER_PROFILE_DIR
from ..core.session import BrowserSessionManager
from ..theme import DARK_THEMES, FONTS, LIGHT_THEMES, THEMES, ThemePalette
from ..ui.widgets import Card, FlatButton
from .base import BaseTool, ToolContext, ToolPanel


class SettingsPanel(ToolPanel):
    """护眼主题与基础运行偏好设置。"""

    def __init__(self, parent: tk.Misc, ctx: ToolContext):
        super().__init__(parent, ctx)
        p = ctx.palette
        self._cards: list[Card] = []
        self._buttons: list[FlatButton] = []
        self._busy_buttons: list[FlatButton] = []
        self._surface_frames: list[tk.Frame] = []
        self._labels_primary: list[tk.Label] = []
        self._labels_secondary: list[tk.Label] = []
        self._theme_cards: dict[str, tuple[tk.Frame, tk.Frame, tk.Label, tk.Label]] = {}

        # 1. 护眼主题（浅色 5 套 + 深色 4 套）
        theme_card = Card(
            self,
            p,
            title="护眼主题配色",
            subtitle="浅色纸面（5 套）与桌面深色（4 套），点击即刻生效并自动保存。",
        )
        theme_card.pack(fill="x", pady=(0, 16))
        self._cards.append(theme_card)

        for idx_g, (group_title, keys) in enumerate(
            (("浅色纸面", LIGHT_THEMES), ("桌面深色", DARK_THEMES))
        ):
            grp_lbl = tk.Label(
                theme_card.body,
                text=group_title,
                font=FONTS["small"],
                fg=p.ink_secondary,
                bg=p.surface,
                anchor="w",
            )
            grp_lbl.pack(fill="x", pady=(0 if idx_g == 0 else 12, 6))
            self._labels_secondary.append(grp_lbl)

            swatch_row = tk.Frame(theme_card.body, bg=p.surface)
            swatch_row.pack(fill="x")
            self._surface_frames.append(swatch_row)

            for key in keys:
                tp = THEMES[key]
                box = tk.Frame(
                    swatch_row,
                    bg=p.surface,
                    highlightthickness=1,
                    highlightbackground=p.border,
                    cursor="hand2",
                )
                box.pack(side="left", padx=(0, 10), pady=2)

                inner = tk.Frame(box, bg=p.surface, cursor="hand2")
                inner.pack(padx=12, pady=9)

                color_chip = tk.Frame(
                    inner,
                    width=52,
                    height=24,
                    bg=tp.bg,
                    highlightthickness=1,
                    highlightbackground=tp.border_strong,
                    cursor="hand2",
                )
                color_chip.pack_propagate(False)
                color_chip.pack(pady=(0, 6))

                # 色卡底部放一条细强调色条，方便区分不同深色/浅色主题的调性
                accent_strip = tk.Frame(color_chip, height=4, bg=tp.accent, cursor="hand2")
                accent_strip.pack(side="bottom", fill="x")

                name_lbl = tk.Label(inner, text=tp.label, font=FONTS["small"], fg=p.ink, bg=p.surface, cursor="hand2")
                name_lbl.pack()

                state_lbl = tk.Label(inner, text="", font=FONTS["caption"], fg=p.accent, bg=p.surface, cursor="hand2")
                state_lbl.pack(pady=(2, 0))

                for widget in (box, inner, color_chip, accent_strip, name_lbl, state_lbl):
                    widget.bind("<ButtonRelease-1>", lambda _e, k=key: self._select_theme(k))

                self._theme_cards[key] = (box, inner, name_lbl, state_lbl)

        # 2. 浏览器与会话策略
        browser_card = Card(
            self,
            p,
            title="浏览器与会话策略",
            subtitle="控制工具执行时默认使用后台静默 Edge，或直接显示浏览器窗口便于观察执行过程。",
        )
        browser_card.pack(fill="x", pady=(0, 16))
        self._cards.append(browser_card)

        self._headless_var = tk.BooleanVar(value=ctx.headless_default)
        mode_row = tk.Frame(browser_card.body, bg=p.surface)
        mode_row.pack(fill="x", pady=(0, 12))
        self._surface_frames.append(mode_row)

        self._rb_silent = tk.Radiobutton(
            mode_row,
            text="后台静默优先（推荐：平时不弹窗，仅登录过期时弹出 Edge）",
            variable=self._headless_var,
            value=True,
            command=self._save_browser_mode,
            font=FONTS["body"],
            anchor="w",
            cursor="hand2",
        )
        self._rb_silent.pack(fill="x", pady=(0, 4))

        self._rb_headed = tk.Radiobutton(
            mode_row,
            text="始终显示 Edge 窗口（适合调试或直观查看自动化每一步）",
            variable=self._headless_var,
            value=False,
            command=self._save_browser_mode,
            font=FONTS["body"],
            anchor="w",
            cursor="hand2",
        )
        self._rb_headed.pack(fill="x")

        profile_lbl = tk.Label(
            browser_card.body,
            text=f"本地会话目录：{BROWSER_PROFILE_DIR}",
            font=FONTS["small"],
            fg=p.ink_secondary,
            bg=p.surface,
            anchor="w",
        )
        profile_lbl.pack(fill="x", pady=(4, 10))
        self._labels_secondary.append(profile_lbl)

        session_btns = tk.Frame(browser_card.body, bg=p.surface)
        session_btns.pack(fill="x")
        self._surface_frames.append(session_btns)

        open_profile_btn = FlatButton(
            session_btns,
            p,
            text="打开会话目录",
            command=lambda: ctx.open_path_in_explorer(BROWSER_PROFILE_DIR),
            variant="secondary",
        )
        open_profile_btn.pack(side="left", padx=(0, 10))
        self._buttons.append(open_profile_btn)

        clear_btn = FlatButton(
            session_btns,
            p,
            text="清空登录会话",
            command=self._clear_session_profile,
            variant="danger",
        )
        clear_btn.pack(side="left")
        self._buttons.append(clear_btn)
        self._busy_buttons.append(clear_btn)

        # 3. 导出目录设置
        export_card = Card(
            self,
            p,
            title="默认导出目录",
            subtitle="后续工具导出的表格、文档或课件默认保存到此目录。",
        )
        export_card.pack(fill="x")
        self._cards.append(export_card)

        self._export_path_lbl = tk.Label(
            export_card.body,
            text=str(ctx.export_dir),
            font=FONTS["mono"],
            fg=p.ink,
            bg=p.surface,
            anchor="w",
        )
        self._export_path_lbl.pack(fill="x", pady=(0, 12))
        self._labels_primary.append(self._export_path_lbl)

        export_btns = tk.Frame(export_card.body, bg=p.surface)
        export_btns.pack(fill="x")
        self._surface_frames.append(export_btns)

        choose_dir_btn = FlatButton(
            export_btns,
            p,
            text="更改导出目录...",
            command=self._choose_export_dir,
            variant="secondary",
        )
        choose_dir_btn.pack(side="left", padx=(0, 10))
        self._buttons.append(choose_dir_btn)

        open_export_btn = FlatButton(
            export_btns,
            p,
            text="在资源管理器中打开",
            command=lambda: ctx.open_path_in_explorer(ctx.export_dir),
            variant="ghost",
        )
        open_export_btn.pack(side="left")
        self._buttons.append(open_export_btn)

        self.apply_theme(p)

    def _select_theme(self, key: str) -> None:
        self.ctx.settings.set("theme", key)
        self.ctx.theme_manager.set_theme(key)

    def _save_browser_mode(self) -> None:
        headless = bool(self._headless_var.get())
        self.ctx.settings.set("headless_default", headless)
        mode_desc = "后台静默优先" if headless else "始终显示 Edge 窗口"
        self.ctx.log_local(f"已更新浏览器默认策略：{mode_desc}", "info")

    def _choose_export_dir(self) -> None:
        selected = filedialog.askdirectory(
            title="选择默认导出目录",
            initialdir=str(self.ctx.export_dir),
        )
        if not selected:
            return
        path = Path(selected)
        path.mkdir(parents=True, exist_ok=True)
        self.ctx.settings.set("export_dir", str(path))
        self._export_path_lbl.configure(text=str(path))
        self.ctx.log_local(f"已更改默认导出目录：{path}", "success")

    def _clear_session_profile(self) -> None:
        if self.ctx.runner.is_running:
            self.ctx.log_local("当前有任务正在使用浏览器，请先等待任务结束再清空会话。", "warn")
            return
        confirmed = messagebox.askyesno(
            "清空登录会话",
            "将删除本工具本地保存的 Edge 登录缓存（不会影响你系统日常使用的 Edge 浏览器）。\n下次使用需重新登录 SEP，确定继续吗？",
        )
        if not confirmed:
            return
        BrowserSessionManager.clear_profile(BROWSER_PROFILE_DIR)
        self.ctx.update_session_state(
            "unknown",
            "已清空本地 Edge 登录会话，请重新登录 SEP。",
            {"sep": None, "jwxk": None, "mooc": None},
        )
        self.ctx.log_local("已清空本地 Edge 登录会话缓存。", "warn")

    def on_task_busy_changed(self, busy: bool) -> None:
        for btn in self._busy_buttons:
            btn.set_enabled(not busy)

    def apply_theme(self, palette: ThemePalette) -> None:
        super().apply_theme(palette)
        for card in self._cards:
            card.apply_theme(palette)
        for btn in self._buttons:
            btn.apply_theme(palette)
        for frame in self._surface_frames:
            frame.configure(bg=palette.surface)
        for lbl in self._labels_primary:
            lbl.configure(fg=palette.ink, bg=palette.surface)
        for lbl in self._labels_secondary:
            lbl.configure(fg=palette.ink_secondary, bg=palette.surface)

        for rb in (self._rb_silent, self._rb_headed):
            rb.configure(
                bg=palette.surface,
                fg=palette.ink,
                activebackground=palette.surface,
                activeforeground=palette.ink,
                selectcolor=palette.surface_subtle,
            )

        active_key = self.ctx.theme_manager.key
        for key, (box, inner, name_lbl, state_lbl) in self._theme_cards.items():
            is_active = key == active_key
            border = palette.accent if is_active else palette.border
            bg = palette.surface_subtle if is_active else palette.surface
            box.configure(
                bg=bg,
                highlightbackground=border,
                highlightcolor=border,
                highlightthickness=2 if is_active else 1,
            )
            inner.configure(bg=bg)
            name_lbl.configure(fg=palette.ink, bg=bg)
            state_lbl.configure(
                text="当前使用" if is_active else "切换",
                fg=palette.accent if is_active else palette.ink_muted,
                bg=bg,
            )


class SettingsTool(BaseTool):
    tool_id = "settings"
    name = "偏好设置"
    category = "system"
    summary = "切换护眼配色主题、配置浏览器运行模式与本地导出目录"

    def create_panel(self, parent: tk.Misc, ctx: ToolContext) -> ToolPanel:
        return SettingsPanel(parent, ctx)
