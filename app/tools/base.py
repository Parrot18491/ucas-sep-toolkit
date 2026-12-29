"""工具插件基类与上下文协议：后续新增 SEP 工具只需继承 BaseTool 并注册即可。"""

from __future__ import annotations

import os
import tkinter as tk
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable, TYPE_CHECKING

from ..core.runner import TaskHandle, TaskRunner
from ..core.session import BrowserSessionManager, SepClient
from ..storage import SettingsStore
from ..theme import ThemeManager, ThemePalette

if TYPE_CHECKING:
    from .registry import ToolRegistry


class ToolPanel(tk.Frame):
    """单个工具对应的主工作区视图基类。"""

    def __init__(self, parent: tk.Misc, ctx: "ToolContext"):
        super().__init__(parent, bg=ctx.palette.bg, bd=0, highlightthickness=0)
        self.ctx = ctx

    def apply_theme(self, palette: ThemePalette) -> None:
        self.configure(bg=palette.bg)

    def on_show(self) -> None:
        """切换到该工具视图时触发。"""

    def on_session_state_changed(
        self,
        sep_state: str,
        detail: str,
        subsystems: dict[str, bool | None],
    ) -> None:
        """SEP 会话状态更新时触发。"""

    def on_task_busy_changed(self, busy: bool) -> None:
        """后台任务开始或结束时触发，用于禁用/恢复按钮。"""


class ToolContext:
    """主窗口向每个工具注入的统一能力上下文。"""

    def __init__(
        self,
        theme_manager: ThemeManager,
        settings: SettingsStore,
        runner: TaskRunner,
        registry: "ToolRegistry",
        navigate: Callable[[str], None],
        update_session_state: Callable[[str, str, dict[str, bool | None] | None], None],
        get_session_snapshot: Callable[[], tuple[str, str, dict[str, bool | None]]],
        open_sep_login: Callable[[], None],
        check_sep_session: Callable[[bool], None],
        log_local: Callable[[str, str], None],
        set_tool_badge: Callable[[str, str, str], None] | None = None,
    ):
        self.theme_manager = theme_manager
        self.settings = settings
        self.runner = runner
        self.registry = registry
        self.navigate = navigate
        self.update_session_state = update_session_state
        self.get_session_snapshot = get_session_snapshot
        self.open_sep_login = open_sep_login
        self.check_sep_session = check_sep_session
        self.log_local = log_local
        self.set_tool_badge = set_tool_badge or (lambda _tid, _text, _tone="neutral": None)

    @property
    def palette(self) -> ThemePalette:
        return self.theme_manager.palette

    @property
    def export_dir(self) -> Path:
        return self.settings.export_dir

    @property
    def headless_default(self) -> bool:
        return bool(self.settings.get("headless_default", True))

    def run_task(
        self,
        name: str,
        fn: Callable[[TaskHandle], Any],
        on_done: Callable[[bool, Any, str | None], None] | None = None,
    ) -> bool:
        """提交后台任务；若当前已有任务在运行，在日志中给出温和提示并返回 False。"""
        accepted = self.runner.submit(name, fn, on_done=on_done)
        if not accepted:
            self.log_local("当前已有任务正在执行，请等待完成或先点击“取消”。", "warn")
        return accepted

    def create_session(self, handle: TaskHandle) -> BrowserSessionManager:
        """创建绑定当前任务取消信号与状态回调的 Edge 持久化会话。"""
        return BrowserSessionManager(
            on_status=handle.status,
            on_login_needed=handle.login_prompt,
            cancel_event=handle.cancel_event,
        )

    def create_sep_client(
        self,
        session: BrowserSessionManager,
        handle: TaskHandle,
        headless_first: bool | None = None,
    ) -> SepClient:
        use_headless = self.headless_default if headless_first is None else headless_first
        return SepClient(
            session=session,
            headless_first=use_headless,
            on_status=handle.status,
            on_sep_authenticated=lambda: handle.session_state(
                "ok",
                "SEP 会话已验证有效，可直接运行各项工具。",
                {"sep": True},
            ),
        )

    @staticmethod
    def open_path_in_explorer(path: Path) -> None:
        target = Path(path)
        target.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(target))  # type: ignore[attr-defined]
        except Exception:
            pass


class BaseTool(ABC):
    """所有工具/页面的抽象基类。"""

    tool_id: str = ""
    name: str = ""
    category: str = "sep_tools"  # workspace | sep_tools | system
    summary: str = ""
    badge_text: str = ""
    fill_viewport: bool = False  # True 时直接撑满主工作区高度（适合大表格类工具）

    @abstractmethod
    def create_panel(self, parent: tk.Misc, ctx: ToolContext) -> ToolPanel:
        """构建并返回该工具的 Tkinter 面板实例。"""
