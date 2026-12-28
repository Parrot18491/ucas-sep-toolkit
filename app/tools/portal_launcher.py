"""内置基础工具：SEP 三站单点登录诊断与免密快开入口。"""

from __future__ import annotations

import tkinter as tk

from ..config import JWXK_HOME_URL, MOOC_PORTAL_URL, SEP_CARD_URL, SEP_JWXK_SSO_URL, SEP_MOOC_SSO_URL
from ..core.runner import TaskHandle
from ..theme import FONTS, ThemePalette
from ..ui.widgets import Card, FlatButton, StatusPill
from .base import BaseTool, ToolContext, ToolPanel


class PortalLauncherPanel(ToolPanel):
    """检测 SEP / 教务系统 / 网络教学平台连通性，并在持久化 Edge 中一键快开。"""

    def __init__(self, parent: tk.Misc, ctx: ToolContext):
        super().__init__(parent, ctx)
        p = ctx.palette
        self._cards: list[Card] = []
        self._buttons: list[FlatButton] = []
        self._busy_buttons: list[FlatButton] = []
        self._surface_frames: list[tk.Frame] = []
        self._labels_primary: list[tk.Label] = []
        self._labels_secondary: list[tk.Label] = []
        self._pills: dict[str, StatusPill] = {}

        # 卡片 1：三站单点登录检测
        diag_card = Card(
            self,
            p,
            title="子系统单点登录（SSO）连通性检测",
            subtitle="依次检查 SEP 主站、教务系统 (jwxk) 与网络教学平台 (mooc) 的会话有效性。",
        )
        diag_card.pack(fill="x", pady=(0, 16))
        self._cards.append(diag_card)

        rows = [
            ("sep", "SEP 门户平台", "sep.ucas.ac.cn"),
            ("jwxk", "本科/研究生教务系统", "jwxk.ucas.ac.cn（经 SEP 单点登录）"),
            ("mooc", "网络教学平台（国科大在线）", "mooc.ucas.edu.cn（经 SEP 单点登录）"),
        ]
        for idx, (key, title, desc) in enumerate(rows):
            row = tk.Frame(diag_card.body, bg=p.surface)
            row.pack(fill="x", pady=(0 if idx == 0 else 8, 0))
            self._surface_frames.append(row)

            text_box = tk.Frame(row, bg=p.surface)
            text_box.pack(side="left", fill="x", expand=True)
            self._surface_frames.append(text_box)

            t_lbl = tk.Label(text_box, text=title, font=FONTS["body_bold"], fg=p.ink, bg=p.surface, anchor="w")
            t_lbl.pack(fill="x")
            self._labels_primary.append(t_lbl)

            d_lbl = tk.Label(text_box, text=desc, font=FONTS["small"], fg=p.ink_secondary, bg=p.surface, anchor="w")
            d_lbl.pack(fill="x")
            self._labels_secondary.append(d_lbl)

            pill = StatusPill(row, p, text="未检测", tone="neutral")
            pill.pack(side="right", padx=(12, 0))
            self._pills[key] = pill

        action_row = tk.Frame(diag_card.body, bg=p.surface)
        action_row.pack(fill="x", pady=(16, 0))
        self._surface_frames.append(action_row)

        silent_btn = FlatButton(
            action_row,
            p,
            text="静默检测三站连通性",
            command=lambda: ctx.check_sep_session(False),
            variant="primary",
        )
        silent_btn.pack(side="left", padx=(0, 10))
        self._buttons.append(silent_btn)
        self._busy_buttons.append(silent_btn)

        interactive_btn = FlatButton(
            action_row,
            p,
            text="检测并在过期时自动弹窗登录",
            command=lambda: ctx.check_sep_session(True),
            variant="secondary",
        )
        interactive_btn.pack(side="left")
        self._buttons.append(interactive_btn)
        self._busy_buttons.append(interactive_btn)

        # 卡片 2：复用会话一键直达
        launch_card = Card(
            self,
            p,
            title="复用本地会话一键直达",
            subtitle="在内置持久化 Edge 窗口中打开目标系统，免去反复输入密码与验证码（关闭浏览器即结束本次任务）。",
        )
        launch_card.pack(fill="x")
        self._cards.append(launch_card)

        btn_grid = tk.Frame(launch_card.body, bg=p.surface)
        btn_grid.pack(fill="x")
        self._surface_frames.append(btn_grid)

        quick_entries = [
            ("打开 SEP 工作台", [SEP_CARD_URL]),
            ("直达教务系统 (jwxk)", [SEP_JWXK_SSO_URL]),
            ("直达网络教学 (mooc)", [SEP_MOOC_SSO_URL]),
            ("同时打开全部三站", [SEP_CARD_URL, SEP_JWXK_SSO_URL, SEP_MOOC_SSO_URL]),
        ]
        for label, urls in quick_entries:
            btn = FlatButton(
                btn_grid,
                p,
                text=label,
                command=lambda u=urls, t=label: self._open_urls(t, u),
                variant="secondary",
            )
            btn.pack(side="left", padx=(0, 10), pady=(0, 4))
            self._buttons.append(btn)
            self._busy_buttons.append(btn)

        note = tk.Label(
            launch_card.body,
            text=f"提示：教务系统（{JWXK_HOME_URL}）与网络教学平台（{MOOC_PORTAL_URL}）均通过 SEP 单点登录自动跳转。",
            font=FONTS["small"],
            fg=p.ink_secondary,
            bg=p.surface,
            anchor="w",
            justify="left",
        )
        note.pack(fill="x", pady=(10, 0))
        self._labels_secondary.append(note)

        state, detail, subs = ctx.get_session_snapshot()
        self.on_session_state_changed(state, detail, subs)

    def _open_urls(self, task_title: str, urls: list[str]) -> None:
        def _job(handle: TaskHandle) -> None:
            with self.ctx.create_session(handle) as session:
                handle.log(f"正在打开持久化 Edge 窗口：{task_title}", "info")
                session.open_interactive_window(
                    urls=urls,
                    status_hint=f"已打开 {task_title}，操作完成后直接关闭 Edge 窗口即可。",
                )
            handle.log(f"已关闭窗口：{task_title}", "success")

        self.ctx.run_task(task_title, _job)

    def on_session_state_changed(
        self,
        sep_state: str,
        detail: str,
        subsystems: dict[str, bool | None],
    ) -> None:
        for key, pill in self._pills.items():
            val = subsystems.get(key)
            if val is True:
                pill.set_state("已连通", "success")
            elif val is False:
                pill.set_state("未登录", "warn")
            else:
                pill.set_state("未检测", "neutral")

    def on_task_busy_changed(self, busy: bool) -> None:
        for btn in self._busy_buttons:
            btn.set_enabled(not busy)

    def apply_theme(self, palette: ThemePalette) -> None:
        super().apply_theme(palette)
        for card in self._cards:
            card.apply_theme(palette)
        for btn in self._buttons:
            btn.apply_theme(palette)
        for pill in self._pills.values():
            pill.apply_theme(palette)
        for frame in self._surface_frames:
            frame.configure(bg=palette.surface)
        for lbl in self._labels_primary:
            lbl.configure(fg=palette.ink, bg=palette.surface)
        for lbl in self._labels_secondary:
            lbl.configure(fg=palette.ink_secondary, bg=palette.surface)


class PortalLauncherTool(BaseTool):
    tool_id = "portal_launcher"
    name = "会话诊断与快开"
    category = "sep_tools"
    summary = "检测 SEP / 教务系统 / 网络教学平台 SSO 连通性，并复用本地登录态一键直达"
    badge_text = "基础"

    def create_panel(self, parent: tk.Misc, ctx: ToolContext) -> ToolPanel:
        return PortalLauncherPanel(parent, ctx)
