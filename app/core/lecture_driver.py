"""教务系统 (jwxk.ucas.ac.cn) 科学前沿讲座 / 人文讲座 Playwright 驱动层。"""

from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urljoin

from playwright.sync_api import Dialog, Page

from ..config import (
    JWXK_FRONTIER_LECTURE_URL,
    JWXK_FRONTIER_STUDENT_URL,
    JWXK_HOME_URL,
    JWXK_HUMANITIES_LECTURE_URL,
    JWXK_HUMANITIES_STUDENT_URL,
    JWXK_SELECTED_COURSE_URL,
)
from .jwxk_http import JwxkHttpClient, JwxkSessionExpiredError
from .lecture_models import (
    LectureItem,
    extract_lecture_id,
    parse_action_cell,
)
from .runner import TaskHandle
from .schedule import (
    CourseTimeSlot,
    TermSchedule,
    parse_coursetime_blocks,
    pick_active_semester,
)
from .session import BrowserSessionManager, SepClient

_STAT_BANNER_RE = re.compile(r"累计听讲座\s*\d+\s*次[，,]?\s*其中有效\s*\d+\s*次")


@dataclass
class LectureFetchBundle:
    lectures: list[LectureItem]
    frontier_stat: str = ""
    humanities_stat: str = ""
    pages_fetched: int = 0
    used_fast_path: bool = False
    elapsed_seconds: float = 0.0
    stats_refreshed: bool = False


@dataclass
class ReservationResult:
    status: str  # "done" | "needs_manual" | "not_open" | "closed" | "failed"
    message: str


class LectureDriver:
    """封装 jwxk 讲座抓取、详情读取、会话提前检活与温和单次报名。"""

    def __init__(
        self,
        session: BrowserSessionManager,
        handle: TaskHandle,
        headless_first: bool = True,
    ):
        self.session = session
        self.handle = handle
        self.headless_first = headless_first

    def _build_client(self, headless_first: bool | None = None) -> SepClient:
        use_headless = self.headless_first if headless_first is None else headless_first
        return SepClient(
            session=self.session,
            headless_first=use_headless,
            on_status=self.handle.status,
            on_sep_authenticated=lambda: self.handle.session_state(
                "ok",
                "SEP 会话已验证有效，可直接运行各项工具。",
                {"sep": True},
            ),
        )

    def _ensure_jwxk_page(self, headless: bool) -> tuple[SepClient, Page]:
        self.handle.check_cancelled()
        client = self._build_client(headless_first=headless)
        sep_page = client.ensure_sep_logged_in()
        ok = client.ensure_jwxk_sso(sep_page)
        if not ok:
            raise RuntimeError("通过 SEP 单点登录教务系统（jwxk）失败，请重试。")
        self.handle.session_state(
            "ok",
            "已连通 SEP 与教务系统（jwxk）。",
            {"sep": True, "jwxk": True},
        )
        page = self.session.get_page(headless=not self.session.is_headed)
        return client, page

    def _goto_jwxk(self, client: SepClient, page: Page, url: str) -> None:
        self.handle.check_cancelled()
        page.goto(url, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(800)
        if "/redirect" in (page.url or "") or "sep.ucas.ac.cn" in (page.url or ""):
            client._jwxk_ready = False
            sep_page = client.ensure_sep_logged_in()
            client.ensure_jwxk_sso(sep_page)
            page.goto(url, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(800)

    def _parse_current_table(
        self, page: Page, category: str, list_url: str, page_num: int
    ) -> list[LectureItem]:
        raw_rows = page.evaluate(
            """() => {
                const table = document.querySelector('table.table, table');
                if (!table) return [];
                const rows = Array.from(table.querySelectorAll('tbody tr'));
                return rows.map((tr) => {
                    const tds = Array.from(tr.querySelectorAll('td'));
                    if (tds.length < 9) return null;
                    const txt = (i) => (tds[i].innerText || '').trim().replace(/\\s+/g, ' ');
                    const opTd = tds[8];
                    const viewLink = opTd.querySelector('a[href*="/view"], a[href*="/humanityView"]');
                    const signLink = Array.from(opTd.querySelectorAll('a')).find(a => {
                        const oc = a.getAttribute('onclick') || '';
                        const t = (a.innerText || '').trim();
                        return oc.includes('toSign') || t === '报名' || t === '预约';
                    });
                    return {
                        topic: txt(0),
                        title: txt(1),
                        hours: txt(2),
                        location: txt(3),
                        lecture_time: txt(4),
                        audience: txt(5),
                        speaker: txt(6),
                        department: txt(7),
                        action_text: txt(8),
                        detail_href: viewLink ? (viewLink.getAttribute('href') || '') : '',
                        has_sign_link: Boolean(signLink),
                    };
                }).filter(Boolean);
            }"""
        )

        items: list[LectureItem] = []
        if not isinstance(raw_rows, list):
            return items
        for row in raw_rows:
            title = str(row.get("title", "")).strip()
            if not title:
                continue
            detail_href = str(row.get("detail_href", "")).strip()
            detail_url = urljoin(JWXK_HOME_URL, detail_href) if detail_href else ""
            action_text = str(row.get("action_text", "")).strip()
            has_sign = bool(row.get("has_sign_link", False))
            status_kind, status_text, reserve_start, reserve_end = parse_action_cell(
                action_text, has_sign
            )
            lecture_id = extract_lecture_id(
                detail_href,
                fallback_key=f"{category}:{title}:{row.get('lecture_time', '')}",
            )
            items.append(
                LectureItem(
                    lecture_id=lecture_id,
                    category=category,
                    topic=str(row.get("topic", "")).strip(),
                    title=title,
                    hours=str(row.get("hours", "")).strip(),
                    location=str(row.get("location", "")).strip(),
                    lecture_time=str(row.get("lecture_time", "")).strip(),
                    audience=str(row.get("audience", "")).strip(),
                    speaker=str(row.get("speaker", "")).strip(),
                    department=str(row.get("department", "")).strip(),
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
        return items

    def _goto_table_page(self, page: Page, target_page: int) -> bool:
        """利用教务系统自带的 gotoPage(n) 或跳转框切换到指定页码。"""
        if target_page <= 1:
            return True
        try:
            # 优先使用页面内 gotoPage 函数或跳转输入框
            jumped = page.evaluate(
                """(p) => {
                    if (typeof window.gotoPage === 'function') {
                        window.gotoPage(String(p));
                        return true;
                    }
                    const inp = document.getElementById('___num');
                    if (inp) {
                        inp.value = String(p);
                        const btn = inp.parentElement ? inp.parentElement.querySelector('button') : null;
                        if (btn) { btn.click(); return true; }
                    }
                    return false;
                }""",
                target_page,
            )
            if not jumped:
                return False
            page.wait_for_load_state("domcontentloaded", timeout=20000)
            page.wait_for_timeout(700)
            return True
        except Exception:
            return False

    def _extract_student_stat(self, client: SepClient, page: Page, url: str) -> str:
        try:
            self._goto_jwxk(client, page, url)
            body_text = str(page.locator("body").inner_text() or "")
            m = _STAT_BANNER_RE.search(body_text)
            return m.group(0) if m else ""
        except Exception:
            return ""

    def _fetch_all_lectures_http(
        self,
        pages_limit: int,
        include_frontier: bool,
        include_humanities: bool,
        incremental: bool,
        known_uids_by_cat: dict[str, set[str]],
        fetch_stats: bool,
    ) -> LectureFetchBundle:
        t0 = time.perf_counter()
        self.handle.status("正在通过极速通道增量刷新讲座..." if incremental else "正在通过极速通道全量刷新讲座...")
        http_client = JwxkHttpClient(cookies_path=self.session.cookies_path)

        sources: list[tuple[str, str, str]] = []
        if include_humanities:
            sources.append(("humanities", "人文讲座", JWXK_HUMANITIES_LECTURE_URL))
        if include_frontier:
            sources.append(("frontier", "科学前沿讲座", JWXK_FRONTIER_LECTURE_URL))

        # 先串行探测首个类别，若 Cookie 过期或需 HTTP SSO 可避免多线程重复 SSO
        all_items: list[LectureItem] = []
        seen_uids: set[str] = set()
        total_pages = 0

        first_cat, _first_label, first_url = sources[0]
        first_items, p_cnt = http_client.fetch_category_lectures(
            category=first_cat,
            list_url=first_url,
            max_pages=pages_limit,
            known_uids=known_uids_by_cat.get(first_cat),
            incremental=incremental,
            check_cancelled=self.handle.check_cancelled,
        )
        total_pages += p_cnt
        for it in first_items:
            if it.uid not in seen_uids:
                seen_uids.add(it.uid)
                all_items.append(it)
        self.handle.progress(0.5 if len(sources) > 1 else 0.85, "极速通道读取中...")

        # 其余类别和可选听讲统计走轻量并发
        frontier_stat = ""
        humanities_stat = ""

        with ThreadPoolExecutor(max_workers=3) as pool:
            futs: dict[str, object] = {}
            for cat_key, _cat_label, list_url in sources[1:]:
                worker_client = http_client.clone()
                futs[f"cat:{cat_key}"] = pool.submit(
                    worker_client.fetch_category_lectures,
                    cat_key,
                    list_url,
                    pages_limit,
                    known_uids_by_cat.get(cat_key),
                    incremental,
                    self.handle.check_cancelled,
                )
            if fetch_stats:
                if include_frontier:
                    futs["stat:frontier"] = pool.submit(
                        http_client.clone().fetch_student_stat, JWXK_FRONTIER_STUDENT_URL
                    )
                if include_humanities:
                    futs["stat:humanities"] = pool.submit(
                        http_client.clone().fetch_student_stat, JWXK_HUMANITIES_STUDENT_URL
                    )

            for key, fut in futs.items():
                self.handle.check_cancelled()
                res = fut.result()  # type: ignore[union-attr]
                if key.startswith("cat:"):
                    items_c, cnt_c = res
                    total_pages += int(cnt_c)
                    for it in items_c:
                        if it.uid not in seen_uids:
                            seen_uids.add(it.uid)
                            all_items.append(it)
                elif key == "stat:frontier":
                    frontier_stat = str(res or "")
                elif key == "stat:humanities":
                    humanities_stat = str(res or "")

        elapsed = time.perf_counter() - t0
        self.handle.session_state(
            "ok",
            "已连通 SEP 与教务系统（jwxk）。",
            {"sep": True, "jwxk": True},
        )
        self.handle.progress(1.0, f"极速刷新完成（{elapsed:.1f}s，拉取 {total_pages} 页）")
        return LectureFetchBundle(
            lectures=all_items,
            frontier_stat=frontier_stat,
            humanities_stat=humanities_stat,
            pages_fetched=total_pages,
            used_fast_path=True,
            elapsed_seconds=elapsed,
            stats_refreshed=fetch_stats,
        )

    def fetch_all_lectures(
        self,
        pages_per_category: int = 3,
        include_frontier: bool = True,
        include_humanities: bool = True,
        incremental: bool = True,
        known_uids_by_cat: dict[str, set[str]] | None = None,
        fetch_stats: bool = True,
    ) -> LectureFetchBundle:
        """
        双引擎抓取讲座列表：
        1. 优先走纯 HTTP 极速通道（复用本地 Cookie + 增量早停，典型耗时 ~0.8s）；
        2. 会话失效时自动无缝回退至 Edge 浏览器完成续期并保存新 Cookie。
        """
        pages_limit = max(1, min(8, int(pages_per_category)))
        known_map = known_uids_by_cat or {}

        try:
            return self._fetch_all_lectures_http(
                pages_limit=pages_limit,
                include_frontier=include_frontier,
                include_humanities=include_humanities,
                incremental=incremental,
                known_uids_by_cat=known_map,
                fetch_stats=fetch_stats,
            )
        except JwxkSessionExpiredError:
            self.handle.log("本地快通道会话需续期，自动切换 Edge 浏览器同步...", "info")

        t0 = time.perf_counter()
        client, page = self._ensure_jwxk_page(headless=self.headless_first)

        all_items: list[LectureItem] = []
        seen_uids: set[str] = set()
        sources: list[tuple[str, str, str]] = []
        if include_humanities:
            sources.append(("humanities", "人文讲座", JWXK_HUMANITIES_LECTURE_URL))
        if include_frontier:
            sources.append(("frontier", "科学前沿讲座", JWXK_FRONTIER_LECTURE_URL))

        total_steps = len(sources) * pages_limit + (len(sources) if fetch_stats else 0)
        done_steps = 0
        total_pages = 0

        for cat_key, cat_label, list_url in sources:
            self.handle.check_cancelled()
            self.handle.status(f"正在读取{cat_label}（第 1/{pages_limit} 页）...")
            self._goto_jwxk(client, page, list_url)
            known_uids = known_map.get(cat_key) or set()

            for p_num in range(1, pages_limit + 1):
                self.handle.check_cancelled()
                if p_num > 1:
                    self.handle.status(f"正在读取{cat_label}（第 {p_num}/{pages_limit} 页）...")
                    if not self._goto_table_page(page, p_num):
                        break

                rows = self._parse_current_table(page, cat_key, list_url, p_num)
                total_pages += 1
                added_here = 0
                for item in rows:
                    if item.uid not in seen_uids:
                        seen_uids.add(item.uid)
                        all_items.append(item)
                        added_here += 1

                done_steps += 1
                self.handle.progress(
                    min(0.95, done_steps / max(1, total_steps)),
                    f"{cat_label} 第 {p_num} 页获取 {added_here} 条",
                )
                if len(rows) < 15:
                    break
                if incremental and known_uids:
                    tail = rows[-3:] if len(rows) >= 3 else rows
                    if tail and all(it.uid in known_uids for it in tail):
                        break

        frontier_stat = ""
        humanities_stat = ""
        if fetch_stats:
            if include_frontier:
                self.handle.status("正在读取科学前沿讲座有效听讲统计...")
                frontier_stat = self._extract_student_stat(client, page, JWXK_FRONTIER_STUDENT_URL)
            if include_humanities:
                self.handle.status("正在读取人文讲座有效听讲统计...")
                humanities_stat = self._extract_student_stat(client, page, JWXK_HUMANITIES_STUDENT_URL)

        self.session.save_cookies()
        elapsed = time.perf_counter() - t0
        self.handle.progress(1.0, f"已拉取 {len(all_items)} 条讲座（{elapsed:.1f}s）")
        return LectureFetchBundle(
            lectures=all_items,
            frontier_stat=frontier_stat,
            humanities_stat=humanities_stat,
            pages_fetched=total_pages,
            used_fast_path=False,
            elapsed_seconds=elapsed,
            stats_refreshed=fetch_stats,
        )

    def fetch_lecture_detail(self, detail_url: str) -> dict[str, str]:
        """双引擎读取单场讲座详情：优先纯 HTTP（~0.2s），会话过期自动回退 Edge。"""
        try:
            self.handle.status("正在极速读取讲座详情...")
            http_client = JwxkHttpClient(cookies_path=self.session.cookies_path)
            detail = http_client.fetch_lecture_detail(detail_url)
            if detail:
                return detail
        except JwxkSessionExpiredError:
            pass

        client, page = self._ensure_jwxk_page(headless=self.headless_first)
        self.handle.status("正在读取讲座详情...")
        self._goto_jwxk(client, page, detail_url)

        pairs = page.evaluate(
            """() => {
                const table = document.querySelector('#existsfiles table, .mc-body table, table');
                if (!table) return [];
                const out = [];
                for (const tr of Array.from(table.querySelectorAll('tr'))) {
                    const cells = Array.from(tr.querySelectorAll('th, td'));
                    if (cells.length >= 2) {
                        const k = (cells[0].innerText || '').trim().replace(/[：:]\\s*$/, '');
                        const v = (cells[1].innerText || '').trim();
                        if (k) out.push([k, v]);
                    }
                }
                return out;
            }"""
        )
        detail: dict[str, str] = {}
        if isinstance(pairs, list):
            for entry in pairs:
                if isinstance(entry, list) and len(entry) == 2:
                    detail[str(entry[0])] = str(entry[1])
        self.session.save_cookies()
        return detail

    def fetch_current_term_schedule(
        self,
        existing_term_start_date: str = "",
    ) -> TermSchedule:
        """
        双引擎抓取当前学期课表：
        - 优先纯 HTTP 并发拉取（< 1 秒，不启动浏览器）；
        - 会话过期时无缝回退 Edge 抓取并更新本地 Cookie。
        """
        try:
            self.handle.status("正在极速同步本学期课表...")
            http_client = JwxkHttpClient(cookies_path=self.session.cookies_path)
            sched = http_client.fetch_current_term_schedule(
                existing_term_start_date=existing_term_start_date,
                check_cancelled=self.handle.check_cancelled,
            )
            self.handle.session_state(
                "ok",
                "已连通 SEP 与教务系统（jwxk）。",
                {"sep": True, "jwxk": True},
            )
            return sched
        except JwxkSessionExpiredError:
            self.handle.log("本地快通道会话需续期，自动切换 Edge 同步课表...", "info")

        client, page = self._ensure_jwxk_page(headless=self.headless_first)
        self.handle.status("正在读取已选课程列表...")
        self._goto_jwxk(client, page, JWXK_SELECTED_COURSE_URL)

        raw_courses = page.evaluate(
            """() => {
                const table = document.querySelector('table.table, table');
                if (!table) return [];
                const headers = Array.from(table.querySelectorAll('thead th, thead td'))
                    .map(el => (el.innerText || '').trim());
                const idxName = Math.max(0, headers.findIndex(h => h.includes('课程名称')));
                const idxTerm = headers.findIndex(h => h.includes('学期'));
                const idxDrop = headers.findIndex(h => h.includes('退课'));
                return Array.from(table.querySelectorAll('tbody tr')).map(tr => {
                    const tds = Array.from(tr.querySelectorAll('td'));
                    if (tds.length < 4) return null;
                    const nameTd = tds[idxName] || tds[2];
                    const link = nameTd ? nameTd.querySelector('a[href*="/course/coursetime/"]') : null;
                    const href = link ? (link.getAttribute('href') || '') : '';
                    const name = (nameTd ? nameTd.innerText : '').trim();
                    const term = idxTerm >= 0 && tds[idxTerm] ? (tds[idxTerm].innerText || '').trim() : '';
                    const dropRes = idxDrop >= 0 && tds[idxDrop] ? (tds[idxDrop].innerText || '').trim() : '';
                    if (!href || !name) return null;
                    if (dropRes.includes('成功') || dropRes.includes('已退')) return null;
                    return { name, href, term };
                }).filter(Boolean);
            }"""
        )

        if not isinstance(raw_courses, list) or not raw_courses:
            return TermSchedule(
                term_name="",
                course_count=0,
                slots=[],
                term_start_date=existing_term_start_date,
                synced_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            )

        unique_terms: list[str] = []
        for rc in raw_courses:
            t = str(rc.get("term") or "").strip()
            if t and t not in unique_terms:
                unique_terms.append(t)

        active_term = pick_active_semester(unique_terms)
        target_courses = [
            rc for rc in raw_courses if (not active_term or str(rc.get("term") or "").strip() == active_term)
        ]

        self.handle.status(f"正在解析「{active_term or '当前学期'}」共 {len(target_courses)} 门课程时间...")
        all_slots: list[CourseTimeSlot] = []
        total = max(1, len(target_courses))

        for idx, rc in enumerate(target_courses, start=1):
            self.handle.check_cancelled()
            href = str(rc.get("href") or "")
            cname = str(rc.get("name") or "").strip()
            cid = href.rstrip("/").split("/")[-1]
            blocks = page.evaluate(
                """async (url) => {
                    try {
                        const resp = await fetch(url, { credentials: 'include' });
                        const html = await resp.text();
                        const doc = new DOMParser().parseFromString(html, 'text/html');
                        const rows = Array.from(doc.querySelectorAll('table tr'));
                        const out = [];
                        let cur = null;
                        for (const tr of rows) {
                            const cells = Array.from(tr.querySelectorAll('th, td'));
                            if (cells.length < 2) continue;
                            const k = (cells[0].innerText || '').trim();
                            const v = (cells[1].innerText || '').trim();
                            if (k.includes('上课时间')) {
                                if (cur) out.push(cur);
                                cur = { time_text: v, location: '', weeks_text: '' };
                            } else if (k.includes('上课地点') && cur) {
                                cur.location = v;
                            } else if (k.includes('上课周次') && cur) {
                                cur.weeks_text = v;
                            }
                        }
                        if (cur) out.push(cur);
                        return out;
                    } catch (e) {
                        return [];
                    }
                }""",
                href,
            )
            if isinstance(blocks, list):
                all_slots.extend(parse_coursetime_blocks(cid, cname, blocks))
            self.handle.progress(idx / total, f"解析课表 ({idx}/{total})：{cname}")

        self.session.save_cookies()
        return TermSchedule(
            term_name=active_term,
            course_count=len(target_courses),
            slots=all_slots,
            term_start_date=existing_term_start_date,
            synced_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )

    def precheck_session_silent(self) -> tuple[bool, str]:
        """
        定时预约前置检活：优先用纯 HTTP 零浏览器探测 jwxk 会话（~0.2s），失效时再走无头 Edge 复核。
        """
        try:
            http_client = JwxkHttpClient(cookies_path=self.session.cookies_path)
            http_client.fetch_student_stat(JWXK_FRONTIER_STUDENT_URL)
            self.handle.session_state(
                "ok",
                "定时预约前置检活通过：SEP 与教务系统会话均有效。",
                {"sep": True, "jwxk": True},
            )
            return True, "会话有效（快通道），等待到点执行。"
        except JwxkSessionExpiredError:
            pass

        client = self._build_client(headless_first=True)
        sep_ok = client.check_sep_silent()
        if not sep_ok:
            return False, "SEP 会话已过期，请提前点击右上角「Edge 登录」续期，以免错过到点预约。"
        jwxk_ok = client.ensure_jwxk_sso()
        if not jwxk_ok:
            return False, "教务系统（jwxk）单点登录异常，建议提前点击「Edge 登录」检查。"
        self.handle.session_state(
            "ok",
            "定时预约前置检活通过：SEP 与教务系统会话均有效。",
            {"sep": True, "jwxk": True},
        )
        return True, "会话有效，等待到点执行。"

    def _find_lecture_row_in_pages(
        self, page: Page, lecture_id: str, hint_page: int = 1, max_pages: int = 5
    ) -> tuple[bool, int]:
        """在列表页中按 lecture_id 查找所在行（优先检查 hint_page，再从第 1 页顺序查找）。"""
        selector = (
            f'table.table tbody tr:has(a[href*="/subject/{lecture_id}/view"]), '
            f'table.table tbody tr:has(a[href*="/subject/{lecture_id}/humanityView"])'
        )
        check_order: list[int] = []
        if 1 <= hint_page <= max_pages:
            check_order.append(hint_page)
        for p in range(1, max_pages + 1):
            if p not in check_order:
                check_order.append(p)

        for target_p in check_order:
            self.handle.check_cancelled()
            if target_p > 1:
                if not self._goto_table_page(page, target_p):
                    continue
            if page.locator(selector).count() > 0:
                return True, target_p
        return False, 1

    def reserve_lecture_once(
        self,
        lecture_id: str,
        title: str,
        list_url: str,
        hint_page: int = 1,
    ) -> ReservationResult:
        """
        温和型单次辅助预约（可见 Edge 窗口）：
        - 绝不并发连发、绝不绕过验证码；
        - 若到点但服务器时钟略慢 1~2 秒，最多温和刷新 1 次；
        - 若点击「报名」后弹出验证码或自定义表单，立刻暂停并置顶 Edge 窗口交由用户手动完成。
        """
        client, page = self._ensure_jwxk_page(headless=False)
        try:
            page.bring_to_front()
        except Exception:
            pass

        self.handle.status(f"正在打开讲座列表查找《{title}》...")
        self._goto_jwxk(client, page, list_url)

        found, found_page = self._find_lecture_row_in_pages(page, lecture_id, hint_page=hint_page)
        if not found:
            return ReservationResult(
                status="failed",
                message=f"在前 5 页未找到讲座《{title}》(ID: {lecture_id})，请检查列表。",
            )

        row_selector = (
            f'table.table tbody tr:has(a[href*="/subject/{lecture_id}/view"]), '
            f'table.table tbody tr:has(a[href*="/subject/{lecture_id}/humanityView"])'
        )
        row = page.locator(row_selector).first

        def _inspect_row_state() -> tuple[str, bool]:
            op_td = row.locator("td").nth(8)
            txt = str(op_td.inner_text() or "").strip()
            sign_a = op_td.locator('a[onclick*="toSign"], a:has-text("报名")').first
            return txt, (sign_a.count() > 0)

        op_text, has_sign = _inspect_row_state()

        # 若尚未显示「报名」但显示「预约时间」，可能本机比服务器快 1~2 秒，最多温和重试刷新 1 次
        if not has_sign and "预约时间" in op_text:
            self.handle.status("当前显示尚未开放，2 秒后温和刷新核对一次...")
            time.sleep(2.2)
            self._goto_jwxk(client, page, list_url)
            found, _ = self._find_lecture_row_in_pages(page, lecture_id, hint_page=found_page)
            if found:
                row = page.locator(row_selector).first
                op_text, has_sign = _inspect_row_state()

        if not has_sign:
            if "已报名" in op_text or "已预约" in op_text:
                return ReservationResult(status="done", message="该讲座当前已处于已预约状态。")
            if "无需报名" in op_text:
                return ReservationResult(status="done", message="此讲座无需报名，可直接前往听讲。")
            if "预约时间" in op_text:
                return ReservationResult(
                    status="not_open",
                    message=f"尚未开放报名（页面显示：{op_text.replace('查看详情', '').strip()}）。",
                )
            return ReservationResult(
                status="closed",
                message=f"当前无法报名（页面显示：{op_text.replace('查看详情', '').strip()}）。",
            )

        # 监听浏览器原生 confirm / alert 对话框
        dialog_messages: list[str] = []

        def _on_dialog(dialog: Dialog) -> None:
            dialog_messages.append(f"[{dialog.type}] {dialog.message}")
            try:
                dialog.accept()
            except Exception:
                pass

        page.on("dialog", _on_dialog)
        try:
            sign_link = row.locator("td").nth(8).locator(
                'a[onclick*="toSign"], a:has-text("报名")'
            ).first
            sign_link.scroll_into_view_if_needed()
            self.handle.status(f"正在为《{title}》点击「报名」...")
            sign_link.click(timeout=8000)
            page.wait_for_timeout(1400)

            # 安全检查：是否弹出验证码或额外输入表单
            captcha_loc = page.locator(
                'img[src*="code" i]:visible, img[src*="captcha" i]:visible, '
                'img[src*="vcode" i]:visible, input[name*="code" i]:visible, '
                'input[name*="captcha" i]:visible'
            )
            if captcha_loc.count() > 0:
                self.handle.status("检测到验证码，请在置顶的 Edge 窗口手动完成报名（完成后关闭窗口）。")
                self.handle.log(f"《{title}》弹出验证码，已暂停自动操作并交由你手动完成。", "warn")
                self._wait_user_close_browser()
                return ReservationResult(
                    status="needs_manual",
                    message="检测到验证码，已交由你在 Edge 窗口手动完成。",
                )

            # 若弹出普通二次确认框（且不含验证码/文本输入框），点击一次确认
            modal_confirm = page.locator(
                ".modal.in button.btn-primary:visible, "
                ".modal.show button.btn-primary:visible, "
                ".jbox-button-focus:visible, "
                ".layui-layer-btn0:visible, "
                'button:has-text("确定"):visible'
            ).first
            extra_inputs = page.locator(
                '.modal.in input[type="text"]:visible, .modal.show input[type="text"]:visible'
            )
            if modal_confirm.count() > 0:
                if extra_inputs.count() > 0:
                    self.handle.status("报名弹窗需要填写额外信息，请在 Edge 窗口手动完成。")
                    self._wait_user_close_browser()
                    return ReservationResult(
                        status="needs_manual",
                        message="报名弹窗需要额外输入，已交由你在 Edge 窗口手动完成。",
                    )
                modal_confirm.click(timeout=5000)
                page.wait_for_timeout(1200)

            # 汇总页面提示信息与最新行状态
            notice_text = ""
            try:
                alert_loc = page.locator(
                    ".alert:visible, .jbox-content:visible, .layui-layer-content:visible, .toast-message:visible"
                ).first
                if alert_loc.count() > 0:
                    notice_text = str(alert_loc.inner_text() or "").strip()
            except Exception:
                pass

            latest_op = ""
            try:
                if page.locator(row_selector).count() > 0:
                    latest_op = str(
                        page.locator(row_selector).first.locator("td").nth(8).inner_text() or ""
                    ).strip()
            except Exception:
                pass

            combined = " | ".join(
                part
                for part in (
                    "；".join(dialog_messages),
                    notice_text,
                    latest_op.replace("查看详情", "").strip(),
                )
                if part
            )
            if any(k in combined for k in ("成功", "已报名", "已预约", "取消")):
                return ReservationResult(status="done", message=f"预约操作完成：{combined}")
            if any(k in combined for k in ("已满", "冲突", "失败", "结束", "不可")):
                return ReservationResult(status="failed", message=f"系统返回提示：{combined}")

            # 若状态不明确，保留窗口稍作提示让用户确认
            return ReservationResult(
                status="done",
                message=f"已执行单次报名点击（页面反馈：{combined or '请刷新列表核对'}）。",
            )
        finally:
            try:
                page.remove_listener("dialog", _on_dialog)
            except Exception:
                pass

    def _wait_user_close_browser(self) -> None:
        while True:
            if self.handle.is_cancelled:
                break
            if not self.session.all_pages():
                break
            self.session.pump_events(500)
