"""
FULL 全记忆策略

保留当前会话的完整消息历史，不做策略级裁剪。

术语说明：
- 轮次(turn): 从一个 user 消息开始，包含所有后续的助手回复、工具调用，直到下一个 user 消息
- 例如: [user] -> [assistant(tool_call)] -> [tool] -> [assistant] 算作 1 轮

适用场景：
- 当前会话内需要完整上下文的任务
- 需要完整上下文的任务
- 分析类任务（需要所有历史信息）

优点：
- 完整上下文，推理最准确
- 信息不丢失（在限制范围内）

注意：
- token 消耗随对话增长
- 长对话可能超出 LLM 上下文限制，此时应改用滑动窗口、缓冲记忆或摘要记忆

与 SLIDING_WINDOW 的区别：
- FULL: 不裁剪当前会话历史
- SLIDING_WINDOW: 使用 max_turns 主动维持最近 N 轮上下文
"""
from typing import List
from engine.memory.base_memory import BaseMemoryStrategy
from engine.memory.utils import count_turns
from models.config_session import Message
from models.config_agent import MemoryConfig
from utils.logger import get_logger

logger = get_logger(__name__)


class FullStrategy(BaseMemoryStrategy):
    """
    全记忆策略

    保留当前会话所有对话消息，不做裁剪。
    """

    def should_save(self) -> bool:
        """FULL 策略：保存所有消息"""
        return True

    def after_add(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """
        添加后处理：完整记忆不裁剪。

        Args:
            messages: 包含新消息的列表
            config: 记忆配置

        Returns:
            原消息列表
        """
        logger.debug(
            f"FullStrategy: 保留完整历史，当前 {count_turns(messages)} 轮（{len(messages)} 条消息）"
        )
        return messages

    def get_context(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """
        FULL 策略：返回所有消息作为上下文

        Args:
            messages: 所有历史消息
            config: 记忆配置

        Returns:
            所有消息
        """
        current_turns = count_turns(messages)
        logger.debug(f"FullStrategy: 提供 {current_turns} 轮（{len(messages)} 条消息）作为上下文")
        return messages
