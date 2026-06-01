"""
Plan-and-Execute 执行策略

分两阶段执行：
1. 规划阶段：LLM 分析任务并生成详细的子任务计划
2. 执行阶段：按计划逐步执行，支持工具调用

内部提示词（planning_prompt / execution_prompt）仅作为临时消息传给 LLM，
不写入 memory_manager，避免它们以用户消息的形式出现在会话历史中。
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

STEP_ID_PLANNING = "plan_execute_planning"
STEP_ID_EXECUTION = "plan_execute_execution"
COMPLETION_MARKER = "## ✅ 任务完成"


class PlanExecuteStrategy(BaseExecutionStrategy):
    """
    Plan-and-Execute 策略

    执行流程：
    1. 规划阶段：LLM 生成含子任务列表和所需工具的执行计划
    2. 执行阶段：按计划循环执行，支持 TOOL_CALL 工具调用
    """

    async def execute(
        self,
        input_text: str,
        session_memory: List[Message],
        context_vars: Dict[str, Any],
        session_id: str
    ) -> AsyncGenerator[ExecutionStreamEvent, None]:
        """执行 Plan-and-Execute 策略"""
        self.context.memory_manager.load_session_memory(session_memory or [])

        # 支持多模态消息（Vision）
        user_content = context_vars.get("__message_content__", input_text) if context_vars else input_text
        # 应用 user_prompt_template（多模态内容不做模板处理）
        if isinstance(user_content, str):
            user_content = self._format_user_input(user_content, context_vars)
        self.context.memory_manager.add_message(Message(role="user", content=user_content))
        logger.info("Plan-and-Execute 策略启动")

        # ── 规划阶段 ──────────────────────────────────────────────────────────
        yield ExecutionStreamEvent(
            event="step_start",
            data={
                "step_id": STEP_ID_PLANNING,
                "step_type": "planning",
                "name": "制定执行计划",
                "timestamp": datetime.utcnow().isoformat()
            }
        )

        planning_prompt = f"""请为以下任务制定详细的执行计划。

【用户任务】
{input_text}

【输出要求】
请严格按照系统提示中的「规划阶段 - 输出格式」输出你的计划，包括：
1. 任务分析（目标、复杂度、关键要素）
2. 子任务列表（编号、名称、说明）
3. 所需工具（工具名称、用途）

计划要具体、可执行，每个子任务要有明确的产出。"""

        # planning_prompt 作为临时消息传给 LLM，不写入记忆，避免显示为用户消息
        messages = await self._prepare_context(context_vars)
        messages.append({"role": "user", "content": planning_prompt})

        llm_start = datetime.utcnow()
        response = await self._call_llm(messages)
        llm_duration = int((datetime.utcnow() - llm_start).total_seconds() * 1000)
        self._record_llm_call(messages, response, llm_start, llm_duration)

        plan = self._extract_response_content(response)
        # 规划结果写入记忆，供执行阶段 LLM 参考
        self.context.memory_manager.add_message(Message(role="assistant", content=plan, metadata={"type": "planning"}))

        # 规划响应标记为内部，前端跳过主内容更新，只展示在步骤里
        yield ExecutionStreamEvent(
            event="llm_response",
            data={
                "step_type": "planning",
                "content": plan,
                "is_internal": True,
                "timestamp": datetime.utcnow().isoformat()
            }
        )
        logger.debug(f"规划完成，计划长度: {len(plan)} 字符")

        yield ExecutionStreamEvent(
            event="step_complete",
            data={
                "step_id": STEP_ID_PLANNING,
                "step_type": "planning",
                "description": "计划已制定，开始执行",
                "timestamp": datetime.utcnow().isoformat()
            }
        )

        # ── 执行阶段 ──────────────────────────────────────────────────────────
        yield ExecutionStreamEvent(
            event="step_start",
            data={
                "step_id": STEP_ID_EXECUTION,
                "step_type": "execution",
                "name": "执行任务",
                "timestamp": datetime.utcnow().isoformat()
            }
        )

        execution_prompt = """现在请按照上述计划逐个执行子任务。

【执行要求】
1. 严格按照系统提示中的「执行阶段 - 输出格式」输出
2. 每次只执行一个子任务
3. 对每个子任务：
   - 先输出 "## 🔨 执行子任务 [N]: [任务名称]"
   - 说明为什么执行这个步骤
   - 如需工具，使用 TOOL_CALL 格式调用
   - 总结本步骤的执行结果
4. 所有子任务完成后，输出 "## ✅ 任务完成" 部分

开始执行第一个子任务。"""

        tool_definitions, tool_executor_map = await self._prepare_tools(user_input=input_text)
        max_iterations = self.context.agent.tool_config.max_iterations
        iteration = 0
        # execution_prompt 仅在第一次迭代作为临时消息追加，不写入记忆
        first_iteration = True

        while iteration < max_iterations:
            iteration += 1
            self.context.total_iterations = iteration
            logger.info(f"Plan-and-Execute 执行迭代 {iteration}/{max_iterations}")

            messages = await self._prepare_context(context_vars, tools=tool_definitions or None)
            if first_iteration:
                messages.append({"role": "user", "content": execution_prompt})
                first_iteration = False

            llm_start = datetime.utcnow()
            response = await self._call_llm(messages)
            llm_duration = int((datetime.utcnow() - llm_start).total_seconds() * 1000)
            self._record_llm_call(messages, response, llm_start, llm_duration)

            content = self._extract_response_content(response)
            tool_calls = self._parse_tool_calls(content) if tool_definitions else []

            if not tool_calls:
                is_complete = COMPLETION_MARKER in (content or "")
                if is_complete:
                    async for chunk_event in self._yield_response_chunks(
                        content,
                        step_type="execution",
                        iteration=iteration,
                        is_internal=False,
                    ):
                        yield chunk_event
                    # 所有子任务完成：is_internal=False，前端将此内容设为主显示
                    yield ExecutionStreamEvent(
                        event="llm_response",
                        data={
                            "step_type": "execution",
                            "iteration": iteration,
                            "content": content,
                            "has_tool_calls": False,
                            "is_internal": False,
                            "timestamp": datetime.utcnow().isoformat()
                        }
                    )
                    self.context.memory_manager.add_message(Message(role="assistant", content=content or "", metadata={"type": "final"}))
                    yield ExecutionStreamEvent(
                        event="step_complete",
                        data={
                            "step_id": STEP_ID_EXECUTION,
                            "step_type": "plan_and_execute_complete",
                            "description": "任务执行完成",
                            "final_answer": content,
                            "total_iterations": iteration,
                            "timestamp": datetime.utcnow().isoformat()
                        }
                    )
                    break
                else:
                    # 单个子任务完成，无工具调用，继续下一个子任务
                    yield ExecutionStreamEvent(
                        event="llm_response",
                        data={
                            "step_type": "execution",
                            "iteration": iteration,
                            "content": content,
                            "has_tool_calls": False,
                            "is_internal": True,
                            "timestamp": datetime.utcnow().isoformat()
                        }
                    )
                    self.context.memory_manager.add_message(Message(role="assistant", content=content or "", metadata={"type": "subtask"}))
                    logger.debug(f"子任务执行中（迭代 {iteration}），继续下一个子任务")
            else:
                # 中间迭代（含工具调用）：is_internal=True，只展示在步骤里
                yield ExecutionStreamEvent(
                    event="llm_response",
                    data={
                        "step_type": "execution",
                        "iteration": iteration,
                        "content": content,
                        "has_tool_calls": True,
                        "is_internal": True,
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
                self.context.memory_manager.add_message(Message(role="assistant", content=content or "", metadata={"type": "subtask"}))

                for tool_call in tool_calls:
                    async for event in self._execute_tool_call(tool_call, tool_executor_map, step_id=STEP_ID_EXECUTION, iteration=iteration):
                        yield event

        if iteration >= max_iterations:
            yield ExecutionStreamEvent(
                event="step_complete",
                data={
                    "step_id": STEP_ID_EXECUTION,
                    "step_type": "max_iterations_reached",
                    "description": f"达到最大迭代次数（{max_iterations}）",
                    "timestamp": datetime.utcnow().isoformat()
                }
            )


# 自动注册到策略注册表
register_strategy(AgentTemplate.PLAN_AND_EXECUTE, PlanExecuteStrategy)

