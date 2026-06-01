"""
ReAct 执行策略

Reasoning + Acting：LLM 交替推理和调用工具，直至得出最终答案。

可选 Reflexion 反思（通过 planning_config.reflection_enabled 开启）：
在得到初步答案后，对答案进行反思评估，如果需要改进，则将反思建议
加入上下文，重新执行 ReAct 循环，让 LLM 基于反思重新推理和行动。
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


def _summarize_tool_calls(tool_calls: List[Dict[str, Any]]) -> str:
    if not tool_calls:
        return "未调用工具"

    tool_names = []
    for tool_call in tool_calls:
        name = tool_call.get("function", {}).get("name") or "未知工具"
        if name not in tool_names:
            tool_names.append(name)

    summary = f"调用 {len(tool_calls)} 个工具：{'、'.join(tool_names[:4])}"
    if len(tool_names) > 4:
        summary += " 等"
    summary += "，正在整理结果并继续推理"
    return summary


class ReactStrategy(BaseExecutionStrategy):
    """
    ReAct 策略（推理 + 行动）

    执行流程：
    1. 加载工具定义并注入系统提示
    2. 循环调用 LLM → 解析工具调用 → 执行工具
    3. 若 LLM 不再调用工具，则输出最终答案
    4. 如已启用 Reflexion，对最终答案进行反思改进
    """

    async def execute(
        self,
        input_text: str,
        session_memory: List[Message],
        context_vars: Dict[str, Any],
        session_id: str
    ) -> AsyncGenerator[ExecutionStreamEvent, None]:
        """执行 ReAct 策略"""
        self.context.memory_manager.load_session_memory(session_memory or [])

        # 支持多模态消息（Vision）
        user_content = context_vars.get("__message_content__", input_text) if context_vars else input_text
        # 应用 user_prompt_template（多模态内容不做模板处理）
        if isinstance(user_content, str):
            user_content = self._format_user_input(user_content, context_vars)
        self.context.memory_manager.add_message(Message(role="user", content=user_content))

        # 检查是否启用 Reflexion
        reflection_enabled = (
            self.context.agent.planning_config is not None
            and getattr(self.context.agent.planning_config, "reflection_enabled", False)
        )

        if reflection_enabled:
            # 使用 Reflexion 模式：反思-改进循环
            logger.info("Reflexion 模式启动")
            async for event in self._execute_with_reflexion(input_text, context_vars):
                yield event
        else:
            # 标准 ReAct 模式
            logger.info("标准 ReAct 模式启动")
            async for event in self._execute_react_loop(context_vars, is_reflection_round=False):
                yield event

    async def _execute_react_loop(
        self,
        context_vars: Dict[str, Any],
        is_reflection_round: bool = False,
        round_num: int = 0,
        reflexion_enabled: bool = False
    ) -> AsyncGenerator[ExecutionStreamEvent, None]:
        """
        执行 ReAct 循环

        Args:
            context_vars: 上下文变量
            is_reflection_round: 是否为反思后的改进轮次
            round_num: 反思轮次（如果是反思模式）
        """
        # 用当前用户问题（最后一条 user 消息）做工具库相关性判断
        # messages[0] 是历史中最旧的消息，在多轮对话时会错误地用历史问题选工具
        last_user_content = next(
            (m.content for m in reversed(self.context.memory_manager.messages) if m.role == "user"),
            ""
        )
        tool_definitions, tool_executor_map = await self._prepare_tools(
            user_input=self._content_to_text(last_user_content)
        )
        max_iterations = self.context.agent.tool_config.max_iterations
        logger.info(f"ReAct 循环启动: max_iterations={max_iterations}, is_reflection_round={is_reflection_round}")

        final_answer = None
        iteration = 0
        repair_attempts = 0
        max_repair_attempts = 2

        while iteration < max_iterations:
            iteration += 1
            self.context.total_iterations = iteration
            step_id = f"react_iter_{iteration}" if not is_reflection_round else f"reflection_{round_num}_iter_{iteration}"

            yield ExecutionStreamEvent(
                event="step_start",
                data={
                    "step_id": step_id,
                    "step_type": "react_iteration",
                    "name": f"第 {iteration} 轮推理" if not is_reflection_round else f"反思轮 {round_num} - 第 {iteration} 轮推理",
                    "iteration": iteration,
                    "max_iterations": max_iterations,
                    "is_reflection_round": is_reflection_round,
                    "reflection_round": round_num if is_reflection_round else None,
                    "timestamp": datetime.utcnow().isoformat()
                }
            )

            messages = await self._prepare_context(context_vars, tools=tool_definitions or None)
            llm_start = datetime.utcnow()

            yield ExecutionStreamEvent(
                event="llm_call_start",
                data={
                    "iteration": iteration,
                    "model": self.context.agent.llm_config.model_name,
                    "timestamp": llm_start.isoformat()
                }
            )

            try:
                streamed_response = False
                if not tool_definitions and hasattr(self.context.llm_client, "chat_stream"):
                    content_parts = []
                    reasoning_parts = []
                    usage = {}
                    reasoning_visible = False
                    answer_visible = False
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
                                        "step_type": "react_complete",
                                        "iteration": iteration,
                                        "is_internal": is_reflection_round,
                                        "timestamp": datetime.utcnow().isoformat()
                                    }
                                )
                            if delta:
                                content_parts.append(delta)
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
                                        "step_type": "react_complete",
                                        "iteration": iteration,
                                        "is_internal": is_reflection_round,
                                        "timestamp": datetime.utcnow().isoformat()
                                    }
                                )
                        elif chunk.get("event") == "usage":
                            usage = chunk.get("usage") or {}
                        elif chunk.get("event") == "done":
                            usage = chunk.get("usage") or usage

                    content = "".join(content_parts) or "".join(reasoning_parts)
                    response = {
                        "choices": [{"message": {"content": content, "reasoning_content": "".join(reasoning_parts)}}],
                        "usage": usage,
                    }
                    streamed_response = True
                else:
                    response = await self._call_llm(messages)
                llm_duration = int((datetime.utcnow() - llm_start).total_seconds() * 1000)
                self._record_llm_call(messages, response, llm_start, llm_duration)

                content = self._extract_response_content(response)
                tool_calls = self._parse_tool_calls(content) if tool_definitions else []
                finish_reason = self._get_finish_reason(response)

                incomplete_tool_call = (
                    bool(tool_definitions)
                    and not tool_calls
                    and self._is_incomplete_tool_call_intent(
                        content,
                        response=response,
                        tools=tool_definitions,
                    )
                )

                if incomplete_tool_call:
                    yield ExecutionStreamEvent(
                        event="llm_response",
                        data={
                            "iteration": iteration,
                            "content": content,
                            "has_tool_calls": False,
                            "tool_calls_count": 0,
                            "tokens_used": response.get("usage", {}).get("total_tokens", 0),
                            "duration_ms": llm_duration,
                            "finish_reason": finish_reason,
                            "incomplete_output": True,
                            "is_internal": True,
                            "timestamp": datetime.utcnow().isoformat()
                        }
                    )

                    self.context.memory_manager.add_message(Message(
                        role="assistant",
                        content=content or "",
                        metadata={
                            "iteration": iteration,
                            "has_tool_calls": False,
                            "is_final_iteration": False,
                            "incomplete_tool_call": True,
                            "finish_reason": finish_reason,
                        }
                    ))

                    if repair_attempts < max_repair_attempts:
                        repair_attempts += 1
                        repair_prompt = (
                            "【系统纠偏】\n"
                            "上一条输出疑似是未完成或被截断的工具调用 JSON，不能作为最终答案。\n"
                            "如果需要调用工具，请只输出一条完整的工具调用，格式必须为：\n"
                            "TOOL_CALL: {\"name\":\"工具名称\",\"arguments\":{...}}\n"
                            "不要使用 markdown 代码块，不要输出解释文字。\n"
                            "如果已经不需要工具，请直接给出自然语言最终答案。"
                        )
                        self.context.memory_manager.add_message(Message(
                            role="user",
                            content=repair_prompt,
                            metadata={
                                "type": "tool_call_repair_prompt",
                                "repair_attempt": repair_attempts,
                                "finish_reason": finish_reason,
                            }
                        ))
                        yield ExecutionStreamEvent(
                            event="step_complete",
                            data={
                                "step_id": step_id,
                                "step_type": "react_repair",
                                "description": "检测到未完成的工具调用输出，已要求模型补全或改为最终回答",
                                "repair_attempt": repair_attempts,
                                "finish_reason": finish_reason,
                                "timestamp": datetime.utcnow().isoformat()
                            }
                        )
                        continue

                    raise ValueError(
                        "LLM 连续输出未完成的工具调用 JSON，已停止将其误判为最终答案。"
                    )

                if content and not tool_calls and not is_reflection_round and not streamed_response:
                    async for chunk_event in self._yield_response_chunks(
                  content,
                  step_type="react_complete",
                  step_id=step_id,
                  iteration=iteration,
                  is_internal=False,
                    ):
                        yield chunk_event

                yield ExecutionStreamEvent(
                    event="llm_response",
                    data={
                        "iteration": iteration,
                        "content": content,
                        "has_tool_calls": len(tool_calls) > 0,
                        "tool_calls_count": len(tool_calls),
                        "tokens_used": response.get("usage", {}).get("total_tokens", 0),
                        "duration_ms": llm_duration,
                        "finish_reason": finish_reason,
                        "incomplete_output": False,
                        "is_internal": is_reflection_round,  # Reflexion 模式下标记为内部
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )

                msg_metadata = {
                    "iteration": iteration,
                    "has_tool_calls": bool(tool_calls),
                    "is_final_iteration": not bool(tool_calls),
                }
                if reflexion_enabled:
                    msg_metadata["reflexion_enabled"] = True
                if is_reflection_round and round_num:
                    msg_metadata["reflection_round"] = round_num
                self.context.memory_manager.add_message(Message(role="assistant", content=content or "", metadata=msg_metadata))

                if not tool_calls:
                    if not (content or "").strip():
                        raise ValueError("LLM 返回了空内容，无法生成最终答案")
                    final_answer = content
                    yield ExecutionStreamEvent(
                        event="step_complete",
                        data={
                            "step_id": step_id,
                            "step_type": "react_complete",
                            "description": content[:100] if content else "已生成回答",
                            "final_answer": content,
                            "total_iterations": iteration,
                            "timestamp": datetime.utcnow().isoformat()
                        }
                    )
                    break

                repair_attempts = 0

                tool_call_ids = []
                for tool_call in tool_calls:
                    async for event in self._execute_tool_call(tool_call, tool_executor_map, step_id=step_id, iteration=iteration):
                        tool_call_id = event.data.get("tool_call_id") if event.data else None
                        if tool_call_id and tool_call_id not in tool_call_ids:
                            tool_call_ids.append(tool_call_id)
                        yield event

                # 工具调用完成，标记本轮迭代结束
                yield ExecutionStreamEvent(
                    event="step_complete",
                    data={
                        "step_id": step_id,
                        "step_type": "react_iteration",
                        "description": _summarize_tool_calls(tool_calls),
                        "tool_names": [
                            tool_call.get("function", {}).get("name")
                            for tool_call in tool_calls
                            if tool_call.get("function", {}).get("name")
                        ],
                        "tool_call_ids": tool_call_ids,
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )

            except Exception as e:
                logger.error(f"ReAct 迭代 {iteration} 出错: {e}")
                yield ExecutionStreamEvent(
                    event="step_error",
                    data={
                        "step_id": step_id,
                        "step_type": "react_iteration",
                        "iteration": iteration,
                        "error": str(e),
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
                break

        if iteration >= max_iterations:
            yield ExecutionStreamEvent(
                event="step_complete",
                data={
                    "step_type": "max_iterations_reached",
                    "message": "达到最大迭代次数",
                    "timestamp": datetime.utcnow().isoformat()
                }
            )

        # 返回最终答案
        if not is_reflection_round:
            yield ExecutionStreamEvent(
                event="execution_complete",
                data={
                    "final_answer": final_answer or "未能生成答案",
                    "completion_type": "final_answer",
                    "timestamp": datetime.utcnow().isoformat()
                }
            )

    async def _execute_with_reflexion(
        self,
        input_text: str,
        context_vars: Dict[str, Any]
    ) -> AsyncGenerator[ExecutionStreamEvent, None]:
        """
        Reflexion 模式执行

        正确的 Reflexion 流程：
        1. 执行 ReAct 循环，得到初步答案
        2. 对答案进行反思评估
        3. 如果需要改进：将反思建议加入上下文，重新执行 ReAct 循环
        4. 重复 2-3，直到答案足够好或达到最大反思次数
        5. 最终输出：经过反思确认的答案（不是反思内容）
        """
        max_reflections = getattr(self.context.agent.planning_config, "max_steps", 3) or 3
        logger.info(f"Reflexion 模式：最大反思轮数={max_reflections}")

        current_answer = None

        for round_num in range(1, max_reflections + 1):
            logger.info(f"Reflexion 第 {round_num} 轮开始")

            # ═══════════════════════════════════════════════════════════
            # 第一步：执行 ReAct 循环，得到答案
            # ═══════════════════════════════════════════════════════════
            if round_num == 1:
                react_phase_step_id = f"react_phase_{round_num}"
                yield ExecutionStreamEvent(
                    event="step_start",
                    data={
                        "step_id": react_phase_step_id,
                        "step_type": "react_phase",
                        "name": "ReAct 推理",
                        "round": round_num,
                        "description": "执行思考-行动-观察循环",
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
            else:
                react_phase_step_id = f"react_improvement_{round_num}"
                yield ExecutionStreamEvent(
                    event="step_start",
                    data={
                        "step_id": react_phase_step_id,
                        "step_type": "react_improvement_phase",
                        "name": f"改进轮 {round_num} - ReAct 推理",
                        "round": round_num,
                        "description": "基于反思建议重新推理",
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )

            # 执行 ReAct 循环
            async for event in self._execute_react_loop(
                context_vars,
                is_reflection_round=(round_num > 1),
                round_num=round_num,
                reflexion_enabled=True
            ):
                # 捕获最终答案
                if event.event == "step_complete" and event.data.get("step_type") == "react_complete":
                    current_answer = event.data.get("final_answer")
                # 不转发 execution_complete 事件（因为还没真正完成）
                if event.event != "execution_complete":
                    yield event

            # ReAct 阶段完成
            yield ExecutionStreamEvent(
                event="step_complete",
                data={
                    "step_id": react_phase_step_id,
                    "step_type": "react_phase" if round_num == 1 else "react_improvement_phase",
                    "description": "ReAct 推理完成" if current_answer else "未能生成答案",
                    "timestamp": datetime.utcnow().isoformat()
                }
            )

            if not current_answer:
                logger.warning(f"Reflexion 第 {round_num} 轮：未能生成答案")
                yield ExecutionStreamEvent(
                    event="execution_complete",
                    data={
                        "final_answer": "抱歉，未能生成有效答案",
                        "completion_type": "final_answer",
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
                return

            # ═══════════════════════════════════════════════════════════
            # 第二步：对答案进行反思评估（内部过程，不显示给用户）
            # ═══════════════════════════════════════════════════════════
            reflection_step_id = f"reflection_eval_{round_num}"
            yield ExecutionStreamEvent(
                event="step_start",
                data={
                    "step_id": reflection_step_id,
                    "step_type": "reflection_evaluation",
                    "name": f"反思评估（第 {round_num} 轮）",
                    "round": round_num,
                    "description": "正在评估答案质量...",
                    "timestamp": datetime.utcnow().isoformat()
                }
            )

            reflection_prompt = f"""请简要评估以下答案：

【答案】
{current_answer}

【要求】
- 如果答案完整准确，只需回复："答案已经很好，无需改进"
- 如果需要改进，用1-2句话说明问题和改进方向

保持评估简洁。"""

            # 使用临时消息进行反思，不污染主对话历史
            temp_messages = self.context.memory_manager.messages.copy()
            temp_messages.append(Message(role="user", content=reflection_prompt))

            # 构建临时消息用于 LLM 调用
            # tool 消息转换为 user 消息，避免 LLM API 要求 tool_call_id
            messages_for_llm = []
            for msg in temp_messages:
                if msg.role == "tool":
                    messages_for_llm.append({
                        "role": "user",
                        "content": f"[{msg.name or '工具'} 执行结果]\n{msg.content}"
                    })
                else:
                    messages_for_llm.append({
                        "role": msg.role,
                        "content": msg.content
                    })

            llm_start = datetime.utcnow()
            response = await self._call_llm(messages_for_llm)
            llm_duration = int((datetime.utcnow() - llm_start).total_seconds() * 1000)
            # 不记录反思的 LLM 调用到正式记录中

            reflection = self._extract_response_content(response)

            # 使用内部事件记录反思内容（不是 llm_response）
            yield ExecutionStreamEvent(
                event="reflection_evaluation_result",
                data={
                    "step_type": "reflection_evaluation",
                    "round": round_num,
                    "evaluation": reflection,
                    "timestamp": datetime.utcnow().isoformat()
                }
            )

            logger.info(f"Reflexion 第 {round_num} 轮评估: {reflection[:100]}...")

            # 标记反思评估步骤完成
            need_improvement = not ("无需改进" in reflection or "已经很好" in reflection or "无需修改" in reflection or "不需要改进" in reflection)
            yield ExecutionStreamEvent(
                event="step_complete",
                data={
                    "step_id": reflection_step_id,
                    "step_type": "reflection_evaluation",
                    "round": round_num,
                    "description": "需要改进" if need_improvement else "答案已达标",
                    "timestamp": datetime.utcnow().isoformat()
                }
            )

            # ═══════════════════════════════════════════════════════════
            # 第三步：判断是否需要继续改进
            # ═══════════════════════════════════════════════════════════
            if not need_improvement:
                logger.info(f"Reflexion 第 {round_num} 轮：答案已达标，结束反思")
                completion_step_id = f"reflection_complete_{round_num}"
                yield ExecutionStreamEvent(
                    event="step_start",
                    data={
                        "step_id": completion_step_id,
                        "step_type": "reflection_complete",
                        "name": "反思完成",
                        "description": f"答案已达到要求（共 {round_num} 轮反思）",
                        "total_reflections": round_num,
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
                yield ExecutionStreamEvent(
                    event="step_complete",
                    data={
                        "step_id": completion_step_id,
                        "step_type": "reflection_complete",
                        "description": "答案质量符合要求，无需进一步改进",
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
                # 输出最终答案（注意：是答案本身，不是反思内容）
                yield ExecutionStreamEvent(
                    event="execution_complete",
                    data={
                        "final_answer": current_answer,
                        "total_reflections": round_num,
                        "completion_type": "final_answer",
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
                return

            # 如果不是最后一轮，准备进入下一轮改进
            if round_num < max_reflections:
                logger.info(f"Reflexion 第 {round_num} 轮：准备进入第 {round_num + 1} 轮改进")

                improvement_prompt = f"""【反思建议】
{reflection}

【任务】
请根据上述反思建议，重新回答用户的问题。你可以：
- 调用工具获取更多信息
- 补充缺失的细节
- 优化答案的表达

现在，请给出改进后的答案。"""

                self.context.memory_manager.add_message(Message(role="user", content=improvement_prompt, metadata={"type": "reflexion_improvement_prompt", "round": round_num}))
            else:
                # 达到最大反思轮数
                logger.info(f"Reflexion 达到最大轮数 {max_reflections}，结束反思")
                yield ExecutionStreamEvent(
                    event="step_complete",
                    data={
                        "step_type": "reflection_max_reached",
                        "message": f"达到最大反思轮数（{max_reflections} 轮）",
                        "total_reflections": max_reflections,
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
                # 输出当前最好的答案
                yield ExecutionStreamEvent(
                    event="execution_complete",
                    data={
                        "final_answer": current_answer,
                        "total_reflections": max_reflections,
                        "note": "已达到最大反思轮数，返回当前答案",
                        "completion_type": "final_answer",
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
                return


# 自动注册到策略注册表
register_strategy(AgentTemplate.REACT, ReactStrategy)
