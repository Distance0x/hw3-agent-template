"""
内置工具注册表

统一管理所有内置工具的注册、查询和执行。
通过注册表模式实现工具的松耦合，便于扩展新工具。
"""
from typing import List, Dict, Any, Optional, Type
from builtin_tools.base_tool import BaseBuiltinTool
from utils.logger import get_logger

logger = get_logger(__name__)


class ToolRegistry:
    """
    内置工具注册表

    管理所有已注册的工具类，提供统一的工具定义和执行接口。

    使用方式：
    ```python
    registry = ToolRegistry(workspace_dir="/path/to/workspace")
    registry.register_all()  # 注册所有工具

    # 获取所有工具定义（用于注入到LLM）
    definitions = registry.get_all_definitions()

    # 执行工具
    result = registry.execute("read_text_file", {"filename": "test.txt"})
    ```

    扩展新工具：
    1. 创建新工具类继承 BaseBuiltinTool
    2. 实现 get_tool_definitions() 和 execute()
    3. 在 tools/__init__.py 的 ALL_TOOL_CLASSES 中添加
    4. register_all() 会自动注册
    """

    def __init__(self, workspace_dir: str, tool_config: Optional[Any] = None):
        """
        初始化注册表

        Args:
            workspace_dir: 工作空间目录
        """
        self.workspace_dir = workspace_dir
        self.tool_config = tool_config
        self._tools: Dict[str, BaseBuiltinTool] = {}  # function_name -> tool instance
        self._tool_instances: List[BaseBuiltinTool] = []  # 已注册的工具实例列表

    def register(self, tool_class: Type[BaseBuiltinTool]) -> "ToolRegistry":
        """
        注册一个工具类

        Args:
            tool_class: 工具类（继承自 BaseBuiltinTool）

        Returns:
            self（支持链式调用）
        """
        try:
            try:
                instance = tool_class(self.workspace_dir, tool_config=self.tool_config)
            except TypeError:
                instance = tool_class(self.workspace_dir)
            self._tool_instances.append(instance)

            # 注册每个函数
            for definition in instance.get_tool_definitions():
                func_name = definition["function_name"]
                self._tools[func_name] = instance
                logger.debug(f"ToolRegistry: 注册工具 {func_name} ({tool_class.__name__})")
            for func_name in getattr(instance, "get_compat_function_names", lambda: [])():
                self._tools[func_name] = instance
                logger.debug(f"ToolRegistry: 注册兼容工具 {func_name} ({tool_class.__name__})")

            logger.info(f"ToolRegistry: 已注册 {tool_class.__name__}，包含 {len(instance.get_tool_definitions())} 个工具")
        except Exception as e:
            logger.error(f"ToolRegistry: 注册 {tool_class.__name__} 失败: {e}")

        return self

    def register_all(self) -> "ToolRegistry":
        """
        注册所有内置工具

        从 tools/__init__.py 的 ALL_TOOL_CLASSES 中加载所有工具类。

        Returns:
            self（支持链式调用）
        """
        from builtin_tools.tools import ALL_TOOL_CLASSES, SearchTool

        file_tools_enabled = bool(getattr(self.tool_config, "enable_builtin_tools", True))
        web_search_cfg = getattr(self.tool_config, "web_search", None)
        web_search_enabled = bool(getattr(web_search_cfg, "enabled", False))

        tool_classes: List[Type[BaseBuiltinTool]] = []
        if file_tools_enabled:
            tool_classes.extend(ALL_TOOL_CLASSES)
        if web_search_enabled:
            tool_classes.append(SearchTool)

        logger.info(f"ToolRegistry: 开始注册 {len(tool_classes)} 个工具类")
        for tool_class in tool_classes:
            self.register(tool_class)

        logger.info(f"ToolRegistry: 注册完成，共 {len(self._tools)} 个工具函数")
        return self

    def get_all_definitions(self) -> List[Dict[str, Any]]:
        """
        获取所有工具定义

        Returns:
            所有工具的定义列表（用于注入到 LLM 提示词）
        """
        definitions = []
        for instance in self._tool_instances:
            definitions.extend(instance.get_tool_definitions())
        return definitions

    def execute(self, function_name: str, arguments: Dict[str, Any]) -> Any:
        """
        执行指定工具

        Args:
            function_name: 工具函数名
            arguments: 执行参数

        Returns:
            工具执行结果

        Raises:
            ValueError: 工具不存在
        """
        tool = self._tools.get(function_name)
        if not tool:
            available = list(self._tools.keys())
            raise ValueError(f"工具不存在: {function_name}。可用工具: {available}")

        logger.debug(f"ToolRegistry: 执行工具 {function_name}，参数: {arguments}")
        try:
            result = tool.execute(function_name, arguments)
            logger.debug(f"ToolRegistry: 工具 {function_name} 执行完成")
            return result
        except Exception as e:
            logger.error(f"ToolRegistry: 工具 {function_name} 执行失败: {e}")
            return {"success": False, "error": str(e)}

    def has_tool(self, function_name: str) -> bool:
        """检查工具是否已注册"""
        return function_name in self._tools

    @property
    def tool_count(self) -> int:
        """已注册的工具数量"""
        return len(self._tools)
