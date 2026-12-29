"""Playwright + 系统 Microsoft Edge 持久化会话与 SEP 单点登录封装。"""

from __future__ import annotations

import json
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlparse

from playwright.sync_api import BrowserContext, Page, Playwright, sync_playwright

from ..config import (
    BROWSER_PROFILE_DIR,
    COOKIES_SNAPSHOT_PATH,
    SEP_BULLETIN_API,
    SEP_CARD_URL,
    SEP_JWXK_SSO_URL,
    SEP_MOOC_SSO_URL,
    SEP_TRANSCRIPT_CARD_API,
)


class CancelledError(RuntimeError):
    """用户主动取消了当前任务。"""


@dataclass
class SubsystemStatus:
    """SEP 及子系统连通性检查结果。"""

    sep_ok: bool = False
    jwxk_ok: bool = False
    mooc_ok: bool = False
    detail: str = ""


def _sanitize_cookies_for_restore(raw_cookies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    清理从 context.cookies() 导出的 Cookie 列表，以便安全回灌到新上下文：
    - 保留原本的 Session Cookie（expires == -1），避免浏览器关闭后 JSESSIONID / sepuser 丢失；
    - 跳过已过期的持久 Cookie。
    """
    now = time.time()
    cleaned: list[dict[str, Any]] = []
    for item in raw_cookies:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        value = item.get("value")
        domain = item.get("domain")
        path = item.get("path") or "/"
        if not name or value is None or not domain:
            continue

        cookie: dict[str, Any] = {
            "name": str(name),
            "value": str(value),
            "domain": str(domain),
            "path": str(path),
            "httpOnly": bool(item.get("httpOnly", False)),
            "secure": bool(item.get("secure", False)),
        }
        same_site = item.get("sameSite")
        if same_site in ("Strict", "Lax", "None"):
            cookie["sameSite"] = same_site

        expires = item.get("expires")
        if isinstance(expires, (int, float)) and expires > 0:
            if expires < now:
                continue
            cookie["expires"] = float(expires)
        # expires 为 -1 / None 时不设置 expires 字段，Chromium 将其恢复为有效会话 Cookie
        cleaned.append(cookie)
    return cleaned


class BrowserSessionManager:
    """
    管理本地持久化 Edge 浏览器上下文：
    - 默认优先以无头静默模式运行，减少窗口打扰；
    - 额外持久化 Session Cookie 快照，避免关闭 Edge 后 SEP/教务系统会话立刻失效；
    - 遇到登录态过期或验证码时，自动切换为可见 Edge 窗口等待用户手动登录；
    - 绝不存储明文密码，也不绕过验证码。
    """

    def __init__(
        self,
        profile_dir: Path | None = None,
        cookies_path: Path | None = None,
        on_status: Callable[[str], None] | None = None,
        on_login_needed: Callable[[str, str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ):
        self.profile_dir = Path(profile_dir) if profile_dir else BROWSER_PROFILE_DIR
        self.cookies_path = Path(cookies_path) if cookies_path else COOKIES_SNAPSHOT_PATH
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.cookies_path.parent.mkdir(parents=True, exist_ok=True)
        self.on_status = on_status or (lambda _msg: None)
        self.on_login_needed = on_login_needed or (lambda _title, _msg: None)
        self.cancel_event = cancel_event or threading.Event()

        self._pw: Playwright | None = None
        self._context: BrowserContext | None = None
        self._headless: bool = True

    @property
    def is_headed(self) -> bool:
        return not self._headless

    def all_pages(self) -> list[Page]:
        if self._context is None:
            return []
        return [p for p in self._context.pages if not p.is_closed()]

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise CancelledError("已取消当前任务。")

    def save_cookies(self) -> int:
        """将当前浏览器上下文的 Cookie（含 Session Cookie）保存到本地快照。"""
        if self._context is None:
            return 0
        try:
            raw = self._context.cookies()
            if not isinstance(raw, list) or not raw:
                return 0
            tmp = self.cookies_path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(raw, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(self.cookies_path)
            return len(raw)
        except Exception:
            return 0

    def _restore_cookies(self) -> int:
        """在上下文启动后恢复此前保存的 Cookie（尤其是 SEP 的会话级 Cookie）。"""
        if self._context is None or not self.cookies_path.exists():
            return 0
        try:
            raw = json.loads(self.cookies_path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                return 0
            cleaned = _sanitize_cookies_for_restore(raw)
            if cleaned:
                self._context.add_cookies(cleaned)
            return len(cleaned)
        except Exception:
            return 0

    def start(self, headless: bool = True) -> BrowserContext:
        self.check_cancelled()
        if self._context is not None and self._headless == headless:
            return self._context
        self.close_context_only()

        if self._pw is None:
            self._pw = sync_playwright().start()

        self._headless = headless
        mode_text = "后台静默模式" if headless else "可视化浏览器模式"
        self.on_status(f"正在启动本地 Edge 会话（{mode_text}）...")

        launch_kwargs: dict[str, Any] = dict(
            user_data_dir=str(self.profile_dir),
            headless=headless,
            viewport={"width": 1280, "height": 840},
            locale="zh-CN",
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )
        try:
            self._context = self._pw.chromium.launch_persistent_context(
                channel="msedge", **launch_kwargs
            )
        except Exception:
            self._context = self._pw.chromium.launch_persistent_context(**launch_kwargs)

        self._context.set_default_timeout(20000)
        self._restore_cookies()
        return self._context

    def switch_to_headed(self) -> BrowserContext:
        """切换到可见 Edge 窗口（沿用同一用户目录与 Cookie）。"""
        return self.start(headless=False)

    def get_page(self, headless: bool | None = None) -> Page:
        target_headless = self._headless if headless is None else headless
        ctx = self.start(headless=target_headless)
        for p in ctx.pages:
            if not p.is_closed():
                return p
        return ctx.new_page()

    def new_page(self) -> Page:
        ctx = self.start(headless=self._headless)
        return ctx.new_page()

    def pump_events(self, ms: int = 500) -> None:
        """
        驱动 Playwright sync_api 事件循环（替代纯 time.sleep）：
        确保 page.url、新开标签页及浏览器关闭事件实时同步，避免缓存属性停滞。
        """
        alive = self.all_pages()
        if alive:
            try:
                alive[0].wait_for_timeout(ms)
                return
            except Exception:
                pass
        time.sleep(max(0.05, ms / 1000.0))

    def wait_for_user_login(
        self,
        title: str,
        prompt_message: str,
        check_fn: Callable[[], bool],
        timeout_seconds: int = 300,
    ) -> bool:
        """在可见 Edge 中等待用户完成手动登录；若浏览器窗口被关闭则立即停止等待。"""
        self.on_status(prompt_message)
        self.on_login_needed(title, prompt_message)
        deadline = time.time() + timeout_seconds
        try:
            while time.time() < deadline:
                self.check_cancelled()
                if not self.all_pages():
                    return False
                try:
                    if check_fn():
                        self.save_cookies()
                        return True
                except CancelledError:
                    raise
                except Exception:
                    pass
                self.pump_events(500)
            return False
        finally:
            self.on_login_needed("", "")

    def open_interactive_window(self, urls: list[str], status_hint: str) -> None:
        """打开可见 Edge 窗口供用户手动操作，直到用户关闭窗口（期间定时保存会话 Cookie）。"""
        ctx = self.start(headless=False)
        targets = urls or [SEP_CARD_URL]
        for idx, url in enumerate(targets):
            page = ctx.pages[0] if idx == 0 and ctx.pages else ctx.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
            except Exception:
                pass

        self.on_status(status_hint)
        tick = 0
        while True:
            if self.cancel_event.is_set():
                break
            alive = [p for p in ctx.pages if not p.is_closed()]
            if not alive:
                break
            tick += 1
            if tick % 3 == 0:
                self.save_cookies()
            self.pump_events(600)
        self.close()

    def close_context_only(self) -> None:
        if self._context is not None:
            self.save_cookies()
            try:
                self._context.close()
            except Exception:
                pass
            self._context = None

    def close(self) -> None:
        self.close_context_only()
        if self._pw is not None:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None

    def __enter__(self) -> "BrowserSessionManager":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    @staticmethod
    def clear_profile(
        profile_dir: Path | None = None,
        cookies_path: Path | None = None,
    ) -> None:
        """清空本地 Edge 会话目录与 Cookie 快照（相当于退出所有已保存登录态）。"""
        target = Path(profile_dir) if profile_dir else BROWSER_PROFILE_DIR
        c_path = Path(cookies_path) if cookies_path else COOKIES_SNAPSHOT_PATH
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        target.mkdir(parents=True, exist_ok=True)
        try:
            if c_path.exists():
                c_path.unlink()
        except Exception:
            pass


def is_sep_authenticated_url(url: str) -> bool:
    """判断 URL 是否已处于 SEP 登录后页面（按路径判断，避免附带查询串误判）。"""
    u = (url or "").strip()
    if "sep.ucas.ac.cn" not in u:
        return False
    parsed = urlparse(u)
    path = (parsed.path or "").strip()
    lower_path = path.lower()
    if not path or path == "/" or "/login" in lower_path or "/slogin" in lower_path:
        return False
    return any(
        marker in path
        for marker in ("/sepCard/", "/appStore", "/portal/", "/index", "/home")
    )


class SepClient:
    """
    面向所有 SEP 实用工具的统一会话客户端：
    - 确保 SEP 主平台登录态有效（静默优先，过期弹窗续期）
    - 登录成功后实时保存 Cookie 并触发状态回调
    - 提供教务系统 (jwxk) 与网络教学平台 (mooc) 的单点登录入口
    """

    def __init__(
        self,
        session: BrowserSessionManager,
        headless_first: bool = True,
        on_status: Callable[[str], None] | None = None,
        on_sep_authenticated: Callable[[], None] | None = None,
    ):
        self.session = session
        self.headless_first = headless_first
        self.on_status = on_status or session.on_status
        self.on_sep_authenticated = on_sep_authenticated
        self._sep_ready = False
        self._jwxk_ready = False
        self._mooc_ready = False

    def _notify_authenticated(self) -> None:
        self._sep_ready = True
        self.session.save_cookies()
        if self.on_sep_authenticated:
            try:
                self.on_sep_authenticated()
            except Exception:
                pass

    def fetch_json(
        self,
        page: Page,
        url: str,
        method: str = "GET",
        form_data: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """在当前浏览器页面上下文内发起带凭证的 fetch 请求并解析 JSON。"""
        script = """
        async ({ url, method, formData }) => {
            try {
                const opts = { method, credentials: 'include', headers: {} };
                if (method === 'POST' && formData) {
                    const params = new URLSearchParams();
                    for (const [k, v] of Object.entries(formData)) {
                        params.append(k, String(v));
                    }
                    opts.headers['Content-Type'] = 'application/x-www-form-urlencoded; charset=UTF-8';
                    opts.body = params.toString();
                }
                const resp = await fetch(url, opts);
                const text = await resp.text();
                try {
                    return { ok: resp.ok, status: resp.status, json: JSON.parse(text) };
                } catch (e) {
                    return { ok: resp.ok, status: resp.status, text: text.slice(0, 300) };
                }
            } catch (err) {
                return { ok: false, error: String(err) };
            }
        }
        """
        result = page.evaluate(
            script, {"url": url, "method": method, "formData": form_data}
        )
        if isinstance(result, dict) and isinstance(result.get("json"), dict):
            return result["json"]
        return None

    def is_sep_logged_in(self, page: Page) -> bool:
        try:
            if page.is_closed():
                return False
            # 直接通过页面 JS 读取实时 URL（同步驱动 Playwright 事件循环，不依赖可能滞后的 page.url 缓存）
            try:
                url = str(page.evaluate("() => window.location.href") or "")
            except Exception:
                url = page.url or ""
            if "sep.ucas.ac.cn" not in url:
                return False
            parsed = urlparse(url)
            path = (parsed.path or "").strip()
            lower_path = path.lower()
            if not path or path == "/" or "/login" in lower_path or "/slogin" in lower_path:
                return False
            # 仍在登录表单页（存在可见密码输入框）则判定未登录
            pwd_loc = page.locator('input[type="password"]:visible')
            if pwd_loc.count() > 0:
                return False

            if is_sep_authenticated_url(url):
                return True

            probe = self.fetch_json(page, SEP_BULLETIN_API)
            if isinstance(probe, dict) and probe.get("code") in (0, 200):
                return True
            return False
        except Exception:
            return False

    def find_logged_in_sep_page(self) -> Page | None:
        """在当前浏览器的全部标签页中查找任意已登录 SEP 的页面。"""
        for p in self.session.all_pages():
            if self.is_sep_logged_in(p):
                return p
        return None

    def check_sep_silent(self) -> bool:
        """纯静默检测当前本地会话是否已登录 SEP（不弹登录窗）。"""
        self.session.check_cancelled()
        page = self.session.get_page(headless=True)
        self.on_status("正在静默检测 SEP 登录状态...")
        try:
            page.goto(SEP_CARD_URL, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(1200)
        except Exception:
            return False
        ok = self.is_sep_logged_in(page)
        if ok:
            self._notify_authenticated()
        else:
            self._sep_ready = False
        return ok

    def interactive_login_sep(self, timeout_seconds: int = 300) -> bool:
        """
        弹出可见 Edge 窗口引导用户登录 SEP：
        - 实时监测全部标签页，一旦登录成功立即保存 Cookie、通知软件更新状态并自动收起登录窗；
        - 若原本已登录，也会立刻识别并更新状态。
        """
        self.session.check_cancelled()
        page = self.session.get_page(headless=False)
        self.on_status("正在打开 Edge 访问 SEP 平台...")
        try:
            page.goto(SEP_CARD_URL, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(1000)
        except Exception:
            pass

        if self.find_logged_in_sep_page() is not None:
            self._notify_authenticated()
            self.on_status("检测到 SEP 已处于登录状态，正在保存会话...")
            time.sleep(0.5)
            return True

        logged_in = self.session.wait_for_user_login(
            title="请登录 SEP 平台",
            prompt_message="请在弹出的 Edge 窗口完成 SEP 登录（含验证码），登录成功后软件会自动识别并更新状态。",
            check_fn=lambda: self.find_logged_in_sep_page() is not None,
            timeout_seconds=timeout_seconds,
        )
        if logged_in:
            self._notify_authenticated()
            self.on_status("SEP 登录成功，会话已保存！")
            time.sleep(0.6)
            return True
        return False

    def ensure_sep_logged_in(self) -> Page:
        """确保 SEP 已登录；若会话失效，自动弹出 Edge 窗口等待用户手动登录。"""
        self.session.check_cancelled()
        page = self.session.get_page(headless=self.headless_first)

        existing = self.find_logged_in_sep_page()
        if self._sep_ready and existing is not None:
            return existing

        self.on_status("正在检查 SEP 平台登录态...")
        try:
            page.goto(SEP_CARD_URL, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(1200)
        except Exception:
            pass

        found = self.find_logged_in_sep_page()
        if found is not None:
            self._notify_authenticated()
            return found

        if not self.session.is_headed:
            self.session.switch_to_headed()
            page = self.session.get_page(headless=False)
            try:
                page.goto(SEP_CARD_URL, wait_until="domcontentloaded", timeout=25000)
            except Exception:
                pass

        logged_in = self.session.wait_for_user_login(
            title="请登录 SEP 平台",
            prompt_message="SEP 登录态已过期，请在弹出的 Edge 窗口完成登录，登录成功后将自动更新状态并继续。",
            check_fn=lambda: self.find_logged_in_sep_page() is not None,
            timeout_seconds=300,
        )
        if not logged_in:
            raise RuntimeError("未检测到 SEP 登录成功（可能已关闭浏览器或等待超时），请重试。")

        self._notify_authenticated()
        self._jwxk_ready = False
        self._mooc_ready = False
        return self.find_logged_in_sep_page() or page

    def ensure_jwxk_sso(self, sep_page: Page | None = None) -> bool:
        """经 SEP 单点登录进入教务系统 (jwxk.ucas.ac.cn)。"""
        self.session.check_cancelled()
        if self._jwxk_ready:
            return True

        page = sep_page or self.ensure_sep_logged_in()
        self.on_status("正在通过 SEP 单点登录教务系统 (jwxk)...")
        sso_url = SEP_JWXK_SSO_URL

        try:
            if "sep.ucas.ac.cn" not in (page.url or ""):
                page.goto(SEP_CARD_URL, wait_until="domcontentloaded", timeout=20000)
            card_resp = self.fetch_json(page, SEP_TRANSCRIPT_CARD_API)
            if isinstance(card_resp, dict):
                for target in card_resp.get("targets") or []:
                    addr = str(target.get("address") or "").strip()
                    if addr.startswith("/portal/site/"):
                        sso_url = urljoin("https://sep.ucas.ac.cn", addr)
                        break
        except Exception:
            pass

        jwxk_page = self.session.new_page()
        try:
            jwxk_page.goto(sso_url, wait_until="domcontentloaded", timeout=30000)
            jwxk_page.wait_for_timeout(1500)
            if "jwxk.ucas.ac.cn" not in (jwxk_page.url or "") or "/error" in (
                jwxk_page.url or ""
            ):
                jwxk_page.goto(
                    SEP_JWXK_SSO_URL, wait_until="domcontentloaded", timeout=30000
                )
                jwxk_page.wait_for_timeout(1500)
            self._jwxk_ready = "jwxk.ucas.ac.cn" in (jwxk_page.url or "")
            if self._jwxk_ready:
                self.session.save_cookies()
            return self._jwxk_ready
        except Exception:
            return False
        finally:
            try:
                jwxk_page.close()
            except Exception:
                pass

    def ensure_mooc_sso(self) -> bool:
        """经 SEP 单点登录进入网络教学平台 (mooc.ucas.edu.cn)。"""
        self.session.check_cancelled()
        if self._mooc_ready:
            return True

        self.ensure_sep_logged_in()
        self.on_status("正在通过 SEP 单点登录网络教学平台 (mooc)...")
        mooc_page = self.session.new_page()
        try:
            mooc_page.goto(SEP_MOOC_SSO_URL, wait_until="domcontentloaded", timeout=30000)
            mooc_page.wait_for_timeout(1800)
            self._mooc_ready = "mooc.ucas.edu.cn" in (mooc_page.url or "")
            if self._mooc_ready:
                self.session.save_cookies()
            return self._mooc_ready
        except Exception:
            return False
        finally:
            try:
                mooc_page.close()
            except Exception:
                pass

    def check_all_subsystems(self, allow_interactive_login: bool = False) -> SubsystemStatus:
        """检测 SEP 主站、教务系统 (jwxk) 与网络教学平台 (mooc) 的连通性。"""
        status = SubsystemStatus()
        if allow_interactive_login:
            sep_page = self.ensure_sep_logged_in()
            status.sep_ok = True
        else:
            status.sep_ok = self.check_sep_silent()
            if not status.sep_ok:
                status.detail = "SEP 登录态未建立或已过期，请点击“打开 Edge 登录 SEP”。"
                return status
            sep_page = self.find_logged_in_sep_page() or self.session.get_page(headless=True)

        status.jwxk_ok = self.ensure_jwxk_sso(sep_page)
        status.mooc_ok = self.ensure_mooc_sso()

        ok_list = ["SEP"]
        if status.jwxk_ok:
            ok_list.append("教务系统")
        if status.mooc_ok:
            ok_list.append("网络教学平台")
        status.detail = "已连通：" + " / ".join(ok_list)
        return status
