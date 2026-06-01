"""
CSV 文件工具

支持 CSV 格式文件的读写操作。

功能：
- read_csv_file: 读取CSV为结构化数据
- write_csv_file: 写入结构化数据为CSV
"""
import csv
from typing import List, Dict, Any
from pathlib import Path
from builtin_tools.base_tool import BaseBuiltinTool
from utils.logger import get_logger

logger = get_logger(__name__)


class CsvFileTool(BaseBuiltinTool):
    """CSV 文件工具"""

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        return [
            {
                "function_name": "read_csv_file",
                "display_name": "读取CSV文件",
                "description": "读取工作空间中的CSV文件，返回结构化数据",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "description": "CSV文件名"},
                        "encoding": {"type": "string", "description": "文件编码，默认utf-8"}
                    },
                    "required": ["filename"]
                }
            },
            {
                "function_name": "write_csv_file",
                "display_name": "写入CSV文件",
                "description": "将结构化数据写入工作空间中的CSV文件",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "description": "CSV文件名"},
                        "headers": {"type": "array", "items": {"type": "string"}, "description": "列标题"},
                        "rows": {"type": "array", "description": "数据行列表"},
                        "encoding": {"type": "string", "description": "文件编码，默认utf-8"}
                    },
                    "required": ["filename", "headers", "rows"]
                }
            }
        ]

    def execute(self, function_name: str, arguments: Dict[str, Any]) -> Any:
        if function_name == "read_csv_file":
            return self.read_csv_file(arguments["filename"], arguments.get("encoding", "utf-8"))
        elif function_name == "write_csv_file":
            return self.write_csv_file(
                arguments["filename"],
                arguments["headers"],
                arguments["rows"],
                arguments.get("encoding", "utf-8")
            )
        raise NotImplementedError(f"CsvFileTool 不支持: {function_name}")

    def read_csv_file(self, filename: str, encoding: str = "utf-8") -> Dict[str, Any]:
        """读取 CSV 文件"""
        try:
            file_path = Path(self._get_safe_path(filename))
            if not file_path.exists():
                return {"success": False, "error": f"文件不存在: {filename}"}

            rows = []
            with open(file_path, 'r', encoding=encoding, newline='') as f:
                reader = csv.DictReader(f)
                headers = reader.fieldnames
                for row in reader:
                    rows.append(dict(row))

            logger.debug(f"CsvFileTool: 读取 {filename}，{len(rows)} 行，{len(headers) if headers else 0} 列")
            return {
                "success": True,
                "filename": filename,
                "headers": list(headers) if headers else [],
                "rows": rows,
                "total_rows": len(rows)
            }
        except Exception as e:
            logger.error(f"CsvFileTool: 读取失败 {filename}: {e}")
            return {"success": False, "error": f"读取CSV失败: {str(e)}"}

    def write_csv_file(self, filename: str, headers: List[str], rows: List, encoding: str = "utf-8") -> Dict[str, Any]:
        """写入 CSV 文件"""
        try:
            file_path = Path(self._get_safe_path(filename))
            with open(file_path, 'w', encoding=encoding, newline='') as f:
                writer = csv.DictWriter(f, fieldnames=headers)
                writer.writeheader()
                for row in rows:
                    if isinstance(row, dict):
                        writer.writerow(row)
                    elif isinstance(row, (list, tuple)):
                        writer.writerow(dict(zip(headers, row)))

            logger.debug(f"CsvFileTool: 写入 {filename}，{len(rows)} 行")
            return {
                "success": True,
                "filename": filename,
                "total_rows": len(rows),
                "headers": headers
            }
        except Exception as e:
            logger.error(f"CsvFileTool: 写入失败 {filename}: {e}")
            return {"success": False, "error": f"写入CSV失败: {str(e)}"}
