"""全局配置与路径常量（不保存任何明文账号密码）。"""

from __future__ import annotations

from pathlib import Path

APP_NAME = "SEP 工具箱"
APP_EN_NAME = "SEP TOOLKIT"
APP_SUBTITLE = "UCAS 实用效率工具包"
APP_VERSION = "0.1.0"

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
BROWSER_PROFILE_DIR = DATA_DIR / "edge_profile"
COOKIES_SNAPSHOT_PATH = DATA_DIR / "cookies_snapshot.json"
LECTURE_STATE_PATH = DATA_DIR / "lectures_state.json"
SCHEDULE_CACHE_PATH = DATA_DIR / "schedule_cache.json"
MOOC_STATE_PATH = DATA_DIR / "mooc_state.json"
SETTINGS_PATH = DATA_DIR / "settings.json"
DEFAULT_EXPORT_DIR = DATA_DIR / "exports"

# 确保运行目录存在
for _dir in (DATA_DIR, BROWSER_PROFILE_DIR, DEFAULT_EXPORT_DIR):
    _dir.mkdir(parents=True, exist_ok=True)

# UCAS SEP 及相关子系统入口
SEP_HOME_URL = "https://sep.ucas.ac.cn/"
SEP_CARD_URL = "https://sep.ucas.ac.cn/sepCard/card"
SEP_BULLETIN_API = "https://sep.ucas.ac.cn/sepCardData/data/sep_bulletin"
SEP_TRANSCRIPT_CARD_API = "https://sep.ucas.ac.cn/sepCardData/data/card_transcript"

SEP_JWXK_SSO_URL = "https://sep.ucas.ac.cn/portal/site/524/2412"
SEP_MOOC_SSO_URL = "https://sep.ucas.ac.cn/portal/site/441/2142"

JWXK_HOME_URL = "https://jwxk.ucas.ac.cn/"
JWXK_SELECTED_COURSE_URL = "https://jwxk.ucas.ac.cn/courseManage/selectedCourse"
JWXK_FRONTIER_LECTURE_URL = "https://jwxk.ucas.ac.cn/subject/lecture"
JWXK_FRONTIER_STUDENT_URL = "https://jwxk.ucas.ac.cn/subject/student"
JWXK_HUMANITIES_LECTURE_URL = "https://jwxk.ucas.ac.cn/subject/humanityLecture"
JWXK_HUMANITIES_STUDENT_URL = "https://jwxk.ucas.ac.cn/subject/humanityStudent"
MOOC_PORTAL_URL = "https://mooc.ucas.edu.cn/portal"
MOOC_COURSE_LIST_PAGE = "https://mooc.ucas.edu.cn/fyportal/courselist/course?version=1"
MOOC_COURSE_LIST_API = (
    "https://mooc.ucas.edu.cn/fyportal/courselist/getStudyCourse"
    "?sectionId={section_id}&semesterNum={semester_num}"
    "&coursesource=0&coursename=&searchkkstatus=0&belongSchoolId=0"
)
BKKCPJ_BASE_URL = "https://bkkcpj.ucas.ac.cn/"
BKKCPJ_LIST_URL = "https://bkkcpj.ucas.ac.cn/#/myCoursePoll/page"
