"""本学期课表模型、解析器与讲座时间软冲突检测。"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from ..config import SCHEDULE_CACHE_PATH

# 国科大标准 1-13 节作息时间表（分钟数便于精确区间重叠判定）
UCAS_PERIOD_TIMES: dict[int, tuple[tuple[int, int], tuple[int, int]]] = {
    1: ((8, 30), (9, 20)),
    2: ((9, 20), (10, 10)),
    3: ((10, 30), (11, 20)),
    4: ((11, 20), (12, 10)),
    5: ((13, 30), (14, 20)),
    6: ((14, 20), (15, 10)),
    7: ((15, 30), (16, 20)),
    8: ((16, 20), (17, 10)),
    9: ((18, 10), (19, 0)),
    10: ((19, 0), (19, 50)),
    11: ((19, 50), (20, 40)),
    12: ((20, 50), (21, 40)),
    13: ((21, 40), (22, 30)),
}

_WEEKDAY_MAP: dict[str, int] = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "日": 7,
    "天": 7,
}

_SLOT_TIME_RE = re.compile(r"星期([一二三四五六日天])\s*[：:]\s*第\s*([0-9、,，\-\s]+)\s*节")
_LECTURE_DATETIME_RE = re.compile(
    r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s+(\d{1,2}):(\d{2})\s*[-~～]\s*(\d{1,2}):(\d{2})"
)


@dataclass
class CourseTimeSlot:
    """单个上课时间块（如：数学物理方法，周一第 3-4 节，周次 1..18）。"""

    course_id: str
    course_name: str
    weekday: int  # 1=周一 .. 7=周日
    periods: list[int]
    weeks: list[int] = field(default_factory=list)
    location: str = ""

    @property
    def start_minute(self) -> int:
        if not self.periods:
            return 0
        p = min(self.periods)
        h, m = UCAS_PERIOD_TIMES.get(p, ((8, 30), (9, 20)))[0]
        return h * 60 + m

    @property
    def end_minute(self) -> int:
        if not self.periods:
            return 0
        p = max(self.periods)
        h, m = UCAS_PERIOD_TIMES.get(p, ((8, 30), (9, 20)))[1]
        return h * 60 + m

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CourseTimeSlot":
        return cls(
            course_id=str(data.get("course_id", "")),
            course_name=str(data.get("course_name", "")),
            weekday=int(data.get("weekday", 1) or 1),
            periods=[int(x) for x in (data.get("periods") or [])],
            weeks=[int(x) for x in (data.get("weeks") or [])],
            location=str(data.get("location", "")),
        )


@dataclass
class TermSchedule:
    """本学期课表缓存。"""

    term_name: str = ""
    course_count: int = 0
    slots: list[CourseTimeSlot] = field(default_factory=list)
    term_start_date: str = ""  # 可选：第一周周一日期 YYYY-MM-DD（未设时使用软匹配）
    synced_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "term_name": self.term_name,
            "course_count": self.course_count,
            "slots": [s.to_dict() for s in self.slots],
            "term_start_date": self.term_start_date,
            "synced_at": self.synced_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TermSchedule":
        slots = [
            CourseTimeSlot.from_dict(s)
            for s in (data.get("slots") or [])
            if isinstance(s, dict)
        ]
        return cls(
            term_name=str(data.get("term_name", "")),
            course_count=int(data.get("course_count", 0) or 0),
            slots=slots,
            term_start_date=str(data.get("term_start_date", "")),
            synced_at=str(data.get("synced_at", "")),
        )


def parse_number_list(raw: str) -> list[int]:
    """解析 `1、2、3、4` 或 `1-4` 为升序去重整数列表。"""
    nums: set[int] = set()
    for part in re.split(r"[、,，\s]+", (raw or "").strip()):
        if not part:
            continue
        if "-" in part:
            bounds = part.split("-", 1)
            if bounds[0].isdigit() and bounds[1].isdigit():
                a, b = int(bounds[0]), int(bounds[1])
                for v in range(min(a, b), max(a, b) + 1):
                    nums.add(v)
        elif part.isdigit():
            nums.add(int(part))
    return sorted(nums)


def parse_coursetime_blocks(
    course_id: str,
    course_name: str,
    blocks: list[dict[str, str]],
) -> list[CourseTimeSlot]:
    """将 /course/coursetime/{id} 提取出的 (time_text, location, weeks_text) 块解析为结构化时间槽。"""
    slots: list[CourseTimeSlot] = []
    for blk in blocks:
        time_text = str(blk.get("time_text") or "")
        m = _SLOT_TIME_RE.search(time_text)
        if not m:
            continue
        weekday = _WEEKDAY_MAP.get(m.group(1), 0)
        periods = parse_number_list(m.group(2))
        if not weekday or not periods:
            continue
        weeks = parse_number_list(str(blk.get("weeks_text") or ""))
        slots.append(
            CourseTimeSlot(
                course_id=course_id,
                course_name=course_name,
                weekday=weekday,
                periods=periods,
                weeks=weeks,
                location=str(blk.get("location") or "").strip(),
            )
        )
    return slots


def pick_active_semester(available_terms: list[str], today: date | None = None) -> str:
    """
    根据当前日期自动从已选课程的所有学期名中选择“当前正在上课的学期”：
    - 9~1 月 -> 对应学年的 (秋)第一学期
    - 2~6 月 -> 对应学年的 (春)第二学期
    - 7~8 月 -> 对应学年的 (夏)第三学期
    若精确匹配不到则回退到最新包含对应季节或列表中的首个学期。
    """
    if not available_terms:
        return ""
    ref = today or date.today()
    y, m = ref.year, ref.month
    if m >= 9:
        ay_start, ay_end, season = y, y + 1, "秋"
    elif m == 1:
        ay_start, ay_end, season = y - 1, y, "秋"
    elif 2 <= m <= 6:
        ay_start, ay_end, season = y - 1, y, "春"
    else:
        ay_start, ay_end, season = y - 1, y, "夏"

    ay_prefix = f"{ay_start}"
    ay_suffix = f"{ay_end}"
    for term in available_terms:
        if ay_prefix in term and ay_suffix in term and season in term:
            return term
    for term in available_terms:
        if season in term and (ay_prefix in term or ay_suffix in term):
            return term
    return available_terms[0]


def detect_lecture_conflicts(
    lecture_time: str,
    schedule: TermSchedule,
) -> list[str]:
    """
    软规则检测单场讲座是否与当前课表冲突，返回冲突课程名列表（去重）。
    - 若配置了 term_start_date（第一周周一），按精确周次匹配；
    - 若未配置 term_start_date，仅匹配常规周期课程（周次数 >= 3 或未标注周次），
      自动忽略单次调休补课块（如仅第 6 周周六补课），最大限度减少误判。
    """
    if not schedule.slots:
        return []
    m = _LECTURE_DATETIME_RE.search(lecture_time or "")
    if not m:
        return []

    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    sh, sm = int(m.group(4)), int(m.group(5))
    eh, em = int(m.group(6)), int(m.group(7))
    try:
        lec_date = date(year, month, day)
    except ValueError:
        return []

    lec_weekday = lec_date.isoweekday()  # 1..7
    lec_start = sh * 60 + sm
    lec_end = eh * 60 + em
    if lec_end <= lec_start:
        return []

    lec_week: int | None = None
    if schedule.term_start_date:
        try:
            start_d = datetime.strptime(schedule.term_start_date.strip(), "%Y-%m-%d").date()
            diff_days = (lec_date - start_d).days
            if diff_days >= 0:
                lec_week = (diff_days // 7) + 1
        except ValueError:
            lec_week = None

    conflicts: list[str] = []
    seen: set[str] = set()
    for slot in schedule.slots:
        if slot.weekday != lec_weekday:
            continue
        if lec_week is not None and slot.weeks:
            if lec_week not in slot.weeks:
                continue
        elif lec_week is None and slot.weeks and len(slot.weeks) <= 2:
            # 无校历基准日期时，跳过 1~2 次临时调休/补课块，防止每周六都误判冲突
            continue

        # 区间重叠判断（严格重叠，边界相接如 12:10 与 12:10 不算冲突）
        if lec_start < slot.end_minute and slot.start_minute < lec_end:
            if slot.course_name and slot.course_name not in seen:
                seen.add(slot.course_name)
                conflicts.append(slot.course_name)
    return conflicts


class ScheduleStore:
    """持久化当前学期课表缓存。"""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else SCHEDULE_CACHE_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> TermSchedule:
        if not self.path.exists():
            return TermSchedule()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return TermSchedule.from_dict(raw)
        except Exception:
            pass
        return TermSchedule()

    def save(self, schedule: TermSchedule) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(schedule.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)
