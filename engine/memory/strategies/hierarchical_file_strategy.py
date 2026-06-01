"""
Hierarchical file memory strategy.

This strategy keeps a small recent message window in Mongo for compatibility and
writes durable memory files under the existing workspace tree:

- agent level: workspaces/{agent_id}/_agent_memory
- session level: workspaces/{agent_id}/{session_id}/memory
"""
from typing import Any, Dict, List, Optional

from engine.memory.base_memory import BaseMemoryStrategy
from engine.memory.hierarchical_file_store import HierarchicalFileStore
from engine.memory.utils import get_last_n_turns
from models.config_agent import MemoryConfig
from models.config_session import Message
from utils.logger import get_logger


logger = get_logger(__name__)


class HierarchicalFileStrategy(BaseMemoryStrategy):
    """File-backed agent/session/working memory."""

    def __init__(self):
        self.runtime_context: Dict[str, Any] = {}
        self._store: Optional[HierarchicalFileStore] = None
        self._memory_context: str = ""
        self._last_loaded_key: Optional[str] = None

    def should_save(self) -> bool:
        return True

    def should_load_session_memory(self) -> bool:
        return True

    def set_runtime_context(self, context: Dict[str, Any]) -> None:
        self.runtime_context = context or {}
        self._store = None
        self._memory_context = ""
        self._last_loaded_key = None

    def after_add(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        # Keep the active in-memory conversation intact during execution. The final
        # Mongo payload is trimmed in finalize_async after file memory is updated.
        return messages

    def get_context(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        context_messages: List[Message] = []
        memory_context = self._load_memory_context(config)
        if memory_context:
            context_messages.append(Message(
                role="system",
                content=f"[分层文件记忆]\n{memory_context}",
                metadata={"type": "hierarchical_file_memory"}
            ))

        recent_messages = get_last_n_turns(messages, config.hierarchical_recent_turns)
        return context_messages + recent_messages

    async def finalize_async(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        store = self._get_store()
        if not store:
            logger.debug("HierarchicalFileStrategy: missing runtime context, skip file memory finalize")
            return get_last_n_turns(messages, config.hierarchical_recent_turns)

        try:
            events = store.update_after_turn(messages, config)
            if events.get("session_compacted"):
                store.compact_agent_if_needed(config)
            logger.info(f"HierarchicalFileStrategy: finalized file memory events={events}")
        except Exception as exc:
            logger.error(f"HierarchicalFileStrategy: finalize failed: {exc}")

        # Mongo keeps a compact recent window; durable memory lives in files.
        return get_last_n_turns(messages, config.hierarchical_recent_turns)

    def _load_memory_context(self, config: MemoryConfig) -> str:
        store = self._get_store()
        if not store:
            return ""

        key = self._context_key(config)
        if key == self._last_loaded_key:
            return self._memory_context

        try:
            self._memory_context = store.build_context(config)
            self._last_loaded_key = key
            return self._memory_context
        except Exception as exc:
            logger.error(f"HierarchicalFileStrategy: load context failed: {exc}")
            return ""

    def _get_store(self) -> Optional[HierarchicalFileStore]:
        if self._store:
            return self._store

        agent_id = self.runtime_context.get("agent_id")
        session_id = self.runtime_context.get("session_id")
        if not agent_id or not session_id:
            return None

        self._store = HierarchicalFileStore(
            agent_id=str(agent_id),
            session_id=str(session_id),
            base_dir=self.runtime_context.get("workspace_base_dir")
        )
        return self._store

    def _context_key(self, config: MemoryConfig) -> str:
        return "|".join([
            str(self.runtime_context.get("agent_id", "")),
            str(self.runtime_context.get("session_id", "")),
            str(config.hierarchical_memory_budget_tokens),
            str(config.hierarchical_enable_agent_memory),
            str(config.hierarchical_enable_session_memory),
            str(config.hierarchical_enable_working_memory),
        ])
