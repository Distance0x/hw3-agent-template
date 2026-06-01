"""
A2A (Agent-to-Agent) Tools Converter
将 A2A Agent Cards 转换为可调用的工具定义
"""

import httpx
import json
import re
import uuid
from typing import Dict, Any, List, Optional
from datetime import datetime


class A2AToolsConverter:
    """将A2A Agent Cards转换为工具调用格式"""

    @staticmethod
    def _safe_tool_name(value: str) -> str:
        safe = re.sub(r"[^a-zA-Z0-9_]", "_", str(value or "").strip())
        safe = re.sub(r"_+", "_", safe).strip("_")
        if not safe:
            safe = "agent"
        if safe[0].isdigit():
            safe = f"agent_{safe}"
        return safe[:48]

    @staticmethod
    def card_to_tool_definitions(card_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        将单个Agent Card转换为工具定义列表

        每个skill会被转换为一个工具定义
        """
        tools = []

        agent_name = card_data.get("name", "Unknown Agent")
        agent_url = card_data.get("url", "")
        agent_desc = card_data.get("description", "")
        skills = card_data.get("skills", [])

        # URL可以为空，执行时通过服务发现获取
        # 单体模式需要在卡片中显式提供 agent_url。

        # 为每个skill创建一个工具定义
        for skill in skills:
            skill_id = skill.get("id", f"{agent_name.lower().replace(' ', '_')}_skill")
            skill_name = skill.get("name", agent_name)
            skill_desc = skill.get("description", agent_desc)
            skill_tags = skill.get("tags", [])
            skill_examples = skill.get("examples", [])
            tool_func_name = f"call_agent_{A2AToolsConverter._safe_tool_name(skill_id)}"

            # 构造工具定义（OpenAI Function Calling格式）
            tool_def = {
                "type": "function",
                "function": {
                    "name": tool_func_name,
                    "description": (
                        f"{skill_desc}\n\n"
                        f"目标Agent: {agent_name}\n"
                        f"适合场景: 当任务需要该Agent的专长、知识库、工具或独立判断时调用。"
                        f"不要把文件名塞进query后假设对方能读到文件；需要传文件时使用 workspace_files。\n"
                        f"可用标签: {', '.join(skill_tags)}\n"
                        f"示例: {', '.join(str(item) for item in skill_examples)}"
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": f"要发送给 {skill_name} 的查询或请求内容"
                            },
                            "context": {
                                "type": "object",
                                "description": "可选的上下文信息（如操作类型、参数等）",
                                "additionalProperties": True
                            },
                            "files": {
                                "type": "array",
                                "description": "可选的文件列表（用于传递文件给目标Agent，base64编码）",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "name": {"type": "string"},
                                        "content": {"type": "string", "description": "文件内容（base64编码）"},
                                        "mime_type": {"type": "string"}
                                    }
                                }
                            },
                            "workspace_files": {
                                "type": "array",
                                "description": "要传输的工作空间文件列表。优先传前端显示的相对路径，例如 data.csv、reports/a.pdf、images/front.jpg；系统会从当前工作空间读取并传给目标Agent。",
                                "items": {"type": "string"}
                            },
                            "use_shared_session": {
                                "type": "boolean",
                                "description": "是否使用共享会话（true=复用当前session，false=创建新session）",
                                "default": False
                            }
                        },
                        "required": ["query"]
                    }
                },
                # 存储额外的元数据用于实际调用
                "_a2a_metadata": {
                    "agent_name": agent_name,
                    "agent_url": agent_url,
                    "skill_id": skill_id,
                    "tool_name": tool_func_name,
                    "skill_name": skill_name,
                    "capabilities": card_data.get("capabilities", {}),
                    "authentication": card_data.get("authentication", {"schemes": ["None"]})
                }
            }

            tools.append(tool_def)

        return tools

    @staticmethod
    def cards_to_tools(cards: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        将多个Agent Cards转换为工具定义列表
        """
        all_tools = []
        for card in cards:
            card_data = card.get("card_data", card)
            tools = A2AToolsConverter.card_to_tool_definitions(card_data)
            all_tools.extend(tools)
        return all_tools

    @staticmethod
    def generate_a2a_system_prompt(cards: List[Dict[str, Any]]) -> str:
        """
        生成A2A系统提示，让LLM知道有哪些Peer Agents可用
        """
        if not cards:
            return ""

        prompt_parts = [
            "\n\n=== 🤝 可用的Peer Agents (Agent-to-Agent) ===",
            "你可以调用以下独立的智能体Agent来协助完成任务。每个Agent都有独立的能力和专长。",
            "",
            "**调用规则**:",
            "1. 使用下面列出的工具函数名（call_agent_xxx）来调用Agent",
            "2. 每个调用支持以下参数:",
            "   - query (必需): 要发送给Agent的查询内容",
            "   - context (可选): 上下文信息（JSON对象）",
            "   - files (可选): base64编码的文件列表",
            "   - workspace_files (可选): 工作空间文件名列表，会自动传输到目标Agent",
            "   - use_shared_session (可选): true=复用当前会话，false=独立会话",
            "3. Agent会返回独立的分析和回答，你需要整合到你的回答中",
            "",
            "**文件传输说明**:",
            "• 使用 workspace_files 参数可以将本地工作空间的文件传输到目标Agent",
            "• 例如: workspace_files: [\"data.csv\", \"image.jpg\"]",
            "• 传输后，目标Agent可以在其工作空间中访问这些文件",
            ""
        ]

        for idx, card in enumerate(cards, 1):
            card_data = card.get("card_data", card)
            agent_name = card_data.get("name", "Unknown Agent")
            agent_desc = card_data.get("description", "")
            skills = card_data.get("skills", [])

            prompt_parts.append(f"**{idx}. {agent_name}**")
            prompt_parts.append(f"   服务名称: {agent_name}")
            if agent_desc:
                prompt_parts.append(f"   Agent描述: {agent_desc}")

            if skills:
                prompt_parts.append(f"   提供的能力:")
                for skill in skills:
                    skill_id = skill.get("id", "")
                    skill_name = skill.get("name", "")
                    skill_desc = skill.get("description", "")
                    skill_tags = skill.get("tags", [])
                    skill_examples = skill.get("examples", [])

                    # 明确告诉LLM实际的工具函数名
                    tool_func_name = f"call_agent_{A2AToolsConverter._safe_tool_name(skill_id)}"

                    prompt_parts.append(f"   • {skill_name}")
                    prompt_parts.append(f"     工具名: {tool_func_name}")
                    prompt_parts.append(f"     描述: {skill_desc}")
                    if skill_tags:
                        prompt_parts.append(f"     标签: {', '.join(skill_tags)}")
                    if skill_examples:
                        prompt_parts.append(f"     示例: {skill_examples[0]}")

            prompt_parts.append("")  # 空行分隔

        prompt_parts.append("**使用示例**:")
        prompt_parts.append('TOOL_CALL: {"name": "call_agent_xxx", "arguments": {"query": "你的问题", "context": {"key": "value"}}}')
        prompt_parts.append("")
        prompt_parts.append("**注意事项**:")
        prompt_parts.append("• 这些Agent是独立运行的智能体，有自己的知识和能力")
        prompt_parts.append("• 调用后会返回Agent的完整回答，你需要提取关键信息并整合到自己的回答中")
        prompt_parts.append("• 如果需要让对方读取当前工作空间文件，优先使用workspace_files参数，传相对路径，不要只在query里写文件名")
        prompt_parts.append("• 如果希望Agent记住之前的对话，设置use_shared_session=true\n")

        return "\n".join(prompt_parts)


class A2AToolExecutor:
    """执行A2A工具调用"""

    @staticmethod
    async def execute(
        tool_name: str,
        arguments: Dict[str, Any],
        metadata: Dict[str, Any],
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        workspace_dir: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        执行A2A工具调用

        Args:
            tool_name: 工具名称
            arguments: 调用参数（包含query等）
            metadata: A2A元数据（包含agent_url等）
            session_id: 会话ID（可选）
            user_id: 用户ID（可选，用于目标agent的会话记录关联）
            workspace_dir: 工作空间目录（可选，用于读取workspace_files）

        Returns:
            调用结果
        """
        agent_url = metadata.get("agent_url", "")
        agent_name = metadata.get("agent_name", "Unknown Agent")
        capabilities = metadata.get("capabilities", {})

        if not agent_url:
            return {
                "error": f"单体模式已移除服务发现，请为 Agent {agent_name} 显式配置 URL",
                "agent_name": agent_name,
                "status": "missing_agent_url"
            }

        # 构造请求
        query = arguments.get("query", "")
        context = arguments.get("context", {})
        files = arguments.get("files", [])
        workspace_files = arguments.get("workspace_files", [])
        use_shared_session = arguments.get("use_shared_session", False)

        # 会话管理：共享会话 or 独立会话
        if use_shared_session and session_id:
            target_session_id = session_id  # 复用当前session
        else:
            target_session_id = f"a2a_{uuid.uuid4().hex}"  # 独立session

        # 处理 workspace_files：从本地工作空间传输文件到目标 Agent
        transferred_files = []
        if workspace_files and workspace_dir:
            import os
            import base64
            from pathlib import Path

            print(f"📁 准备传输 {len(workspace_files)} 个工作空间文件到 {agent_name}")

            for filename in workspace_files:
                try:
                    # 构建完整路径
                    clean_name = str(filename).replace("\\", "/").lstrip("/")
                    parts = Path(clean_name).parts
                    workspace_path = Path(workspace_dir)
                    if len(parts) >= 2 and parts[0] == workspace_path.parent.parent.name and parts[1] == workspace_path.parent.name:
                        clean_name = str(Path(*parts[2:]))
                    if parts and parts[0] == "workspace":
                        clean_name = str(Path(*parts[1:]))
                    file_path = Path(workspace_dir) / clean_name
                    if not file_path.exists():
                        # 尝试模糊匹配（带UUID后缀的文件）
                        import glob
                        stem = file_path.stem
                        suffix = file_path.suffix
                        pattern = str(Path(workspace_dir) / f"{stem}-????????{suffix}")
                        matches = glob.glob(pattern)
                        if matches:
                            file_path = Path(matches[0])
                    if not file_path.exists():
                        basename_matches = [
                            p for p in Path(workspace_dir).rglob(Path(clean_name).name)
                            if p.is_file() and not any(part.startswith(".") for part in p.relative_to(workspace_dir).parts)
                        ]
                        if len(basename_matches) == 1:
                            file_path = basename_matches[0]

                    if file_path.exists():
                        file_content = file_path.read_bytes()
                        content_base64 = base64.b64encode(file_content).decode('utf-8')

                        # 通过 HTTP 传输文件到目标 Agent
                        transfer_url = f"{agent_url.rstrip('/')}/api/v1/sessions/{target_session_id}/files/receive"
                        async with httpx.AsyncClient(timeout=600.0) as client:
                            transfer_response = await client.post(
                                transfer_url,
                                json={
                                    "filename": file_path.name,
                                    "content_base64": content_base64,
                                    "source_agent": os.environ.get("SERVICE_NAME", "unknown"),
                                    "source_session": session_id or "unknown"
                                }
                            )
                            if transfer_response.status_code == 200:
                                transfer_result = transfer_response.json()
                                transferred_files.append({
                                    "original_filename": filename,
                                    "transferred_filename": transfer_result.get("file_info", {}).get("unique_filename", file_path.name),
                                    "size": len(file_content)
                                })
                                print(f"   ✅ 传输成功: {filename} ({len(file_content)} 字节)")
                            else:
                                print(f"   ❌ 传输失败: {filename} - HTTP {transfer_response.status_code}")
                    else:
                        print(f"   ⚠️ 文件不存在: {filename}")
                except Exception as e:
                    print(f"   ❌ 传输文件出错 {filename}: {e}")

            if transferred_files:
                # 将传输的文件信息添加到上下文
                context["_transferred_files"] = transferred_files
                print(f"📁 文件传输完成: {len(transferred_files)}/{len(workspace_files)} 成功")

        # 构造多模态消息内容（如果有文件）
        message_content = None
        if files:
            # 构造多模态消息（文本 + 图片/文件）
            content_parts = [{"type": "text", "text": query}]
            for file_info in files:
                if file_info.get("mime_type", "").startswith("image/"):
                    # 图片文件，使用image_url格式
                    content_parts.append({
                        "type": "image_url",
                        "image_url": {
                            "url": file_info.get("content", "")  # base64 data URL
                        }
                    })
                else:
                    # 其他文件，添加到context中
                    if "files" not in context:
                        context["files"] = []
                    context["files"].append(file_info)
            message_content = content_parts

        # 使用标准的agent执行接口
        request_payload = {
            "input": query,
            "session_id": target_session_id,
            "context": context,
            "user_id": user_id or "default_user"  # 传递用户ID用于会话记录关联
        }

        # 如果有多模态内容，添加到请求中
        if message_content:
            request_payload["message_content"] = message_content

        # 检查是否支持流式响应
        supports_streaming = capabilities.get("streaming", False)

        # 打印调试信息
        print(f"🔵 A2A调用开始:")
        print(f"   目标Agent: {agent_name}")
        print(f"   目标URL: {agent_url}")
        print(f"   用户ID: {user_id or 'default_user'}")
        print(f"   Session: {target_session_id} ({'共享' if use_shared_session else '独立'})")
        print(f"   查询内容: {query[:100]}...")
        if files:
            print(f"   附带文件: {len(files)} 个")

        try:
            timeout = httpx.Timeout(600.0, connect=30.0, read=600.0, write=600.0, pool=30.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                # 调用目标agent的执行接口
                execute_url = f"{agent_url.rstrip('/')}/v1/agent/execute"
                print(f"   请求URL: {execute_url}")

                response_text = ""
                final_answer = ""
                events_seen = []
                current_event = ""
                async with client.stream("POST", execute_url, json=request_payload) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line or line.startswith(":"):
                            continue
                        if line.startswith("event:"):
                            current_event = line[6:].strip()
                            if current_event:
                                events_seen.append(current_event)
                            continue
                        if not line.startswith("data: "):
                            continue
                        try:
                            data = json.loads(line[6:])
                        except Exception:
                            continue

                        chunk = (
                            data.get("content")
                            or data.get("delta")
                            or data.get("text")
                            or data.get("message")
                            or ""
                        )
                        if chunk and current_event in {"llm_delta", "llm_response", "assistant_delta", "assistant_message"}:
                            response_text += str(chunk)
                        if data.get("final_answer"):
                            final_answer = str(data.get("final_answer"))
                        if current_event == "execution_error":
                            return {
                                "error": data.get("error") or str(data),
                                "agent_name": agent_name,
                                "status": "execution_error",
                                "session_id": target_session_id,
                                "events_seen": events_seen,
                            }

                merged_response = (final_answer or response_text).strip()
                result = {
                    "agent_name": agent_name,
                    "response": merged_response,
                    "status": "success",
                    "session_id": target_session_id,
                    "shared_session": use_shared_session,
                    "events_seen": events_seen[-20:],
                }
                if transferred_files:
                    result["transferred_files"] = transferred_files
                print(f"✅ A2A调用成功: {agent_name}")
                print(f"   响应长度: {len(merged_response)} 字符")
                return result

        except httpx.TimeoutException as e:
            error_msg = f"调用 {agent_name} 超时（600秒）"
            print(f"❌ {error_msg}")
            return {
                "error": error_msg,
                "agent_name": agent_name,
                "status": "timeout",
                "details": str(e)
            }
        except httpx.HTTPStatusError as e:
            error_msg = f"调用 {agent_name} 失败: HTTP {e.response.status_code}"
            print(f"❌ {error_msg}")
            print(f"   响应内容: {e.response.text[:200]}")
            return {
                "error": error_msg,
                "agent_name": agent_name,
                "status": "http_error",
                "status_code": e.response.status_code,
                "response_text": e.response.text[:500]
            }
        except Exception as e:
            error_msg = f"调用 {agent_name} 时发生错误: {str(e)}"
            print(f"❌ {error_msg}")
            import traceback
            print(f"   详细错误: {traceback.format_exc()}")
            return {
                "error": error_msg,
                "agent_name": agent_name,
                "status": "error",
                "error_type": type(e).__name__,
                "details": str(e)
            }
