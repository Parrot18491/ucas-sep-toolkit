"""护眼低饱和极简配色与排版体系。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class ThemePalette:
    key: str
    label: str
    swatch: str
    bg: str
    sidebar_bg: str
    surface: str
    surface_subtle: str
    surface_active: str
    ink: str
    ink_secondary: str
    ink_muted: str
    border: str
    border_strong: str
    accent: str
    accent_hover: str
    accent_fg: str
    success: str
    success_bg: str
    warn: str
    warn_bg: str
    danger: str
    danger_bg: str
    log_bg: str
    is_dark: bool = False


THEMES: dict[str, ThemePalette] = {
    "cream": ThemePalette(
        key="cream",
        label="暖米白",
        swatch="#EFE9DC",
        bg="#F5F2EA",
        sidebar_bg="#EFECE3",
        surface="#FCFBF7",
        surface_subtle="#ECE7DB",
        surface_active="#E5DFD0",
        ink="#23221E",
        ink_secondary="#6B675E",
        ink_muted="#999489",
        border="#E2DDD1",
        border_strong="#CFC8B8",
        accent="#4D735B",
        accent_hover="#3F614C",
        accent_fg="#FAF9F5",
        success="#426D52",
        success_bg="#E4EFE8",
        warn="#946B38",
        warn_bg="#F3EAD9",
        danger="#9B5651",
        danger_bg="#F3E4E2",
        log_bg="#F7F5EE",
        is_dark=False,
    ),
    "sage": ThemePalette(
        key="sage",
        label="豆沙绿",
        swatch="#DCE6D8",
        bg="#EBF1E9",
        sidebar_bg="#E3EBE0",
        surface="#F6F9F5",
        surface_subtle="#DFE8DC",
        surface_active="#D5E1D1",
        ink="#1D241E",
        ink_secondary="#5B695D",
        ink_muted="#8A988C",
        border="#D3DFD0",
        border_strong="#BCCBB8",
        accent="#3E6B4F",
        accent_hover="#325840",
        accent_fg="#F6FAF7",
        success="#366648",
        success_bg="#DCECE1",
        warn="#8E6939",
        warn_bg="#F0E9D8",
        danger="#995854",
        danger_bg="#F1E2E1",
        log_bg="#EFF4ED",
        is_dark=False,
    ),
    "mist": ThemePalette(
        key="mist",
        label="雾霭蓝",
        swatch="#DCE5EC",
        bg="#EBF0F4",
        sidebar_bg="#E2E9EF",
        surface="#F7F9FB",
        surface_subtle="#DFE7EE",
        surface_active="#D4DFEA",
        ink="#1B2229",
        ink_secondary="#5D6B78",
        ink_muted="#8B98A4",
        border="#D4DEE6",
        border_strong="#BCCAD6",
        accent="#42687C",
        accent_hover="#355668",
        accent_fg="#F7FAFC",
        success="#3F6E5F",
        success_bg="#DCEBE6",
        warn="#906B3E",
        warn_bg="#F1EADA",
        danger="#9A5959",
        danger_bg="#F1E3E3",
        log_bg="#EFF3F7",
        is_dark=False,
    ),
    "dark": ThemePalette(
        key="dark",
        label="暖炭黑",
        swatch="#2B2925",
        bg="#161513",
        sidebar_bg="#1B1A17",
        surface="#201F1C",
        surface_subtle="#292723",
        surface_active="#32302B",
        ink="#ECE8DF",
        ink_secondary="#A6A196",
        ink_muted="#736F66",
        border="#2F2D28",
        border_strong="#44413B",
        accent="#6F9A7E",
        accent_hover="#80AA8F",
        accent_fg="#141815",
        success="#7FA88E",
        success_bg="#212E26",
        warn="#C7A06A",
        warn_bg="#2F281E",
        danger="#C78782",
        danger_bg="#312221",
        log_bg="#191815",
        is_dark=True,
    ),
}

THEME_ORDER = ["cream", "sage", "mist", "dark"]

FONT_FAMILY = "Microsoft YaHei UI"
MONO_FAMILY = "Consolas"

FONTS = {
    "brand": (FONT_FAMILY, 13, "bold"),
    "h1": (FONT_FAMILY, 16, "bold"),
    "h2": (FONT_FAMILY, 12, "bold"),
    "h3": (FONT_FAMILY, 10, "bold"),
    "body": (FONT_FAMILY, 10),
    "body_bold": (FONT_FAMILY, 10, "bold"),
    "small": (FONT_FAMILY, 9),
    "caption": (FONT_FAMILY, 8),
    "mono": (MONO_FAMILY, 9),
}


class ThemeManager:
    """管理当前护眼主题并在切换时通知所有订阅组件。"""

    def __init__(self, initial_key: str = "cream"):
        self._key = initial_key if initial_key in THEMES else "cream"
        self._listeners: list[Callable[[ThemePalette], None]] = []

    @property
    def key(self) -> str:
        return self._key

    @property
    def palette(self) -> ThemePalette:
        return THEMES[self._key]

    def set_theme(self, key: str) -> ThemePalette:
        if key not in THEMES:
            return self.palette
        if key == self._key:
            return self.palette
        self._key = key
        palette = self.palette
        for cb in list(self._listeners):
            try:
                cb(palette)
            except Exception:
                pass
        return palette

    def subscribe(self, callback: Callable[[ThemePalette], None]) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def unsubscribe(self, callback: Callable[[ThemePalette], None]) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)
