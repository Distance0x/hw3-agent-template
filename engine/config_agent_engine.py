"""
配置式智能体执行引擎
Config Agent Execution Engine

通过策略模式将执行逻辑解耦到独立策略文件：
  engine/strategies/react_strategy.py         — ReAct + 可选 Reflexion
  engine/strategies/plan_execute_strategy.py  — Plan-and-Execute
  engine/strategies/cot_strategy.py           — Chain-of-Thought

职责：初始化执行环境（workspace、工具、内存），选择策略并委托执行。
"""
import uuid
from datetime import datetime
from typing import AsyncIterator, Dict, Any, List, Optional

from models.config_agent import ConfigAgent
from models.config_execution import ExecutionStreamEvent
from models.config_session import Message
from engine.llm_client import DirectLLMClient
from engine.memory import MemoryManager
from engine.strategies import get_strategy, ExecutionContext
from builtin_tools import create_builtin_tools
from engine.external_skill_runtime import ExternalSkillRuntime


class ConfigAgentExecutor:
    """
    配置式智能体执行器

    职责：
    - 初始化 Memory、Workspace、BuiltinTools 等执行环境
    - 根据模板类型选择并委托执行策略
    - 对外提供统计信息和记忆查询接口

    执行逻辑分布在各策略文件中：
    - ReactStrategy:       engine/strategies/react_strategy.py
    - PlanExecuteStrategy: engine/strategies/plan_execute_strategy.py
    - CoTStrategy:         engine/strategies/cot_strategy.py
    """

    def __init__(self, agent: ConfigAgent, user_id: str, db=None):
        self.agent = agent
        self.user_id = user_id
        self.db = db

        # 单体模式：只保留直接 LLM 调用，不再依赖远程服务客户端。
        self.llm_client = DirectLLMClient()

        # Memory Manager
        self.memory_manager = MemoryManager(
            strategy=agent.memory_config.strategy,
            config=agent.memory_config
        )

        # 执行上下文（工作空间和内置工具延迟初始化）
        self._context: Optional[ExecutionContext] = None

    def _build_context(
        self,
        builtin_file_tools=None,
        workspace_manager=None,
        external_skill_runtime=None
    ) -> ExecutionContext:
        """构建执行上下文，汇总所有依赖"""
        return ExecutionContext(
            agent=self.agent,
            user_id=self.user_id,
            memory_manager=self.memory_manager,
            llm_client=self.llm_client,
            tool_client=None,
            scheduler_client=None,
            builtin_file_tools=builtin_file_tools,
            workspace_manager=workspace_manager,
            external_skill_runtime=external_skill_runtime,
            kb_client=None,
            db=self.db
        )

    async def execute_stream(
        self,
        input_text: str,
        session_memory: List[Message] = None,
        context: Dict[str, Any] = None,
        session_id: str = None
    ) -> AsyncIterator[ExecutionStreamEvent]:
        """
        流式执行智能体

        根据模板类型选择对应的执行策略并委托执行。

        Args:
            input_text:     用户输入文本
            session_memory: 历史会话消息
            context:        上下文变量（用于替换系统提示占位符）
            session_id:     会话 ID（用于 workspace 初始化）

        Yields:
            ExecutionStreamEvent: 执行过程中的流式事件
        """
        start_time = datetime.utcnow()
        execution_id = str(uuid.uuid4())

        exec_cfg = self.agent.execution_config
        timeout_sec = exec_cfg.timeout
        error_handling = exec_cfg.error_handling
        fallback_response = exec_cfg.fallback_response

        try:
            # 初始化工作空间。外部工具的文件参数也依赖 workspace，不只内置文件工具依赖。
            workspace_manager = None
            builtin_file_tools = None
            external_skill_runtime = None
            external_skills_context = []
            web_search_enabled = bool(
                getattr(getattr(self.agent.tool_config, "web_search", None), "enabled", False)
            )
            if session_id:
                from engine.workspace_manager import WorkspaceManager
                workspace_manager = WorkspaceManager(
                    agent_id=self.agent.id,
                    session_id=session_id
                )
                workspace_manager.init_workspace()
                self.memory_manager.set_runtime_context(
                    agent_id=self.agent.id,
                    session_id=session_id,
                    workspace_base_dir=WorkspaceManager.BASE_DIR
                )
                if self.agent.tool_config.enable_builtin_tools or web_search_enabled:
                    builtin_file_tools = create_builtin_tools(
                        str(workspace_manager.workspace_dir),
                        self.agent.tool_config,
                    )
                skill_runtime = ExternalSkillRuntime(workspace_manager.workspace_dir)
                external_skills_context = await skill_runtime.sync_local(self.agent)
                if any(not item.get("error") for item in external_skills_context):
                    external_skill_runtime = skill_runtime
            elif web_search_enabled:
                builtin_file_tools = create_builtin_tools(".", self.agent.tool_config)

            context = context or {}
            if external_skills_context:
                context["__external_skills__"] = external_skills_context

            # 构建执行上下文
            self._context = self._build_context(builtin_file_tools, workspace_manager, external_skill_runtime)

            yield ExecutionStreamEvent(
                event="execution_start",
                data={
                    "execution_id": execution_id,
                    "agent_id": self.agent.id,
                    "template": self.agent.template,
                    "timestamp": start_time.isoformat()
                }
            )

            # 选择策略并执行（带超时检测）
            strategy = get_strategy(self.agent.template, self._context)
            deadline = start_time.timestamp() + timeout_sec
            async for event in strategy.execute(input_text, session_memory or [], context, session_id):
                yield event
                if datetime.utcnow().timestamp() > deadline:
                    raise TimeoutError(f"执行超时（超过 {timeout_sec}s）")

            await self.memory_manager.finalize_if_needed()

            # 执行完成事件
            duration_ms = int((datetime.utcnow() - start_time).total_seconds() * 1000)
            yield ExecutionStreamEvent(
                event="execution_complete",
                data={
                    "execution_id": execution_id,
                    "total_tokens": self._context.total_tokens,
                    "total_iterations": self._context.total_iterations,
                    "duration_ms": duration_ms,
                    "steps_count": len(self._context.steps),
                    "tool_calls_count": len(self._context.tool_calls),
                    "completion_type": "statistics",
                    "timestamp": datetime.utcnow().isoformat()
                }
            )

        except Exception as e:
            duration_ms = int((datetime.utcnow() - start_time).total_seconds() * 1000)

            if error_handling == "fallback" and fallback_response:
                # 兜底回复模式：返回预设回复而非错误
                yield ExecutionStreamEvent(
                    event="llm_response",
                    data={"content": fallback_response, "is_fallback": True, "timestamp": datetime.utcnow().isoformat()}
                )
                yield ExecutionStreamEvent(
                    event="execution_complete",
                    data={
                        "execution_id": execution_id,
                        "duration_ms": duration_ms,
                        "is_fallback": True,
                        "completion_type": "statistics",
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
            else:
                yield ExecutionStreamEvent(
                    event="execution_error",
                    data={
                        "execution_id": execution_id,
                        "error": str(e),
                        "error_type": type(e).__name__,
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )

    # =========================================================================
    # 兼容属性 — 透传到执行上下文，保持 API 层的直接访问方式
    # =========================================================================

    @property
    def prompt_tokens(self) -> int:
        return self._context.prompt_tokens if self._context else 0

    @property
    def completion_tokens(self) -> int:
        return self._context.completion_tokens if self._context else 0

    @property
    def total_tokens(self) -> int:
        return self._context.total_tokens if self._context else 0

    @property
    def total_iterations(self) -> int:
        return self._context.total_iterations if self._context else 0

    @property
    def steps(self):
        return self._context.steps if self._context else []

    @property
    def tool_calls(self):
        return self._context.tool_calls if self._context else []

    @property
    def llm_calls(self):
        return self._context.llm_calls if self._context else []

    def get_memory(self) -> List[Message]:
        """获取当前会话记忆"""
        return self.memory_manager.messages

    def get_statistics(self) -> Dict[str, Any]:
        """获取执行统计信息"""
        if not self._context:
            return {
                "total_tokens": 0, "prompt_tokens": 0, "completion_tokens": 0,
                "total_iterations": 0, "steps_count": 0,
                "tool_calls_count": 0, "successful_tool_calls": 0, "failed_tool_calls": 0,
                "llm_calls_count": 0, "average_llm_duration_ms": 0, "average_tool_duration_ms": 0
            }

        return {
            "total_tokens": self._context.total_tokens,
            "prompt_tokens": self._context.prompt_tokens,
            "completion_tokens": self._context.completion_tokens,
            "total_iterations": self._context.total_iterations,
            "steps_count": len(self._context.steps),
            "tool_calls_count": len(self._context.tool_calls),
            "successful_tool_calls": sum(1 for tc in self._context.tool_calls if tc.status == "success"),
            "failed_tool_calls": sum(1 for tc in self._context.tool_calls if tc.status == "failed"),
            "llm_calls_count": len(self._context.llm_calls),
            "average_llm_duration_ms": (
                sum(llm.duration_ms for llm in self._context.llm_calls) / len(self._context.llm_calls)
                if self._context.llm_calls else 0
            ),
            "average_tool_duration_ms": (
                sum(tc.duration_ms for tc in self._context.tool_calls) / len(self._context.tool_calls)
                if self._context.tool_calls else 0
            )
        }
