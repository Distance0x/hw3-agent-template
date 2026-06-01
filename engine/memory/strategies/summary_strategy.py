"""
SUMMARY 摘要记忆策略

通过 LLM 生成旧消息的摘要，兼顾长期记忆和 token 效率。

术语说明：
- 轮次(turn): 从一个 user 消息开始，包含所有后续的助手回复、工具调用，直到下一个 user 消息
- 例如: [user] -> [assistant(tool_call)] -> [tool] -> [assistant] 算作 1 轮

适用场景：
- 长对话（需要保留历史信息）
- 需要追踪整个对话进展的任务
- 上下文较长但需要控制 token 的场景

工作流程：
1. 对话轮数超出 summary_trigger_turns 后触发摘要
2. 将旧消息（保留最近 summary_keep_recent_turns 轮外的消息）通过 LLM 生成摘要
3. 摘要作为 system 消息保存
4. 新消息继续正常添加

优点：
- 兼顾长期记忆和 token 效率
- 重要信息不易丢失
- 支持超长对话

缺点：
- 需要额外 LLM 调用
- 摘要可能丢失细节
- 引入额外延迟
"""
from typing import List, Optional, Any
from engine.memory.base_memory import BaseMemoryStrategy
from engine.memory.utils import count_turns, split_by_turns
from models.config_session import Message
from models.config_agent import MemoryConfig
from utils.logger import get_logger

logger = get_logger(__name__)


class SummaryStrategy(BaseMemoryStrategy):
    """
    摘要记忆策略

    当对话轮数超过 summary_trigger_turns 时，使用 LLM 生成旧消息的摘要。

    配置参数：
    - summary_trigger_turns: 触发摘要的轮数阈值，默认 5
    - summary_keep_recent_turns: 保留不被摘要的最近轮数，默认 2
    - summary_max_tokens: 摘要生成的最大 token 数，默认 500
    - summary_prompt: 自定义摘要提示词（可选）
    """

    def needs_async_prepare(self, messages: List[Message], config: MemoryConfig) -> bool:
        """对话轮数超过触发阈值时需要调用 prepare_async 生成摘要"""
        current_turns = count_turns(messages)
        needs_summary = current_turns > config.summary_trigger_turns
        logger.debug(
            f"SummaryStrategy: 检查是否需要摘要，当前 {current_turns} 轮，"
            f"触发阈值 {config.summary_trigger_turns} 轮，需要摘要: {needs_summary}"
        )
        return needs_summary

    def should_save(self) -> bool:
        """摘要策略：保存消息（后续通过摘要控制大小）"""
        return True

    def after_add(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """
        添加后处理：不做任何截断，让消息自然积累

        注意：
        - 此处不能截断消息，否则 needs_async_prepare() 永远不会返回 True
        - 真正的压缩由 prepare_async() 负责（在每次 LLM 调用前触发）

        Args:
            messages: 包含新消息的列表
            config: 记忆配置

        Returns:
            原消息列表（不修改）
        """
        current_turns = count_turns(messages)
        logger.debug(
            f"SummaryStrategy: after_add，当前 {current_turns} 轮（{len(messages)} 条消息），"
            f"等待 prepare_async 触发摘要"
        )
        return messages

    def get_context(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """
        摘要策略：返回所有消息（可能包含摘要消息）

        摘要消息格式：Message(role="system", content="[对话摘要] ...")

        Args:
            messages: 当前所有消息（可能第一条是摘要）
            config: 记忆配置

        Returns:
            所有消息（包含摘要）
        """
        current_turns = count_turns(messages)
        logger.debug(
            f"SummaryStrategy: 提供 {current_turns} 轮（{len(messages)} 条消息）作为上下文（含摘要）"
        )
        return messages

    async def prepare_async(
        self,
        messages: List[Message],
        config: MemoryConfig,
        llm_client: Optional[Any] = None,
        llm_id: Optional[str] = None
    ) -> List[Message]:
        """
        异步准备：如果对话轮数过多，使用 LLM 生成摘要

        在实际 LLM 调用前调用此方法，确保消息已被压缩。

        Args:
            messages: 当前消息列表
            config: 记忆配置
            llm_client: LLM 服务客户端
            llm_id: 使用的模型 ID

        Returns:
            压缩后的消息列表（旧消息替换为摘要）
        """
        current_turns = count_turns(messages)
        logger.info(f"SummaryStrategy: 当前 {current_turns} 轮（{len(messages)} 条消息）")

        if current_turns <= config.summary_trigger_turns:
            return messages

        logger.info(
            f"SummaryStrategy: 轮数 {current_turns} 超过触发阈值 {config.summary_trigger_turns}，开始生成摘要"
        )

        # 按轮次分割：旧消息（需要摘要）和最近消息（保留完整）
        old_messages, recent_messages = split_by_turns(messages, config.summary_keep_recent_turns)

        if not old_messages:
            logger.debug("SummaryStrategy: 无需摘要的旧消息，跳过")
            return messages

        # 生成摘要
        summary_text = await self._generate_summary(old_messages, config, llm_client, llm_id)

        # 构建摘要消息
        summary_message = Message(role="system", content=summary_text)
        result = [summary_message] + recent_messages

        old_turns = count_turns(old_messages)
        recent_turns = count_turns(recent_messages)
        logger.info(
            f"SummaryStrategy: 摘要完成 - 压缩 {old_turns} 轮（{len(old_messages)} 条消息）为 1 条摘要，"
            f"保留最近 {recent_turns} 轮（{len(recent_messages)} 条消息），共 {len(result)} 条消息"
        )

        return result

    async def _generate_summary(
        self,
        messages: List[Message],
        config: MemoryConfig,
        llm_client: Optional[Any] = None,
        llm_id: Optional[str] = None
    ) -> str:
        """
        使用 LLM 生成对话摘要

        Args:
            messages: 需要摘要的消息列表
            config: 记忆配置（含自定义 summary_prompt 和 summary_max_tokens）
            llm_client: LLM 服务客户端
            llm_id: 使用的模型 ID

        Returns:
            格式化的摘要文本

        异常处理：
            - LLM 调用失败时降级为简单统计摘要
        """
        try:
            # 构建对话文本
            conversation_parts = []
            for msg in messages:
                role_label = {
                    "user": "用户",
                    "assistant": "助手",
                    "tool": "工具",
                    "system": "系统"
                }.get(msg.role, msg.role)

                content = msg.content
                if isinstance(content, list):
                    # 多模态消息：提取文本部分
                    content = " ".join(
                        item.get("text", "") for item in content
                        if isinstance(item, dict) and item.get("type") == "text"
                    )

                conversation_parts.append(f"[{role_label}]: {content}")

            conversation_text = "\n\n".join(conversation_parts)

            # 使用配置的提示词或默认提示
            summary_prompt_template = config.summary_prompt or """请总结以下对话的关键信息：

{conversation}

要求：
1. 提取主要讨论主题和结论
2. 保留重要的事实、数据和决策
3. 记录关键的工具调用结果
4. 简洁明了，便于后续对话参考

摘要："""

            if "{conversation}" in summary_prompt_template:
                prompt = summary_prompt_template.format(conversation=conversation_text)
            else:
                prompt = f"{summary_prompt_template}\n\n{conversation_text}"

            # 获取 LLM 客户端
            if llm_client is None:
                from engine.llm_client import DirectLLMClient
                llm_client = DirectLLMClient()

            turns_count = count_turns(messages)
            logger.debug(f"SummaryStrategy: 调用 LLM 生成摘要，{turns_count} 轮（{len(messages)} 条消息）")

            # 调用 LLM（低 temperature 确保一致性）
            response = await llm_client.chat(
                llm_id=llm_id or "default",
                messages=[{"role": "user", "content": prompt}],
                user_id="system",
                temperature=0.3,
                max_tokens=config.summary_max_tokens
            )

            summary_text = response["choices"][0]["message"]["content"]
            logger.info(f"SummaryStrategy: 摘要生成成功，长度: {len(summary_text)} 字")

            return f"[对话摘要] {summary_text}"

        except Exception as e:
            logger.error(f"SummaryStrategy: 摘要生成失败: {e}，使用降级摘要")
            # 降级处理：返回简单统计
            turns_count = count_turns(messages)
            return f"[对话摘要] 历史对话包含 {turns_count} 轮（{len(messages)} 条消息）"
