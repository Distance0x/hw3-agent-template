"""
NONE 记忆策略

无记忆：每次都是全新对话，不保留任何历史消息。

适用场景：
- 单次查询（如搜索、翻译）
- 无需上下文的任务
- 需要节省token的场景

优点：
- 节省token消耗
- 响应最快
- 无历史干扰

缺点：
- 无法进行多轮对话
- 每次对话相互独立
"""
from typing import List, Optional, Any
from engine.memory.base_memory import BaseMemoryStrategy
from models.config_session import Message
from models.config_agent import MemoryConfig
from utils.logger import get_logger

logger = get_logger(__name__)


class NoneStrategy(BaseMemoryStrategy):
    """
    无记忆策略

    不保存任何消息，每次执行都从零开始。
    """

    def should_load_session_memory(self) -> bool:
        """NONE策略：每次提问独立，不加载跨 session 历史"""
        return False

    def should_save(self) -> bool:
        """NONE策略：保存当次执行内的消息（工具调用等中间步骤需要可见）"""
        return True

    def after_add(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """NONE策略：不裁剪，保留当次执行的全部消息"""
        return messages

    def get_context(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """
        NONE策略：返回当次执行内的所有消息。
        跨 session 隔离由调用方保证（不传 session_memory），此处不做额外处理。
        """
        logger.debug(f"NoneStrategy: 返回当次执行上下文，共 {len(messages)} 条")
        return messages
