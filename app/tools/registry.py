"""工具注册中心：统一管理所有内置页面与后续新增的 SEP 实用工具。"""

from __future__ import annotations

from collections import OrderedDict

from .base import BaseTool
from .course_eval import CourseEvalTool
from .lecture_assistant import LectureAssistantTool
from .mooc_assistant import MoocAssistantTool
from .overview import OverviewTool
from .portal_launcher import PortalLauncherTool
from .settings_view import SettingsTool


class ToolRegistry:
    """保持注册顺序的工具仓库。"""

    def __init__(self) -> None:
        self._tools: OrderedDict[str, BaseTool] = OrderedDict()

    def register(self, tool: BaseTool) -> None:
        if not tool.tool_id:
            raise ValueError("tool_id 不能为空")
        if tool.tool_id in self._tools:
            raise ValueError(f"重复的工具 ID: {tool.tool_id}")
        self._tools[tool.tool_id] = tool

    def get(self, tool_id: str) -> BaseTool | None:
        return self._tools.get(tool_id)

    def list_all(self) -> list[BaseTool]:
        return list(self._tools.values())

    def list_by_category(self, category: str) -> list[BaseTool]:
        return [t for t in self._tools.values() if t.category == category]


def build_default_registry() -> ToolRegistry:
    """构建默认工具注册表；后续新增 SEP 工具只需在此 register 即可。"""
    registry = ToolRegistry()
    registry.register(OverviewTool())
    registry.register(CourseEvalTool())
    registry.register(LectureAssistantTool())
    registry.register(MoocAssistantTool())
    registry.register(PortalLauncherTool())
    # --- 后续新增 SEP 实用工具请在此处继续 register(...) ---
    registry.register(SettingsTool())
    return registry
