"""jwxk.ucas.ac.cn 纯 HTTP 快通道客户端与 HTML 解析器（复用本地 Edge Cookie 快照）。"""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from ..config import (
    COOKIES_SNAPSHOT_PATH,
    JWXK_FRONTIER_LECTURE_URL,
    JWXK_FRONTIER_STUDENT_URL,
    JWXK_HOME_URL,
    JWXK_HUMANITIES_LECTURE_URL,
    JWXK_HUMANITIES_STUDENT_URL,
    JWXK_SELECTED_COURSE_URL,
    SEP_JWXK_SSO_URL,
)
from .lecture_models import LectureItem, extract_lecture_id, parse_action_cell
from .schedule import (
    CourseTimeSlot,
    TermSchedule,
    parse_coursetime_blocks,
    pick_active_semester,
)

_DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
)
_STAT_BANNER_RE = re.compile(r"累计听讲座\s*\d+\s*次[，,]?\s*其中有效\s*\d+\s*次")
_JS_REDIRECT_RE = re.compile(
    r"""(?:location\.href|window\.location|location\.replace)\s*(?:=|\()\s*['"]([^'"]+)['"]""",
    re.IGNORECASE,
)


class JwxkSessionExpiredError(RuntimeError):
    """本地 Cookie 已失效或未完成 jwxk SSO，需要回退到 Edge 会话续期。"""


def _make_soup(html: str) -> BeautifulSoup:
    try:
        return BeautifulSoup(html or "", "lxml")
    except Exception:
        return BeautifulSoup(html or "", "html.parser")


def is_jwxk_response_valid(url: str, status_code: int, html: str) -> bool:
    """校验 jwxk HTTP 响应是否为有效登录态页面。"""
    if status_code < 200 or status_code >= 400:
        return False
    u = (url or "").lower()
    if "/redirect" in u or "sep.ucas.ac.cn" in u or "/login" in u:
        return False
    snippet = (html or "")[:4000]
    for bad in ("你的会话已失效", "身份已改变", "请重新登录", "登录超时"):
        if bad in snippet:
            return False
    return True


def parse_lecture_table_html(
    html: str,
    category: str,
    list_url: str,
    page_num: int = 1,
) -> tuple[list[LectureItem], dict[str, str]]:
    """
    解析教务系统讲座列表 HTML，返回 (本页讲座列表, 翻页表单隐藏字段)。
    """
    soup = _make_soup(html)

    # 提取 <form id="frm"> 中的隐藏与搜索字段，确保 POST 翻页参数与站点完全一致
    form_fields: dict[str, str] = {}
    frm = soup.find("form", id="frm") or soup.find("form")
    if frm is not None:
        for inp in frm.find_all("input"):
            name = str(inp.get("name") or "").strip()
            if name:
                form_fields[name] = str(inp.get("value") or "")
        for sel in frm.find_all("select"):
            name = str(sel.get("name") or "").strip()
            if name:
                selected = sel.find("option", selected=True)
                form_fields[name] = str(selected.get("value") or "") if selected else ""

    table = soup.select_one("table.table") or soup.find("table")
    if table is None:
        return [], form_fields

    tbody = table.find("tbody") or table
    items: list[LectureItem] = []
    for tr in tbody.find_all("tr"):
        tds = tr.find_all("td")
        if len(tds) < 9:
            continue

        def _txt(idx: int) -> str:
            return re.sub(r"\s+", " ", tds[idx].get_text(" ", strip=True)).strip()

        title = _txt(1)
        if not title:
            continue

        op_td = tds[8]
        view_a = None
        sign_a = None
        for a_tag in op_td.find_all("a"):
            href = str(a_tag.get("href") or "")
            oc = str(a_tag.get("onclick") or "")
            text = a_tag.get_text(strip=True)
            if view_a is None and ("/view" in href or "/humanityView" in href):
                view_a = a_tag
            if sign_a is None and ("toSign" in oc or text in ("报名", "预约")):
                sign_a = a_tag

        detail_href = str(view_a.get("href") or "").strip() if view_a else ""
        detail_url = urljoin(JWXK_HOME_URL, detail_href) if detail_href else ""
        action_text = _txt(8)
        status_kind, status_text, reserve_start, reserve_end = parse_action_cell(
            action_text, has_sign_link=(sign_a is not None)
        )
        lecture_id = extract_lecture_id(
            detail_href,
            fallback_key=f"{category}:{title}:{_txt(4)}",
        )
        items.append(
            LectureItem(
                lecture_id=lecture_id,
                category=category,
                topic=_txt(0),
                title=title,
                hours=_txt(2),
                location=_txt(3),
                lecture_time=_txt(4),
                audience=_txt(5),
                speaker=_txt(6),
                department=_txt(7),
                status_kind=status_kind,
                status_text=status_text,
                raw_action_text=action_text,
                reserve_start=reserve_start,
                reserve_end=reserve_end,
                detail_url=detail_url,
                list_url=list_url,
                page_num=page_num,
            )
        )

    return items, form_fields


def parse_lecture_detail_html(html: str) -> dict[str, str]:
    """解析 /subject/{id}/view 或 humanityView 详情页的键值对。"""
    soup = _make_soup(html)
    table = (
        soup.select_one("#existsfiles table")
        or soup.select_one(".mc-body table")
        or soup.find("table")
    )
    if table is None:
        return {}
    detail: dict[str, str] = {}
    for tr in table.find_all("tr"):
        cells = tr.find_all(["th", "td"])
        if len(cells) < 2:
            continue
        k = re.sub(r"[：:]\s*$", "", cells[0].get_text(" ", strip=True)).strip()
        v = cells[1].get_text("\n", strip=True).strip()
        if k:
            detail[k] = v
    return detail


def parse_student_stat_html(html: str) -> str:
    """解析 /subject/student 或 /subject/humanityStudent 中的听讲统计横幅。"""
    soup = _make_soup(html)
    text = soup.get_text(" ", strip=True)
    m = _STAT_BANNER_RE.search(text)
    return m.group(0) if m else ""


def parse_selected_courses_html(html: str) -> list[dict[str, str]]:
    """解析 /courseManage/selectedCourse 已选课程列表。"""
    soup = _make_soup(html)
    table = soup.select_one("table.table") or soup.find("table")
    if table is None:
        return []

    headers: list[str] = []
    thead = table.find("thead")
    if thead is not None:
        headers = [el.get_text(strip=True) for el in thead.find_all(["th", "td"])]
    idx_name = next((i for i, h in enumerate(headers) if "课程名称" in h), 2)
    idx_term = next((i for i, h in enumerate(headers) if "学期" in h), -1)
    idx_drop = next((i for i, h in enumerate(headers) if "退课" in h), -1)

    tbody = table.find("tbody") or table
    courses: list[dict[str, str]] = []
    for tr in tbody.find_all("tr"):
        tds = tr.find_all("td")
        if len(tds) < 4:
            continue
        name_td = tds[idx_name] if idx_name < len(tds) else tds[2]
        link = name_td.find("a", href=re.compile(r"/course/coursetime/"))
        if link is None:
            continue
        href = str(link.get("href") or "").strip()
        name = name_td.get_text(" ", strip=True)
        term = tds[idx_term].get_text(" ", strip=True) if 0 <= idx_term < len(tds) else ""
        drop_res = tds[idx_drop].get_text(" ", strip=True) if 0 <= idx_drop < len(tds) else ""
        if not href or not name:
            continue
        if "成功" in drop_res or "已退" in drop_res:
            continue
        courses.append({"name": name, "href": href, "term": term})
    return courses


def parse_coursetime_html(html: str, course_id: str, course_name: str) -> list[CourseTimeSlot]:
    """解析 /course/coursetime/{id} 中的上课时间/地点/周次块。"""
    soup = _make_soup(html)
    blocks: list[dict[str, str]] = []
    cur: dict[str, str] | None = None
    for tr in soup.select("table tr"):
        cells = tr.find_all(["th", "td"])
        if len(cells) < 2:
            continue
        k = cells[0].get_text(" ", strip=True)
        v = cells[1].get_text(" ", strip=True)
        if "上课时间" in k:
            if cur is not None:
                blocks.append(cur)
            cur = {"time_text": v, "location": "", "weeks_text": ""}
        elif "上课地点" in k and cur is not None:
            cur["location"] = v
        elif "上课周次" in k and cur is not None:
            cur["weeks_text"] = v
    if cur is not None:
        blocks.append(cur)
    return parse_coursetime_blocks(course_id, course_name, blocks)


def load_cookies_into_session(
    session: requests.Session,
    cookies_path: Path | None = None,
) -> int:
    """将 Playwright 保存的 cookies_snapshot.json 导入 requests.Session。"""
    path = Path(cookies_path) if cookies_path else COOKIES_SNAPSHOT_PATH
    if not path.exists():
        return 0
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return 0
    except Exception:
        return 0

    now = time.time()
    loaded = 0
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        value = item.get("value")
        domain = item.get("domain")
        if not name or value is None or not domain:
            continue
        expires = item.get("expires")
        if isinstance(expires, (int, float)) and expires > 0 and expires < now:
            continue
        session.cookies.set(
            str(name),
            str(value),
            domain=str(domain),
            path=str(item.get("path") or "/"),
        )
        loaded += 1
    return loaded


def merge_session_cookies_to_snapshot(
    session: requests.Session,
    cookies_path: Path | None = None,
) -> None:
    """将 HTTP SSO 期间新获得的 jwxk Cookie 合并回本地快照，供后续快速复用。"""
    path = Path(cookies_path) if cookies_path else COOKIES_SNAPSHOT_PATH
    existing: list[dict[str, Any]] = []
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                existing = [c for c in raw if isinstance(c, dict)]
        except Exception:
            existing = []

    by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    for c in existing:
        k = (str(c.get("domain", "")), str(c.get("path", "/")), str(c.get("name", "")))
        by_key[k] = c

    for ck in session.cookies:
        if not ck.name or not ck.domain:
            continue
        k = (str(ck.domain), str(ck.path or "/"), str(ck.name))
        entry: dict[str, Any] = {
            "name": str(ck.name),
            "value": str(ck.value or ""),
            "domain": str(ck.domain),
            "path": str(ck.path or "/"),
            "expires": float(ck.expires) if ck.expires else -1,
            "httpOnly": False,
            "secure": bool(ck.secure),
        }
        by_key[k] = entry

    if not by_key:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(list(by_key.values()), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(path)
    except Exception:
        pass


class JwxkHttpClient:
    """
    面向 jwxk.ucas.ac.cn 的轻量级纯 HTTP 快通道：
    - 直接复用本地 Edge Cookie 快照，无需冷启动浏览器（典型耗时 0.5~1.5s）；
    - 支持基于已存 SEP Cookie 的轻量化 HTTP SSO 续期；
    - 会话确实失效时抛出 JwxkSessionExpiredError，由上层无缝回退至 Playwright/Edge。
    """

    def __init__(
        self,
        cookies_path: Path | None = None,
        timeout: float = 12.0,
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

    def clone(self) -> "JwxkHttpClient":
        """创建共享当前 Cookie 与请求头的线程独立副本（用于并发拉取，避免共享 Session 竞争）。"""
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
        cloned = JwxkHttpClient(
            cookies_path=self.cookies_path,
            timeout=self.timeout,
            session=new_sess,
        )
        cloned._sso_attempted = self._sso_attempted
        return cloned

    def _try_http_sso(self) -> bool:
        """若本地已有有效 SEP Cookie，尝试直接通过 HTTP 完成 SEP -> jwxk 单点登录。"""
        if self._sso_attempted:
            return False
        self._sso_attempted = True
        try:
            resp = self.session.get(
                SEP_JWXK_SSO_URL,
                timeout=self.timeout,
                allow_redirects=True,
            )
            if "jwxk.ucas.ac.cn" in (resp.url or "") and is_jwxk_response_valid(
                resp.url, resp.status_code, resp.text
            ):
                merge_session_cookies_to_snapshot(self.session, self.cookies_path)
                return True

            # 部分 SEP 跳转页通过前端 script / meta refresh / a 链接二次跳至 jwxk/login?Identity=...
            html = resp.text or ""
            next_url = ""
            m_js = _JS_REDIRECT_RE.search(html)
            if m_js:
                next_url = m_js.group(1).strip()
            if not next_url:
                m_ident = re.search(r"https?://jwxk\.ucas\.ac\.cn/[^\s'\"<>]+", html)
                if m_ident:
                    next_url = m_ident.group(0).strip()
            if next_url:
                target = urljoin(resp.url or "https://sep.ucas.ac.cn/", next_url)
                resp2 = self.session.get(target, timeout=self.timeout, allow_redirects=True)
                if "jwxk.ucas.ac.cn" in (resp2.url or "") and is_jwxk_response_valid(
                    resp2.url, resp2.status_code, resp2.text
                ):
                    merge_session_cookies_to_snapshot(self.session, self.cookies_path)
                    return True
        except Exception:
            return False
        return False

    def _request_html(
        self,
        method: str,
        url: str,
        data: dict[str, str] | None = None,
    ) -> str:
        try:
            if method == "POST":
                resp = self.session.post(url, data=data or {}, timeout=self.timeout, allow_redirects=True)
            else:
                resp = self.session.get(url, timeout=self.timeout, allow_redirects=True)
        except Exception as exc:
            raise JwxkSessionExpiredError(f"HTTP 请求失败：{exc}") from exc

        if not is_jwxk_response_valid(resp.url, resp.status_code, resp.text):
            if self._try_http_sso():
                try:
                    if method == "POST":
                        resp = self.session.post(
                            url, data=data or {}, timeout=self.timeout, allow_redirects=True
                        )
                    else:
                        resp = self.session.get(url, timeout=self.timeout, allow_redirects=True)
                except Exception as exc:
                    raise JwxkSessionExpiredError(f"HTTP 重试失败：{exc}") from exc

        if not is_jwxk_response_valid(resp.url, resp.status_code, resp.text):
            raise JwxkSessionExpiredError("jwxk 会话已失效，将自动通过 Edge 续期。")

        resp.encoding = resp.apparent_encoding or resp.encoding or "utf-8"
        return resp.text

    def fetch_category_lectures(
        self,
        category: str,
        list_url: str,
        max_pages: int = 3,
        known_uids: set[str] | None = None,
        incremental: bool = True,
        check_cancelled: Callable[[], None] | None = None,
    ) -> tuple[list[LectureItem], int]:
        """
        拉取单个讲座类别（前沿或人文）：
        - incremental=True 且存在本地 known_uids 时，若某页末尾已与本地缓存重叠（说明无更多新讲座顶出旧页），
          立刻提前停止翻页，大幅降低耗时与请求数。
        返回 (拉取到的讲座列表, 实际请求页数)。
        """
        check = check_cancelled or (lambda: None)
        check()
        html1 = self._request_html("GET", list_url)
        page1_items, form_fields = parse_lecture_table_html(html1, category, list_url, page_num=1)

        collected: list[LectureItem] = []
        seen_local: set[str] = set()
        for it in page1_items:
            if it.uid not in seen_local:
                seen_local.add(it.uid)
                collected.append(it)

        pages_fetched = 1
        if len(page1_items) < 15 or max_pages <= 1:
            return collected, pages_fetched

        # 增量早停判定：若本页最后 3 条全部已在本地缓存中，说明没有更多新讲座挤出到第 2 页
        if incremental and known_uids:
            tail = page1_items[-3:] if len(page1_items) >= 3 else page1_items
            if tail and all(it.uid in known_uids for it in tail):
                return collected, pages_fetched

        page1_uids = {it.uid for it in page1_items}

        for p_num in range(2, max_pages + 1):
            check()
            payload = dict(form_fields)
            payload["pageNum"] = str(p_num)
            html_p = self._request_html("POST", list_url, data=payload)
            page_items, _ = parse_lecture_table_html(html_p, category, list_url, page_num=p_num)
            pages_fetched += 1

            if not page_items:
                break
            # 防护：如果服务端未响应 POST 翻页返回了与第 1 页完全相同的内容，停止翻页避免死循环
            if {it.uid for it in page_items} == page1_uids:
                break

            for it in page_items:
                if it.uid not in seen_local:
                    seen_local.add(it.uid)
                    collected.append(it)

            if len(page_items) < 15:
                break
            if incremental and known_uids:
                tail = page_items[-3:] if len(page_items) >= 3 else page_items
                if tail and all(it.uid in known_uids for it in tail):
                    break

        return collected, pages_fetched

    def fetch_student_stat(self, url: str) -> str:
        html = self._request_html("GET", url)
        return parse_student_stat_html(html)

    def fetch_lecture_detail(self, detail_url: str) -> dict[str, str]:
        html = self._request_html("GET", detail_url)
        return parse_lecture_detail_html(html)

    def fetch_current_term_schedule(
        self,
        existing_term_start_date: str = "",
        check_cancelled: Callable[[], None] | None = None,
    ) -> TermSchedule:
        """纯 HTTP 并发拉取本学期已选课程及上课时间表（典型耗时 < 1 秒）。"""
        check = check_cancelled or (lambda: None)
        check()
        html = self._request_html("GET", JWXK_SELECTED_COURSE_URL)
        raw_courses = parse_selected_courses_html(html)
        if not raw_courses:
            return TermSchedule(
                term_name="",
                course_count=0,
                slots=[],
                term_start_date=existing_term_start_date,
                synced_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            )

        unique_terms: list[str] = []
        for rc in raw_courses:
            t = rc.get("term", "").strip()
            if t and t not in unique_terms:
                unique_terms.append(t)

        active_term = pick_active_semester(unique_terms)
        target_courses = [
            rc for rc in raw_courses if (not active_term or rc.get("term", "").strip() == active_term)
        ]

        # 使用温和并发（max_workers=4）拉取每门课的 /course/coursetime/{id}
        # 保留每条 Cookie 的精确 domain/path，避免 sep 与 jwxk 同名 JSESSIONID 冲突
        cookie_tuples = [
            (str(ck.name), str(ck.value), str(ck.domain), str(ck.path or "/"))
            for ck in self.session.cookies
            if ck.name and ck.value is not None and ck.domain
        ]

        def _fetch_one(rc: dict[str, str]) -> list[CourseTimeSlot]:
            check()
            href = rc["href"]
            cname = rc["name"]
            cid = href.rstrip("/").split("/")[-1]
            full_url = urljoin(JWXK_HOME_URL, href)
            worker_sess = requests.Session()
            worker_sess.headers.update(self.session.headers)
            for name, val, dom, pth in cookie_tuples:
                worker_sess.cookies.set(name, val, domain=dom, path=pth)
            r = worker_sess.get(full_url, timeout=self.timeout, allow_redirects=True)
            if not is_jwxk_response_valid(r.url, r.status_code, r.text):
                raise JwxkSessionExpiredError("拉取课程时间时会话失效")
            r.encoding = r.apparent_encoding or r.encoding or "utf-8"
            return parse_coursetime_html(r.text, cid, cname)

        all_slots: list[CourseTimeSlot] = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(_fetch_one, rc) for rc in target_courses]
            for fut in as_completed(futures):
                check()
                all_slots.extend(fut.result())

        return TermSchedule(
            term_name=active_term,
            course_count=len(target_courses),
            slots=all_slots,
            term_start_date=existing_term_start_date,
            synced_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
