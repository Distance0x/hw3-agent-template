"""
工作空间管理器
Workspace Manager

为每个智能体会话创建文件系统组织结构：
workspaces/
  {agent_id}/
    {session_id}/
      conversation.md  - 会话对话历史
      memory/          - 记忆快照文件夹
      workspace/       - 工作文件夹（上传和生成的文件）
"""

import os
import json
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any, Optional


class WorkspaceManager:
    """智能体工作空间管理器"""

    BASE_DIR = os.environ.get("WORKSPACE_BASE_DIR", "/app/workspaces")

    def __init__(self, agent_id: str, session_id: str):
        """初始化工作空间管理器"""
        self.agent_id = agent_id
        self.session_id = session_id
        self.session_dir = Path(self.BASE_DIR) / agent_id / session_id
        self.conversation_file = self.session_dir / "conversation.md"
        self.memory_dir = self.session_dir / "memory"
        self.workspace_dir = self.session_dir / "workspace"

    def init_workspace(self):
        """初始化工作空间目录结构"""
        try:
            os.makedirs(self.memory_dir, exist_ok=True)
            os.makedirs(self.workspace_dir, exist_ok=True)
            if not self.conversation_file.exists():
                header = f"""# 会话 {self.session_id}

**智能体ID**: {self.agent_id}
**创建时间**: {datetime.utcnow().isoformat()}

---

"""
                self.conversation_file.write_text(header, encoding="utf-8")
            return True
        except Exception as e:
            print(f"初始化工作空间失败: {e}")
            return False

    def append_message(self, role: str, content: str, timestamp: str = None):
        """追加消息到对话历史"""
        try:
            ts = timestamp or datetime.utcnow().isoformat()
            role_label = "👤 用户" if role == "user" else "🤖 智能体"
            entry = f"""
## {role_label} [{ts}]

{content}

---

"""
            with open(self.conversation_file, "a", encoding="utf-8") as f:
                f.write(entry)
            return True
        except Exception as e:
            print(f"追加消息失败: {e}")
            return False

    def save_memory_snapshot(self, snapshot_name: str, content: str):
        """保存记忆快照"""
        try:
            file_path = self.memory_dir / f"{snapshot_name}.md"
            file_path.write_text(content, encoding="utf-8")
            return True
        except Exception as e:
            print(f"保存记忆快照失败: {e}")
            return False

    def list_memory_files(self) -> List[Dict[str, Any]]:
        """列出所有记忆文件"""
        files = []
        try:
            if self.memory_dir.exists():
                for f in sorted(self.memory_dir.iterdir()):
                    if f.is_file() and f.suffix == ".md":
                        stat = f.stat()
                        files.append({
                            "name": f.stem,
                            "filename": f.name,
                            "size": stat.st_size,
                            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat()
                        })
        except Exception as e:
            print(f"列出记忆文件失败: {e}")
        return files

    def save_workspace_file(self, filename: str, content: bytes) -> Optional[str]:
        """保存文件到工作空间"""
        try:
            file_path = self.workspace_dir / filename
            file_path.write_bytes(content)
            return str(file_path)
        except Exception as e:
            print(f"保存工作空间文件失败: {e}")
            return None

    def list_workspace_files(self) -> List[Dict[str, Any]]:
        """列出工作空间文件"""
        files = []
        try:
            if self.workspace_dir.exists():
                for f in sorted(self.workspace_dir.iterdir()):
                    if f.is_file():
                        stat = f.stat()
                        files.append({
                            "name": f.name,
                            "path": str(f.relative_to(self.session_dir)),
                            "size": stat.st_size,
                            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat()
                        })
        except Exception as e:
            print(f"列出工作空间文件失败: {e}")
        return files

    def get_conversation_history(self) -> str:
        """获取完整对话历史"""
        try:
            if self.conversation_file.exists():
                return self.conversation_file.read_text(encoding="utf-8")
            return "# 暂无对话历史\n"
        except Exception as e:
            print(f"读取对话历史失败: {e}")
            return f"# 读取失败\n\n错误: {e}\n"

    @classmethod
    def list_agent_sessions(cls, agent_id: str) -> List[Dict[str, Any]]:
        """列出智能体的所有会话"""
        sessions = []
        try:
            agent_dir = Path(cls.BASE_DIR) / agent_id
            if agent_dir.exists():
                for d in sorted(agent_dir.iterdir(), reverse=True):
                    if d.is_dir():
                        conv_file = d / "conversation.md"
                        stat = d.stat()
                        sessions.append({
                            "session_id": d.name,
                            "has_conversation": conv_file.exists(),
                            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat()
                        })
        except Exception as e:
            print(f"列出会话失败: {e}")
        return sessions
