"""UCAS SEP 工具包基础框架与本科期末评教规则引擎测试。"""

from __future__ import annotations

import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import requests

from app.core.eval_rules import (
    EvalFillConfig,
    clean_stem,
    decide_checkbox_answers,
    decide_radio_answer,
    decide_text_answer,
)
from app.core.jwxk_http import (
    JwxkHttpClient,
    JwxkSessionExpiredError,
    is_jwxk_response_valid,
    load_cookies_into_session,
    parse_coursetime_html,
    parse_lecture_detail_html,
    parse_lecture_table_html,
    parse_selected_courses_html,
    parse_student_stat_html,
)
from app.core.lecture_models import (
    LectureFilter,
    LectureItem,
    LectureStateStore,
    ScheduledReservation,
    build_lecture_ics,
    collect_topics,
    extract_lecture_id,
    filter_lectures,
    parse_action_cell,
)
from app.core.mooc_http import (
    MoocHttpClient,
    MoocSessionExpiredError,
    is_mooc_response_valid,
    parse_course_context_html,
    parse_courses_html,
    parse_resources_html,
    parse_semesters_html,
    parse_works_html,
)
from app.core.mooc_models import (
    MoocAssignment,
    MoocCourse,
    MoocResource,
    MoocSemester,
    MoocStateStore,
    build_folder_index,
    build_local_resource_path,
    collect_resources_in_folder,
    is_resource_downloaded,
    parse_remaining_minutes,
    sort_assignments_for_display,
)
from app.core.runner import TaskEvent, TaskHandle, TaskRunner
from app.core.schedule import (
    ScheduleStore,
    TermSchedule,
    detect_lecture_conflicts,
    parse_coursetime_blocks,
    pick_active_semester,
)
from app.core.session import _sanitize_cookies_for_restore, is_sep_authenticated_url
from app.storage import SettingsStore
from app.theme import THEME_ORDER, ThemeManager
from app.tools.registry import build_default_registry
from app.ui.main_window import SepToolkitApp, compute_centered_half_geometry


class EvalRulesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = EvalFillConfig(
            homework_option="1小时及以下",
            homework_text="1h",
            comment_text="非常好",
            ta_policy="no_ta",
        )

    def test_likert_and_recommendation_radio(self) -> None:
        # 理论课 / 实验课 / 体育课：非常符合
        d1 = decide_radio_answer(
            "*Q1.课程教学目标明确，安排清晰合理。（单选题）",
            ["非常符合", "比较符合", "一般", "不太符合", "非常不符合"],
            self.cfg,
        )
        self.assertEqual(d1.action, "select_index")
        self.assertEqual(d1.index, 0)
        self.assertEqual(d1.chosen_label, "非常符合")

        # 满意度题：非常满意
        d2 = decide_radio_answer(
            "*Q14.学习本课程给我带来的个人收获满意度是：（单选题）",
            ["非常满意", "比较满意", "一般", "不太满意", "非常不满意"],
            self.cfg,
        )
        self.assertEqual(d2.index, 0)
        self.assertEqual(d2.chosen_label, "非常满意")

        # 讲座模板：非常同意（即使倒序也能准确选到最高正向项）
        d3 = decide_radio_answer(
            "*Q1.讲座主题鲜明。（单选题）",
            ["非常不同意", "不同意", "一般", "同意", "非常同意"],
            self.cfg,
        )
        self.assertEqual(d3.index, 4)
        self.assertEqual(d3.chosen_label, "非常同意")

        # 推荐题：会 / 不会
        d4 = decide_radio_answer(
            "*Q18.我会向其他同学推荐本课程。（单选题）",
            ["会", "不会"],
            self.cfg,
        )
        self.assertEqual(d4.index, 0)
        self.assertEqual(d4.chosen_label, "会")

    def test_homework_hours_radio_and_input(self) -> None:
        options = ["超过4小时", "3（不含）-4小时", "2（不含）-3小时", "1（不含）-2小时", "1小时及以下"]
        d = decide_radio_answer(
            "*Q13.我平均每周课后投入本课程学习（含完成作业）的时间大约为：（单选题）",
            options,
            self.cfg,
        )
        self.assertEqual(d.action, "select_index")
        self.assertEqual(d.index, 4)
        self.assertEqual(d.chosen_label, "1小时及以下")

        # 若某课程使用文本框或数字框填写作业耗时
        d_text = decide_text_answer("平均每周完成作业需要的时间", self.cfg, is_numeric=False)
        self.assertEqual(d_text.text, "1h")

        d_num = decide_text_answer("平均每周完成作业需要的时间", self.cfg, is_numeric=True)
        self.assertEqual(d_num.text, "1")

    def test_ta_gate_policies(self) -> None:
        stem = "*Q15.本课程是否有助教？（单选题）"
        opts = ["有助教", "无助教"]

        d_no = decide_radio_answer(stem, opts, EvalFillConfig(ta_policy="no_ta"))
        self.assertEqual(d_no.index, 1)
        self.assertFalse(d_no.may_reveal_more)

        d_yes = decide_radio_answer(stem, opts, EvalFillConfig(ta_policy="has_ta"))
        self.assertEqual(d_yes.index, 0)
        self.assertTrue(d_yes.may_reveal_more)

        d_skip = decide_radio_answer(stem, opts, EvalFillConfig(ta_policy="skip"))
        self.assertEqual(d_skip.action, "skip")

    def test_open_comment_textarea(self) -> None:
        d = decide_text_answer("*Q19.我对本课程的整体感受或对老师的建议是：（问答题）", self.cfg)
        self.assertEqual(d.action, "fill_text")
        self.assertEqual(d.text, "非常好")

    def test_reverse_sensitive_question_safety_guard(self) -> None:
        d = decide_radio_answer(
            "教师在授课中是否存在无故停课或不当言论问题？",
            ["是", "否"],
            self.cfg,
        )
        self.assertEqual(d.action, "select_index")
        self.assertEqual(d.index, 1)
        self.assertEqual(d.chosen_label, "否")

    def test_checkbox_guard_and_stem_cleanup(self) -> None:
        self.assertEqual(clean_stem("  *Q1.课程目标明确  "), "Q1.课程目标明确")
        d = decide_checkbox_answers(
            "本课程存在哪些不足？", ["内容枯燥", "进度过快", "无"], self.cfg
        )
        self.assertEqual(d.indices, (2,))


class FrameworkCoreTests(unittest.TestCase):
    def test_settings_store_persistence_and_tool_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            store = SettingsStore(path=path)
            self.assertEqual(store.get("theme"), "cream")

            store.set("theme", "sage")
            store.set_tool_config("course_eval", {"comment_text": "非常好", "ta_policy": "has_ta"})

            reloaded = SettingsStore(path=path)
            self.assertEqual(reloaded.get("theme"), "sage")
            self.assertEqual(
                reloaded.get_tool_config("course_eval"),
                {"comment_text": "非常好", "ta_policy": "has_ta"},
            )

    def test_theme_manager_notifies_listeners(self) -> None:
        mgr = ThemeManager("cream")
        received: list[str] = []
        mgr.subscribe(lambda p: received.append(p.key))

        for key in ("sage", "mistBlue", "blushOat", "duskLilac", "darkInk", "pitch", "obsidian", "forest", "midnight", "cream"):
            mgr.set_theme(key)
        self.assertEqual(
            received,
            ["sage", "mist", "blush", "lilac", "dark", "pitch", "obsidian", "forest", "midnight", "cream"],
        )
        self.assertEqual(len(THEME_ORDER), 10)

        mgr.set_theme("nonexistent")
        self.assertEqual(mgr.key, "cream")

    def test_default_registry_contains_core_views(self) -> None:
        reg = build_default_registry()
        ids = [t.tool_id for t in reg.list_all()]
        self.assertIn("overview", ids)
        self.assertIn("course_eval", ids)
        self.assertIn("lecture_assistant", ids)
        self.assertIn("mooc_assistant", ids)
        self.assertIn("portal_launcher", ids)
        self.assertIn("settings", ids)
        self.assertEqual(len(reg.list_by_category("sep_tools")), 4)

    def test_task_runner_lifecycle_and_cancellation(self) -> None:
        runner = TaskRunner()

        def ok_job(handle: TaskHandle) -> int:
            handle.status("处理中")
            handle.progress(0.5, "一半")
            handle.log("完成一步", "info")
            return 42

        self.assertTrue(runner.submit("示例任务", ok_job))
        deadline = time.time() + 3.0
        while runner.is_running and time.time() < deadline:
            time.sleep(0.02)
        events = runner.drain_events()
        kinds = [e.kind for e in events]
        self.assertIn("started", kinds)
        self.assertIn("finished", kinds)
        finished = [e for e in events if e.kind == "finished"][-1]
        self.assertTrue(finished.payload["ok"])
        self.assertEqual(finished.payload["result"], 42)

        def slow_job(handle: TaskHandle) -> None:
            for _ in range(100):
                handle.check_cancelled()
                time.sleep(0.02)

        self.assertTrue(runner.submit("长任务", slow_job))
        self.assertFalse(runner.submit("冲突任务", ok_job))
        self.assertTrue(runner.cancel())

        deadline = time.time() + 3.0
        while runner.is_running and time.time() < deadline:
            time.sleep(0.02)
        events = runner.drain_events()
        finished = [e for e in events if e.kind == "finished"][-1]
        self.assertFalse(finished.payload["ok"])
        self.assertTrue(finished.payload["cancelled"])

    def test_cookie_sanitization_and_sep_url_detection(self) -> None:
        future = time.time() + 3600
        past = time.time() - 60
        raw = [
            {"name": "JSESSIONID", "value": "abc", "domain": "sep.ucas.ac.cn", "path": "/", "expires": -1},
            {"name": "sepuser", "value": "xyz", "domain": ".ucas.ac.cn", "path": "/", "expires": future, "sameSite": "Lax"},
            {"name": "expired_ck", "value": "old", "domain": "sep.ucas.ac.cn", "path": "/", "expires": past},
        ]
        cleaned = _sanitize_cookies_for_restore(raw)
        names = [c["name"] for c in cleaned]
        self.assertEqual(names, ["JSESSIONID", "sepuser"])
        self.assertNotIn("expires", cleaned[0])
        self.assertIn("expires", cleaned[1])

        self.assertTrue(is_sep_authenticated_url("https://sep.ucas.ac.cn/sepCard/card"))
        self.assertTrue(is_sep_authenticated_url("https://sep.ucas.ac.cn/appStore"))
        self.assertFalse(is_sep_authenticated_url("https://sep.ucas.ac.cn/"))
        self.assertFalse(is_sep_authenticated_url("https://sep.ucas.ac.cn/?loginFrom=/appStore"))
        self.assertFalse(is_sep_authenticated_url("https://sep.ucas.ac.cn/slogin"))

    def test_centered_half_screen_geometry(self) -> None:
        w, h, x, y = compute_centered_half_geometry(2560, 1600)
        area_ratio = (w * h) / (2560 * 1600)
        self.assertAlmostEqual(area_ratio, 0.5, delta=0.02)
        self.assertEqual(x, (2560 - w) // 2)
        self.assertGreaterEqual(y, 0)

    def test_gui_smoke_navigation_and_theme_switch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = SettingsStore(path=Path(tmp) / "settings.json")
            app = SepToolkitApp(settings=settings)
            try:
                app.root.withdraw()
                app.root.update_idletasks()
                for tid in (
                    "overview",
                    "course_eval",
                    "lecture_assistant",
                    "mooc_assistant",
                    "portal_launcher",
                    "settings",
                    "mooc_assistant",
                ):
                    app.select_tool(tid)
                    app.root.update_idletasks()
                for theme_key in THEME_ORDER:
                    app.theme_manager.set_theme(theme_key)
                    app.root.update_idletasks()
                app._handle_event(
                    TaskEvent(
                        kind="session_state",
                        payload={
                            "sep_state": "ok",
                            "detail": "实时更新测试",
                            "subsystems": {"sep": True, "jwxk": True, "mooc": False},
                        },
                    )
                )
                self.assertEqual(app.get_session_snapshot()[0], "ok")
                app.root.update_idletasks()
            finally:
                app.root.destroy()


class LectureModelsTests(unittest.TestCase):
    def test_parse_action_cell_all_jwxk_statuses(self) -> None:
        k1, t1, s1, e1 = parse_action_cell("查看详情 报名", has_sign_link=True)
        self.assertEqual((k1, t1, s1, e1), ("open", "可报名", "", ""))

        k2, t2, s2, e2 = parse_action_cell(
            "查看详情 预约时间：2026-12-31 00:00~2027-01-29 23:00",
            has_sign_link=False,
        )
        self.assertEqual(k2, "upcoming")
        self.assertIn("12-31 00:00", t2)
        self.assertEqual(s2, "2026-12-31 00:00")
        self.assertEqual(e2, "2027-01-29 23:00")

        k3, t3, _, _ = parse_action_cell("查看详情 此讲座无需报名 预约已结束", has_sign_link=False)
        self.assertEqual(k3, "closed")
        self.assertIn("已结束", t3)

        k4, t4, _, _ = parse_action_cell("查看详情 此讲座无需报名", has_sign_link=False)
        self.assertEqual((k4, t4), ("exempt", "无需报名"))

        self.assertEqual(extract_lecture_id("/subject/7288/humanityView"), "7288")
        self.assertEqual(extract_lecture_id("/subject/8829/view"), "8829")

    def test_topic_collection_and_multi_filter(self) -> None:
        items = [
            LectureItem(
                lecture_id="7288",
                category="humanities",
                topic="明德讲堂",
                title="少年牛顿的知识世界",
                hours="2",
                location="主会场：雁栖湖 - 教一楼101",
                lecture_time="2026-12-31 15:30-17:30",
                audience="全校学生",
                speaker="张三",
                department="人文学院",
                status_kind="open",
                status_text="可报名",
            ),
            LectureItem(
                lecture_id="8829",
                category="frontier",
                topic="科学前沿进展名家系列讲座Ⅲ",
                title="量子计算前沿进展",
                hours="2",
                location="主会场：玉泉路 - 礼堂",
                lecture_time="2026-12-30 14:00-16:00",
                audience="本科生",
                speaker="李四",
                department="玉泉书院",
                status_kind="upcoming",
                status_text="待开放 12-29 12:00",
                reserve_start="2026-12-29 12:00",
            ),
            LectureItem(
                lecture_id="9307",
                category="frontier",
                topic="强磁场：超导磁体技术前沿及应用",
                title="高温超导电机现状",
                hours="2",
                location="主会场：雁栖湖 - 教一楼215",
                lecture_time="2026-12-28 18:30-20:05",
                audience="全校研究生",
                speaker="王磊",
                department="电子学院",
                status_kind="closed",
                status_text="预约已结束",
            ),
        ]

        self.assertEqual(
            collect_topics(items, "frontier"),
            ["科学前沿进展名家系列讲座Ⅲ", "强磁场：超导磁体技术前沿及应用"],
        )

        # 默认隐藏已结束 + 按本科生筛选
        res = filter_lectures(items, LectureFilter(audience="本科生", hide_closed=True))
        self.assertEqual([x.lecture_id for x in res], ["7288", "8829"])

        # 按专题 + 关键词 + 校区精准过滤
        res2 = filter_lectures(
            items,
            LectureFilter(
                topic="科学前沿进展名家系列讲座Ⅲ",
                keywords="量子, 物理",
                campus="玉泉路",
                only_reservable=True,
            ),
        )
        self.assertEqual([x.lecture_id for x in res2], ["8829"])

        # 排除词生效
        res3 = filter_lectures(items, LectureFilter(exclude_keywords="牛顿", hide_closed=True))
        self.assertEqual([x.lecture_id for x in res3], ["8829"])

    def test_ics_export_and_state_store_diff(self) -> None:
        item = LectureItem(
            lecture_id="7288",
            category="humanities",
            topic="明德讲堂",
            title="少年牛顿的知识世界",
            hours="2",
            location="主会场：雁栖湖 - 教一楼101",
            lecture_time="2026-12-31 15:30-17:30",
            audience="全校学生",
            speaker="张三",
            department="人文学院",
            status_kind="open",
            status_text="可报名",
            detail_url="https://jwxk.ucas.ac.cn/subject/7288/humanityView",
        )
        ics = build_lecture_ics(item)
        self.assertIn("BEGIN:VCALENDAR", ics)
        self.assertIn("DTSTART;TZID=Asia/Shanghai:20261231T153000", ics)
        self.assertIn("DTEND;TZID=Asia/Shanghai:20261231T173000", ics)
        self.assertIn("TRIGGER:-PT30M", ics)

        with tempfile.TemporaryDirectory() as tmp:
            store = LectureStateStore(path=Path(tmp) / "lectures_state.json")
            snap1, new1 = store.merge_fresh_lectures([item], humanities_stat="累计听讲座 16 次，其中有效 15 次")
            self.assertEqual(new1, 0)  # 首次建立基线不全部标新
            self.assertFalse(snap1.lectures[0].is_new)

            item2 = LectureItem(
                lecture_id="7299",
                category="humanities",
                topic="明德讲堂",
                title="新增测试讲座",
                hours="2",
                location="主会场：玉泉路",
                lecture_time="2027-01-05 19:00-21:00",
                audience="本科生",
                speaker="王五",
                department="人文学院",
                status_kind="upcoming",
                status_text="待开放 01-02 12:00",
            )
            snap2, new2 = store.merge_fresh_lectures([item, item2])
            self.assertEqual(new2, 1)
            self.assertTrue(snap2.lectures[1].is_new)

            snap2.scheduled.append(
                ScheduledReservation(
                    uid=item2.uid,
                    lecture_id=item2.lecture_id,
                    category=item2.category,
                    topic=item2.topic,
                    title=item2.title,
                    lecture_time=item2.lecture_time,
                    location=item2.location,
                    list_url="https://jwxk.ucas.ac.cn/subject/humanityLecture",
                    detail_url="",
                    page_num=1,
                    trigger_at="2027-01-02 12:00:00",
                )
            )
            store.save(snap2)
            reloaded = store.load()
            self.assertEqual(len(reloaded.scheduled), 1)
            self.assertEqual(reloaded.scheduled[0].trigger_at, "2027-01-02 12:00:00")


class ScheduleConflictTests(unittest.TestCase):
    def test_parse_coursetime_and_soft_conflict_detection(self) -> None:
        blocks = [
            {
                "time_text": "星期一： 第3、4节。",
                "location": "教三楼307",
                "weeks_text": "1、2、3、4、5、6、7、8、9、10、11、12、13、14、15、16、17、18",
            },
            {
                "time_text": "星期六： 第3、4节。",
                "location": "教三楼307",
                "weeks_text": "6",  # 单次调休补课，无基准日期时不应造成每周六误判
            },
        ]
        slots = parse_coursetime_blocks("312906", "数学物理方法", blocks)
        self.assertEqual(len(slots), 2)
        self.assertEqual(slots[0].weekday, 1)
        self.assertEqual(slots[0].periods, [3, 4])

        sched = TermSchedule(
            term_name="2026—2027学年(秋)第一学期",
            course_count=1,
            slots=slots,
        )

        # 2026-12-28 是星期一，10:25-12:00 与周一第3、4节（10:30-12:10）重叠 -> 软冲突命中
        hits_mon = detect_lecture_conflicts("2026-12-28 10:25-12:00", sched)
        self.assertEqual(hits_mon, ["数学物理方法"])

        # 2026-12-28 13:30-15:30（周一午后）不重叠 -> 无冲突
        self.assertEqual(detect_lecture_conflicts("2026-12-28 13:30-15:30", sched), [])

        # 2026-12-26 是星期六，无 term_start_date 时自动忽略单次周六补课块 -> 不误判
        self.assertEqual(detect_lecture_conflicts("2026-12-26 10:30-12:00", sched), [])

        # 学期自动识别（12月匹配当年秋季学期，而非次年春季选课学期）
        terms = ["2026—2027学年(春)第二学期", "2026—2027学年(秋)第一学期", "2025—2026学年(春)第二学期"]
        self.assertEqual(
            pick_active_semester(terms, today=date(2026, 12, 29)),
            "2026—2027学年(秋)第一学期",
        )

        with tempfile.TemporaryDirectory() as tmp:
            st = ScheduleStore(path=Path(tmp) / "schedule_cache.json")
            st.save(sched)
            loaded = st.load()
            self.assertEqual(loaded.course_count, 1)
            self.assertEqual(len(loaded.slots), 2)


class FastPathAndCacheTests(unittest.TestCase):
    def _build_table_html(self, start_id: int, count: int) -> str:
        rows = []
        for i in range(count):
            lid = start_id + i
            if i == 0:
                op = f'<a href="/subject/{lid}/humanityView">查看详情</a> <a href="#" onclick="toSign(\'{lid}\',\'2026-12-31 15:30-17:30\')">报名</a>'
            elif i == 1:
                op = f'<a href="/subject/{lid}/humanityView">查看详情</a> 预约时间：2026-12-31 00:00~2027-01-29 23:00'
            else:
                op = f'<a href="/subject/{lid}/humanityView">查看详情</a> 此讲座无需报名'
            rows.append(
                f"<tr><td>明德讲堂</td><td>测试讲座{lid}</td><td>2</td>"
                f"<td>主会场：玉泉路</td><td>2026-12-31 15:30-17:30</td>"
                f"<td>全校学生</td><td>主讲{i}</td><td>人文学院</td><td>{op}</td></tr>"
            )
        return (
            '<html><body><form id="frm" method="post">'
            '<input type="text" name="lectureName" value="">'
            '<input type="hidden" name="pageNum" value="1">'
            '</form><table class="table"><tbody>'
            + "".join(rows)
            + "</tbody></table></body></html>"
        )

    def test_html_parsers_for_lectures_detail_stat_and_schedule(self) -> None:
        html = self._build_table_html(7200, 3)
        items, fields = parse_lecture_table_html(
            html, "humanities", "https://jwxk.ucas.ac.cn/subject/humanityLecture", page_num=1
        )
        self.assertEqual(len(items), 3)
        self.assertEqual(fields.get("pageNum"), "1")
        self.assertEqual(items[0].status_kind, "open")
        self.assertEqual(items[1].status_kind, "upcoming")
        self.assertEqual(items[1].reserve_start, "2026-12-31 00:00")
        self.assertEqual(items[2].status_kind, "exempt")

        detail_html = (
            '<div id="existsfiles"><table>'
            "<tr><th>讲座名称：</th><td>少年牛顿的世界</td></tr>"
            "<tr><th>主会场地点：</th><td>雁栖湖 教一楼101</td></tr>"
            "<tr><th>讲座介绍：</th><td>精彩内容介绍</td></tr>"
            "</table></div>"
        )
        detail = parse_lecture_detail_html(detail_html)
        self.assertEqual(detail["讲座名称"], "少年牛顿的世界")
        self.assertEqual(detail["讲座介绍"], "精彩内容介绍")

        stat = parse_student_stat_html("<div>统计信息：累计听讲座 16 次，其中有效 15 次</div>")
        self.assertEqual(stat, "累计听讲座 16 次，其中有效 15 次")

        selected_html = (
            '<table class="table"><thead><tr>'
            "<th>序号</th><th>课程编码</th><th>课程名称</th><th>学分</th>"
            "<th>必修</th><th>课程类别</th><th>中期退课结果</th><th>学期</th>"
            "</tr></thead><tbody>"
            '<tr><td>1</td><td>B1</td><td><a href="/course/coursetime/312906">数学物理方法</a></td>'
            "<td>4</td><td>是</td><td>专业</td><td></td><td>2026—2027学年(秋)第一学期</td></tr>"
            '<tr><td>2</td><td>B2</td><td><a href="/course/coursetime/999999">已退课程</a></td>'
            "<td>2</td><td>否</td><td>选修</td><td>退课成功</td><td>2026—2027学年(秋)第一学期</td></tr>"
            "</tbody></table>"
        )
        courses = parse_selected_courses_html(selected_html)
        self.assertEqual(len(courses), 1)
        self.assertEqual(courses[0]["name"], "数学物理方法")

        ct_html = (
            "<table>"
            "<tr><th>上课时间</th><td>星期一： 第3、4节。</td></tr>"
            "<tr><th>上课地点</th><td>教三楼307</td></tr>"
            "<tr><th>上课周次</th><td>1、2、3、4、5</td></tr>"
            "</table>"
        )
        slots = parse_coursetime_html(ct_html, "312906", "数学物理方法")
        self.assertEqual(len(slots), 1)
        self.assertEqual(slots[0].weekday, 1)
        self.assertEqual(slots[0].periods, [3, 4])

    def test_cookie_domain_isolation_and_expiry_detection(self) -> None:
        self.assertFalse(is_jwxk_response_valid("https://jwxk.ucas.ac.cn/redirect", 200, "ok"))
        self.assertFalse(
            is_jwxk_response_valid(
                "https://jwxk.ucas.ac.cn/subject/lecture", 200, "你的会话已失效，请重新登录"
            )
        )
        self.assertTrue(
            is_jwxk_response_valid("https://jwxk.ucas.ac.cn/subject/lecture", 200, "<table></table>")
        )

        with tempfile.TemporaryDirectory() as tmp:
            ck_path = Path(tmp) / "cookies.json"
            ck_path.write_text(
                '[{"name":"JSESSIONID","value":"sep_val","domain":"sep.ucas.ac.cn","path":"/","expires":-1},'
                '{"name":"JSESSIONID","value":"jwxk_val","domain":"jwxk.ucas.ac.cn","path":"/","expires":-1}]',
                encoding="utf-8",
            )
            sess = requests.Session()
            count = load_cookies_into_session(sess, ck_path)
            self.assertEqual(count, 2)

            client = JwxkHttpClient(cookies_path=ck_path)
            cloned = client.clone()
            # 两个不同域名的同名 JSESSIONID 不冲突且都完整保留
            domains = {c.domain: c.value for c in cloned.session.cookies if c.name == "JSESSIONID"}
            self.assertEqual(domains["sep.ucas.ac.cn"], "sep_val")
            self.assertEqual(domains["jwxk.ucas.ac.cn"], "jwxk_val")

    def test_http_incremental_early_stop_and_fallback_error(self) -> None:
        page1_html = self._build_table_html(8000, 15)
        page2_html = self._build_table_html(7000, 15)

        fake_session = MagicMock(spec=requests.Session)
        resp1 = MagicMock(url="https://jwxk.ucas.ac.cn/subject/humanityLecture", status_code=200, text=page1_html, apparent_encoding="utf-8", encoding="utf-8")
        resp2 = MagicMock(url="https://jwxk.ucas.ac.cn/subject/humanityLecture", status_code=200, text=page2_html, apparent_encoding="utf-8", encoding="utf-8")
        fake_session.get.return_value = resp1
        fake_session.post.return_value = resp2

        client = JwxkHttpClient(session=fake_session)
        # 情况 1：第 1 页末尾 3 条已在本地缓存中 -> 增量模式早停，不请求第 2 页
        known = {f"humanities:{lid}" for lid in range(8012, 8015)}
        items, pages_used = client.fetch_category_lectures(
            "humanities",
            "https://jwxk.ucas.ac.cn/subject/humanityLecture",
            max_pages=3,
            known_uids=known,
            incremental=True,
        )
        self.assertEqual(pages_used, 1)
        self.assertEqual(len(items), 15)
        fake_session.post.assert_not_called()

        # 情况 2：全量模式 -> 继续翻页拉取第 2 页
        items_full, pages_full = client.fetch_category_lectures(
            "humanities",
            "https://jwxk.ucas.ac.cn/subject/humanityLecture",
            max_pages=2,
            known_uids=known,
            incremental=False,
        )
        self.assertEqual(pages_full, 2)
        self.assertEqual(len(items_full), 30)
        fake_session.post.assert_called_once()

        # 情况 3：会话过期跳转到 /redirect -> 抛出 JwxkSessionExpiredError 触发 Edge 兜底
        expired_session = MagicMock(spec=requests.Session)
        expired_session.get.return_value = MagicMock(
            url="https://jwxk.ucas.ac.cn/redirect", status_code=200, text="你的会话已失效"
        )
        exp_client = JwxkHttpClient(session=expired_session)
        with self.assertRaises(JwxkSessionExpiredError):
            exp_client.fetch_category_lectures(
                "humanities", "https://jwxk.ucas.ac.cn/subject/humanityLecture"
            )

    def test_incremental_merge_and_detail_cache_ttl(self) -> None:
        def _mk(lid: str, status: str = "upcoming", text: str = "待开放") -> LectureItem:
            return LectureItem(
                lecture_id=lid,
                category="humanities",
                topic="明德讲堂",
                title=f"讲座{lid}",
                hours="2",
                location="玉泉路",
                lecture_time="2026-12-31 15:00-17:00",
                audience="全校学生",
                speaker="主讲",
                department="人文学院",
                status_kind=status,
                status_text=text,
            )

        with tempfile.TemporaryDirectory() as tmp:
            store = LectureStateStore(path=Path(tmp) / "lectures_state.json")
            # 首次全量缓存 3 场
            snap1, new1 = store.merge_fresh_lectures(
                [_mk("101"), _mk("102"), _mk("103")],
                humanities_stat="累计听讲座 16 次，其中有效 15 次",
                incremental=False,
                refreshed_categories={"humanities"},
                stats_refreshed=True,
            )
            self.assertEqual(new1, 0)
            self.assertFalse(store.stats_need_refresh(snap1))

            # 增量刷新只拉回 1 页（包含新增 104 + 状态已变的 101），旧的 102/103 应被完整保留！
            snap2, new2 = store.merge_fresh_lectures(
                [_mk("104", "open", "可报名"), _mk("101", "open", "可报名")],
                incremental=True,
                refreshed_categories={"humanities"},
            )
            self.assertEqual(new2, 1)
            self.assertEqual([x.lecture_id for x in snap2.lectures], ["104", "101", "102", "103"])
            self.assertTrue(snap2.lectures[0].is_new)
            self.assertEqual(snap2.lectures[1].status_kind, "open")

            # 详情缓存命中与过期验证
            store.save_cached_detail("humanities:104", {"讲座名称": "讲座104", "讲座介绍": "详情正文"})
            cached = store.get_cached_detail("humanities:104")
            self.assertEqual(cached, {"讲座名称": "讲座104", "讲座介绍": "详情正文"})

            # 模拟 25 小时前写入的详情缓存 -> 判定过期返回 None
            snap_old = store.load()
            snap_old.detail_cache["humanities:104"]["fetched_at"] = (
                datetime.now() - timedelta(hours=25)
            ).strftime("%Y-%m-%d %H:%M:%S")
            store.save(snap_old)
            self.assertIsNone(store.get_cached_detail("humanities:104"))


class MoocAdapterTests(unittest.TestCase):
    def test_parse_semesters_courses_context_resources_and_works(self) -> None:
        sem_html = (
            '<div id="stukc"><select name="xq">'
            '<option value="0">全部</option>'
            '<option value="28" semesterNum="20261" selected="true">2026-2027秋季学期</option>'
            '<option value="26" semesterNum="20252">2025-2026春季学期</option>'
            "</select></div>"
        )
        sems = parse_semesters_html(sem_html)
        self.assertEqual(len(sems), 3)
        self.assertEqual(sems[0].name, "全部学期")
        self.assertTrue(sems[1].is_default)
        self.assertEqual((sems[1].section_id, sems[1].semester_num), ("28", "20261"))

        course_html = (
            '<li class="w_couritem" cid="1001" classid="2001" personid="3001" cname="数学物理方法">'
            '<a href="/fyportal/courselist/entercoursenewfy?courseId=1001&clazzId=2001&cpi=3001">数学物理方法</a>'
            '<p class="line2">刘晓东</p></li>'
        )
        courses = parse_courses_html(course_html, semester_id="28", semester_name="2026-2027秋季学期")
        self.assertEqual(len(courses), 1)
        self.assertEqual(courses[0].name, "数学物理方法")
        self.assertEqual(courses[0].teacher, "刘晓东")
        self.assertTrue(courses[0].enter_url.startswith("https://mooc.ucas.edu.cn/"))

        ctx_html = (
            '<input type="hidden" id="courseid" value="1001"/>'
            '<input type="hidden" id="clazzid" value="2001"/>'
            '<input type="hidden" id="cpi" value="3001"/>'
            '<input type="hidden" id="enc" value="abc123"/>'
            '<input type="hidden" id="workEnc" value="wenc456"/>'
        )
        ctx = parse_course_context_html(
            "http://mooc.mooc.ucas.edu.cn/mooc2-ans/mycourse/stu?courseid=1001", ctx_html
        )
        self.assertEqual(ctx.enc, "abc123")
        self.assertEqual(ctx.work_enc, "wenc456")

        res_html = (
            '<ul class="dataBody_td" id="f1" type="afolder" dataname="作业答案" isdown="1"></ul>'
            '<ul class="dataBody_td" id="d1" type="pdf" dataname="Lec01.pdf" isdown="1">'
            '<li class="operate_down"><a href="/mooc-ans/coursedata/downloadData?dataId=d1">下载</a></li>'
            '<li class="dataBody_size_stu">120KB</li>'
            '<li class="dataBody_creater_stu">助教</li>'
            '<li class="dataBody_time_stu">10-29 12:58</li>'
            "</ul>"
            '<ul class="dataBody_td" id="d2" type="pdf" dataname="仅预览.pdf" isdown="0"></ul>'
        )
        folders, files = parse_resources_html(
            res_html, base_url="http://mooc.mooc.ucas.edu.cn/mooc2-ans/coursedata/stu-datalist", course_id="1001"
        )
        self.assertEqual(folders, [("f1", "作业答案")])
        self.assertEqual(len(files), 2)
        self.assertTrue(files[0].downloadable)
        self.assertEqual(files[0].size_text, "120KB")
        self.assertFalse(files[1].downloadable)

        work_html = (
            '<div class="bottomList"><ul>'
            '<li onclick="goTask()" data="/mooc-ans/mooc2/work/dowork?workId=w1">'
            '<p class="overHidden2" title="实验报告1">实验报告1</p>'
            '<p class="status">未交</p><div class="time">剩余12小时30分钟</div></li>'
            '<li onclick="goTask()" data="/mooc-ans/mooc2/work/dowork?workId=w2">'
            '<p class="overHidden2" title="实验报告2">实验报告2</p>'
            '<p class="status">已完成</p><div class="time"></div></li>'
            "</ul></div>"
        )
        works = parse_works_html(
            work_html,
            base_url="http://mooc.mooc.ucas.edu.cn/mooc-ans/mooc2/work/list",
            course_id="1001",
            course_name="基础物理实验",
            semester_id="28",
        )
        self.assertEqual(len(works), 2)
        self.assertTrue(works[0].is_unsubmitted)
        self.assertTrue(works[0].is_urgent)
        self.assertEqual(works[0].remaining_minutes, 12 * 60 + 30)
        self.assertFalse(works[1].is_unsubmitted)

    def test_mooc_state_store_diff_ignore_and_download_path(self) -> None:
        self.assertEqual(parse_remaining_minutes("剩余2天3小时5分钟"), 2 * 1440 + 185)
        self.assertIsNone(parse_remaining_minutes(""))

        w_soon = MoocAssignment("w1", "c1", "数理", "作业1", "未交", "剩余5小时10分钟")
        w_later = MoocAssignment("w2", "c1", "数理", "作业2", "未交", "剩余48小时0分钟")
        w_noddl = MoocAssignment("w3", "c2", "实验", "非本组作业", "未交", "")
        w_done = MoocAssignment("w4", "c1", "数理", "作业0", "已完成", "")

        ordered = sort_assignments_for_display([w_done, w_noddl, w_later, w_soon], ignored_uids={w_noddl.uid})
        self.assertEqual([w.work_id for w in ordered], ["w1", "w2", "w3", "w4"])

        with tempfile.TemporaryDirectory() as tmp:
            store = MoocStateStore(path=Path(tmp) / "mooc_state.json")
            # 首次同步建立基线，不全部标新
            snap1, new1 = store.merge_assignments([w_soon, w_noddl, w_done], semester_id="28")
            self.assertEqual(new1, 0)
            self.assertEqual(snap1.active_unsubmitted_count(), 2)

            # 忽略非本组作业后，红点计数减 1
            snap2 = store.set_work_ignored(w_noddl.uid, True)
            self.assertEqual(snap2.active_unsubmitted_count(), 1)

            # 第二次同步出现新作业 w_later -> 标新
            snap3, new3 = store.merge_assignments([w_soon, w_later, w_noddl, w_done], semester_id="28")
            self.assertEqual(new3, 1)
            self.assertTrue(next(x for x in snap3.assignments if x.work_id == "w2").is_new)
            self.assertEqual(snap3.active_unsubmitted_count(), 2)

            # 资源路径映射与已下载判定
            res = MoocResource("d1", "c1", "第1讲:导论.pdf", "pdf", "第一章/课件", "1MB", "", "", True, "http://x/dl")
            dl_root = Path(tmp) / "downloads"
            target = build_local_resource_path(dl_root, res, keep_subfolders=True)
            self.assertIn("第一章", str(target))
            self.assertFalse(is_resource_downloaded(dl_root, res, keep_subfolders=True))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"pdf-content")
            self.assertTrue(is_resource_downloaded(dl_root, res, keep_subfolders=True))

            # 剥离文件夹模式直接放在下载区根目录
            flat_target = build_local_resource_path(dl_root, res, keep_subfolders=False)
            self.assertEqual(flat_target.parent, dl_root)

            # 文件夹层级索引与整夹文件收集
            res_list = [
                MoocResource("r1", "c1", "大纲.pdf", "pdf", ""),
                MoocResource("r2", "c1", "讲义1.pdf", "pdf", "第一章/课件"),
                MoocResource("r3", "c1", "习题1.pdf", "pdf", "第一章/作业"),
                MoocResource("r4", "c1", "总复习.pdf", "pdf", "期末"),
            ]
            children, files_map = build_folder_index(res_list)
            self.assertEqual(children[""], ["第一章", "期末"])
            self.assertEqual(children["第一章"], ["第一章/课件", "第一章/作业"])
            self.assertEqual([x.data_id for x in files_map[""]], ["r1"])
            self.assertEqual(
                [x.data_id for x in collect_resources_in_folder(res_list, "第一章")],
                ["r2", "r3"],
            )

    def test_mooc_http_expiry_detection_and_recursive_folders(self) -> None:
        self.assertFalse(is_mooc_response_valid("https://passport.mooc.ucas.edu.cn/login", 200, "login"))
        self.assertTrue(is_mooc_response_valid("https://mooc.ucas.edu.cn/fyportal/courselist/course", 200, "ok"))

        fake_sess = MagicMock(spec=requests.Session)
        # 1. enter course -> 2. root folder (contains 1 subfolder + 1 file) -> 3. subfolder (1 file)
        r_course = MagicMock(
            url="http://mooc.mooc.ucas.edu.cn/mooc2-ans/mycourse/stu?courseid=1001&clazzid=2001&cpi=3001&enc=e1",
            status_code=200,
            text='<input id="enc" value="e1"/>',
            apparent_encoding="utf-8",
            encoding="utf-8",
        )
        r_root = MagicMock(
            url="http://mooc.mooc.ucas.edu.cn/mooc2-ans/coursedata/stu-datalist",
            status_code=200,
            text=(
                '<ul class="dataBody_td" id="sub1" type="afolder" dataname="参考答案"></ul>'
                '<ul class="dataBody_td" id="f_root" type="pdf" dataname="大纲.pdf" isdown="1">'
                '<li class="operate_down"><a href="/dl?id=f_root">下载</a></li></ul>'
            ),
            apparent_encoding="utf-8",
            encoding="utf-8",
        )
        r_sub = MagicMock(
            url="http://mooc.mooc.ucas.edu.cn/mooc2-ans/coursedata/stu-datalist?dataId=sub1",
            status_code=200,
            text=(
                '<ul class="dataBody_td" id="f_sub" type="pdf" dataname="答案1.pdf" isdown="1">'
                '<li class="operate_down"><a href="/dl?id=f_sub">下载</a></li></ul>'
            ),
            apparent_encoding="utf-8",
            encoding="utf-8",
        )
        fake_sess.get.side_effect = [r_course, r_root, r_sub]

        cli = MoocHttpClient(session=fake_sess)
        course = MoocCourse("1001", "2001", "3001", "测试课", "老师", "https://mooc.ucas.edu.cn/enter")
        files = cli.fetch_course_resources(course)
        self.assertEqual(len(files), 2)
        self.assertEqual(files[0].folder_path, "")
        self.assertEqual(files[1].folder_path, "参考答案")

        exp_sess = MagicMock(spec=requests.Session)
        exp_sess.get.return_value = MagicMock(
            url="https://passport.mooc.ucas.edu.cn/login", status_code=200, text="请先登录"
        )
        exp_cli = MoocHttpClient(session=exp_sess)
        with self.assertRaises(MoocSessionExpiredError):
            exp_cli.fetch_semesters()

    def test_mooc_panel_navigation_and_folder_toggle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = SettingsStore(path=Path(tmp) / "settings.json")
            app = SepToolkitApp(settings=settings)
            try:
                app.root.withdraw()
                app.select_tool("mooc_assistant")
                panel = app._panels["mooc_assistant"]
                # 注入内存测试数据，验证「作业提醒 -> 进入资料 -> 文件夹开关 -> 返回作业」完整闭环
                c = MoocCourse("c1", "clz1", "p1", "组合数学", "周立", "https://mooc.ucas.edu.cn/enter", "28", "2026-2027秋")
                panel._snapshot.courses_by_semester["28"] = [c]
                panel._snapshot.default_semester_id = "28"
                panel._selected_semester_id = "28"
                panel._snapshot.resources_by_course["c1"] = [
                    MoocResource("d1", "c1", "讲义.pdf", "pdf", "第一章", "1MB", "", "", True, "http://x/1"),
                    MoocResource("d2", "c1", "大纲.pdf", "pdf", "", "200KB", "", "", True, "http://x/2"),
                ]

                # 切到作业提醒：不残留已删除的「查未交作业」按钮，默认课程筛选为「全部课程」
                panel._switch_mode("works")
                app.root.update_idletasks()
                self.assertFalse(hasattr(panel, "_sync_works_btn"))
                self.assertEqual(panel._course_var.get(), "全部课程")

                # 从作业提醒进入「组合数学」课程资料：显示返回按钮，并支持文件夹树 / 平铺切换
                panel._enter_course_resources(c)
                app.root.update_idletasks()
                self.assertEqual(panel._mode, "resources")
                self.assertEqual(panel._back_wrap.winfo_manager(), "pack")
                self.assertEqual(panel._course_var.get(), "组合数学")

                panel._on_folder_mode_toggled(True)
                app.root.update_idletasks()
                self.assertGreaterEqual(len(panel._tree_folder_by_iid), 1)
                self.assertEqual(panel._resource_folder_frame.winfo_manager(), "pack")

                panel._on_folder_mode_toggled(False)
                app.root.update_idletasks()
                self.assertEqual(len(panel._flat_resource_by_iid), 2)
                self.assertEqual(panel._resource_flat_frame.winfo_manager(), "pack")

                # 一键返回：精准回到进入前的「作业提醒」页，且课程筛选仍保持「全部课程」不被「组合数学」污染
                panel._go_back()
                app.root.update_idletasks()
                self.assertEqual(panel._mode, "works")
                self.assertEqual(panel._course_var.get(), "全部课程")
            finally:
                app.root.destroy()


if __name__ == "__main__":
    unittest.main()
