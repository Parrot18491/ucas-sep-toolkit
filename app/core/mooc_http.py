"""国科大在线（mooc.ucas.edu.cn）纯 HTTP 快通道客户端与 HTML 解析器。"""

from __future__ import annotations

import re
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from ..config import (
    COOKIES_SNAPSHOT_PATH,
    MOOC_COURSE_LIST_API,
    MOOC_COURSE_LIST_PAGE,
    SEP_MOOC_SSO_URL,
)
from .jwxk_http import (
    load_cookies_into_session,
    merge_session_cookies_to_snapshot,
)
from .mooc_models import MoocAssignment, MoocCourse, MoocResource, MoocSemester

_DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
)
_JS_REDIRECT_RE = re.compile(
    r"""(?:location\.href|window\.location|location\.replace)\s*(?:=|\()\s*['"]([^'"]+)['"]""",
    re.IGNORECASE,
)


class MoocSessionExpiredError(RuntimeError):
    """MOOC 会话失效或尚未通过 SEP 单点登录，需回退 Edge 续期。"""


@dataclass(frozen=True)
class CoursePageContext:
    """进入单门课程后提取到的接口访问上下文。"""

    base_url: str
    course_id: str
    clazz_id: str
    cpi: str
    enc: str
    work_enc: str


def _make_soup(html: str) -> BeautifulSoup:
    try:
        return BeautifulSoup(html or "", "lxml")
    except Exception:
        return BeautifulSoup(html or "", "html.parser")


def _clean_text(raw: str) -> str:
    return re.sub(r"\s+", " ", str(raw or "")).strip()


def is_mooc_response_valid(url: str, status_code: int, html: str) -> bool:
    """判断 MOOC HTTP 响应是否为有效已登录页面。"""
    if status_code < 200 or status_code >= 400:
        return False
    u = (url or "").lower()
    if any(
        bad_url in u
        for bad_url in (
            "passport.mooc.ucas.edu.cn",
            "passport2.chaoxing.com",
            "sep.ucas.ac.cn/slogin",
            "/login",
        )
    ):
        return False
    if "sep.ucas.ac.cn" in u and "/portal/" not in u:
        return False
    snippet = (html or "")[:3000]
    for bad_txt in ("请先登录", "账号登录", "会话已失效", "重新登录", "用户登录"):
        if bad_txt in snippet and "w_couritem" not in snippet and "dataBody_td" not in snippet:
            return False
    return True


def parse_semesters_html(html: str) -> list[MoocSemester]:
    """解析 /fyportal/courselist/course?version=1 中的学期下拉选项。"""
    soup = _make_soup(html)
    # 优先取学生课程区 #stukc 内的 select[name="xq"]
    sel = soup.select_one('#stukc select[name="xq"]') or soup.select_one('select[name="xq"]')
    if sel is None:
        return []

    semesters: list[MoocSemester] = []
    seen_ids: set[str] = set()
    for opt in sel.find_all("option"):
        sid = str(opt.get("value") or "").strip()
        snum = str(opt.get("semesternum") or opt.get("semesterNum") or "").strip()
        name = _clean_text(opt.get_text(" ", strip=True))
        if not name or sid in seen_ids:
            continue
        seen_ids.add(sid)
        is_default = opt.has_attr("selected") and sid != "0"
        if sid == "0":
            name = "全部学期"
        semesters.append(
            MoocSemester(
                section_id=sid,
                semester_num=snum,
                name=name,
                is_default=is_default,
            )
        )

    # 若服务端未显式标记 selected，则将首个非 "0" 学期设为默认
    if semesters and not any(s.is_default for s in semesters):
        for s in semesters:
            if s.section_id != "0":
                s.is_default = True
                break
    return semesters


def parse_courses_html(
    html: str,
    semester_id: str = "",
    semester_name: str = "",
) -> list[MoocCourse]:
    """解析 /fyportal/courselist/getStudyCourse 返回的课程卡片 HTML 片段。"""
    soup = _make_soup(html)
    courses: list[MoocCourse] = []
    seen_uids: set[str] = set()

    for li in soup.select("li.w_couritem"):
        link = li.select_one('a[href*="entercoursenewfy"], a[href*="mycourse/stu"]')
        if link is None:
            continue
        href = str(link.get("href") or "").strip()
        if not href:
            continue
        enter_url = urljoin("https://mooc.ucas.edu.cn", href)
        qs = parse_qs(urlparse(enter_url).query)

        cid = str(li.get("cid") or (qs.get("courseId") or qs.get("courseid") or [""])[0]).strip()
        clz = str(li.get("classid") or (qs.get("clazzId") or qs.get("clazzid") or [""])[0]).strip()
        cpi = str(li.get("personid") or (qs.get("cpi") or [""])[0]).strip()

        name = _clean_text(str(li.get("cname") or ""))
        if not name:
            name_el = li.select_one(".course-name, h3 a, h3")
            name = _clean_text(name_el.get_text(" ", strip=True)) if name_el else ""
        if not name:
            continue

        teacher_el = li.select_one("p.line2, .course-info p")
        teacher = _clean_text(teacher_el.get_text(" ", strip=True)) if teacher_el else ""

        course = MoocCourse(
            course_id=cid,
            clazz_id=clz,
            cpi=cpi,
            name=name,
            teacher=teacher,
            enter_url=enter_url,
            semester_id=semester_id,
            semester_name=semester_name,
        )
        if course.uid in seen_uids:
            continue
        seen_uids.add(course.uid)
        courses.append(course)

    return courses


def parse_course_context_html(final_url: str, html: str) -> CoursePageContext:
    """从课程主页 (mycourse/stu) 提取后续查询资料与作业所需的参数与签名。"""
    parsed = urlparse(final_url)
    base_url = f"{parsed.scheme}://{parsed.netloc}" if parsed.netloc else "https://mooc.mooc.ucas.edu.cn"
    qs = parse_qs(parsed.query)
    soup = _make_soup(html)

    hidden: dict[str, str] = {}
    for inp in soup.find_all("input"):
        key = str(inp.get("id") or inp.get("name") or "").strip()
        if key:
            hidden[key] = str(inp.get("value") or "").strip()

    course_id = (qs.get("courseid") or qs.get("courseId") or [hidden.get("courseid", "")])[0]
    clazz_id = (qs.get("clazzid") or qs.get("clazzId") or [hidden.get("clazzid", "")])[0]
    cpi = (qs.get("cpi") or [hidden.get("cpi", "")])[0]
    enc = hidden.get("enc") or (qs.get("enc") or [""])[0]
    work_enc = hidden.get("workEnc") or enc

    return CoursePageContext(
        base_url=base_url,
        course_id=str(course_id),
        clazz_id=str(clazz_id),
        cpi=str(cpi),
        enc=str(enc),
        work_enc=str(work_enc),
    )


def parse_resources_html(
    html: str,
    base_url: str,
    course_id: str,
    folder_path: str = "",
) -> tuple[list[tuple[str, str]], list[MoocResource]]:
    """
    解析 /mooc2-ans/coursedata/stu-datalist 页面。
    返回:
    - folders: [(folder_data_id, folder_name), ...]
    - files: [MoocResource, ...]
    """
    soup = _make_soup(html)
    folders: list[tuple[str, str]] = []
    files: list[MoocResource] = []

    for row in soup.select("ul.dataBody_td"):
        data_id = str(row.get("id") or "").strip()
        if not data_id:
            continue
        item_type = str(row.get("type") or "").strip().lower()
        name = _clean_text(str(row.get("dataname") or ""))
        if not name:
            title_el = row.select_one("a.rename_title, .dataBody_ellipsis a")
            if title_el is not None:
                name = _clean_text(str(title_el.get("title") or title_el.get_text(" ", strip=True)))
        if not name:
            continue

        if item_type == "afolder":
            folders.append((data_id, name))
            continue

        size_el = row.select_one("li.dataBody_size_stu, .dataBody_size")
        creator_el = row.select_one("li.dataBody_creater_stu, .dataBody_creater")
        time_el = row.select_one("li.dataBody_time_stu, .dataBody_time")

        dl_a = row.select_one("li.operate_down a[href]")
        dl_href = str(dl_a.get("href") or "").strip() if dl_a is not None else ""
        download_url = urljoin(base_url, dl_href) if dl_href else ""

        isdown_attr = str(row.get("isdown") or "").strip()
        downloadable = bool(download_url) and isdown_attr != "0"

        files.append(
            MoocResource(
                data_id=data_id,
                course_id=course_id,
                name=name,
                file_type=item_type,
                folder_path=folder_path,
                size_text=_clean_text(size_el.get_text(" ", strip=True)) if size_el else "",
                creator=_clean_text(creator_el.get_text(" ", strip=True)) if creator_el else "",
                upload_time=_clean_text(time_el.get_text(" ", strip=True)) if time_el else "",
                downloadable=downloadable,
                download_url=download_url,
            )
        )

    return folders, files


def parse_works_html(
    html: str,
    base_url: str,
    course_id: str,
    course_name: str,
    semester_id: str = "",
) -> list[MoocAssignment]:
    """解析 /mooc-ans/mooc2/work/list 中的作业列表。"""
    soup = _make_soup(html)
    lis = soup.select('ul > li[onclick*="goTask"], ul > li[data], .bottomList ul li')
    works: list[MoocAssignment] = []
    seen_uids: set[str] = set()

    for li in lis:
        title_el = li.select_one("p.overHidden2, .overHidden2, p[title], a")
        status_el = li.select_one("p.status, .status")
        time_el = li.select_one("div.time, .time")

        title = ""
        if title_el is not None:
            title = _clean_text(str(title_el.get("title") or title_el.get_text(" ", strip=True)))
        status = _clean_text(status_el.get_text(" ", strip=True)) if status_el else ""

        aria = str(li.get("aria-label") or "").strip()
        if aria and (not title or not status):
            parts = [p.strip() for p in aria.split(";")]
            if not title and parts:
                title = parts[0]
            if not status and len(parts) > 1:
                status = parts[1]
        if not title:
            continue

        remaining = _clean_text(time_el.get_text(" ", strip=True)) if time_el else ""
        raw_data_url = str(li.get("data") or "").strip()
        work_url = urljoin(base_url, raw_data_url) if raw_data_url else ""

        work_id = ""
        if work_url:
            qs = parse_qs(urlparse(work_url).query)
            work_id = str((qs.get("workId") or qs.get("taskrefId") or [""])[0]).strip()

        item = MoocAssignment(
            work_id=work_id,
            course_id=course_id,
            course_name=course_name,
            title=title,
            status=status or "未知状态",
            remaining_time=remaining,
            work_url=work_url,
            semester_id=semester_id,
        )
        if item.uid in seen_uids:
            continue
        seen_uids.add(item.uid)
        works.append(item)

    return works


class MoocHttpClient:
    """
    面向 mooc.ucas.edu.cn 的纯 HTTP 极速通道客户端：
    - 直接复用 Edge Cookie 快照；
    - 支持基于 SEP Cookie 的纯 HTTP SSO 续期；
    - 线程安全 `.clone()` 支持温和并发拉取课程作业与子文件夹资料；
    - 支持文件流式下载与防登录页误存校验。
    """

    def __init__(
        self,
        cookies_path: Path | None = None,
        timeout: float = 15.0,
        session: requests.Session | None = None,
    ):
        self.cookies_path = Path(cookies_path) if cookies_path else COOKIES_SNAPSHOT_PATH
        self.timeout = timeout
        self._sso_attempted = False
        if session is not None:
            self.session = session
        else:
            self.session = requests.Session()
            self.session.headers.update(
                {
                    "User-Agent": _DEFAULT_UA,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                }
            )
            load_cookies_into_session(self.session, self.cookies_path)

    def clone(self) -> "MoocHttpClient":
        """创建独立的 requests.Session 副本，保留所有 Cookie 的 domain/path 隔离。"""
        new_sess = requests.Session()
        new_sess.headers.update(self.session.headers)
        for ck in self.session.cookies:
            if ck.name and ck.value is not None and ck.domain:
                new_sess.cookies.set(
                    str(ck.name),
                    str(ck.value),
                    domain=str(ck.domain),
                    path=str(ck.path or "/"),
                )
        cloned = MoocHttpClient(
            cookies_path=self.cookies_path,
            timeout=self.timeout,
            session=new_sess,
        )
        cloned._sso_attempted = self._sso_attempted
        return cloned

    def _try_http_sso(self) -> bool:
        """若本地已有有效 SEP Cookie，尝试直接通过 HTTP 完成 SEP -> MOOC 单点登录。"""
        if self._sso_attempted:
            return False
        self._sso_attempted = True
        try:
            resp = self.session.get(
                SEP_MOOC_SSO_URL,
                timeout=self.timeout,
                allow_redirects=True,
            )
            if "mooc.ucas.edu.cn" in (resp.url or "") and is_mooc_response_valid(
                resp.url, resp.status_code, resp.text
            ):
                merge_session_cookies_to_snapshot(self.session, self.cookies_path)
                return True

            html = resp.text or ""
            next_url = ""
            m_js = _JS_REDIRECT_RE.search(html)
            if m_js:
                next_url = m_js.group(1).strip()
            if not next_url:
                m_mooc = re.search(r"https?://[a-z0-9.\-]*mooc\.ucas\.edu\.cn/[^\s'\"<>]+", html)
                if m_mooc:
                    next_url = m_mooc.group(0).strip()
            if next_url:
                target = urljoin(resp.url or "https://sep.ucas.ac.cn/", next_url)
                resp2 = self.session.get(target, timeout=self.timeout, allow_redirects=True)
                if "mooc.ucas.edu.cn" in (resp2.url or "") and is_mooc_response_valid(
                    resp2.url, resp2.status_code, resp2.text
                ):
                    merge_session_cookies_to_snapshot(self.session, self.cookies_path)
                    return True
        except Exception:
            return False
        return False

    def _get_page(self, url: str) -> tuple[str, str]:
        """发起 GET 请求并返回 (final_url, html)，会话失效时自动尝试一次 HTTP SSO。"""
        try:
            resp = self.session.get(url, timeout=self.timeout, allow_redirects=True)
        except Exception as exc:
            raise MoocSessionExpiredError(f"MOOC HTTP 请求失败：{exc}") from exc

        if not is_mooc_response_valid(resp.url, resp.status_code, resp.text):
            if self._try_http_sso():
                try:
                    resp = self.session.get(url, timeout=self.timeout, allow_redirects=True)
                except Exception as exc:
                    raise MoocSessionExpiredError(f"MOOC HTTP 重试失败：{exc}") from exc

        if not is_mooc_response_valid(resp.url, resp.status_code, resp.text):
            raise MoocSessionExpiredError("MOOC 会话已失效，将通过 Edge 续期。")

        resp.encoding = resp.apparent_encoding or resp.encoding or "utf-8"
        return resp.url, resp.text

    def fetch_semesters(self) -> list[MoocSemester]:
        _, html = self._get_page(MOOC_COURSE_LIST_PAGE)
        semesters = parse_semesters_html(html)
        if not semesters:
            raise MoocSessionExpiredError("未能解析到学期列表，MOOC 会话可能已失效。")
        return semesters

    def fetch_courses(
        self,
        section_id: str = "0",
        semester_num: str = "",
        semester_name: str = "",
    ) -> list[MoocCourse]:
        url = MOOC_COURSE_LIST_API.format(
            section_id=section_id or "0",
            semester_num=semester_num or "",
        )
        _, html = self._get_page(url)
        return parse_courses_html(html, semester_id=section_id or "0", semester_name=semester_name)

    def _enter_course(self, course: MoocCourse) -> CoursePageContext:
        final_url, html = self._get_page(course.enter_url)
        ctx = parse_course_context_html(final_url, html)
        if not ctx.course_id or not ctx.clazz_id:
            raise MoocSessionExpiredError(f"进入课程《{course.name}》失败，缺少课程上下文参数。")
        return ctx

    def fetch_course_resources(
        self,
        course: MoocCourse,
        max_depth: int = 6,
        check_cancelled: Callable[[], None] | None = None,
    ) -> list[MoocResource]:
        """递归拉取单门课程「资料」板块下的全部文件（自动遍历子文件夹）。"""
        check = check_cancelled or (lambda: None)
        check()
        ctx = self._enter_course(course)
        root_url = (
            f"{ctx.base_url}/mooc2-ans/coursedata/stu-datalist"
            f"?courseid={ctx.course_id}&clazzid={ctx.clazz_id}"
            f"&cpi={ctx.cpi}&ut=s&enc={ctx.enc}&type=1"
        )

        all_files: list[MoocResource] = []
        seen_file_ids: set[str] = set()
        visited_folders: set[str] = set()

        # BFS 遍历根目录与子文件夹
        queue: deque[tuple[str, str, int]] = deque([("", "", 0)])
        while queue:
            check()
            folder_id, rel_path, depth = queue.popleft()
            if depth > max_depth:
                continue
            url = f"{root_url}&dataId={folder_id}" if folder_id else root_url
            final_url, html = self._get_page(url)
            folders, files = parse_resources_html(
                html,
                base_url=final_url,
                course_id=course.course_id,
                folder_path=rel_path,
            )
            for f in files:
                if f.data_id not in seen_file_ids:
                    seen_file_ids.add(f.data_id)
                    all_files.append(f)

            if depth < max_depth:
                for sub_id, sub_name in folders:
                    if sub_id in visited_folders:
                        continue
                    visited_folders.add(sub_id)
                    next_path = f"{rel_path}/{sub_name}" if rel_path else sub_name
                    queue.append((sub_id, next_path, depth + 1))

        return all_files

    def fetch_single_course_assignments(
        self,
        course: MoocCourse,
        semester_id: str = "",
    ) -> list[MoocAssignment]:
        ctx = self._enter_course(course)
        work_url = (
            f"{ctx.base_url}/mooc-ans/mooc2/work/list"
            f"?courseId={ctx.course_id}&classId={ctx.clazz_id}"
            f"&cpi={ctx.cpi}&ut=s&enc={ctx.work_enc or ctx.enc}"
        )
        final_url, html = self._get_page(work_url)
        return parse_works_html(
            html,
            base_url=final_url,
            course_id=course.course_id,
            course_name=course.name,
            semester_id=semester_id or course.semester_id,
        )

    def fetch_courses_assignments(
        self,
        courses: list[MoocCourse],
        semester_id: str = "",
        check_cancelled: Callable[[], None] | None = None,
        on_progress: Callable[[int, int, str], None] | None = None,
    ) -> list[MoocAssignment]:
        """温和并发（max_workers=4）拉取多门课程的全部作业。"""
        check = check_cancelled or (lambda: None)
        if not courses:
            return []

        check()
        # 先串行拉第 1 门课，若需要 HTTP SSO 可避免多线程同时触发 SSO
        all_works: list[MoocAssignment] = []
        total = len(courses)
        first = courses[0]
        all_works.extend(self.fetch_single_course_assignments(first, semester_id=semester_id))
        if on_progress:
            on_progress(1, total, first.name)

        if total == 1:
            return all_works

        def _worker(c: MoocCourse) -> tuple[str, list[MoocAssignment]]:
            check()
            cli = self.clone()
            return c.name, cli.fetch_single_course_assignments(c, semester_id=semester_id)

        done_cnt = 1
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = [pool.submit(_worker, c) for c in courses[1:]]
            for fut in as_completed(futs):
                check()
                cname, items = fut.result()
                all_works.extend(items)
                done_cnt += 1
                if on_progress:
                    on_progress(done_cnt, total, cname)

        return all_works

    def download_resource(
        self,
        resource: MoocResource,
        target_path: Path,
        check_cancelled: Callable[[], None] | None = None,
        on_bytes: Callable[[int, int], None] | None = None,
    ) -> int:
        """流式下载单个课程资料文件到 target_path（先写 .part 临时文件再原子替换）。"""
        check = check_cancelled or (lambda: None)
        check()
        if not resource.download_url:
            raise RuntimeError(f"资料《{resource.name}》没有可用的下载链接。")

        try:
            resp = self.session.get(
                resource.download_url,
                timeout=max(self.timeout, 30.0),
                stream=True,
                allow_redirects=True,
            )
        except Exception as exc:
            raise MoocSessionExpiredError(f"下载请求失败：{exc}") from exc

        try:
            ct = (resp.headers.get("Content-Type") or "").lower()
            final_u = (resp.url or "").lower()
            if resp.status_code < 200 or resp.status_code >= 400:
                raise MoocSessionExpiredError(f"下载响应异常（HTTP {resp.status_code}）。")
            if "text/html" in ct and any(
                k in final_u for k in ("login", "passport", "sep.ucas.ac.cn")
            ):
                raise MoocSessionExpiredError("下载时检测到登录态失效。")

            total_bytes = int(resp.headers.get("Content-Length") or 0)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            part_path = target_path.with_suffix(target_path.suffix + ".part")
            written = 0
            try:
                with part_path.open("wb") as fh:
                    for chunk in resp.iter_content(chunk_size=65536):
                        check()
                        if not chunk:
                            continue
                        fh.write(chunk)
                        written += len(chunk)
                        if on_bytes:
                            on_bytes(written, total_bytes)
                part_path.replace(target_path)
            except Exception:
                try:
                    if part_path.exists():
                        part_path.unlink()
                except OSError:
                    pass
                raise
            return written
        finally:
            resp.close()
