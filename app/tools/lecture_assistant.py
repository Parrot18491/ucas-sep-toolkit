"""讲座助手：按专题分类与关键词筛选科学前沿/人文讲座，支持即时与到点单次预约（方案 B）。"""

from __future__ import annotations

import re
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import messagebox, ttk

from ..core.lecture_driver import LectureDriver, LectureFetchBundle, ReservationResult
from ..core.lecture_models import (
    AUDIENCE_CHOICES,
    CAMPUS_CHOICES,
    LectureFilter,
    LectureItem,
    LectureStateSnapshot,
    LectureStateStore,
    ScheduledReservation,
    build_lecture_ics,
    collect_topics,
    filter_lectures,
    parse_trigger_datetime,
)
from ..core.runner import TaskHandle
from ..theme import FONTS, ThemePalette
from ..ui.widgets import Card, FlatButton, StatusPill
from .base import BaseTool, ToolContext, ToolPanel

_TREE_COLUMNS: tuple[tuple[str, str, int, str], ...] = (
    ("topic", "讲座专题", 155, "w"),
    ("title", "讲座名称", 215, "w"),
    ("hours", "学时", 42, "center"),
    ("location", "讲座地点", 160, "w"),
    ("lecture_time", "讲座时间", 132, "center"),
    ("audience", "面向对象", 74, "center"),
    ("speaker", "主讲人", 68, "center"),
    ("department", "部门", 125, "w"),
    ("status", "预约状态", 112, "center"),
)


def _format_countdown(delta_seconds: float) -> str:
    sec = int(delta_seconds)
    if sec <= 0:
        return "即将触发"
    days, rem = divmod(sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    if days > 0:
        return f"还有 {days}天 {hours:02d}:{mins:02d}:{secs:02d}"
    return f"还有 {hours:02d}:{mins:02d}:{secs:02d}"


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "_", (name or "").strip())
    return cleaned[:48] or "lecture"


class LectureAssistantPanel(ToolPanel):
    """护眼极简风格：讲座更新筛选（专题分类 + 9 列表格）与到点单次预约助手。"""

    def __init__(self, parent: tk.Misc, ctx: ToolContext):
        super().__init__(parent, ctx)
        p = ctx.palette
        saved = ctx.settings.get_tool_config("lecture_assistant")

        self._store = LectureStateStore()
        self._snapshot: LectureStateSnapshot = self._store.load()
        self._filtered_items: list[LectureItem] = []
        self._item_by_iid: dict[str, LectureItem] = {}
        self._sort_col: str = ""
        self._sort_reverse: bool = False
        self._tick_job: str | None = None
        self._in_flight_sched_uid: str = ""

        self._cards: list[Card] = []
        self._buttons: list[FlatButton] = []
        self._busy_buttons: list[FlatButton] = []
        self._surface_frames: list[tk.Frame] = []
        self._labels_primary: list[tk.Label] = []
        self._labels_secondary: list[tk.Label] = []
        self._labels_muted: list[tk.Label] = []
        self._entries: list[tk.Entry] = []
        self._checkbuttons: list[tk.Checkbutton] = []
        self._sched_rows: dict[str, tuple[tk.Frame, tk.Frame, tk.Label, tk.Label, StatusPill, FlatButton]] = {}

        # --------------------------------------------------------------
        # 卡片 1：更新拉取与专题 / 关键词筛选
        # --------------------------------------------------------------
        filter_card = Card(
            self,
            p,
            title="专题分类与筛选",
            subtitle="拉取教务系统「科学前沿讲座」与「人文讲座」，按专题分类和自定义关键词只展示你感兴趣的场次。",
        )
        filter_card.pack(fill="x", pady=(0, 14))
        self._cards.append(filter_card)

        # 顶部控制行：刷新 + 抓取页数 + 听讲统计摘要
        top_row = tk.Frame(filter_card.body, bg=p.surface)
        top_row.pack(fill="x", pady=(0, 12))
        self._surface_frames.append(top_row)

        self._refresh_btn = FlatButton(
            top_row,
            p,
            text="刷新讲座列表",
            command=self._refresh_lectures,
            variant="primary",
        )
        self._refresh_btn.pack(side="left", padx=(0, 10))
        self._buttons.append(self._refresh_btn)
        self._busy_buttons.append(self._refresh_btn)

        pages_lbl = tk.Label(
            top_row, text="每类抓取页数", font=FONTS["small"], fg=p.ink_secondary, bg=p.surface
        )
        pages_lbl.pack(side="left", padx=(4, 6))
        self._labels_secondary.append(pages_lbl)

        self._pages_var = tk.StringVar(value=str(saved.get("pages_per_category") or "3"))
        self._pages_combo = ttk.Combobox(
            top_row,
            textvariable=self._pages_var,
            values=["2", "3", "5"],
            width=4,
            state="readonly",
            font=FONTS["small"],
        )
        self._pages_combo.pack(side="left", padx=(0, 14))
        self._pages_combo.bind("<<ComboboxSelected>>", lambda _e: self._save_filter_prefs())

        self._stat_label = tk.Label(
            top_row,
            text="",
            font=FONTS["small"],
            fg=p.ink_muted,
            bg=p.surface,
            anchor="e",
        )
        self._stat_label.pack(side="right", fill="x", expand=True)
        self._labels_muted.append(self._stat_label)

        # 筛选行 1：类别 + 专题分类 + 校区 + 面向对象
        flt_row1 = tk.Frame(filter_card.body, bg=p.surface)
        flt_row1.pack(fill="x", pady=(0, 10))
        self._surface_frames.append(flt_row1)

        self._cat_var = tk.StringVar(value=str(saved.get("category") or "全部类别"))
        self._add_labeled_combo(
            flt_row1,
            "类别",
            self._cat_var,
            ["全部类别", "科学前沿讲座", "人文讲座"],
            width=13,
            on_change=self._on_category_or_filter_changed,
        )

        self._topic_var = tk.StringVar(value="全部专题")
        self._topic_combo = self._add_labeled_combo(
            flt_row1,
            "讲座专题",
            self._topic_var,
            ["全部专题"],
            width=26,
            on_change=self._apply_filter_and_save,
        )

        self._campus_var = tk.StringVar(value=str(saved.get("campus") or "全部校区"))
        self._add_labeled_combo(
            flt_row1,
            "校区",
            self._campus_var,
            list(CAMPUS_CHOICES),
            width=10,
            on_change=self._apply_filter_and_save,
        )

        self._audience_var = tk.StringVar(value=str(saved.get("audience") or "全部"))
        self._add_labeled_combo(
            flt_row1,
            "面向对象",
            self._audience_var,
            list(AUDIENCE_CHOICES),
            width=11,
            on_change=self._apply_filter_and_save,
        )

        # 筛选行 2：感兴趣关键词 + 排除词 + 快捷勾选
        flt_row2 = tk.Frame(filter_card.body, bg=p.surface)
        flt_row2.pack(fill="x", pady=(0, 8))
        self._surface_frames.append(flt_row2)

        kw_lbl = tk.Label(
            flt_row2, text="感兴趣筛选词", font=FONTS["small"], fg=p.ink_secondary, bg=p.surface
        )
        kw_lbl.pack(side="left", padx=(0, 6))
        self._labels_secondary.append(kw_lbl)

        self._kw_var = tk.StringVar(value=str(saved.get("keywords") or ""))
        self._kw_entry = tk.Entry(
            flt_row2,
            textvariable=self._kw_var,
            font=FONTS["body"],
            relief="flat",
            highlightthickness=1,
            bd=4,
            width=26,
        )
        self._kw_entry.pack(side="left", fill="x", expand=True, padx=(0, 14))
        self._kw_entry.bind("<KeyRelease>", lambda _e: self._apply_filter_and_save())
        self._entries.append(self._kw_entry)

        exc_lbl = tk.Label(
            flt_row2, text="排除词", font=FONTS["small"], fg=p.ink_secondary, bg=p.surface
        )
        exc_lbl.pack(side="left", padx=(0, 6))
        self._labels_secondary.append(exc_lbl)

        self._exc_var = tk.StringVar(value=str(saved.get("exclude_keywords") or ""))
        self._exc_entry = tk.Entry(
            flt_row2,
            textvariable=self._exc_var,
            font=FONTS["body"],
            relief="flat",
            highlightthickness=1,
            bd=4,
            width=18,
        )
        self._exc_entry.pack(side="left", fill="x", expand=True)
        self._exc_entry.bind("<KeyRelease>", lambda _e: self._apply_filter_and_save())
        self._entries.append(self._exc_entry)

        flt_row3 = tk.Frame(filter_card.body, bg=p.surface)
        flt_row3.pack(fill="x")
        self._surface_frames.append(flt_row3)

        self._hide_closed_var = tk.BooleanVar(value=bool(saved.get("hide_closed", True)))
        cb_hide = tk.Checkbutton(
            flt_row3,
            text="隐藏「预约已结束」",
            variable=self._hide_closed_var,
            command=self._apply_filter_and_save,
            font=FONTS["small"],
            cursor="hand2",
        )
        cb_hide.pack(side="left", padx=(0, 16))
        self._checkbuttons.append(cb_hide)

        self._only_res_var = tk.BooleanVar(value=bool(saved.get("only_reservable", False)))
        cb_res = tk.Checkbutton(
            flt_row3,
            text="仅看「可报名 / 待开放预约」",
            variable=self._only_res_var,
            command=self._apply_filter_and_save,
            font=FONTS["small"],
            cursor="hand2",
        )
        cb_res.pack(side="left", padx=(0, 16))
        self._checkbuttons.append(cb_res)

        kw_hint = tk.Label(
            flt_row3,
            text="多个词用逗号或空格分隔（同时匹配专题、名称、主讲人、部门与地点）",
            font=FONTS["caption"],
            fg=p.ink_muted,
            bg=p.surface,
        )
        kw_hint.pack(side="right")
        self._labels_muted.append(kw_hint)

        # --------------------------------------------------------------
        # 卡片 2：讲座预览表格（与教务系统截图一致的 9 列表格）
        # --------------------------------------------------------------
        table_card = Card(
            self,
            p,
            title="讲座列表",
            subtitle="按教务系统 9 列样式展示；点击表头可排序（点「讲座专题」即可按专题归类），双击可查看详情。",
        )
        table_card.pack(fill="x", pady=(0, 14))
        self._cards.append(table_card)

        self._count_label = tk.Label(
            table_card.body,
            text="暂无数据，请点击上方「刷新讲座列表」。",
            font=FONTS["small"],
            fg=p.ink_secondary,
            bg=p.surface,
            anchor="w",
        )
        self._count_label.pack(fill="x", pady=(0, 8))
        self._labels_secondary.append(self._count_label)

        tree_wrap = tk.Frame(
            table_card.body,
            bg=p.surface,
            highlightthickness=1,
            highlightbackground=p.border,
        )
        tree_wrap.pack(fill="x", pady=(0, 10))
        self._tree_wrap = tree_wrap

        col_ids = [c[0] for c in _TREE_COLUMNS]
        self._tree = ttk.Treeview(
            tree_wrap,
            columns=col_ids,
            show="headings",
            height=11,
            selectmode="browse",
            style="Lecture.Treeview",
        )
        for col_id, col_text, col_width, col_anchor in _TREE_COLUMNS:
            self._tree.heading(
                col_id,
                text=col_text,
                anchor="w" if col_anchor == "w" else "center",
                command=lambda cid=col_id: self._sort_by(cid),
            )
            self._tree.column(col_id, width=col_width, minwidth=40, anchor=col_anchor, stretch=False)

        v_scroll = ttk.Scrollbar(tree_wrap, orient="vertical", command=self._tree.yview)
        h_scroll = ttk.Scrollbar(tree_wrap, orient="horizontal", command=self._tree.xview)
        self._tree.configure(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)

        self._tree.grid(row=0, column=0, sticky="nsew")
        v_scroll.grid(row=0, column=1, sticky="ns")
        h_scroll.grid(row=1, column=0, sticky="ew")
        tree_wrap.grid_rowconfigure(0, weight=1)
        tree_wrap.grid_columnconfigure(0, weight=1)

        self._tree.bind("<<TreeviewSelect>>", lambda _e: self._sync_selection_buttons())
        self._tree.bind("<Double-1>", lambda _e: self._view_selected_detail())

        # 表格下方操作栏
        op_row = tk.Frame(table_card.body, bg=p.surface)
        op_row.pack(fill="x")
        self._surface_frames.append(op_row)

        self._detail_btn = FlatButton(
            op_row,
            p,
            text="查看详情",
            command=self._view_selected_detail,
            variant="secondary",
        )
        self._detail_btn.pack(side="left", padx=(0, 10))
        self._buttons.append(self._detail_btn)
        self._busy_buttons.append(self._detail_btn)

        self._reserve_now_btn = FlatButton(
            op_row,
            p,
            text="立即预约（单次）",
            command=self._reserve_selected_now,
            variant="primary",
        )
        self._reserve_now_btn.pack(side="left", padx=(0, 10))
        self._buttons.append(self._reserve_now_btn)
        self._busy_buttons.append(self._reserve_now_btn)

        self._schedule_btn = FlatButton(
            op_row,
            p,
            text="设为到点自动预约",
            command=self._schedule_selected_lecture,
            variant="secondary",
        )
        self._schedule_btn.pack(side="left", padx=(0, 10))
        self._buttons.append(self._schedule_btn)

        self._ics_btn = FlatButton(
            op_row,
            p,
            text="导出日历 (.ics)",
            command=self._export_selected_ics,
            variant="ghost",
        )
        self._ics_btn.pack(side="left")
        self._buttons.append(self._ics_btn)

        # --------------------------------------------------------------
        # 卡片 3：到点自动预约队列（方案 B：提前 3 分钟检活 + 到点单次预约）
        # --------------------------------------------------------------
        sched_card = Card(
            self,
            p,
            title="到点自动预约队列（方案 B）",
            subtitle="仅针对你亲自确认时间不冲突的讲座：开放前 3 分钟静默检活 SEP 会话，到点温和执行单次报名（遇验证码自动暂停交由你手动完成）。",
        )
        sched_card.pack(fill="x")
        self._cards.append(sched_card)

        self._sched_body = sched_card.body
        self._sched_empty = tk.Label(
            self._sched_body,
            text="暂无待定时预约讲座。在上方选中「待开放」讲座并点击「设为到点自动预约」即可加入（需保持本工具运行）。",
            font=FONTS["small"],
            fg=p.ink_muted,
            bg=p.surface,
            anchor="w",
        )
        self._sched_empty.pack(fill="x")
        self._labels_muted.append(self._sched_empty)

        self.apply_theme(p)
        self._update_stats_banner()
        self._rebuild_topic_options()
        self._render_table()
        self._render_schedule_rows()
        self._sync_selection_buttons()

        self.bind("<Destroy>", self._on_destroy)
        self._tick_job = self.after(1000, self._scheduler_tick)

    def _add_labeled_combo(
        self,
        parent: tk.Frame,
        label_text: str,
        var: tk.StringVar,
        values: list[str],
        width: int,
        on_change,
    ) -> ttk.Combobox:
        p = self.ctx.palette
        lbl = tk.Label(parent, text=label_text, font=FONTS["small"], fg=p.ink_secondary, bg=p.surface)
        lbl.pack(side="left", padx=(0, 5))
        self._labels_secondary.append(lbl)

        combo = ttk.Combobox(
            parent,
            textvariable=var,
            values=values,
            width=width,
            state="readonly",
            font=FONTS["small"],
        )
        combo.pack(side="left", padx=(0, 12))
        combo.bind("<<ComboboxSelected>>", lambda _e: on_change())
        return combo

    # ------------------------------------------------------------------
    # 筛选与渲染
    # ------------------------------------------------------------------
    def _category_key(self) -> str:
        val = self._cat_var.get()
        if val == "科学前沿讲座":
            return "frontier"
        if val == "人文讲座":
            return "humanities"
        return "all"

    def _build_filter(self) -> LectureFilter:
        return LectureFilter(
            category=self._category_key(),
            topic=self._topic_var.get() or "全部专题",
            keywords=self._kw_var.get().strip(),
            exclude_keywords=self._exc_var.get().strip(),
            campus=self._campus_var.get() or "全部校区",
            audience=self._audience_var.get() or "全部",
            hide_closed=bool(self._hide_closed_var.get()),
            only_reservable=bool(self._only_res_var.get()),
        )

    def _save_filter_prefs(self) -> None:
        self.ctx.settings.set_tool_config(
            "lecture_assistant",
            {
                "pages_per_category": self._pages_var.get(),
                "category": self._cat_var.get(),
                "campus": self._campus_var.get(),
                "audience": self._audience_var.get(),
                "keywords": self._kw_var.get().strip(),
                "exclude_keywords": self._exc_var.get().strip(),
                "hide_closed": bool(self._hide_closed_var.get()),
                "only_reservable": bool(self._only_res_var.get()),
            },
        )

    def _on_category_or_filter_changed(self) -> None:
        self._rebuild_topic_options()
        self._apply_filter_and_save()

    def _apply_filter_and_save(self) -> None:
        self._save_filter_prefs()
        self._render_table()

    def _rebuild_topic_options(self) -> None:
        topics = collect_topics(self._snapshot.lectures, category=self._category_key())
        values = ["全部专题"] + topics
        self._topic_combo.configure(values=values)
        if self._topic_var.get() not in values:
            self._topic_var.set("全部专题")

    def _update_stats_banner(self) -> None:
        parts: list[str] = []
        if self._snapshot.frontier_stat:
            parts.append(f"前沿：{self._snapshot.frontier_stat}")
        if self._snapshot.humanities_stat:
            parts.append(f"人文：{self._snapshot.humanities_stat}")
        if self._snapshot.last_refresh:
            parts.append(f"更新于 {self._snapshot.last_refresh[5:16]}")
        self._stat_label.configure(text="  |  ".join(parts) if parts else "尚未拉取讲座数据")

    def _sort_by(self, col_id: str) -> None:
        if self._sort_col == col_id:
            self._sort_reverse = not self._sort_reverse
        else:
            self._sort_col = col_id
            self._sort_reverse = False
        self._render_table()

    def _render_table(self) -> None:
        flt = self._build_filter()
        items = filter_lectures(self._snapshot.lectures, flt)

        if self._sort_col:
            key_attr = "status_text" if self._sort_col == "status" else self._sort_col
            items = sorted(
                items,
                key=lambda x: str(getattr(x, key_attr, "") or ""),
                reverse=self._sort_reverse,
            )

        self._filtered_items = items
        self._item_by_iid.clear()
        for child in self._tree.get_children():
            self._tree.delete(child)

        for idx, item in enumerate(items):
            iid = f"lec_{idx}_{item.uid}"
            self._item_by_iid[iid] = item
            title_display = f"★ {item.title}" if item.is_new else item.title
            tag = item.status_kind
            if item.is_new and tag in ("open", "upcoming", "exempt"):
                tag = f"{tag}_new"
            self._tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    item.topic,
                    title_display,
                    item.hours,
                    item.location,
                    item.lecture_time,
                    item.audience,
                    item.speaker,
                    item.department,
                    item.status_text,
                ),
                tags=(tag,),
            )

        total_all = len(self._snapshot.lectures)
        open_cnt = sum(1 for x in items if x.status_kind == "open")
        upcoming_cnt = sum(1 for x in items if x.status_kind == "upcoming")
        new_cnt = sum(1 for x in items if x.is_new)
        if total_all == 0:
            self._count_label.configure(text="暂无数据，请点击上方「刷新讲座列表」。")
        else:
            summary = f"筛选显示 {len(items)} / {total_all} 场（可报名 {open_cnt} 场 · 待开放 {upcoming_cnt} 场"
            if new_cnt > 0:
                summary += f" · 本次新增 {new_cnt} 场"
            summary += "）"
            self._count_label.configure(text=summary)
        self._sync_selection_buttons()

    def _selected_item(self) -> LectureItem | None:
        sel = self._tree.selection()
        if not sel:
            return None
        return self._item_by_iid.get(sel[0])

    def _sync_selection_buttons(self) -> None:
        busy = self.ctx.runner.is_running
        item = self._selected_item()
        has_sel = item is not None
        self._detail_btn.set_enabled(has_sel and not busy and bool(item and item.detail_url))
        self._reserve_now_btn.set_enabled(
            has_sel and not busy and bool(item and item.status_kind == "open")
        )
        self._schedule_btn.set_enabled(
            has_sel and bool(item and item.status_kind in ("upcoming", "open", "unknown"))
        )
        self._ics_btn.set_enabled(has_sel)

    # ------------------------------------------------------------------
    # 核心任务：刷新、查详情、立即预约、导出 ICS
    # ------------------------------------------------------------------
    def _refresh_lectures(self) -> None:
        self._save_filter_prefs()
        try:
            pages = int(self._pages_var.get() or "3")
        except ValueError:
            pages = 3
        cat = self._category_key()
        inc_frontier = cat in ("all", "frontier")
        inc_humanities = cat in ("all", "humanities")

        def _job(handle: TaskHandle) -> LectureFetchBundle:
            with self.ctx.create_session(handle) as session:
                driver = LectureDriver(
                    session=session,
                    handle=handle,
                    headless_first=self.ctx.headless_default,
                )
                return driver.fetch_all_lectures(
                    pages_per_category=pages,
                    include_frontier=inc_frontier,
                    include_humanities=inc_humanities,
                )

        def _done(ok: bool, result: object, _err: str | None) -> None:
            if not ok or not isinstance(result, LectureFetchBundle):
                return
            # 若仅刷新了单一类别，保留另一类别的缓存，避免数据丢失
            merged_list = list(result.lectures)
            if cat != "all":
                other = [x for x in self._snapshot.lectures if x.category != cat]
                merged_list.extend(other)

            snapshot, new_count = self._store.merge_fresh_lectures(
                merged_list,
                frontier_stat=result.frontier_stat,
                humanities_stat=result.humanities_stat,
            )
            self._snapshot = snapshot
            self._update_stats_banner()
            self._rebuild_topic_options()
            self._render_table()
            msg = f"讲座列表刷新完成：共 {len(result.lectures)} 场"
            if new_count > 0:
                msg += f"，发现 {new_count} 场新发布讲座（已标 ★）。"
            self.ctx.log_local(msg, "success")

        self.ctx.run_task("刷新教务系统讲座列表", _job, on_done=_done)

    def _view_selected_detail(self) -> None:
        item = self._selected_item()
        if item is None or not item.detail_url:
            return
        if self.ctx.runner.is_running:
            self.ctx.log_local("当前已有任务运行，请稍后再查看详情。", "warn")
            return

        def _job(handle: TaskHandle) -> dict[str, str]:
            with self.ctx.create_session(handle) as session:
                driver = LectureDriver(
                    session=session,
                    handle=handle,
                    headless_first=self.ctx.headless_default,
                )
                return driver.fetch_lecture_detail(item.detail_url)

        def _done(ok: bool, result: object, _err: str | None) -> None:
            if ok and isinstance(result, dict):
                self._open_detail_dialog(item, result)

        self.ctx.run_task(f"查看讲座详情 · {item.title[:16]}", _job, on_done=_done)

    def _open_detail_dialog(self, item: LectureItem, detail: dict[str, str]) -> None:
        p = self.ctx.palette
        win = tk.Toplevel(self)
        win.title(f"讲座详情 · {item.title}")
        win.geometry("640x520")
        win.configure(bg=p.bg)
        win.transient(self.winfo_toplevel())

        wrap = tk.Frame(win, bg=p.bg)
        wrap.pack(fill="both", expand=True, padx=20, pady=16)

        tk.Label(
            wrap,
            text=item.title,
            font=FONTS["h2"],
            fg=p.ink,
            bg=p.bg,
            anchor="w",
            wraplength=580,
            justify="left",
        ).pack(fill="x", pady=(0, 4))

        tk.Label(
            wrap,
            text=f"{item.category_label}  ·  专题：{item.topic}  ·  状态：{item.status_text}",
            font=FONTS["small"],
            fg=p.ink_secondary,
            bg=p.bg,
            anchor="w",
        ).pack(fill="x", pady=(0, 12))

        text_box = tk.Text(
            wrap,
            wrap="word",
            font=FONTS["body"],
            bg=p.surface,
            fg=p.ink,
            bd=0,
            highlightthickness=1,
            highlightbackground=p.border,
            padx=14,
            pady=12,
        )
        text_box.pack(fill="both", expand=True, pady=(0, 12))

        order = [
            "讲座名称",
            "学时",
            "部门",
            "面向对象",
            "开始时间",
            "结束时间",
            "主会场地点",
            "分会场地点",
            "讲座介绍",
        ]
        lines: list[str] = []
        shown: set[str] = set()
        for k in order:
            if k in detail and detail[k]:
                lines.append(f"【{k}】\n{detail[k]}\n")
                shown.add(k)
        for k, v in detail.items():
            if k not in shown and v:
                lines.append(f"【{k}】\n{v}\n")
        if item.reserve_start:
            lines.append(f"【开放预约时间】\n{item.reserve_start} ~ {item.reserve_end}\n")

        text_box.insert("1.0", "\n".join(lines).strip() or "未提取到详情字段。")
        text_box.configure(state="disabled")

        btn_bar = tk.Frame(wrap, bg=p.bg)
        btn_bar.pack(fill="x")

        FlatButton(
            btn_bar,
            p,
            text="在 Edge 中打开详情页",
            command=lambda: self._open_url_in_edge(item.title, item.detail_url),
            variant="secondary",
        ).pack(side="left", padx=(0, 10))

        FlatButton(
            btn_bar,
            p,
            text="关闭",
            command=win.destroy,
            variant="ghost",
        ).pack(side="right")

    def _open_url_in_edge(self, title: str, url: str) -> None:
        def _job(handle: TaskHandle) -> None:
            with self.ctx.create_session(handle) as session:
                session.open_interactive_window(
                    urls=[url],
                    status_hint=f"已打开《{title}》详情页，查看完关闭浏览器即可。",
                )

        self.ctx.run_task(f"打开详情 · {title[:16]}", _job)

    def _reserve_selected_now(self) -> None:
        item = self._selected_item()
        if item is None:
            return
        confirmed = messagebox.askyesno(
            "确认单次预约讲座",
            f"即将通过可见 Edge 窗口为以下讲座执行单次报名：\n\n"
            f"专题：{item.topic}\n"
            f"名称：{item.title}\n"
            f"时间：{item.lecture_time}\n"
            f"地点：{item.location}\n\n"
            f"请确认该时间与你的个人课表不冲突，且确实计划前往听讲。\n是否继续？",
        )
        if not confirmed:
            return

        def _job(handle: TaskHandle) -> ReservationResult:
            with self.ctx.create_session(handle) as session:
                driver = LectureDriver(session=session, handle=handle, headless_first=False)
                return driver.reserve_lecture_once(
                    lecture_id=item.lecture_id,
                    title=item.title,
                    list_url=item.list_url,
                    hint_page=item.page_num,
                )

        def _done(ok: bool, result: object, _err: str | None) -> None:
            if ok and isinstance(result, ReservationResult):
                level = "success" if result.status == "done" else "warn"
                self.ctx.log_local(f"《{item.title}》：{result.message}", level)
                if result.status == "done":
                    messagebox.showinfo("预约结果", f"《{item.title}》\n\n{result.message}")
                else:
                    messagebox.showwarning("预约提示", f"《{item.title}》\n\n{result.message}")

        self.ctx.run_task(f"单次预约 · {item.title[:16]}", _job, on_done=_done)

    def _export_selected_ics(self) -> None:
        item = self._selected_item()
        if item is None:
            return
        ics_content = build_lecture_ics(item)
        filename = f"讲座_{_safe_filename(item.title)}.ics"
        out_path = self.ctx.export_dir / filename
        out_path.write_text(ics_content, encoding="utf-8")
        self.ctx.log_local(f"已导出日历文件：{out_path}", "success")
        if messagebox.askyesno(
            "日历导出成功",
            f"已保存到：\n{out_path}\n\n是否立即打开导出目录（双击 .ics 可导入系统日历）？",
        ):
            self.ctx.open_path_in_explorer(self.ctx.export_dir)

    # ------------------------------------------------------------------
    # 方案 B：到点自动预约队列与定时器
    # ------------------------------------------------------------------
    def _schedule_selected_lecture(self) -> None:
        item = self._selected_item()
        if item is None:
            return

        default_time = (
            f"{item.reserve_start}:00"
            if item.reserve_start
            else (datetime.now() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:00")
        )
        self._open_schedule_dialog(item, default_time)

    def _open_schedule_dialog(self, item: LectureItem, default_time: str) -> None:
        p = self.ctx.palette
        win = tk.Toplevel(self)
        win.title("添加到点自动预约（方案 B）")
        win.geometry("500x310")
        win.configure(bg=p.bg)
        win.transient(self.winfo_toplevel())
        win.grab_set()

        wrap = tk.Frame(win, bg=p.bg)
        wrap.pack(fill="both", expand=True, padx=22, pady=18)

        tk.Label(
            wrap,
            text=item.title,
            font=FONTS["h3"],
            fg=p.ink,
            bg=p.bg,
            anchor="w",
            wraplength=440,
            justify="left",
        ).pack(fill="x", pady=(0, 6))

        tk.Label(
            wrap,
            text=f"讲座时间：{item.lecture_time}\n讲座地点：{item.location}",
            font=FONTS["small"],
            fg=p.ink_secondary,
            bg=p.bg,
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(0, 14))

        tk.Label(
            wrap,
            text="开放预约触发时间（格式 YYYY-MM-DD HH:MM:SS，已自动识别）：",
            font=FONTS["small"],
            fg=p.ink,
            bg=p.bg,
            anchor="w",
        ).pack(fill="x", pady=(0, 5))

        time_var = tk.StringVar(value=default_time)
        entry = tk.Entry(
            wrap,
            textvariable=time_var,
            font=FONTS["mono"],
            bg=p.surface,
            fg=p.ink,
            insertbackground=p.ink,
            relief="flat",
            highlightthickness=1,
            highlightbackground=p.border_strong,
            highlightcolor=p.accent,
            bd=5,
        )
        entry.pack(fill="x", pady=(0, 12))

        tk.Label(
            wrap,
            text="说明：软件将在到点前 3 分钟自动静默检活 SEP 会话；到点后温和执行单次报名（不连刷，若遇验证码会立刻弹窗交由你手动完成）。期间请保持电脑不休眠且工具箱开启。",
            font=FONTS["caption"],
            fg=p.ink_muted,
            bg=p.bg,
            wraplength=450,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 16))

        btn_bar = tk.Frame(wrap, bg=p.bg)
        btn_bar.pack(fill="x")

        def _confirm() -> None:
            dt = parse_trigger_datetime(time_var.get())
            if dt is None:
                messagebox.showerror(
                    "时间格式错误", "请使用 YYYY-MM-DD HH:MM:SS 或 YYYY-MM-DD HH:MM 格式。", parent=win
                )
                return
            if dt <= datetime.now():
                messagebox.showwarning(
                    "时间已过", "设定的触发时间早于当前时间；若已开放预约请直接点击「立即预约」。", parent=win
                )
                return

            trigger_str = dt.strftime("%Y-%m-%d %H:%M:%S")
            new_sched = ScheduledReservation(
                uid=item.uid,
                lecture_id=item.lecture_id,
                category=item.category,
                topic=item.topic,
                title=item.title,
                lecture_time=item.lecture_time,
                location=item.location,
                list_url=item.list_url,
                detail_url=item.detail_url,
                page_num=item.page_num,
                trigger_at=trigger_str,
                state="waiting",
                note="等待提前检活与到点执行",
            )
            self._snapshot.scheduled = [
                s for s in self._snapshot.scheduled if s.uid != item.uid
            ]
            self._snapshot.scheduled.append(new_sched)
            self._store.save(self._snapshot)
            self._render_schedule_rows()
            self.ctx.log_local(
                f"已添加到点预约计划：《{item.title}》（目标时间 {trigger_str}）。",
                "success",
            )
            win.destroy()

        FlatButton(btn_bar, p, text="加入定时预约队列", command=_confirm, variant="primary").pack(
            side="left", padx=(0, 10)
        )
        FlatButton(btn_bar, p, text="取消", command=win.destroy, variant="ghost").pack(side="left")

    def _remove_scheduled(self, uid: str) -> None:
        self._snapshot.scheduled = [s for s in self._snapshot.scheduled if s.uid != uid]
        self._store.save(self._snapshot)
        self._render_schedule_rows()
        self.ctx.log_local("已取消该场讲座的到点预约计划。", "info")

    def _render_schedule_rows(self) -> None:
        for row, _left, _t, _d, _pill, _btn in self._sched_rows.values():
            row.destroy()
        self._sched_rows.clear()

        if not self._snapshot.scheduled:
            self._sched_empty.pack(fill="x")
            return

        self._sched_empty.pack_forget()
        p = self.ctx.palette
        now = datetime.now()

        for sched in self._snapshot.scheduled:
            row = tk.Frame(
                self._sched_body,
                bg=p.surface,
                highlightthickness=1,
                highlightbackground=p.border,
            )
            row.pack(fill="x", pady=(0, 8))

            left = tk.Frame(row, bg=p.surface)
            left.pack(side="left", fill="x", expand=True, padx=12, pady=9)

            title_lbl = tk.Label(
                left,
                text=f"{sched.title}  （讲座时间：{sched.lecture_time}）",
                font=FONTS["body_bold"],
                fg=p.ink,
                bg=p.surface,
                anchor="w",
            )
            title_lbl.pack(fill="x")

            detail_lbl = tk.Label(
                left,
                text=self._sched_detail_text(sched, now),
                font=FONTS["small"],
                fg=p.ink_secondary,
                bg=p.surface,
                anchor="w",
            )
            detail_lbl.pack(fill="x", pady=(2, 0))

            rm_btn = FlatButton(
                row,
                p,
                text="移除",
                command=lambda u=sched.uid: self._remove_scheduled(u),
                variant="ghost",
                padx=8,
                pady=4,
                font=FONTS["small"],
            )
            rm_btn.pack(side="right", padx=(6, 10))

            pill_text, pill_tone = self._sched_pill_state(sched.state)
            pill = StatusPill(row, p, text=pill_text, tone=pill_tone)
            pill.pack(side="right", padx=(8, 0))

            self._sched_rows[sched.uid] = (row, left, title_lbl, detail_lbl, pill, rm_btn)

    @staticmethod
    def _sched_pill_state(state: str) -> tuple[str, str]:
        mapping = {
            "waiting": ("等待中", "neutral"),
            "prechecked": ("已检活", "success"),
            "running": ("预约中", "warn"),
            "done": ("已完成", "success"),
            "needs_manual": ("需手动", "warn"),
            "failed": ("未成功", "danger"),
        }
        return mapping.get(state, ("等待中", "neutral"))

    @staticmethod
    def _sched_detail_text(sched: ScheduledReservation, now: datetime) -> str:
        dt = parse_trigger_datetime(sched.trigger_at)
        if sched.state in ("waiting", "prechecked") and dt is not None:
            cd = _format_countdown((dt - now).total_seconds())
            return f"开放触发：{sched.trigger_at}（{cd}）  ·  {sched.note}"
        return f"开放触发：{sched.trigger_at}  ·  {sched.note or sched.state}"

    def _scheduler_tick(self) -> None:
        self._tick_job = None
        if not self.winfo_exists():
            return

        now = datetime.now()
        busy = self.ctx.runner.is_running

        for sched in list(self._snapshot.scheduled):
            # 实时刷新倒计时文字
            if sched.uid in self._sched_rows:
                _row, _left, _t, detail_lbl, pill, _btn = self._sched_rows[sched.uid]
                detail_lbl.configure(text=self._sched_detail_text(sched, now))
                pt, p_tone = self._sched_pill_state(sched.state)
                pill.set_state(pt, p_tone)

            if busy or self._in_flight_sched_uid:
                continue

            dt = parse_trigger_datetime(sched.trigger_at)
            if dt is None:
                continue
            remain = (dt - now).total_seconds()

            # 1. 提前 3 分钟（180s ~ 15s）静默检活 SEP + jwxk 会话
            if sched.state == "waiting" and 15 < remain <= 180:
                self._trigger_precheck(sched)
                break

            # 2. 到点触发（到达时间点后 0 ~ 120 秒内，温和执行单次报名）
            if sched.state in ("waiting", "prechecked") and -120 <= remain <= 1:
                self._trigger_scheduled_reservation(sched)
                break

            # 3. 超过触发窗口太久（例如电脑休眠错过了）则标明原因，不再瞎点
            if sched.state in ("waiting", "prechecked") and remain < -120:
                sched.state = "failed"
                sched.note = "已错过预定触发时间（可能期间电脑休眠或工具未打开）"
                self._store.save(self._snapshot)

        self._tick_job = self.after(1000, self._scheduler_tick)

    def _trigger_precheck(self, sched: ScheduledReservation) -> None:
        self._in_flight_sched_uid = sched.uid
        sched.note = "正在提前静默检活 SEP 会话..."

        def _job(handle: TaskHandle) -> tuple[bool, str]:
            with self.ctx.create_session(handle) as session:
                driver = LectureDriver(session=session, handle=handle, headless_first=True)
                return driver.precheck_session_silent()

        def _done(ok: bool, result: object, _err: str | None) -> None:
            self._in_flight_sched_uid = ""
            if ok and isinstance(result, tuple) and len(result) == 2:
                alive, msg = bool(result[0]), str(result[1])
                if alive:
                    sched.state = "prechecked"
                    sched.note = "已检活通过，等待到点单次预约"
                    self.ctx.log_local(f"前置检活通过：《{sched.title}》将在 {sched.trigger_at} 自动单次预约。", "success")
                else:
                    sched.state = "prechecked"
                    sched.note = "登录态已过期！请尽快点右上角「Edge 登录」续期"
                    self.ctx.log_local(f"前置检活告警（{sched.title}）：{msg}", "warn")
                    messagebox.showwarning(
                        "定时预约前置提醒",
                        f"距离《{sched.title}》开放预约不到 3 分钟，但检测到 SEP 登录态已过期！\n\n请立即点击右上角「Edge 登录」完成登录。",
                    )
            else:
                sched.state = "prechecked"
                sched.note = "前置检活异常，到点仍将尝试弹出窗口"
            self._store.save(self._snapshot)
            self._render_schedule_rows()

        if not self.ctx.run_task(f"定时预约前置检活 · {sched.title[:14]}", _job, on_done=_done):
            self._in_flight_sched_uid = ""

    def _trigger_scheduled_reservation(self, sched: ScheduledReservation) -> None:
        self._in_flight_sched_uid = sched.uid
        sched.state = "running"
        sched.note = "已到达开放时间，正在执行单次预约..."
        self._store.save(self._snapshot)
        self._render_schedule_rows()

        def _job(handle: TaskHandle) -> ReservationResult:
            with self.ctx.create_session(handle) as session:
                driver = LectureDriver(session=session, handle=handle, headless_first=False)
                return driver.reserve_lecture_once(
                    lecture_id=sched.lecture_id,
                    title=sched.title,
                    list_url=sched.list_url,
                    hint_page=sched.page_num,
                )

        def _done(ok: bool, result: object, err: str | None) -> None:
            self._in_flight_sched_uid = ""
            if ok and isinstance(result, ReservationResult):
                if result.status == "done":
                    sched.state = "done"
                    sched.note = result.message
                    self.ctx.log_local(f"到点预约完成：《{sched.title}》— {result.message}", "success")
                elif result.status == "needs_manual":
                    sched.state = "needs_manual"
                    sched.note = result.message
                    self.ctx.log_local(f"到点预约转人工：《{sched.title}》— {result.message}", "warn")
                else:
                    sched.state = "failed"
                    sched.note = result.message
                    self.ctx.log_local(f"到点预约未成功：《{sched.title}》— {result.message}", "warn")
            else:
                sched.state = "failed"
                sched.note = err or "执行出错"
            self._store.save(self._snapshot)
            self._render_schedule_rows()

        if not self.ctx.run_task(f"到点单次预约 · {sched.title[:14]}", _job, on_done=_done):
            self._in_flight_sched_uid = ""

    def _on_destroy(self, _event: tk.Event) -> None:
        if self._tick_job is not None:
            try:
                self.after_cancel(self._tick_job)
            except Exception:
                pass
            self._tick_job = None

    def on_task_busy_changed(self, busy: bool) -> None:
        for btn in self._busy_buttons:
            btn.set_enabled(not busy)
        self._sync_selection_buttons()

    # ------------------------------------------------------------------
    # 护眼主题实时适配
    # ------------------------------------------------------------------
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
        for entry in self._entries:
            entry.configure(
                bg=palette.surface_subtle,
                fg=palette.ink,
                insertbackground=palette.ink,
                highlightbackground=palette.border_strong,
                highlightcolor=palette.accent,
            )
        for cb in self._checkbuttons:
            cb.configure(
                bg=palette.surface,
                fg=palette.ink,
                activebackground=palette.surface,
                activeforeground=palette.ink,
                selectcolor=palette.surface_subtle,
            )

        self._tree_wrap.configure(
            bg=palette.surface,
            highlightbackground=palette.border,
            highlightcolor=palette.border,
        )

        # 主题化 Treeview 表格与 Combobox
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
        style.configure(
            "Lecture.Treeview",
            background=palette.surface,
            fieldbackground=palette.surface,
            foreground=palette.ink,
            bordercolor=palette.border,
            rowheight=28,
            font=FONTS["small"],
        )
        style.configure(
            "Lecture.Treeview.Heading",
            background=palette.surface_subtle,
            foreground=palette.ink,
            bordercolor=palette.border,
            relief="flat",
            font=FONTS["body_bold"],
            padding=(6, 6),
        )
        style.map(
            "Lecture.Treeview",
            background=[("selected", palette.surface_active)],
            foreground=[("selected", palette.ink)],
        )
        style.map(
            "Lecture.Treeview.Heading",
            background=[("active", palette.surface_active)],
        )

        self._tree.tag_configure("open", background=palette.success_bg, foreground=palette.success)
        self._tree.tag_configure("open_new", background=palette.success_bg, foreground=palette.success, font=FONTS["body_bold"])
        self._tree.tag_configure("upcoming", background=palette.warn_bg, foreground=palette.warn)
        self._tree.tag_configure("upcoming_new", background=palette.warn_bg, foreground=palette.warn, font=FONTS["body_bold"])
        self._tree.tag_configure("exempt", background=palette.surface, foreground=palette.ink)
        self._tree.tag_configure("exempt_new", background=palette.surface, foreground=palette.accent, font=FONTS["body_bold"])
        self._tree.tag_configure("closed", background=palette.surface, foreground=palette.ink_muted)
        self._tree.tag_configure("unknown", background=palette.surface, foreground=palette.ink_secondary)

        for row, left, title_lbl, detail_lbl, pill, rm_btn in self._sched_rows.values():
            row.configure(
                bg=palette.surface,
                highlightbackground=palette.border,
                highlightcolor=palette.border,
            )
            left.configure(bg=palette.surface)
            title_lbl.configure(fg=palette.ink, bg=palette.surface)
            detail_lbl.configure(fg=palette.ink_secondary, bg=palette.surface)
            pill.apply_theme(palette)
            rm_btn.apply_theme(palette)


class LectureAssistantTool(BaseTool):
    tool_id = "lecture_assistant"
    name = "讲座助手"
    category = "sep_tools"
    summary = "按专题与关键词筛选科学前沿/人文讲座，支持单次预约、到点自动预约与日历导出"
    badge_text = "实用"

    def create_panel(self, parent: tk.Misc, ctx: ToolContext) -> ToolPanel:
        return LectureAssistantPanel(parent, ctx)
