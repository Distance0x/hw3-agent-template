"""
工具调用手动确认管理器

在手动确认模式（tool_config.mode == "manual"）下，智能体发现工具调用后
会先挂起并发送 tool_call_pending_confirmation 事件，等待用户通过
REST 接口提交确认或拒绝决策，之后再继续执行。
"""
import asyncio
import uuid
from typing import Dict, Optional, Tuple

from utils.logger import get_logger

logger = get_logger(__name__)

# 默认等待超时（秒）
DEFAULT_TIMEOUT = 300


class ConfirmationManager:
    """
    全局工具调用确认状态管理器（进程内单例）

    每个待确认工具调用对应一条记录：
      confirmation_id -> (asyncio.Event, confirmed: bool | None)

    调用方（策略层）：
      1. create_pending()  — 注册一个新的确认请求，返回 Event
      2. await event.wait() / asyncio.wait_for(event.wait(), timeout)
      3. get_result()      — 读取用户决策（True=确认, False=拒绝）
      4. cleanup()         — 清理记录

    确认方（API 层）：
      resolve()            — 写入决策并唤醒等待的协程
    """

    _confirmations: Dict[str, Tuple[asyncio.Event, Optional[bool]]] = {}

    @classmethod
    def create_pending(cls, confirmation_id: str) -> asyncio.Event:
        """注册新的确认请求，返回用于等待的 asyncio.Event"""
        event = asyncio.Event()
        cls._confirmations[confirmation_id] = (event, None)
        logger.debug(f"[ConfirmationManager] 创建确认请求: {confirmation_id}")
        return event

    @classmethod
    def resolve(cls, confirmation_id: str, confirmed: bool) -> bool:
        """
        提交用户决策并唤醒等待的协程

        Args:
            confirmation_id: 确认请求 ID
            confirmed:        True=用户确认执行, False=用户拒绝

        Returns:
            True  — 成功找到并解决了对应请求
            False — 未找到（请求不存在或已超时被清理）
        """
        entry = cls._confirmations.get(confirmation_id)
        if entry is None:
            logger.warning(f"[ConfirmationManager] 确认请求不存在或已过期: {confirmation_id}")
            return False

        event, _ = entry
        cls._confirmations[confirmation_id] = (event, confirmed)
        event.set()
        logger.info(f"[ConfirmationManager] 确认请求已解决: {confirmation_id}, confirmed={confirmed}")
        return True

    @classmethod
    def get_result(cls, confirmation_id: str) -> Optional[bool]:
        """读取用户决策，None 表示尚未决策（或已清理）"""
        entry = cls._confirmations.get(confirmation_id)
        return entry[1] if entry else None

    @classmethod
    def cleanup(cls, confirmation_id: str):
        """清理已完成的确认请求"""
        cls._confirmations.pop(confirmation_id, None)
        logger.debug(f"[ConfirmationManager] 清理确认请求: {confirmation_id}")
