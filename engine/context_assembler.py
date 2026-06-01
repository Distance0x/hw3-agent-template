"""
Context assembler for config agents.

Centralizes prompt assembly so system prompt, tools, few-shot examples and memory
share one budget instead of being appended independently.
"""
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine.memory.utils import estimate_tokens


class ContextAssembler:
    """Build OpenAI-compatible messages with a large-context-first policy."""

    DEFAULT_PROMPT_BUDGET = int(os.getenv("AGENT_PROMPT_BUDGET_TOKENS", "900000"))
    TOOL_BUDGET = int(os.getenv("AGENT_TOOL_CONTEXT_BUDGET_TOKENS", "260000"))
    FEW_SHOT_BUDGET = int(os.getenv("AGENT_FEW_SHOT_CONTEXT_BUDGET_TOKENS", "120000"))
    RUNTIME_STATE_BUDGET = int(os.getenv("AGENT_RUNTIME_CONTEXT_BUDGET_TOKENS", "180000"))
    EXTERNAL_SKILL_BUDGET = int(os.getenv("AGENT_SKILL_CONTEXT_BUDGET_TOKENS", "180000"))
    MAX_SINGLE_MESSAGE_TOKENS = int(os.getenv("AGENT_MAX_SINGLE_MESSAGE_TOKENS", "260000"))
    WORKSPACE_FILE_INDEX_LIMIT = int(os.getenv("AGENT_WORKSPACE_FILE_INDEX_LIMIT", "2000"))

    def __init__(self, agent: Any, memory_manager: Any, execution_context: Optional[Any] = None):
        self.agent = agent
        self.memory_manager = memory_manager
        self.execution_context = execution_context

    def build_messages(self, context_vars: Dict[str, Any] = None, tools: List[Dict] = None) -> List[Dict]:
        context_vars = context_vars or {}
        system_prompt = self._build_system_prompt(context_vars, tools or [])
        messages = [{"role": "system", "content": system_prompt}]

        budget = self._prompt_budget()
        used = self._messages_tokens(messages)
        remaining = max(0, budget - used)

        memory_messages = self._build_memory_messages()
        messages.extend(self._fit_messages(memory_messages, remaining))
        return messages

    def _build_system_prompt(self, context_vars: Dict[str, Any], tools: List[Dict]) -> str:
        system_prompt = self.agent.prompt_config.system_prompt or "你是一个有帮助的智能体助手。"
        for key, value in context_vars.items():
            system_prompt = system_prompt.replace(f"{{{{{key}}}}}", str(value))

        sections = [system_prompt]
        operating_contract = self._build_operating_contract()
        if operating_contract:
            sections.append(operating_contract)
        workspace_files_section = self._build_workspace_files_section(context_vars)
        if workspace_files_section:
            sections.append(workspace_files_section)
        runtime_state_section = self._build_runtime_state_section()
        if runtime_state_section:
            sections.append(runtime_state_section)
        external_skills_section = self._build_external_skills_section(context_vars)
        if external_skills_section:
            sections.append(external_skills_section)
        if tools:
            sections.append(self._build_tools_section(tools))
        else:
            sections.append("注意：当前没有可用工具，请直接回答用户问题，不要尝试调用任何工具。")

        few_shot_section = self._build_few_shot_section()
        if few_shot_section:
            sections.append(few_shot_section)

        return "\n\n".join(section for section in sections if section)

    def _build_operating_contract(self) -> str:
        return (
            "---\n"
            "执行准则：\n"
            "- 先利用已知上下文和最近工具结果推进任务，不要因为不确定就重复调用同一工具。\n"
            "- 如果一个工具以同一参数失败，下一步必须改变参数、换工具、列出文件核对，或向用户说明阻塞；不要原样重试。\n"
            "- 文件路径必须来自工作空间文件索引、解压/列目录结果或工具返回结果；不要凭空拼接 project_id/session_id 前缀。\n"
            "- 工具 example、参数 schema、Skill 说明都是强约束；调用前优先对照 example 的字段名、类型和值格式。\n"
            "- 工具返回 success=false、HTTP 4xx、文件不存在、超时等都视为已观察到的事实，需要纳入后续决策。\n"
            "- 能用一次工具完成的事情不要拆成多次；读文件前优先确认文件列表，调用 API 文件参数时直接传工作空间相对路径。\n"
            "---"
        )

    def _build_tools_section(self, tools: List[Dict]) -> str:
        tools_desc = "---\n可用工具列表：\n"
        for tool in tools:
            func = tool.get("function", {})
            tools_desc += f"\n- **{func.get('name', '')}**: {func.get('description', '')}\n"
            params = func.get("parameters", {})
            if params.get("properties"):
                tools_desc += "  参数:\n"
                for pname, pinfo in params["properties"].items():
                    file_hint = " [文件参数：填写工作空间相对路径，系统会自动上传]" if self._is_file_schema(pinfo) else ""
                    enum_hint = f" 可选值: {json.dumps(pinfo.get('enum'), ensure_ascii=False)}" if pinfo.get("enum") else ""
                    default_hint = f" 默认: {pinfo.get('default')}" if pinfo.get("default") is not None else ""
                    tools_desc += (
                        f"    - {pname} ({pinfo.get('type', 'any')}): "
                        f"{pinfo.get('description', '')}{file_hint}{enum_hint}{default_hint}\n"
                    )
            required = params.get("required") or []
            if required:
                tools_desc += f"  必填参数: {', '.join(required)}\n"
            if tool.get("example"):
                tools_desc += "  示例参数（非常重要，优先照这个字段结构调用）:\n"
                tools_desc += f"  {json.dumps(tool['example'], ensure_ascii=False, indent=2)}\n"

        tools_desc += "\n如果需要调用工具，只输出一个 JSON 代码块，不要混入解释文字，不要使用 XML 标签：\n"
        tools_desc += "```json\n"
        tools_desc += '{\n  "tool_calls": [\n    {\n      "name": "工具名称",\n      "arguments": {"参数名": "参数值"}\n    }\n  ]\n}\n'
        tools_desc += "```\n"
        tools_desc += "参数中的换行、Markdown、代码块内容必须作为 JSON 字符串转义，不要把参数内容拆到 JSON 代码块外。\n"
        tools_desc += "如果某个参数是文件参数，请直接传会话工作空间中的文件名或相对路径，例如 \"report.txt\" 或 \"test_data/input.csv\"；不要伪造 _file_id，不要传绝对路径。\n"
        tools_desc += "\n兼容旧格式（系统可解析，但你不要主动使用）：\n"
        tools_desc += 'TOOL_CALL: {"name": "工具名称", "arguments": {"参数名": "参数值"}}\n'
        tools_desc += '<tool_call>{"name": "工具名称", "arguments": {"参数名": "参数值"}}</tool_call>\n'
        tools_desc += "\n如果不需要调用工具，直接输出最终答案，不要输出 JSON 代码块。\n"
        tools_desc += "\n【重要：工具调用顺序规则】\n"
        tools_desc += "1. 在有数据依赖的情况下，每次回复只调用一个工具，等待结果后再决定下一步\n"
        tools_desc += "2. 文件操作必须分步进行：先解压/列出文件，等待结果，再使用返回的实际路径进行后续操作\n"
        tools_desc += "3. 不要假设文件路径，必须使用工具返回的确切路径\n"
        tools_desc += "4. 如果工具失败，下一轮必须基于失败类型修正参数、检查文件、换工具或说明阻塞，不要原样重试\n"
        tools_desc += "5. 只有当多个工具之间完全无数据依赖时才可以同时调用\n"
        tools_desc += "\n工具执行完成后你会收到结果，然后继续分析。如果不需要调用工具，直接给出最终答案。\n---"
        return tools_desc

    def _build_workspace_files_section(self, context_vars: Dict[str, Any]) -> str:
        workspace_files = list(context_vars.get("__workspace_files__") or [])
        workspace_files.extend(self._snapshot_workspace_files(limit=self.WORKSPACE_FILE_INDEX_LIMIT))
        if not workspace_files:
            return ""

        section = ["---", "当前会话工作空间文件索引（这些路径可直接用于工具文件参数）："]
        seen_paths = set()
        for file_info in workspace_files:
            display_name = (
                file_info.get("filename")
                or file_info.get("display_name")
                or file_info.get("unique_filename")
                or "unknown"
            )
            relative_path = file_info.get("unique_filename") or display_name
            relative_path = file_info.get("path") or file_info.get("relative_path") or relative_path
            if relative_path in seen_paths:
                continue
            seen_paths.add(relative_path)
            size = file_info.get("file_size")
            if size is None:
                size = file_info.get("size")
            mime_type = file_info.get("mime_type") or "unknown"
            size_text = f", {size} bytes" if size is not None else ""
            suffix = Path(str(relative_path)).suffix or Path(str(display_name)).suffix or "unknown"
            aliases = [display_name]
            if display_name != relative_path:
                aliases.append(relative_path)
            alias_text = f", 别名: {', '.join(dict.fromkeys(str(alias) for alias in aliases))}"
            section.append(f"- {display_name}\n  可用路径: {relative_path}\n  类型: {mime_type}, 扩展名: {suffix}{size_text}{alias_text}")

        section.append("调用需要文件的工具时，只使用“可用路径”；如果目标文件不在索引里，先调用 list_workspace_files 或 get_file_info，不要猜路径。")
        section.append("---")
        return "\n".join(section)

    def _snapshot_workspace_files(self, limit: int = 80) -> List[Dict[str, Any]]:
        ctx = self.execution_context
        workspace_manager = getattr(ctx, "workspace_manager", None) if ctx else None
        workspace_dir = getattr(workspace_manager, "workspace_dir", None)
        if not workspace_dir:
            return []

        root = Path(workspace_dir)
        if not root.exists():
            return []

        files: List[Dict[str, Any]] = []
        try:
            for path in sorted(root.rglob("*")):
                if not path.is_file():
                    continue
                if any(part.startswith(".") for part in path.relative_to(root).parts):
                    continue
                stat = path.stat()
                files.append({
                    "filename": path.name,
                    "path": str(path.relative_to(root)).replace("\\", "/"),
                    "size": stat.st_size,
                })
                if len(files) >= limit:
                    break
        except Exception:
            return []
        return files

    def _build_runtime_state_section(self) -> str:
        ctx = self.execution_context
        if not ctx:
            return ""

        lines = ["---", "本轮任务运行状态（用于避免重复和丢上下文）："]
        if getattr(ctx, "total_iterations", 0):
            lines.append(f"- 当前推理轮次: {ctx.total_iterations}")

        tool_calls = list(getattr(ctx, "tool_calls", []) or [])
        if tool_calls:
            lines.append("- 已执行工具调用：")
            for call in tool_calls:
                args = self._safe_json(getattr(call, "parameters", {}))
                status = getattr(call, "status", "unknown")
                name = getattr(call, "function_name", None) or getattr(call, "tool_name", "unknown")
                detail = ""
                if status != "success" and getattr(call, "error_message", None):
                    detail = f"，错误: {getattr(call, 'error_message')}"
                lines.append(f"  - {name}({args}) -> {status}{detail}")

            signatures = [
                f"{getattr(call, 'function_name', getattr(call, 'tool_name', ''))}:{self._safe_json(getattr(call, 'parameters', {}))}"
                for call in tool_calls
            ]
            repeated = [sig for sig, count in Counter(signatures).items() if count >= 2]
            if repeated:
                lines.append("- 重复调用警告：以下工具参数已重复执行过，除非有新证据，否则不要继续原样调用：")
                for sig in repeated:
                    lines.append(f"  - {sig}")

        recent_tool_messages = [
            msg for msg in getattr(self.memory_manager, "messages", [])
            if getattr(msg, "role", None) == "tool"
        ]
        if recent_tool_messages:
            lines.append("- 最近工具观察：")
            for msg in recent_tool_messages:
                name = getattr(msg, "name", None) or "工具"
                content = str(getattr(msg, "content", "") or "")
                lines.append(f"  - {name}:\n{self._indent(content, 4)}")

        lines.append("下一步应基于上面的状态继续推进；不要忽略失败结果，也不要原样重复失败调用。")
        lines.append("---")
        return "\n".join(lines)

    def _build_external_skills_section(self, context_vars: Dict[str, Any]) -> str:
        external_skills = context_vars.get("__external_skills__") or []
        if not external_skills:
            return ""

        section = ["---", "当前已加载的外部通用 Skills："]
        for skill in external_skills:
            name = skill.get("display_name") or skill.get("name") or skill.get("skill_id")
            version = skill.get("version") or "unknown"
            rel_path = skill.get("relative_path") or ""
            if skill.get("error"):
                section.append(f"- {name} (加载失败: {skill.get('error')})")
                continue
            section.append(f"- {name} v{version} (目录: {rel_path})")
            if skill.get("description"):
                section.append(f"  描述: {skill.get('description')}")
            skill_md = str(skill.get("skill_md") or "")
            if skill_md:
                section.append(f"  SKILL.md 完整内容:\n{skill_md}")
            files = skill.get("files") or []
            if files:
                sample_files = ", ".join(item.get("path", "") for item in files)
                section.append(f"  文件: {sample_files}")

        section.append("需要使用外部 Skill 时，优先遵循对应 SKILL.md；其文件已在工作空间 .skills 目录中。")
        section.append("如需运行 Skill 脚本，可调用 run_external_skill_script，并传入 skill_name 与相对脚本路径。")
        section.append("---")
        return "\n".join(section)

    def _build_few_shot_section(self) -> str:
        examples = self.agent.prompt_config.few_shot_examples or []
        if not examples:
            return ""

        section = "---\n以下是示例对话，供参考：\n"
        for i, example in enumerate(examples, 1):
            section += f"\n【示例 {i}】\n用户：{example.user}\n助手：{example.assistant}\n"
        section += "---"
        return section

    def _build_memory_messages(self) -> List[Dict]:
        messages: List[Dict] = []
        for msg in self.memory_manager.get_context_for_llm():
            if msg.role == "tool":
                messages.append({
                    "role": "user",
                    "content": f"[{msg.name or '工具'} 执行结果]\n{msg.content}"
                })
            else:
                messages.append({"role": msg.role, "content": msg.content})
        return messages

    def _fit_messages(self, messages: List[Dict], budget: int) -> List[Dict]:
        # 大上下文优先：当前轮上下文、工具观察、知识库/搜索结果都必须完整进入模型。
        # 真正的小上下文兼容应通过上游模型配置/环境变量处理，而不是在这里粗暴摘要。
        return messages

    def _prompt_budget(self) -> int:
        cfg = getattr(self.agent, "memory_config", None)
        if cfg and getattr(cfg, "strategy", None) == "hierarchical_file":
            return max(self.DEFAULT_PROMPT_BUDGET, cfg.hierarchical_memory_budget_tokens + 9000)
        if cfg and getattr(cfg, "strategy", None) == "buffer":
            return max(8000, cfg.max_tokens + 7000)
        return self.DEFAULT_PROMPT_BUDGET

    def _trim_text(self, text: Any, max_tokens: int) -> str:
        return str(text or "")

    def _trim_multimodal_content(self, content: List[Dict[str, Any]], max_tokens: int) -> List[Dict[str, Any]]:
        """
        裁剪多模态消息时只裁剪文本块，图片块原样保留。

        LLM Vision API 依赖 content=list[parts] 的结构；一旦转成字符串，
        图片就会从真实输入降级成普通文本。
        """
        if not self._is_multimodal_content(content):
            return content

        remaining = max_tokens
        trimmed: List[Dict[str, Any]] = []
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text":
                text = item.get("text", "")
                text_budget = max(80, remaining)
                trimmed_text = self._trim_text(text, text_budget)
                trimmed.append({**item, "text": trimmed_text})
                remaining -= estimate_tokens(trimmed_text)
            else:
                trimmed.append(item)
                remaining -= 512 if item.get("type") == "image_url" else 64
        return trimmed

    def _is_multimodal_content(self, content: Any) -> bool:
        return isinstance(content, list) and any(
            isinstance(item, dict) and item.get("type") in {"text", "image_url", "input_image"}
            for item in content
        )

    def _extract_text_from_content(self, content: Any) -> str:
        if isinstance(content, list):
            parts = [
                str(item.get("text", ""))
                for item in content
                if isinstance(item, dict) and item.get("type") == "text"
            ]
            return "\n".join(part for part in parts if part)
        return str(content or "")

    def _count_images(self, content: Any) -> int:
        if not isinstance(content, list):
            return 0
        return sum(
            1 for item in content
            if isinstance(item, dict) and item.get("type") in {"image_url", "input_image"}
        )

    def _safe_json(self, value: Any, limit: int = None) -> str:
        try:
            text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        except Exception:
            text = str(value)
        if limit is not None and len(text) > limit:
            return text[:limit].rstrip() + "..."
        return text

    def _is_file_schema(self, schema: Any) -> bool:
        return isinstance(schema, dict) and (
            schema.get("format") == "binary"
            or schema.get("contentMediaType")
            or schema.get("x-type") == "file"
            or "文件" in str(schema.get("description", ""))
        )

    def _indent(self, text: str, spaces: int = 2) -> str:
        prefix = " " * spaces
        return "\n".join(prefix + line if line else line for line in str(text or "").splitlines())

    def _message_tokens(self, msg: Dict[str, Any]) -> int:
        content = msg.get("content", "")
        if self._is_multimodal_content(content):
            return estimate_tokens(self._extract_text_from_content(content)) + self._count_images(content) * 512 + 6
        return estimate_tokens(content) + 6

    def _messages_tokens(self, messages: List[Dict[str, Any]]) -> int:
        return sum(self._message_tokens(msg) for msg in messages)
