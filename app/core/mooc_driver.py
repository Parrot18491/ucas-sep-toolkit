"""国科大在线（MOOC）双引擎驱动：优先纯 HTTP 极速通道，会话过期自动回退 Edge SSO 续期。"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, TypeVar

from .mooc_http import MoocHttpClient, MoocSessionExpiredError
from .mooc_models import (
    MoocAssignment,
    MoocCourse,
    MoocResource,
    MoocSemester,
    build_local_resource_path,
    is_resource_downloaded,
)
from .runner import TaskHandle
from .session import BrowserSessionManager, SepClient

_T = TypeVar("_T")


@dataclass
class MoocCoursesBundle:
    semesters: list[MoocSemester]
    semester_id: str
    semester_name: str
    courses: list[MoocCourse]
    elapsed_seconds: float = 0.0
    used_fast_path: bool = True


@dataclass
class MoocWorksBundle:
    semester_id: str
    semester_name: str
    courses_count: int
    assignments: list[MoocAssignment]
    elapsed_seconds: float = 0.0
    used_fast_path: bool = True


@dataclass
class MoocDownloadSummary:
    downloaded: int = 0
    skipped: int = 0
    failed: int = 0
    total_bytes: int = 0
    target_dir: str = ""
    errors: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.errors is None:
            self.errors = []


class MoocDriver:
    """封装 MOOC 课程列表、资料抓取、流式下载与作业拉取（带 Edge 自动续期）。"""

    def __init__(
        self,
        session: BrowserSessionManager,
        handle: TaskHandle,
        headless_first: bool = True,
        allow_browser_fallback: bool = True,
    ):
        self.session = session
        self.handle = handle
        self.headless_first = headless_first
        self.allow_browser_fallback = allow_browser_fallback

    def _renew_mooc_cookies_via_edge(self) -> None:
        self.handle.check_cancelled()
        client = SepClient(
            session=self.session,
            headless_first=self.headless_first,
            on_status=self.handle.status,
            on_sep_authenticated=lambda: self.handle.session_state(
                "ok",
                "SEP 会话已验证有效，正在进入网络教学平台...",
                {"sep": True},
            ),
        )
        client.ensure_sep_logged_in()
        ok = client.ensure_mooc_sso()
        if not ok:
            raise RuntimeError("通过 SEP 单点登录网络教学平台（MOOC）失败，请检查登录状态。")
        self.session.save_cookies()
        self.handle.session_state(
            "ok",
            "已连通 SEP 与网络教学平台（MOOC）。",
            {"sep": True, "mooc": True},
        )

    def _run_with_fallback(
        self,
        op_name: str,
        fn: Callable[[MoocHttpClient], _T],
    ) -> tuple[_T, bool]:
        """先用纯 HTTP 执行；若遇到会话失效则自动走 Edge 续期并重试一次。"""
        self.handle.check_cancelled()
        http_client = MoocHttpClient(cookies_path=self.session.cookies_path)
        try:
            res = fn(http_client)
            self.handle.session_state(
                "ok",
                "已连通 SEP 与网络教学平台（MOOC）。",
                {"sep": True, "mooc": True},
            )
            return res, True
        except MoocSessionExpiredError as exc:
            if not self.allow_browser_fallback:
                raise exc
            self.handle.log(f"{op_name}：本地 MOOC 会话需续期，正在通过 Edge 刷新...", "info")
            self._renew_mooc_cookies_via_edge()
            retry_client = MoocHttpClient(cookies_path=self.session.cookies_path)
            res = fn(retry_client)
            return res, False

    def fetch_semesters_and_courses(
        self,
        section_id: str = "",
        semester_num: str = "",
        semester_name: str = "",
    ) -> MoocCoursesBundle:
        """拉取全部学期选项，并按指定学期（未指定时默认当前学期）抓取课程列表。"""
        t0 = time.perf_counter()
        self.handle.status("正在读取 MOOC 学期与课程列表...")

        def _op(client: MoocHttpClient) -> tuple[list[MoocSemester], str, str, list[MoocCourse]]:
            semesters = client.fetch_semesters()
            target_id = section_id
            target_num = semester_num
            target_name = semester_name

            if not target_id:
                default_sem = next((s for s in semesters if s.is_default), semesters[0])
                target_id = default_sem.section_id
                target_num = default_sem.semester_num
                target_name = default_sem.name
            else:
                matched = next((s for s in semesters if s.section_id == target_id), None)
                if matched is not None:
                    target_num = matched.semester_num
                    target_name = matched.name

            courses = client.fetch_courses(
                section_id=target_id,
                semester_num=target_num,
                semester_name=target_name,
            )
            return semesters, target_id, target_name, courses

        (semesters, target_id, target_name, courses), fast = self._run_with_fallback("刷新课程", _op)
        elapsed = time.perf_counter() - t0
        self.handle.progress(1.0, f"已加载 {target_name}（{len(courses)} 门课，{elapsed:.1f}s）")
        return MoocCoursesBundle(
            semesters=semesters,
            semester_id=target_id,
            semester_name=target_name,
            courses=courses,
            elapsed_seconds=elapsed,
            used_fast_path=fast,
        )

    def fetch_course_resources(self, course: MoocCourse) -> tuple[list[MoocResource], float, bool]:
        """抓取单门课程「资料」板块下的全部文件（含子文件夹）。"""
        t0 = time.perf_counter()
        self.handle.status(f"正在抓取《{course.name}》资料板块...")

        def _op(client: MoocHttpClient) -> list[MoocResource]:
            return client.fetch_course_resources(
                course,
                check_cancelled=self.handle.check_cancelled,
            )

        items, fast = self._run_with_fallback(f"抓取资料({course.name})", _op)
        elapsed = time.perf_counter() - t0
        self.handle.progress(1.0, f"《{course.name}》共 {len(items)} 份资料（{elapsed:.1f}s）")
        return items, elapsed, fast

    def download_resources(
        self,
        course_name: str,
        resources: list[MoocResource],
        target_dir: Path,
        keep_subfolders: bool = True,
        skip_existing: bool = True,
    ) -> MoocDownloadSummary:
        """批量流式下载所选资料到该课程的指定下载目录。"""
        target_dir = Path(target_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        summary = MoocDownloadSummary(target_dir=str(target_dir))
        total = max(1, len(resources))

        http_client = MoocHttpClient(cookies_path=self.session.cookies_path)
        renewed = False

        for idx, res in enumerate(resources, start=1):
            self.handle.check_cancelled()
            if not res.downloadable or not res.download_url:
                summary.skipped += 1
                continue

            dest = build_local_resource_path(target_dir, res, keep_subfolders=keep_subfolders)
            if skip_existing and is_resource_downloaded(
                target_dir, res, keep_subfolders=keep_subfolders
            ):
                summary.skipped += 1
                self.handle.progress(idx / total, f"跳过已存在 ({idx}/{total})：{res.name}")
                continue

            self.handle.status(f"正在下载 ({idx}/{total})：{res.name}")
            try:
                written = http_client.download_resource(
                    res,
                    dest,
                    check_cancelled=self.handle.check_cancelled,
                )
                summary.downloaded += 1
                summary.total_bytes += written
            except MoocSessionExpiredError:
                if not renewed and self.allow_browser_fallback:
                    renewed = True
                    self.handle.log("下载时会话过期，正在通过 Edge 自动续期...", "info")
                    self._renew_mooc_cookies_via_edge()
                    http_client = MoocHttpClient(cookies_path=self.session.cookies_path)
                    try:
                        written = http_client.download_resource(
                            res,
                            dest,
                            check_cancelled=self.handle.check_cancelled,
                        )
                        summary.downloaded += 1
                        summary.total_bytes += written
                    except Exception as exc2:
                        summary.failed += 1
                        summary.errors.append(f"{res.name}：{exc2}")
                else:
                    summary.failed += 1
                    summary.errors.append(f"{res.name}：会话失效")
            except Exception as exc:
                summary.failed += 1
                summary.errors.append(f"{res.name}：{exc}")

            self.handle.progress(idx / total, f"《{course_name}》下载进度 {idx}/{total}")

        return summary

    def fetch_semester_assignments(
        self,
        courses: list[MoocCourse],
        semester_id: str,
        semester_name: str,
    ) -> MoocWorksBundle:
        """并发扫描指定学期全部课程的作业与提交状态。"""
        t0 = time.perf_counter()
        self.handle.status(f"正在扫描「{semester_name or '当前学期'}」{len(courses)} 门课程作业...")

        def _on_prog(done: int, total: int, cname: str) -> None:
            self.handle.progress(done / max(1, total), f"检查作业 ({done}/{total})：{cname}")

        def _op(client: MoocHttpClient) -> list[MoocAssignment]:
            return client.fetch_courses_assignments(
                courses,
                semester_id=semester_id,
                check_cancelled=self.handle.check_cancelled,
                on_progress=_on_prog,
            )

        works, fast = self._run_with_fallback("扫描课程作业", _op)
        elapsed = time.perf_counter() - t0
        self.handle.progress(1.0, f"作业扫描完成（{len(works)} 项，{elapsed:.1f}s）")
        return MoocWorksBundle(
            semester_id=semester_id,
            semester_name=semester_name,
            courses_count=len(courses),
            assignments=works,
            elapsed_seconds=elapsed,
            used_fast_path=fast,
        )
