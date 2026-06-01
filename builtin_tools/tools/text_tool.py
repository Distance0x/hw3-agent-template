"""
文本文件工具

支持 TXT、Markdown 等纯文本文件的读写操作。

功能：
- read_text_file: 读取文本文件内容
- write_text_file: 写入/追加文本内容
"""
from typing import List, Dict, Any
from pathlib import Path
from builtin_tools.base_tool import BaseBuiltinTool
from utils.logger import get_logger

logger = get_logger(__name__)


class TextFileTool(BaseBuiltinTool):
    """文本文件工具（TXT/MD）"""

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        return [
            {
                "function_name": "read_text_file",
                "display_name": "读取文本文件",
                "description": "读取工作空间中的文本文件（TXT、MD等）内容",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "description": "文件名（相对于工作空间）"}
                    },
                    "required": ["filename"]
                }
            },
            {
                "function_name": "write_text_file",
                "display_name": "写入文本文件",
                "description": "向工作空间中的文本文件写入内容（支持创建和追加）",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "description": "文件名"},
                        "content": {"type": "string", "description": "要写入的内容"},
                        "append": {"type": "boolean", "description": "是否追加模式，默认false（覆盖）"}
                    },
                    "required": ["filename", "content"]
                }
            }
        ]

    def execute(self, function_name: str, arguments: Dict[str, Any]) -> Any:
        if function_name == "read_text_file":
            return self.read_text_file(arguments["filename"])
        elif function_name == "write_text_file":
            return self.write_text_file(
                arguments["filename"],
                arguments["content"],
                arguments.get("append", False)
            )
        raise NotImplementedError(f"TextFileTool 不支持: {function_name}")

    def read_text_file(self, filename: str) -> Dict[str, Any]:
        """读取文本文件（支持自动匹配带UUID后缀的文件名）"""
        try:
            resolved_path = self._get_safe_path(filename)
            file_path = Path(resolved_path)
            if not file_path.exists():
                return {"success": False, "error": f"文件不存在: {filename}"}

            content = file_path.read_text(encoding='utf-8')
            actual_filename = file_path.name  # 实际文件名（可能包含UUID后缀）
            logger.debug(f"TextFileTool: 读取文件 {filename} -> {actual_filename}，大小 {len(content)} 字节")
            return {
                "success": True,
                "filename": actual_filename,  # 返回实际文件名
                "content": content,
                "size": len(content),
                "lines": len(content.split('\n'))
            }
        except Exception as e:
            logger.error(f"TextFileTool: 读取失败 {filename}: {e}")
            return {"success": False, "error": f"读取文件失败: {str(e)}"}

    def write_text_file(self, filename: str, content: str, append: bool = False) -> Dict[str, Any]:
        """写入文本文件"""
        try:
            file_path = Path(self._get_safe_path(filename))
            mode = 'a' if append else 'w'
            with open(file_path, mode, encoding='utf-8') as f:
                f.write(content)
            logger.debug(f"TextFileTool: 写入文件 {filename}，模式={'追加' if append else '覆盖'}")
            return {
                "success": True,
                "filename": filename,
                "path": str(file_path),
                "mode": "append" if append else "write",
                "size": file_path.stat().st_size
            }
        except Exception as e:
            logger.error(f"TextFileTool: 写入失败 {filename}: {e}")
            return {"success": False, "error": f"写入文件失败: {str(e)}"}
