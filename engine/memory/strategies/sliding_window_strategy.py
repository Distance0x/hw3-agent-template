"""
SLIDING_WINDOW 滑动窗口记忆策略

只保留最近 N 轮对话，类似滑动窗口机制。

术语说明：
- 轮次(turn): 从一个 user 消息开始，包含所有后续的助手回复、工具调用，直到下一个 user 消息
- 例如: [user] -> [assistant(tool_call)] -> [tool] -> [assistant] 算作 1 轮

适用场景：
- 一般对话（只需近期上下文）
- token消耗敏感的场景
- 不需要长期记忆的任务

优点：
- token消耗相对稳定，不会无限增长
- 适合大多数对话场景
- 配置简单（只需设置 max_turns）

缺点：
- 会丢失较早的对话信息
- 不适合需要回顾历史的场景

配置建议：
- 一般对话：max_turns = 5-10
- 复杂推理：max_turns = 10-20
"""
from typing import List
from engine.memory.base_memory import BaseMemoryStrategy
from engine.memory.utils import count_turns, get_last_n_turns
from models.config_session import Message
from models.config_agent import MemoryConfig
from utils.logger import get_logger

logger = get_logger(__name__)


class SlidingWindowStrategy(BaseMemoryStrategy):
    """
    滑动窗口记忆策略

    始终只保留最近 max_turns 轮对话。
    一轮对话 = 从 user 消息到下一个 user 消息之前的所有消息。

    配置参数：
    - max_turns: 保留的对话轮数，默认 10
    """

    def should_save(self) -> bool:
        """滑动窗口策略：保存消息（后续通过裁剪控制大小）"""
        return True

    def after_add(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """
        添加后处理：只保留最近 max_turns 轮对话

        注意：这里按"轮"裁剪，不是按消息数裁剪。
        一轮可能包含多条消息（user + tool_calls + tool_results + assistant）。

        Args:
            messages: 包含新消息的列表
            config: 记忆配置（使用 config.max_turns）

        Returns:
            只包含最近 max_turns 轮的消息列表
        """
        current_turns = count_turns(messages)

        if current_turns <= config.max_turns:
            return messages

        # 裁剪到最近 max_turns 轮
        result = get_last_n_turns(messages, config.max_turns)
        removed_turns = current_turns - config.max_turns
        removed_messages = len(messages) - len(result)

        logger.debug(
            f"SlidingWindowStrategy: 窗口滑动，移除 {removed_turns} 轮（{removed_messages} 条消息），"
            f"保留最近 {config.max_turns} 轮（{len(result)} 条消息）"
        )
        return result

    def get_context(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """
        滑动窗口策略：返回最近 max_turns 轮的所有消息

        由于 after_add 已经维护了大小，这里直接返回所有消息。
        作为防御性代码，再次确保不超过 max_turns 轮。

        Args:
            messages: 经过裁剪的消息列表
            config: 记忆配置

        Returns:
            最近的消息列表
        """
        current_turns = count_turns(messages)

        if current_turns > config.max_turns:
            context = get_last_n_turns(messages, config.max_turns)
        else:
            context = messages

        logger.debug(
            f"SlidingWindowStrategy: 提供 {count_turns(context)} 轮（{len(context)} 条消息）作为上下文"
            f"（窗口大小: {config.max_turns} 轮）"
        )
        return context
