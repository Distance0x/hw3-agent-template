"""
记忆策略基类

定义所有记忆策略必须实现的标准接口。
使用策略模式，每种策略独立实现，方便扩展和测试。
"""
from abc import ABC, abstractmethod
from typing import List, Optional, Any, Dict
from models.config_session import Message
from models.config_agent import MemoryConfig


class BaseMemoryStrategy(ABC):
    """
    记忆策略抽象基类

    所有具体记忆策略必须继承此类并实现以下方法：
    - should_save(): 是否保存当前消息
    - after_add(): 添加消息后的处理（裁剪/压缩）
    - get_context(): 获取用于LLM的上下文

    扩展新策略步骤：
    1. 创建新文件继承 BaseMemoryStrategy
    2. 实现三个抽象方法
    3. 在 strategies/__init__.py 中注册

    使用示例：
    ```python
    strategy = get_memory_strategy(MemoryStrategy.FULL)
    if strategy.should_save():
        messages.append(new_msg)
        messages = strategy.after_add(messages, config)
    context = strategy.get_context(messages, config)
    ```
    """

    @abstractmethod
    def should_save(self) -> bool:
        """
        是否保存消息到记忆

        Returns:
            True: 保存消息（默认行为）
            False: 丢弃消息（NONE策略）
        """
        pass

    @abstractmethod
    def after_add(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """
        添加消息后的处理

        在新消息被添加到列表后调用，用于实现裁剪、压缩等操作。

        Args:
            messages: 当前消息列表（包含刚添加的消息）
            config: 记忆配置（max_messages, window_size等）

        Returns:
            List[Message]: 处理后的消息列表
        """
        pass

    @abstractmethod
    def get_context(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """
        获取用于LLM的上下文消息

        根据策略决定返回哪些消息给LLM。
        例如：滑动窗口只返回最近N条；摘要策略返回摘要+最近消息。

        Args:
            messages: 当前存储的所有消息
            config: 记忆配置

        Returns:
            List[Message]: 传给LLM的消息列表
        """
        pass

    def needs_async_prepare(self, messages: List[Message], config: MemoryConfig) -> bool:
        """
        是否需要在构建 LLM 上下文前进行异步准备（如 LLM 摘要）

        Returns:
            True:  需要调用 prepare_async()（SUMMARY 策略）
            False: 无需异步准备（默认）
        """
        return False

    def should_load_session_memory(self) -> bool:
        """
        是否加载跨 session 的历史消息

        Returns:
            True:  加载 session_memory（默认行为，支持多轮对话）
            False: 忽略 session_memory（NONE策略，每次提问独立）
        """
        return True

    async def prepare_async(self, messages: List[Message], config: MemoryConfig, llm_client: Optional[Any] = None) -> List[Message]:
        """
        异步准备（可选，默认直接返回同步上下文）

        用于需要异步操作的策略（如SUMMARY策略需要调用LLM生成摘要）。

        Args:
            messages: 当前消息列表
            config: 记忆配置
            llm_client: LLM服务客户端（SUMMARY策略需要）

        Returns:
            List[Message]: 准备后的消息列表（可能已经压缩）
        """
        return messages

    def set_runtime_context(self, context: Dict[str, Any]) -> None:
        """
        注入运行时上下文（如 agent_id/session_id/workspace 路径）。

        普通记忆策略不需要这些信息；文件化记忆策略会使用它来定位记忆文件。
        """
        return None

    async def finalize_async(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """
        一轮执行结束后的收尾处理（可选）。

        文件化记忆策略会在这里写入 working/session/agent 记忆并按轮次 compact。
        """
        return messages
