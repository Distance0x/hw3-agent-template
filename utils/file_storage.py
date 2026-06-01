"""
文件存储管理器
File Storage Manager

负责 API 层的文件上传、下载和管理。
每个智能体会话拥有独立的文件存储空间。

注意：engine/workspace_manager.py 负责 Agent 执行会话的目录结构管理；
      本模块负责 API 层的文件 I/O（上传/下载/列表/删除）。
"""
import os
import shutil
import uuid
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime
import aiofiles
import mimetypes


class FileStorageManager:
    """
    API 层文件存储管理器

    管理智能体会话中的用户文件（上传、下载、列表、删除）。
    文件保存在 {BASE_DIR}/{agent_id}/{session_id}/workspace/ 目录下，
    与 engine/workspace_manager.py 使用相同的目录结构。
    """

    def __init__(self, base_workspace_dir: str = None):
        if base_workspace_dir is None:
            base_workspace_dir = os.environ.get("WORKSPACE_BASE_DIR", "/app/workspaces")
        self.base_dir = Path(base_workspace_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def get_agent_workspace(self, agent_id: str, session_id: str) -> Path:
        """获取智能体会话的 workspace 目录路径"""
        workspace_path = self.base_dir / agent_id / session_id / "workspace"
        workspace_path.mkdir(parents=True, exist_ok=True)
        return workspace_path

    def _is_internal_workspace_path(self, relative_path: Path) -> bool:
        """过滤运行时内部索引文件，避免前端把它们当用户文件下载。"""
        return any(part.startswith(".") for part in relative_path.parts)

    def _normalize_relative_path(self, agent_id: str, session_id: str, relative_path: str) -> str:
        """
        兼容前端/模型传入的几类路径：
        - file.txt
        - subdir/file.txt
        - workspace/subdir/file.txt
        - {agent_id}/{session_id}/subdir/file.txt
        """
        parts = Path(str(relative_path).replace("\\", "/")).parts
        if len(parts) >= 2 and parts[0] == agent_id and parts[1] == session_id:
            parts = parts[2:]
        if parts and parts[0] == "workspace":
            parts = parts[1:]
        return str(Path(*parts)).replace("\\", "/") if parts else ""

    async def save_file(
        self,
        agent_id: str,
        session_id: str,
        file_content: bytes,
        filename: str
    ) -> Dict[str, Any]:
        """
        保存文件到会话 workspace

        生成唯一文件名格式：原名-{8位ID}.扩展名（如 report-646b2cc2.txt）

        Returns:
            文件信息字典（file_id, filename, unique_filename, file_path 等）
        """
        workspace_path = self.get_agent_workspace(agent_id, session_id)

        file_id = str(uuid.uuid4())
        stem = Path(filename).stem
        suffix = Path(filename).suffix
        unique_filename = f"{stem}-{file_id[:8]}{suffix}"
        file_path = workspace_path / unique_filename

        async with aiofiles.open(file_path, 'wb') as f:
            await f.write(file_content)

        mime_type, _ = mimetypes.guess_type(filename)

        return {
            "file_id": file_id,
            "filename": filename,
            "unique_filename": unique_filename,
            "file_path": str(file_path),
            "relative_path": f"{agent_id}/{session_id}/{unique_filename}",
            "file_size": file_path.stat().st_size,
            "mime_type": mime_type or "application/octet-stream",
            "uploaded_at": datetime.utcnow().isoformat(),
        }

    def _get_safe_file_path(self, workspace_path: Path, relative_path: str) -> Path:
        """
        安全地获取文件路径，防止路径遍历攻击

        Args:
            workspace_path: workspace 根目录
            relative_path: 相对路径（可能包含子目录，如 test_data/file.txt）

        Returns:
            安全的绝对路径

        Raises:
            ValueError: 如果路径不安全（尝试访问 workspace 外部）
        """
        # 清理路径，移除 .. 等危险元素
        clean_path = Path(relative_path.replace("\\", "/"))
        full_path = (workspace_path / clean_path).resolve()

        # 确保路径在 workspace 内
        try:
            full_path.relative_to(workspace_path.resolve())
        except ValueError:
            raise ValueError(f"Invalid path: {relative_path}")

        return full_path

    def _resolve_existing_file_path(self, agent_id: str, session_id: str, unique_filename: str) -> Optional[Path]:
        """按真实相对路径、归一化长路径、文件名兜底三步解析文件。"""
        workspace_path = self.get_agent_workspace(agent_id, session_id)
        normalized = self._normalize_relative_path(agent_id, session_id, unique_filename)
        candidates = [unique_filename, normalized]

        for candidate in candidates:
            try:
                file_path = self._get_safe_file_path(workspace_path, candidate)
            except ValueError:
                continue
            if file_path.exists() and file_path.is_file():
                return file_path

        basename = Path(normalized or unique_filename).name
        if basename:
            matches = [
                p for p in workspace_path.rglob(basename)
                if p.is_file() and not self._is_internal_workspace_path(p.relative_to(workspace_path))
            ]
            if len(matches) == 1:
                return matches[0]
        return None

    async def read_file(self, agent_id: str, session_id: str, unique_filename: str) -> bytes:
        """读取文件内容（支持子目录路径）"""
        file_path = self._resolve_existing_file_path(agent_id, session_id, unique_filename)

        if not file_path:
            raise FileNotFoundError(f"File {unique_filename} not found")
        async with aiofiles.open(file_path, 'rb') as f:
            return await f.read()

    def list_files(self, agent_id: str, session_id: str) -> List[Dict[str, Any]]:
        """
        列出会话 workspace 中的所有文件（递归，包含子目录）

        返回的 relative_path 是相对于 workspace 的路径，用于下载和删除操作。
        例如：test_data/image.jpg 或 report-a1b2c3d4.txt
        """
        workspace_path = self.get_agent_workspace(agent_id, session_id)
        files = []

        # 递归遍历所有文件
        for file_path in workspace_path.rglob("*"):
            if not file_path.is_file():
                continue

            relative_path = file_path.relative_to(workspace_path)
            if self._is_internal_workspace_path(relative_path):
                continue

            stat = file_path.stat()
            mime_type, _ = mimetypes.guess_type(file_path.name)

            # 计算相对于 workspace 的路径
            relative_path_str = str(relative_path).replace("\\", "/")

            # 从 "原名-shortid.ext" 格式恢复原始文件名（仅对根目录上传的文件）
            name_parts = file_path.stem.rsplit('-', 1)
            display_name = (name_parts[0] + file_path.suffix
                            if len(name_parts) == 2 and len(name_parts[1]) == 8
                            else file_path.name)

            # 如果在子目录中，显示名包含目录路径
            if relative_path.parent != Path("."):
                display_name = str(relative_path.parent / display_name).replace("\\", "/")

            files.append({
                "filename": display_name,               # 用于显示的文件名（带路径）
                "unique_filename": relative_path_str,   # 用于下载/删除的相对路径
                "file_path": str(file_path),
                "file_size": stat.st_size,
                "mime_type": mime_type or "application/octet-stream",
                "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                "is_in_subfolder": relative_path.parent != Path("."),  # 是否在子目录中
            })

        # 按修改时间倒序排列
        files.sort(key=lambda x: x["modified_at"], reverse=True)
        return files

    def delete_file(self, agent_id: str, session_id: str, unique_filename: str) -> bool:
        """删除文件，返回是否成功（支持子目录路径）"""
        file_path = self._resolve_existing_file_path(agent_id, session_id, unique_filename)

        if file_path and file_path.exists() and file_path.is_file():
            file_path.unlink()
            return True
        return False

    def cleanup_session(self, agent_id: str, session_id: str) -> bool:
        """清理会话的所有文件"""
        workspace_path = self.get_agent_workspace(agent_id, session_id)
        if workspace_path.exists():
            shutil.rmtree(workspace_path)
            return True
        return False

    def get_file_info(self, agent_id: str, session_id: str, unique_filename: str) -> Optional[Dict[str, Any]]:
        """获取文件详细信息（支持子目录路径）"""
        workspace_path = self.get_agent_workspace(agent_id, session_id)
        file_path = self._resolve_existing_file_path(agent_id, session_id, unique_filename)

        if not file_path or not file_path.exists() or not file_path.is_file():
            return None

        stat = file_path.stat()
        mime_type, _ = mimetypes.guess_type(file_path.name)
        relative_path = str(file_path.relative_to(workspace_path)).replace("\\", "/")
        return {
            "filename": file_path.name,
            "relative_path": relative_path,
            "file_path": str(file_path),
            "file_size": stat.st_size,
            "mime_type": mime_type or "application/octet-stream",
            "created_at": datetime.fromtimestamp(stat.st_ctime).isoformat(),
            "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
        }


# 全局实例
file_storage = FileStorageManager()
