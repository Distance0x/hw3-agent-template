"""
BUFFER 缓冲记忆策略

按 Token 数维护上下文窗口，超出 max_tokens 时从最旧的完整轮次开始丢弃。

术语说明：
- 轮次(turn): 从一个 user 消息开始，包含所有后续的助手回复、工具调用，直到下一个 user 消息
- 例如: [user] -> [assistant(tool_call)] -> [tool] -> [assistant] 算作 1 轮

适用场景：
- 需要精确控制 Token 消耗的场景
- 对 LLM 上下文窗口敏感的任务
- 中等长度会话

优点：
- 精确控制 Token 消耗
- 自动管理记忆大小
- 保护当前执行轮次不被裁剪

缺点：
- Token 估算可能不完全准确
- 不适合需要完整历史的长对话

配置建议：
- 一般对话：max_tokens = 4000
- 长上下文模型：max_tokens = 8000-16000
"""
from typing import List
from engine.memory.base_memory import BaseMemoryStrategy
from engine.memory.utils import (
    estimate_message_tokens,
    estimate_messages_tokens,
    get_turn_boundaries,
    count_turns
)
from models.config_session import Message
from models.config_agent import MemoryConfig
from utils.logger import get_logger

logger = get_logger(__name__)


class BufferStrategy(BaseMemoryStrategy):
    """
    缓冲记忆策略

    按 Token 数维护上下文窗口，超出 max_tokens 时从最旧的完整轮次开始丢弃。
    当前执行轮次（最后一个 user 消息及其后续消息）会被保护，不会被裁剪。

    配置参数：
    - max_tokens: Token 上限，默认 4000
    """

    def should_save(self) -> bool:
        """缓冲策略：保存消息"""
        return True

    def after_add(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """
        添加后处理：按轮次裁剪历史消息，保护当前执行轮次

        裁剪策略：
        1. 找到当前轮次起点（最后一个 user 消息）
        2. 当前轮次的消息不可裁剪
        3. 从历史轮次的最旧轮次开始删除，直到满足 Token 限制

        Args:
            messages: 包含新消息的列表
            config: 记忆配置（使用 config.max_tokens）

        Returns:
            裁剪后的消息列表
        """
        total_tokens = estimate_messages_tokens(messages)

        if total_tokens <= config.max_tokens:
            return messages

        # 找到轮次边界
        boundaries = get_turn_boundaries(messages)

        if len(boundaries) <= 1:
            # 只有一轮或没有轮次，无法裁剪历史
            logger.warning(
                f"BufferStrategy: 只有 {len(boundaries)} 轮对话，无法裁剪历史，"
                f"当前 Token 数: {total_tokens}（上限: {config.max_tokens}）"
            )
            return messages

        # 最后一轮的起点（不可裁剪）
        last_turn_start = boundaries[-1]
        current_turn = messages[last_turn_start:]
        historical = messages[:last_turn_start]
        historical_boundaries = boundaries[:-1]

        # 从历史轮次的最旧轮次开始删除
        removed_turns = 0
        while historical_boundaries and total_tokens > config.max_tokens:
            # 删除最旧的一轮
            if len(historical_boundaries) == 1:
                # 只剩一轮历史，直接清空
                for msg in historical:
                    total_tokens -= estimate_message_tokens(msg)
                historical = []
                historical_boundaries = []
                removed_turns += 1
            else:
                # 删除第一轮（从 boundaries[0] 到 boundaries[1] 之前）
                first_turn_end = historical_boundaries[1]
                first_turn_messages = historical[:first_turn_end]
                for msg in first_turn_messages:
                    total_tokens -= estimate_message_tokens(msg)
                historical = historical[first_turn_end:]
                # 更新边界索引
                historical_boundaries = [b - first_turn_end for b in historical_boundaries[1:]]
                removed_turns += 1

        result = historical + current_turn

        if total_tokens > config.max_tokens:
            logger.warning(
                f"BufferStrategy: 当前轮次（{len(current_turn)} 条消息）已超出 max_tokens={config.max_tokens}，"
                f"估算 Token 数: {total_tokens}，建议调大 max_tokens"
            )

        logger.debug(
            f"BufferStrategy: 裁剪 {removed_turns} 轮历史，"
            f"剩余 {count_turns(result)} 轮（{len(result)} 条消息），"
            f"估算 Token 数: {total_tokens}（上限: {config.max_tokens}）"
        )
        return result

    def get_context(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """
        缓冲策略：返回缓冲区中所有消息

        after_add 已保证不超限，这里直接返回。

        Args:
            messages: 缓冲区中的所有消息
            config: 记忆配置

        Returns:
            所有缓冲消息
        """
        total_tokens = estimate_messages_tokens(messages)
        turns = count_turns(messages)
        logger.debug(
            f"BufferStrategy: 提供 {turns} 轮（{len(messages)} 条消息）作为上下文，"
            f"估算 Token 数: {total_tokens}"
        )
        return messages
