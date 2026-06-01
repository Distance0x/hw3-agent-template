"""
记忆系统工具函数

提供轮次计数、消息分组等共用功能。
"""
from typing import List, Tuple
from models.config_session import Message


def count_turns(messages: List[Message]) -> int:
    """
    统计对话轮数

    一轮对话定义为：从一个 user 消息开始，到下一个 user 消息之前的所有消息。
    例如：
    - [user] -> [assistant] = 1 轮
    - [user] -> [assistant(tool_call)] -> [tool] -> [assistant] = 1 轮
    - [user] -> [assistant] -> [user] -> [assistant] = 2 轮

    Args:
        messages: 消息列表

    Returns:
        对话轮数
    """
    return sum(1 for msg in messages if msg.role == "user")


def get_turn_boundaries(messages: List[Message]) -> List[int]:
    """
    获取每轮对话的起始索引

    返回每个 user 消息的索引位置，用于分割对话轮次。

    Args:
        messages: 消息列表

    Returns:
        每轮对话起始索引列表
    """
    return [i for i, msg in enumerate(messages) if msg.role == "user"]


def get_last_n_turns(messages: List[Message], n: int) -> List[Message]:
    """
    获取最近 N 轮对话的所有消息

    Args:
        messages: 消息列表
        n: 要保留的轮数

    Returns:
        最近 N 轮的所有消息
    """
    if not messages or n <= 0:
        return []

    boundaries = get_turn_boundaries(messages)

    if not boundaries:
        # 没有 user 消息，返回所有消息（可能是初始 system 消息等）
        return messages.copy()

    if len(boundaries) <= n:
        # 轮数不足，返回所有消息
        return messages.copy()

    # 从倒数第 n 轮的起始位置截取
    start_idx = boundaries[-n]
    return messages[start_idx:]


def split_by_turns(messages: List[Message], keep_recent: int) -> Tuple[List[Message], List[Message]]:
    """
    按轮数分割消息：旧消息 + 最近消息

    Args:
        messages: 消息列表
        keep_recent: 要保留的最近轮数

    Returns:
        (旧消息列表, 最近消息列表)
    """
    if not messages or keep_recent <= 0:
        return messages.copy(), []

    boundaries = get_turn_boundaries(messages)

    if not boundaries:
        return [], messages.copy()

    if len(boundaries) <= keep_recent:
        # 轮数不足，全部算作最近消息
        return [], messages.copy()

    # 分割点：倒数第 keep_recent 轮的起始位置
    split_idx = boundaries[-keep_recent]
    return messages[:split_idx], messages[split_idx:]


def estimate_tokens(text: str) -> int:
    """
    估算文本的 token 数（不依赖外部 tokenizer）

    规则：中文字符约 1 token/char，英文及其他约 1 token/4 chars，
    取 len(text) / 2 作为混合场景下的保守估算。

    Args:
        text: 输入文本

    Returns:
        估算的 token 数
    """
    if not text:
        return 0
    return max(1, len(str(text)) // 2)


def estimate_message_tokens(msg: Message) -> int:
    """
    估算单条消息的 token 数

    Args:
        msg: 消息对象

    Returns:
        估算的 token 数（含角色开销）
    """
    content = msg.content or ""
    if isinstance(content, list):
        # 多模态消息：只统计文本部分
        text = " ".join(
            item.get("text", "") for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        )
    else:
        text = str(content)
    return estimate_tokens(text) + 4  # +4 for role/name overhead


def estimate_messages_tokens(messages: List[Message]) -> int:
    """
    估算消息列表的总 token 数

    Args:
        messages: 消息列表

    Returns:
        估算的总 token 数
    """
    return sum(estimate_message_tokens(msg) for msg in messages)
