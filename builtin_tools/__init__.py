"""
内置工具包

提供统一的工具创建接口。
每类工具独立实现，通过 ToolRegistry 统一注册和执行。
"""
from typing import Optional, Any
from builtin_tools.tool_registry import ToolRegistry
from builtin_tools.base_tool import BaseBuiltinTool


def create_builtin_tools(workspace_dir: str, tool_config: Optional[Any] = None) -> ToolRegistry:
    """
    创建并注册所有内置工具

    Args:
        workspace_dir: 工作空间目录路径

    Returns:
        已注册所有工具的 ToolRegistry 实例
    """
    registry = ToolRegistry(workspace_dir, tool_config=tool_config)
    registry.register_all()
    return registry


# 保持向后兼容（旧接口）
def get_builtin_file_tools():
    """
    向后兼容接口（已废弃，请使用 create_builtin_tools）

    Returns:
        工具定义字典（OpenAI格式）
    """
    import os
    # 使用临时目录获取定义
    tmp_dir = "/tmp"
    registry = ToolRegistry(tmp_dir)
    registry.register_all()
    return {"tools": registry.get_all_definitions()}


__all__ = ["ToolRegistry", "BaseBuiltinTool", "create_builtin_tools", "get_builtin_file_tools"]
