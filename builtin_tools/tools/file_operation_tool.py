"""
统一文件操作工具

对模型只暴露少量高层文件工具，内部兼容旧工具名，减少工具注入 token。
"""
from pathlib import Path
from typing import Any, Dict, List, Optional

from builtin_tools.base_tool import BaseBuiltinTool
from builtin_tools.tools.archive_tool import ArchiveTool
from builtin_tools.tools.csv_tool import CsvFileTool
from builtin_tools.tools.excel_tool import ExcelFileTool
from builtin_tools.tools.pdf_generator_tool import PdfGeneratorTool
from builtin_tools.tools.pdf_tool import PdfFileTool
from builtin_tools.tools.text_tool import TextFileTool
from builtin_tools.tools.word_tool import WordFileTool
from utils.logger import get_logger

logger = get_logger(__name__)


class FileOperationTool(BaseBuiltinTool):
    """统一文件读写、PDF 生成和压缩工具。"""

    COMPAT_FUNCTIONS = [
        "read_text_file",
        "write_text_file",
        "read_csv_file",
        "write_csv_file",
        "read_excel_file",
        "write_excel_file",
        "read_word_file",
        "write_word_file",
        "read_pdf_file",
        "generate_pdf_from_markdown",
        "generate_pdf_from_word",
        "generate_pdf_from_text",
        "compress_to_zip",
        "extract_from_zip",
        "compress_to_tar",
        "extract_from_tar",
    ]

    def __init__(self, workspace_dir: str, tool_config: Optional[Any] = None):
        super().__init__(workspace_dir, tool_config=tool_config)
        self.text_tool = TextFileTool(workspace_dir)
        self.csv_tool = CsvFileTool(workspace_dir)
        self.excel_tool = ExcelFileTool(workspace_dir)
        self.word_tool = WordFileTool(workspace_dir)
        self.pdf_tool = PdfFileTool(workspace_dir)
        self.pdf_generator_tool = PdfGeneratorTool(workspace_dir)
        self.archive_tool = ArchiveTool(workspace_dir)

    def get_compat_function_names(self) -> List[str]:
        return self.COMPAT_FUNCTIONS

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        return [
            {
                "function_name": "read_file",
                "display_name": "读取文件",
                "description": "读取工作空间中的文件。支持 txt/md/csv/xlsx/doc/docx/pdf，默认根据扩展名自动识别。文件不存在时先用 list_workspace_files 核对路径，不要重复用同一错误路径读取。",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "description": "文件名或相对路径"},
                        "format": {"type": "string", "description": "可选：text/csv/excel/word/pdf，留空自动识别"},
                        "encoding": {"type": "string", "description": "文本或 CSV 编码，默认 utf-8"},
                        "sheet_name": {"type": "string", "description": "读取 Excel 时的工作表名，可选"},
                    },
                    "required": ["filename"],
                },
            },
            {
                "function_name": "write_file",
                "display_name": "写入文件",
                "description": "写入工作空间文件。支持 txt/md/csv/xlsx/docx，也可将文本内容直接写成 PDF。",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "description": "输出文件名或相对路径"},
                        "format": {"type": "string", "description": "可选：text/csv/excel/word/pdf，留空自动识别"},
                        "content": {"type": "string", "description": "文本、Markdown、Word 段落文本或 PDF 文本内容"},
                        "append": {"type": "boolean", "description": "文本文件是否追加，默认 false"},
                        "headers": {"type": "array", "items": {"type": "string"}, "description": "CSV/Excel 表头，可选"},
                        "rows": {"type": "array", "description": "CSV/Excel 数据行，可为对象或数组"},
                        "data": {"type": "array", "description": "Excel 二维数组数据"},
                        "paragraphs": {"type": "array", "items": {"type": "string"}, "description": "Word 段落列表"},
                        "sheet_name": {"type": "string", "description": "Excel 工作表名，默认 Sheet1"},
                        "encoding": {"type": "string", "description": "文本或 CSV 编码，默认 utf-8"},
                        "title": {"type": "string", "description": "生成 PDF 时的标题，可选"},
                    },
                    "required": ["filename"],
                },
            },
            {
                "function_name": "generate_pdf",
                "display_name": "生成PDF",
                "description": "从 Markdown 文件、Word 文件或文本内容生成 PDF。",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "source_type": {"type": "string", "description": "markdown/word/text，留空可按 source_filename 自动识别"},
                        "source_filename": {"type": "string", "description": "源文件名，Markdown 或 Word 转 PDF 时使用"},
                        "content": {"type": "string", "description": "文本转 PDF 时的内容"},
                        "pdf_filename": {"type": "string", "description": "输出 PDF 文件名"},
                        "title": {"type": "string", "description": "文本转 PDF 时的标题，可选"},
                    },
                    "required": ["pdf_filename"],
                },
            },
            {
                "function_name": "compress_archive",
                "display_name": "压缩文件",
                "description": "将工作空间中的文件或目录压缩为 zip/tar/tar.gz/tar.bz2/tar.xz。",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "source_paths": {"type": "array", "items": {"type": "string"}, "description": "要压缩的文件或目录列表"},
                        "output_filename": {"type": "string", "description": "输出压缩包文件名"},
                        "format": {"type": "string", "description": "zip 或 tar，留空根据输出文件后缀自动识别"},
                        "compression": {"type": "string", "description": "tar 压缩格式：none/gz/bz2/xz，默认 gz"},
                    },
                    "required": ["source_paths", "output_filename"],
                },
            },
            {
                "function_name": "extract_archive",
                "display_name": "解压文件",
                "description": "解压工作空间中的 zip/tar/tar.gz/tar.bz2/tar.xz 文件。执行后必须以后端返回的 extracted_files/output_dir 作为真实路径，不要自行拼接双重目录。",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "archive_filename": {"type": "string", "description": "压缩包文件名"},
                        "output_dir": {"type": "string", "description": "解压目标目录，可选"},
                    },
                    "required": ["archive_filename"],
                },
            },
        ]

    def execute(self, function_name: str, arguments: Dict[str, Any]) -> Any:
        compat_result = self._execute_compat(function_name, arguments)
        if compat_result is not None:
            return compat_result
        if function_name == "read_file":
            return self.read_file(arguments["filename"], arguments.get("format"), arguments)
        if function_name == "write_file":
            return self.write_file(arguments["filename"], arguments.get("format"), arguments)
        if function_name == "generate_pdf":
            return self.generate_pdf(arguments)
        if function_name == "compress_archive":
            return self.compress_archive(arguments["source_paths"], arguments["output_filename"], arguments)
        if function_name == "extract_archive":
            return self.extract_archive(arguments["archive_filename"], arguments.get("output_dir"))
        raise NotImplementedError(f"FileOperationTool 不支持: {function_name}")

    def _execute_compat(self, function_name: str, arguments: Dict[str, Any]) -> Optional[Any]:
        self._prepare_compat_output(function_name, arguments)
        if function_name in {"read_text_file", "write_text_file"}:
            return self.text_tool.execute(function_name, arguments)
        if function_name in {"read_csv_file", "write_csv_file"}:
            return self.csv_tool.execute(function_name, arguments)
        if function_name in {"read_excel_file", "write_excel_file"}:
            return self.excel_tool.execute(function_name, arguments)
        if function_name in {"read_word_file", "write_word_file"}:
            return self.word_tool.execute(function_name, arguments)
        if function_name == "read_pdf_file":
            return self.pdf_tool.execute(function_name, arguments)
        if function_name in {"generate_pdf_from_markdown", "generate_pdf_from_word", "generate_pdf_from_text"}:
            return self.pdf_generator_tool.execute(function_name, arguments)
        if function_name in {"compress_to_zip", "extract_from_zip", "compress_to_tar", "extract_from_tar"}:
            return self.archive_tool.execute(function_name, arguments)
        return None

    def _prepare_compat_output(self, function_name: str, arguments: Dict[str, Any]) -> None:
        output_keys = {
            "write_text_file": "filename",
            "write_csv_file": "filename",
            "write_excel_file": "filename",
            "write_word_file": "filename",
            "generate_pdf_from_markdown": "pdf_filename",
            "generate_pdf_from_word": "pdf_filename",
            "generate_pdf_from_text": "pdf_filename",
            "compress_to_zip": "output_filename",
            "compress_to_tar": "output_filename",
        }
        output_key = output_keys.get(function_name)
        if output_key and arguments.get(output_key):
            self._ensure_output_parent(arguments[output_key])

    def _detect_format(self, filename: str, explicit_format: Optional[str] = None) -> str:
        if explicit_format:
            return explicit_format.lower()
        suffix = Path(filename).suffix.lower()
        if suffix in {".txt", ".md", ".markdown", ".json", ".log", ".py", ".js", ".ts", ".css", ".html", ".xml", ".yaml", ".yml"}:
            return "text"
        if suffix == ".csv":
            return "csv"
        if suffix in {".xlsx", ".xls"}:
            return "excel"
        if suffix in {".doc", ".docx"}:
            return "word"
        if suffix == ".pdf":
            return "pdf"
        return "text"

    def read_file(self, filename: str, file_format: Optional[str], arguments: Dict[str, Any]) -> Dict[str, Any]:
        fmt = self._detect_format(filename, file_format)
        if fmt in {"text", "txt", "markdown", "md"}:
            result = self.text_tool.read_text_file(filename)
        elif fmt == "csv":
            result = self.csv_tool.read_csv_file(filename, arguments.get("encoding", "utf-8"))
        elif fmt in {"excel", "xlsx", "xls"}:
            result = self.excel_tool.read_excel_file(filename, arguments.get("sheet_name"))
        elif fmt in {"word", "doc", "docx"}:
            result = self.word_tool.read_word_file(filename)
        elif fmt == "pdf":
            result = self.pdf_tool.read_pdf_file(filename)
        else:
            return {"success": False, "error": f"不支持的读取格式: {fmt}"}
        if isinstance(result, dict):
            result.setdefault("format", fmt)
        return result

    def write_file(self, filename: str, file_format: Optional[str], arguments: Dict[str, Any]) -> Dict[str, Any]:
        self._ensure_output_parent(filename)
        fmt = self._detect_format(filename, file_format)
        if fmt in {"text", "txt", "markdown", "md"}:
            return self.text_tool.write_text_file(filename, arguments.get("content", ""), arguments.get("append", False))
        if fmt == "csv":
            headers, rows = self._normalize_table(arguments)
            return self.csv_tool.write_csv_file(filename, headers, rows, arguments.get("encoding", "utf-8"))
        if fmt in {"excel", "xlsx", "xls"}:
            data = arguments.get("data")
            if data is None:
                headers, rows = self._normalize_table(arguments)
                data = [headers] + [self._row_to_list(row, headers) for row in rows]
            return self.excel_tool.write_excel_file(filename, data, arguments.get("sheet_name", "Sheet1"))
        if fmt in {"word", "docx"}:
            paragraphs = arguments.get("paragraphs")
            if paragraphs is None:
                paragraphs = str(arguments.get("content", "")).splitlines()
            return self.word_tool.write_word_file(filename, paragraphs)
        if fmt == "pdf":
            return self.pdf_generator_tool.generate_pdf_from_text(filename, arguments.get("content", ""), arguments.get("title"))
        return {"success": False, "error": f"不支持的写入格式: {fmt}"}

    def generate_pdf(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        pdf_filename = arguments["pdf_filename"]
        self._ensure_output_parent(pdf_filename)
        source_filename = arguments.get("source_filename")
        source_type = (arguments.get("source_type") or "").lower()
        if not source_type and source_filename:
            detected = self._detect_format(source_filename)
            source_type = "markdown" if source_filename.lower().endswith((".md", ".markdown")) else detected
        if source_type in {"markdown", "md"}:
            if not source_filename:
                return {"success": False, "error": "Markdown 转 PDF 需要 source_filename"}
            return self.pdf_generator_tool.generate_pdf_from_markdown(source_filename, pdf_filename)
        if source_type in {"word", "docx"}:
            if not source_filename:
                return {"success": False, "error": "Word 转 PDF 需要 source_filename"}
            return self.pdf_generator_tool.generate_pdf_from_word(source_filename, pdf_filename)
        if source_type in {"text", "txt", ""}:
            return self.pdf_generator_tool.generate_pdf_from_text(pdf_filename, arguments.get("content", ""), arguments.get("title"))
        return {"success": False, "error": f"不支持的 PDF 来源类型: {source_type}"}

    def compress_archive(self, source_paths: List[str], output_filename: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        self._ensure_output_parent(output_filename)
        archive_format = (arguments.get("format") or "").lower()
        lower_name = output_filename.lower()
        if not archive_format:
            archive_format = "zip" if lower_name.endswith(".zip") else "tar"
        if archive_format == "zip":
            return self.archive_tool.compress_to_zip(source_paths, output_filename)
        if archive_format == "tar":
            compression = arguments.get("compression")
            if not compression:
                compression = "xz" if lower_name.endswith(".xz") else "bz2" if lower_name.endswith(".bz2") else "gz" if lower_name.endswith(".gz") else "none"
            return self.archive_tool.compress_to_tar(source_paths, output_filename, compression)
        return {"success": False, "error": f"不支持的压缩格式: {archive_format}"}

    def extract_archive(self, archive_filename: str, output_dir: Optional[str] = None) -> Dict[str, Any]:
        lower_name = archive_filename.lower()
        if lower_name.endswith(".zip"):
            return self.archive_tool.extract_from_zip(archive_filename, output_dir)
        if lower_name.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
            return self.archive_tool.extract_from_tar(archive_filename, output_dir)
        return {"success": False, "error": f"无法识别压缩包格式: {archive_filename}"}

    def _normalize_table(self, arguments: Dict[str, Any]) -> Any:
        rows = arguments.get("rows") or arguments.get("data") or []
        headers = arguments.get("headers")
        if not headers and rows and isinstance(rows[0], dict):
            headers = list(rows[0].keys())
        if not headers and rows and isinstance(rows[0], (list, tuple)):
            headers = [f"col_{idx + 1}" for idx in range(len(rows[0]))]
        return headers or [], rows

    def _row_to_list(self, row: Any, headers: List[str]) -> List[Any]:
        if isinstance(row, dict):
            return [row.get(header) for header in headers]
        if isinstance(row, (list, tuple)):
            return list(row)
        return [row]

    def _ensure_output_parent(self, filename: str) -> None:
        Path(self._get_safe_path(filename)).parent.mkdir(parents=True, exist_ok=True)
