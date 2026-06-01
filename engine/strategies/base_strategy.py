"""
执行策略基类

定义所有策略必须实现的接口，并提供 LLM 调用、工具执行、消息构建等共享功能。
策略模式将执行逻辑解耦，每种策略独立、可扩展。
"""
import asyncio
import json
import re
import uuid
from abc import ABC, abstractmethod
from typing import Dict, Any, AsyncGenerator, List
from datetime import datetime

from models.config_agent import ConfigAgent
from models.config_execution import ExecutionStep, ToolCallRecord, LLMCallRecord, ExecutionStreamEvent
from models.config_session import Message
from engine.memory import MemoryManager
from engine.context_assembler import ContextAssembler
from engine.external_skill_runtime import RUN_EXTERNAL_SKILL_SCRIPT_TOOL
from utils.logger import get_logger

logger = get_logger(__name__)


class ExecutionContext:
    """
    执行上下文，封装策略执行所需的全部资源与状态

    设计理念：
    - 上下文对象在策略间传递，避免重复传参
    - 所有策略共享同一上下文，确保状态一致
    - 便于单独测试和 mock
    """

    def __init__(
        self,
        agent: ConfigAgent,
        user_id: str,
        memory_manager: MemoryManager,
        llm_client: Any,
        tool_client: Any = None,
        scheduler_client: Any = None,
        builtin_file_tools: Any = None,  # ToolRegistry
        workspace_manager: Any = None,   # WorkspaceManager
        external_skill_runtime: Any = None,  # ExternalSkillRuntime
        kb_client: Any = None,
        db: Any = None
    ):
        # 核心资源
        self.agent = agent
        self.user_id = user_id
        self.memory_manager = memory_manager

        # 服务客户端
        self.llm_client = llm_client
        self.tool_client = tool_client
        self.scheduler_client = scheduler_client
        self.kb_client = kb_client
        self.db = db

        # 工作空间和内置工具
        self.builtin_file_tools = builtin_file_tools
        self.workspace_manager = workspace_manager
        self.external_skill_runtime = external_skill_runtime

        # 知识库工具（延迟初始化）
        self.kb_tool = None

        # A2A Peer Agent 工具（延迟加载）
        self.a2a_cards: List[Dict] = []
        self.a2a_metadata_map: Dict[str, Dict] = {}

        # 统计信息
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.total_tokens = 0
        self.total_iterations = 0

        # 执行记录
        self.steps: List[ExecutionStep] = []
        self.tool_calls: List[ToolCallRecord] = []
        self.llm_calls: List[LLMCallRecord] = []


class BaseExecutionStrategy(ABC):
    """
    执行策略基类

    所有具体策略必须继承此类并实现 execute() 方法。
    提供通用的 LLM 调用、工具执行、消息构建等共享功能。

    已实现的策略：
    - ReactStrategy:       ReAct 模式（推理 + 行动），可选 Reflexion 反思
    - PlanExecuteStrategy: 计划执行模式（先规划再执行）
    - CoTStrategy:         思维链模式（逐步推理）

    扩展新策略：
    1. 创建继承 BaseExecutionStrategy 的新类
    2. 在文件末尾调用 register_strategy() 注册
    3. 无需修改其他任何文件
    """

    def __init__(self, context: ExecutionContext):
        self.context = context

    @abstractmethod
    async def execute(
        self,
        input_text: str,
        session_memory: List[Message],
        context_vars: Dict[str, Any],
        session_id: str
    ) -> AsyncGenerator[ExecutionStreamEvent, None]:
        """
        执行智能体任务（流式）

        Args:
            input_text:     用户输入文本
            session_memory: 会话历史消息
            context_vars:   上下文变量（用于替换系统提示占位符）
            session_id:     会话 ID

        Yields:
            ExecutionStreamEvent: 执行过程中的流式事件
        """
        pass

    def get_statistics(self) -> Dict[str, Any]:
        """获取执行统计信息"""
        return {
            "total_tokens": self.context.total_tokens,
            "prompt_tokens": self.context.prompt_tokens,
            "completion_tokens": self.context.completion_tokens,
            "total_iterations": self.context.total_iterations,
            "steps_count": len(self.context.steps),
            "tool_calls_count": len(self.context.tool_calls),
            "successful_tool_calls": sum(1 for tc in self.context.tool_calls if tc.status == "success"),
            "failed_tool_calls": sum(1 for tc in self.context.tool_calls if tc.status == "failed"),
            "llm_calls_count": len(self.context.llm_calls),
            "average_llm_duration_ms": (
                sum(llm.duration_ms for llm in self.context.llm_calls) / len(self.context.llm_calls)
                if self.context.llm_calls else 0
            ),
            "average_tool_duration_ms": (
                sum(tc.duration_ms for tc in self.context.tool_calls) / len(self.context.tool_calls)
                if self.context.tool_calls else 0
            )
        }

    # =========================================================================
    # 共享辅助方法 — 所有策略可复用
    # =========================================================================

    async def _prepare_context(self, context_vars: Dict[str, Any], tools: List[Dict] = None) -> List[Dict]:
        """
        异步构建 LLM 上下文消息

        在 _build_messages 前先触发摘要（SUMMARY 策略），然后构建消息列表。
        其他策略此方法与直接调用 _build_messages 等价。

        Args:
            context_vars: 上下文变量
            tools:        工具定义列表

        Returns:
            符合 OpenAI Chat 格式的消息列表
        """
        await self.context.memory_manager.prepare_if_needed(
            llm_client=self.context.llm_client,
            llm_id=self.context.agent.llm_config.model_id
        )
        return self._build_messages(context_vars, tools=tools)

    async def _call_llm(self, messages: List[Dict]) -> Dict[str, Any]:
        """
        调用 LLM 接口

        Returns:
            LLM 原始响应（含 choices 和 usage）
        """
        response = await self.context.llm_client.chat(
            llm_id=self.context.agent.llm_config.model_id,
            messages=messages,
            user_id=self.context.user_id,
            temperature=self.context.agent.llm_config.temperature,
            max_tokens=self.context.agent.llm_config.max_tokens,
            stream=False,
            reasoning_effort=getattr(self.context.agent.llm_config, "reasoning_effort", None),
            thinking=getattr(self.context.agent.llm_config, "thinking", None),
            extra_body=getattr(self.context.agent.llm_config, "extra_body", None),
        )
        return response

    def _extract_response_content(self, response: Dict[str, Any]) -> str:
        """兼容不同 Provider 的非流式响应结构，尽量取到真实可展示内容。"""
        if not isinstance(response, dict):
            return ""

        choices = response.get("choices") or []
        if choices and isinstance(choices[0], dict):
            choice = choices[0]
            message = choice.get("message") or {}
            if isinstance(message, dict):
                for key in ("content", "text", "answer", "output_text"):
                    value = message.get(key)
                    if value:
                        return str(value)

                # 部分 reasoning 模型可能把可见文本放在较新的字段里。
                content_parts = message.get("content_parts")
                if isinstance(content_parts, list):
                    text = "\n".join(
                        str(part.get("text") or part.get("content") or "")
                        for part in content_parts
                        if isinstance(part, dict)
                    ).strip()
                    if text:
                        return text

                # 最后的兜底：避免 UI 显示“未能生成答案”，但不把纯推理当作优先答案。
                reasoning = message.get("reasoning_content")
                if reasoning:
                    return str(reasoning)

            for key in ("text", "content"):
                value = choice.get(key)
                if value:
                    return str(value)

        for key in ("content", "answer", "text", "output_text"):
            value = response.get(key)
            if value:
                return str(value)

        return ""

    def _content_to_text(self, content: Any) -> str:
        """从文本或多模态消息中提取文本部分，用于工具路由、计划提示等纯文本场景。"""
        if isinstance(content, list):
            parts = [
                str(item.get("text", ""))
                for item in content
                if isinstance(item, dict) and item.get("type") == "text"
            ]
            image_count = sum(
                1 for item in content
                if isinstance(item, dict) and item.get("type") in {"image_url", "input_image"}
            )
            text = "\n".join(part for part in parts if part).strip()
            if image_count:
                suffix = f"\n[用户随消息附带了 {image_count} 张图片]"
                return (text + suffix).strip() if text else suffix.strip()
            return text
        return str(content or "")

    def _record_llm_call(
        self,
        messages: List[Dict],
        response: Dict[str, Any],
        started_at: datetime,
        duration_ms: int
    ):
        """
        记录 LLM 调用并更新 token 统计

        Args:
            messages:    请求消息列表
            response:    LLM 响应
            started_at:  调用开始时间
            duration_ms: 调用耗时（毫秒）
        """
        usage = response.get("usage", {})
        prompt_tokens = usage.get("prompt_tokens", 0)
        completion_tokens = usage.get("completion_tokens", 0)
        total_tokens = usage.get("total_tokens", 0)

        # 更新全局 token 统计
        self.context.prompt_tokens += prompt_tokens
        self.context.completion_tokens += completion_tokens
        self.context.total_tokens += total_tokens

        # 记录 LLM 调用详情
        self.context.llm_calls.append(LLMCallRecord(
            model_name=self.context.agent.llm_config.model_name,
            messages=messages,
            response=response,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            started_at=started_at,
            completed_at=datetime.utcnow(),
            duration_ms=duration_ms,
            temperature=self.context.agent.llm_config.temperature,
            max_tokens=self.context.agent.llm_config.max_tokens,
            finish_reason=response.get("choices", [{}])[0].get("finish_reason")
        ))

    @staticmethod
    def _infer_schema_from_example(example_input: Dict[str, Any]) -> Dict[str, Any]:
        """从示例输入推断参数 schema"""
        if not example_input or not isinstance(example_input, dict):
            return {"type": "object", "properties": {}, "required": []}

        TYPE_MAP = {
            int: "integer", float: "number",
            bool: "boolean", str: "string",
            list: "array", dict: "object"
        }

        properties = {}
        for key, value in example_input.items():
            if isinstance(value, dict) and value.get("_file") is True:
                properties[key] = {
                    "type": "string",
                    "format": "binary",
                    "description": (
                        f"文件参数。填写会话工作空间中的文件名或相对路径，例如 "
                        f"\"{value.get('filename') or key}\" 或 "
                        f"\"subdir/{value.get('filename') or key}\"；不要伪造 _file_id。"
                    )
                }
                continue
            properties[key] = {
                "type": TYPE_MAP.get(type(value), "string"),
                "description": f"参考示例值: {value}"
            }

        return {
            "type": "object",
            "properties": properties,
            "required": list(example_input.keys())
        }

    @staticmethod
    def _build_tool_execution_spec(model_id: str, params_schema: Dict[str, Any] = None) -> Dict[str, Any]:
        return {
            "model_id": model_id,
            "parameters_schema": params_schema or {},
        }

    @staticmethod
    def _parse_tool_execution_spec(spec: Any) -> tuple[str, Dict[str, Any]]:
        if isinstance(spec, dict):
            return spec.get("model_id"), spec.get("parameters_schema") or {}
        return spec, {}

    async def _prepare_tools(self, user_input: str = None):
        """
        准备工具定义和执行映射（两阶段加载：先评估相关性，再加载工具）

        Args:
            user_input: 用户输入（用于工具库相关性评分）

        Returns:
            tuple:
                - tool_definitions:  工具描述列表（注入系统提示用）
                - tool_executor_map: function_name -> 执行规格映射（执行路由用）
        """
        tool_definitions = []
        tool_executor_map = {}

        # 工具调用模式为 "none" 时直接跳过所有工具加载
        if self.context.agent.tool_config.mode == "none":
            logger.info("工具调用模式为'不使用工具'，跳过工具加载")
            return [], {}

        # 单体模式不再加载远程“单个工具/工具库”；只保留本地通用 Skill 和可选内置工具。

        # 阶段 1：构建工具库元数据列表（内置工具库 + 外部工具库统一处理）
        library_metadatas = []

        # 内置工具库作为虚拟库参与元数据评分（library_item=None 标记）
        builtin_cfg = self.context.agent.tool_config
        builtin_web_search_enabled = bool(getattr(getattr(builtin_cfg, "web_search", None), "enabled", False))
        builtin_file_tools_enabled = bool(getattr(builtin_cfg, "enable_builtin_tools", False))
        if self.context.builtin_file_tools and self.context.builtin_file_tools.tool_count > 0:
            builtin_defs = self.context.builtin_file_tools.get_all_definitions()
            builtin_capabilities = []
            builtin_tags = []
            description_parts = []
            if builtin_file_tools_enabled:
                builtin_capabilities.extend([
                    "文件读取", "文件写入", "文件管理", "PDF提取", "Excel处理", "CSV处理", "压缩解压", "工作空间操作"
                ])
                builtin_tags.extend([
                    "文件", "file", "读取", "写入", "读", "写", "excel", "pdf", "csv", "word",
                    "txt", "markdown", "md", "压缩", "zip", "解压", "unzip", "工作空间", "workspace", "doc", "文档"
                ])
                description_parts.append(
                    "支持读写 Word、PDF、Excel、CSV、TXT、MD 等多种文件格式，提供文件压缩/解压缩（ZIP）、工作空间文件管理等功能。"
                )
            if builtin_web_search_enabled:
                builtin_capabilities.extend(["联网搜索", "网页提取", "搜索总结", "公开资料检索"])
                builtin_tags.extend(["联网", "web", "search", "搜索", "互联网", "网页", "浏览器", "资讯", "最新"])
                description_parts.append(
                    "支持通过 OrioSearch 进行联网搜索，可指定搜索引擎、提取网页正文并对搜索结果生成总结。"
                )
            library_metadatas.append({
                "library_item": None,
                "package": {"tools": builtin_defs},
                "name": "内置能力工具库",
                "description": " ".join(description_parts),
                "capabilities": builtin_capabilities,
                "tags": builtin_tags,
                "supports_file_tools": builtin_file_tools_enabled,
            })
            logger.debug(f"已注册内置能力工具库（{len(builtin_defs)} 个工具）")

        # 阶段 2：LLM 选择相关工具库（仅当工具总数超过阈值时）
        relevant_libraries = library_metadatas

        # 计算所有工具库的工具总数
        total_tool_count = sum(
            len(meta["package"].get("tools", []))
            for meta in library_metadatas
        )

        # 工具数量阈值：不超过 25 个时直接加载全部，跳过 LLM 筛选
        TOOL_COUNT_THRESHOLD = 25

        if total_tool_count <= TOOL_COUNT_THRESHOLD:
            logger.info(f"工具总数 {total_tool_count} <= {TOOL_COUNT_THRESHOLD}，跳过 LLM 筛选，直接加载全部工具库")
        elif user_input and len(library_metadatas) > 1:
            logger.info(f"工具总数 {total_tool_count} > {TOOL_COUNT_THRESHOLD}，启用 LLM 工具库筛选")
            relevant_libraries = await self._select_tool_libraries_with_llm(user_input, library_metadatas)

        # 阶段 3：加载完整工具定义
        for meta in relevant_libraries:
            try:
                tools_loaded = 0
                if meta["library_item"] is None:
                    # 内置工具库
                    for tool_ref in meta["package"]["tools"]:
                        tool_definitions.append({
                            "type": "function",
                            "function": {
                                "name": tool_ref["function_name"],
                                "description": tool_ref["description"],
                                "parameters": tool_ref["parameters_schema"]
                            }
                        })
                        tool_executor_map[tool_ref["function_name"]] = self._build_tool_execution_spec("__builtin__")
                        tools_loaded += 1
                else:
                    # 外部工具库
                    for tool_ref in meta["package"].get("tools", []):
                        params_schema = tool_ref.get("parameters_schema", {})
                        if not params_schema.get("properties") and tool_ref.get("example_input"):
                            params_schema = self._infer_schema_from_example(tool_ref["example_input"])

                        tool_def = {
                            "type": "function",
                            "function": {
                                "name": tool_ref["function_name"],
                                "description": tool_ref.get("description", ""),
                                "parameters": params_schema
                            }
                        }
                        if tool_ref.get("example_input"):
                            tool_def["example"] = tool_ref["example_input"]

                        tool_definitions.append(tool_def)
                        tools_loaded += 1
                        if tool_ref.get("model_id"):
                            tool_executor_map[tool_ref["function_name"]] = self._build_tool_execution_spec(
                                tool_ref["model_id"],
                                params_schema
                            )

                logger.debug(f"已从 {meta['name']} 加载 {tools_loaded} 个工具")
            except Exception as e:
                logger.error(f"加载工具库失败 [{meta.get('name', 'unknown')}]: {e}")

        kb_tool_count = 0

        external_skill_count = 0
        if self.context.external_skill_runtime:
            tool_definitions.append(self.context.external_skill_runtime.get_tool_definition())
            tool_executor_map[RUN_EXTERNAL_SKILL_SCRIPT_TOOL] = self._build_tool_execution_spec("__external_skill__")
            external_skill_count = 1

        a2a_count = 0

        builtin_count = sum(1 for v in tool_executor_map.values() if self._parse_tool_execution_spec(v)[0] == "__builtin__")
        logger.info(
            f"工具准备完成: 共 {len(tool_definitions)} 个"
            f"（内置: {builtin_count}, 知识库: {kb_tool_count}, 外部Skill: {external_skill_count}, A2A: {a2a_count}, 外部: {len(tool_definitions) - builtin_count - kb_tool_count - external_skill_count - a2a_count}）"
        )
        return tool_definitions, tool_executor_map

    async def _select_tool_libraries_with_llm(
        self,
        user_input: str,
        library_metadatas: List[Dict]
    ) -> List[Dict]:
        """
        使用 LLM 从工具库元数据中选择与用户任务相关的工具库

        Args:
            user_input:         用户输入
            library_metadatas:  工具库元数据列表

        Returns:
            筛选后的工具库元数据列表（未选中时返回全部）
        """
        # 构建工具库描述列表（包含 capabilities 和 tags）
        library_lines = []
        for i, meta in enumerate(library_metadatas, 1):
            desc_parts = [f"{i}. **{meta['name']}**", f"   描述：{meta['description']}"]

            # 添加能力列表
            if meta["capabilities"]:
                caps = "、".join(meta["capabilities"])
                desc_parts.append(f"   能力：{caps}")

            # 添加关键标签（用于匹配）
            if meta["tags"]:
                tags = "、".join(meta["tags"])
                desc_parts.append(f"   标签：{tags}")

            library_lines.append("\n".join(desc_parts))

        libraries_text = "\n\n".join(library_lines)

        selection_messages = [
            {
                "role": "system",
                "content": (
                    "你是工具路由助手。根据用户任务，选择需要的工具库。\n\n"
                    "【重要规则】\n"
                    "1. 任务通常需要多个工具库协作完成，宁可多选也不要漏选\n"
                    "2. 如果任务提到文件（如 .zip/.xlsx/.pdf/.txt 等），必须选择文件处理相关的工具库\n"
                    "3. 分析任务的完整流程：先做什么 → 再做什么 → 最后做什么\n"
                    "4. 例如「计算文件中的数据」需要：文件工具库（读取文件）+ 计算工具库（处理数据）\n\n"
                    "【返回格式】\n"
                    "只输出工具库编号，用逗号分隔（如：1,2,3）\n"
                    "如果确实没有合适的工具库，返回\"无\""
                )
            },
            {
                "role": "user",
                "content": f"可用工具库：\n{libraries_text}\n\n用户任务：{user_input}"
            }
        ]

        try:
            response = await self.context.llm_client.chat(
                llm_id=self.context.agent.llm_config.model_id,
                messages=selection_messages,
                user_id=self.context.user_id,
                temperature=0.0,
                max_tokens=64,
                stream=False
            )
            answer = self._extract_response_content(response).strip()
            logger.info(f"LLM 工具库选择结果: {answer!r}")

            if "无" in answer or not answer:
                logger.info("LLM 判断无需工具库")
                return []

            # 解析编号
            import re
            indices = [int(m) - 1 for m in re.findall(r'\d+', answer) if 1 <= int(m) <= len(library_metadatas)]
            if not indices:
                logger.warning("LLM 响应无法解析为编号，使用全部工具库")
                return library_metadatas

            selected = [library_metadatas[i] for i in indices]

            # 后处理：如果任务涉及文件但内置文件工具库未被选中，自动补充
            selected = self._ensure_file_tools_if_needed(user_input, selected, library_metadatas)

            logger.info(f"LLM 选择了 {len(selected)}/{len(library_metadatas)} 个工具库: {[m['name'] for m in selected]}")
            return selected

        except Exception as e:
            logger.warning(f"LLM 工具库选择失败，使用全部: {e}")
            return library_metadatas

    def _ensure_file_tools_if_needed(
        self,
        user_input: str,
        selected: List[Dict],
        all_libraries: List[Dict]
    ) -> List[Dict]:
        """
        确保文件相关任务包含内置文件工具库

        如果用户任务涉及文件操作，但内置文件工具库未被选中，则自动补充。

        Args:
            user_input: 用户输入
            selected: 已选中的工具库列表
            all_libraries: 所有可用工具库列表

        Returns:
            补充后的工具库列表
        """
        # 文件相关的关键词和扩展名
        file_indicators = [
            # 文件扩展名
            ".zip", ".rar", ".7z", ".tar", ".gz",
            ".xlsx", ".xls", ".csv",
            ".pdf", ".doc", ".docx",
            ".txt", ".md", ".json", ".xml",
            ".jpg", ".jpeg", ".png", ".gif",
            # 文件相关关键词
            "文件", "压缩包", "解压", "读取", "打开", "保存",
            "工作空间", "workspace", "[文件:", "上传"
        ]

        # 检查用户输入是否包含文件相关标识
        user_input_lower = user_input.lower()
        has_file_indicator = any(
            indicator.lower() in user_input_lower
            for indicator in file_indicators
        )

        if not has_file_indicator:
            return selected

        # 检查内置文件工具库是否已被选中
        builtin_selected = any(
            meta.get("library_item") is None and meta.get("supports_file_tools")
            for meta in selected
        )

        if builtin_selected:
            return selected

        # 查找内置文件工具库并添加
        builtin_library = next(
            (
                meta for meta in all_libraries
                if meta.get("library_item") is None and meta.get("supports_file_tools")
            ),
            None
        )

        if builtin_library:
            logger.info("检测到文件相关任务，自动补充内置文件工具库")
            return [builtin_library] + selected

        return selected

    async def _execute_tool_call(
        self,
        tool_call: Dict,
        tool_executor_map: Dict,
        step_id: str = None,
        iteration: int = None,
    ):
        """
        执行单个工具调用（async generator）

        当工具模式为 "manual" 时，执行前先发送 tool_call_pending_confirmation 事件，
        等待用户通过确认 API 提交决策；若用户拒绝或等待超时则取消本次调用。

        Yields:
            ExecutionStreamEvent: tool_call_start / tool_call_pending_confirmation /
                                  tool_call_confirmation_rejected / tool_call_complete /
                                  tool_call_error
        """
        from engine.confirmation_manager import ConfirmationManager, DEFAULT_TIMEOUT

        tool_call_id = str(uuid.uuid4())
        function_name = tool_call.get("function", {}).get("name", "")
        arguments_str = tool_call.get("function", {}).get("arguments", "{}")

        try:
            arguments = json.loads(arguments_str) if isinstance(arguments_str, str) else arguments_str
        except (json.JSONDecodeError, TypeError):
            arguments = {}
        if not isinstance(arguments, dict):
            arguments = {"value": arguments}

        tool_start = datetime.utcnow()
        event_context = {
            "tool_call_id": tool_call_id,
            "step_id": step_id,
            "iteration": iteration,
        }

        duplicate_call = self._find_recent_duplicate_tool_call(function_name, arguments)
        if duplicate_call:
            duplicate_status = getattr(duplicate_call, "status", "unknown")
            duplicate_error = getattr(duplicate_call, "error_message", None)
            duplicate_result = getattr(duplicate_call, "result", None)
            if duplicate_status == "success":
                message = (
                    f"重复工具调用已命中缓存：{function_name} 使用相同参数最近已经成功执行过。\n"
                    "请直接基于以下已有观察继续，不要再次原样调用。\n\n"
                    f"{self._summarize_tool_result_for_memory(function_name, duplicate_result)}"
                )
            else:
                message = self._build_tool_failure_observation(
                    function_name,
                    arguments,
                    duplicate_error or "同参数工具调用最近已经失败",
                    prefix="重复失败工具调用已拦截"
                )
            logger.warning(message)
            yield ExecutionStreamEvent(
                event="tool_call_error",
                data={"tool_name": function_name, "error": message, **event_context, "timestamp": datetime.utcnow().isoformat()}
            )
            self.context.memory_manager.add_message(Message(
                role="tool", name=function_name, content=message
            ))
            return

        # ── 手动确认模式：发送等待事件，挂起直到用户决策 ──────────────────────
        if self.context.agent.tool_config.mode == "manual":
            confirmation_id = str(uuid.uuid4())
            event = ConfirmationManager.create_pending(confirmation_id)

            yield ExecutionStreamEvent(
                event="tool_call_pending_confirmation",
                data={
                    "confirmation_id": confirmation_id,
                    "tool_name": function_name,
                    "arguments": arguments,
                    **event_context,
                    "timestamp": tool_start.isoformat()
                }
            )

            logger.info(f"工具 '{function_name}' 等待用户确认（confirmation_id={confirmation_id}，超时={DEFAULT_TIMEOUT}s）")
            try:
                await asyncio.wait_for(event.wait(), timeout=DEFAULT_TIMEOUT)
                logger.info(f"工具 '{function_name}' 已收到用户确认结果（confirmation_id={confirmation_id}）")
            except asyncio.TimeoutError:
                ConfirmationManager.cleanup(confirmation_id)
                logger.warning(f"工具 '{function_name}' 确认超时（{DEFAULT_TIMEOUT}s），已取消")
                yield ExecutionStreamEvent(
                    event="tool_call_error",
                    data={
                        "tool_name": function_name,
                        "error": f"确认超时（{DEFAULT_TIMEOUT}s），工具调用已取消",
                        **event_context,
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
                self.context.memory_manager.add_message(Message(
                    role="tool", name=function_name, content="工具调用被取消（确认超时）"
                ))
                return

            confirmed = ConfirmationManager.get_result(confirmation_id)
            ConfirmationManager.cleanup(confirmation_id)

            if not confirmed:
                logger.info(f"工具 '{function_name}' 被用户拒绝")
                yield ExecutionStreamEvent(
                    event="tool_call_confirmation_rejected",
                    data={
                        "tool_name": function_name,
                        "arguments": arguments,
                        **event_context,
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
                self.context.memory_manager.add_message(Message(
                    role="tool", name=function_name, content="工具调用被用户拒绝，请根据已有信息继续回答"
                ))
                return

        # ── 自动模式 / 手动确认通过：正常发送 tool_call_start 并执行 ──────────
        yield ExecutionStreamEvent(
            event="tool_call_start",
            data={"tool_name": function_name, "arguments": arguments, **event_context, "timestamp": tool_start.isoformat()}
        )

        max_retries = getattr(self.context.agent.execution_config, "max_retries", 0)
        result = None
        last_error = None
        model_id = None

        for attempt in range(max_retries + 1):
            try:
                model_id, params_schema = self._parse_tool_execution_spec(tool_executor_map.get(function_name))
                if not model_id:
                    raise Exception(f"工具 '{function_name}' 未找到对应的执行模型")

                if model_id == "__builtin__" and self.context.builtin_file_tools:
                    if not self.context.builtin_file_tools.has_tool(function_name):
                        raise Exception(f"内置工具 '{function_name}' 未注册")
                    result = self.context.builtin_file_tools.execute(function_name, arguments)
                elif model_id == "__kb_tool__" and self.context.kb_tool:
                    # 知识库工具执行
                    if not self.context.kb_tool.has_tool(function_name):
                        raise Exception(f"知识库工具 '{function_name}' 未注册")
                    result = await self.context.kb_tool.execute(function_name, arguments)
                elif model_id == "__external_skill__" and self.context.external_skill_runtime:
                    if function_name != RUN_EXTERNAL_SKILL_SCRIPT_TOOL:
                        raise Exception(f"外部 Skill 工具 '{function_name}' 未注册")
                    result = await self.context.external_skill_runtime.execute_script(arguments)
                else:
                    raise Exception(f"单体模式不支持远程工具 '{function_name}'，请改用本地通用 Skill")

                last_error = None
                break  # 成功，退出重试循环

            except Exception as e:
                last_error = e
                if attempt < max_retries:
                    logger.warning(f"工具 '{function_name}' 第 {attempt + 1} 次失败，重试: {e}")
                else:
                    logger.error(f"工具 '{function_name}' 执行失败（已重试 {max_retries} 次）: {e}")

        if last_error is not None:
            tool_duration = int((datetime.utcnow() - tool_start).total_seconds() * 1000)
            self.context.tool_calls.append(ToolCallRecord(
                tool_id=model_id or "",
                tool_name=function_name,
                function_name=function_name,
                parameters=arguments,
                result=None,
                status="failed",
                error_message=str(last_error),
                started_at=tool_start,
                completed_at=datetime.utcnow(),
                duration_ms=tool_duration,
                execution_id=tool_call_id,
            ))
            yield ExecutionStreamEvent(
                event="tool_call_error",
                data={"tool_name": function_name, "error": str(last_error), **event_context, "timestamp": datetime.utcnow().isoformat()}
            )
            self.context.memory_manager.add_message(Message(
                role="tool",
                name=function_name,
                content=self._build_tool_failure_observation(function_name, arguments, last_error)
            ))
        else:
            tool_duration = int((datetime.utcnow() - tool_start).total_seconds() * 1000)

            self.context.tool_calls.append(ToolCallRecord(
                tool_id=model_id,
                tool_name=function_name,
                function_name=function_name,
                parameters=arguments,
                result=result,
                status="success",
                started_at=tool_start,
                completed_at=datetime.utcnow(),
                duration_ms=tool_duration,
                execution_id=tool_call_id,
            ))

            yield ExecutionStreamEvent(
                event="tool_call_complete",
                data={"tool_name": function_name, "result": result, "duration_ms": tool_duration, **event_context, "timestamp": datetime.utcnow().isoformat()}
            )

            self.context.memory_manager.add_message(Message(
                role="tool",
                name=function_name,
                content=self._summarize_tool_result_for_memory(function_name, result)
            ))

    async def _process_file_parameters(
        self,
        model_id: str,
        inputs: Dict[str, Any],
        params_schema: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """
        处理文件参数。

        单体模式已经移除 Scheduler Service，远程模型工具不再受支持。

        文件参数识别规则：
        1. 参数值格式为 "<binary file: path>"
        2. 从 model 的 input_schema 中识别 format: "binary"

        Args:
            model_id: 模型ID
            inputs: 原始输入参数

        Returns:
            处理后的输入参数（文件参数包含 file_id）
        """
        from pathlib import Path

        # 如果没有工作空间管理器，直接返回原始参数
        if not self.context.workspace_manager:
            return inputs

        model_schema: Dict[str, Any] = {}

        merged_properties = {}
        if isinstance(model_schema.get("properties"), dict):
            merged_properties.update(model_schema.get("properties") or {})
        if isinstance((params_schema or {}).get("properties"), dict):
            merged_properties.update((params_schema or {}).get("properties") or {})

        file_param_names = {
            name
            for name, schema in merged_properties.items()
            if isinstance(schema, dict)
            and (
                schema.get("format") == "binary"
                or schema.get("contentMediaType")
                or schema.get("x-type") == "file"
            )
        }

        processed_inputs = {}
        workspace_dir = Path(self.context.workspace_manager.workspace_dir)

        for param_name, value in inputs.items():
            original_value = value
            if isinstance(value, dict) and value.get("_file") is True:
                if value.get("_file_id"):
                    processed_inputs[param_name] = value
                    continue
                filename = value.get("filename") or value.get("name")
                if not filename:
                    raise ValueError(
                        f"文件参数 '{param_name}' 缺少 _file_id，也没有 filename，无法定位文件"
                    )
                value = f"<binary file: {filename}>"
            elif (
                (
                    param_name in file_param_names
                    or self._is_likely_file_parameter(param_name, value)
                )
                and isinstance(value, str)
                and value
                and not (value.startswith("<binary file:") and value.endswith(">"))
            ):
                value = f"<binary file: {value}>"

            # 识别文件参数（格式: "<binary file: path>"）
            if isinstance(value, str) and value.startswith("<binary file:") and value.endswith(">"):
                # 提取文件路径
                file_path_str = value[14:-1].strip()
                file_path = self._resolve_workspace_file(workspace_dir, file_path_str)

                if file_path.exists():
                    file_content = file_path.read_bytes()

                    # 单体模式下保留 base64 数据，供本地工具或外部 Skill 消费。
                    import base64
                    processed_inputs[param_name] = {
                        "_file": True,
                        "filename": file_path.name,
                        "content_base64": base64.b64encode(file_content).decode("ascii"),
                        "size": len(file_content),
                    }
                    logger.info(f"文件参数 '{param_name}': {file_path.name} ({len(file_content)} 字节)")
                else:
                    available = self._format_available_workspace_files(workspace_dir)
                    raise FileNotFoundError(
                        f"文件不存在: {file_path_str}\n"
                        f"本轮参数 {param_name}={original_value!r} 被识别为文件参数。\n"
                        f"请先使用 list_workspace_files/get_file_info 确认可用路径，或改用以下工作空间路径之一：\n{available}"
                    )
            else:
                # 普通参数，直接传递
                processed_inputs[param_name] = value

        return processed_inputs

    def _format_user_input(self, input_text: str, context_vars: Dict[str, Any] = None) -> str:
        """
        应用 user_prompt_template 格式化用户输入

        支持的占位符:
        - {{input}}   → 用户原始输入
        - {{context}} → context_vars["context"]（如有）
        - {{变量名}}  → context_vars 中的其他变量

        多模态消息（非 str 类型）直接原样返回，不做模板替换。

        Args:
            input_text:   用户原始输入文本
            context_vars: 上下文变量

        Returns:
            格式化后的用户消息内容
        """
        # 多模态内容（列表/字典）不做模板处理
        if not isinstance(input_text, str):
            return input_text

        template = self.context.agent.prompt_config.user_prompt_template or "{{input}}"

        # 替换 {{input}}
        result = template.replace("{{input}}", input_text)

        # 替换 context_vars 中的其他占位符
        if context_vars:
            for key, value in context_vars.items():
                if not key.startswith("__"):  # 跳过内部变量
                    result = result.replace(f"{{{{{key}}}}}", str(value))

        return result

    def _build_messages(self, context_vars: Dict[str, Any] = None, tools: List[Dict] = None) -> List[Dict]:
        """
        构建 LLM 请求消息列表

        Args:
            context_vars: 上下文变量（替换系统提示中的 {{变量}} 占位符）
            tools:        工具定义列表（注入系统提示）

        Returns:
            符合 OpenAI Chat 格式的消息列表
        """
        return ContextAssembler(
            agent=self.context.agent,
            memory_manager=self.context.memory_manager,
            execution_context=self.context
        ).build_messages(context_vars=context_vars, tools=tools)

    def _find_recent_duplicate_tool_call(self, function_name: str, arguments: Dict[str, Any]):
        signature = self._tool_call_signature(function_name, arguments)
        for call in reversed(self.context.tool_calls[-8:]):
            if self._tool_call_signature(
                getattr(call, "function_name", None) or getattr(call, "tool_name", ""),
                getattr(call, "parameters", {}) or {}
            ) == signature:
                return call
        return None

    def _tool_call_signature(self, function_name: str, arguments: Dict[str, Any]) -> str:
        try:
            args_text = json.dumps(arguments or {}, ensure_ascii=False, sort_keys=True, default=str)
        except Exception:
            args_text = str(arguments)
        return f"{function_name}:{args_text}"

    def _is_likely_file_parameter(self, param_name: str, value: Any) -> bool:
        if not isinstance(value, str) or not value.strip():
            return False

        name = (param_name or "").lower()
        file_param_markers = [
            "file", "path", "image", "img", "photo", "picture", "front", "back",
            "upload", "archive", "document", "doc", "sheet", "excel", "csv", "pdf",
            "input_file", "attachment"
        ]
        file_extensions = [
            ".zip", ".rar", ".7z", ".tar", ".gz",
            ".xlsx", ".xls", ".csv", ".pdf", ".doc", ".docx",
            ".txt", ".md", ".json", ".xml",
            ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff"
        ]
        value_lower = value.strip().lower()
        has_file_extension = any(value_lower.endswith(ext) for ext in file_extensions)
        has_file_param_name = any(marker in name for marker in file_param_markers)
        return has_file_extension and (has_file_param_name or "/" in value or "\\" in value)

    def _resolve_workspace_file(self, workspace_dir, file_path_str: str):
        from pathlib import Path
        import glob

        workspace_dir = Path(workspace_dir)
        raw = (file_path_str or "").strip().strip("\"'")
        file_path = Path(raw)

        candidates = []
        if file_path.is_absolute():
            try:
                if file_path.resolve().is_relative_to(workspace_dir.resolve()):
                    candidates.append(file_path)
            except Exception:
                pass
        else:
            candidates.append(workspace_dir / file_path)

        basename = file_path.name
        if basename:
            candidates.extend(candidate for candidate in workspace_dir.rglob(basename) if candidate.is_file())

        stem = file_path.stem
        suffix = file_path.suffix
        if stem and suffix:
            candidates.extend(Path(match) for match in glob.glob(str(workspace_dir / "**" / f"{stem}-*{suffix}"), recursive=True))

        for candidate in candidates:
            try:
                if candidate.exists() and candidate.is_file():
                    logger.debug(f"文件自动匹配: {file_path_str} -> {candidate.relative_to(workspace_dir)}")
                    return candidate
            except Exception:
                continue

        return candidates[0] if candidates else workspace_dir / raw

    def _format_available_workspace_files(self, workspace_dir, limit: int = 40) -> str:
        from pathlib import Path

        root = Path(workspace_dir)
        if not root.exists():
            return "- 当前工作空间目录不存在或尚未初始化"

        lines = []
        try:
            for path in sorted(root.rglob("*")):
                if not path.is_file():
                    continue
                if any(part.startswith(".") for part in path.relative_to(root).parts):
                    continue
                lines.append(f"- {str(path.relative_to(root)).replace(chr(92), '/')}")
                if len(lines) >= limit:
                    break
        except Exception as exc:
            return f"- 工作空间文件索引读取失败: {exc}"

        return "\n".join(lines) if lines else "- 当前工作空间没有可用文件"

    def _build_tool_failure_observation(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        error: Any,
        prefix: str = "工具执行失败"
    ) -> str:
        error_text = str(error)
        error_lower = error_text.lower()
        if "file" in error_lower and ("not found" in error_lower or "不存在" in error_text):
            error_type = "FILE_NOT_FOUND"
            next_steps = [
                "先调用 list_workspace_files 或 get_file_info 确认可用文件路径。",
                "不要拼接 project_id/session_id；只使用工作空间相对路径。",
                "如果刚解压过文件，使用 extract_archive 返回的 extracted_files 路径。"
            ]
        elif "400" in error_text or "bad request" in error_lower:
            error_type = "HTTP_400_OR_BAD_REQUEST"
            next_steps = [
                "检查参数名和类型是否与工具 schema/example 一致。",
                "如果参数是图片/文档/压缩包，直接传工作空间相对路径，系统会自动上传为 file_id。",
                "必要时先调用 list_workspace_files 确认可用路径，再重新调用工具。"
            ]
        elif "timeout" in error_lower or "超时" in error_text:
            error_type = "TIMEOUT"
            next_steps = [
                "不要连续原样重试超时工具。",
                "检查输入值是否异常，必要时缩小输入或向用户说明工具暂时不可用。",
                "如果存在替代工具或可直接判断的结论，优先推进任务。"
            ]
        else:
            error_type = "UNKNOWN_TOOL_ERROR"
            next_steps = [
                "根据错误信息调整参数或换用更合适的工具。",
                "如果涉及文件，先核对工作空间文件索引。",
                "不要忽略该失败观察，也不要原样重复同一调用。"
            ]

        lines = [
            f"{prefix}: {tool_name}",
            f"失败类型: {error_type}",
            f"错误信息: {error_text}",
            "本次参数:",
            self._to_json(arguments),
            "建议下一步:",
        ]
        lines.extend(f"{idx}. {step}" for idx, step in enumerate(next_steps, 1))
        return "\n".join(lines)

    def _summarize_tool_result_for_memory(self, tool_name: str, result: Any) -> str:
        """
        生成写入对话记忆的工具观察。

        工具观察是当前轮次推理的事实来源，不做默认摘要或粗暴截断。
        现代长上下文模型宁可多吃一点 token，也不能丢掉 URL、文件路径、
        metadata、完整返回值这些后续推理可能依赖的关键细节。
        """
        try:
            return self._format_full_tool_observation(tool_name, result)
        except Exception:
            return f"工具 {tool_name} 执行完成，原始结果序列化失败，repr如下:\n{repr(result)}"

    def _summarize_tool_result(self, tool_name: str, result: Any) -> str:
        return self._format_full_tool_observation(tool_name, result)

    def _format_full_tool_observation(self, tool_name: str, result: Any) -> str:
        if isinstance(result, (dict, list)):
            payload = json.dumps(result, ensure_ascii=False, default=str, indent=2)
        else:
            payload = str(result)

        if isinstance(result, dict) and self._is_knowledge_base_result(result):
            header = [
                f"工具 {tool_name} 执行成功。",
                f"知识库: {result.get('knowledge_base', '')}",
                f"检索类型: {result.get('search_type', '')}",
                "以下为知识库检索完整原始结果。回答必须优先依据这些内容；URL、文件名、路径、metadata、chunk 内容不得省略或猜测。",
            ]
        else:
            header = [
                f"工具 {tool_name} 执行完成。",
                "以下为工具完整原始结果。除非用户明确要求概述，否则后续推理必须基于完整结果而不是摘要。",
            ]

        return "\n".join(header + [payload])

    def _is_knowledge_base_result(self, result: Any) -> bool:
        return (
            isinstance(result, dict)
            and result.get("knowledge_base")
            and result.get("search_type") in {"vector", "graph_local", "community", "graph_global"}
        )

    def _to_json(self, value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, default=str, indent=2)

    def _to_compact_json(self, value: Any, limit: int = None) -> str:
        # Backward-compatible name: tool observations no longer truncate by default.
        return self._to_json(value)

    async def _yield_response_chunks(
        self,
        content: str,
        *,
        step_type: str = None,
        step_id: str = None,
        iteration: int = None,
        is_internal: bool = False,
        chunk_size: int = 48,
    ):
        """
        Emit llm_response_chunk events for frontends that render incremental text.

        The upstream LLM service still returns one completed response today; this
        keeps the agent SSE contract ready for true provider streaming and makes
        debug/chat UI update progressively instead of waiting for the final event.
        """
        if not content or is_internal:
            return
        for offset in range(0, len(content), chunk_size):
            yield ExecutionStreamEvent(
                event="llm_response_chunk",
                data={
                    "content": content[offset:offset + chunk_size],
                    "delta": content[offset:offset + chunk_size],
                    "step_id": step_id,
                    "step_type": step_type,
                    "iteration": iteration,
                    "is_internal": is_internal,
                    "timestamp": datetime.utcnow().isoformat(),
                }
            )

    def _parse_tool_calls(self, content: str) -> List[Dict]:
        """
        从 LLM 文本响应中解析工具调用。

        解析优先级：
        1. fenced JSON block: ```json {"tool_calls": [...]} ```
        2. 纯 JSON 对象/数组
        3. XML-like: <tool_call>{...}</tool_call>
        4. 多行 TOOL_CALL: {...}
        5. 旧版单行 TOOL_CALL: {...}
        """
        if not content:
            return []

        parsed_calls = []
        seen = set()

        def add_call(raw_call: Any) -> None:
            normalized = self._normalize_tool_call(raw_call)
            if not normalized:
                return
            key = (
                normalized["function"]["name"],
                normalized["function"]["arguments"],
            )
            if key in seen:
                return
            seen.add(key)
            parsed_calls.append(normalized)

        for json_text in self._extract_fenced_json_blocks(content):
            for raw_call in self._extract_tool_call_objects(json_text):
                add_call(raw_call)

        for raw_call in self._extract_tool_call_objects(content.strip()):
            add_call(raw_call)

        for json_text in self._extract_xml_tool_call_payloads(content):
            for raw_call in self._extract_tool_call_objects(json_text):
                add_call(raw_call)

        for json_text in self._extract_embedded_json_tool_call_payloads(content):
            for raw_call in self._extract_tool_call_objects(json_text):
                add_call(raw_call)

        for json_text in self._extract_tool_call_payloads(content):
            for raw_call in self._extract_tool_call_objects(json_text):
                add_call(raw_call)

        for json_text in self._extract_json_like_tool_call_candidates(content):
            for raw_call in self._extract_tool_call_objects(json_text, allow_repair=True):
                add_call(raw_call)

        return parsed_calls

    def _get_finish_reason(self, response: Dict[str, Any]) -> str:
        if not isinstance(response, dict):
            return ""
        choices = response.get("choices") or []
        if choices and isinstance(choices[0], dict):
            choice = choices[0]
            finish_reason = choice.get("finish_reason")
            if finish_reason:
                return str(finish_reason)
            message = choice.get("message") or {}
            if isinstance(message, dict) and message.get("finish_reason"):
                return str(message.get("finish_reason"))
        return str(response.get("finish_reason") or "")

    def _is_incomplete_tool_call_intent(
        self,
        content: str,
        response: Dict[str, Any] = None,
        tools: List[Dict] = None,
    ) -> bool:
        """
        判断模型是否输出了未完成的工具调用意图。

        这类内容不能作为最终答案，否则会出现 UI 显示 tool_calls JSON、
        但实际工具没有执行的“假完成”。
        """
        text = (content or "").strip()
        if not text:
            return False

        finish_reason = (self._get_finish_reason(response or {}) or "").lower()
        if finish_reason in {"length", "max_tokens", "content_filter"}:
            return True

        lowered = text.lower()
        known_tool_names = set()
        for tool in tools or []:
            func = tool.get("function", {}) if isinstance(tool, dict) else {}
            name = func.get("name")
            if name:
                known_tool_names.add(str(name))

        has_tool_marker = (
            "tool_calls" in lowered
            or "tool_call" in lowered
            or "tool_name" in lowered
            or "arguments" in lowered and any(name in text for name in known_tool_names)
            or any(name in text for name in known_tool_names)
        )
        if not has_tool_marker:
            return False

        if self._parse_tool_calls(text):
            return False
        if self._has_unclosed_code_fence(text):
            return True
        if self._has_unbalanced_json_delimiters(text):
            return True

        tail = text.rstrip()
        risky_tails = ("[", "{", ",", ":", "\"arguments\"", "\"tool_calls\"", "```", "]")
        if tail.endswith(risky_tails):
            return True

        return "tool_calls" in lowered or "tool_call" in lowered

    def _normalize_tool_call(self, raw_call: Any) -> Dict:
        if not isinstance(raw_call, dict):
            return {}

        if "function" in raw_call and isinstance(raw_call.get("function"), dict):
            function = raw_call["function"]
            name = function.get("name") or raw_call.get("name")
            arguments = function.get("arguments", {})
        else:
            name = raw_call.get("name") or raw_call.get("tool_name")
            arguments = raw_call.get("arguments", {})

        if not name:
            return {}

        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except json.JSONDecodeError:
                arguments = {"value": arguments}
        elif arguments is None:
            arguments = {}

        return {
            "function": {
                "name": str(name),
                "arguments": json.dumps(arguments, ensure_ascii=False)
            }
        }

    def _extract_fenced_json_blocks(self, content: str) -> List[str]:
        payloads = []
        pattern = re.compile(r"```(?:json|JSON)?\s*([\s\S]*?)\s*```", re.MULTILINE)
        for match in pattern.finditer(content or ""):
            payload = (match.group(1) or "").strip()
            if payload:
                payloads.append(payload)

        # 模型偶尔会开 ```json 但被截断/忘记闭合，仍然应尝试解析内部 JSON。
        open_fence = re.search(r"```(?:json|JSON)?\s*([\s\S]*)$", content or "", re.MULTILINE)
        if open_fence and not payloads:
            payload = (open_fence.group(1) or "").strip()
            if payload:
                payloads.append(payload)
        return payloads

    def _extract_tool_call_objects(self, text: str, allow_repair: bool = False) -> List[Any]:
        parsed = self._try_parse_json(text)
        if parsed is None and allow_repair:
            parsed = self._try_parse_json(self._repair_json_suffix(text))
        if parsed is None:
            return []

        if isinstance(parsed, dict):
            if isinstance(parsed.get("tool_calls"), list):
                return parsed["tool_calls"]
            if parsed.get("name") or parsed.get("tool_name") or parsed.get("function"):
                return [parsed]
        if isinstance(parsed, list):
            return parsed
        return []

    def _extract_json_like_tool_call_candidates(self, content: str) -> List[str]:
        text = (content or "").strip()
        if not text:
            return []

        candidates = []
        for marker in ("tool_calls", "tool_call", "run_external_skill_script"):
            for match in re.finditer(re.escape(marker), text):
                marker_idx = match.start()
                starts = [idx for idx in (text.rfind("{", 0, marker_idx), text.rfind("[", 0, marker_idx)) if idx >= 0]
                if starts:
                    candidate = text[min(starts):].strip()
                    if candidate:
                        candidates.append(candidate)

        if text.startswith(("{", "[")):
            candidates.append(text)

        # 去重并去掉尾部未闭合的 markdown fence。
        unique = []
        seen = set()
        for candidate in candidates:
            candidate = re.sub(r"\s*```\s*$", "", candidate).strip()
            if candidate and candidate not in seen:
                seen.add(candidate)
                unique.append(candidate)
        return unique

    def _extract_embedded_json_tool_call_payloads(self, content: str) -> List[str]:
        """
        从自然语言里提取多个并列的 JSON 工具调用块。

        有些模型会输出：
        一段解释
        {"tool_calls": [...]}
        {"tool_calls": [...]}

        这种内容整体不是合法 JSON，但每个块都应该被执行。
        """
        text = content or ""
        payloads = []
        idx = 0
        while idx < len(text):
            if text[idx] not in "{[":
                idx += 1
                continue

            payload, end = self._extract_balanced_json(text, idx)
            if not payload:
                idx += 1
                continue

            lowered = payload.lower()
            if (
                "tool_calls" in lowered
                or "tool_call" in lowered
                or "run_external_skill_script" in payload
                or '"name"' in lowered and '"arguments"' in lowered
            ):
                payloads.append(payload)
            idx = max(end, idx + 1)

        unique = []
        seen = set()
        for payload in payloads:
            if payload not in seen:
                seen.add(payload)
                unique.append(payload)
        return unique

    def _extract_xml_tool_call_payloads(self, content: str) -> List[str]:
        payloads = []
        pattern = re.compile(r"<tool_call>\s*([\s\S]*?)\s*</tool_call>", re.IGNORECASE)
        for match in pattern.finditer(content or ""):
            payload = (match.group(1) or "").strip()
            if payload:
                payloads.append(payload)
        return payloads

    def _extract_tool_call_payloads(self, content: str) -> List[str]:
        payloads = []
        marker = "TOOL_CALL:"
        search_from = 0

        while True:
            marker_idx = content.find(marker, search_from)
            if marker_idx < 0:
                break

            start = marker_idx + len(marker)
            while start < len(content) and content[start].isspace():
                start += 1

            payload, end = self._extract_balanced_json(content, start)
            if payload:
                payloads.append(payload)
                search_from = end
            else:
                line_end = content.find("\n", start)
                if line_end < 0:
                    line_end = len(content)
                payloads.append(content[start:line_end].strip())
                search_from = line_end

        return payloads

    def _extract_balanced_json(self, text: str, start: int) -> tuple:
        if start >= len(text) or text[start] not in "{[":
            return "", start

        opening = text[start]
        closing = "}" if opening == "{" else "]"
        stack = [closing]
        in_string = False
        escape = False

        for idx in range(start + 1, len(text)):
            char = text[idx]
            if escape:
                escape = False
                continue
            if char == "\\" and in_string:
                escape = True
                continue
            if char == '"':
                in_string = not in_string
                continue
            if in_string:
                continue
            if char in "{[":
                stack.append("}" if char == "{" else "]")
                continue
            if stack and char == stack[-1]:
                stack.pop()
                if not stack:
                    return text[start:idx + 1].strip(), idx + 1

        return "", start

    def _repair_json_suffix(self, text: str) -> str:
        """补齐少量尾部括号缺失的 JSON，主要用于恢复被截断的 tool_calls。"""
        if not text:
            return text

        candidate = re.sub(r"^\s*```(?:json|JSON)?\s*", "", text.strip())
        candidate = re.sub(r"\s*```\s*$", "", candidate).strip()

        start_candidates = [idx for idx in (candidate.find("{"), candidate.find("[")) if idx >= 0]
        if start_candidates:
            candidate = candidate[min(start_candidates):].strip()

        stack = []
        in_string = False
        escape = False

        for char in candidate:
            if escape:
                escape = False
                continue
            if char == "\\" and in_string:
                escape = True
                continue
            if char == '"':
                in_string = not in_string
                continue
            if in_string:
                continue
            if char in "{[":
                stack.append("}" if char == "{" else "]")
            elif char in "}]":
                if stack and char == stack[-1]:
                    stack.pop()
                else:
                    return candidate

        if in_string:
            candidate += '"'
        while stack:
            candidate += stack.pop()
        return candidate

    def _has_unclosed_code_fence(self, text: str) -> bool:
        return (text or "").count("```") % 2 == 1

    def _has_unbalanced_json_delimiters(self, text: str) -> bool:
        stack = []
        in_string = False
        escape = False
        started = False

        for char in text or "":
            if escape:
                escape = False
                continue
            if char == "\\" and in_string:
                escape = True
                continue
            if char == '"':
                in_string = not in_string
                continue
            if in_string:
                continue
            if char in "{[":
                started = True
                stack.append("}" if char == "{" else "]")
            elif char in "}]":
                if stack and char == stack[-1]:
                    stack.pop()
                elif started:
                    return True

        return bool(stack) or in_string

    def _try_parse_json(self, text: str) -> Any:
        try:
            return json.loads(text)
        except (json.JSONDecodeError, TypeError):
            return None
