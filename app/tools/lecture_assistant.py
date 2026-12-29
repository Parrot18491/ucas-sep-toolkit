"""讲座助手：极简全高讲座列表、专题/关键词筛选、课表软冲突隐藏与行内到点自动预约。"""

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
from ..core.schedule import ScheduleStore, TermSchedule, detect_lecture_conflicts
from ..theme import FONTS, ThemePalette
from ..ui.widgets import FlatButton
from .base import BaseTool, ToolContext, ToolPanel

# 宽裕列宽，避免高分屏表头被截断；讲座名称列自动拉伸填充多余宽度
_TREE_COLUMNS: tuple[tuple[str, str, int, str, bool], ...] = (
    ("topic", "讲座专题", 185, "w", False),
    ("title", "讲座名称", 260, "w", True),
    ("hours", "学时", 54, "center", False),
    ("location", "讲座地点", 185, "w", False),
    ("lecture_time", "讲座时间", 154, "center", False),
    ("audience", "面向对象", 90, "center", False),
    ("speaker", "主讲人", 84, "center", False),
    ("department", "部门", 145, "w", False),
    ("status", "状态", 185, "center", False),
)


def _format_short_countdown(delta_seconds: float) -> str:
    sec = max(0, int(delta_seconds))
    days, rem = divmod(sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    if days > 0:
        return f"{days}天{hours:02d}:{mins:02d}"
    return f"{hours:02d}:{mins:02d}:{secs:02d}"


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "_", (name or "").strip())
    return cleaned[:48] or "lecture"


def _extract_valid_count(stat_text: str) -> str:
    m = re.search(r"有效\s*(\d+)\s*次", stat_text or "")
    return m.group(1) if m else ""


class LectureAssistantPanel(ToolPanel):
    """聚焦讲座列表的极简护眼界面：顶部两行筛选条 + 全高 9 列表格 + 底部单行操作栏。"""

    def __init__(self, parent: tk.Misc, ctx: ToolContext):
        super().__init__(parent, ctx)
        p = ctx.palette
        saved = ctx.settings.get_tool_config("lecture_assistant")

        self._store = LectureStateStore()
        self._schedule_store = ScheduleStore()
        self._snapshot: LectureStateSnapshot = self._store.load()
        self._schedule: TermSchedule = self._schedule_store.load()

        self._item_by_iid: dict[str, LectureItem] = {}
        self._iid_by_uid: dict[str, str] = {}
        self._conflicts_by_uid: dict[str, list[str]] = {}
        self._sort_col: str = ""
        self._sort_reverse: bool = False
        self._tick_job: str | None = None
        self._in_flight_sched_uid: str = ""

        self._buttons: list[FlatButton] = []
        self._busy_buttons: list[FlatButton] = []
        self._surface_frames: list[tk.Frame] = []
        self._bg_frames: list[tk.Frame] = []
        self._labels_secondary: list[tk.Label] = []
        self._labels_muted: list[tk.Label] = []
        self._entries: list[tk.Entry] = []
        self._checkbuttons: list[tk.Checkbutton] = []

        # --------------------------------------------------------------
        # 顶部紧凑两行工具条（无标题、无赘述说明）
        # --------------------------------------------------------------
        self._toolbar = tk.Frame(
            self,
            bg=p.surface,
            highlightthickness=1,
            highlightbackground=p.border,
        )
        self._toolbar.pack(fill="x", pady=(0, 10))

        bar_inner = tk.Frame(self._toolbar, bg=p.surface)
        bar_inner.pack(fill="x", padx=12, pady=10)
        self._surface_frames.append(bar_inner)

        # Row 1: 核心按钮 + 分类下拉 + 右侧极简数字统计
        row1 = tk.Frame(bar_inner, bg=p.surface)
        row1.pack(fill="x", pady=(0, 8))
        self._surface_frames.append(row1)

        self._refresh_btn = FlatButton(
            row1,
            p,
            text="刷新讲座",
            command=lambda: self._refresh_lectures(incremental=True),
            variant="primary",
            padx=12,
            pady=5,
            font=FONTS["small"],
        )
        self._refresh_btn.pack(side="left", padx=(0, 6))
        self._buttons.append(self._refresh_btn)
        self._busy_buttons.append(self._refresh_btn)

        self._full_refresh_btn = FlatButton(
            row1,
            p,
            text="全量",
            command=lambda: self._refresh_lectures(incremental=False),
            variant="ghost",
            padx=8,
            pady=5,
            font=FONTS["small"],
        )
        self._full_refresh_btn.pack(side="left", padx=(0, 6))
        self._buttons.append(self._full_refresh_btn)
        self._busy_buttons.append(self._full_refresh_btn)

        self._sync_sched_btn = FlatButton(
            row1,
            p,
            text="同步课表",
            command=self._sync_schedule,
            variant="secondary",
            padx=10,
            pady=5,
            font=FONTS["small"],
        )
        self._sync_sched_btn.pack(side="left", padx=(0, 12))
        self._buttons.append(self._sync_sched_btn)
        self._busy_buttons.append(self._sync_sched_btn)

        raw_cat = str(saved.get("category") or "全部")
        if "前沿" in raw_cat:
            init_cat = "科学前沿"
        elif "人文" in raw_cat:
            init_cat = "人文讲座"
        else:
            init_cat = "全部"
        self._cat_var = tk.StringVar(value=init_cat)
        self._add_combo(
            row1,
            "类别",
            self._cat_var,
            ["全部", "科学前沿", "人文讲座"],
            width=9,
            on_change=self._on_category_changed,
        )

        self._topic_var = tk.StringVar(value="全部专题")
        self._topic_combo = self._add_combo(
            row1,
            "专题",
            self._topic_var,
            ["全部专题"],
            width=22,
            on_change=self._apply_filter_and_save,
        )

        self._campus_var = tk.StringVar(value=str(saved.get("campus") or "全部校区"))
        self._add_combo(
            row1,
            "校区",
            self._campus_var,
            list(CAMPUS_CHOICES),
            width=8,
            on_change=self._apply_filter_and_save,
        )

        self._audience_var = tk.StringVar(value=str(saved.get("audience") or "全部"))
        self._add_combo(
            row1,
            "对象",
            self._audience_var,
            list(AUDIENCE_CHOICES),
            width=9,
            on_change=self._apply_filter_and_save,
        )

        self._pages_var = tk.StringVar(value=str(saved.get("pages_per_category") or "3"))
        self._add_combo(
            row1,
            "页数",
            self._pages_var,
            ["2", "3", "5"],
            width=3,
            on_change=self._save_filter_prefs,
        )

        self._meta_label = tk.Label(
            row1,
            text="",
            font=FONTS["caption"],
            fg=p.ink_muted,
            bg=p.surface,
            anchor="e",
        )
        self._meta_label.pack(side="right", fill="x", expand=True)
        self._labels_muted.append(self._meta_label)

        # Row 2: 关键词筛选 + 软规则复选开关
        row2 = tk.Frame(bar_inner, bg=p.surface)
        row2.pack(fill="x")
        self._surface_frames.append(row2)

        kw_lbl = tk.Label(row2, text="筛选词", font=FONTS["small"], fg=p.ink_secondary, bg=p.surface)
        kw_lbl.pack(side="left", padx=(0, 5))
        self._labels_secondary.append(kw_lbl)

        self._kw_var = tk.StringVar(value=str(saved.get("keywords") or ""))
        self._kw_entry = tk.Entry(
            row2,
            textvariable=self._kw_var,
            font=FONTS["small"],
            relief="flat",
            highlightthickness=1,
            bd=3,
            width=22,
        )
        self._kw_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self._kw_entry.bind("<KeyRelease>", lambda _e: self._apply_filter_and_save())
        self._entries.append(self._kw_entry)

        exc_lbl = tk.Label(row2, text="排除词", font=FONTS["small"], fg=p.ink_secondary, bg=p.surface)
        exc_lbl.pack(side="left", padx=(0, 5))
        self._labels_secondary.append(exc_lbl)

        self._exc_var = tk.StringVar(value=str(saved.get("exclude_keywords") or ""))
        self._exc_entry = tk.Entry(
            row2,
            textvariable=self._exc_var,
            font=FONTS["small"],
            relief="flat",
            highlightthickness=1,
            bd=3,
            width=14,
        )
        self._exc_entry.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self._exc_entry.bind("<KeyRelease>", lambda _e: self._apply_filter_and_save())
        self._entries.append(self._exc_entry)

        self._hide_closed_var = tk.BooleanVar(value=bool(saved.get("hide_closed", True)))
        self._add_checkbox(row2, "隐藏已结束", self._hide_closed_var)

        self._hide_conflict_var = tk.BooleanVar(value=bool(saved.get("hide_conflicts", False)))
        self._add_checkbox(row2, "隐藏冲突讲座", self._hide_conflict_var)

        self._only_res_var = tk.BooleanVar(value=bool(saved.get("only_reservable", False)))
        self._add_checkbox(row2, "仅可约/待开放", self._only_res_var)

        self._only_sched_var = tk.BooleanVar(value=False)
        self._sched_cb = self._add_checkbox(row2, "仅已定时", self._only_sched_var, save=False)

        # --------------------------------------------------------------
        # 核心主体：大幅放大的全高 9 列讲座表格（整合定时预约状态与冲突软提示）
        # --------------------------------------------------------------
        self._tree_wrap = tk.Frame(
            self,
            bg=p.surface,
            highlightthickness=1,
            highlightbackground=p.border,
        )
        self._tree_wrap.pack(fill="both", expand=True, pady=(0, 10))

        col_ids = [c[0] for c in _TREE_COLUMNS]
        self._tree = ttk.Treeview(
            self._tree_wrap,
            columns=col_ids,
            show="headings",
            selectmode="browse",
            style="Lecture.Treeview",
        )
        for col_id, col_text, col_width, col_anchor, col_stretch in _TREE_COLUMNS:
            self._tree.heading(
                col_id,
                text=col_text,
                anchor="w" if col_anchor == "w" else "center",
                command=lambda cid=col_id: self._sort_by(cid),
            )
            self._tree.column(
                col_id,
                width=col_width,
                minwidth=min(col_width, 50),
                anchor=col_anchor,
                stretch=col_stretch,
            )

        v_scroll = ttk.Scrollbar(self._tree_wrap, orient="vertical", command=self._tree.yview)
        h_scroll = ttk.Scrollbar(self._tree_wrap, orient="horizontal", command=self._tree.xview)
        self._tree.configure(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)

        self._tree.grid(row=0, column=0, sticky="nsew")
        v_scroll.grid(row=0, column=1, sticky="ns")
        h_scroll.grid(row=1, column=0, sticky="ew")
        self._tree_wrap.grid_rowconfigure(0, weight=1)
        self._tree_wrap.grid_columnconfigure(0, weight=1)

        self._tree.bind("<<TreeviewSelect>>", lambda _e: self._sync_selection_buttons())
        self._tree.bind("<Double-1>", lambda _e: self._view_selected_detail())

        # --------------------------------------------------------------
        # 底部单行操作栏
        # --------------------------------------------------------------
        bottom_bar = tk.Frame(self, bg=p.bg)
        bottom_bar.pack(fill="x")
        self._bg_frames.append(bottom_bar)

        self._detail_btn = FlatButton(
            bottom_bar,
            p,
            text="查看详情",
            command=self._view_selected_detail,
            variant="secondary",
            padx=12,
            pady=5,
            font=FONTS["small"],
        )
        self._detail_btn.pack(side="left", padx=(0, 8))
        self._buttons.append(self._detail_btn)
        self._busy_buttons.append(self._detail_btn)

        self._reserve_now_btn = FlatButton(
            bottom_bar,
            p,
            text="立即预约",
            command=self._reserve_selected_now,
            variant="primary",
            padx=12,
            pady=5,
            font=FONTS["small"],
        )
        self._reserve_now_btn.pack(side="left", padx=(0, 8))
        self._buttons.append(self._reserve_now_btn)
        self._busy_buttons.append(self._reserve_now_btn)

        self._schedule_btn = FlatButton(
            bottom_bar,
            p,
            text="到点预约",
            command=self._toggle_schedule_selected,
            variant="secondary",
            padx=12,
            pady=5,
            font=FONTS["small"],
        )
        self._schedule_btn.pack(side="left", padx=(0, 8))
        self._buttons.append(self._schedule_btn)

        self._ics_btn = FlatButton(
            bottom_bar,
            p,
            text="导出日历",
            command=self._export_selected_ics,
            variant="ghost",
            padx=10,
            pady=5,
            font=FONTS["small"],
        )
        self._ics_btn.pack(side="left")
        self._buttons.append(self._ics_btn)

        self._summary_label = tk.Label(
            bottom_bar,
            text="",
            font=FONTS["small"],
            fg=p.ink_muted,
            bg=p.bg,
            anchor="e",
        )
        self._summary_label.pack(side="right", fill="x", expand=True)
        self._labels_muted.append(self._summary_label)

        self.apply_theme(p)
        self._update_meta_strip()
        self._rebuild_topic_options()
        self._recompute_conflicts()
        self._render_table()

        self.bind("<Destroy>", self._on_destroy)
        self._tick_job = self.after(1000, self._scheduler_tick)

    def _add_combo(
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
        lbl.pack(side="left", padx=(0, 4))
        self._labels_secondary.append(lbl)

        combo = ttk.Combobox(
            parent,
            textvariable=var,
            values=values,
            width=width,
            state="readonly",
            font=FONTS["small"],
        )
        combo.pack(side="left", padx=(0, 10))
        combo.bind("<<ComboboxSelected>>", lambda _e: on_change())
        return combo

    def _add_checkbox(
        self,
        parent: tk.Frame,
        text: str,
        var: tk.BooleanVar,
        save: bool = True,
    ) -> tk.Checkbutton:
        cb = tk.Checkbutton(
            parent,
            text=text,
            variable=var,
            command=self._apply_filter_and_save if save else self._render_table,
            font=FONTS["small"],
            cursor="hand2",
        )
        cb.pack(side="left", padx=(0, 10))
        self._checkbuttons.append(cb)
        return cb

    # ------------------------------------------------------------------
    # 状态映射、课表冲突（软规则）与表格渲染
    # ------------------------------------------------------------------
    def _scheduled_map(self) -> dict[str, ScheduledReservation]:
        return {s.uid: s for s in self._snapshot.scheduled}

    def _category_key(self) -> str:
        val = self._cat_var.get()
        if "前沿" in val:
            return "frontier"
        if "人文" in val:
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
                "hide_conflicts": bool(self._hide_conflict_var.get()),
                "only_reservable": bool(self._only_res_var.get()),
            },
        )

    def _on_category_changed(self) -> None:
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

    def _recompute_conflicts(self) -> None:
        self._conflicts_by_uid.clear()
        if not self._schedule.slots:
            return
        for item in self._snapshot.lectures:
            hits = detect_lecture_conflicts(item.lecture_time, self._schedule)
            if hits:
                self._conflicts_by_uid[item.uid] = hits

    def _update_meta_strip(self) -> None:
        parts: list[str] = []
        f_cnt = _extract_valid_count(self._snapshot.frontier_stat)
        h_cnt = _extract_valid_count(self._snapshot.humanities_stat)
        if f_cnt:
            parts.append(f"前沿 {f_cnt}次")
        if h_cnt:
            parts.append(f"人文 {h_cnt}次")
        if self._schedule.course_count > 0:
            parts.append(f"课表 {self._schedule.course_count}门")
        else:
            parts.append("未同步课表")
        self._meta_label.configure(text=" · ".join(parts))

        sched_cnt = len(self._snapshot.scheduled)
        self._sched_cb.configure(text=f"仅已定时 ({sched_cnt})" if sched_cnt else "仅已定时")

    def _status_cell_text(
        self,
        item: LectureItem,
        sched: ScheduledReservation | None,
        conflicts: list[str],
        now: datetime,
    ) -> str:
        if sched is not None:
            dt = parse_trigger_datetime(sched.trigger_at)
            if sched.state in ("waiting", "prechecked") and dt is not None:
                prefix = "已检活" if sched.state == "prechecked" else "定时"
                base = f"{prefix} {_format_short_countdown((dt - now).total_seconds())}"
            elif sched.state == "running":
                base = "预约中..."
            elif sched.state == "done":
                base = "已预约"
            elif sched.state == "needs_manual":
                base = "需手动确认"
            else:
                base = "定时未成功"
        else:
            base = item.status_text

        if conflicts:
            return f"{base} · 冲突"
        return base

    def _row_tag(
        self,
        item: LectureItem,
        sched: ScheduledReservation | None,
        conflicts: list[str],
    ) -> str:
        if sched is not None:
            if sched.state == "done":
                return "open"
            if sched.state in ("waiting", "prechecked", "running"):
                return "scheduled"
            return "conflict"
        if conflicts:
            return "conflict"
        if item.is_new and item.status_kind in ("open", "upcoming", "exempt"):
            return f"{item.status_kind}_new"
        return item.status_kind

    def _sort_by(self, col_id: str) -> None:
        if self._sort_col == col_id:
            self._sort_reverse = not self._sort_reverse
        else:
            self._sort_col = col_id
            self._sort_reverse = False
        self._render_table()

    def _render_table(self) -> None:
        prev_selected = self._selected_item()
        prev_uid = prev_selected.uid if prev_selected else ""

        flt = self._build_filter()
        items = filter_lectures(self._snapshot.lectures, flt)
        sched_map = self._scheduled_map()

        if self._only_sched_var.get():
            items = [x for x in items if x.uid in sched_map]

        hide_conflicts = bool(self._hide_conflict_var.get())
        hidden_conflict_count = 0
        if hide_conflicts:
            kept: list[LectureItem] = []
            for x in items:
                if x.uid in self._conflicts_by_uid:
                    hidden_conflict_count += 1
                else:
                    kept.append(x)
            items = kept

        if self._sort_col:
            key_attr = "status_text" if self._sort_col == "status" else self._sort_col
            items = sorted(
                items,
                key=lambda x: str(getattr(x, key_attr, "") or ""),
                reverse=self._sort_reverse,
            )

        self._item_by_iid.clear()
        self._iid_by_uid.clear()
        for child in self._tree.get_children():
            self._tree.delete(child)

        now = datetime.now()
        restore_iid = ""
        for idx, item in enumerate(items):
            iid = f"lec_{idx}_{item.uid}"
            self._item_by_iid[iid] = item
            self._iid_by_uid[item.uid] = iid
            if item.uid == prev_uid:
                restore_iid = iid

            sched = sched_map.get(item.uid)
            conflicts = self._conflicts_by_uid.get(item.uid) or []
            title_display = f"★ {item.title}" if item.is_new else item.title
            status_display = self._status_cell_text(item, sched, conflicts, now)
            tag = self._row_tag(item, sched, conflicts)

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
                    status_display,
                ),
                tags=(tag,),
            )

        if restore_iid:
            self._tree.selection_set(restore_iid)

        self._update_meta_strip()
        self._update_bottom_summary(len(items), hidden_conflict_count)
        self._sync_selection_buttons()

    def _update_bottom_summary(self, shown_count: int, hidden_conflict_count: int) -> None:
        item = self._selected_item()
        if item is not None:
            conflicts = self._conflicts_by_uid.get(item.uid) or []
            sched = self._scheduled_map().get(item.uid)
            hints: list[str] = []
            if conflicts:
                hints.append(f"与课表冲突：{' / '.join(conflicts[:2])}")
            if sched is not None:
                hints.append(f"定时 {sched.trigger_at}（{sched.note}）")
            if hints:
                self._summary_label.configure(text="  |  ".join(hints))
                return

        total = len(self._snapshot.lectures)
        if total == 0:
            self._summary_label.configure(text="点击「刷新讲座」获取列表")
            return
        parts = [f"显示 {shown_count} / {total}"]
        if hidden_conflict_count > 0:
            parts.append(f"已隐藏冲突 {hidden_conflict_count}")
        elif self._conflicts_by_uid:
            parts.append(f"冲突 {len(self._conflicts_by_uid)}")
        if self._snapshot.scheduled:
            parts.append(f"已定时 {len(self._snapshot.scheduled)}")
        self._summary_label.configure(text=" · ".join(parts))

    def _selected_item(self) -> LectureItem | None:
        sel = self._tree.selection()
        if not sel:
            return None
        return self._item_by_iid.get(sel[0])

    def _sync_selection_buttons(self) -> None:
        busy = self.ctx.runner.is_running
        item = self._selected_item()
        has_sel = item is not None
        sched = self._scheduled_map().get(item.uid) if item else None

        self._detail_btn.set_enabled(has_sel and not busy and bool(item and item.detail_url))
        # 软规则：即使存在课表冲突，也不禁止预约！
        self._reserve_now_btn.set_enabled(
            has_sel and not busy and bool(item and item.status_kind == "open")
        )
        if sched is not None:
            self._schedule_btn.set_text("取消定时")
            self._schedule_btn.set_enabled(True)
        else:
            self._schedule_btn.set_text("到点预约")
            self._schedule_btn.set_enabled(
                has_sel and bool(item and item.status_kind in ("upcoming", "open", "unknown"))
            )
        self._ics_btn.set_enabled(has_sel)
        self._update_bottom_summary(len(self._item_by_iid), 0)

    # ------------------------------------------------------------------
    # 核心任务：刷新讲座、同步课表、查看详情、立即预约、导出日历
    # ------------------------------------------------------------------
    def _refresh_lectures(self, incremental: bool = True) -> None:
        self._save_filter_prefs()
        try:
            pages = int(self._pages_var.get() or "3")
        except ValueError:
            pages = 3
        cat = self._category_key()
        inc_frontier = cat in ("all", "frontier")
        inc_humanities = cat in ("all", "humanities")
        refreshed_cats: set[str] = set()
        if inc_frontier:
            refreshed_cats.add("frontier")
        if inc_humanities:
            refreshed_cats.add("humanities")

        known_by_cat: dict[str, set[str]] = {"frontier": set(), "humanities": set()}
        for x in self._snapshot.lectures:
            known_by_cat.setdefault(x.category, set()).add(x.uid)

        # 全量刷新或距离上次拉取听讲统计超过 6 小时才顺带刷新听讲统计
        need_stats = (not incremental) or self._store.stats_need_refresh(self._snapshot)
        mode_label = "增量刷新讲座" if incremental else "全量刷新讲座"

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
                    incremental=incremental,
                    known_uids_by_cat=known_by_cat,
                    fetch_stats=need_stats,
                )

        def _done(ok: bool, result: object, _err: str | None) -> None:
            if not ok or not isinstance(result, LectureFetchBundle):
                return
            snapshot, new_count = self._store.merge_fresh_lectures(
                result.lectures,
                frontier_stat=result.frontier_stat,
                humanities_stat=result.humanities_stat,
                incremental=incremental,
                refreshed_categories=refreshed_cats,
                stats_refreshed=result.stats_refreshed,
            )
            self._snapshot = snapshot
            self._recompute_conflicts()
            self._rebuild_topic_options()
            self._render_table()
            via = "快通道" if result.used_fast_path else "Edge"
            msg = (
                f"{mode_label}完成（{via} {result.elapsed_seconds:.1f}s，"
                f"拉取 {result.pages_fetched} 页，当前缓存 {len(snapshot.lectures)} 场）"
            )
            if new_count > 0:
                msg += f"，新增 {new_count} 场"
            self.ctx.log_local(msg, "success")

        self.ctx.run_task(mode_label, _job, on_done=_done)

    def _sync_schedule(self) -> None:
        def _job(handle: TaskHandle) -> TermSchedule:
            with self.ctx.create_session(handle) as session:
                driver = LectureDriver(
                    session=session,
                    handle=handle,
                    headless_first=self.ctx.headless_default,
                )
                return driver.fetch_current_term_schedule(
                    existing_term_start_date=self._schedule.term_start_date
                )

        def _done(ok: bool, result: object, _err: str | None) -> None:
            if not ok or not isinstance(result, TermSchedule):
                return
            self._schedule = result
            self._schedule_store.save(result)
            self._recompute_conflicts()
            self._render_table()
            self.ctx.log_local(
                f"课表已同步：{result.term_name or '当前学期'}共 {result.course_count} 门课（{len(result.slots)} 个时段）。",
                "success",
            )

        self.ctx.run_task("同步本学期课表", _job, on_done=_done)

    def _view_selected_detail(self, force_refresh: bool = False) -> None:
        item = self._selected_item()
        if item is None or not item.detail_url:
            return
        if not force_refresh:
            cached = self._store.get_cached_detail(item.uid)
            if cached:
                self._open_detail_dialog(item, cached, from_cache=True)
                return
        if self.ctx.runner.is_running:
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
                self._store.save_cached_detail(item.uid, result)
                self._snapshot = self._store.load()
                self._open_detail_dialog(item, result, from_cache=False)

        self.ctx.run_task(f"讲座详情 · {item.title[:16]}", _job, on_done=_done)

    def _open_detail_dialog(
        self,
        item: LectureItem,
        detail: dict[str, str],
        from_cache: bool = False,
    ) -> None:
        p = self.ctx.palette
        win = tk.Toplevel(self)
        win.title(item.title)
        win.geometry("620x500")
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
            wraplength=560,
            justify="left",
        ).pack(fill="x", pady=(0, 4))

        meta = f"{item.topic}  ·  {item.status_text}"
        conflicts = self._conflicts_by_uid.get(item.uid) or []
        if conflicts:
            meta += f"  ·  可能与「{'、'.join(conflicts)}」冲突"
        tk.Label(
            wrap,
            text=meta,
            font=FONTS["small"],
            fg=p.warn if conflicts else p.ink_secondary,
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
            lines.append(f"【预约时间】\n{item.reserve_start} ~ {item.reserve_end}\n")

        text_box.insert("1.0", "\n".join(lines).strip() or "暂无详情。")
        text_box.configure(state="disabled")

        btn_bar = tk.Frame(wrap, bg=p.bg)
        btn_bar.pack(fill="x")
        FlatButton(
            btn_bar,
            p,
            text="在 Edge 打开",
            command=lambda: self._open_url_in_edge(item.title, item.detail_url),
            variant="secondary",
        ).pack(side="left", padx=(0, 8))
        if from_cache:
            FlatButton(
                btn_bar,
                p,
                text="重新拉取",
                command=lambda: (win.destroy(), self._view_selected_detail(force_refresh=True)),
                variant="ghost",
            ).pack(side="left")
        FlatButton(btn_bar, p, text="关闭", command=win.destroy, variant="ghost").pack(side="right")

    def _open_url_in_edge(self, title: str, url: str) -> None:
        def _job(handle: TaskHandle) -> None:
            with self.ctx.create_session(handle) as session:
                session.open_interactive_window(urls=[url], status_hint=f"查看《{title}》")

        self.ctx.run_task(f"打开详情 · {title[:14]}", _job)

    def _reserve_selected_now(self) -> None:
        item = self._selected_item()
        if item is None:
            return
        conflicts = self._conflicts_by_uid.get(item.uid) or []
        conflict_note = (
            f"\n注意：检测到可能与本学期课程「{'、'.join(conflicts)}」时间重叠（仍可正常预约）。\n"
            if conflicts
            else ""
        )
        confirmed = messagebox.askyesno(
            "确认预约",
            f"名称：{item.title}\n时间：{item.lecture_time}\n地点：{item.location}{conflict_note}\n确定执行预约？",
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

        self.ctx.run_task(f"预约 · {item.title[:16]}", _job, on_done=_done)

    def _export_selected_ics(self) -> None:
        item = self._selected_item()
        if item is None:
            return
        out_path = self.ctx.export_dir / f"讲座_{_safe_filename(item.title)}.ics"
        out_path.write_text(build_lecture_ics(item), encoding="utf-8")
        self.ctx.log_local(f"已导出日历：{out_path}", "success")
        if messagebox.askyesno("已导出", f"{out_path}\n\n是否打开所在文件夹？"):
            self.ctx.open_path_in_explorer(self.ctx.export_dir)

    # ------------------------------------------------------------------
    # 行内整合：到点预约 / 取消定时与后台滴答
    # ------------------------------------------------------------------
    def _toggle_schedule_selected(self) -> None:
        item = self._selected_item()
        if item is None:
            return
        if item.uid in self._scheduled_map():
            self._snapshot.scheduled = [s for s in self._snapshot.scheduled if s.uid != item.uid]
            self._store.save(self._snapshot)
            self._render_table()
            self.ctx.log_local(f"已取消定时预约：《{item.title}》", "info")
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
        win.title("到点自动预约")
        win.geometry("460x245")
        win.configure(bg=p.bg)
        win.transient(self.winfo_toplevel())
        win.grab_set()

        wrap = tk.Frame(win, bg=p.bg)
        wrap.pack(fill="both", expand=True, padx=20, pady=16)

        tk.Label(
            wrap,
            text=item.title,
            font=FONTS["h3"],
            fg=p.ink,
            bg=p.bg,
            anchor="w",
            wraplength=410,
            justify="left",
        ).pack(fill="x", pady=(0, 4))

        conflicts = self._conflicts_by_uid.get(item.uid) or []
        sub = f"{item.lecture_time}  ·  {item.location}"
        if conflicts:
            sub += f"\n提示：与「{'、'.join(conflicts)}」时间可能重叠"
        tk.Label(
            wrap,
            text=sub,
            font=FONTS["small"],
            fg=p.warn if conflicts else p.ink_secondary,
            bg=p.bg,
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(0, 12))

        tk.Label(
            wrap,
            text="触发时间（YYYY-MM-DD HH:MM:SS）",
            font=FONTS["small"],
            fg=p.ink_secondary,
            bg=p.bg,
            anchor="w",
        ).pack(fill="x", pady=(0, 4))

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
        entry.pack(fill="x", pady=(0, 14))

        btn_bar = tk.Frame(wrap, bg=p.bg)
        btn_bar.pack(fill="x")

        def _confirm() -> None:
            dt = parse_trigger_datetime(time_var.get())
            if dt is None:
                messagebox.showerror("格式错误", "请使用 YYYY-MM-DD HH:MM:SS 格式。", parent=win)
                return
            if dt <= datetime.now():
                messagebox.showwarning("时间已过", "触发时间需晚于当前时间。", parent=win)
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
                note="待触发",
            )
            self._snapshot.scheduled = [s for s in self._snapshot.scheduled if s.uid != item.uid]
            self._snapshot.scheduled.append(new_sched)
            self._store.save(self._snapshot)
            self._render_table()
            self.ctx.log_local(f"已设定到点预约：《{item.title}》({trigger_str})", "success")
            win.destroy()

        FlatButton(btn_bar, p, text="确定", command=_confirm, variant="primary").pack(
            side="left", padx=(0, 8)
        )
        FlatButton(btn_bar, p, text="取消", command=win.destroy, variant="ghost").pack(side="left")

    def _scheduler_tick(self) -> None:
        self._tick_job = None
        if not self.winfo_exists():
            return

        now = datetime.now()
        busy = self.ctx.runner.is_running
        changed = False

        for sched in list(self._snapshot.scheduled):
            iid = self._iid_by_uid.get(sched.uid)
            if iid and self._tree.exists(iid):
                item = self._item_by_iid.get(iid)
                if item is not None:
                    conflicts = self._conflicts_by_uid.get(item.uid) or []
                    self._tree.set(iid, "status", self._status_cell_text(item, sched, conflicts, now))

            if busy or self._in_flight_sched_uid:
                continue

            dt = parse_trigger_datetime(sched.trigger_at)
            if dt is None:
                continue
            remain = (dt - now).total_seconds()

            if sched.state == "waiting" and 15 < remain <= 180:
                self._trigger_precheck(sched)
                break

            if sched.state in ("waiting", "prechecked") and -120 <= remain <= 1:
                self._trigger_scheduled_reservation(sched)
                break

            if sched.state in ("waiting", "prechecked") and remain < -120:
                sched.state = "failed"
                sched.note = "已过触发时间"
                changed = True

        if changed:
            self._store.save(self._snapshot)
            self._render_table()

        self._tick_job = self.after(1000, self._scheduler_tick)

    def _trigger_precheck(self, sched: ScheduledReservation) -> None:
        self._in_flight_sched_uid = sched.uid
        sched.note = "检活中"

        def _job(handle: TaskHandle) -> tuple[bool, str]:
            with self.ctx.create_session(handle) as session:
                driver = LectureDriver(session=session, handle=handle, headless_first=True)
                return driver.precheck_session_silent()

        def _done(ok: bool, result: object, _err: str | None) -> None:
            self._in_flight_sched_uid = ""
            if ok and isinstance(result, tuple) and len(result) == 2:
                alive, msg = bool(result[0]), str(result[1])
                sched.state = "prechecked"
                if alive:
                    sched.note = "会话有效"
                else:
                    sched.note = "会话过期，请登录"
                    self.ctx.log_local(f"前置检活提醒（{sched.title}）：{msg}", "warn")
                    messagebox.showwarning(
                        "需要续期登录",
                        f"《{sched.title}》即将开放预约，但 SEP 会话已过期，请立即点击右上角「Edge 登录」。",
                    )
            else:
                sched.state = "prechecked"
                sched.note = "待触发"
            self._store.save(self._snapshot)
            self._render_table()

        if not self.ctx.run_task(f"会话检活 · {sched.title[:14]}", _job, on_done=_done):
            self._in_flight_sched_uid = ""

    def _trigger_scheduled_reservation(self, sched: ScheduledReservation) -> None:
        self._in_flight_sched_uid = sched.uid
        sched.state = "running"
        sched.note = "预约中"
        self._store.save(self._snapshot)
        self._render_table()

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
                    self.ctx.log_local(f"需手动完成：《{sched.title}》— {result.message}", "warn")
                else:
                    sched.state = "failed"
                    sched.note = result.message
                    self.ctx.log_local(f"到点预约未成功：《{sched.title}》— {result.message}", "warn")
            else:
                sched.state = "failed"
                sched.note = err or "执行出错"
            self._store.save(self._snapshot)
            self._render_table()

        if not self.ctx.run_task(f"到点预约 · {sched.title[:14]}", _job, on_done=_done):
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
    # 护眼主题适配
    # ------------------------------------------------------------------
    def apply_theme(self, palette: ThemePalette) -> None:
        super().apply_theme(palette)
        self._toolbar.configure(
            bg=palette.surface,
            highlightbackground=palette.border,
            highlightcolor=palette.border,
        )
        self._tree_wrap.configure(
            bg=palette.surface,
            highlightbackground=palette.border,
            highlightcolor=palette.border,
        )
        for frame in self._surface_frames:
            frame.configure(bg=palette.surface)
        for frame in self._bg_frames:
            frame.configure(bg=palette.bg)
        for btn in self._buttons:
            btn.apply_theme(palette)
        for lbl in self._labels_secondary:
            bg = palette.bg if lbl.master in self._bg_frames else palette.surface
            lbl.configure(fg=palette.ink_secondary, bg=bg)
        for lbl in self._labels_muted:
            bg = palette.bg if lbl.master in self._bg_frames else palette.surface
            lbl.configure(fg=palette.ink_muted, bg=bg)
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
            padding=3,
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
            rowheight=30,
            font=FONTS["small"],
        )
        style.configure(
            "Lecture.Treeview.Heading",
            background=palette.surface_subtle,
            foreground=palette.ink,
            bordercolor=palette.border,
            relief="flat",
            font=FONTS["body_bold"],
            padding=(6, 7),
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
        self._tree.tag_configure("scheduled", background=palette.success_bg, foreground=palette.accent, font=FONTS["body_bold"])
        self._tree.tag_configure("conflict", background=palette.danger_bg, foreground=palette.danger)
        self._tree.tag_configure("exempt", background=palette.surface, foreground=palette.ink)
        self._tree.tag_configure("exempt_new", background=palette.surface, foreground=palette.accent, font=FONTS["body_bold"])
        self._tree.tag_configure("closed", background=palette.surface, foreground=palette.ink_muted)
        self._tree.tag_configure("unknown", background=palette.surface, foreground=palette.ink_secondary)


class LectureAssistantTool(BaseTool):
    tool_id = "lecture_assistant"
    name = "讲座助手"
    category = "sep_tools"
    summary = "按专题与关键词筛选讲座、课表软冲突过滤及到点预约"
    badge_text = "实用"
    fill_viewport = True

    def create_panel(self, parent: tk.Misc, ctx: ToolContext) -> ToolPanel:
        return LectureAssistantPanel(parent, ctx)
