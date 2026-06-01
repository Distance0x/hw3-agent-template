"""
内置工具集合

所有工具类的集中注册点。
"""
from builtin_tools.tools.text_tool import TextFileTool
from builtin_tools.tools.csv_tool import CsvFileTool
from builtin_tools.tools.excel_tool import ExcelFileTool
from builtin_tools.tools.pdf_tool import PdfFileTool
from builtin_tools.tools.pdf_generator_tool import PdfGeneratorTool
from builtin_tools.tools.word_tool import WordFileTool
from builtin_tools.tools.archive_tool import ArchiveTool
from builtin_tools.tools.file_operation_tool import FileOperationTool
from builtin_tools.tools.workspace_tool import WorkspaceTool
from builtin_tools.tools.search_tool import SearchTool

# 所有工具类列表（用于自动注册）
ALL_TOOL_CLASSES = [
    FileOperationTool,
    WorkspaceTool,
]

__all__ = [
    "TextFileTool",
    "CsvFileTool",
    "ExcelFileTool",
    "PdfFileTool",
    "PdfGeneratorTool",
    "WordFileTool",
    "ArchiveTool",
    "FileOperationTool",
    "WorkspaceTool",
    "SearchTool",
    "ALL_TOOL_CLASSES",
]
