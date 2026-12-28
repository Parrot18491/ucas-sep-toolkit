"""UCAS SEP 工具包基础框架与本科期末评教规则引擎测试。"""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from app.core.eval_rules import (
    EvalFillConfig,
    clean_stem,
    decide_checkbox_answers,
    decide_radio_answer,
    decide_text_answer,
)
from app.core.runner import TaskEvent, TaskHandle, TaskRunner
from app.core.session import _sanitize_cookies_for_restore, is_sep_authenticated_url
from app.storage import SettingsStore
from app.theme import THEME_ORDER, ThemeManager
from app.tools.registry import build_default_registry
from app.ui.main_window import SepToolkitApp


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

        for key in ("sage", "mist", "dark", "cream"):
            mgr.set_theme(key)
        self.assertEqual(received, ["sage", "mist", "dark", "cream"])

        mgr.set_theme("nonexistent")
        self.assertEqual(mgr.key, "cream")

    def test_default_registry_contains_core_views(self) -> None:
        reg = build_default_registry()
        ids = [t.tool_id for t in reg.list_all()]
        self.assertIn("overview", ids)
        self.assertIn("course_eval", ids)
        self.assertIn("portal_launcher", ids)
        self.assertIn("settings", ids)
        self.assertEqual(len(reg.list_by_category("sep_tools")), 2)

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

    def test_gui_smoke_navigation_and_theme_switch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = SettingsStore(path=Path(tmp) / "settings.json")
            app = SepToolkitApp(settings=settings)
            try:
                app.root.withdraw()
                app.root.update_idletasks()
                for tid in ("overview", "course_eval", "portal_launcher", "settings", "course_eval"):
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


if __name__ == "__main__":
    unittest.main()
