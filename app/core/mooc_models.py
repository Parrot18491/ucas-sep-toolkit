"""国科大在线（MOOC）数据模型、路径映射、作业排序与本地缓存存储（纯逻辑）。"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import MOOC_STATE_PATH

_UNSUBMITTED_KEYWORDS: tuple[str, ...] = ("未交", "待做", "未提交", "重做", "未完成")
_REMAINING_HOURS_RE = re.compile(r"(\d+)\s*小时")
_REMAINING_MINS_RE = re.compile(r"(\d+)\s*分钟")
_REMAINING_DAYS_RE = re.compile(r"(\d+)\s*天")
_INVALID_PATH_CHARS_RE = re.compile(r'[\\/:*?"<>|\r\n]+')


def sanitize_path_segment(name: str, fallback: str = "untitled") -> str:
    """清理文件或目录名中的 Windows 非法字符，防止路径穿越。"""
    cleaned = _INVALID_PATH_CHARS_RE.sub("_", (name or "").strip())
    cleaned = cleaned.strip(". ")
    if not cleaned or cleaned in (".", ".."):
        return fallback
    return cleaned[:100]


def parse_remaining_minutes(remaining_text: str) -> int | None:
    """将「剩余528小时58分钟」或「剩余2天3小时」解析为剩余分钟数，无法解析返回 None。"""
    text = (remaining_text or "").strip()
    if not text:
        return None
    total = 0
    matched = False
    m_d = _REMAINING_DAYS_RE.search(text)
    if m_d:
        total += int(m_d.group(1)) * 1440
        matched = True
    m_h = _REMAINING_HOURS_RE.search(text)
    if m_h:
        total += int(m_h.group(1)) * 60
        matched = True
    m_m = _REMAINING_MINS_RE.search(text)
    if m_m:
        total += int(m_m.group(1))
        matched = True
    return total if matched else None


@dataclass
class MoocSemester:
    """MOOC 学期选项（对应 select[name="xq"]）。"""

    section_id: str  # "0" 表示全部学期，例如 "28" 表示 2026-2027秋季学期
    semester_num: str  # 例如 "20261"，全部学期为空串 ""
    name: str
    is_default: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MoocSemester":
        return cls(
            section_id=str(data.get("section_id", "0")),
            semester_num=str(data.get("semester_num", "")),
            name=str(data.get("name", "")),
            is_default=bool(data.get("is_default", False)),
        )


@dataclass
class MoocCourse:
    """MOOC 单门课程记录。"""

    course_id: str
    clazz_id: str
    cpi: str
    name: str
    teacher: str
    enter_url: str
    semester_id: str = ""
    semester_name: str = ""

    @property
    def uid(self) -> str:
        return f"{self.course_id}:{self.clazz_id}" if self.clazz_id else self.course_id

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MoocCourse":
        return cls(
            course_id=str(data.get("course_id", "")),
            clazz_id=str(data.get("clazz_id", "")),
            cpi=str(data.get("cpi", "")),
            name=str(data.get("name", "")),
            teacher=str(data.get("teacher", "")),
            enter_url=str(data.get("enter_url", "")),
            semester_id=str(data.get("semester_id", "")),
            semester_name=str(data.get("semester_name", "")),
        )


@dataclass
class MoocResource:
    """课程「资料」板块中的单个文件条目。"""

    data_id: str
    course_id: str
    name: str
    file_type: str = ""
    folder_path: str = ""  # 相对目录，如 "作业答案" 或 "第一章/讲义"，根目录为空串
    size_text: str = ""
    creator: str = ""
    upload_time: str = ""
    downloadable: bool = True
    download_url: str = ""
    is_new: bool = False

    @property
    def uid(self) -> str:
        return f"{self.course_id}:{self.data_id}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MoocResource":
        return cls(
            data_id=str(data.get("data_id", "")),
            course_id=str(data.get("course_id", "")),
            name=str(data.get("name", "")),
            file_type=str(data.get("file_type", "")),
            folder_path=str(data.get("folder_path", "")),
            size_text=str(data.get("size_text", "")),
            creator=str(data.get("creator", "")),
            upload_time=str(data.get("upload_time", "")),
            downloadable=bool(data.get("downloadable", True)),
            download_url=str(data.get("download_url", "")),
            is_new=bool(data.get("is_new", False)),
        )


@dataclass
class MoocAssignment:
    """课程「作业」板块中的单条作业记录。"""

    work_id: str
    course_id: str
    course_name: str
    title: str
    status: str
    remaining_time: str = ""
    work_url: str = ""
    semester_id: str = ""
    is_new: bool = False

    @property
    def uid(self) -> str:
        key = self.work_id or self.title
        return f"{self.course_id}:{key}"

    @property
    def is_unsubmitted(self) -> bool:
        st = (self.status or "").strip()
        return any(k in st for k in _UNSUBMITTED_KEYWORDS)

    @property
    def remaining_minutes(self) -> int | None:
        return parse_remaining_minutes(self.remaining_time)

    @property
    def is_urgent(self) -> bool:
        """未交且存在有效倒计时（正在进行中）。"""
        return self.is_unsubmitted and self.remaining_minutes is not None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MoocAssignment":
        return cls(
            work_id=str(data.get("work_id", "")),
            course_id=str(data.get("course_id", "")),
            course_name=str(data.get("course_name", "")),
            title=str(data.get("title", "")),
            status=str(data.get("status", "")),
            remaining_time=str(data.get("remaining_time", "")),
            work_url=str(data.get("work_url", "")),
            semester_id=str(data.get("semester_id", "")),
            is_new=bool(data.get("is_new", False)),
        )


def build_local_resource_path(
    base_dir: Path,
    resource: MoocResource,
    keep_subfolders: bool = True,
) -> Path:
    """计算资料条目对应的本地目标保存路径。"""
    target_dir = Path(base_dir)
    if keep_subfolders and resource.folder_path:
        for seg in re.split(r"[\\/]+", resource.folder_path.strip()):
            seg = seg.strip()
            if seg:
                target_dir = target_dir / sanitize_path_segment(seg, fallback="folder")

    filename = sanitize_path_segment(resource.name, fallback=f"file_{resource.data_id}")
    # 若文件名无后缀但 file_type 是常见扩展名，自动补全
    ft = (resource.file_type or "").strip().lower()
    if ft and ft not in ("afolder", "url", "unknown") and "." not in filename:
        filename = f"{filename}.{ft}"
    return target_dir / filename


def is_resource_downloaded(
    base_dir: Path,
    resource: MoocResource,
    keep_subfolders: bool = True,
) -> bool:
    """判断资料文件是否已存在于指定下载区。"""
    path = build_local_resource_path(base_dir, resource, keep_subfolders=keep_subfolders)
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def collect_resources_in_folder(
    resources: list[MoocResource],
    folder_path: str,
) -> list[MoocResource]:
    """收集指定云端文件夹（含子文件夹）下的全部资料条目。"""
    prefix = (folder_path or "").strip("/")
    if not prefix:
        return list(resources)
    prefix_slash = prefix + "/"
    return [
        r
        for r in resources
        if (r.folder_path or "").strip("/") == prefix
        or (r.folder_path or "").strip("/").startswith(prefix_slash)
    ]


def build_folder_index(
    resources: list[MoocResource],
) -> tuple[dict[str, list[str]], dict[str, list[MoocResource]]]:
    """
    将扁平资料列表还原为完整文件夹层级索引：
    - child_folders[parent_path] = [子文件夹完整相对路径, ...]（保持首次出现顺序）
    - files_in_folder[folder_path] = [直接位于该目录的文件列表]
    根目录键为空字符串 ""。
    """
    child_folders: dict[str, list[str]] = {"": []}
    files_in_folder: dict[str, list[MoocResource]] = {"": []}

    for res in resources:
        norm_path = "/".join(seg.strip() for seg in re.split(r"[\\/]+", res.folder_path or "") if seg.strip())
        if norm_path:
            parts = norm_path.split("/")
            parent = ""
            for seg in parts:
                cur = f"{parent}/{seg}" if parent else seg
                children = child_folders.setdefault(parent, [])
                if cur not in children:
                    children.append(cur)
                child_folders.setdefault(cur, [])
                files_in_folder.setdefault(cur, [])
                parent = cur
        files_in_folder.setdefault(norm_path, []).append(res)

    return child_folders, files_in_folder


def sort_assignments_for_display(
    assignments: list[MoocAssignment],
    ignored_uids: set[str],
) -> list[MoocAssignment]:
    """
    作业展示排序：
    1. 未忽略的「未交（有倒计时）」最优先，按剩余时间升序（越快截止越靠前）；
    2. 未忽略的「未交（无倒计时/可能已截止或分组项）」次之；
    3. 已忽略的未交项；
    4. 已提交（待批阅 / 已完成等）。
    """

    def _sort_key(a: MoocAssignment) -> tuple[int, int, str, str]:
        ignored = a.uid in ignored_uids
        if a.is_unsubmitted and not ignored:
            rem = a.remaining_minutes
            if rem is not None:
                return (0, rem, a.course_name, a.title)
            return (1, 10**9, a.course_name, a.title)
        if a.is_unsubmitted and ignored:
            return (2, 10**9, a.course_name, a.title)
        return (3, 10**9, a.course_name, a.title)

    return sorted(assignments, key=_sort_key)


@dataclass
class MoocStateSnapshot:
    semesters: list[MoocSemester] = field(default_factory=list)
    default_semester_id: str = ""
    courses_by_semester: dict[str, list[MoocCourse]] = field(default_factory=dict)
    resources_by_course: dict[str, list[MoocResource]] = field(default_factory=dict)
    resources_fetched_at: dict[str, str] = field(default_factory=dict)
    assignments: list[MoocAssignment] = field(default_factory=list)
    assignments_semester_id: str = ""
    seen_resource_uids: list[str] = field(default_factory=list)
    seen_work_uids: list[str] = field(default_factory=list)
    ignored_work_uids: list[str] = field(default_factory=list)
    last_courses_refresh: str = ""
    last_works_refresh: str = ""

    def active_unsubmitted_count(self, course_id: str | None = None) -> int:
        ignored = set(self.ignored_work_uids)
        cnt = 0
        for w in self.assignments:
            if course_id and w.course_id != course_id:
                continue
            if w.is_unsubmitted and w.uid not in ignored:
                cnt += 1
        return cnt

    def unsubmitted_count_by_course(self) -> dict[str, int]:
        ignored = set(self.ignored_work_uids)
        counts: dict[str, int] = {}
        for w in self.assignments:
            if w.is_unsubmitted and w.uid not in ignored:
                counts[w.course_id] = counts.get(w.course_id, 0) + 1
        return counts


class MoocStateStore:
    """持久化 MOOC 学期课程、资料清单、作业状态与忽略列表（原子写入，向后兼容）。"""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else MOOC_STATE_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> MoocStateSnapshot:
        if not self.path.exists():
            return MoocStateSnapshot()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return MoocStateSnapshot()

            semesters = [
                MoocSemester.from_dict(x)
                for x in (raw.get("semesters") or [])
                if isinstance(x, dict)
            ]
            courses_by_sem: dict[str, list[MoocCourse]] = {}
            raw_c_map = raw.get("courses_by_semester")
            if isinstance(raw_c_map, dict):
                for sid, clist in raw_c_map.items():
                    if isinstance(clist, list):
                        courses_by_sem[str(sid)] = [
                            MoocCourse.from_dict(c) for c in clist if isinstance(c, dict)
                        ]

            res_by_course: dict[str, list[MoocResource]] = {}
            raw_r_map = raw.get("resources_by_course")
            if isinstance(raw_r_map, dict):
                for cid, rlist in raw_r_map.items():
                    if isinstance(rlist, list):
                        res_by_course[str(cid)] = [
                            MoocResource.from_dict(r) for r in rlist if isinstance(r, dict)
                        ]

            res_fetched_at = raw.get("resources_fetched_at")
            if not isinstance(res_fetched_at, dict):
                res_fetched_at = {}

            assignments = [
                MoocAssignment.from_dict(x)
                for x in (raw.get("assignments") or [])
                if isinstance(x, dict)
            ]

            return MoocStateSnapshot(
                semesters=semesters,
                default_semester_id=str(raw.get("default_semester_id", "")),
                courses_by_semester=courses_by_sem,
                resources_by_course=res_by_course,
                resources_fetched_at={str(k): str(v) for k, v in res_fetched_at.items()},
                assignments=assignments,
                assignments_semester_id=str(raw.get("assignments_semester_id", "")),
                seen_resource_uids=[str(x) for x in (raw.get("seen_resource_uids") or []) if x],
                seen_work_uids=[str(x) for x in (raw.get("seen_work_uids") or []) if x],
                ignored_work_uids=[str(x) for x in (raw.get("ignored_work_uids") or []) if x],
                last_courses_refresh=str(raw.get("last_courses_refresh", "")),
                last_works_refresh=str(raw.get("last_works_refresh", "")),
            )
        except Exception:
            return MoocStateSnapshot()

    def save(self, snapshot: MoocStateSnapshot) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "semesters": [s.to_dict() for s in snapshot.semesters],
            "default_semester_id": snapshot.default_semester_id,
            "courses_by_semester": {
                sid: [c.to_dict() for c in clist]
                for sid, clist in snapshot.courses_by_semester.items()
            },
            "resources_by_course": {
                cid: [r.to_dict() for r in rlist]
                for cid, rlist in snapshot.resources_by_course.items()
            },
            "resources_fetched_at": snapshot.resources_fetched_at,
            "assignments": [a.to_dict() for a in snapshot.assignments],
            "assignments_semester_id": snapshot.assignments_semester_id,
            "seen_resource_uids": snapshot.seen_resource_uids,
            "seen_work_uids": snapshot.seen_work_uids,
            "ignored_work_uids": snapshot.ignored_work_uids,
            "last_courses_refresh": snapshot.last_courses_refresh,
            "last_works_refresh": snapshot.last_works_refresh,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def update_courses(
        self,
        semesters: list[MoocSemester],
        semester_id: str,
        courses: list[MoocCourse],
    ) -> MoocStateSnapshot:
        snap = self.load()
        if semesters:
            snap.semesters = semesters
            default_sem = next((s for s in semesters if s.is_default), None)
            if default_sem is not None:
                snap.default_semester_id = default_sem.section_id
        snap.courses_by_semester[str(semester_id)] = courses
        snap.last_courses_refresh = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.save(snap)
        return snap

    def merge_course_resources(
        self,
        course_id: str,
        fresh: list[MoocResource],
    ) -> tuple[MoocStateSnapshot, int]:
        """更新某门课的资料缓存，并与该课历史快照对比标记新增资料。"""
        snap = self.load()
        prev_seen = set(snap.seen_resource_uids)
        course_prefix = f"{course_id}:"
        has_course_baseline = any(uid.startswith(course_prefix) for uid in prev_seen)

        new_count = 0
        for item in fresh:
            if has_course_baseline and item.uid not in prev_seen:
                item.is_new = True
                new_count += 1
            else:
                item.is_new = False
            prev_seen.add(item.uid)

        snap.seen_resource_uids = sorted(prev_seen)
        snap.resources_by_course[str(course_id)] = fresh
        snap.resources_fetched_at[str(course_id)] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.save(snap)
        return snap, new_count

    def merge_assignments(
        self,
        fresh: list[MoocAssignment],
        semester_id: str,
    ) -> tuple[MoocStateSnapshot, int]:
        """更新作业列表，并与上次缓存对比标记新发布作业（只按 uid 对比，不因倒计时误报）。"""
        snap = self.load()
        prev_seen = set(snap.seen_work_uids)
        has_baseline = len(prev_seen) > 0

        new_count = 0
        for item in fresh:
            if has_baseline and item.uid not in prev_seen:
                item.is_new = True
                new_count += 1
            else:
                item.is_new = False
            prev_seen.add(item.uid)

        snap.seen_work_uids = sorted(prev_seen)
        snap.assignments = fresh
        snap.assignments_semester_id = str(semester_id)
        snap.last_works_refresh = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.save(snap)
        return snap, new_count

    def set_work_ignored(self, work_uid: str, ignored: bool) -> MoocStateSnapshot:
        snap = self.load()
        cur = set(snap.ignored_work_uids)
        if ignored:
            cur.add(work_uid)
        else:
            cur.discard(work_uid)
        snap.ignored_work_uids = sorted(cur)
        self.save(snap)
        return snap
