"""面向电脑大屏调校的低亮度护眼配色与排版体系（5 浅色柔光纸面 + 5 深邃暗色）。"""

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
    # ---------------- 5 套低亮度柔光纸面系（适配电脑大屏，告别高白刺眼） ----------------
    "cream": ThemePalette(
        key="cream",
        label="暖米白",
        swatch="#CFC8B8",
        bg="#CFC8B8",
        sidebar_bg="#C5BDA9",
        surface="#D9D3C5",
        surface_subtle="#C3BBA9",
        surface_active="#B8AF9B",
        ink="#1B1A17",
        ink_secondary="#4A463E",
        ink_muted="#6E695E",
        border="#B2A997",
        border_strong="#978E7B",
        accent="#3B5D47",
        accent_hover="#2F4D3A",
        accent_fg="#EAE6DC",
        success="#325840",
        success_bg="#BDCBBF",
        warn="#785322",
        warn_bg="#CFC2A6",
        danger="#7F413C",
        danger_bg="#CFB8B4",
        log_bg="#C9C1B0",
        is_dark=False,
    ),
    "sage": ThemePalette(
        key="sage",
        label="豆沙绿",
        swatch="#BFCBBF",
        bg="#BFCBBF",
        sidebar_bg="#B4C2B4",
        surface="#CBD6CA",
        surface_subtle="#B3C1B2",
        surface_active="#A6B6A5",
        ink="#171E18",
        ink_secondary="#404D42",
        ink_muted="#617063",
        border="#A0B0A0",
        border_strong="#859685",
        accent="#2F593E",
        accent_hover="#254831",
        accent_fg="#E5ECE6",
        success="#295238",
        success_bg="#AFC3B3",
        warn="#745324",
        warn_bg="#C7C1A6",
        danger="#7D413E",
        danger_bg="#C8B6B4",
        log_bg="#B9C6B9",
        is_dark=False,
    ),
    "mist": ThemePalette(
        key="mist",
        label="雾霭蓝",
        swatch="#BFC8D1",
        bg="#BFC8D1",
        sidebar_bg="#B3BEC9",
        surface="#CBD3DC",
        surface_subtle="#B2BDC8",
        surface_active="#A5B2BF",
        ink="#151C22",
        ink_secondary="#3E4B57",
        ink_muted="#5F6D7A",
        border="#9EAAB7",
        border_strong="#8291A0",
        accent="#325951",
        accent_hover="#274741",
        accent_fg="#E5ECEF",
        success="#2D574C",
        success_bg="#AEC2BE",
        warn="#755327",
        warn_bg="#C8C0AA",
        danger="#7E4244",
        danger_bg="#C8B6B8",
        log_bg="#B8C2CC",
        is_dark=False,
    ),
    "blush": ThemePalette(
        key="blush",
        label="藕荷粉",
        swatch="#CEC2BF",
        bg="#CEC2BF",
        sidebar_bg="#C3B6B2",
        surface="#D8CECB",
        surface_subtle="#C2B5B1",
        surface_active="#B6A7A3",
        ink="#201A19",
        ink_secondary="#504442",
        ink_muted="#736562",
        border="#B0A29E",
        border_strong="#958682",
        accent="#3D5D4B",
        accent_hover="#314C3D",
        accent_fg="#ECE6E4",
        success="#365845",
        success_bg="#BCC7BF",
        warn="#785225",
        warn_bg="#CEBEA8",
        danger="#7D3E3B",
        danger_bg="#CEB4B2",
        log_bg="#C8BCB8",
        is_dark=False,
    ),
    "lilac": ThemePalette(
        key="lilac",
        label="烟霞紫",
        swatch="#C5C1CE",
        bg="#C5C1CE",
        sidebar_bg="#B9B4C4",
        surface="#D0CDD9",
        surface_subtle="#B8B3C3",
        surface_active="#ABA5B8",
        ink="#1B1822",
        ink_secondary="#484354",
        ink_muted="#696376",
        border="#A59FB3",
        border_strong="#8A839A",
        accent="#3A5D4E",
        accent_hover="#2E4C3F",
        accent_fg="#E8E6EE",
        success="#345848",
        success_bg="#B6C5BE",
        warn="#765328",
        warn_bg="#C9BEAB",
        danger="#7E4047",
        danger_bg="#C9B4B8",
        log_bg="#BFBAC9",
        is_dark=False,
    ),
    # ---------------- 5 套深邃护眼暗色系（更暗底色 + 柔和不泛光文字） ----------------
    "dark": ThemePalette(
        key="dark",
        label="暖炭黑",
        swatch="#1B1917",
        bg="#0E0D0C",
        sidebar_bg="#12110F",
        surface="#151412",
        surface_subtle="#1C1A18",
        surface_active="#23211E",
        ink="#CFCBC2",
        ink_secondary="#8E897F",
        ink_muted="#5E5B53",
        border="#24221F",
        border_strong="#36332E",
        accent="#648A72",
        accent_hover="#749A82",
        accent_fg="#0E120F",
        success="#6A9178",
        success_bg="#17221B",
        warn="#AD8A57",
        warn_bg="#241E15",
        danger="#AE746F",
        danger_bg="#251918",
        log_bg="#100F0E",
        is_dark=True,
    ),
    "pitch": ThemePalette(
        key="pitch",
        label="极夜纯黑",
        swatch="#060608",
        bg="#050506",
        sidebar_bg="#0A0A0C",
        surface="#0D0D10",
        surface_subtle="#14151A",
        surface_active="#1C1E26",
        ink="#D6D9E0",
        ink_secondary="#838792",
        ink_muted="#535762",
        border="#1A1B22",
        border_strong="#2B2D38",
        accent="#2962C9",
        accent_hover="#3873DB",
        accent_fg="#E8EEFA",
        success="#449165",
        success_bg="#0E1D15",
        warn="#B88C4B",
        warn_bg="#20190E",
        danger="#BF5E63",
        danger_bg="#211214",
        log_bg="#08080A",
        is_dark=True,
    ),
    "obsidian": ThemePalette(
        key="obsidian",
        label="星夜曜石",
        swatch="#151921",
        bg="#0C0E12",
        sidebar_bg="#101217",
        surface="#13161C",
        surface_subtle="#1A1E26",
        surface_active="#222732",
        ink="#CCD1DC",
        ink_secondary="#838C9B",
        ink_muted="#565E6D",
        border="#20252F",
        border_strong="#313847",
        accent="#627FD1",
        accent_hover="#7490DF",
        accent_fg="#0C0F16",
        success="#5B967A",
        success_bg="#13211C",
        warn="#B38F59",
        warn_bg="#231D14",
        danger="#B56E71",
        danger_bg="#25181B",
        log_bg="#0E1015",
        is_dark=True,
    ),
    "forest": ThemePalette(
        key="forest",
        label="墨松深绿",
        swatch="#15201B",
        bg="#0B0F0D",
        sidebar_bg="#0E1411",
        surface="#111815",
        surface_subtle="#18211D",
        surface_active="#1F2B26",
        ink="#CBD5CF",
        ink_secondary="#7E9187",
        ink_muted="#52635B",
        border="#1E2924",
        border_strong="#2E3E37",
        accent="#588C71",
        accent_hover="#689C81",
        accent_fg="#0B110E",
        success="#5F9678",
        success_bg="#13221B",
        warn="#B08D5A",
        warn_bg="#231E15",
        danger="#B07371",
        danger_bg="#25191A",
        log_bg="#0D1210",
        is_dark=True,
    ),
    "midnight": ThemePalette(
        key="midnight",
        label="暮夜靛蓝",
        swatch="#151D2B",
        bg="#0B0E16",
        sidebar_bg="#0E131D",
        surface="#121723",
        surface_subtle="#19202F",
        surface_active="#202A3D",
        ink="#CCD4E0",
        ink_secondary="#7E8DA3",
        ink_muted="#526075",
        border="#1E2738",
        border_strong="#2E3B52",
        accent="#5689AB",
        accent_hover="#6699BA",
        accent_fg="#0A0F17",
        success="#589380",
        success_bg="#12211F",
        warn="#B3905C",
        warn_bg="#231E15",
        danger="#B37075",
        danger_bg="#25181C",
        log_bg="#0D111B",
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
