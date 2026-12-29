"""本科期末课程评价 (bkkcpj.ucas.ac.cn) Playwright 自动化驱动层。"""

from __future__ import annotations

import queue
import time
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urljoin

from playwright.sync_api import BrowserContext, Page

from ..config import BKKCPJ_BASE_URL, BKKCPJ_LIST_URL, SEP_CARD_URL
from .eval_rules import (
    EvalFillConfig,
    clean_stem,
    decide_checkbox_answers,
    decide_radio_answer,
    decide_text_answer,
)
from .runner import TaskHandle
from .session import BrowserSessionManager, CancelledError, SepClient


@dataclass
class CoursePollItem:
    """课程评价列表中的单条课程记录。"""

    course_name: str
    teacher: str
    start_time: str
    end_time: str
    status_text: str
    is_pending: bool
    href: str  # 例如 "#/myPoll/fill/389?courseId=312906"

    @property
    def full_url(self) -> str:
        if not self.href:
            return ""
        if self.href.startswith("http"):
            return self.href
        if self.href.startswith("#"):
            return BKKCPJ_BASE_URL.rstrip("/") + "/" + self.href
        return urljoin(BKKCPJ_BASE_URL, self.href)


@dataclass
class FillSummary:
    """单张问卷的自动填充结果摘要。"""

    title: str = ""
    course_name: str = ""
    total_questions: int = 0
    filled_count: int = 0
    skipped_questions: list[str] = field(default_factory=list)
    unfilled_required: int = 0
    submitted: bool = False
    details: list[str] = field(default_factory=list)


class CourseEvalDriver:
    """封装 SEP -> 本科课程评价 (bkkcpj.ucas.ac.cn) 的登录跳转、扫描与智能填充。"""

    def __init__(
        self,
        session: BrowserSessionManager,
        handle: TaskHandle,
        on_course_update: Callable[[str, str, str], None] | None = None,
    ):
        self.session = session
        self.handle = handle
        self.on_course_update = on_course_update or (lambda _course, _state, _detail: None)

    def _emit_course(self, course: str, state: str, detail: str) -> None:
        try:
            self.on_course_update(course, state, detail)
        except Exception:
            pass

    def _is_on_bkkcpj_ready(self, page: Page) -> bool:
        try:
            url = page.url or ""
            if "bkkcpj.ucas.ac.cn" not in url:
                return False
            if page.locator("div.el-table, form.el-form--inline, form.form-container").count() > 0:
                return True
            return "#/myCoursePoll/" in url or "#/myPoll/" in url
        except Exception:
            return False

    def ensure_bkkcpj_list_page(self) -> Page:
        """
        打开可见 Edge 浏览器并确保停留在 https://bkkcpj.ucas.ac.cn/#/myCoursePoll/page。
        若尚未建立 bkkcpj 登录态，则自动经 SEP 工作台「课程学习 -> 教学评估 -> 本科生课程评教」完成 SSO。
        """
        self.handle.check_cancelled()
        ctx = self.session.start(headless=False)
        page = self.session.get_page(headless=False)

        self.handle.status("正在访问本科课程评价系统...")
        try:
            page.goto(BKKCPJ_LIST_URL, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(1500)
        except Exception:
            pass

        if self._is_on_bkkcpj_ready(page) and "sep.ucas.ac.cn" not in (page.url or ""):
            self.session.save_cookies()
            self.handle.session_state(
                "ok",
                "已连通本科课程评价系统（SEP 会话有效）。",
                {"sep": True},
            )
            self.handle.log("已复用现有登录态进入本科课程评价系统。", "success")
            return page

        # 需要经 SEP 完成登录与 SSO 跳转
        client = SepClient(
            self.session,
            headless_first=False,
            on_status=self.handle.status,
            on_sep_authenticated=lambda: self.handle.session_state(
                "ok",
                "SEP 登录成功，正在进入本科课程评价系统...",
                {"sep": True},
            ),
        )
        sep_page = client.ensure_sep_logged_in()
        if "sep.ucas.ac.cn/sepCard/" not in (sep_page.url or ""):
            sep_page.goto(SEP_CARD_URL, wait_until="domcontentloaded", timeout=25000)
            sep_page.wait_for_timeout(1200)

        self.handle.status("正在通过 SEP 跳转「本科生课程评教」...")
        # 1. 点击「课程学习」标签页
        try:
            tab = sep_page.locator("text=课程学习").first
            if tab.count() > 0:
                tab.click(timeout=5000)
                sep_page.wait_for_timeout(1000)
        except Exception:
            pass

        # 2. 找到「本科生课程评教」按钮并提取 SSO 入口或触发弹窗
        eval_btn = sep_page.locator("button:has-text('本科生课程评教')").first
        if eval_btn.count() == 0:
            # 兜底：尝试页面搜索文本链接
            eval_btn = sep_page.locator("text=本科生课程评教").first

        bkk_page: Page | None = None
        if eval_btn.count() > 0:
            # 优先读取 onclick 中的 /portal/site/453/... URL 或监听新标签页
            onclick = ""
            try:
                onclick = str(eval_btn.get_attribute("onclick") or "")
            except Exception:
                onclick = ""

            if "/portal/site/" in onclick:
                import re

                m = re.search(r"['\"](/portal/site/[^'\"]+)['\"]", onclick)
                if m:
                    sso_url = urljoin("https://sep.ucas.ac.cn", m.group(1))
                    bkk_page = ctx.new_page()
                    bkk_page.goto(sso_url, wait_until="domcontentloaded", timeout=30000)
                    bkk_page.wait_for_timeout(1800)

            if bkk_page is None:
                try:
                    with ctx.expect_page(timeout=10000) as popup_info:
                        eval_btn.click(timeout=5000)
                    bkk_page = popup_info.value
                    bkk_page.wait_for_load_state("domcontentloaded", timeout=25000)
                    bkk_page.wait_for_timeout(1500)
                except Exception:
                    pass

        if bkk_page is None:
            # 最后再尝试直接访问
            bkk_page = ctx.new_page()
            bkk_page.goto(BKKCPJ_LIST_URL, wait_until="domcontentloaded", timeout=25000)
            bkk_page.wait_for_timeout(1500)

        if "bkkcpj.ucas.ac.cn" not in (bkk_page.url or ""):
            raise RuntimeError(
                "未能自动跳转到本科课程评价系统（bkkcpj.ucas.ac.cn），请确认 SEP 账号是否有本科课程评教入口。"
            )

        if "#/myCoursePoll/page" not in (bkk_page.url or ""):
            bkk_page.goto(BKKCPJ_LIST_URL, wait_until="domcontentloaded", timeout=25000)
            bkk_page.wait_for_timeout(1200)

        try:
            bkk_page.bring_to_front()
        except Exception:
            pass
        self.session.save_cookies()
        self.handle.session_state(
            "ok",
            "已通过 SEP 单点登录进入本科课程评价系统。",
            {"sep": True},
        )
        self.handle.log("已成功进入本科课程评价系统。", "success")
        return bkk_page

    def _read_table_courses(self, list_page: Page) -> list[CoursePollItem]:
        """解析当前学期表格中的所有课程行。"""
        raw_rows = list_page.evaluate(
            """() => {
                const rows = Array.from(
                    document.querySelectorAll('.el-table__body-wrapper tbody tr.el-table__row')
                );
                return rows.map((tr) => {
                    const cells = Array.from(tr.querySelectorAll('td'));
                    const textOf = (i) => (cells[i] ? (cells[i].innerText || '').trim().replace(/\\s+/g, ' ') : '');
                    const actionCell = cells[cells.length - 1];
                    const link = actionCell ? actionCell.querySelector('a[href]') : null;
                    const btn = actionCell ? actionCell.querySelector('button') : null;
                    const btnText = btn ? (btn.innerText || '').trim() : '';
                    const href = link ? (link.getAttribute('href') || '') : '';
                    const statusText = textOf(4);
                    const isPending = btnText.includes('去填写') || href.includes('/myPoll/fill/') || statusText.includes('未填写');
                    return {
                        course_name: textOf(0),
                        teacher: textOf(1),
                        start_time: textOf(2),
                        end_time: textOf(3),
                        status_text: statusText,
                        is_pending: isPending,
                        href: href,
                    };
                }).filter(r => r.course_name);
            }"""
        )
        items: list[CoursePollItem] = []
        if isinstance(raw_rows, list):
            for row in raw_rows:
                items.append(
                    CoursePollItem(
                        course_name=str(row.get("course_name", "")),
                        teacher=str(row.get("teacher", "")),
                        start_time=str(row.get("start_time", "")),
                        end_time=str(row.get("end_time", "")),
                        status_text=str(row.get("status_text", "")),
                        is_pending=bool(row.get("is_pending", False)),
                        href=str(row.get("href", "")),
                    )
                )
        return items

    def scan_pending_courses(self, list_page: Page) -> tuple[str, list[CoursePollItem]]:
        """
        读取当前学期的未填写课程；如果默认学期为“暂无数据”或无未填写课程，
        自动依次切换下拉框中最近的学期查找活跃的待评课程。
        """
        self.handle.check_cancelled()
        self.handle.status("正在读取期末课程评估列表...")
        try:
            list_page.wait_for_selector("div.el-table", timeout=15000)
        except Exception:
            pass
        list_page.wait_for_timeout(800)

        select_input = list_page.locator('form.el-form--inline input[placeholder="请选择"].el-input__inner').first
        current_term = ""
        try:
            if select_input.count() > 0:
                current_term = str(select_input.input_value() or "").strip()
        except Exception:
            pass

        courses = self._read_table_courses(list_page)
        pending = [c for c in courses if c.is_pending]
        if pending:
            self.handle.log(
                f"当前学期「{current_term or '默认学期'}」发现 {len(pending)} 门未填写课程。",
                "success",
            )
            return current_term, pending

        # 当前学期没有未填写课程，自动遍历下拉框前几个最近学期
        if select_input.count() == 0:
            return current_term, []

        self.handle.status("默认学期暂无未填写课程，正在自动查找活跃学期...")
        try:
            select_input.click(timeout=5000)
            list_page.wait_for_timeout(500)
            option_texts: list[str] = list_page.evaluate(
                """() => {
                    const visibleDropdowns = Array.from(document.querySelectorAll('.el-select-dropdown'))
                        .filter(el => el.offsetParent !== null);
                    const root = visibleDropdowns[visibleDropdowns.length - 1] || document;
                    return Array.from(root.querySelectorAll('.el-select-dropdown__item'))
                        .map(el => (el.innerText || '').trim())
                        .filter(Boolean);
                }"""
            )
            # 先按 Esc 关闭下拉框
            list_page.keyboard.press("Escape")
            list_page.wait_for_timeout(200)
        except Exception:
            return current_term, []

        search_btn = list_page.locator(
            'form.el-form--inline button.el-button--primary:has-text("搜索")'
        ).first

        for term_name in option_texts[:6]:
            self.handle.check_cancelled()
            if term_name == current_term:
                continue
            self.handle.status(f"正在切换学期：{term_name} ...")
            try:
                select_input.click(timeout=5000)
                list_page.wait_for_timeout(350)
                opt_loc = list_page.locator(
                    ".el-select-dropdown:visible .el-select-dropdown__item",
                    has_text=term_name,
                ).first
                if opt_loc.count() == 0:
                    opt_loc = list_page.locator(
                        ".el-select-dropdown__item", has_text=term_name
                    ).first
                opt_loc.click(timeout=5000)
                list_page.wait_for_timeout(300)
                if search_btn.count() > 0:
                    search_btn.click(timeout=5000)
                list_page.wait_for_timeout(1200)
                courses = self._read_table_courses(list_page)
                pending = [c for c in courses if c.is_pending]
                if pending:
                    self.handle.log(
                        f"已自动定位到学期「{term_name}」，共 {len(pending)} 门未填写课程。",
                        "success",
                    )
                    return term_name, pending
            except Exception:
                continue

        return current_term, []

    def fill_questionnaire_page(
        self,
        page: Page,
        config: EvalFillConfig,
        course_name: str = "",
    ) -> FillSummary:
        """
        对当前已打开的问卷填写页 (#/myPoll/fill/...) 执行智能一键填充。
        支持多轮扫描以覆盖点击“有助教”后动态出现的条件题。
        """
        self.handle.check_cancelled()
        summary = FillSummary(course_name=course_name)

        page.wait_for_selector("form.form-container .el-card.box-card", timeout=20000)
        page.wait_for_timeout(500)

        try:
            h3 = page.locator("form.form-container h3").first
            if h3.count() > 0:
                summary.title = str(h3.inner_text() or "").strip()
        except Exception:
            pass

        filled_stems: set[str] = set()

        for _pass in range(3):
            self.handle.check_cancelled()
            cards = page.locator("form.form-container .el-card.box-card")
            card_count = cards.count()
            revealed_more = False

            for idx in range(card_count):
                self.handle.check_cancelled()
                card = cards.nth(idx)
                # 跳过顶部“计分问卷 / 问卷满分：100”信息卡片
                if card.locator(".el-form-item").count() == 0:
                    continue

                stem_loc = card.locator(".el-row .el-col-24").first
                raw_stem = ""
                try:
                    if stem_loc.count() > 0:
                        raw_stem = str(stem_loc.inner_text() or "").strip()
                except Exception:
                    pass
                stem = clean_stem(raw_stem) or f"第 {idx} 题"
                if stem in filled_stems:
                    continue

                # 1. 单选题 (.el-radio-group)
                radio_labels = card.locator(".el-radio-group label.el-radio")
                radio_count = radio_labels.count()
                if radio_count > 0:
                    options: list[str] = []
                    for r_i in range(radio_count):
                        lbl_text = ""
                        try:
                            lbl_text = str(
                                radio_labels.nth(r_i).locator(".el-radio__label").inner_text()
                                or ""
                            ).strip()
                        except Exception:
                            lbl_text = str(radio_labels.nth(r_i).inner_text() or "").strip()
                        options.append(lbl_text)

                    decision = decide_radio_answer(stem, options, config)
                    filled_stems.add(stem)
                    summary.total_questions += 1

                    if decision.action == "select_index" and decision.index is not None:
                        target = radio_labels.nth(decision.index)
                        target.scroll_into_view_if_needed()
                        target.click(timeout=5000)
                        summary.filled_count += 1
                        summary.details.append(f"{stem[:22]} → {decision.chosen_label}")
                        if decision.may_reveal_more:
                            revealed_more = True
                    else:
                        summary.skipped_questions.append(f"{stem}（{decision.note}）")
                    continue

                # 2. 多选题 (.el-checkbox-group，兜底支持)
                cb_labels = card.locator(".el-checkbox-group label.el-checkbox")
                cb_count = cb_labels.count()
                if cb_count > 0:
                    options = []
                    for c_i in range(cb_count):
                        try:
                            txt = str(
                                cb_labels.nth(c_i).locator(".el-checkbox__label").inner_text()
                                or ""
                            ).strip()
                        except Exception:
                            txt = str(cb_labels.nth(c_i).inner_text() or "").strip()
                        options.append(txt)
                    decision = decide_checkbox_answers(stem, options, config)
                    filled_stems.add(stem)
                    summary.total_questions += 1
                    if decision.action == "select_indices" and decision.indices:
                        for pick_i in decision.indices:
                            target = cb_labels.nth(pick_i)
                            target.scroll_into_view_if_needed()
                            cls = str(target.get_attribute("class") or "")
                            if "is-checked" not in cls:
                                target.click(timeout=5000)
                        summary.filled_count += 1
                        summary.details.append(f"{stem[:22]} → {decision.chosen_label}")
                    else:
                        summary.skipped_questions.append(f"{stem}（{decision.note}）")
                    continue

                # 3. 问答题 / 填空题 (textarea.el-textarea__inner)
                textarea = card.locator("textarea.el-textarea__inner, textarea").first
                if textarea.count() > 0:
                    decision = decide_text_answer(stem, config, is_numeric=False)
                    filled_stems.add(stem)
                    summary.total_questions += 1
                    if decision.action == "fill_text":
                        textarea.scroll_into_view_if_needed()
                        textarea.fill(decision.text)
                        summary.filled_count += 1
                        summary.details.append(f"{stem[:22]} → 「{decision.text}」")
                    else:
                        summary.skipped_questions.append(f"{stem}（{decision.note}）")
                    continue

                # 4. 单行文本/数字输入框 (input.el-input__inner)
                text_input = card.locator(
                    'input.el-input__inner:not([type="radio"]):not([type="checkbox"])'
                ).first
                if text_input.count() > 0:
                    input_type = str(text_input.get_attribute("type") or "text").lower()
                    card_text = ""
                    try:
                        card_text = str(card.inner_text() or "")
                    except Exception:
                        pass
                    is_num = input_type == "number" or card.locator(".el-input-number").count() > 0
                    decision = decide_text_answer(
                        stem, config, is_numeric=is_num, unit_hint=card_text
                    )
                    filled_stems.add(stem)
                    summary.total_questions += 1
                    if decision.action == "fill_text":
                        text_input.scroll_into_view_if_needed()
                        text_input.fill(decision.text)
                        summary.filled_count += 1
                        summary.details.append(f"{stem[:22]} → 「{decision.text}」")
                    else:
                        summary.skipped_questions.append(f"{stem}（{decision.note}）")
                    continue

            if revealed_more:
                page.wait_for_timeout(450)
            else:
                break

        # 复核必填项是否仍有未填
        summary.unfilled_required = int(
            page.evaluate(
                """() => {
                    let missing = 0;
                    const items = Array.from(document.querySelectorAll('form.form-container .el-form-item.is-required'));
                    for (const item of items) {
                        const rg = item.querySelector('.el-radio-group');
                        if (rg) {
                            if (!rg.querySelector('label.el-radio.is-checked')) missing++;
                            continue;
                        }
                        const cg = item.querySelector('.el-checkbox-group');
                        if (cg) {
                            if (!cg.querySelector('label.el-checkbox.is-checked')) missing++;
                            continue;
                        }
                        const ta = item.querySelector('textarea');
                        if (ta) {
                            if (!(ta.value || '').trim()) missing++;
                            continue;
                        }
                        const inp = item.querySelector('input:not([type="radio"]):not([type="checkbox"])');
                        if (inp) {
                            if (!(inp.value || '').trim()) missing++;
                        }
                    }
                    return missing;
                }"""
            )
            or 0
        )

        # 滚动到提交按钮位置，方便核对或提交
        submit_btn = page.locator(
            'form.form-container button.el-button--primary:has-text("提交")'
        ).first
        if submit_btn.count() > 0:
            try:
                submit_btn.scroll_into_view_if_needed()
            except Exception:
                pass

        if config.auto_submit and summary.unfilled_required == 0 and submit_btn.count() > 0:
            submit_btn.click(timeout=5000)
            page.wait_for_timeout(600)
            # 若弹出 Element UI 二次确认框则自动确认
            confirm_btn = page.locator(
                ".el-message-box__btns button.el-button--primary"
            ).first
            try:
                if confirm_btn.count() > 0 and confirm_btn.is_visible():
                    confirm_btn.click(timeout=5000)
            except Exception:
                pass
            page.wait_for_timeout(1200)
            summary.submitted = True

        return summary

    def _find_active_fill_page(self, ctx: BrowserContext) -> Page | None:
        """在当前浏览器标签页中查找最新的问卷填写页 (#/myPoll/fill/)。"""
        pages = [p for p in ctx.pages if not p.is_closed()]
        for p in reversed(pages):
            if "#/myPoll/fill/" in (p.url or ""):
                return p
        return None

    def _is_fill_page_completed(self, page: Page) -> bool:
        """判断当前问卷页是否已被用户提交完成或关闭。"""
        if page.is_closed():
            return True
        try:
            url = page.url or ""
            if "#/myPoll/fill/" not in url:
                return True
            # 若页面上出现 Element UI 成功提示消息且表单消失或跳转
            has_success_toast = page.locator(".el-message--success").count() > 0
            if has_success_toast:
                return True
        except Exception:
            return True
        return False

    def run_sequential_mode(
        self,
        config: EvalFillConfig,
        cmd_queue: "queue.Queue[str]",
    ) -> dict[str, int]:
        """
        一站式逐门扫描并自动填充所有未填写课程：
        - 半自动模式下：每门课瞬间填完后，等待你在 Edge 扫一眼并点「提交」（或点工具箱的「下一门」），随后自动进入下一门；
        - 自动提交模式下：校验全部必填项无遗漏后自动提交并进入下一门。
        """
        list_page = self.ensure_bkkcpj_list_page()
        ctx = list_page.context
        term_name, pending = self.scan_pending_courses(list_page)

        if not pending:
            self.handle.log("未发现待填写的期末课程评估问卷。", "warn")
            return {"total": 0, "filled": 0, "submitted": 0}

        total = len(pending)
        filled_courses = 0
        submitted_courses = 0

        for idx, item in enumerate(pending, start=1):
            self.handle.check_cancelled()
            self.handle.progress((idx - 1) / total, f"({idx}/{total}) 正在处理：{item.course_name}")
            self._emit_course(item.course_name, "filling", f"正在打开问卷 ({idx}/{total})...")

            fill_url = item.full_url
            if not fill_url:
                self._emit_course(item.course_name, "warn", "缺少填写链接，已跳过")
                continue

            # 优先通过列表页点击「去填写」按钮打开新标签页（兼容 sessionStorage 鉴权），失败时回退直达 URL
            poll_page: Page | None = None
            try:
                if not list_page.is_closed() and item.href:
                    btn_loc = list_page.locator(f'a[href="{item.href}"] button').first
                    if btn_loc.count() > 0:
                        btn_loc.scroll_into_view_if_needed()
                        with ctx.expect_page(timeout=8000) as popup_info:
                            btn_loc.click(timeout=5000)
                        poll_page = popup_info.value
                        poll_page.wait_for_load_state("domcontentloaded", timeout=25000)
            except Exception:
                poll_page = None

            if poll_page is None:
                poll_page = ctx.new_page()
                poll_page.goto(fill_url, wait_until="domcontentloaded", timeout=30000)

            try:
                poll_page.bring_to_front()
                summary = self.fill_questionnaire_page(poll_page, config, course_name=item.course_name)
                filled_courses += 1

                msg = f"已填 {summary.filled_count}/{summary.total_questions} 题"
                if summary.skipped_questions:
                    msg += f" · {len(summary.skipped_questions)} 题待确认"
                if summary.unfilled_required > 0:
                    msg += f" · {summary.unfilled_required} 个必填未填"

                if summary.submitted:
                    submitted_courses += 1
                    self._emit_course(item.course_name, "done", f"{msg} · 已自动提交")
                    self.handle.log(f"[{idx}/{total}] {item.course_name}：{msg}（已自动提交）", "success")
                    poll_page.wait_for_timeout(800)
                    if not poll_page.is_closed():
                        poll_page.close()
                    continue

                # 半自动模式：等待用户确认并手动点提交，或点击“下一门”/“重新填充”
                self._emit_course(item.course_name, "ready", f"{msg} · 请在 Edge 核对后点「提交」")
                self.handle.log(
                    f"[{idx}/{total}] {item.course_name}：{msg}。请在 Edge 窗口核对并点击「提交」（提交或关闭标签页后自动切下一门）。",
                    "info",
                )
                self.handle.status(
                    f"({idx}/{total}) 已填好《{item.course_name}》，等待你点击「提交」或工具箱「下一门」..."
                )

                while True:
                    self.handle.check_cancelled()
                    if self._is_fill_page_completed(poll_page):
                        submitted_courses += 1
                        self._emit_course(item.course_name, "done", f"{msg} · 已提交/完成")
                        self.handle.log(f"检测到《{item.course_name}》已完成，准备进入下一门。", "success")
                        time.sleep(0.5)
                        break

                    # 检查用户是否关闭了整个浏览器
                    if not [p for p in ctx.pages if not p.is_closed()]:
                        raise CancelledError("浏览器窗口已关闭，结束本次填充任务。")

                    try:
                        cmd = cmd_queue.get_nowait()
                    except queue.Empty:
                        cmd = ""

                    if cmd == "next_course":
                        self._emit_course(item.course_name, "warn", f"{msg} · 已手动跳过")
                        self.handle.log(f"已跳过《{item.course_name}》，进入下一门。", "warn")
                        break
                    if cmd == "fill_active":
                        target_p = self._find_active_fill_page(ctx) or poll_page
                        re_sum = self.fill_questionnaire_page(target_p, config, course_name=item.course_name)
                        self.handle.log(
                            f"已重新填充《{item.course_name}》：{re_sum.filled_count}/{re_sum.total_questions} 题。",
                            "success",
                        )

                    time.sleep(0.25)
            finally:
                try:
                    if not poll_page.is_closed() and self._is_fill_page_completed(poll_page):
                        poll_page.close()
                except Exception:
                    pass

        self.handle.progress(1.0, f"全部处理完成（{term_name}）")
        return {"total": total, "filled": filled_courses, "submitted": submitted_courses}

    def run_interactive_companion_mode(
        self,
        get_config: Callable[[], EvalFillConfig],
        cmd_queue: "queue.Queue[str]",
    ) -> dict[str, int]:
        """
        自由伴随模式：保持评教 Edge 浏览器常驻打开；
        你自己点击任意想评的课程，随时在工具箱里点「一键填充当前问卷页」即可瞬间填满！
        """
        list_page = self.ensure_bkkcpj_list_page()
        ctx = list_page.context
        term_name, pending = self.scan_pending_courses(list_page)
        if pending:
            for item in pending:
                self._emit_course(item.course_name, "pending", f"{item.teacher} · 待填写")

        self.handle.status(
            f"伴随模式运行中（{term_name or '评教系统'}）：在 Edge 点开任意课程后，点击「一键填充当前问卷页」即可。"
        )
        self.handle.log(
            "伴随模式已就绪：请在 Edge 中点开任意课程「去填写」，然后点击工具箱的「⚡ 一键填充当前问卷页」。关闭 Edge 即结束。",
            "info",
        )

        filled_count = 0
        while True:
            self.handle.check_cancelled()
            self.session.pump_events(120)
            alive = [p for p in ctx.pages if not p.is_closed()]
            if not alive:
                break

            try:
                cmd = cmd_queue.get(timeout=0.2)
            except queue.Empty:
                continue

            if cmd == "fill_active":
                fill_page = self._find_active_fill_page(ctx)
                if fill_page is None:
                    self.handle.log(
                        "当前未检测到已打开的问卷填写页（请先在 Edge 里点击某门课的「去填写」）。",
                        "warn",
                    )
                    continue
                cfg = get_config()
                self.handle.status("正在智能填充当前打开的问卷...")
                fill_page.bring_to_front()
                summary = self.fill_questionnaire_page(fill_page, cfg)
                filled_count += 1
                label = summary.title or "当前问卷"
                msg = f"已填 {summary.filled_count}/{summary.total_questions} 题"
                if summary.unfilled_required > 0:
                    msg += f"（仍有 {summary.unfilled_required} 个必填项需人工核对）"
                elif summary.submitted:
                    msg += "（已自动提交）"
                else:
                    msg += "（请核对后点击「提交」）"
                self._emit_course(label, "done" if summary.submitted else "ready", msg)
                self.handle.log(f"填充完成：{label} — {msg}", "success")
                self.handle.status("伴随模式运行中：可继续打开下一门课并点击「一键填充当前问卷页」。")
            elif cmd == "rescan":
                if not list_page.is_closed():
                    _, new_pending = self.scan_pending_courses(list_page)
                    self.handle.log(f"重新扫描完成：当前剩余 {len(new_pending)} 门未填写课程。", "info")

        return {"filled": filled_count}
