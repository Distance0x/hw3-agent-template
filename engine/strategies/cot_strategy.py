"""
Chain-of-Thought 执行策略

通过逐步推理引导 LLM 产出高质量答案。
CoT 不使用工具，专注于推理链本身的质量。
系统提示应包含"请逐步思考"等 CoT 引导词。
"""
from typing import Dict, Any, AsyncGenerator, List
from datetime import datetime

from models.config_session import Message
from models.config_execution import ExecutionStreamEvent
from engine.strategies.base_strategy import BaseExecutionStrategy, ExecutionContext
from engine.strategies import register_strategy
from models.config_agent import AgentTemplate
from utils.logger import get_logger

logger = get_logger(__name__)


class CoTStrategy(BaseExecutionStrategy):
    """
    Chain-of-Thought 策略

    执行流程：
    1. 构建含 CoT 系统提示的消息
    2. 单次 LLM 调用获取逐步推理答案
    3. 将答案存入记忆并返回
    """

    async def execute(
        self,
        input_text: str,
        session_memory: List[Message],
        context_vars: Dict[str, Any],
        session_id: str
    ) -> AsyncGenerator[ExecutionStreamEvent, None]:
        """执行 Chain-of-Thought 策略"""
        self.context.memory_manager.load_session_memory(session_memory or [])

        # 支持多模态消息（Vision）
        user_content = context_vars.get("__message_content__", input_text) if context_vars else input_text
        # 应用 user_prompt_template（多模态内容不做模板处理）
        if isinstance(user_content, str):
            user_content = self._format_user_input(user_content, context_vars)
        self.context.memory_manager.add_message(Message(role="user", content=user_content))
        self.context.total_iterations = 1
        step_id = "chain_of_thought"
        logger.info("Chain-of-Thought 策略启动")

        yield ExecutionStreamEvent(
            event="step_start",
            data={"step_id": step_id, "step_type": "chain_of_thought", "name": "chain_of_thought", "timestamp": datetime.utcnow().isoformat()}
        )

        messages = await self._prepare_context(context_vars)

        llm_start = datetime.utcnow()
        answer_parts = []
        reasoning_parts = []
        usage = {}
        reasoning_visible = False
        answer_visible = False

        if hasattr(self.context.llm_client, "chat_stream"):
            async for chunk in self.context.llm_client.chat_stream(
                llm_id=self.context.agent.llm_config.model_id,
                messages=messages,
                user_id=self.context.user_id,
                temperature=self.context.agent.llm_config.temperature,
                max_tokens=self.context.agent.llm_config.max_tokens,
                reasoning_effort=getattr(self.context.agent.llm_config, "reasoning_effort", None),
                thinking=getattr(self.context.agent.llm_config, "thinking", None),
                extra_body=getattr(self.context.agent.llm_config, "extra_body", None),
            ):
                if chunk.get("event") == "delta":
                    delta = chunk.get("content") or ""
                    reasoning_delta = chunk.get("reasoning_content") or ""
                    if reasoning_delta:
                        reasoning_parts.append(reasoning_delta)
                        visible_delta = reasoning_delta
                        if not reasoning_visible:
                            visible_delta = "思考过程\n\n" + visible_delta
                            reasoning_visible = True
                        yield ExecutionStreamEvent(
                            event="llm_response_chunk",
                            data={
                                "content": visible_delta,
                                "delta": visible_delta,
                                "step_id": step_id,
                                "step_type": "chain_of_thought",
                                "iteration": 1,
                                "is_internal": False,
                                "timestamp": datetime.utcnow().isoformat()
                            }
                        )
                    if delta:
                        answer_parts.append(delta)
                        visible_delta = delta
                        if reasoning_visible and not answer_visible:
                            visible_delta = "\n\n完整回复\n\n" + visible_delta
                            answer_visible = True
                        yield ExecutionStreamEvent(
                            event="llm_response_chunk",
                            data={
                                "content": visible_delta,
                                "delta": visible_delta,
                                "step_id": step_id,
                                "step_type": "chain_of_thought",
                                "iteration": 1,
                                "is_internal": False,
                                "timestamp": datetime.utcnow().isoformat()
                            }
                        )
                elif chunk.get("event") == "usage":
                    usage = chunk.get("usage") or {}
                elif chunk.get("event") == "done":
                    usage = chunk.get("usage") or usage

            answer = "".join(answer_parts) or "".join(reasoning_parts)
            response = {
                "choices": [{"message": {"content": answer, "reasoning_content": "".join(reasoning_parts)}}],
                "usage": usage,
            }
        else:
            response = await self._call_llm(messages)
            answer = self._extract_response_content(response)
            async for chunk_event in self._yield_response_chunks(
                answer,
                step_type="chain_of_thought",
                step_id=step_id,
                iteration=1,
                is_internal=False,
            ):
                yield chunk_event

        llm_duration = int((datetime.utcnow() - llm_start).total_seconds() * 1000)
        self._record_llm_call(messages, response, llm_start, llm_duration)
        self.context.memory_manager.add_message(Message(role="assistant", content=answer or "", metadata={"strategy": "cot"}))

        yield ExecutionStreamEvent(
            event="llm_response",
            data={
                "step_type": "chain_of_thought",
                "content": answer,
                "tokens_used": response.get("usage", {}).get("total_tokens", 0),
                "duration_ms": llm_duration,
                "timestamp": datetime.utcnow().isoformat()
            }
        )

        yield ExecutionStreamEvent(
            event="step_complete",
            data={
                "step_id": step_id,
                "step_type": "cot_complete",
                "final_answer": answer,
                "timestamp": datetime.utcnow().isoformat()
            }
        )


# 自动注册到策略注册表
register_strategy(AgentTemplate.CHAIN_OF_THOUGHT, CoTStrategy)
