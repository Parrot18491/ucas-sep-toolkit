"""主窗口框架：左侧极简导航栏 + 顶部状态栏 + 模块工作区 + 底部日志抽屉。"""

from __future__ import annotations

import ctypes
import time
import tkinter as tk
from typing import Callable

from ..config import APP_EN_NAME, APP_NAME, APP_SUBTITLE, APP_VERSION, SEP_CARD_URL
from ..core.runner import TaskEvent, TaskHandle, TaskRunner
from ..storage import SettingsStore
from ..theme import (
    DARK_THEMES,
    FONTS,
    LIGHT_THEMES,
    THEME_ORDER,
    THEMES,
    ThemeManager,
    ThemePalette,
)
from ..tools.base import BaseTool, ToolContext, ToolPanel
from ..tools.registry import ToolRegistry, build_default_registry
from .widgets import FlatButton, LogDrawer, ScrollableFrame, StatusPill


def enable_windows_dpi_awareness() -> None:
    """在 Windows 高分屏下启用系统 DPI 感知，确保字体与 1px 线条清晰锐利。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()  # type: ignore[attr-defined]
        except Exception:
            pass


def compute_centered_half_geometry(
    screen_w: int,
    screen_h: int,
    min_w: int = 880,
    min_h: int = 560,
) -> tuple[int, int, int, int]:
    """计算居中且占屏幕 1/2 面积的窗口尺寸与坐标（√0.5 ≈ 0.707）。"""
    scale = 0.707
    target_w = max(min_w, int(round(screen_w * scale)))
    target_h = max(min_h, int(round(screen_h * scale)))
    w = min(target_w, max(min_w, screen_w - 60))
    h = min(target_h, max(min_h, screen_h - 90))
    x = max(0, (screen_w - w) // 2)
    # 略向上偏移 18px，视觉上扣除底部任务栏后更居中
    y = max(0, (screen_h - h) // 2 - 18)
    return w, h, x, y


class SidebarNavItem(tk.Frame):
    """左侧边栏极简导航项（带左侧细竖条激活指示）。"""

    def __init__(
        self,
        parent: tk.Misc,
        palette: ThemePalette,
        text: str,
        command: Callable[[], None],
        badge: str = "",
    ):
        super().__init__(parent, bg=palette.sidebar_bg, cursor="hand2")
        self._palette = palette
        self._command = command
        self._active = False
        self._hovered = False
        self._badge_tone = "neutral"

        self._indicator = tk.Frame(self, width=3, bg=palette.sidebar_bg)
        self._indicator.pack(side="left", fill="y", pady=4)

        self._body = tk.Frame(self, bg=palette.sidebar_bg, cursor="hand2")
        self._body.pack(side="left", fill="both", expand=True, padx=(10, 10), pady=8)

        self._label = tk.Label(
            self._body,
            text=text,
            font=FONTS["body"],
            fg=palette.ink_secondary,
            bg=palette.sidebar_bg,
            anchor="w",
            cursor="hand2",
        )
        self._label.pack(side="left", fill="x", expand=True)

        self._badge = tk.Label(
            self._body,
            text=badge,
            font=FONTS["caption"],
            fg=palette.ink_muted,
            bg=palette.surface_subtle,
            padx=5,
            pady=1,
            cursor="hand2",
        )
        if badge:
            self._badge.pack(side="right")

        widgets: list[tk.Misc] = [self, self._indicator, self._body, self._label, self._badge]
        for w in widgets:
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)
            w.bind("<ButtonRelease-1>", self._on_click)

        self._refresh()

    def set_badge(self, text: str, tone: str = "neutral") -> None:
        self._badge_tone = tone
        if text:
            self._badge.configure(text=text)
            if not self._badge.winfo_ismapped():
                self._badge.pack(side="right")
        else:
            self._badge.configure(text="")
            if self._badge.winfo_ismapped():
                self._badge.pack_forget()
        self._refresh()

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self._refresh()

    def _on_enter(self, _e: tk.Event) -> None:
        self._hovered = True
        self._refresh()

    def _on_leave(self, _e: tk.Event) -> None:
        self._hovered = False
        self._refresh()

    def _on_click(self, _e: tk.Event) -> None:
        self._command()

    def _refresh(self) -> None:
        p = self._palette
        if self._active:
            bg = p.surface_active
            fg = p.ink
            ind = p.accent
            font = FONTS["body_bold"]
        elif self._hovered:
            bg = p.surface_subtle
            fg = p.ink
            ind = bg
            font = FONTS["body"]
        else:
            bg = p.sidebar_bg
            fg = p.ink_secondary
            ind = bg
            font = FONTS["body"]

        self.configure(bg=bg)
        self._indicator.configure(bg=ind)
        self._body.configure(bg=bg)
        self._label.configure(bg=bg, fg=fg, font=font)
        if self._badge_tone == "danger":
            self._badge.configure(bg=p.danger_bg, fg=p.danger, font=FONTS["caption"])
        elif self._badge_tone == "warn":
            self._badge.configure(bg=p.warn_bg, fg=p.warn, font=FONTS["caption"])
        elif self._badge_tone == "success":
            self._badge.configure(bg=p.success_bg, fg=p.success, font=FONTS["caption"])
        else:
            self._badge.configure(
                bg=p.surface if self._active else p.surface_subtle,
                fg=p.ink_secondary if self._active else p.ink_muted,
                font=FONTS["caption"],
            )

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._refresh()


class SepToolkitApp:
    """UCAS SEP 实用工具包主应用。"""

    def __init__(
        self,
        settings: SettingsStore | None = None,
        registry: ToolRegistry | None = None,
    ):
        enable_windows_dpi_awareness()
        self.settings = settings or SettingsStore()
        self.registry = registry or build_default_registry()
        self.theme_manager = ThemeManager(str(self.settings.get("theme", "cream")))
        self.runner = TaskRunner()

        self._session_state = "unknown"  # unknown | ok | expired
        self._session_detail = "尚未检测 SEP 登录状态，可点击右上角快速登录或检测。"
        self._subsystems: dict[str, bool | None] = {"sep": None, "jwxk": None, "mooc": None}

        self._active_tool_id: str = ""
        self._panels: dict[str, ToolPanel] = {}
        self._nav_items: dict[str, SidebarNavItem] = {}
        self._swatch_dots: dict[str, tk.Frame] = {}

        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} · {APP_SUBTITLE}")
        self.root.minsize(880, 560)
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        w, h, x, y = compute_centered_half_geometry(sw, sh)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

        self.ctx = ToolContext(
            theme_manager=self.theme_manager,
            settings=self.settings,
            runner=self.runner,
            registry=self.registry,
            navigate=self.select_tool,
            update_session_state=self.update_session_state,
            get_session_snapshot=self.get_session_snapshot,
            open_sep_login=self.open_sep_login,
            check_sep_session=self.check_sep_session,
            log_local=self.log_local,
            set_tool_badge=self.set_tool_badge,
        )

        self._build_layout()
        self._init_cached_tool_badges()
        self.theme_manager.subscribe(self._apply_theme)
        self._apply_theme(self.theme_manager.palette)

        # 默认进入工作台概览
        default_id = "overview" if self.registry.get("overview") else self.registry.list_all()[0].tool_id
        self.select_tool(default_id)

        self.log_local(f"{APP_NAME} v{APP_VERSION} 已启动，准备就绪。", "info")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(80, self._poll_events)

    def _build_layout(self) -> None:
        p = self.theme_manager.palette
        self.root.configure(bg=p.bg)

        self._main_container = tk.Frame(self.root, bg=p.bg)
        self._main_container.pack(fill="both", expand=True)

        # 左侧边栏
        self._sidebar = tk.Frame(self._main_container, width=224, bg=p.sidebar_bg)
        self._sidebar.pack(side="left", fill="y")
        self._sidebar.pack_propagate(False)

        self._sidebar_divider = tk.Frame(self._main_container, width=1, bg=p.border)
        self._sidebar_divider.pack(side="left", fill="y")

        # 品牌标题区
        self._brand_box = tk.Frame(self._sidebar, bg=p.sidebar_bg)
        self._brand_box.pack(fill="x", padx=18, pady=(20, 16))

        self._brand_title = tk.Label(
            self._brand_box,
            text=APP_EN_NAME,
            font=FONTS["brand"],
            fg=p.ink,
            bg=p.sidebar_bg,
            anchor="w",
        )
        self._brand_title.pack(fill="x")

        self._brand_sub = tk.Label(
            self._brand_box,
            text=f"{APP_SUBTITLE} · v{APP_VERSION}",
            font=FONTS["caption"],
            fg=p.ink_muted,
            bg=p.sidebar_bg,
            anchor="w",
        )
        self._brand_sub.pack(fill="x", pady=(3, 0))

        # 导航分区
        self._nav_container = tk.Frame(self._sidebar, bg=p.sidebar_bg)
        self._nav_container.pack(fill="both", expand=True)
        self._section_labels: list[tk.Label] = []

        self._populate_sidebar_group("概览", self.registry.list_by_category("workspace"))
        self._populate_sidebar_group("SEP 工具集", self.registry.list_by_category("sep_tools"))

        # 底部区域：设置入口 + 护眼主题色点
        self._sidebar_bottom = tk.Frame(self._sidebar, bg=p.sidebar_bg)
        self._sidebar_bottom.pack(side="bottom", fill="x")

        self._sidebar_bottom_line = tk.Frame(self._sidebar_bottom, height=1, bg=p.border)
        self._sidebar_bottom_line.pack(fill="x", padx=16, pady=(0, 8))

        for sys_tool in self.registry.list_by_category("system"):
            item = SidebarNavItem(
                self._sidebar_bottom,
                p,
                text=sys_tool.name,
                command=lambda tid=sys_tool.tool_id: self.select_tool(tid),
            )
            item.pack(fill="x", padx=8, pady=(0, 6))
            self._nav_items[sys_tool.tool_id] = item

        self._swatch_bar = tk.Frame(self._sidebar_bottom, bg=p.sidebar_bg)
        self._swatch_bar.pack(fill="x", padx=14, pady=(4, 14))
        self._swatch_rows: list[tk.Frame] = []
        self._swatch_row_labels: list[tk.Label] = []

        self._swatch_label = tk.Label(
            self._swatch_bar,
            text=f"主题 · {p.label}",
            font=FONTS["caption"],
            fg=p.ink_muted,
            bg=p.sidebar_bg,
            anchor="w",
        )
        self._swatch_label.pack(fill="x", pady=(0, 6))

        for group_label, keys in (("浅色", LIGHT_THEMES), ("深色", DARK_THEMES)):
            srow = tk.Frame(self._swatch_bar, bg=p.sidebar_bg)
            srow.pack(fill="x", pady=2)
            self._swatch_rows.append(srow)

            glbl = tk.Label(
                srow,
                text=group_label,
                font=FONTS["caption"],
                fg=p.ink_muted,
                bg=p.sidebar_bg,
                width=4,
                anchor="w",
            )
            glbl.pack(side="left", padx=(0, 4))
            self._swatch_row_labels.append(glbl)

            for key in keys:
                tp = THEMES[key]
                dot = tk.Frame(
                    srow,
                    width=16,
                    height=16,
                    bg=tp.swatch,
                    highlightthickness=1,
                    highlightbackground=tp.border_strong,
                    cursor="hand2",
                )
                dot.pack_propagate(False)
                dot.pack(side="left", padx=(0, 6))
                # 深色色点中心加一个小亮色点，一眼区分四种深色风格
                if tp.is_dark:
                    inner_dot = tk.Frame(dot, width=6, height=6, bg=tp.accent, cursor="hand2")
                    inner_dot.place(relx=0.5, rely=0.5, anchor="center")
                    inner_dot.bind("<ButtonRelease-1>", lambda _e, k=key: self._quick_switch_theme(k))
                    inner_dot.bind("<Enter>", lambda _e, lbl=tp.label: self._swatch_label.configure(text=f"主题 · {lbl}"))
                    inner_dot.bind("<Leave>", lambda _e: self._swatch_label.configure(text=f"主题 · {self.theme_manager.palette.label}"))
                dot.bind("<ButtonRelease-1>", lambda _e, k=key: self._quick_switch_theme(k))
                dot.bind("<Enter>", lambda _e, lbl=tp.label: self._swatch_label.configure(text=f"主题 · {lbl}"))
                dot.bind("<Leave>", lambda _e: self._swatch_label.configure(text=f"主题 · {self.theme_manager.palette.label}"))
                self._swatch_dots[key] = dot

        # 右侧主体区域
        self._right_area = tk.Frame(self._main_container, bg=p.bg)
        self._right_area.pack(side="left", fill="both", expand=True)

        # 顶部极简 Header
        self._header = tk.Frame(self._right_area, bg=p.bg)
        self._header.pack(fill="x", padx=28, pady=(20, 14))

        self._header_left = tk.Frame(self._header, bg=p.bg)
        self._header_left.pack(side="left", fill="x", expand=True)

        self._header_title = tk.Label(
            self._header_left,
            text="",
            font=FONTS["h1"],
            fg=p.ink,
            bg=p.bg,
            anchor="w",
        )
        self._header_title.pack(fill="x")

        self._header_desc = tk.Label(
            self._header_left,
            text="",
            font=FONTS["small"],
            fg=p.ink_secondary,
            bg=p.bg,
            anchor="w",
        )
        self._header_desc.pack(fill="x", pady=(3, 0))

        self._header_right = tk.Frame(self._header, bg=p.bg)
        self._header_right.pack(side="right", padx=(14, 0))

        self._session_pill = StatusPill(self._header_right, p, text="SEP 未检测", tone="neutral")
        self._session_pill.pack(side="left", padx=(0, 10))

        self._header_login_btn = FlatButton(
            self._header_right,
            p,
            text="Edge 登录",
            command=self.open_sep_login,
            variant="secondary",
            padx=12,
            pady=5,
            font=FONTS["small"],
        )
        self._header_login_btn.pack(side="left")

        # 顶部登录引导横幅（仅在需要手动完成 SEP 登录时显现）
        self._banner = tk.Frame(self._right_area, bg=p.warn_bg, highlightthickness=1, highlightbackground=p.warn)
        self._banner_title = tk.Label(
            self._banner, text="", font=FONTS["body_bold"], fg=p.warn, bg=p.warn_bg, anchor="w"
        )
        self._banner_title.pack(fill="x", padx=16, pady=(9, 2))
        self._banner_msg = tk.Label(
            self._banner,
            text="",
            font=FONTS["small"],
            fg=p.ink,
            bg=p.warn_bg,
            anchor="w",
            justify="left",
        )
        self._banner_msg.pack(fill="x", padx=16, pady=(0, 9))

        self._header_line = tk.Frame(self._right_area, height=1, bg=p.border)
        self._header_line.pack(fill="x", padx=28)

        # 中间工作区：支持滚动容器（卡片型）与全高容器（大表格型）两种挂载模式
        self._body_stack = tk.Frame(self._right_area, bg=p.bg)
        self._body_stack.pack(fill="both", expand=True)

        self._scroll = ScrollableFrame(self._body_stack, p)
        self._workspace_inner = tk.Frame(self._scroll.content, bg=p.bg)
        self._workspace_inner.pack(fill="both", expand=True, padx=28, pady=20)

        self._viewport_host = tk.Frame(self._body_stack, bg=p.bg)
        self._viewport_inner = tk.Frame(self._viewport_host, bg=p.bg)
        self._viewport_inner.pack(fill="both", expand=True, padx=24, pady=(14, 12))

        # 底部状态条与可折叠日志抽屉
        self._log_drawer = LogDrawer(
            self._right_area,
            p,
            on_cancel=self._on_cancel_task,
            on_toggle=lambda expanded: self.settings.set("log_expanded", expanded),
            initial_expanded=bool(self.settings.get("log_expanded", False)),
        )
        self._log_drawer.pack(fill="x", side="bottom")

    def _populate_sidebar_group(self, title: str, tools: list[BaseTool]) -> None:
        if not tools:
            return
        p = self.theme_manager.palette
        sec_lbl = tk.Label(
            self._nav_container,
            text=title,
            font=FONTS["caption"],
            fg=p.ink_muted,
            bg=p.sidebar_bg,
            anchor="w",
        )
        sec_lbl.pack(fill="x", padx=18, pady=(12, 4))
        self._section_labels.append(sec_lbl)

        for tool in tools:
            item = SidebarNavItem(
                self._nav_container,
                p,
                text=tool.name,
                badge=tool.badge_text,
                command=lambda tid=tool.tool_id: self.select_tool(tid),
            )
            item.pack(fill="x", padx=8, pady=1)
            self._nav_items[tool.tool_id] = item

    def _init_cached_tool_badges(self) -> None:
        """启动时根据本地缓存快速刷新侧边栏红点角标（如 MOOC 未交作业数）。"""
        try:
            from ..core.mooc_models import MoocStateStore

            snap = MoocStateStore().load()
            cnt = snap.active_unsubmitted_count()
            if cnt > 0:
                self.set_tool_badge("mooc_assistant", f"● {cnt}", "danger")
        except Exception:
            pass

    def set_tool_badge(self, tool_id: str, text: str, tone: str = "neutral") -> None:
        item = self._nav_items.get(tool_id)
        if item is not None:
            item.set_badge(text, tone)

    def select_tool(self, tool_id: str) -> None:
        tool = self.registry.get(tool_id)
        if tool is None:
            return
        if self._active_tool_id == tool_id and tool_id in self._panels:
            return

        # 隐藏当前面板
        if self._active_tool_id in self._panels:
            self._panels[self._active_tool_id].pack_forget()

        # 按需懒加载目标工具面板
        panel = self._panels.get(tool_id)
        if panel is None:
            host = self._viewport_inner if tool.fill_viewport else self._workspace_inner
            panel = tool.create_panel(host, self.ctx)
            panel.apply_theme(self.theme_manager.palette)
            panel.on_task_busy_changed(self.runner.is_running)
            self._panels[tool_id] = panel

        if tool.fill_viewport:
            self._scroll.pack_forget()
            self._viewport_host.pack(fill="both", expand=True)
        else:
            self._viewport_host.pack_forget()
            self._scroll.pack(fill="both", expand=True)

        panel.pack(fill="both", expand=True)
        self._active_tool_id = tool_id

        self._header_title.configure(text=tool.name)
        if tool.summary and not tool.fill_viewport:
            self._header_desc.configure(text=tool.summary)
            self._header_desc.pack(fill="x", pady=(3, 0))
        else:
            self._header_desc.pack_forget()
        for tid, nav_item in self._nav_items.items():
            nav_item.set_active(tid == tool_id)

        if not tool.fill_viewport:
            self._scroll.scroll_to_top()
        panel.on_show()

    def _quick_switch_theme(self, key: str) -> None:
        self.settings.set("theme", key)
        self.theme_manager.set_theme(key)

    def _apply_theme(self, p: ThemePalette) -> None:
        self.root.configure(bg=p.bg)
        self._main_container.configure(bg=p.bg)
        self._sidebar.configure(bg=p.sidebar_bg)
        self._sidebar_divider.configure(bg=p.border)
        self._brand_box.configure(bg=p.sidebar_bg)
        self._brand_title.configure(fg=p.ink, bg=p.sidebar_bg)
        self._brand_sub.configure(fg=p.ink_muted, bg=p.sidebar_bg)
        self._nav_container.configure(bg=p.sidebar_bg)
        for sec in self._section_labels:
            sec.configure(fg=p.ink_muted, bg=p.sidebar_bg)
        for item in self._nav_items.values():
            item.apply_theme(p)

        self._sidebar_bottom.configure(bg=p.sidebar_bg)
        self._sidebar_bottom_line.configure(bg=p.border)
        self._swatch_bar.configure(bg=p.sidebar_bg)
        self._swatch_label.configure(text=f"主题 · {p.label}", fg=p.ink_muted, bg=p.sidebar_bg)
        for srow in self._swatch_rows:
            srow.configure(bg=p.sidebar_bg)
        for glbl in self._swatch_row_labels:
            glbl.configure(fg=p.ink_muted, bg=p.sidebar_bg)
        for key, dot in self._swatch_dots.items():
            active = key == p.key
            dot.configure(
                highlightbackground=p.accent if active else THEMES[key].border_strong,
                highlightthickness=2 if active else 1,
            )

        self._right_area.configure(bg=p.bg)
        self._header.configure(bg=p.bg)
        self._header_left.configure(bg=p.bg)
        self._header_right.configure(bg=p.bg)
        self._header_title.configure(fg=p.ink, bg=p.bg)
        self._header_desc.configure(fg=p.ink_secondary, bg=p.bg)
        self._session_pill.apply_theme(p)
        self._header_login_btn.apply_theme(p)

        self._banner.configure(bg=p.warn_bg, highlightbackground=p.warn)
        self._banner_title.configure(fg=p.warn, bg=p.warn_bg)
        self._banner_msg.configure(fg=p.ink, bg=p.warn_bg)

        self._header_line.configure(bg=p.border)
        self._body_stack.configure(bg=p.bg)
        self._scroll.apply_theme(p)
        self._workspace_inner.configure(bg=p.bg)
        self._viewport_host.configure(bg=p.bg)
        self._viewport_inner.configure(bg=p.bg)
        self._log_drawer.apply_theme(p)

        for panel in self._panels.values():
            panel.apply_theme(p)

    # ------------------------------------------------------------------
    # SEP 公共会话操作
    # ------------------------------------------------------------------
    def get_session_snapshot(self) -> tuple[str, str, dict[str, bool | None]]:
        return self._session_state, self._session_detail, dict(self._subsystems)

    def update_session_state(
        self,
        sep_state: str,
        detail: str,
        subsystems: dict[str, bool | None] | None = None,
    ) -> None:
        self._session_state = sep_state
        self._session_detail = detail
        if subsystems is not None:
            self._subsystems.update(subsystems)

        if sep_state == "ok":
            self._session_pill.set_state("SEP 已登录", "success")
        elif sep_state == "expired":
            self._session_pill.set_state("SEP 需登录", "warn")
        else:
            self._session_pill.set_state("SEP 未检测", "neutral")

        for panel in self._panels.values():
            panel.on_session_state_changed(
                self._session_state, self._session_detail, dict(self._subsystems)
            )

    def open_sep_login(self) -> None:
        def _job(handle: TaskHandle) -> dict[str, bool]:
            with self.ctx.create_session(handle) as session:
                handle.log(
                    "已打开本地持久化 Edge 窗口，请完成 SEP 登录（登录成功后将自动识别并更新状态）。",
                    "info",
                )
                client = self.ctx.create_sep_client(session, handle, headless_first=False)
                sep_ok = client.interactive_login_sep(timeout_seconds=300)
                return {"sep": sep_ok}

        def _done(ok: bool, result: object, _err: str | None) -> None:
            if ok and isinstance(result, dict):
                if result.get("sep"):
                    self.update_session_state(
                        "ok",
                        "SEP 会话已更新并验证有效，可直接运行各项工具。",
                        {"sep": True},
                    )
                    self.log_local("SEP 登录状态验证成功，已自动保存本地会话。", "success")
                else:
                    self.update_session_state(
                        "expired",
                        "未检测到有效的 SEP 登录会话，请重新点击登录。",
                        {"sep": False},
                    )
                    self.log_local("未检测到有效的 SEP 登录会话。", "warn")

        self.ctx.run_task("Edge 登录 SEP", _job, on_done=_done)

    def check_sep_session(self, allow_interactive_login: bool = False) -> None:
        task_name = "检测并维护 SEP 会话" if allow_interactive_login else "静默检测 SEP 登录态"

        def _job(handle: TaskHandle) -> object:
            with self.ctx.create_session(handle) as session:
                client = self.ctx.create_sep_client(session, handle, headless_first=True)
                return client.check_all_subsystems(
                    allow_interactive_login=allow_interactive_login
                )

        def _done(ok: bool, result: object, _err: str | None) -> None:
            if not ok or result is None:
                return
            sep_ok = bool(getattr(result, "sep_ok", False))
            jwxk_ok = bool(getattr(result, "jwxk_ok", False))
            mooc_ok = bool(getattr(result, "mooc_ok", False))
            detail = str(getattr(result, "detail", ""))
            state = "ok" if sep_ok else "expired"
            subs: dict[str, bool | None] = {
                "sep": sep_ok,
                "jwxk": jwxk_ok if sep_ok else False,
                "mooc": mooc_ok if sep_ok else False,
            }
            self.update_session_state(state, detail, subs)
            self.log_local(detail, "success" if sep_ok else "warn")

        self.ctx.run_task(task_name, _job, on_done=_done)

    # ------------------------------------------------------------------
    # 事件循环与日志
    # ------------------------------------------------------------------
    def log_local(self, message: str, level: str = "info") -> None:
        self._log_drawer.append_log(time.strftime("%H:%M:%S"), message, level)

    def _on_cancel_task(self) -> None:
        if self.runner.cancel():
            self.log_local("已发送取消请求，等待当前操作安全退出...", "warn")

    def _set_busy(self, busy: bool) -> None:
        self._log_drawer.set_running(busy)
        self._header_login_btn.set_enabled(not busy)
        for panel in self._panels.values():
            panel.on_task_busy_changed(busy)

    def _show_login_banner(self, title: str, message: str) -> None:
        if title or message:
            self._banner_title.configure(text=title or "需要手动完成登录")
            self._banner_msg.configure(text=message)
            self._banner.pack(fill="x", padx=28, pady=(0, 12), before=self._header_line)
        else:
            self._banner.pack_forget()

    def _handle_event(self, event: TaskEvent) -> None:
        kind = event.kind
        data = event.payload
        if kind == "started":
            self._set_busy(True)
            self._log_drawer.set_status(f"正在运行：{data.get('name', '')}", "running")
        elif kind == "status":
            self._log_drawer.set_status(str(data.get("message", "")), "running")
        elif kind == "log":
            self._log_drawer.append_log(
                event.timestamp,
                str(data.get("message", "")),
                str(data.get("level", "info")),
            )
        elif kind == "progress":
            self._log_drawer.set_progress(data.get("value"))
            if data.get("text"):
                self._log_drawer.set_status(str(data["text"]), "running")
        elif kind == "login_prompt":
            self._show_login_banner(
                str(data.get("title", "")),
                str(data.get("message", "")),
            )
        elif kind == "session_state":
            subs = data.get("subsystems")
            self.update_session_state(
                str(data.get("sep_state", "unknown")),
                str(data.get("detail", "")),
                subs if isinstance(subs, dict) else None,
            )
        elif kind == "finished":
            self._show_login_banner("", "")
            self._set_busy(False)
            ok = bool(data.get("ok"))
            cancelled = bool(data.get("cancelled"))
            name = str(data.get("name", ""))
            err = data.get("error")
            if ok:
                self._log_drawer.set_status(f"已完成：{name}", "success")
            elif cancelled:
                self._log_drawer.set_status(f"已取消：{name}", "warn")
            else:
                self._log_drawer.set_status(f"执行失败：{err or name}", "danger")
                self._log_drawer.set_expanded(True)

            on_done = data.get("on_done")
            if callable(on_done):
                try:
                    on_done(ok, data.get("result"), err)
                except Exception as exc:
                    self.log_local(f"结果处理回调异常：{exc}", "error")

    def _poll_events(self) -> None:
        for ev in self.runner.drain_events():
            self._handle_event(ev)
        self.root.after(80, self._poll_events)

    def _on_close(self) -> None:
        if self.runner.is_running:
            self.runner.cancel()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
