"""
Word 文件工具

支持 Word (.doc, .docx) 格式文件的读写操作。
依赖: python-docx (用于.docx), textract (用于.doc，可选)

功能：
- read_word_file: 读取Word文档文本（支持.doc和.docx）
- write_word_file: 创建Word文档（仅.docx）
"""
from typing import List, Dict, Any
from pathlib import Path
from builtin_tools.base_tool import BaseBuiltinTool
from utils.logger import get_logger

logger = get_logger(__name__)


class WordFileTool(BaseBuiltinTool):
    """Word 文件工具（需要 python-docx）"""

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        return [
            {
                "function_name": "read_word_file",
                "display_name": "读取Word文件",
                "description": "读取工作空间中Word文档的文本内容，支持.doc和.docx格式",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "description": "Word文件名（.doc 或 .docx）"}
                    },
                    "required": ["filename"]
                }
            },
            {
                "function_name": "write_word_file",
                "display_name": "写入Word文件",
                "description": "创建工作空间中的Word文档，写入段落内容",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "description": "Word文件名（.docx）"},
                        "paragraphs": {"type": "array", "items": {"type": "string"}, "description": "段落内容列表"}
                    },
                    "required": ["filename", "paragraphs"]
                }
            }
        ]

    def execute(self, function_name: str, arguments: Dict[str, Any]) -> Any:
        if function_name == "read_word_file":
            return self.read_word_file(arguments["filename"])
        elif function_name == "write_word_file":
            return self.write_word_file(arguments["filename"], arguments["paragraphs"])
        raise NotImplementedError(f"WordFileTool 不支持: {function_name}")

    def read_word_file(self, filename: str) -> Dict[str, Any]:
        """读取 Word 文档（支持 .doc 和 .docx）"""
        file_path = Path(self._get_safe_path(filename))
        if not file_path.exists():
            return {"success": False, "error": f"文件不存在: {filename}"}

        # 检查文件格式
        if filename.lower().endswith('.doc'):
            # 旧版 .doc 格式，尝试使用 textract
            return self._read_doc_file(file_path, filename)
        elif filename.lower().endswith('.docx'):
            # 新版 .docx 格式，使用 python-docx
            return self._read_docx_file(file_path, filename)
        else:
            return {"success": False, "error": f"不支持的文件格式: {filename}，仅支持 .doc 和 .docx"}

    def _read_docx_file(self, file_path: Path, filename: str) -> Dict[str, Any]:
        """读取 .docx 文件"""
        try:
            from docx import Document
        except ImportError:
            return {"success": False, "error": "需要安装 python-docx: pip install python-docx"}

        try:
            doc = Document(file_path)
            paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
            content = "\n\n".join(paragraphs)

            logger.debug(f"WordFileTool: 读取 .docx {filename}，{len(paragraphs)} 段落")
            return {
                "success": True,
                "filename": filename,
                "content": content,
                "paragraphs": paragraphs,
                "total_paragraphs": len(paragraphs)
            }
        except Exception as e:
            logger.error(f"WordFileTool: 读取 .docx 失败 {filename}: {e}")
            return {"success": False, "error": f"读取Word失败: {str(e)}"}

    def _read_doc_file(self, file_path: Path, filename: str) -> Dict[str, Any]:
        """读取 .doc 文件（旧版Word格式）"""
        try:
            import textract
        except ImportError:
            return {
                "success": False,
                "error": "旧版 .doc 格式需要安装 textract: pip install textract\n或者请将文件转换为 .docx 格式后重试"
            }

        try:
            # 使用 textract 提取文本
            text = textract.process(str(file_path), method='antiword').decode('utf-8')
            paragraphs = [p.strip() for p in text.split('\n\n') if p.strip()]
            content = "\n\n".join(paragraphs)

            logger.debug(f"WordFileTool: 读取 .doc {filename}，{len(paragraphs)} 段落")
            return {
                "success": True,
                "filename": filename,
                "content": content,
                "paragraphs": paragraphs,
                "total_paragraphs": len(paragraphs)
            }
        except Exception as e:
            logger.error(f"WordFileTool: 读取 .doc 失败 {filename}: {e}")
            return {
                "success": False,
                "error": f"读取 .doc 文件失败: {str(e)}\n建议: 请将文件转换为 .docx 格式后重试，或安装 antiword 工具"
            }

    def write_word_file(self, filename: str, paragraphs: List[str]) -> Dict[str, Any]:
        """写入 Word 文档"""
        try:
            from docx import Document
        except ImportError:
            return {"success": False, "error": "需要安装 python-docx: pip install python-docx"}

        try:
            file_path = Path(self._get_safe_path(filename))
            doc = Document()
            for para in paragraphs:
                doc.add_paragraph(para)
            doc.save(file_path)

            logger.debug(f"WordFileTool: 写入 {filename}，{len(paragraphs)} 段落")
            return {
                "success": True,
                "filename": filename,
                "total_paragraphs": len(paragraphs)
            }
        except Exception as e:
            logger.error(f"WordFileTool: 写入失败 {filename}: {e}")
            return {"success": False, "error": f"写入Word失败: {str(e)}"}
