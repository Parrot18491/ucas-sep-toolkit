"""后台任务调度器（线程安全队列 + 取消控制 + 进度与日志事件）。"""

from __future__ import annotations

import queue
import threading
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable

from .session import CancelledError


@dataclass
class TaskEvent:
    """工作线程发往主线程 UI 的事件。"""

    kind: str  # started | status | log | progress | login_prompt | finished
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: time.strftime("%H:%M:%S"))


class TaskHandle:
    """传递给具体工具任务函数的控制句柄。"""

    def __init__(self, runner: "TaskRunner", cancel_event: threading.Event):
        self._runner = runner
        self.cancel_event = cancel_event

    @property
    def is_cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise CancelledError("任务已取消。")

    def status(self, message: str) -> None:
        self._runner.emit("status", message=message)

    def log(self, message: str, level: str = "info") -> None:
        self._runner.emit("log", message=message, level=level)

    def progress(self, value: float | None, text: str = "") -> None:
        """value 为 0.0~1.0 的确定进度，传入 None 表示不确定态脉冲进度。"""
        self._runner.emit("progress", value=value, text=text)

    def login_prompt(self, title: str, message: str) -> None:
        self._runner.emit("login_prompt", title=title, message=message)

    def session_state(
        self,
        sep_state: str,
        detail: str,
        subsystems: dict[str, bool | None] | None = None,
    ) -> None:
        """实时通知主窗口更新 SEP 登录态胶囊与工作台卡片。"""
        self._runner.emit(
            "session_state",
            sep_state=sep_state,
            detail=detail,
            subsystems=subsystems,
        )


class TaskRunner:
    """单并发后台任务执行器（避免多个任务争抢同一个 Edge 会话目录）。"""

    def __init__(self):
        self._queue: queue.Queue[TaskEvent] = queue.Queue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cancel_event: threading.Event | None = None
        self._current_name: str = ""

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    @property
    def current_task_name(self) -> str:
        with self._lock:
            return self._current_name

    def emit(self, kind: str, **payload: Any) -> None:
        self._queue.put(TaskEvent(kind=kind, payload=payload))

    def drain_events(self) -> list[TaskEvent]:
        events: list[TaskEvent] = []
        while True:
            try:
                events.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return events

    def submit(
        self,
        name: str,
        fn: Callable[[TaskHandle], Any],
        on_done: Callable[[bool, Any, str | None], None] | None = None,
    ) -> bool:
        """启动一个新的后台任务；若当前已有任务运行则返回 False。"""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            cancel_event = threading.Event()
            self._cancel_event = cancel_event
            self._current_name = name
            handle = TaskHandle(self, cancel_event)

            def _worker() -> None:
                self.emit("started", name=name)
                self.emit("log", message=f"开始执行：{name}", level="info")
                ok = False
                result: Any = None
                error_msg: str | None = None
                cancelled = False
                try:
                    result = fn(handle)
                    ok = True
                except CancelledError as exc:
                    cancelled = True
                    error_msg = str(exc) or "任务已取消。"
                    self.emit("log", message=error_msg, level="warn")
                except Exception as exc:
                    error_msg = str(exc) or exc.__class__.__name__
                    tb = traceback.format_exc()
                    self.emit("log", message=f"执行出错：{error_msg}", level="error")
                    self.emit("log", message=tb.strip(), level="debug")
                finally:
                    with self._lock:
                        self._current_name = ""
                    self.emit(
                        "finished",
                        name=name,
                        ok=ok,
                        cancelled=cancelled,
                        result=result,
                        error=error_msg,
                        on_done=on_done,
                    )

            self._thread = threading.Thread(target=_worker, name=f"task-{name}", daemon=True)
            self._thread.start()
            return True

    def cancel(self) -> bool:
        with self._lock:
            if self._cancel_event is not None and self._thread is not None and self._thread.is_alive():
                self._cancel_event.set()
                self.emit("status", message="正在取消当前任务...")
                return True
            return False
