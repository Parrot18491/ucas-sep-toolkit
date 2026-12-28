"""工作台概览页：展示 SEP 登录态与已挂载的实用工具入口。"""

from __future__ import annotations

import tkinter as tk

from ..theme import FONTS, ThemePalette
from ..ui.widgets import Card, FlatButton, StatusPill
from .base import BaseTool, ToolContext, ToolPanel


class OverviewPanel(ToolPanel):
    """极简护眼工作台首页。"""

    def __init__(self, parent: tk.Misc, ctx: ToolContext):
        super().__init__(parent, ctx)
        p = ctx.palette
        self._cards: list[Card] = []
        self._buttons: list[FlatButton] = []
        self._busy_buttons: list[FlatButton] = []
        self._pills: dict[str, StatusPill] = {}
        self._labels_primary: list[tk.Label] = []
        self._labels_secondary: list[tk.Label] = []
        self._labels_muted: list[tk.Label] = []
        self._surface_frames: list[tk.Frame] = []
        self._bg_frames: list[tk.Frame] = []
        self._tool_cards: list[tuple[tk.Frame, tk.Frame, tk.Label, tk.Label, tk.Label | None, FlatButton]] = []

        # 1. SEP 会话概览卡片
        session_card = Card(
            self,
            p,
            title="SEP 统一会话",
            subtitle="复用本地独立 Microsoft Edge 配置目录，不保存明文密码；登录一次即可供所有工具共享。",
        )
        session_card.pack(fill="x", pady=(0, 16))
        self._cards.append(session_card)

        status_row = tk.Frame(session_card.body, bg=p.surface)
        status_row.pack(fill="x", pady=(0, 14))
        self._surface_frames.append(status_row)

        for key, title in (
            ("sep", "SEP 主平台"),
            ("jwxk", "教务系统 jwxk"),
            ("mooc", "网络教学 mooc"),
        ):
            item = tk.Frame(status_row, bg=p.surface)
            item.pack(side="left", padx=(0, 18))
            self._surface_frames.append(item)

            lbl = tk.Label(item, text=title, font=FONTS["small"], fg=p.ink_secondary, bg=p.surface)
            lbl.pack(anchor="w", pady=(0, 5))
            self._labels_secondary.append(lbl)

            pill = StatusPill(item, p, text="未检测", tone="neutral")
            pill.pack(anchor="w")
            self._pills[key] = pill

        self._session_detail = tk.Label(
            session_card.body,
            text="点击“检测登录态”可静默验证当前会话；若首次使用或登录过期，可点击“打开 Edge 登录 SEP”。",
            font=FONTS["small"],
            fg=p.ink_muted,
            bg=p.surface,
            anchor="w",
            justify="left",
            wraplength=680,
        )
        self._session_detail.pack(fill="x", pady=(0, 14))
        self._labels_muted.append(self._session_detail)

        btn_row = tk.Frame(session_card.body, bg=p.surface)
        btn_row.pack(fill="x")
        self._surface_frames.append(btn_row)

        login_btn = FlatButton(
            btn_row,
            p,
            text="打开 Edge 登录 SEP",
            command=ctx.open_sep_login,
            variant="primary",
        )
        login_btn.pack(side="left", padx=(0, 10))
        self._buttons.append(login_btn)
        self._busy_buttons.append(login_btn)

        check_btn = FlatButton(
            btn_row,
            p,
            text="静默检测登录态",
            command=lambda: ctx.check_sep_session(False),
            variant="secondary",
        )
        check_btn.pack(side="left", padx=(0, 10))
        self._buttons.append(check_btn)
        self._busy_buttons.append(check_btn)

        export_btn = FlatButton(
            btn_row,
            p,
            text="打开导出目录",
            command=lambda: ctx.open_path_in_explorer(ctx.export_dir),
            variant="ghost",
        )
        export_btn.pack(side="left")
        self._buttons.append(export_btn)

        # 2. 工具清单卡片区域
        section_header = tk.Frame(self, bg=p.bg)
        section_header.pack(fill="x", pady=(4, 10))
        self._bg_frames.append(section_header)

        sec_title = tk.Label(
            section_header,
            text="实用工具模块",
            font=FONTS["h2"],
            fg=p.ink,
            bg=p.bg,
            anchor="w",
        )
        sec_title.pack(side="left")
        self._labels_primary.append(sec_title)

        sep_tools = ctx.registry.list_by_category("sep_tools")
        sec_count = tk.Label(
            section_header,
            text=f"当前已挂载 {len(sep_tools)} 个模块",
            font=FONTS["small"],
            fg=p.ink_muted,
            bg=p.bg,
        )
        sec_count.pack(side="right")
        self._labels_muted.append(sec_count)

        for tool in sep_tools:
            self._add_tool_item_card(tool)

        # 3. 架构扩展说明（轻量提示卡）
        ext_card = Card(
            self,
            p,
            title="模块化扩展准备就绪",
            subtitle="后续新增 SEP 实用工具（如一键评教、批量下载课件、成绩/讲座导出等）均可直接挂载为独立模块。",
        )
        ext_card.pack(fill="x", pady=(6, 0))
        self._cards.append(ext_card)

        hint_text = (
            "• 统一会话：工具直接调用 ctx.create_sep_client(...) 即可复用 SEP / 教务 / MOOC 登录态。\n"
            "• 异步安全：耗时操作通过 ctx.run_task(...) 在后台执行，界面保持流畅并支持随时取消。\n"
            "• 独立存储：每个工具可通过 ctx.settings.get_tool_config(tool_id) 持久化专属参数。"
        )
        hint_lbl = tk.Label(
            ext_card.body,
            text=hint_text,
            font=FONTS["small"],
            fg=p.ink_secondary,
            bg=p.surface,
            justify="left",
            anchor="w",
        )
        hint_lbl.pack(fill="x")
        self._labels_secondary.append(hint_lbl)

        # 同步当前会话快照
        state, detail, subs = ctx.get_session_snapshot()
        self.on_session_state_changed(state, detail, subs)

    def _add_tool_item_card(self, tool: BaseTool) -> None:
        p = self.ctx.palette
        outer = tk.Frame(
            self,
            bg=p.surface,
            highlightthickness=1,
            highlightbackground=p.border,
            highlightcolor=p.border,
        )
        outer.pack(fill="x", pady=(0, 10))

        inner = tk.Frame(outer, bg=p.surface)
        inner.pack(fill="x", padx=20, pady=15)

        left = tk.Frame(inner, bg=p.surface)
        left.pack(side="left", fill="x", expand=True)
        self._surface_frames.append(left)

        title_row = tk.Frame(left, bg=p.surface)
        title_row.pack(fill="x")
        self._surface_frames.append(title_row)

        name_lbl = tk.Label(
            title_row,
            text=tool.name,
            font=FONTS["h3"],
            fg=p.ink,
            bg=p.surface,
            anchor="w",
        )
        name_lbl.pack(side="left")

        badge_lbl: tk.Label | None = None
        if tool.badge_text:
            badge_lbl = tk.Label(
                title_row,
                text=f" {tool.badge_text} ",
                font=FONTS["caption"],
                fg=p.ink_secondary,
                bg=p.surface_subtle,
                padx=5,
                pady=1,
            )
            badge_lbl.pack(side="left", padx=(8, 0))

        summary_lbl = tk.Label(
            left,
            text=tool.summary,
            font=FONTS["small"],
            fg=p.ink_secondary,
            bg=p.surface,
            anchor="w",
            justify="left",
        )
        summary_lbl.pack(fill="x", pady=(4, 0))

        open_btn = FlatButton(
            inner,
            p,
            text="进入工具 →",
            command=lambda tid=tool.tool_id: self.ctx.navigate(tid),
            variant="secondary",
            padx=12,
            pady=6,
        )
        open_btn.pack(side="right", padx=(14, 0))
        self._buttons.append(open_btn)
        self._tool_cards.append((outer, inner, name_lbl, summary_lbl, badge_lbl, open_btn))

    def on_session_state_changed(
        self,
        sep_state: str,
        detail: str,
        subsystems: dict[str, bool | None],
    ) -> None:
        if detail:
            self._session_detail.configure(text=detail)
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
        for frame in self._bg_frames:
            frame.configure(bg=palette.bg)
        for lbl in self._labels_primary:
            bg = palette.bg if lbl.master in self._bg_frames else palette.surface
            lbl.configure(fg=palette.ink, bg=bg)
        for lbl in self._labels_secondary:
            bg = palette.bg if lbl.master in self._bg_frames else palette.surface
            lbl.configure(fg=palette.ink_secondary, bg=bg)
        for lbl in self._labels_muted:
            bg = palette.bg if lbl.master in self._bg_frames else palette.surface
            lbl.configure(fg=palette.ink_muted, bg=bg)
        for outer, inner, name_lbl, summary_lbl, badge_lbl, open_btn in self._tool_cards:
            outer.configure(
                bg=palette.surface,
                highlightbackground=palette.border,
                highlightcolor=palette.border,
            )
            inner.configure(bg=palette.surface)
            name_lbl.configure(fg=palette.ink, bg=palette.surface)
            summary_lbl.configure(fg=palette.ink_secondary, bg=palette.surface)
            if badge_lbl is not None:
                badge_lbl.configure(fg=palette.ink_secondary, bg=palette.surface_subtle)
            open_btn.apply_theme(palette)


class OverviewTool(BaseTool):
    tool_id = "overview"
    name = "工作台"
    category = "workspace"
    summary = "查看 SEP 登录会话状态与已安装工具入口"

    def create_panel(self, parent: tk.Misc, ctx: ToolContext) -> ToolPanel:
        return OverviewPanel(parent, ctx)
