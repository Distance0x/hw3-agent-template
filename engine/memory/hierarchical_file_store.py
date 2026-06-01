"""
File-backed hierarchical memory store.

The store keeps agent-level memory across sessions and session-level memory inside
the existing workspace session directory:

workspaces/{agent_id}/_agent_memory/
workspaces/{agent_id}/{session_id}/memory/
"""
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine.memory.utils import estimate_tokens
from models.config_agent import MemoryConfig
from models.config_session import Message


AGENT_MEMORY_FILES = {
    "profile.md": "# Agent Profile\n\n## Long-term Behavior\n\n- 暂无稳定行为记忆。\n",
    "preferences.md": "# Preferences\n\n## User Preferences\n\n- 暂无长期偏好。\n",
    "procedures.md": "# Procedures\n\n## Proven Workflows\n\n- 暂无稳定流程。\n",
    "facts.md": "# Facts\n\n## Stable Facts\n\n- 暂无长期事实。\n",
}

SESSION_MEMORY_FILES = {
    "working.md": "# Working Memory\n\n## Current Goal\n\n- 暂无当前目标。\n\n## Active Constraints\n\n- 暂无临时约束。\n\n## Latest Decisions\n\n- 暂无近期决策。\n\n## Next Actions\n\n- 等待下一步输入。\n",
    "session.md": "# Session Memory\n\n## Session Objective\n\n- 暂无会话目标。\n\n## Confirmed Requirements\n\n- 暂无已确认要求。\n\n## Important Decisions\n\n- 暂无重要决策。\n\n## Open Threads\n\n- 暂无待处理事项。\n",
    "session_compact.md": "# Session Compact\n\n暂无压缩摘要。\n",
}


class HierarchicalFileStore:
    """Read/write helper for hierarchical file memory."""

    def __init__(self, agent_id: str, session_id: str, base_dir: Optional[str] = None):
        self.agent_id = agent_id
        self.session_id = session_id
        self.base_dir = Path(base_dir or os.environ.get("WORKSPACE_BASE_DIR", "/app/workspaces"))
        self.agent_dir = self.base_dir / agent_id
        self.agent_memory_dir = self.agent_dir / "_agent_memory"
        self.session_memory_dir = self.agent_dir / session_id / "memory"
        self.agent_index_file = self.agent_memory_dir / "index.json"
        self.session_index_file = self.session_memory_dir / "index.json"
        self.compact_log_file = self.agent_memory_dir / "compact.log"

    def ensure(self) -> None:
        self.agent_memory_dir.mkdir(parents=True, exist_ok=True)
        self.session_memory_dir.mkdir(parents=True, exist_ok=True)
        for filename, content in AGENT_MEMORY_FILES.items():
            self._ensure_file(self.agent_memory_dir / filename, content)
        for filename, content in SESSION_MEMORY_FILES.items():
            self._ensure_file(self.session_memory_dir / filename, content)
        self._ensure_json(self.agent_index_file, self._default_agent_index())
        self._ensure_json(self.session_index_file, self._default_session_index())

    def build_context(self, config: MemoryConfig) -> str:
        self.ensure()
        parts: List[str] = []

        if config.hierarchical_enable_working_memory:
            working = self._read(self.session_memory_dir / "working.md")
            parts.append(self._format_block("Working Memory", working))

        if config.hierarchical_enable_session_memory:
            session_text = self._read(self.session_memory_dir / "session.md")
            compact_text = self._read(self.session_memory_dir / "session_compact.md")
            parts.append(self._format_block("Session Memory", session_text))
            if compact_text and "暂无压缩摘要" not in compact_text:
                parts.append(self._format_block("Session Compact", compact_text))

        if config.hierarchical_enable_agent_memory:
            agent_parts = []
            for filename in ("profile.md", "preferences.md", "procedures.md", "facts.md"):
                agent_parts.append(self._read(self.agent_memory_dir / filename))
            parts.append(self._format_block("Agent Memory", "\n\n".join(agent_parts)))

        budget = config.hierarchical_memory_budget_tokens
        selected: List[str] = []
        used = 0
        for part in parts:
            part_tokens = estimate_tokens(part)
            if used + part_tokens <= budget:
                selected.append(part)
                used += part_tokens
                continue
            remaining = max(0, budget - used)
            if remaining > 100:
                selected.append(part[: remaining * 2])
            break

        if not selected:
            return ""

        return (
            "以下是系统从分层文件记忆中检索到的上下文。"
            "这些内容用于保持连续性，但用户当前输入和系统提示始终优先。\n\n"
            + "\n\n".join(selected)
        )

    def update_after_turn(self, messages: List[Message], config: MemoryConfig) -> Dict[str, Any]:
        self.ensure()
        recent_user = self._latest_user_text(messages)
        recent_assistant = self._latest_assistant_text(messages)
        turn_count = self._count_user_turns(messages)

        events: Dict[str, Any] = {
            "working_compacted": False,
            "session_compacted": False,
            "agent_promoted": False,
        }

        if config.hierarchical_enable_working_memory:
            self._write(self.session_memory_dir / "working.md", self._build_working_memory(recent_user, recent_assistant, messages))
            if self._is_compact_turn(turn_count, config.hierarchical_working_compact_turns):
                events["working_compacted"] = True

        if config.hierarchical_enable_session_memory:
            self._write(self.session_memory_dir / "session.md", self._build_session_memory(messages))
            if self._is_compact_turn(turn_count, config.hierarchical_session_compact_turns):
                self._write(self.session_memory_dir / "session_compact.md", self._build_session_compact(messages))
                events["session_compacted"] = True

        if (
            config.hierarchical_enable_agent_memory
            and config.hierarchical_promotion_policy != "off"
            and self._should_promote(recent_user, config.hierarchical_promotion_policy)
        ):
            self._append_unique(self.agent_memory_dir / "preferences.md", "## User Preferences", f"- {recent_user}")
            events["agent_promoted"] = True

        self._update_indexes(turn_count, events)
        return events

    def compact_agent_if_needed(self, config: MemoryConfig) -> None:
        if not config.hierarchical_auto_compact or not config.hierarchical_enable_agent_memory:
            return

        index = self._read_json(self.agent_index_file, self._default_agent_index())
        session_compacts = int(index.get("session_compact_count", 0))
        last_agent_compact = int(index.get("last_agent_compact_at_session_compact", 0))
        if session_compacts - last_agent_compact < config.hierarchical_agent_compact_sessions:
            return

        for filename in ("preferences.md", "procedures.md", "facts.md"):
            self._dedupe_bullets(self.agent_memory_dir / filename)

        index["last_agent_compact_at_session_compact"] = session_compacts
        index["updated_at"] = datetime.utcnow().isoformat()
        self._write_json(self.agent_index_file, index)
        self._append_log(f"agent compact after {session_compacts} session compacts")

    def _build_working_memory(self, recent_user: str, recent_assistant: str, messages: List[Message]) -> str:
        tool_names = []
        for msg in messages[-12:]:
            if msg.role == "tool" and msg.name:
                tool_names.append(msg.name)
        tools = ", ".join(dict.fromkeys(tool_names)) or "无"
        return f"""# Working Memory

## Current Goal

- {recent_user or "等待用户输入。"}

## Active Constraints

- 遵循当前用户输入与智能体配置。

## Latest Decisions

- 最近回复摘要：{self._shorten(recent_assistant, 500) or "暂无。"}

## Recent Tool Activity

- {tools}

## Next Actions

- 继续围绕当前目标推进，并优先使用最近上下文。
"""

    def _build_session_memory(self, messages: List[Message]) -> str:
        first_user = self._first_user_text(messages)
        latest_user = self._latest_user_text(messages)
        latest_assistant = self._latest_assistant_text(messages)
        decisions = self._extract_decision_lines(messages)
        decision_text = "\n".join(f"- {item}" for item in decisions[-8:]) or "- 暂无重要决策。"
        return f"""# Session Memory

## Session Objective

- {first_user or latest_user or "暂无会话目标。"}

## Confirmed Requirements

{decision_text}

## Important Decisions

- 最近助手输出：{self._shorten(latest_assistant, 700) or "暂无。"}

## Open Threads

- 最近用户请求：{latest_user or "暂无。"}
"""

    def _build_session_compact(self, messages: List[Message]) -> str:
        turns = self._turn_summaries(messages)
        compact_lines = "\n".join(f"- {line}" for line in turns[-20:]) or "- 暂无可压缩内容。"
        return f"""# Session Compact

## Compact Summary

{compact_lines}

## Updated At

- {datetime.utcnow().isoformat()}
"""

    def _extract_decision_lines(self, messages: List[Message]) -> List[str]:
        keywords = ("需要", "必须", "不要", "同步", "保留", "开启", "关闭", "优化", "修复", "配置")
        lines: List[str] = []
        for msg in messages:
            if msg.role != "user":
                continue
            text = self._message_text(msg)
            if any(keyword in text for keyword in keywords):
                lines.append(self._shorten(text, 220))
        return lines

    def _turn_summaries(self, messages: List[Message]) -> List[str]:
        summaries: List[str] = []
        current_user = ""
        last_assistant = ""
        for msg in messages:
            if msg.role == "user":
                if current_user:
                    summaries.append(f"用户：{self._shorten(current_user, 180)}；助手：{self._shorten(last_assistant, 220)}")
                current_user = self._message_text(msg)
                last_assistant = ""
            elif msg.role == "assistant":
                last_assistant = self._message_text(msg)
        if current_user:
            summaries.append(f"用户：{self._shorten(current_user, 180)}；助手：{self._shorten(last_assistant, 220)}")
        return summaries

    def _should_promote(self, text: str, policy: str) -> bool:
        if not text:
            return False
        conservative_keywords = ("以后", "记住", "不要", "必须", "一定", "偏好", "同步")
        standard_keywords = conservative_keywords + ("希望", "需要", "保持", "默认")
        keywords = conservative_keywords if policy == "conservative" else standard_keywords
        return any(keyword in text for keyword in keywords)

    def _is_compact_turn(self, turn_count: int, interval: int) -> bool:
        if turn_count <= 0 or interval <= 0:
            return False
        return turn_count >= interval and turn_count % interval == 0

    def _update_indexes(self, turn_count: int, events: Dict[str, Any]) -> None:
        session_index = self._read_json(self.session_index_file, self._default_session_index())
        session_index.update({
            "turn_count": turn_count,
            "updated_at": datetime.utcnow().isoformat(),
            "last_events": events,
        })
        self._write_json(self.session_index_file, session_index)

        agent_index = self._read_json(self.agent_index_file, self._default_agent_index())
        if events.get("session_compacted"):
            agent_index["session_compact_count"] = int(agent_index.get("session_compact_count", 0)) + 1
        if events.get("agent_promoted"):
            agent_index["promotion_count"] = int(agent_index.get("promotion_count", 0)) + 1
        agent_index["updated_at"] = datetime.utcnow().isoformat()
        self._write_json(self.agent_index_file, agent_index)

    def _format_block(self, title: str, content: str) -> str:
        return f"## {title}\n\n{content.strip()}"

    def _message_text(self, msg: Message) -> str:
        content = msg.content
        if isinstance(content, list):
            return " ".join(
                item.get("text", "")
                for item in content
                if isinstance(item, dict) and item.get("type") == "text"
            ).strip()
        return str(content or "").strip()

    def _latest_user_text(self, messages: List[Message]) -> str:
        for msg in reversed(messages):
            if msg.role == "user":
                return self._message_text(msg)
        return ""

    def _first_user_text(self, messages: List[Message]) -> str:
        for msg in messages:
            if msg.role == "user":
                return self._message_text(msg)
        return ""

    def _latest_assistant_text(self, messages: List[Message]) -> str:
        for msg in reversed(messages):
            if msg.role == "assistant":
                return self._message_text(msg)
        return ""

    def _count_user_turns(self, messages: List[Message]) -> int:
        return sum(1 for msg in messages if msg.role == "user")

    def _shorten(self, text: str, limit: int) -> str:
        text = " ".join(str(text or "").split())
        if len(text) <= limit:
            return text
        return text[:limit].rstrip() + "..."

    def _append_unique(self, file_path: Path, section: str, bullet: str) -> None:
        content = self._read(file_path)
        if bullet in content:
            return
        self._write(file_path, content.rstrip() + f"\n{bullet}\n")

    def _dedupe_bullets(self, file_path: Path) -> None:
        content = self._read(file_path)
        seen = set()
        result = []
        for line in content.splitlines():
            normalized = line.strip()
            if normalized.startswith("- "):
                if normalized in seen:
                    continue
                seen.add(normalized)
            result.append(line)
        self._write(file_path, "\n".join(result).rstrip() + "\n")

    def _ensure_file(self, file_path: Path, content: str) -> None:
        if not file_path.exists():
            self._write(file_path, content)

    def _ensure_json(self, file_path: Path, data: Dict[str, Any]) -> None:
        if not file_path.exists():
            self._write_json(file_path, data)

    def _read(self, file_path: Path) -> str:
        try:
            return file_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""

    def _write(self, file_path: Path, content: str) -> None:
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")

    def _read_json(self, file_path: Path, default: Dict[str, Any]) -> Dict[str, Any]:
        try:
            return json.loads(file_path.read_text(encoding="utf-8"))
        except Exception:
            return default.copy()

    def _write_json(self, file_path: Path, data: Dict[str, Any]) -> None:
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _append_log(self, text: str) -> None:
        self.compact_log_file.parent.mkdir(parents=True, exist_ok=True)
        with self.compact_log_file.open("a", encoding="utf-8") as f:
            f.write(f"[{datetime.utcnow().isoformat()}] {text}\n")

    def _default_agent_index(self) -> Dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "created_at": datetime.utcnow().isoformat(),
            "updated_at": datetime.utcnow().isoformat(),
            "session_compact_count": 0,
            "promotion_count": 0,
            "last_agent_compact_at_session_compact": 0,
        }

    def _default_session_index(self) -> Dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "session_id": self.session_id,
            "created_at": datetime.utcnow().isoformat(),
            "updated_at": datetime.utcnow().isoformat(),
            "turn_count": 0,
            "last_events": {},
        }
