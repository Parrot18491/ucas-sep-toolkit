"""讲座数据模型、状态解析、专题/关键词筛选、本地快照及 ICS 日历导出。"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import LECTURE_STATE_PATH

CAMPUS_CHOICES: tuple[str, ...] = (
    "全部校区",
    "玉泉路",
    "雁栖湖",
    "中关村",
    "奥运村",
)

AUDIENCE_CHOICES: tuple[str, ...] = (
    "全部",
    "本科生",
    "全校学生",
    "全校研究生",
)

CATEGORY_LABELS: dict[str, str] = {
    "frontier": "科学前沿讲座",
    "humanities": "人文讲座",
}

_RESERVE_RANGE_RE = re.compile(
    r"预约时间[：:]\s*(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})\s*[~～\-—至]\s*(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})"
)
_ID_FROM_HREF_RE = re.compile(r"/subject/(\d+)/(?:view|humanityView)")
_LECTURE_TIME_RE = re.compile(
    r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s+(\d{1,2}):(\d{2})\s*[-~～]\s*(\d{1,2}):(\d{2})"
)


@dataclass
class LectureItem:
    """教务系统单条讲座记录（对应 9 列表格字段）。"""

    lecture_id: str
    category: str  # "frontier" | "humanities"
    topic: str
    title: str
    hours: str
    location: str
    lecture_time: str
    audience: str
    speaker: str
    department: str
    status_kind: str  # "open" | "upcoming" | "exempt" | "closed" | "unknown"
    status_text: str
    raw_action_text: str = ""
    reserve_start: str = ""  # "YYYY-MM-DD HH:MM"
    reserve_end: str = ""    # "YYYY-MM-DD HH:MM"
    detail_url: str = ""
    list_url: str = ""
    page_num: int = 1
    is_new: bool = False

    @property
    def uid(self) -> str:
        return f"{self.category}:{self.lecture_id}"

    @property
    def category_label(self) -> str:
        return CATEGORY_LABELS.get(self.category, self.category)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LectureItem":
        return cls(
            lecture_id=str(data.get("lecture_id", "")),
            category=str(data.get("category", "frontier")),
            topic=str(data.get("topic", "")),
            title=str(data.get("title", "")),
            hours=str(data.get("hours", "")),
            location=str(data.get("location", "")),
            lecture_time=str(data.get("lecture_time", "")),
            audience=str(data.get("audience", "")),
            speaker=str(data.get("speaker", "")),
            department=str(data.get("department", "")),
            status_kind=str(data.get("status_kind", "unknown")),
            status_text=str(data.get("status_text", "")),
            raw_action_text=str(data.get("raw_action_text", "")),
            reserve_start=str(data.get("reserve_start", "")),
            reserve_end=str(data.get("reserve_end", "")),
            detail_url=str(data.get("detail_url", "")),
            list_url=str(data.get("list_url", "")),
            page_num=int(data.get("page_num", 1) or 1),
            is_new=bool(data.get("is_new", False)),
        )


@dataclass
class ScheduledReservation:
    """用户明确指定的到点单次自动预约计划。"""

    uid: str
    lecture_id: str
    category: str
    topic: str
    title: str
    lecture_time: str
    location: str
    list_url: str
    detail_url: str
    page_num: int
    trigger_at: str  # "YYYY-MM-DD HH:MM:SS"
    state: str = "waiting"  # waiting | prechecked | running | done | needs_manual | failed
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ScheduledReservation":
        return cls(
            uid=str(data.get("uid", "")),
            lecture_id=str(data.get("lecture_id", "")),
            category=str(data.get("category", "frontier")),
            topic=str(data.get("topic", "")),
            title=str(data.get("title", "")),
            lecture_time=str(data.get("lecture_time", "")),
            location=str(data.get("location", "")),
            list_url=str(data.get("list_url", "")),
            detail_url=str(data.get("detail_url", "")),
            page_num=int(data.get("page_num", 1) or 1),
            trigger_at=str(data.get("trigger_at", "")),
            state=str(data.get("state", "waiting")),
            note=str(data.get("note", "")),
        )


@dataclass
class LectureFilter:
    """讲座多维筛选条件。"""

    category: str = "all"  # all | frontier | humanities
    topic: str = "全部专题"
    keywords: str = ""
    exclude_keywords: str = ""
    campus: str = "全部校区"
    audience: str = "全部"
    hide_closed: bool = True
    only_reservable: bool = False


def extract_lecture_id(detail_href: str, fallback_key: str = "") -> str:
    """从 /subject/7288/humanityView 等详情链接提取稳定讲座 ID。"""
    m = _ID_FROM_HREF_RE.search(detail_href or "")
    if m:
        return m.group(1)
    digest = hashlib.sha1((fallback_key or detail_href or "unknown").encode("utf-8")).hexdigest()
    return digest[:10]


def parse_action_cell(action_text: str, has_sign_link: bool) -> tuple[str, str, str, str]:
    """
    解析操作区单元格，返回 (status_kind, status_text, reserve_start, reserve_end)。
    """
    cleaned = re.sub(r"\s+", " ", (action_text or "")).strip()
    cleaned_no_view = cleaned.replace("查看详情", "").strip()

    if has_sign_link or re.search(r"(^|\s)报名(\s|$)", cleaned_no_view):
        return "open", "可报名", "", ""

    m_range = _RESERVE_RANGE_RE.search(cleaned_no_view)
    if m_range:
        start_s = re.sub(r"\s+", " ", m_range.group(1)).strip()
        end_s = re.sub(r"\s+", " ", m_range.group(2)).strip()
        short_start = start_s[5:] if len(start_s) >= 16 else start_s
        return "upcoming", f"待开放 {short_start}", start_s, end_s

    if "无需报名" in cleaned_no_view:
        if "已结束" in cleaned_no_view:
            return "closed", "无需报名 · 已结束", "", ""
        return "exempt", "无需报名", "", ""

    if "已报名" in cleaned_no_view or "已预约" in cleaned_no_view:
        return "exempt", "已预约", "", ""

    if "预约已结束" in cleaned_no_view or "已结束" in cleaned_no_view or "已满" in cleaned_no_view:
        return "closed", cleaned_no_view or "预约已结束", "", ""

    return "unknown", cleaned_no_view or "已发布", "", ""


def split_keywords(raw: str) -> list[str]:
    """按中英文逗号、分号、顿号或空白拆分关键词。"""
    if not raw:
        return []
    parts = re.split(r"[,，;；、\s]+", raw.strip())
    return [p.lower() for p in parts if p]


def collect_topics(items: list[LectureItem], category: str = "all") -> list[str]:
    """收集去重后的专题列表，保持抓取顺序（最新专题靠前）。"""
    seen: set[str] = set()
    topics: list[str] = []
    for item in items:
        if category != "all" and item.category != category:
            continue
        t = (item.topic or "").strip()
        if t and t not in seen:
            seen.add(t)
            topics.append(t)
    return topics


def filter_lectures(items: list[LectureItem], flt: LectureFilter) -> list[LectureItem]:
    """按类别、专题、感兴趣关键词、排除词、校区、面向对象与状态过滤讲座。"""
    inc_kws = split_keywords(flt.keywords)
    exc_kws = split_keywords(flt.exclude_keywords)

    result: list[LectureItem] = []
    for item in items:
        if flt.category != "all" and item.category != flt.category:
            continue
        if flt.topic and flt.topic != "全部专题" and item.topic != flt.topic:
            continue
        if flt.hide_closed and item.status_kind == "closed":
            continue
        if flt.only_reservable and item.status_kind not in ("open", "upcoming"):
            continue
        if flt.campus and flt.campus != "全部校区":
            if flt.campus not in item.location and flt.campus not in item.title:
                continue
        if flt.audience and flt.audience != "全部":
            aud = item.audience or ""
            if flt.audience == "本科生":
                # 面向对象含“本科生”或“全校学生”均对本科生开放
                if "本科" not in aud and "全校学生" not in aud:
                    continue
            elif flt.audience not in aud:
                continue

        haystack = " ".join(
            [item.topic, item.title, item.speaker, item.department, item.location]
        ).lower()
        if inc_kws and not any(kw in haystack for kw in inc_kws):
            continue
        if exc_kws and any(kw in haystack for kw in exc_kws):
            continue

        result.append(item)
    return result


def parse_trigger_datetime(text: str) -> datetime | None:
    """解析预约时间字符串为 datetime（支持 YYYY-MM-DD HH:MM 或 HH:MM:SS）。"""
    s = re.sub(r"\s+", " ", (text or "")).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _escape_ics_text(text: str) -> str:
    return (
        (text or "")
        .replace("\\", "\\\\")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )


def build_lecture_ics(item: LectureItem) -> str:
    """为单场讲座生成标准 RFC 5545 `.ics` 日历文件内容（附 30 分钟提前提醒）。"""
    m = _LECTURE_TIME_RE.search(item.lecture_time or "")
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        sh, sm = int(m.group(4)), int(m.group(5))
        eh, em = int(m.group(6)), int(m.group(7))
        dt_start = datetime(year, month, day, sh, sm)
        dt_end = datetime(year, month, day, eh, em)
    else:
        dt_start = datetime.now().replace(second=0, microsecond=0)
        dt_end = dt_start

    now_stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    uid = f"ucas-lecture-{item.category}-{item.lecture_id}@sep-toolkit"
    summary = _escape_ics_text(f"[{item.category_label}] {item.title}")
    location = _escape_ics_text(item.location)
    desc_lines = [
        f"专题：{item.topic}",
        f"主讲人：{item.speaker or '见详情'}",
        f"部门：{item.department}",
        f"学时：{item.hours}",
        f"面向对象：{item.audience}",
    ]
    if item.detail_url:
        desc_lines.append(f"详情：{item.detail_url}")
    description = _escape_ics_text("\n".join(desc_lines))

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//UCAS SEP Toolkit//Lecture Assistant//CN",
        "CALSCALE:GREGORIAN",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{now_stamp}",
        f"DTSTART;TZID=Asia/Shanghai:{dt_start.strftime('%Y%m%dT%H%M%S')}",
        f"DTEND;TZID=Asia/Shanghai:{dt_end.strftime('%Y%m%dT%H%M%S')}",
        f"SUMMARY:{summary}",
        f"LOCATION:{location}",
        f"DESCRIPTION:{description}",
        "BEGIN:VALARM",
        "TRIGGER:-PT30M",
        "ACTION:DISPLAY",
        f"DESCRIPTION:讲座即将开始：{summary}",
        "END:VALARM",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(lines) + "\r\n"


@dataclass
class LectureStateSnapshot:
    seen_ids: list[str] = field(default_factory=list)
    lectures: list[LectureItem] = field(default_factory=list)
    scheduled: list[ScheduledReservation] = field(default_factory=list)
    detail_cache: dict[str, dict[str, Any]] = field(default_factory=dict)
    frontier_stat: str = ""
    humanities_stat: str = ""
    stats_fetched_at: str = ""
    last_refresh: str = ""


class LectureStateStore:
    """持久化讲座历史快照（支持增量早停合并、详情缓存与定时预约队列）。"""

    DETAIL_TTL_SECONDS = 24 * 3600
    STATS_TTL_SECONDS = 6 * 3600
    MAX_ITEMS_PER_CATEGORY = 150

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else LECTURE_STATE_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> LectureStateSnapshot:
        if not self.path.exists():
            return LectureStateSnapshot()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return LectureStateSnapshot()
            lectures = [
                LectureItem.from_dict(x)
                for x in (raw.get("lectures") or [])
                if isinstance(x, dict)
            ]
            scheduled = [
                ScheduledReservation.from_dict(x)
                for x in (raw.get("scheduled") or [])
                if isinstance(x, dict)
            ]
            seen_ids = [str(x) for x in (raw.get("seen_ids") or []) if x]
            detail_cache = raw.get("detail_cache")
            if not isinstance(detail_cache, dict):
                detail_cache = {}
            return LectureStateSnapshot(
                seen_ids=seen_ids,
                lectures=lectures,
                scheduled=scheduled,
                detail_cache=detail_cache,
                frontier_stat=str(raw.get("frontier_stat", "")),
                humanities_stat=str(raw.get("humanities_stat", "")),
                stats_fetched_at=str(raw.get("stats_fetched_at", "")),
                last_refresh=str(raw.get("last_refresh", "")),
            )
        except Exception:
            return LectureStateSnapshot()

    def save(self, snapshot: LectureStateSnapshot) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "seen_ids": snapshot.seen_ids,
            "lectures": [x.to_dict() for x in snapshot.lectures],
            "scheduled": [x.to_dict() for x in snapshot.scheduled],
            "detail_cache": snapshot.detail_cache,
            "frontier_stat": snapshot.frontier_stat,
            "humanities_stat": snapshot.humanities_stat,
            "stats_fetched_at": snapshot.stats_fetched_at,
            "last_refresh": snapshot.last_refresh,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def stats_need_refresh(self, snapshot: LectureStateSnapshot | None = None) -> bool:
        """判断有效听讲统计是否需要重新抓取（为空或超过 6 小时）。"""
        snap = snapshot or self.load()
        if not snap.frontier_stat and not snap.humanities_stat:
            return True
        if not snap.stats_fetched_at:
            return True
        dt = parse_trigger_datetime(snap.stats_fetched_at)
        if dt is None:
            return True
        return (datetime.now() - dt).total_seconds() >= self.STATS_TTL_SECONDS

    def get_cached_detail(
        self,
        uid: str,
        max_age_seconds: int | None = None,
    ) -> dict[str, str] | None:
        """读取未过期的本地讲座详情缓存，命中时实现 0ms 秒开。"""
        snap = self.load()
        entry = snap.detail_cache.get(uid)
        if not isinstance(entry, dict):
            return None
        fields = entry.get("fields")
        if not isinstance(fields, dict) or not fields:
            return None
        fetched_at = parse_trigger_datetime(str(entry.get("fetched_at", "")))
        ttl = self.DETAIL_TTL_SECONDS if max_age_seconds is None else max_age_seconds
        if fetched_at is None or (datetime.now() - fetched_at).total_seconds() > ttl:
            return None
        return {str(k): str(v) for k, v in fields.items()}

    def save_cached_detail(self, uid: str, detail: dict[str, str]) -> None:
        """将单场讲座详情写入本地缓存（自动裁剪超量旧缓存）。"""
        if not uid or not detail:
            return
        snap = self.load()
        snap.detail_cache[uid] = {
            "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "fields": {str(k): str(v) for k, v in detail.items()},
        }
        # 控制缓存体积，保留最新 200 条详情
        if len(snap.detail_cache) > 200:
            ordered = sorted(
                snap.detail_cache.items(),
                key=lambda kv: str((kv[1] or {}).get("fetched_at", "")),
                reverse=True,
            )
            snap.detail_cache = dict(ordered[:200])
        self.save(snap)

    def merge_fresh_lectures(
        self,
        fresh: list[LectureItem],
        frontier_stat: str = "",
        humanities_stat: str = "",
        incremental: bool = False,
        refreshed_categories: set[str] | None = None,
        stats_refreshed: bool = False,
    ) -> tuple[LectureStateSnapshot, int]:
        """
        将最新抓取到的讲座与历史缓存合并：
        - 首次拉取（seen_ids 为空）建立基线，不全部标新；
        - incremental=True 时，新拉到的头部页置前并覆盖最新状态，同时保留本地缓存中更早的讲座不丢失；
        - incremental=False（全量刷新）时，用最新抓取结果完整替换本次刷新的类别。
        """
        prev = self.load()
        prev_seen = set(prev.seen_ids)
        has_baseline = len(prev_seen) > 0
        touched_cats = (
            set(refreshed_categories)
            if refreshed_categories is not None
            else {x.category for x in fresh}
        )

        new_count = 0
        fresh_by_cat: dict[str, list[LectureItem]] = {}
        fresh_uids: set[str] = set()
        for item in fresh:
            if has_baseline and item.uid not in prev_seen:
                item.is_new = True
                new_count += 1
            else:
                item.is_new = False
            prev_seen.add(item.uid)
            fresh_uids.add(item.uid)
            fresh_by_cat.setdefault(item.category, []).append(item)

        merged: list[LectureItem] = []
        # 1. 先放入本次刷新到的类别数据
        for cat in ("humanities", "frontier"):
            if cat not in touched_cats:
                continue
            cat_list = list(fresh_by_cat.get(cat, []))
            if incremental:
                for old_item in prev.lectures:
                    if old_item.category == cat and old_item.uid not in fresh_uids:
                        old_copy = LectureItem.from_dict(old_item.to_dict())
                        old_copy.is_new = False
                        cat_list.append(old_copy)
            merged.extend(cat_list[: self.MAX_ITEMS_PER_CATEGORY])

        # 2. 保留本次未刷新的其他类别缓存
        for old_item in prev.lectures:
            if old_item.category not in touched_cats:
                merged.append(old_item)

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        updated = LectureStateSnapshot(
            seen_ids=sorted(prev_seen),
            lectures=merged,
            scheduled=prev.scheduled,
            detail_cache=prev.detail_cache,
            frontier_stat=frontier_stat or prev.frontier_stat,
            humanities_stat=humanities_stat or prev.humanities_stat,
            stats_fetched_at=now_str if (stats_refreshed or frontier_stat or humanities_stat) else prev.stats_fetched_at,
            last_refresh=now_str,
        )
        self.save(updated)
        return updated, new_count
