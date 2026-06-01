"""
工作空间管理工具

提供文件列表查询、删除和元信息获取功能。

功能：
- list_workspace_files: 列出工作空间文件
- delete_workspace_file: 删除文件
- get_file_info: 获取文件详细信息
"""
import os
from typing import List, Dict, Any
from pathlib import Path
from datetime import datetime
from builtin_tools.base_tool import BaseBuiltinTool
from utils.logger import get_logger

logger = get_logger(__name__)


class WorkspaceTool(BaseBuiltinTool):
    """工作空间管理工具"""

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        return [
            {
                "function_name": "list_workspace_files",
                "display_name": "列出工作空间文件",
                "description": "列出工作空间中的文件（支持递归搜索和通配符过滤）。返回的 filename 包含相对路径（如 test_data/c8-24_front.jpg）。",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "pattern": {
                            "type": "string",
                            "description": "文件匹配模式。示例：'*' 或 '**/*.*' 递归列出所有文件；'*.txt' 列出当前目录的 .txt 文件；'**/*.txt' 递归列出所有 .txt 文件；'test_data/*.*' 列出 test_data 目录下的所有文件（递归）"
                        }
                    }
                }
            },
            {
                "function_name": "delete_workspace_file",
                "display_name": "删除文件",
                "description": "删除工作空间中的指定文件",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "description": "要删除的文件名"}
                    },
                    "required": ["filename"]
                }
            },
            {
                "function_name": "get_file_info",
                "display_name": "获取文件信息",
                "description": "获取工作空间中文件的详细信息（大小、时间等）",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "description": "文件名"}
                    },
                    "required": ["filename"]
                }
            }
        ]

    def execute(self, function_name: str, arguments: Dict[str, Any]) -> Any:
        if function_name == "list_workspace_files":
            return self.list_workspace_files(arguments.get("pattern", "*"))
        elif function_name == "delete_workspace_file":
            return self.delete_workspace_file(arguments["filename"])
        elif function_name == "get_file_info":
            return self.get_file_info(arguments["filename"])
        raise NotImplementedError(f"WorkspaceTool 不支持: {function_name}")

    def list_workspace_files(self, pattern: str = "*") -> Dict[str, Any]:
        """
        列出工作空间文件（支持递归）

        Args:
            pattern: 文件匹配模式
                - "*" 或 "**/*.*": 递归列出所有文件
                - "*.txt": 列出当前目录的 .txt 文件
                - "**/*.txt": 递归列出所有 .txt 文件
                - "test_data/*.*": 列出 test_data 目录下的所有文件（递归）

        Returns:
            包含文件列表的字典，filename 包含相对路径
        """
        try:
            workspace = Path(self.workspace_dir)
            files = []

            # 检查是否需要递归搜索
            # 如果模式包含 / 或 **，则使用 rglob 递归搜索
            use_recursive = "/" in pattern or "**" in pattern or pattern == "*"

            if use_recursive:
                # 使用 rglob 递归搜索
                if pattern == "*":
                    # 特殊情况：列出所有文件（递归）
                    pattern = "**/*.*"

                # 处理类似 "test_data/*.*" 的模式
                if pattern.startswith("test_data/") or "/" in pattern:
                    # 将 test_data/*.* 转换为 test_data/**/*.*
                    parts = pattern.split("/")
                    if len(parts) == 2 and not parts[1].startswith("**"):
                        pattern = f"{parts[0]}/**/{parts[1]}"

                for path in workspace.glob(pattern):
                    if path.is_file():
                        stat = path.stat()
                        # 计算相对于工作空间的路径
                        relative_path = path.relative_to(workspace)
                        files.append({
                            "filename": str(relative_path).replace("\\", "/"),  # 使用正斜杠
                            "size": stat.st_size,
                            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                            "extension": path.suffix
                        })
            else:
                # 非递归搜索（只搜索当前目录）
                for path in workspace.glob(pattern):
                    if path.is_file():
                        stat = path.stat()
                        files.append({
                            "filename": path.name,
                            "size": stat.st_size,
                            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                            "extension": path.suffix
                        })

            files.sort(key=lambda x: x["modified"], reverse=True)
            logger.debug(f"WorkspaceTool: 列出文件，模式={pattern}，递归={use_recursive}，{len(files)} 个文件")
            return {"success": True, "files": files, "total": len(files)}
        except Exception as e:
            logger.error(f"WorkspaceTool: 列出文件失败: {e}")
            return {"success": False, "error": f"列出文件失败: {str(e)}"}

    def delete_workspace_file(self, filename: str) -> Dict[str, Any]:
        """删除工作空间文件"""
        try:
            file_path = Path(self._get_safe_path(filename))
            if not file_path.exists():
                return {"success": False, "error": f"文件不存在: {filename}"}

            file_path.unlink()
            logger.info(f"WorkspaceTool: 删除文件 {filename}")
            return {"success": True, "filename": filename, "message": "文件已删除"}
        except Exception as e:
            logger.error(f"WorkspaceTool: 删除失败 {filename}: {e}")
            return {"success": False, "error": f"删除文件失败: {str(e)}"}

    def get_file_info(self, filename: str) -> Dict[str, Any]:
        """获取文件详细信息"""
        try:
            file_path = Path(self._get_safe_path(filename))
            if not file_path.exists():
                return {"success": False, "error": f"文件不存在: {filename}"}

            stat = file_path.stat()
            logger.debug(f"WorkspaceTool: 获取文件信息 {filename}")
            return {
                "success": True,
                "filename": filename,
                "path": str(file_path),
                "size": stat.st_size,
                "created": datetime.fromtimestamp(stat.st_ctime).isoformat(),
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                "is_file": file_path.is_file(),
                "extension": file_path.suffix
            }
        except Exception as e:
            logger.error(f"WorkspaceTool: 获取信息失败 {filename}: {e}")
            return {"success": False, "error": f"获取文件信息失败: {str(e)}"}
