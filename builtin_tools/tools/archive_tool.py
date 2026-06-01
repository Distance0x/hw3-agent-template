"""
压缩文件工具

支持 ZIP 和 TAR 格式的压缩与解压操作。

功能：
- compress_to_zip: 将文件/目录压缩为ZIP
- extract_from_zip: 解压ZIP文件
- compress_to_tar: 将文件/目录压缩为TAR（支持gzip/bz2/xz）
- extract_from_tar: 解压TAR文件
"""
import zipfile
import tarfile
import os
from typing import List, Dict, Any, Optional
from pathlib import Path
from builtin_tools.base_tool import BaseBuiltinTool
from utils.logger import get_logger

logger = get_logger(__name__)


class ArchiveTool(BaseBuiltinTool):
    """压缩文件工具（ZIP/TAR）"""

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        return [
            {
                "function_name": "compress_to_zip",
                "display_name": "压缩为ZIP",
                "description": "将工作空间中的文件或目录压缩为ZIP文件",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "source_paths": {"type": "array", "items": {"type": "string"}, "description": "要压缩的文件/目录列表"},
                        "output_filename": {"type": "string", "description": "输出ZIP文件名"}
                    },
                    "required": ["source_paths", "output_filename"]
                }
            },
            {
                "function_name": "extract_from_zip",
                "display_name": "解压ZIP文件",
                "description": "解压工作空间中的ZIP文件",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "zip_filename": {"type": "string", "description": "ZIP文件名"},
                        "output_dir": {"type": "string", "description": "解压目标目录（可选，默认工作空间根目录）"}
                    },
                    "required": ["zip_filename"]
                }
            },
            {
                "function_name": "compress_to_tar",
                "display_name": "压缩为TAR",
                "description": "将工作空间中的文件或目录压缩为TAR文件（支持gz/bz2/xz压缩）",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "source_paths": {"type": "array", "items": {"type": "string"}, "description": "要压缩的文件/目录列表"},
                        "output_filename": {"type": "string", "description": "输出TAR文件名"},
                        "compression": {"type": "string", "description": "压缩格式：none/gz/bz2/xz，默认gz"}
                    },
                    "required": ["source_paths", "output_filename"]
                }
            },
            {
                "function_name": "extract_from_tar",
                "display_name": "解压TAR文件",
                "description": "解压工作空间中的TAR文件",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "tar_filename": {"type": "string", "description": "TAR文件名"},
                        "output_dir": {"type": "string", "description": "解压目标目录（可选）"}
                    },
                    "required": ["tar_filename"]
                }
            }
        ]

    def execute(self, function_name: str, arguments: Dict[str, Any]) -> Any:
        if function_name == "compress_to_zip":
            return self.compress_to_zip(arguments["source_paths"], arguments["output_filename"])
        elif function_name == "extract_from_zip":
            return self.extract_from_zip(arguments["zip_filename"], arguments.get("output_dir"))
        elif function_name == "compress_to_tar":
            return self.compress_to_tar(arguments["source_paths"], arguments["output_filename"], arguments.get("compression", "gz"))
        elif function_name == "extract_from_tar":
            return self.extract_from_tar(arguments["tar_filename"], arguments.get("output_dir"))
        raise NotImplementedError(f"ArchiveTool 不支持: {function_name}")

    def compress_to_zip(self, source_paths: List[str], output_filename: str) -> Dict[str, Any]:
        """压缩文件到ZIP"""
        try:
            zip_path = self._get_safe_path(output_filename)
            files_count = 0

            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
                for source_path in source_paths:
                    full_path = self._get_safe_path(source_path)
                    if not os.path.exists(full_path):
                        raise FileNotFoundError(f"路径不存在: {source_path}")

                    if os.path.isfile(full_path):
                        zipf.write(full_path, os.path.basename(full_path))
                        files_count += 1
                    elif os.path.isdir(full_path):
                        for root, _, files in os.walk(full_path):
                            for file in files:
                                file_full = os.path.join(root, file)
                                arcname = os.path.relpath(file_full, self.workspace_dir)
                                zipf.write(file_full, arcname)
                                files_count += 1

            size = os.path.getsize(zip_path)
            logger.info(f"ArchiveTool: ZIP压缩完成 {output_filename}，{files_count} 个文件，{size} 字节")
            return {"success": True, "zip_file": output_filename, "compressed_size": size, "files_count": files_count}
        except Exception as e:
            logger.error(f"ArchiveTool: ZIP压缩失败: {e}")
            return {"success": False, "error": f"压缩失败: {str(e)}"}

    def extract_from_zip(self, zip_filename: str, output_dir: Optional[str] = None) -> Dict[str, Any]:
        """
        解压ZIP文件

        如果 zip 内只有一个根目录且与 output_dir 同名，会自动去掉这一层，
        避免出现 test_data/test_data/... 这种会误导智能体的双重目录。
        """
        try:
            zip_path = self._get_safe_path(zip_filename)
            if not os.path.exists(zip_path):
                return {"success": False, "error": f"ZIP文件不存在: {zip_filename}"}

            extract_to = self.workspace_dir if output_dir is None else self._get_safe_path(output_dir)
            os.makedirs(extract_to, exist_ok=True)

            with zipfile.ZipFile(zip_path, 'r') as zipf:
                names = zipf.namelist()

                root_dirs = set()
                for name in names:
                    parts = name.split("/")
                    if len(parts) > 1 and parts[0]:
                        root_dirs.add(parts[0])

                strip_prefix = None
                if len(root_dirs) == 1 and output_dir:
                    single_root = next(iter(root_dirs))
                    output_dir_name = Path(output_dir).name
                    if single_root == output_dir_name:
                        strip_prefix = single_root + "/"
                        logger.info(f"ArchiveTool: 检测到单根目录 '{single_root}' 与目标目录同名，自动去除前缀避免嵌套")

                extracted_files = []
                for name in names:
                    if name.endswith("/"):
                        continue

                    target_name = name[len(strip_prefix):] if strip_prefix and name.startswith(strip_prefix) else name
                    if not target_name:
                        continue

                    target_path = os.path.join(extract_to, target_name)
                    target_dir = os.path.dirname(target_path)
                    if target_dir:
                        os.makedirs(target_dir, exist_ok=True)

                    with zipf.open(name) as src, open(target_path, "wb") as dst:
                        dst.write(src.read())
                    extracted_files.append(target_name)

            logger.info(f"ArchiveTool: ZIP解压完成 {zip_filename}，{len(extracted_files)} 个文件")
            return {
                "success": True,
                "zip_file": zip_filename,
                "extracted_files": extracted_files,
                "files_count": len(extracted_files),
                "output_dir": output_dir or "workspace root",
                "stripped_prefix": strip_prefix
            }
        except Exception as e:
            logger.error(f"ArchiveTool: ZIP解压失败: {e}")
            return {"success": False, "error": f"解压失败: {str(e)}"}

    def compress_to_tar(self, source_paths: List[str], output_filename: str, compression: str = "gz") -> Dict[str, Any]:
        """压缩文件到TAR"""
        try:
            mode_map = {"none": "w", "gz": "w:gz", "bz2": "w:bz2", "xz": "w:xz"}
            mode = mode_map.get(compression, "w:gz")
            tar_path = self._get_safe_path(output_filename)
            files_count = 0

            with tarfile.open(tar_path, mode) as tar:
                for source_path in source_paths:
                    full_path = self._get_safe_path(source_path)
                    if not os.path.exists(full_path):
                        raise FileNotFoundError(f"路径不存在: {source_path}")
                    tar.add(full_path, arcname=os.path.basename(full_path))
                    files_count += 1 if os.path.isfile(full_path) else sum(1 for _ in Path(full_path).rglob('*') if _.is_file())

            size = os.path.getsize(tar_path)
            logger.info(f"ArchiveTool: TAR压缩完成 {output_filename}（{compression}），{files_count} 个文件")
            return {"success": True, "tar_file": output_filename, "compression": compression, "compressed_size": size, "files_count": files_count}
        except Exception as e:
            logger.error(f"ArchiveTool: TAR压缩失败: {e}")
            return {"success": False, "error": f"TAR压缩失败: {str(e)}"}

    def extract_from_tar(self, tar_filename: str, output_dir: Optional[str] = None) -> Dict[str, Any]:
        """解压TAR文件"""
        try:
            tar_path = self._get_safe_path(tar_filename)
            if not os.path.exists(tar_path):
                return {"success": False, "error": f"TAR文件不存在: {tar_filename}"}

            extract_to = self.workspace_dir if output_dir is None else self._get_safe_path(output_dir)
            os.makedirs(extract_to, exist_ok=True)

            with tarfile.open(tar_path, 'r:*') as tar:
                names = tar.getnames()
                tar.extractall(extract_to)

            logger.info(f"ArchiveTool: TAR解压完成 {tar_filename}，{len(names)} 个文件")
            return {"success": True, "tar_file": tar_filename, "extracted_files": names, "files_count": len(names)}
        except Exception as e:
            logger.error(f"ArchiveTool: TAR解压失败: {e}")
            return {"success": False, "error": f"TAR解压失败: {str(e)}"}
