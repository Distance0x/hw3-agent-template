"""
记忆管理器

负责管理对话历史，通过策略模式支持多种记忆方案。
每种策略封装在独立文件中，统一通过 MemoryManager 使用。
"""
from typing import Dict, Any, List, Optional, Any
from utils.logger import get_logger
from models.config_agent import MemoryStrategy, MemoryConfig
from models.config_session import Message
from engine.memory.strategies import get_memory_strategy
from engine.memory.base_memory import BaseMemoryStrategy

logger = get_logger(__name__)


class MemoryManager:
    """
    记忆管理器

    通过策略模式管理对话历史，每种策略独立实现。

    支持的策略（详见各策略文件）：
    - NONE:           无记忆，每次独立对话
    - FULL:           全记忆，保留所有消息
    - SLIDING_WINDOW: 滑动窗口，只保留最近N条
    - BUFFER:         缓冲记忆，自动管理大小
    - SUMMARY:        摘要记忆，LLM生成摘要（异步）

    使用方式：
    ```python
    manager = MemoryManager(
        strategy=MemoryStrategy.SLIDING_WINDOW,
        config=MemoryConfig(strategy=MemoryStrategy.SLIDING_WINDOW, window_size=20)
    )
    manager.add_message(Message(role="user", content="你好"))
    context = manager.get_context_for_llm()
    ```
    """

    def __init__(
        self,
        strategy: MemoryStrategy = MemoryStrategy.SLIDING_WINDOW,
        config: Optional[MemoryConfig] = None
    ):
        self.strategy_type = strategy
        self.config = config or MemoryConfig(strategy=strategy)
        self.messages: List[Message] = []

        # 获取策略实现
        self._strategy: BaseMemoryStrategy = get_memory_strategy(strategy)

        logger.info(f"MemoryManager 初始化: 策略={strategy}, max_messages={self.config.max_messages}, window_size={self.config.window_size}")

    def set_runtime_context(self, **context: Any) -> None:
        """
        设置运行时上下文，供需要外部状态的策略使用。

        例如分层文件记忆需要 agent_id/session_id 来定位跨 session 与当前 session 的记忆文件。
        """
        self._strategy.set_runtime_context(context)

    async def prepare_if_needed(self, llm_client=None, llm_id: str = None) -> None:
        """
        按需触发异步摘要（仅 SUMMARY 策略且消息量超阈值时生效）

        在每次构建 LLM 上下文前调用，其他策略此方法为空操作。

        Args:
            llm_client: LLM 服务客户端
            llm_id:     使用的模型 ID（透传给摘要生成）
        """
        if self._strategy.needs_async_prepare(self.messages, self.config):
            logger.info(f"MemoryManager: 触发异步摘要，当前 {len(self.messages)} 条消息")
            self.messages = await self._strategy.prepare_async(
                self.messages, self.config, llm_client, llm_id
            )

    async def finalize_if_needed(self) -> None:
        """
        一轮执行结束后的策略收尾。

        目前用于分层文件记忆写入文件、按轮次 compact，并返回需要保存在 Mongo 的轻量消息列表。
        """
        self.messages = await self._strategy.finalize_async(self.messages, self.config)

    def load_session_memory(self, session_memory: List[Message]):
        """
        加载跨 session 的历史消息（由策略决定是否实际加载）

        对于 NONE 策略，此方法为空操作，确保每次提问都是全新上下文。
        对于其他策略，正常加载历史消息以支持多轮对话。

        Args:
            session_memory: 来自上层的历史消息列表
        """
        if session_memory and self._strategy.should_load_session_memory():
            self.messages = session_memory
            logger.debug(f"MemoryManager: 加载 session_memory，共 {len(session_memory)} 条")
        else:
            logger.debug(f"MemoryManager: 策略 {self.strategy_type} 忽略 session_memory")

    def add_message(self, message: Message):
        """
        添加消息到记忆中

        根据策略决定是否保存及如何处理。

        Args:
            message: 要添加的消息（role: user/assistant/system）
        """
        # 检查策略是否允许保存
        if not self._strategy.should_save():
            logger.debug(f"MemoryManager: 策略 {self.strategy_type} 不保存消息")
            return

        self.messages.append(message)
        logger.debug(f"MemoryManager: 添加消息 role={message.role}, 当前 {len(self.messages)} 条")

        # 策略后处理（裁剪等）
        self.messages = self._strategy.after_add(self.messages, self.config)

    def get_memory(self) -> List[Message]:
        """
        获取所有存储的消息

        Returns:
            消息列表的副本（避免外部修改）
        """
        return self.messages.copy()

    def clear_memory(self):
        """
        清空所有记忆

        用于：新会话开始、重置状态
        """
        count = len(self.messages)
        self.messages.clear()
        logger.info(f"MemoryManager: 清空记忆，删除 {count} 条消息")

    def get_context_for_llm(self) -> List[Message]:
        """
        获取用于 LLM 的上下文消息

        同步版本，直接返回策略处理后的上下文。
        如果使用 SUMMARY 策略，应先调用 prepare_for_llm_async()。

        Returns:
            适合当前策略的消息列表
        """
        context = self._strategy.get_context(self.messages, self.config)
        logger.debug(f"MemoryManager: 获取LLM上下文，{len(context)} 条消息")
        return context

    async def prepare_for_llm_async(self, llm_client=None) -> List[Message]:
        """
        异步准备 LLM 上下文（推荐使用，特别是 SUMMARY 策略）

        对于需要异步操作的策略（如 SUMMARY），在调用 LLM 前先调用此方法。

        Args:
            llm_client: LLM服务客户端（SUMMARY策略需要）

        Returns:
            准备好的消息列表
        """
        logger.debug(f"MemoryManager: 异步准备LLM上下文，策略={self.strategy_type}")
        self.messages = await self._strategy.prepare_async(self.messages, self.config, llm_client)
        return self.get_context_for_llm()

    @property
    def message_count(self) -> int:
        """当前消息数量"""
        return len(self.messages)

    @property
    def strategy(self) -> MemoryStrategy:
        """当前使用的记忆策略"""
        return self.strategy_type
