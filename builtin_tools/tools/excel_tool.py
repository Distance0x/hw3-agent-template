"""
Excel 文件工具

支持 Excel (.xlsx) 格式文件的读写操作。
依赖: openpyxl

功能：
- read_excel_file: 读取Excel工作表
- write_excel_file: 写入数据到Excel
"""
from typing import List, Dict, Any, Optional
from pathlib import Path
from builtin_tools.base_tool import BaseBuiltinTool
from utils.logger import get_logger

logger = get_logger(__name__)


class ExcelFileTool(BaseBuiltinTool):
    """Excel 文件工具（需要 openpyxl）"""

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        return [
            {
                "function_name": "read_excel_file",
                "display_name": "读取Excel文件",
                "description": "读取工作空间中的Excel文件数据",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "description": "Excel文件名（.xlsx）"},
                        "sheet_name": {"type": "string", "description": "工作表名称，默认第一个"}
                    },
                    "required": ["filename"]
                }
            },
            {
                "function_name": "write_excel_file",
                "display_name": "写入Excel文件",
                "description": "将数据写入工作空间中的Excel文件",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "description": "Excel文件名（.xlsx）"},
                        "data": {"type": "array", "description": "数据行列表（二维数组）"},
                        "sheet_name": {"type": "string", "description": "工作表名称，默认Sheet1"}
                    },
                    "required": ["filename", "data"]
                }
            }
        ]

    def execute(self, function_name: str, arguments: Dict[str, Any]) -> Any:
        if function_name == "read_excel_file":
            return self.read_excel_file(arguments["filename"], arguments.get("sheet_name"))
        elif function_name == "write_excel_file":
            return self.write_excel_file(
                arguments["filename"],
                arguments["data"],
                arguments.get("sheet_name", "Sheet1")
            )
        raise NotImplementedError(f"ExcelFileTool 不支持: {function_name}")

    def read_excel_file(self, filename: str, sheet_name: Optional[str] = None) -> Dict[str, Any]:
        """读取 Excel 文件"""
        try:
            import openpyxl
        except ImportError:
            return {"success": False, "error": "需要安装 openpyxl: pip install openpyxl"}

        try:
            file_path = Path(self._get_safe_path(filename))
            if not file_path.exists():
                return {"success": False, "error": f"文件不存在: {filename}"}

            wb = openpyxl.load_workbook(file_path, read_only=True)
            ws = wb[sheet_name] if sheet_name else wb.active

            data = []
            for row in ws.iter_rows(values_only=True):
                data.append(list(row))

            logger.debug(f"ExcelFileTool: 读取 {filename}，工作表={ws.title}，{len(data)} 行")
            return {
                "success": True,
                "filename": filename,
                "sheet_name": ws.title,
                "data": data,
                "total_rows": len(data),
                "total_cols": len(data[0]) if data else 0
            }
        except Exception as e:
            logger.error(f"ExcelFileTool: 读取失败 {filename}: {e}")
            return {"success": False, "error": f"读取Excel失败: {str(e)}"}

    def write_excel_file(self, filename: str, data: List, sheet_name: str = "Sheet1") -> Dict[str, Any]:
        """写入 Excel 文件"""
        try:
            import openpyxl
        except ImportError:
            return {"success": False, "error": "需要安装 openpyxl: pip install openpyxl"}

        try:
            file_path = Path(self._get_safe_path(filename))
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = sheet_name

            for row in data:
                ws.append(row if isinstance(row, (list, tuple)) else list(row))

            wb.save(file_path)
            logger.debug(f"ExcelFileTool: 写入 {filename}，{len(data)} 行")
            return {
                "success": True,
                "filename": filename,
                "sheet_name": sheet_name,
                "total_rows": len(data)
            }
        except Exception as e:
            logger.error(f"ExcelFileTool: 写入失败 {filename}: {e}")
            return {"success": False, "error": f"写入Excel失败: {str(e)}"}
