"""MOOC 课程与资料助手：极简全高列表、分学期课程、资料区定向下载与未交作业红点提醒。"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from ..core.mooc_driver import (
    MoocCoursesBundle,
    MoocDownloadSummary,
    MoocDriver,
    MoocWorksBundle,
)
from ..core.mooc_models import (
    MoocAssignment,
    MoocCourse,
    MoocResource,
    MoocSemester,
    MoocStateSnapshot,
    MoocStateStore,
    build_folder_index,
    collect_resources_in_folder,
    is_resource_downloaded,
    sanitize_path_segment,
    sort_assignments_for_display,
)
from ..core.runner import TaskHandle
from ..theme import FONTS, ThemePalette
from ..ui.widgets import FlatButton
from .base import BaseTool, ToolContext, ToolPanel

_COURSE_COLUMNS: tuple[tuple[str, str, int, str, bool], ...] = (
    ("name", "课程名称", 250, "w", True),
    ("teacher", "任课教师", 145, "w", False),
    ("semester", "学期", 155, "center", False),
    ("unsubmitted", "未交作业", 105, "center", False),
    ("resources", "已缓存资料", 92, "center", False),
    ("download_dir", "默认下载区", 240, "w", True),
)

_RESOURCE_FLAT_COLUMNS: tuple[tuple[str, str, int, str, bool], ...] = (
    ("name", "资料名称", 310, "w", True),
    ("folder", "所在目录", 165, "w", False),
    ("file_type", "类型", 66, "center", False),
    ("size", "大小", 82, "center", False),
    ("upload_time", "上传时间", 116, "center", False),
    ("local_state", "本地状态", 95, "center", False),
)

_RESOURCE_TREE_COLUMNS: tuple[tuple[str, str, int, str, bool], ...] = (
    ("file_type", "类型", 72, "center", False),
    ("size", "大小", 88, "center", False),
    ("upload_time", "上传时间", 122, "center", False),
    ("local_state", "本地状态", 100, "center", False),
)

_WORK_COLUMNS: tuple[tuple[str, str, int, str, bool], ...] = (
    ("alert", "提醒", 92, "center", False),
    ("course", "课程名称", 185, "w", False),
    ("title", "作业名称", 250, "w", True),
    ("status", "状态", 80, "center", False),
    ("remaining", "剩余时间", 185, "center", False),
)


def _format_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def _shorten_path(path_str: str, max_len: int = 38) -> str:
    if len(path_str) <= max_len:
        return path_str
    return "..." + path_str[-(max_len - 3) :]


class _ModeTab(tk.Frame):
    """顶部极简平级导航页签（支持小红点提醒）。"""

    def __init__(
        self,
        parent: tk.Misc,
        palette: ThemePalette,
        text: str,
        command,
    ):
        super().__init__(parent, bd=0, highlightthickness=1, cursor="hand2")
        self._palette = palette
        self._command = command
        self._active = False
        self._hovered = False
        self._dot_count = 0

        self._label = tk.Label(self, text=text, font=FONTS["small"], padx=10, pady=4, cursor="hand2")
        self._label.pack(side="left")

        self._dot = tk.Label(self, text="", font=FONTS["caption"], padx=0, pady=4, cursor="hand2")

        for w in (self, self._label, self._dot):
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)
            w.bind("<ButtonRelease-1>", self._on_click)
        self._refresh()

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self._refresh()

    def set_red_dot(self, count: int) -> None:
        self._dot_count = max(0, int(count))
        if self._dot_count > 0:
            self._dot.configure(text=f"● {self._dot_count}", padx=5)
            if not self._dot.winfo_ismapped():
                self._dot.pack(side="left", padx=(0, 6))
        else:
            self._dot.configure(text="")
            if self._dot.winfo_ismapped():
                self._dot.pack_forget()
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
            border = p.accent
            font = FONTS["body_bold"]
        elif self._hovered:
            bg = p.surface_subtle
            fg = p.ink
            border = p.border_strong
            font = FONTS["small"]
        else:
            bg = p.surface
            fg = p.ink_secondary
            border = p.border
            font = FONTS["small"]

        self.configure(bg=bg, highlightbackground=border, highlightcolor=border)
        self._label.configure(bg=bg, fg=fg, font=font)
        self._dot.configure(bg=bg, fg=p.danger, font=FONTS["caption"])

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._refresh()


class _ToggleButton(tk.Frame):
    """护眼极简开关按钮：开态高亮强调色，关态柔和中性色。"""

    def __init__(
        self,
        parent: tk.Misc,
        palette: ThemePalette,
        text_on: str,
        text_off: str,
        initial: bool,
        on_toggle,
    ):
        super().__init__(parent, bd=0, highlightthickness=1, cursor="hand2")
        self._palette = palette
        self._text_on = text_on
        self._text_off = text_off
        self._on = bool(initial)
        self._hovered = False
        self._on_toggle = on_toggle

        self._label = tk.Label(self, text="", font=FONTS["small"], padx=9, pady=3, cursor="hand2")
        self._label.pack(fill="both", expand=True)

        for w in (self, self._label):
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)
            w.bind("<ButtonRelease-1>", self._on_click)
        self._refresh()

    @property
    def is_on(self) -> bool:
        return self._on

    def set_on(self, val: bool) -> None:
        self._on = bool(val)
        self._refresh()

    def _on_enter(self, _e: tk.Event) -> None:
        self._hovered = True
        self._refresh()

    def _on_leave(self, _e: tk.Event) -> None:
        self._hovered = False
        self._refresh()

    def _on_click(self, _e: tk.Event) -> None:
        self._on = not self._on
        self._refresh()
        self._on_toggle(self._on)

    def _refresh(self) -> None:
        p = self._palette
        if self._on:
            bg = p.success_bg if not self._hovered else p.surface_active
            fg = p.accent
            border = p.accent
            txt = self._text_on
            font = FONTS["body_bold"]
        else:
            bg = p.surface_subtle if self._hovered else p.surface
            fg = p.ink_secondary
            border = p.border_strong if self._hovered else p.border
            txt = self._text_off
            font = FONTS["small"]

        self.configure(bg=bg, highlightbackground=border, highlightcolor=border)
        self._label.configure(text=txt, bg=bg, fg=fg, font=font)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._refresh()


class MoocAssistantPanel(ToolPanel):
    """
    MOOC 助手极简全高工作区：
    - 顶层仅 2 个平级视图：「我的课程」与「作业提醒（带红点）」；
    - 「课程资料」作为课程下一级子视图，左上角提供「← 返回」一键回退上一页；
    - 资料页支持「按文件夹组织：开/关」切换完整文件夹树与剥离文件夹平铺模式（同时控制本地下载结构）。
    """

    def __init__(self, parent: tk.Misc, ctx: ToolContext):
        super().__init__(parent, ctx)
        p = ctx.palette
        saved = ctx.settings.get_tool_config("mooc_assistant")

        self._store = MoocStateStore()
        self._snapshot: MoocStateSnapshot = self._store.load()

        raw_dirs = saved.get("course_download_dirs")
        self._course_download_dirs: dict[str, str] = (
            {str(k): str(v) for k, v in raw_dirs.items() if k and v}
            if isinstance(raw_dirs, dict)
            else {}
        )

        self._mode: str = "courses"  # courses | works | resources (子页面)
        self._prev_mode: str = "courses"  # 进入资料子页前的来源页
        self._selected_semester_id: str = self._snapshot.default_semester_id or ""
        self._active_course_id: str = ""
        self._work_course_filter: str = "全部课程"
        self._organize_by_folder: bool = bool(
            saved.get("organize_by_folder", saved.get("keep_subfolders", True))
        )
        self._folders_expanded: bool = False
        self._did_auto_sync: bool = False
        self._auto_sync_job: str | None = None

        self._course_by_iid: dict[str, MoocCourse] = {}
        self._flat_resource_by_iid: dict[str, MoocResource] = {}
        self._tree_resource_by_iid: dict[str, MoocResource] = {}
        self._tree_folder_by_iid: dict[str, str] = {}
        self._work_by_iid: dict[str, MoocAssignment] = {}
        self._semester_label_to_obj: dict[str, MoocSemester] = {}
        self._course_label_to_obj: dict[str, MoocCourse] = {}

        self._buttons: list[FlatButton] = []
        self._busy_buttons: list[FlatButton] = []
        self._surface_frames: list[tk.Frame] = []
        self._bg_frames: list[tk.Frame] = []
        self._labels_secondary: list[tk.Label] = []
        self._labels_muted: list[tk.Label] = []
        self._entries: list[tk.Entry] = []
        self._checkbuttons: list[tk.Checkbutton] = []
        self._mode_tabs: dict[str, _ModeTab] = {}

        # --------------------------------------------------------------
        # 顶部紧凑两行筛选工具条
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

        # Row 1: 顶层双页签（或资料子页返回按钮） + 操作按钮 + 学期/课程下拉 + 右侧统计
        row1 = tk.Frame(bar_inner, bg=p.surface)
        row1.pack(fill="x", pady=(0, 8))
        self._surface_frames.append(row1)

        # 顶层平级页签：仅「我的课程」与「作业提醒」
        self._top_tabs_wrap = tk.Frame(row1, bg=p.surface)
        self._surface_frames.append(self._top_tabs_wrap)

        for mkey, mlabel in (("courses", "我的课程"), ("works", "作业提醒")):
            tab = _ModeTab(
                self._top_tabs_wrap,
                p,
                text=mlabel,
                command=lambda k=mkey: self._switch_mode(k),
            )
            tab.pack(side="left", padx=(0, 4))
            self._mode_tabs[mkey] = tab

        # 资料子页左上角回退按钮
        self._back_wrap = tk.Frame(row1, bg=p.surface)
        self._surface_frames.append(self._back_wrap)

        self._back_btn = FlatButton(
            self._back_wrap,
            p,
            text="← 返回",
            command=self._go_back,
            variant="secondary",
            padx=10,
            pady=5,
            font=FONTS["small"],
        )
        self._back_btn.pack(side="left", padx=(0, 8))
        self._buttons.append(self._back_btn)

        # 主刷新按钮（按当前视图自适应文案，不重复）
        self._primary_refresh_btn = FlatButton(
            row1,
            p,
            text="刷新课程",
            command=self._on_primary_refresh,
            variant="primary",
            padx=12,
            pady=5,
            font=FONTS["small"],
        )
        self._primary_refresh_btn.pack(side="left", padx=(6, 6))
        self._buttons.append(self._primary_refresh_btn)
        self._busy_buttons.append(self._primary_refresh_btn)

        # 学期筛选（我的课程视图显示）
        self._sem_wrap = tk.Frame(row1, bg=p.surface)
        self._surface_frames.append(self._sem_wrap)

        sem_lbl = tk.Label(self._sem_wrap, text="学期", font=FONTS["small"], fg=p.ink_secondary, bg=p.surface)
        sem_lbl.pack(side="left", padx=(6, 4))
        self._labels_secondary.append(sem_lbl)

        self._sem_var = tk.StringVar(value="")
        self._sem_combo = ttk.Combobox(
            self._sem_wrap,
            textvariable=self._sem_var,
            values=[],
            width=18,
            state="readonly",
            font=FONTS["small"],
        )
        self._sem_combo.pack(side="left", padx=(0, 8))
        self._sem_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_semester_selected())

        # 课程选择器（资料子页 & 作业提醒视图显示）
        self._course_wrap = tk.Frame(row1, bg=p.surface)
        self._surface_frames.append(self._course_wrap)

        course_lbl = tk.Label(self._course_wrap, text="课程", font=FONTS["small"], fg=p.ink_secondary, bg=p.surface)
        course_lbl.pack(side="left", padx=(6, 4))
        self._labels_secondary.append(course_lbl)

        self._course_var = tk.StringVar(value="")
        self._course_combo = ttk.Combobox(
            self._course_wrap,
            textvariable=self._course_var,
            values=[],
            width=24,
            state="readonly",
            font=FONTS["small"],
        )
        self._course_combo.pack(side="left", padx=(0, 8))
        self._course_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_course_combo_selected())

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

        # Row 2: 关键词搜索 + 模式专属筛选开关
        row2 = tk.Frame(bar_inner, bg=p.surface)
        row2.pack(fill="x")
        self._surface_frames.append(row2)

        kw_lbl = tk.Label(row2, text="筛选", font=FONTS["small"], fg=p.ink_secondary, bg=p.surface)
        kw_lbl.pack(side="left", padx=(0, 5))
        self._labels_secondary.append(kw_lbl)

        self._kw_var = tk.StringVar(value="")
        self._kw_entry = tk.Entry(
            row2,
            textvariable=self._kw_var,
            font=FONTS["small"],
            relief="flat",
            highlightthickness=1,
            bd=3,
            width=22,
        )
        self._kw_entry.pack(side="left", padx=(0, 12))
        self._kw_entry.bind("<KeyRelease>", lambda _e: self._render_active_table())
        self._entries.append(self._kw_entry)

        # 资料子页附加过滤：「按文件夹组织」开关按钮 + 展开/收起 + 仅未下载 + 当前下载区提示
        self._row2_resources = tk.Frame(row2, bg=p.surface)
        self._surface_frames.append(self._row2_resources)

        self._folder_toggle_btn = _ToggleButton(
            self._row2_resources,
            p,
            text_on="按文件夹组织：开",
            text_off="按文件夹组织：关",
            initial=self._organize_by_folder,
            on_toggle=self._on_folder_mode_toggled,
        )
        self._folder_toggle_btn.pack(side="left", padx=(0, 8))

        self._expand_all_btn = FlatButton(
            self._row2_resources,
            p,
            text="展开全部",
            command=self._toggle_expand_all_folders,
            variant="ghost",
            padx=8,
            pady=3,
            font=FONTS["small"],
        )
        self._buttons.append(self._expand_all_btn)

        self._only_undownloaded_var = tk.BooleanVar(value=False)
        self._add_checkbox(self._row2_resources, "仅未下载", self._only_undownloaded_var, self._render_resources_table)

        self._dir_hint_label = tk.Label(
            self._row2_resources,
            text="",
            font=FONTS["caption"],
            fg=p.ink_muted,
            bg=p.surface,
            anchor="e",
        )
        self._dir_hint_label.pack(side="right", fill="x", expand=True)
        self._labels_muted.append(self._dir_hint_label)

        # 作业模式附加过滤
        self._row2_works = tk.Frame(row2, bg=p.surface)
        self._surface_frames.append(self._row2_works)
        self._only_unsub_var = tk.BooleanVar(value=bool(saved.get("only_unsubmitted", True)))
        self._add_checkbox(self._row2_works, "仅看未交", self._only_unsub_var, self._on_work_filter_changed)

        self._show_ignored_var = tk.BooleanVar(value=bool(saved.get("show_ignored", False)))
        self._add_checkbox(self._row2_works, "显示已忽略", self._show_ignored_var, self._on_work_filter_changed)

        # --------------------------------------------------------------
        # 主体：全高大表格容器（课程 / 资料平铺 / 资料文件夹树 / 作业）
        # --------------------------------------------------------------
        self._tree_wrap = tk.Frame(
            self,
            bg=p.surface,
            highlightthickness=1,
            highlightbackground=p.border,
        )
        self._tree_wrap.pack(fill="both", expand=True, pady=(0, 10))

        self._course_tree_frame, self._course_tree = self._build_tree(
            self._tree_wrap, _COURSE_COLUMNS, selectmode="browse", show="headings"
        )
        self._course_tree.bind("<<TreeviewSelect>>", lambda _e: self._sync_bottom_buttons())
        self._course_tree.bind("<Double-1>", lambda _e: self._open_selected_course_resources())

        self._resource_flat_frame, self._resource_flat_tree = self._build_tree(
            self._tree_wrap, _RESOURCE_FLAT_COLUMNS, selectmode="extended", show="headings"
        )
        self._resource_flat_tree.bind("<<TreeviewSelect>>", lambda _e: self._sync_bottom_buttons())
        self._resource_flat_tree.bind("<Double-1>", lambda _e: self._on_resource_double_click())

        self._resource_folder_frame, self._resource_folder_tree = self._build_tree(
            self._tree_wrap,
            _RESOURCE_TREE_COLUMNS,
            selectmode="extended",
            show="tree headings",
            tree_col_heading="资料名称 / 文件夹",
            tree_col_width=380,
        )
        self._resource_folder_tree.bind("<<TreeviewSelect>>", lambda _e: self._sync_bottom_buttons())
        self._resource_folder_tree.bind("<ButtonRelease-1>", self._on_folder_tree_click)
        self._resource_folder_tree.bind("<Double-1>", self._on_resource_double_click)

        self._work_tree_frame, self._work_tree = self._build_tree(
            self._tree_wrap, _WORK_COLUMNS, selectmode="browse", show="headings"
        )
        self._work_tree.bind("<<TreeviewSelect>>", lambda _e: self._sync_bottom_buttons())
        self._work_tree.bind("<Double-1>", lambda _e: self._open_selected_work_in_edge())

        # --------------------------------------------------------------
        # 底部单行操作栏
        # --------------------------------------------------------------
        bottom_bar = tk.Frame(self, bg=p.bg)
        bottom_bar.pack(fill="x")
        self._bg_frames.append(bottom_bar)

        self._bottom_actions_courses = tk.Frame(bottom_bar, bg=p.bg)
        self._bottom_actions_resources = tk.Frame(bottom_bar, bg=p.bg)
        self._bottom_actions_works = tk.Frame(bottom_bar, bg=p.bg)
        self._bg_frames.extend(
            [self._bottom_actions_courses, self._bottom_actions_resources, self._bottom_actions_works]
        )

        # 课程模式底部按钮
        self._c_open_res_btn = self._mk_btn(
            self._bottom_actions_courses, "查看资料", self._open_selected_course_resources, "primary"
        )
        self._c_set_dir_btn = self._mk_btn(
            self._bottom_actions_courses, "设置下载区", self._choose_download_dir_for_current, "secondary", busy_locked=False
        )
        self._c_open_dir_btn = self._mk_btn(
            self._bottom_actions_courses, "打开下载区", self._open_download_dir_for_current, "ghost", busy_locked=False
        )
        self._c_open_edge_btn = self._mk_btn(
            self._bottom_actions_courses, "Edge 打开", self._open_selected_course_in_edge, "ghost"
        )

        # 资料子页底部按钮
        self._r_dl_sel_btn = self._mk_btn(
            self._bottom_actions_resources, "下载选中", self._download_selected_resources, "primary"
        )
        self._r_dl_all_btn = self._mk_btn(
            self._bottom_actions_resources, "全部下载", self._download_all_course_resources, "secondary"
        )
        self._r_set_dir_btn = self._mk_btn(
            self._bottom_actions_resources, "设置下载区", self._choose_download_dir_for_current, "secondary", busy_locked=False
        )
        self._r_open_dir_btn = self._mk_btn(
            self._bottom_actions_resources, "打开下载区", self._open_download_dir_for_current, "ghost", busy_locked=False
        )
        self._r_open_edge_btn = self._mk_btn(
            self._bottom_actions_resources, "Edge 打开", self._open_active_course_in_edge, "ghost"
        )

        # 作业模式底部按钮
        self._w_open_edge_btn = self._mk_btn(
            self._bottom_actions_works, "Edge 去提交", self._open_selected_work_in_edge, "primary"
        )
        self._w_ignore_btn = self._mk_btn(
            self._bottom_actions_works, "忽略提醒", self._toggle_ignore_selected_work, "secondary", busy_locked=False
        )
        self._w_goto_res_btn = self._mk_btn(
            self._bottom_actions_works, "看该课资料", self._open_work_course_resources, "ghost", busy_locked=False
        )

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
        self._rebuild_semester_combo()
        self._rebuild_course_combo()
        self._update_red_dots()
        self._switch_mode("courses")
        self.bind("<Destroy>", self._on_destroy)
        for tree in (self._resource_flat_tree, self._resource_folder_tree):
            tree.bind("<Escape>", lambda _e: self._go_back())
            tree.bind("<Alt-Left>", lambda _e: self._go_back())

    def _mk_btn(
        self,
        parent: tk.Frame,
        text: str,
        command,
        variant: str = "secondary",
        busy_locked: bool = True,
    ) -> FlatButton:
        btn = FlatButton(
            parent,
            self.ctx.palette,
            text=text,
            command=command,
            variant=variant,
            padx=12,
            pady=5,
            font=FONTS["small"],
        )
        btn.pack(side="left", padx=(0, 8))
        self._buttons.append(btn)
        if busy_locked:
            self._busy_buttons.append(btn)
        return btn

    def _add_checkbox(
        self,
        parent: tk.Frame,
        text: str,
        var: tk.BooleanVar,
        command,
    ) -> tk.Checkbutton:
        cb = tk.Checkbutton(
            parent,
            text=text,
            variable=var,
            command=command,
            font=FONTS["small"],
            cursor="hand2",
        )
        cb.pack(side="left", padx=(0, 10))
        self._checkbuttons.append(cb)
        return cb

    def _build_tree(
        self,
        parent: tk.Frame,
        columns: tuple[tuple[str, str, int, str, bool], ...],
        selectmode: str,
        show: str = "headings",
        tree_col_heading: str = "",
        tree_col_width: int = 360,
    ) -> tuple[tk.Frame, ttk.Treeview]:
        p = self.ctx.palette
        wrap = tk.Frame(parent, bg=p.surface)
        self._surface_frames.append(wrap)

        col_ids = [c[0] for c in columns]
        tree = ttk.Treeview(
            wrap,
            columns=col_ids,
            show=show,
            selectmode=selectmode,
            style="Mooc.Treeview",
        )
        if "tree" in show:
            tree.heading("#0", text=tree_col_heading, anchor="w")
            tree.column("#0", width=tree_col_width, minwidth=220, anchor="w", stretch=True)

        for col_id, col_text, col_width, col_anchor, col_stretch in columns:
            tree.heading(col_id, text=col_text, anchor="w" if col_anchor == "w" else "center")
            tree.column(
                col_id,
                width=col_width,
                minwidth=min(col_width, 54),
                anchor=col_anchor,
                stretch=col_stretch,
            )

        v_scroll = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
        h_scroll = ttk.Scrollbar(wrap, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)

        tree.grid(row=0, column=0, sticky="nsew")
        v_scroll.grid(row=0, column=1, sticky="ns")
        h_scroll.grid(row=1, column=0, sticky="ew")
        wrap.grid_rowconfigure(0, weight=1)
        wrap.grid_columnconfigure(0, weight=1)
        return wrap, tree

    # ------------------------------------------------------------------
    # 生命周期：首次打开时静默实时拉取本学期课程与未交作业
    # ------------------------------------------------------------------
    def on_show(self) -> None:
        if not self._did_auto_sync and self._auto_sync_job is None:
            self._auto_sync_job = self.after(300, self._maybe_auto_sync)

    def _maybe_auto_sync(self) -> None:
        self._auto_sync_job = None
        if not self.winfo_exists() or self._did_auto_sync or self.ctx.runner.is_running:
            return
        self._did_auto_sync = True
        self._auto_sync_current_term_silent()

    def _on_destroy(self, _event: tk.Event) -> None:
        if self._auto_sync_job is not None:
            try:
                self.after_cancel(self._auto_sync_job)
            except Exception:
                pass
            self._auto_sync_job = None

    def _auto_sync_current_term_silent(self) -> None:
        """首次进入面板时走纯 HTTP 快通道静默同步本学期课程与未交作业（不弹 Edge 窗）。"""

        def _job(handle: TaskHandle) -> tuple[MoocCoursesBundle, MoocWorksBundle]:
            with self.ctx.create_session(handle) as session:
                driver = MoocDriver(
                    session=session,
                    handle=handle,
                    headless_first=True,
                    allow_browser_fallback=False,
                )
                c_bundle = driver.fetch_semesters_and_courses()
                w_bundle = driver.fetch_semester_assignments(
                    courses=c_bundle.courses,
                    semester_id=c_bundle.semester_id,
                    semester_name=c_bundle.semester_name,
                )
                return c_bundle, w_bundle

        def _done(ok: bool, result: object, err: str | None) -> None:
            if not ok:
                if err and "会话" in err:
                    self.ctx.log_local(
                        "MOOC 静默检查发现会话需续期，点击「刷新课程」或「刷新作业」即可自动续期。",
                        "info",
                    )
                return
            if not isinstance(result, tuple) or len(result) != 2:
                return
            c_bundle, w_bundle = result
            self._apply_courses_bundle(c_bundle)
            self._apply_works_bundle(w_bundle)

        self.ctx.run_task("同步 MOOC 本学期课程与作业", _job, on_done=_done)

    # ------------------------------------------------------------------
    # 偏好保存与课程下载目录解析
    # ------------------------------------------------------------------
    def _save_prefs(self) -> None:
        self.ctx.settings.set_tool_config(
            "mooc_assistant",
            {
                "course_download_dirs": dict(self._course_download_dirs),
                "organize_by_folder": bool(self._organize_by_folder),
                "keep_subfolders": bool(self._organize_by_folder),
                "only_unsubmitted": bool(self._only_unsub_var.get()),
                "show_ignored": bool(self._show_ignored_var.get()),
            },
        )

    def _get_course_download_dir(self, course: MoocCourse) -> tuple[Path, bool]:
        """返回 (下载目录路径, 是否为用户显式自定义目录)。"""
        custom = self._course_download_dirs.get(course.course_id, "").strip()
        if custom:
            return Path(custom), True
        safe_name = sanitize_path_segment(course.name, fallback=f"course_{course.course_id}")
        return self.ctx.export_dir / "MOOC" / safe_name, False

    def _current_semester_courses(self) -> list[MoocCourse]:
        sid = self._selected_semester_id or self._snapshot.default_semester_id or "0"
        courses = self._snapshot.courses_by_semester.get(sid)
        if courses is not None:
            return courses
        if self._snapshot.courses_by_semester:
            first_key = next(iter(self._snapshot.courses_by_semester))
            return self._snapshot.courses_by_semester[first_key]
        return []

    def _find_course_by_id(self, course_id: str) -> MoocCourse | None:
        if not course_id:
            return None
        for c in self._current_semester_courses():
            if c.course_id == course_id:
                return c
        for clist in self._snapshot.courses_by_semester.values():
            for c in clist:
                if c.course_id == course_id:
                    return c
        return None

    # ------------------------------------------------------------------
    # 视图切换、子页进入与一键返回
    # ------------------------------------------------------------------
    def _enter_course_resources(self, course: MoocCourse) -> None:
        """从「我的课程」或「作业提醒」钻入指定课程的资料子页，记住来源页供返回。"""
        if self._mode in ("courses", "works"):
            self._prev_mode = self._mode
        self._active_course_id = course.course_id
        self._folders_expanded = False
        self._kw_var.set("")
        self._switch_mode("resources")
        if course.course_id not in self._snapshot.resources_by_course and not self.ctx.runner.is_running:
            self._refresh_course_resources(course)

    def _go_back(self) -> None:
        """从资料子页返回进入前的页面（我的课程 / 作业提醒）。"""
        if self._mode != "resources":
            return
        self._kw_var.set("")
        target = self._prev_mode if self._prev_mode in ("courses", "works") else "courses"
        self._switch_mode(target)

    def _switch_mode(self, mode: str) -> None:
        self._mode = mode
        for key, tab in self._mode_tabs.items():
            tab.set_active(key == mode)

        # 统一先收起所有动态布局控件，避免顺序错乱
        for w in (
            self._top_tabs_wrap,
            self._back_wrap,
            self._primary_refresh_btn,
            self._sem_wrap,
            self._course_wrap,
            self._row2_resources,
            self._row2_works,
            self._course_tree_frame,
            self._resource_flat_frame,
            self._resource_folder_frame,
            self._work_tree_frame,
            self._bottom_actions_courses,
            self._bottom_actions_resources,
            self._bottom_actions_works,
        ):
            w.pack_forget()

        if mode == "courses":
            self._top_tabs_wrap.pack(side="left", padx=(0, 8))
            self._primary_refresh_btn.set_text("刷新课程")
            self._primary_refresh_btn.pack(side="left", padx=(0, 6))
            self._sem_wrap.pack(side="left")
            self._course_tree_frame.pack(fill="both", expand=True)
            self._bottom_actions_courses.pack(side="left")
        elif mode == "works":
            self._top_tabs_wrap.pack(side="left", padx=(0, 8))
            self._primary_refresh_btn.set_text("刷新作业")
            self._primary_refresh_btn.pack(side="left", padx=(0, 6))
            self._course_wrap.pack(side="left")
            self._rebuild_course_combo()
            self._row2_works.pack(side="left", fill="x", expand=True)
            self._work_tree_frame.pack(fill="both", expand=True)
            self._bottom_actions_works.pack(side="left")
        else:
            back_label = "← 返回作业" if self._prev_mode == "works" else "← 返回课程"
            self._back_btn.set_text(back_label)
            self._back_wrap.pack(side="left")
            self._primary_refresh_btn.set_text("刷新资料")
            self._primary_refresh_btn.pack(side="left", padx=(0, 6))
            self._course_wrap.pack(side="left")
            self._rebuild_course_combo()
            self._row2_resources.pack(side="left", fill="x", expand=True)
            self._mount_active_resource_tree()
            self._bottom_actions_resources.pack(side="left")

        self._render_active_table()
        self._sync_bottom_buttons()

    def _mount_active_resource_tree(self) -> None:
        self._resource_flat_frame.pack_forget()
        self._resource_folder_frame.pack_forget()
        if self._organize_by_folder:
            self._resource_folder_frame.pack(fill="both", expand=True)
            self._expand_all_btn.pack(side="left", padx=(0, 10), after=self._folder_toggle_btn)
        else:
            self._resource_flat_frame.pack(fill="both", expand=True)
            self._expand_all_btn.pack_forget()

    def _on_folder_mode_toggled(self, is_on: bool) -> None:
        self._organize_by_folder = bool(is_on)
        self._save_prefs()
        if self._mode == "resources":
            self._mount_active_resource_tree()
            self._render_resources_table()

    def _toggle_expand_all_folders(self) -> None:
        if not self._organize_by_folder:
            return
        self._folders_expanded = not self._folders_expanded
        for iid in self._tree_folder_by_iid:
            if self._resource_folder_tree.exists(iid):
                self._resource_folder_tree.item(iid, open=self._folders_expanded)
        self._expand_all_btn.set_text("收起全部" if self._folders_expanded else "展开全部")

    def _rebuild_semester_combo(self) -> None:
        self._semester_label_to_obj.clear()
        labels: list[str] = []
        selected_label = ""
        for sem in self._snapshot.semesters:
            label = f"{sem.name}（当前）" if sem.is_default else sem.name
            self._semester_label_to_obj[label] = sem
            labels.append(label)
            if sem.section_id == self._selected_semester_id:
                selected_label = label

        if not selected_label and labels:
            default_sem = next((s for s in self._snapshot.semesters if s.is_default), self._snapshot.semesters[0])
            self._selected_semester_id = default_sem.section_id
            selected_label = next(
                (lbl for lbl, obj in self._semester_label_to_obj.items() if obj.section_id == default_sem.section_id),
                labels[0],
            )

        self._sem_combo.configure(values=labels)
        if selected_label:
            self._sem_var.set(selected_label)

    def _rebuild_course_combo(self) -> None:
        self._course_label_to_obj.clear()
        courses = self._current_semester_courses()
        labels: list[str] = []

        if self._mode == "works":
            labels.append("全部课程")
            default_courses = self._snapshot.courses_by_semester.get(
                self._snapshot.assignments_semester_id or self._snapshot.default_semester_id,
                courses,
            )
            seen_names: set[str] = set()
            for c in default_courses:
                if c.name not in seen_names:
                    seen_names.add(c.name)
                    labels.append(c.name)
                    self._course_label_to_obj[c.name] = c
            for w in self._snapshot.assignments:
                if w.course_name and w.course_name not in seen_names:
                    seen_names.add(w.course_name)
                    labels.append(w.course_name)
            self._course_combo.configure(values=labels)
            if self._work_course_filter not in labels:
                self._work_course_filter = "全部课程"
            self._course_var.set(self._work_course_filter)
            return

        # 资料子页：列出当前学期课程（并确保从作业页跳入的课程也在其中）
        active_c = self._find_course_by_id(self._active_course_id)
        pool = list(courses)
        if active_c is not None and all(c.course_id != active_c.course_id for c in pool):
            pool.insert(0, active_c)

        selected_label = ""
        for c in pool:
            label = c.name if c.name not in self._course_label_to_obj else f"{c.name} ({c.teacher})"
            self._course_label_to_obj[label] = c
            labels.append(label)
            if c.course_id == self._active_course_id:
                selected_label = label

        self._course_combo.configure(values=labels)
        if selected_label:
            self._course_var.set(selected_label)
        elif labels:
            self._course_var.set(labels[0])
            self._active_course_id = self._course_label_to_obj[labels[0]].course_id
        else:
            self._course_var.set("")

    def _on_semester_selected(self) -> None:
        sem = self._semester_label_to_obj.get(self._sem_var.get())
        if sem is None:
            return
        self._selected_semester_id = sem.section_id
        if sem.section_id in self._snapshot.courses_by_semester:
            self._rebuild_course_combo()
            self._render_active_table()
        else:
            self._refresh_courses(semester=sem)

    def _on_course_combo_selected(self) -> None:
        if self._mode == "works":
            self._work_course_filter = self._course_var.get() or "全部课程"
            self._render_works_table()
            return
        course = self._course_label_to_obj.get(self._course_var.get())
        if course is None:
            return
        self._active_course_id = course.course_id
        self._folders_expanded = False
        self._render_resources_table()
        if course.course_id not in self._snapshot.resources_by_course and not self.ctx.runner.is_running:
            self._refresh_course_resources(course)

    def _on_work_filter_changed(self) -> None:
        self._save_prefs()
        self._render_works_table()

    # ------------------------------------------------------------------
    # 红点徽标与表格渲染
    # ------------------------------------------------------------------
    def _update_red_dots(self) -> None:
        unsub_cnt = self._snapshot.active_unsubmitted_count()
        self._mode_tabs["works"].set_red_dot(unsub_cnt)
        if unsub_cnt > 0:
            self.ctx.set_tool_badge("mooc_assistant", f"● {unsub_cnt}", "danger")
        else:
            self.ctx.set_tool_badge("mooc_assistant", "实用", "neutral")

        courses = self._current_semester_courses()
        parts: list[str] = []
        if courses:
            parts.append(f"{len(courses)} 门课")
        if unsub_cnt > 0:
            parts.append(f"● {unsub_cnt} 未交")
        elif self._snapshot.last_works_refresh:
            parts.append("无未交作业")
        self._meta_label.configure(text=" · ".join(parts))

    def _render_active_table(self) -> None:
        if self._mode == "courses":
            self._render_courses_table()
        elif self._mode == "resources":
            self._render_resources_table()
        else:
            self._render_works_table()

    def _render_courses_table(self) -> None:
        kw = self._kw_var.get().strip().lower()
        unsub_map = self._snapshot.unsubmitted_count_by_course()
        courses = self._current_semester_courses()

        prev = self._selected_course()
        prev_cid = prev.course_id if prev else ""

        self._course_by_iid.clear()
        for child in self._course_tree.get_children():
            self._course_tree.delete(child)

        restore_iid = ""
        shown = 0
        for idx, c in enumerate(courses):
            unsub_n = unsub_map.get(c.course_id, 0)
            if kw and kw not in f"{c.name} {c.teacher} {c.semester_name}".lower():
                continue

            res_list = self._snapshot.resources_by_course.get(c.course_id)
            res_text = f"{len(res_list)} 份" if res_list is not None else "点击抓取"
            dl_path, is_custom = self._get_course_download_dir(c)
            dl_display = _shorten_path(str(dl_path), 44) if is_custom else f"默认 ({c.name[:12]})"
            unsub_text = f"● {unsub_n} 未交" if unsub_n > 0 else "—"
            tag = "unsub" if unsub_n > 0 else "normal"

            iid = f"c_{idx}_{c.course_id}"
            self._course_by_iid[iid] = c
            if c.course_id == prev_cid:
                restore_iid = iid
            self._course_tree.insert(
                "",
                "end",
                iid=iid,
                values=(c.name, c.teacher, c.semester_name or "全部学期", unsub_text, res_text, dl_display),
                tags=(tag,),
            )
            shown += 1

        if restore_iid:
            self._course_tree.selection_set(restore_iid)

        self._summary_label.configure(
            text=f"显示 {shown} / {len(courses)} 门课 · 双击课程进入资料"
            if courses
            else "点击「刷新课程」加载 MOOC 课程列表"
        )
        self._sync_bottom_buttons()

    def _render_resources_table(self) -> None:
        course = self._find_course_by_id(self._active_course_id)
        for child in self._resource_flat_tree.get_children():
            self._resource_flat_tree.delete(child)
        for child in self._resource_folder_tree.get_children():
            self._resource_folder_tree.delete(child)
        self._flat_resource_by_iid.clear()
        self._tree_resource_by_iid.clear()
        self._tree_folder_by_iid.clear()

        if course is None:
            self._dir_hint_label.configure(text="")
            self._summary_label.configure(text="请先返回并选择一门课程")
            self._sync_bottom_buttons()
            return

        dl_dir, is_custom = self._get_course_download_dir(course)
        keep_sub = bool(self._organize_by_folder)
        tag_prefix = "已指定下载区" if is_custom else "默认下载区"
        self._dir_hint_label.configure(text=f"{tag_prefix}：{_shorten_path(str(dl_dir), 36)}")

        resources = self._snapshot.resources_by_course.get(course.course_id)
        if resources is None:
            self._summary_label.configure(text=f"《{course.name}》尚未抓取资料，点击「刷新资料」即可拉取")
            self._sync_bottom_buttons()
            return

        kw = self._kw_var.get().strip().lower()
        only_undl = bool(self._only_undownloaded_var.get())

        filtered: list[tuple[MoocResource, bool]] = []
        downloaded_cnt = 0
        for res in resources:
            downloaded = res.downloadable and is_resource_downloaded(dl_dir, res, keep_subfolders=keep_sub)
            if downloaded:
                downloaded_cnt += 1
            if only_undl and (downloaded or not res.downloadable):
                continue
            if kw and kw not in f"{res.name} {res.folder_path} {res.file_type}".lower():
                continue
            filtered.append((res, downloaded))

        if self._organize_by_folder:
            self._render_resources_as_folder_tree(filtered, auto_expand=bool(kw or only_undl or self._folders_expanded))
        else:
            self._render_resources_as_flat_list(filtered)

        mode_hint = "按文件夹组织" if self._organize_by_folder else "平铺全部文件"
        self._summary_label.configure(
            text=f"《{course.name}》{mode_hint} · 共 {len(resources)} 份（已下载 {downloaded_cnt} · 显示 {len(filtered)}）"
        )
        self._sync_bottom_buttons()

    def _render_resources_as_flat_list(self, filtered: list[tuple[MoocResource, bool]]) -> None:
        for idx, (res, downloaded) in enumerate(filtered):
            if not res.downloadable:
                state_text, tag = "仅预览", "muted"
            elif downloaded:
                state_text, tag = "已下载", "done"
            else:
                state_text, tag = "未下载", ("new_item" if res.is_new else "normal")

            display_name = f"★ {res.name}" if res.is_new else res.name
            iid = f"rf_{idx}_{res.data_id}"
            self._flat_resource_by_iid[iid] = res
            self._resource_flat_tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    display_name,
                    res.folder_path or "根目录",
                    (res.file_type or "—").upper(),
                    res.size_text or "—",
                    res.upload_time or "—",
                    state_text,
                ),
                tags=(tag,),
            )

    def _render_resources_as_folder_tree(
        self,
        filtered: list[tuple[MoocResource, bool]],
        auto_expand: bool,
    ) -> None:
        downloaded_by_id = {res.data_id: dl for res, dl in filtered}
        res_only = [res for res, _ in filtered]
        child_folders, files_in_folder = build_folder_index(res_only)

        # 统计每个文件夹下文件总数及已下载数
        def _folder_stats(fpath: str) -> tuple[int, int]:
            sub_items = collect_resources_in_folder(res_only, fpath)
            dl_n = sum(1 for r in sub_items if downloaded_by_id.get(r.data_id, False))
            return len(sub_items), dl_n

        def _insert_node(parent_iid: str, fpath: str) -> None:
            for sub_path in child_folders.get(fpath, []):
                seg_name = sub_path.rsplit("/", 1)[-1]
                total_n, dl_n = _folder_stats(sub_path)
                folder_iid = f"dir::{sub_path}"
                self._tree_folder_by_iid[folder_iid] = sub_path
                state_str = f"已下 {dl_n}/{total_n}" if dl_n > 0 else f"{total_n} 份"
                self._resource_folder_tree.insert(
                    parent_iid,
                    "end",
                    iid=folder_iid,
                    text=f"📁 {seg_name}",
                    values=("文件夹", f"{total_n} 份", "—", state_str),
                    open=auto_expand,
                    tags=("folder",),
                )
                _insert_node(folder_iid, sub_path)

            for idx, res in enumerate(files_in_folder.get(fpath, [])):
                downloaded = downloaded_by_id.get(res.data_id, False)
                if not res.downloadable:
                    state_text, tag = "仅预览", "muted"
                elif downloaded:
                    state_text, tag = "已下载", "done"
                else:
                    state_text, tag = "未下载", ("new_item" if res.is_new else "normal")
                display_name = f"★ {res.name}" if res.is_new else res.name
                file_iid = f"rt_{idx}_{res.data_id}"
                self._tree_resource_by_iid[file_iid] = res
                self._resource_folder_tree.insert(
                    parent_iid,
                    "end",
                    iid=file_iid,
                    text=display_name,
                    values=(
                        (res.file_type or "—").upper(),
                        res.size_text or "—",
                        res.upload_time or "—",
                        state_text,
                    ),
                    tags=(tag,),
                )

        _insert_node("", "")
        has_folders = bool(self._tree_folder_by_iid)
        self._expand_all_btn.set_enabled(has_folders)
        self._expand_all_btn.set_text("收起全部" if auto_expand else "展开全部")

    def _render_works_table(self) -> None:
        kw = self._kw_var.get().strip().lower()
        only_unsub = bool(self._only_unsub_var.get())
        show_ignored = bool(self._show_ignored_var.get())
        course_filter = self._work_course_filter or "全部课程"
        ignored_set = set(self._snapshot.ignored_work_uids)

        prev = self._selected_work()
        prev_uid = prev.uid if prev else ""

        ordered = sort_assignments_for_display(self._snapshot.assignments, ignored_set)
        self._work_by_iid.clear()
        for child in self._work_tree.get_children():
            self._work_tree.delete(child)

        restore_iid = ""
        shown = 0
        hidden_ignored = 0
        for idx, w in enumerate(ordered):
            is_ignored = w.uid in ignored_set
            if is_ignored and not show_ignored:
                hidden_ignored += 1
                continue
            if only_unsub and not w.is_unsubmitted:
                continue
            if course_filter and course_filter != "全部课程" and w.course_name != course_filter:
                continue
            if kw and kw not in f"{w.course_name} {w.title} {w.status}".lower():
                continue

            if w.is_unsubmitted and not is_ignored:
                alert_text = "● 未交"
                tag = "unsub_urgent" if w.is_urgent else "unsub"
            elif is_ignored:
                alert_text = "○ 已忽略"
                tag = "muted"
            else:
                alert_text = "已提交"
                tag = "done"

            title_display = f"★ {w.title}" if w.is_new else w.title
            rem_display = w.remaining_time or ("无倒计时" if w.is_unsubmitted else "—")
            iid = f"w_{idx}_{w.uid}"
            self._work_by_iid[iid] = w
            if w.uid == prev_uid:
                restore_iid = iid
            self._work_tree.insert(
                "",
                "end",
                iid=iid,
                values=(alert_text, w.course_name, title_display, w.status, rem_display),
                tags=(tag,),
            )
            shown += 1

        if restore_iid:
            self._work_tree.selection_set(restore_iid)

        active_unsub = self._snapshot.active_unsubmitted_count()
        parts = [f"显示 {shown} 项", f"● 未交 {active_unsub}"]
        if hidden_ignored > 0:
            parts.append(f"已忽略 {hidden_ignored}")
        if self._snapshot.last_works_refresh:
            parts.append(f"更新于 {self._snapshot.last_works_refresh[11:16]}")
        self._summary_label.configure(
            text=" · ".join(parts)
            if self._snapshot.assignments or self._snapshot.last_works_refresh
            else "点击「刷新作业」扫描当前学期作业"
        )
        self._sync_bottom_buttons()

    # ------------------------------------------------------------------
    # 选择态与按钮联动
    # ------------------------------------------------------------------
    def _selected_course(self) -> MoocCourse | None:
        sel = self._course_tree.selection()
        if not sel:
            return None
        return self._course_by_iid.get(sel[0])

    def _selected_resources(self) -> list[MoocResource]:
        """收集选中的资料文件（在文件夹模式下选中文件夹会自动展开收集其下所有文件）。"""
        if not self._organize_by_folder:
            return [
                self._flat_resource_by_iid[iid]
                for iid in self._resource_flat_tree.selection()
                if iid in self._flat_resource_by_iid
            ]

        all_course_res = self._snapshot.resources_by_course.get(self._active_course_id) or []
        collected: list[MoocResource] = []
        seen_ids: set[str] = set()
        for iid in self._resource_folder_tree.selection():
            if iid in self._tree_resource_by_iid:
                r = self._tree_resource_by_iid[iid]
                if r.data_id not in seen_ids:
                    seen_ids.add(r.data_id)
                    collected.append(r)
            elif iid in self._tree_folder_by_iid:
                fpath = self._tree_folder_by_iid[iid]
                for r in collect_resources_in_folder(all_course_res, fpath):
                    if r.data_id not in seen_ids:
                        seen_ids.add(r.data_id)
                        collected.append(r)
        return collected

    def _selected_work(self) -> MoocAssignment | None:
        sel = self._work_tree.selection()
        if not sel:
            return None
        return self._work_by_iid.get(sel[0])

    def _sync_bottom_buttons(self) -> None:
        busy = self.ctx.runner.is_running
        if self._mode == "courses":
            c = self._selected_course()
            has_c = c is not None
            self._c_open_res_btn.set_enabled(has_c and not busy)
            self._c_set_dir_btn.set_enabled(has_c)
            self._c_open_dir_btn.set_enabled(has_c)
            self._c_open_edge_btn.set_enabled(has_c and not busy)
        elif self._mode == "resources":
            course = self._find_course_by_id(self._active_course_id)
            has_course = course is not None
            sel_res = [r for r in self._selected_resources() if r.downloadable]
            all_res = [
                r
                for r in (self._snapshot.resources_by_course.get(self._active_course_id) or [])
                if r.downloadable
            ]
            self._r_dl_sel_btn.set_enabled(bool(sel_res) and not busy)
            self._r_dl_all_btn.set_enabled(bool(all_res) and not busy)
            self._r_set_dir_btn.set_enabled(has_course)
            self._r_open_dir_btn.set_enabled(has_course)
            self._r_open_edge_btn.set_enabled(has_course and not busy)
        else:
            w = self._selected_work()
            has_w = w is not None
            self._w_open_edge_btn.set_enabled(has_w and not busy)
            self._w_ignore_btn.set_enabled(has_w)
            self._w_goto_res_btn.set_enabled(has_w and self._find_course_by_id(w.course_id) is not None)
            if w is not None:
                is_ignored = w.uid in set(self._snapshot.ignored_work_uids)
                self._w_ignore_btn.set_text("恢复提醒" if is_ignored else "忽略提醒")
            else:
                self._w_ignore_btn.set_text("忽略提醒")

    # ------------------------------------------------------------------
    # 核心任务执行
    # ------------------------------------------------------------------
    def _on_primary_refresh(self) -> None:
        if self._mode == "courses":
            sem = self._semester_label_to_obj.get(self._sem_var.get())
            self._refresh_courses(semester=sem)
        elif self._mode == "resources":
            course = self._find_course_by_id(self._active_course_id)
            if course is not None:
                self._refresh_course_resources(course)
            else:
                self._refresh_courses()
        else:
            self._refresh_current_term_works(silent_auto=False)

    def _apply_courses_bundle(self, bundle: MoocCoursesBundle) -> None:
        self._snapshot = self._store.update_courses(
            semesters=bundle.semesters,
            semester_id=bundle.semester_id,
            courses=bundle.courses,
        )
        self._selected_semester_id = bundle.semester_id
        self._rebuild_semester_combo()
        self._rebuild_course_combo()
        self._update_red_dots()
        self._render_active_table()

    def _apply_works_bundle(self, bundle: MoocWorksBundle) -> None:
        snap, new_cnt = self._store.merge_assignments(
            bundle.assignments,
            semester_id=bundle.semester_id,
        )
        self._snapshot = snap
        self._update_red_dots()
        self._render_active_table()
        unsub_cnt = snap.active_unsubmitted_count()
        via = "快通道" if bundle.used_fast_path else "Edge"
        msg = (
            f"MOOC 作业扫描完成（{via} {bundle.elapsed_seconds:.1f}s，"
            f"{bundle.courses_count} 门课共 {len(bundle.assignments)} 项，● 未交 {unsub_cnt} 项）"
        )
        if new_cnt > 0:
            msg += f"，新增 {new_cnt} 项"
        self.ctx.log_local(msg, "warn" if unsub_cnt > 0 else "success")

    def _refresh_courses(self, semester: MoocSemester | None = None) -> None:
        sid = semester.section_id if semester else self._selected_semester_id
        snum = semester.semester_num if semester else ""
        sname = semester.name if semester else ""

        def _job(handle: TaskHandle) -> MoocCoursesBundle:
            with self.ctx.create_session(handle) as session:
                driver = MoocDriver(
                    session=session,
                    handle=handle,
                    headless_first=self.ctx.headless_default,
                )
                return driver.fetch_semesters_and_courses(
                    section_id=sid,
                    semester_num=snum,
                    semester_name=sname,
                )

        def _done(ok: bool, result: object, _err: str | None) -> None:
            if not ok or not isinstance(result, MoocCoursesBundle):
                return
            self._apply_courses_bundle(result)
            via = "快通道" if result.used_fast_path else "Edge"
            self.ctx.log_local(
                f"已加载「{result.semester_name}」共 {len(result.courses)} 门课（{via} {result.elapsed_seconds:.1f}s）。",
                "success",
            )

        self.ctx.run_task("刷新 MOOC 课程列表", _job, on_done=_done)

    def _refresh_course_resources(self, course: MoocCourse) -> None:
        def _job(handle: TaskHandle) -> tuple[list[MoocResource], float, bool]:
            with self.ctx.create_session(handle) as session:
                driver = MoocDriver(
                    session=session,
                    handle=handle,
                    headless_first=self.ctx.headless_default,
                )
                return driver.fetch_course_resources(course)

        def _done(ok: bool, result: object, _err: str | None) -> None:
            if not ok or not isinstance(result, tuple) or len(result) != 3:
                return
            items, elapsed, fast = result
            snap, new_cnt = self._store.merge_course_resources(course.course_id, items)
            self._snapshot = snap
            self._render_active_table()
            via = "快通道" if fast else "Edge"
            msg = f"《{course.name}》资料已更新：{len(items)} 份（{via} {elapsed:.1f}s）"
            if new_cnt > 0:
                msg += f"，新增 {new_cnt} 份"
            self.ctx.log_local(msg, "success")

        self.ctx.run_task(f"抓取资料 · {course.name[:14]}", _job, on_done=_done)

    def _refresh_current_term_works(self, silent_auto: bool = False) -> None:
        """默认始终扫描当前学期的全部课程作业。"""

        def _job(handle: TaskHandle) -> tuple[MoocCoursesBundle | None, MoocWorksBundle]:
            with self.ctx.create_session(handle) as session:
                driver = MoocDriver(
                    session=session,
                    handle=handle,
                    headless_first=self.ctx.headless_default,
                    allow_browser_fallback=not silent_auto,
                )
                default_sid = self._snapshot.default_semester_id
                default_courses = (
                    self._snapshot.courses_by_semester.get(default_sid) if default_sid else None
                )
                c_bundle: MoocCoursesBundle | None = None
                if not default_courses:
                    c_bundle = driver.fetch_semesters_and_courses()
                    default_sid = c_bundle.semester_id
                    default_courses = c_bundle.courses
                    sem_name = c_bundle.semester_name
                else:
                    sem_obj = next(
                        (s for s in self._snapshot.semesters if s.section_id == default_sid), None
                    )
                    sem_name = sem_obj.name if sem_obj else "当前学期"

                w_bundle = driver.fetch_semester_assignments(
                    courses=default_courses,
                    semester_id=default_sid,
                    semester_name=sem_name,
                )
                return c_bundle, w_bundle

        def _done(ok: bool, result: object, _err: str | None) -> None:
            if not ok or not isinstance(result, tuple) or len(result) != 2:
                return
            c_bundle, w_bundle = result
            if c_bundle is not None:
                self._apply_courses_bundle(c_bundle)
            self._apply_works_bundle(w_bundle)

        self.ctx.run_task("扫描当前学期未交作业", _job, on_done=_done)

    # ------------------------------------------------------------------
    # 资料下载区管理与文件下载
    # ------------------------------------------------------------------
    def _target_course_for_dir_action(self) -> MoocCourse | None:
        if self._mode == "courses":
            return self._selected_course()
        return self._find_course_by_id(self._active_course_id)

    def _choose_download_dir_for_current(self) -> None:
        course = self._target_course_for_dir_action()
        if course is None:
            return
        cur_dir, _ = self._get_course_download_dir(course)
        initial = str(cur_dir if cur_dir.exists() else self.ctx.export_dir)
        chosen = filedialog.askdirectory(
            title=f"为《{course.name}》选择默认下载区",
            initialdir=initial,
        )
        if not chosen:
            return
        target = Path(chosen)
        target.mkdir(parents=True, exist_ok=True)
        self._course_download_dirs[course.course_id] = str(target)
        self._save_prefs()
        self._render_active_table()
        self.ctx.log_local(f"已为《{course.name}》设置默认下载区：{target}", "success")

    def _open_download_dir_for_current(self) -> None:
        course = self._target_course_for_dir_action()
        if course is None:
            return
        target_dir, _ = self._get_course_download_dir(course)
        self.ctx.open_path_in_explorer(target_dir)

    def _open_selected_course_resources(self) -> None:
        course = self._selected_course()
        if course is not None:
            self._enter_course_resources(course)

    def _open_work_course_resources(self) -> None:
        w = self._selected_work()
        if w is None:
            return
        course = self._find_course_by_id(w.course_id)
        if course is not None:
            self._enter_course_resources(course)

    def _on_folder_tree_click(self, event: tk.Event) -> None:
        """点击文件夹整行任意非三角区域时，与点击左侧三角号一样单击展开/收起（按住 Ctrl/Shift 多选时不触发）。"""
        if not self._organize_by_folder:
            return
        # Shift (0x0001) 或 Ctrl (0x0004) 组合键用于多选文件夹批量下载，不自动展开/收起
        if int(getattr(event, "state", 0)) & 0x0005:
            return
        tree = self._resource_folder_tree
        region = tree.identify_region(event.x, event.y)
        if region not in ("tree", "cell"):
            return
        iid = tree.identify_row(event.y)
        if not iid or iid not in self._tree_folder_by_iid:
            return
        elem = str(tree.identify_element(event.x, event.y) or "").lower()
        # 左侧三角号由 Treeview 原生单击切换，跳过避免二次翻转
        if "indicator" in elem:
            return
        cur_open = bool(tree.item(iid, "open"))
        tree.item(iid, open=not cur_open)

    def _on_resource_double_click(self, _event: tk.Event | None = None) -> str | None:
        # 文件夹树模式下，文件夹已支持单击展开/收起，阻断双击原生二次翻转
        if self._organize_by_folder:
            sel = self._resource_folder_tree.selection()
            if not sel or sel[0] in self._tree_folder_by_iid:
                return "break"
            res = self._tree_resource_by_iid.get(sel[0])
        else:
            sel = self._resource_flat_tree.selection()
            res = self._flat_resource_by_iid.get(sel[0]) if sel else None

        if res is None:
            return None
        course = self._find_course_by_id(self._active_course_id)
        if course is None:
            return None
        dl_dir, _ = self._get_course_download_dir(course)
        keep_sub = bool(self._organize_by_folder)
        if res.downloadable and is_resource_downloaded(dl_dir, res, keep_subfolders=keep_sub):
            self.ctx.open_path_in_explorer(dl_dir)
            return None
        if res.downloadable and not self.ctx.runner.is_running:
            self._run_download(course, [res], skip_existing=False)
        return None

    def _download_selected_resources(self) -> None:
        course = self._find_course_by_id(self._active_course_id)
        if course is None:
            return
        selected = [r for r in self._selected_resources() if r.downloadable]
        if not selected:
            return
        # 批量下载整个文件夹时跳过已有，单文件重下则覆盖
        self._run_download(course, selected, skip_existing=(len(selected) > 1))

    def _download_all_course_resources(self) -> None:
        course = self._find_course_by_id(self._active_course_id)
        if course is None:
            return
        all_res = [
            r
            for r in (self._snapshot.resources_by_course.get(course.course_id) or [])
            if r.downloadable
        ]
        if not all_res:
            return
        self._run_download(course, all_res, skip_existing=True)

    def _run_download(
        self,
        course: MoocCourse,
        resources: list[MoocResource],
        skip_existing: bool,
    ) -> None:
        target_dir, _ = self._get_course_download_dir(course)
        keep_sub = bool(self._organize_by_folder)

        def _job(handle: TaskHandle) -> MoocDownloadSummary:
            with self.ctx.create_session(handle) as session:
                driver = MoocDriver(
                    session=session,
                    handle=handle,
                    headless_first=self.ctx.headless_default,
                )
                return driver.download_resources(
                    course_name=course.name,
                    resources=resources,
                    target_dir=target_dir,
                    keep_subfolders=keep_sub,
                    skip_existing=skip_existing,
                )

        def _done(ok: bool, result: object, _err: str | None) -> None:
            if not ok or not isinstance(result, MoocDownloadSummary):
                return
            self._render_resources_table()
            msg = (
                f"《{course.name}》下载完成：新下载 {result.downloaded} 份"
                f"（{_format_bytes(result.total_bytes)}），跳过 {result.skipped} 份"
            )
            if result.failed > 0:
                msg += f"，失败 {result.failed} 份"
            self.ctx.log_local(msg, "warn" if result.failed > 0 else "success")
            if result.errors:
                for e in result.errors[:5]:
                    self.ctx.log_local(f"下载失败详情：{e}", "error")
            if result.downloaded > 0 and messagebox.askyesno(
                "下载完成",
                f"{msg}\n\n保存位置：{result.target_dir}\n是否打开所在文件夹？",
            ):
                self.ctx.open_path_in_explorer(Path(result.target_dir))

        self.ctx.run_task(f"下载资料 · {course.name[:14]}", _job, on_done=_done)

    # ------------------------------------------------------------------
    # 作业忽略与 Edge 打开
    # ------------------------------------------------------------------
    def _toggle_ignore_selected_work(self) -> None:
        w = self._selected_work()
        if w is None:
            return
        cur_ignored = w.uid in set(self._snapshot.ignored_work_uids)
        self._snapshot = self._store.set_work_ignored(w.uid, not cur_ignored)
        self._update_red_dots()
        self._render_active_table()
        action_txt = "已恢复提醒" if cur_ignored else "已忽略提醒"
        self.ctx.log_local(f"{action_txt}：《{w.course_name}》- {w.title}", "info")

    def _open_selected_course_in_edge(self) -> None:
        c = self._selected_course()
        if c is not None and c.enter_url:
            self._open_url_in_edge(c.name, c.enter_url)

    def _open_active_course_in_edge(self) -> None:
        c = self._find_course_by_id(self._active_course_id)
        if c is not None and c.enter_url:
            self._open_url_in_edge(c.name, c.enter_url)

    def _open_selected_work_in_edge(self) -> None:
        w = self._selected_work()
        if w is None:
            return
        target = w.work_url
        if not target:
            c = self._find_course_by_id(w.course_id)
            target = c.enter_url if c else ""
        if target:
            self._open_url_in_edge(f"{w.course_name} · {w.title}", target)

    def _open_url_in_edge(self, title: str, url: str) -> None:
        def _job(handle: TaskHandle) -> None:
            with self.ctx.create_session(handle) as session:
                session.open_interactive_window(urls=[url], status_hint=f"打开：{title}")

        self.ctx.run_task(f"Edge 打开 · {title[:14]}", _job)

    def on_task_busy_changed(self, busy: bool) -> None:
        for btn in self._busy_buttons:
            btn.set_enabled(not busy)
        self._sync_bottom_buttons()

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
        for tab in self._mode_tabs.values():
            tab.apply_theme(palette)
        self._folder_toggle_btn.apply_theme(palette)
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
            "Mooc.Treeview",
            background=palette.surface,
            fieldbackground=palette.surface,
            foreground=palette.ink,
            bordercolor=palette.border,
            rowheight=30,
            font=FONTS["small"],
        )
        style.configure(
            "Mooc.Treeview.Heading",
            background=palette.surface_subtle,
            foreground=palette.ink,
            bordercolor=palette.border,
            relief="flat",
            font=FONTS["body_bold"],
            padding=(6, 7),
        )
        style.map(
            "Mooc.Treeview",
            background=[("selected", palette.surface_active)],
            foreground=[("selected", palette.ink)],
        )
        style.map(
            "Mooc.Treeview.Heading",
            background=[("active", palette.surface_active)],
        )

        for tree in (
            self._course_tree,
            self._resource_flat_tree,
            self._resource_folder_tree,
            self._work_tree,
        ):
            tree.tag_configure("normal", background=palette.surface, foreground=palette.ink)
            tree.tag_configure("folder", background=palette.surface_subtle, foreground=palette.ink, font=FONTS["body_bold"])
            tree.tag_configure("muted", background=palette.surface, foreground=palette.ink_muted)
            tree.tag_configure("done", background=palette.success_bg, foreground=palette.success)
            tree.tag_configure("new_item", background=palette.surface, foreground=palette.accent, font=FONTS["body_bold"])
            tree.tag_configure("unsub", background=palette.danger_bg, foreground=palette.danger)
            tree.tag_configure(
                "unsub_urgent",
                background=palette.danger_bg,
                foreground=palette.danger,
                font=FONTS["body_bold"],
            )


class MoocAssistantTool(BaseTool):
    tool_id = "mooc_assistant"
    name = "MOOC 助手"
    category = "sep_tools"
    summary = "按学期查看全部课程、定向下载课程资料板块、实时扫描当前学期未交作业并红点提醒"
    badge_text = "实用"
    fill_viewport = True

    def create_panel(self, parent: tk.Misc, ctx: ToolContext) -> ToolPanel:
        return MoocAssistantPanel(parent, ctx)
