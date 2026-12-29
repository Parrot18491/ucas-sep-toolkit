"""护眼低饱和极简配色与排版体系（对齐 design-system/palette-tokens.json 全 6 套纸面配色）。"""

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
        swatch="#EBE5D8",
        bg="#F5F2EA",
        sidebar_bg="#EFECE3",
        surface="#FCFBF7",
        surface_subtle="#EDE9DF",
        surface_active="#EBE5D8",
        ink="#1F1E1B",
        ink_secondary="#6E6A61",
        ink_muted="#9C978C",
        border="#E2DDD1",
        border_strong="#CFC8B8",
        accent="#4D735B",
        accent_hover="#3F614C",
        accent_fg="#FCFBF7",
        success="#4D735B",
        success_bg="#E4EFE8",
        warn="#946B38",
        warn_bg="#F3EAD9",
        danger="#9B5B56",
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
        surface_subtle="#E2EAE0",
        surface_active="#DCE6D8",
        ink="#1C231D",
        ink_secondary="#5D6B5F",
        ink_muted="#8C9A8E",
        border="#D4DFD1",
        border_strong="#B8C8B4",
        accent="#3E6B4F",
        accent_hover="#325840",
        accent_fg="#F6F9F5",
        success="#3E6B4F",
        success_bg="#DCECE1",
        warn="#8E6939",
        warn_bg="#F0E9D8",
        danger="#995B57",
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
        surface_subtle="#E2E9EF",
        surface_active="#DCE5EC",
        ink="#1B2229",
        ink_secondary="#5E6C79",
        ink_muted="#8D9AA6",
        border="#D4DEE6",
        border_strong="#BAC9D6",
        accent="#467063",
        accent_hover="#395D52",
        accent_fg="#F7F9FB",
        success="#467063",
        success_bg="#DCEBE6",
        warn="#906B3E",
        warn_bg="#F1EADA",
        danger="#9A5C5C",
        danger_bg="#F1E3E3",
        log_bg="#EFF3F7",
        is_dark=False,
    ),
    "blush": ThemePalette(
        key="blush",
        label="藕荷粉",
        swatch="#EAE0DC",
        bg="#F5EEEC",
        sidebar_bg="#EEE5E2",
        surface="#FCF9F8",
        surface_subtle="#EEE5E2",
        surface_active="#EAE0DC",
        ink="#261F1E",
        ink_secondary="#746664",
        ink_muted="#A29492",
        border="#E4D9D5",
        border_strong="#CEBEB9",
        accent="#4F725E",
        accent_hover="#41604E",
        accent_fg="#FCF9F8",
        success="#4F725E",
        success_bg="#E4EEE8",
        warn="#966C3C",
        warn_bg="#F3E9DA",
        danger="#9A5652",
        danger_bg="#F3E2E1",
        log_bg="#F7F2F0",
        is_dark=False,
    ),
    "lilac": ThemePalette(
        key="lilac",
        label="烟霞紫",
        swatch="#E3DFEC",
        bg="#F0EEF5",
        sidebar_bg="#E8E4F0",
        surface="#F9F8FC",
        surface_subtle="#E8E4F0",
        surface_active="#E3DFEC",
        ink="#211E28",
        ink_secondary="#696475",
        ink_muted="#9893A4",
        border="#DDD8E7",
        border_strong="#C5BDD4",
        accent="#4C7261",
        accent_hover="#3E5F50",
        accent_fg="#F9F8FC",
        success="#4C7261",
        success_bg="#E1EEE8",
        warn="#936B3F",
        warn_bg="#F2E9DB",
        danger="#9B5A60",
        danger_bg="#F2E2E4",
        log_bg="#F3F1F8",
        is_dark=False,
    ),
    "dark": ThemePalette(
        key="dark",
        label="暖炭黑",
        swatch="#282622",
        bg="#161513",
        sidebar_bg="#1B1A17",
        surface="#1E1D1A",
        surface_subtle="#23211E",
        surface_active="#282622",
        ink="#EFECE4",
        ink_secondary="#A6A196",
        ink_muted="#706C64",
        border="#2E2C28",
        border_strong="#46433D",
        accent="#7FA88E",
        accent_hover="#90B69E",
        accent_fg="#161513",
        success="#7FA88E",
        success_bg="#212E26",
        warn="#C7A06A",
        warn_bg="#2F281E",
        danger="#C98B85",
        danger_bg="#312221",
        log_bg="#191815",
        is_dark=True,
    ),
    "obsidian": ThemePalette(
        key="obsidian",
        label="星夜曜石",
        swatch="#1E222B",
        bg="#14161A",
        sidebar_bg="#181B21",
        surface="#1D2128",
        surface_subtle="#242933",
        surface_active="#2C323F",
        ink="#E6EAF2",
        ink_secondary="#9AA3B2",
        ink_muted="#687182",
        border="#2B313D",
        border_strong="#3E4656",
        accent="#7C9BF2",
        accent_hover="#92ADF5",
        accent_fg="#12151C",
        success="#6FB091",
        success_bg="#1B2C26",
        warn="#CFA76B",
        warn_bg="#2E271C",
        danger="#D18486",
        danger_bg="#302024",
        log_bg="#16191F",
        is_dark=True,
    ),
    "forest": ThemePalette(
        key="forest",
        label="墨松深绿",
        swatch="#1F2A25",
        bg="#121715",
        sidebar_bg="#161D1A",
        surface="#1A221F",
        surface_subtle="#212C27",
        surface_active="#293630",
        ink="#E4EDE8",
        ink_secondary="#93A69C",
        ink_muted="#63756C",
        border="#28352F",
        border_strong="#3A4C44",
        accent="#6FA88A",
        accent_hover="#82B89B",
        accent_fg="#111714",
        success="#75B190",
        success_bg="#1B2E25",
        warn="#C9A36B",
        warn_bg="#2D271D",
        danger="#C98785",
        danger_bg="#302122",
        log_bg="#151B18",
        is_dark=True,
    ),
    "midnight": ThemePalette(
        key="midnight",
        label="暮夜靛蓝",
        swatch="#1D2534",
        bg="#121620",
        sidebar_bg="#161B27",
        surface="#1B2230",
        surface_subtle="#222B3C",
        surface_active="#2A354A",
        ink="#E5ECF6",
        ink_secondary="#94A3B8",
        ink_muted="#63728A",
        border="#283347",
        border_strong="#3B4963",
        accent="#6BA3C7",
        accent_hover="#80B4D4",
        accent_fg="#10151E",
        success="#6DAE98",
        success_bg="#1A2C2A",
        warn="#CEA76E",
        warn_bg="#2E281E",
        danger="#CF868B",
        danger_bg="#302126",
        log_bg="#151A25",
        is_dark=True,
    ),
    "pitch": ThemePalette(
        key="pitch",
        label="极夜纯黑",
        swatch="#070708",
        bg="#070708",
        sidebar_bg="#101014",
        surface="#121216",
        surface_subtle="#1A1B21",
        surface_active="#24262F",
        ink="#FFFFFF",
        ink_secondary="#9A9CA6",
        ink_muted="#636670",
        border="#21222A",
        border_strong="#333542",
        accent="#2F71E3",
        accent_hover="#4382EB",
        accent_fg="#FFFFFF",
        success="#4EA874",
        success_bg="#12241A",
        warn="#D4A359",
        warn_bg="#261E11",
        danger="#D96B70",
        danger_bg="#281517",
        log_bg="#0B0B0E",
        is_dark=True,
    ),
}

# 兼容 design-system/palette-tokens.json 中的 camelCase 主题键名
THEME_ALIASES: dict[str, str] = {
    "mistBlue": "mist",
    "mist-blue": "mist",
    "blushOat": "blush",
    "blush-oat": "blush",
    "duskLilac": "lilac",
    "dusk-lilac": "lilac",
    "darkInk": "dark",
    "dark-ink": "dark",
    "antigravity": "pitch",
}

LIGHT_THEMES = ["cream", "sage", "mist", "blush", "lilac"]
DARK_THEMES = ["dark", "pitch", "obsidian", "forest", "midnight"]
THEME_ORDER = LIGHT_THEMES + DARK_THEMES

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


def resolve_theme_key(key: str) -> str | None:
    if key in THEMES:
        return key
    mapped = THEME_ALIASES.get(key)
    if mapped in THEMES:
        return mapped
    return None


class ThemeManager:
    """管理当前护眼主题并在切换时通知所有订阅组件。"""

    def __init__(self, initial_key: str = "cream"):
        self._key = resolve_theme_key(initial_key) or "cream"
        self._listeners: list[Callable[[ThemePalette], None]] = []

    @property
    def key(self) -> str:
        return self._key

    @property
    def palette(self) -> ThemePalette:
        return THEMES[self._key]

    def set_theme(self, key: str) -> ThemePalette:
        resolved = resolve_theme_key(key)
        if resolved is None:
            return self.palette
        if resolved == self._key:
            return self.palette
        self._key = resolved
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
