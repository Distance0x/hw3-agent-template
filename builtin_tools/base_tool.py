"""
内置工具基类

定义所有内置工具组必须实现的标准接口。
使用插件模式，每类工具独立实现，统一注册到工具注册表。
"""
from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional
import os
from utils.logger import get_logger

logger = get_logger(__name__)


class BaseBuiltinTool(ABC):
    """
    内置工具抽象基类

    每类工具（文本、CSV、Excel等）继承此类并实现：
    - get_tool_definitions(): 返回 OpenAI function calling 格式的工具定义
    - execute(): 执行指定工具

    扩展新工具类型步骤：
    1. 创建新文件继承 BaseBuiltinTool
    2. 实现 get_tool_definitions() 和 execute()
    3. 在 tools/__init__.py 中注册

    使用示例：
    ```python
    tool = TextFileTool(workspace_dir="/path/to/workspace")
    definitions = tool.get_tool_definitions()  # 获取工具定义
    result = tool.execute("read_text_file", {"filename": "test.txt"})  # 执行工具
    ```
    """

    def __init__(self, workspace_dir: str, tool_config: Optional[Any] = None):
        """
        初始化工具

        Args:
            workspace_dir: 工作空间目录路径，所有文件操作限制在此目录内
        """
        self.workspace_dir = workspace_dir
        self.tool_config = tool_config

    @abstractmethod
    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        """
        获取工具定义列表（OpenAI function calling 格式）

        Returns:
            工具定义列表，每个元素格式：
            {
                "function_name": str,        # 函数名
                "display_name": str,         # 显示名称
                "description": str,          # 功能描述
                "parameters_schema": dict,   # 参数schema（JSON Schema格式）
            }
        """
        pass

    @abstractmethod
    def execute(self, function_name: str, arguments: Dict[str, Any]) -> Any:
        """
        执行指定工具

        Args:
            function_name: 工具函数名（与get_tool_definitions中一致）
            arguments: 执行参数

        Returns:
            执行结果（字典格式）

        Raises:
            NotImplementedError: 如果工具不支持该函数
            ValueError: 如果参数无效
        """
        pass

    def _get_safe_path(self, filename: str) -> str:
        """
        获取安全的文件路径（防止路径遍历攻击）

        支持文件名自动匹配：如果原始文件名不存在，会尝试匹配带 UUID 后缀的文件
        例如：README.md -> README-{uuid}.md

        Args:
            filename: 相对路径文件名

        Returns:
            完整的安全文件路径

        Raises:
            ValueError: 路径不在工作空间内
        """
        # 规范化路径
        full_path = os.path.realpath(os.path.join(self.workspace_dir, filename))
        workspace_real = os.path.realpath(self.workspace_dir)

        # 确保路径在工作空间内
        if not full_path.startswith(workspace_real):
            raise ValueError(f"路径安全错误：'{filename}' 不在工作空间内")

        # 如果文件存在，直接返回
        if os.path.exists(full_path):
            return full_path

        # 尝试模糊匹配：查找带 UUID 后缀的文件（格式：name-{8位uuid}.ext）
        from pathlib import Path
        import glob

        file_path = Path(filename)
        stem = file_path.stem  # 文件名（不含扩展名）
        suffix = file_path.suffix  # 扩展名
        parent = file_path.parent  # 父目录

        # 有些前端文件引用会带上 project/session 前缀，例如：
        # 9b6f.../0177.../api_server-xxxx.py。实际工作空间里通常只保存文件名。
        # 先按 basename 在全工作空间精确查找，避免智能体因为长引用路径读不到文件。
        basename_matches = []
        for root, _, files in os.walk(self.workspace_dir):
            if file_path.name in files:
                basename_matches.append(os.path.realpath(os.path.join(root, file_path.name)))
        if len(basename_matches) == 1:
            logger.debug(f"文件名自动匹配: {filename} -> {Path(basename_matches[0]).relative_to(workspace_real)}")
            return basename_matches[0]

        # 构建匹配模式：name-????????.ext（8位UUID）
        pattern = os.path.join(self.workspace_dir, str(parent), f"{stem}-????????{suffix}")
        matches = glob.glob(pattern)

        if matches:
            # 返回第一个匹配的文件（通常只有一个）
            matched_path = os.path.realpath(matches[0])
            logger.debug(f"文件名自动匹配: {filename} -> {Path(matched_path).name}")
            return matched_path

        # 如果长路径无法按父目录匹配，再在全工作空间里按带 UUID 后缀的 basename 匹配。
        fuzzy_matches = []
        for root, _, _ in os.walk(self.workspace_dir):
            fuzzy_matches.extend(glob.glob(os.path.join(root, f"{stem}-????????{suffix}")))
        if len(fuzzy_matches) == 1:
            matched_path = os.path.realpath(fuzzy_matches[0])
            logger.debug(f"文件名模糊匹配: {filename} -> {Path(matched_path).relative_to(workspace_real)}")
            return matched_path

        # 没有匹配到，返回原始路径（调用方会处理文件不存在的情况）
        return full_path

    def _file_exists(self, filename: str) -> bool:
        """检查工作空间中文件是否存在"""
        try:
            path = self._get_safe_path(filename)
            return os.path.exists(path)
        except ValueError:
            return False
