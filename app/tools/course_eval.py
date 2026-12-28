"""本科期末课程评估自动填充工具（适配 bkkcpj.ucas.ac.cn）。"""

from __future__ import annotations

import queue
import tkinter as tk
from tkinter import ttk

from ..core.course_eval_driver import CourseEvalDriver
from ..core.eval_rules import (
    HOMEWORK_OPTION_CHOICES,
    TA_POLICY_CHOICES,
    EvalFillConfig,
)
from ..core.runner import TaskHandle
from ..theme import FONTS, ThemePalette
from ..ui.widgets import Card, FlatButton, StatusPill
from .base import BaseTool, ToolContext, ToolPanel


class CourseEvalPanel(ToolPanel):
    """护眼极简风格：本科期末评教自动填充面板。"""

    def __init__(self, parent: tk.Misc, ctx: ToolContext):
        super().__init__(parent, ctx)
        p = ctx.palette
        saved = ctx.settings.get_tool_config("course_eval")

        self._cmd_queue: queue.Queue[str] = queue.Queue()
        self._active_mode: str = ""  # "" | "sequential" | "companion"
        self._cards: list[Card] = []
        self._buttons: list[FlatButton] = []
        self._start_buttons: list[FlatButton] = []
        self._surface_frames: list[tk.Frame] = []
        self._labels_primary: list[tk.Label] = []
        self._labels_secondary: list[tk.Label] = []
        self._labels_muted: list[tk.Label] = []
        self._radiobuttons: list[tk.Radiobutton] = []
        self._course_rows: dict[str, tuple[tk.Frame, tk.Label, tk.Label, StatusPill]] = {}

        # --------------------------------------------------------------
        # 卡片 1：填充规则配置
        # --------------------------------------------------------------
        cfg_card = Card(
            self,
            p,
            title="填充规则配置",
            subtitle="适配理论课 / 实验课 / 体育课 / 讲座等不同问卷模板：所有评分题自动选最高好评，并智能处理作业耗时与助教题。",
        )
        cfg_card.pack(fill="x", pady=(0, 16))
        self._cards.append(cfg_card)

        # 第一行：作业耗时 + 填空题文案（并排双列，清爽紧凑）
        row1 = tk.Frame(cfg_card.body, bg=p.surface)
        row1.pack(fill="x", pady=(0, 14))
        self._surface_frames.append(row1)

        hw_col = tk.Frame(row1, bg=p.surface)
        hw_col.pack(side="left", fill="x", expand=True, padx=(0, 18))
        self._surface_frames.append(hw_col)

        hw_lbl = tk.Label(
            hw_col,
            text="课后作业/学习耗时（单选题自动匹配，默认 1h）",
            font=FONTS["small"],
            fg=p.ink_secondary,
            bg=p.surface,
            anchor="w",
        )
        hw_lbl.pack(fill="x", pady=(0, 5))
        self._labels_secondary.append(hw_lbl)

        self._hw_var = tk.StringVar(
            value=str(saved.get("homework_option") or HOMEWORK_OPTION_CHOICES[0])
        )
        self._hw_combo = ttk.Combobox(
            hw_col,
            textvariable=self._hw_var,
            values=list(HOMEWORK_OPTION_CHOICES),
            state="readonly",
            font=FONTS["body"],
        )
        self._hw_combo.pack(fill="x")
        self._hw_combo.bind("<<ComboboxSelected>>", lambda _e: self._save_config())

        comment_col = tk.Frame(row1, bg=p.surface)
        comment_col.pack(side="left", fill="x", expand=True)
        self._surface_frames.append(comment_col)

        comment_lbl = tk.Label(
            comment_col,
            text="主观问答题 / 填空题统一填写文案",
            font=FONTS["small"],
            fg=p.ink_secondary,
            bg=p.surface,
            anchor="w",
        )
        comment_lbl.pack(fill="x", pady=(0, 5))
        self._labels_secondary.append(comment_lbl)

        self._comment_var = tk.StringVar(value=str(saved.get("comment_text") or "非常好"))
        self._comment_entry = tk.Entry(
            comment_col,
            textvariable=self._comment_var,
            font=FONTS["body"],
            relief="flat",
            highlightthickness=1,
            bd=4,
        )
        self._comment_entry.pack(fill="x")
        self._comment_entry.bind("<FocusOut>", lambda _e: self._save_config())

        # 第二行：助教评价门控题策略
        ta_lbl = tk.Label(
            cfg_card.body,
            text="遇到「本课程是否有助教？」门控题时的策略",
            font=FONTS["small"],
            fg=p.ink_secondary,
            bg=p.surface,
            anchor="w",
        )
        ta_lbl.pack(fill="x", pady=(0, 4))
        self._labels_secondary.append(ta_lbl)

        self._ta_var = tk.StringVar(value=str(saved.get("ta_policy") or "no_ta"))
        ta_box = tk.Frame(cfg_card.body, bg=p.surface)
        ta_box.pack(fill="x", pady=(0, 12))
        self._surface_frames.append(ta_box)

        for key, text in TA_POLICY_CHOICES:
            rb = tk.Radiobutton(
                ta_box,
                text=text,
                variable=self._ta_var,
                value=key,
                command=self._save_config,
                font=FONTS["body"],
                anchor="w",
                cursor="hand2",
            )
            rb.pack(fill="x", pady=1)
            self._radiobuttons.append(rb)

        # 第三行：提交方式（默认仅填充不提交）
        submit_lbl = tk.Label(
            cfg_card.body,
            text="填完单门问卷后的提交方式",
            font=FONTS["small"],
            fg=p.ink_secondary,
            bg=p.surface,
            anchor="w",
        )
        submit_lbl.pack(fill="x", pady=(0, 4))
        self._labels_secondary.append(submit_lbl)

        self._auto_submit_var = tk.BooleanVar(value=bool(saved.get("auto_submit", False)))
        submit_box = tk.Frame(cfg_card.body, bg=p.surface)
        submit_box.pack(fill="x")
        self._surface_frames.append(submit_box)

        rb_manual = tk.Radiobutton(
            submit_box,
            text="仅自动填充，由我扫一眼后手动点「提交」（推荐：提交或关闭标签页后自动切下一门）",
            variable=self._auto_submit_var,
            value=False,
            command=self._save_config,
            font=FONTS["body"],
            anchor="w",
            cursor="hand2",
        )
        rb_manual.pack(fill="x", pady=1)
        self._radiobuttons.append(rb_manual)

        rb_auto = tk.Radiobutton(
            submit_box,
            text="校验全部必填项无遗漏后，自动点击「提交」并连续进入下一门",
            variable=self._auto_submit_var,
            value=True,
            command=self._save_config,
            font=FONTS["body"],
            anchor="w",
            cursor="hand2",
        )
        rb_auto.pack(fill="x", pady=1)
        self._radiobuttons.append(rb_auto)

        # --------------------------------------------------------------
        # 卡片 2：执行控制区
        # --------------------------------------------------------------
        ctrl_card = Card(
            self,
            p,
            title="一键执行",
            subtitle="自动复用 SEP 登录态跳转至本科课程评价系统（bkkcpj.ucas.ac.cn），并自动跳过空学期定位待评课程。",
        )
        ctrl_card.pack(fill="x", pady=(0, 16))
        self._cards.append(ctrl_card)

        btn_row = tk.Frame(ctrl_card.body, bg=p.surface)
        btn_row.pack(fill="x", pady=(0, 10))
        self._surface_frames.append(btn_row)

        self._seq_btn = FlatButton(
            btn_row,
            p,
            text="一键开始：扫描并逐门填充",
            command=self._start_sequential,
            variant="primary",
        )
        self._seq_btn.pack(side="left", padx=(0, 10))
        self._buttons.append(self._seq_btn)
        self._start_buttons.append(self._seq_btn)

        self._companion_btn = FlatButton(
            btn_row,
            p,
            text="打开评教页（手动选课模式）",
            command=self._start_companion,
            variant="secondary",
        )
        self._companion_btn.pack(side="left", padx=(0, 10))
        self._buttons.append(self._companion_btn)
        self._start_buttons.append(self._companion_btn)

        self._fill_now_btn = FlatButton(
            btn_row,
            p,
            text="填充当前问卷页",
            command=lambda: self._send_cmd("fill_active"),
            variant="secondary",
        )
        self._fill_now_btn.pack(side="left", padx=(0, 10))
        self._fill_now_btn.set_enabled(False)
        self._buttons.append(self._fill_now_btn)

        self._next_btn = FlatButton(
            btn_row,
            p,
            text="跳过 / 下一门",
            command=lambda: self._send_cmd("next_course"),
            variant="ghost",
        )
        self._next_btn.pack(side="left")
        self._next_btn.set_enabled(False)
        self._buttons.append(self._next_btn)

        self._mode_hint = tk.Label(
            ctrl_card.body,
            text="提示：运行中可随时点击「填充当前问卷页」重新填充当前表单，或点击底部「取消」安全中止。",
            font=FONTS["small"],
            fg=p.ink_muted,
            bg=p.surface,
            anchor="w",
            justify="left",
        )
        self._mode_hint.pack(fill="x")
        self._labels_muted.append(self._mode_hint)

        # --------------------------------------------------------------
        # 卡片 3：本次课程填充进度清单
        # --------------------------------------------------------------
        list_card = Card(
            self,
            p,
            title="本次填充记录",
            subtitle="实时展示每门课程的填充题数与当前状态。",
        )
        list_card.pack(fill="x")
        self._cards.append(list_card)

        self._list_body = list_card.body
        self._empty_label = tk.Label(
            self._list_body,
            text="尚未开始填充。点击上方「一键开始：扫描并逐门填充」即可自动拉取当前学期待评课程。",
            font=FONTS["small"],
            fg=p.ink_muted,
            bg=p.surface,
            anchor="w",
        )
        self._empty_label.pack(fill="x")
        self._labels_muted.append(self._empty_label)

        self.apply_theme(p)

    # ------------------------------------------------------------------
    # 配置读写
    # ------------------------------------------------------------------
    def _build_config(self) -> EvalFillConfig:
        hw_opt = self._hw_var.get().strip() or HOMEWORK_OPTION_CHOICES[0]
        comment = self._comment_var.get().strip() or "非常好"
        ta_policy = self._ta_var.get().strip() or "no_ta"
        return EvalFillConfig(
            homework_option=hw_opt,
            homework_text="1h",
            comment_text=comment,
            ta_policy=ta_policy,
            auto_submit=bool(self._auto_submit_var.get()),
        )

    def _save_config(self) -> None:
        cfg = self._build_config()
        self.ctx.settings.set_tool_config(
            "course_eval",
            {
                "homework_option": cfg.homework_option,
                "comment_text": cfg.comment_text,
                "ta_policy": cfg.ta_policy,
                "auto_submit": cfg.auto_submit,
            },
        )

    # ------------------------------------------------------------------
    # 任务控制与实时记录更新
    # ------------------------------------------------------------------
    def _clear_cmd_queue(self) -> None:
        while True:
            try:
                self._cmd_queue.get_nowait()
            except queue.Empty:
                break

    def _send_cmd(self, cmd: str) -> None:
        if not self._active_mode:
            return
        self._cmd_queue.put(cmd)

    def _reset_course_list(self) -> None:
        for row_frame, _, _, _ in self._course_rows.values():
            row_frame.destroy()
        self._course_rows.clear()
        self._empty_label.pack(fill="x")

    def _schedule_course_update(self, course: str, state: str, detail: str) -> None:
        self.after(0, lambda: self._upsert_course_row(course, state, detail))

    def _upsert_course_row(self, course: str, state: str, detail: str) -> None:
        p = self.ctx.palette
        self._empty_label.pack_forget()

        tone_map = {
            "pending": ("待填写", "neutral"),
            "filling": ("填充中", "neutral"),
            "ready": ("待提交", "warn"),
            "done": ("已完成", "success"),
            "warn": ("需注意", "warn"),
        }
        pill_text, pill_tone = tone_map.get(state, ("处理中", "neutral"))

        if course in self._course_rows:
            _row, _title_lbl, detail_lbl, pill = self._course_rows[course]
            detail_lbl.configure(text=detail)
            pill.set_state(pill_text, pill_tone)
            return

        row = tk.Frame(
            self._list_body,
            bg=p.surface,
            highlightthickness=1,
            highlightbackground=p.border,
        )
        row.pack(fill="x", pady=(0, 8))

        left = tk.Frame(row, bg=p.surface)
        left.pack(side="left", fill="x", expand=True, padx=12, pady=9)
        self._surface_frames.append(left)

        title_lbl = tk.Label(
            left, text=course, font=FONTS["body_bold"], fg=p.ink, bg=p.surface, anchor="w"
        )
        title_lbl.pack(fill="x")

        detail_lbl = tk.Label(
            left, text=detail, font=FONTS["small"], fg=p.ink_secondary, bg=p.surface, anchor="w"
        )
        detail_lbl.pack(fill="x", pady=(2, 0))

        pill = StatusPill(row, p, text=pill_text, tone=pill_tone)
        pill.pack(side="right", padx=12)

        self._course_rows[course] = (row, title_lbl, detail_lbl, pill)

    def _start_sequential(self) -> None:
        self._save_config()
        cfg = self._build_config()
        self._clear_cmd_queue()
        self._reset_course_list()
        self._active_mode = "sequential"

        def _job(handle: TaskHandle) -> dict[str, int]:
            with self.ctx.create_session(handle) as session:
                driver = CourseEvalDriver(
                    session=session,
                    handle=handle,
                    on_course_update=self._schedule_course_update,
                )
                return driver.run_sequential_mode(cfg, self._cmd_queue)

        def _done(ok: bool, result: object, _err: str | None) -> None:
            self._active_mode = ""
            self._sync_live_buttons(False)
            if ok and isinstance(result, dict):
                total = result.get("total", 0)
                filled = result.get("filled", 0)
                submitted = result.get("submitted", 0)
                if total > 0:
                    self.ctx.log_local(
                        f"期末评教处理结束：共扫描 {total} 门，已填充 {filled} 门，已提交/完成 {submitted} 门。",
                        "success",
                    )

        started = self.ctx.run_task("本科期末评教 · 逐门自动填充", _job, on_done=_done)
        if started:
            self._sync_live_buttons(True)
        else:
            self._active_mode = ""

    def _start_companion(self) -> None:
        self._save_config()
        self._clear_cmd_queue()
        self._reset_course_list()
        self._active_mode = "companion"

        def _job(handle: TaskHandle) -> dict[str, int]:
            with self.ctx.create_session(handle) as session:
                driver = CourseEvalDriver(
                    session=session,
                    handle=handle,
                    on_course_update=self._schedule_course_update,
                )
                return driver.run_interactive_companion_mode(
                    get_config=self._build_config,
                    cmd_queue=self._cmd_queue,
                )

        def _done(ok: bool, result: object, _err: str | None) -> None:
            self._active_mode = ""
            self._sync_live_buttons(False)
            if ok and isinstance(result, dict):
                self.ctx.log_local(
                    f"评教伴随模式已结束，本次累计一键填充 {result.get('filled', 0)} 份问卷。",
                    "info",
                )

        started = self.ctx.run_task("本科期末评教 · 手动选课伴随模式", _job, on_done=_done)
        if started:
            self._sync_live_buttons(True)
        else:
            self._active_mode = ""

    def _sync_live_buttons(self, busy: bool) -> None:
        for btn in self._start_buttons:
            btn.set_enabled(not busy)
        self._fill_now_btn.set_enabled(busy and self._active_mode in ("sequential", "companion"))
        self._next_btn.set_enabled(busy and self._active_mode == "sequential")

    def on_task_busy_changed(self, busy: bool) -> None:
        if not busy:
            self._active_mode = ""
        self._sync_live_buttons(busy)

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
        for lbl in self._labels_muted:
            lbl.configure(fg=palette.ink_muted, bg=palette.surface)
        for rb in self._radiobuttons:
            rb.configure(
                bg=palette.surface,
                fg=palette.ink,
                activebackground=palette.surface,
                activeforeground=palette.ink,
                selectcolor=palette.surface_subtle,
            )

        self._comment_entry.configure(
            bg=palette.surface_subtle,
            fg=palette.ink,
            insertbackground=palette.ink,
            highlightbackground=palette.border_strong,
            highlightcolor=palette.accent,
        )

        # 同步美化 ttk.Combobox 下拉框配色
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "TCombobox",
            fieldbackground=palette.surface_subtle,
            background=palette.surface_subtle,
            foreground=palette.ink,
            bordercolor=palette.border_strong,
            arrowcolor=palette.ink_secondary,
            padding=4,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", palette.surface_subtle)],
            foreground=[("readonly", palette.ink)],
            selectbackground=[("readonly", palette.surface_subtle)],
            selectforeground=[("readonly", palette.ink)],
        )

        for row, title_lbl, detail_lbl, pill in self._course_rows.values():
            row.configure(
                bg=palette.surface,
                highlightbackground=palette.border,
                highlightcolor=palette.border,
            )
            title_lbl.configure(fg=palette.ink, bg=palette.surface)
            detail_lbl.configure(fg=palette.ink_secondary, bg=palette.surface)
            pill.apply_theme(palette)


class CourseEvalTool(BaseTool):
    tool_id = "course_eval"
    name = "本科期末评教"
    category = "sep_tools"
    summary = "自动进入 SEP 本科课程评价，按好评规则一键填充单选、作业耗时（1h）与填空题（非常好）"
    badge_text = "实用"

    def create_panel(self, parent: tk.Misc, ctx: ToolContext) -> ToolPanel:
        return CourseEvalPanel(parent, ctx)
