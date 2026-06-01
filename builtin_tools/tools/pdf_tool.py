"""
PDF 文件工具

支持 PDF 文件的文本读取操作。
依赖: PyPDF2

功能：
- read_pdf_file: 读取PDF文本内容

注意：仅支持读取，不支持写入（生成PDF请使用Word→PDF转换）
"""
from typing import List, Dict, Any
from pathlib import Path
from builtin_tools.base_tool import BaseBuiltinTool
from utils.logger import get_logger

logger = get_logger(__name__)


class PdfFileTool(BaseBuiltinTool):
    """PDF 文件工具（需要 PyPDF2）"""

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        return [
            {
                "function_name": "read_pdf_file",
                "display_name": "读取PDF文件",
                "description": "读取工作空间中PDF文件的文本内容",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "description": "PDF文件名"}
                    },
                    "required": ["filename"]
                }
            }
        ]

    def execute(self, function_name: str, arguments: Dict[str, Any]) -> Any:
        if function_name == "read_pdf_file":
            return self.read_pdf_file(arguments["filename"])
        raise NotImplementedError(f"PdfFileTool 不支持: {function_name}")

    def read_pdf_file(self, filename: str) -> Dict[str, Any]:
        """读取 PDF 文件文本内容"""
        try:
            import PyPDF2
        except ImportError:
            return {"success": False, "error": "需要安装 PyPDF2: pip install PyPDF2"}

        try:
            file_path = Path(self._get_safe_path(filename))
            if not file_path.exists():
                return {"success": False, "error": f"文件不存在: {filename}"}

            text_content = []
            with open(file_path, 'rb') as f:
                reader = PyPDF2.PdfReader(f)
                total_pages = len(reader.pages)
                for page_num, page in enumerate(reader.pages, 1):
                    text = page.extract_text()
                    if text:
                        text_content.append(f"--- 第{page_num}页 ---\n{text}")

            full_text = "\n\n".join(text_content)
            logger.debug(f"PdfFileTool: 读取 {filename}，{total_pages} 页，{len(full_text)} 字符")
            return {
                "success": True,
                "filename": filename,
                "content": full_text,
                "total_pages": total_pages,
                "total_chars": len(full_text)
            }
        except Exception as e:
            logger.error(f"PdfFileTool: 读取失败 {filename}: {e}")
            return {"success": False, "error": f"读取PDF失败: {str(e)}"}
