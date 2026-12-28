"""本地配置持久化（主题、窗口尺寸、导出目录与各工具偏好）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import DEFAULT_EXPORT_DIR, SETTINGS_PATH

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "cream",
    "window_geometry": "1040x680",
    "headless_default": True,
    "export_dir": str(DEFAULT_EXPORT_DIR),
    "log_expanded": False,
    "tool_configs": {},
}


class SettingsStore:
    """轻量 JSON 配置管理器，读写安全且自动回退默认值。"""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else SETTINGS_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> dict[str, Any]:
        merged = dict(DEFAULT_SETTINGS)
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    merged.update(raw)
                    if not isinstance(merged.get("tool_configs"), dict):
                        merged["tool_configs"] = {}
            except Exception:
                pass
        self._data = merged
        return self._data

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any, persist: bool = True) -> None:
        self._data[key] = value
        if persist:
            self.save()

    def get_tool_config(self, tool_id: str) -> dict[str, Any]:
        configs = self._data.setdefault("tool_configs", {})
        entry = configs.get(tool_id)
        if not isinstance(entry, dict):
            return {}
        return dict(entry)

    def set_tool_config(self, tool_id: str, values: dict[str, Any]) -> None:
        configs = self._data.setdefault("tool_configs", {})
        current = configs.get(tool_id)
        if not isinstance(current, dict):
            current = {}
        current.update(values)
        configs[tool_id] = current
        self.save()

    @property
    def export_dir(self) -> Path:
        raw = str(self._data.get("export_dir") or DEFAULT_EXPORT_DIR).strip()
        target = Path(raw) if raw else DEFAULT_EXPORT_DIR
        target.mkdir(parents=True, exist_ok=True)
        return target
