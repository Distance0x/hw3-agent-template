"""
A2A 文件传输工具

提供 Agent 间的文件传输功能。
当一个 Agent 调用另一个 Agent 时，可以通过此工具将本地工作空间的文件
传输到目标 Agent 的会话工作空间中。

功能：
- transfer_file_to_agent: 传输单个文件到目标 Agent
- transfer_files_to_agent: 批量传输文件到目标 Agent
"""
import os
import base64
import httpx
from typing import List, Dict, Any
from pathlib import Path
from builtin_tools.base_tool import BaseBuiltinTool
from utils.logger import get_logger

logger = get_logger(__name__)


class A2AFileTool(BaseBuiltinTool):
    """A2A 文件传输工具"""

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        return [
            {
                "function_name": "transfer_file_to_agent",
                "display_name": "传输文件到目标Agent",
                "description": (
                    "将本地工作空间的文件传输到目标 Agent 的会话工作空间。"
                    "用于 A2A 协作时共享文件。"
                    "目标 Agent 将能在其工作空间中访问传输的文件。"
                ),
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filename": {
                            "type": "string",
                            "description": "要传输的本地文件名（相对于工作空间）"
                        },
                        "target_agent_name": {
                            "type": "string",
                            "description": "目标 Agent 的服务名称（用于服务发现）"
                        },
                        "target_session_id": {
                            "type": "string",
                            "description": "目标 Agent 的会话 ID"
                        },
                        "rename_to": {
                            "type": "string",
                            "description": "可选：在目标工作空间中的新文件名"
                        }
                    },
                    "required": ["filename", "target_agent_name", "target_session_id"]
                }
            },
            {
                "function_name": "transfer_files_to_agent",
                "display_name": "批量传输文件到目标Agent",
                "description": (
                    "将多个本地工作空间文件批量传输到目标 Agent 的会话工作空间。"
                    "适用于需要传输多个文件的 A2A 协作场景。"
                ),
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "filenames": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "要传输的本地文件名列表"
                        },
                        "target_agent_name": {
                            "type": "string",
                            "description": "目标 Agent 的服务名称"
                        },
                        "target_session_id": {
                            "type": "string",
                            "description": "目标 Agent 的会话 ID"
                        }
                    },
                    "required": ["filenames", "target_agent_name", "target_session_id"]
                }
            }
        ]

    def execute(self, function_name: str, arguments: Dict[str, Any]) -> Any:
        import asyncio

        if function_name == "transfer_file_to_agent":
            # 同步包装异步调用
            return asyncio.get_event_loop().run_until_complete(
                self._transfer_file_async(
                    filename=arguments["filename"],
                    target_agent_name=arguments["target_agent_name"],
                    target_session_id=arguments["target_session_id"],
                    rename_to=arguments.get("rename_to")
                )
            )
        elif function_name == "transfer_files_to_agent":
            return asyncio.get_event_loop().run_until_complete(
                self._transfer_files_async(
                    filenames=arguments["filenames"],
                    target_agent_name=arguments["target_agent_name"],
                    target_session_id=arguments["target_session_id"]
                )
            )
        raise NotImplementedError(f"A2AFileTool 不支持: {function_name}")

    async def _transfer_file_async(
        self,
        filename: str,
        target_agent_name: str,
        target_session_id: str,
        rename_to: str = None
    ) -> Dict[str, Any]:
        """
        异步传输单个文件到目标 Agent
        """
        try:
            # 获取本地文件路径
            file_path = Path(self._get_safe_path(filename))
            if not file_path.exists():
                return {
                    "success": False,
                    "error": f"文件不存在: {filename}"
                }

            # 读取文件内容
            file_content = file_path.read_bytes()
            content_base64 = base64.b64encode(file_content).decode('utf-8')

            # 确定目标文件名
            target_filename = rename_to if rename_to else file_path.name

            # 获取目标 Agent 的 URL
            target_url = await self._get_agent_url(target_agent_name)
            if not target_url:
                return {
                    "success": False,
                    "error": f"无法找到目标 Agent: {target_agent_name}"
                }

            # 发送文件传输请求
            endpoint = f"{target_url}/api/v1/sessions/{target_session_id}/files/receive"

            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    endpoint,
                    json={
                        "filename": target_filename,
                        "content_base64": content_base64,
                        "source_agent": os.environ.get("SERVICE_NAME", "unknown"),
                        "source_session": os.environ.get("CURRENT_SESSION_ID", "unknown")
                    }
                )
                response.raise_for_status()
                result = response.json()

            logger.info(
                f"A2A 文件传输成功: {filename} -> {target_agent_name}:{target_session_id}"
            )

            return {
                "success": True,
                "filename": filename,
                "target_filename": target_filename,
                "target_agent": target_agent_name,
                "target_session": target_session_id,
                "file_size": len(file_content),
                "target_file_info": result.get("file_info", {})
            }

        except httpx.HTTPStatusError as e:
            error_msg = f"文件传输失败 (HTTP {e.response.status_code}): {e.response.text}"
            logger.error(f"A2AFileTool: {error_msg}")
            return {"success": False, "error": error_msg}
        except Exception as e:
            error_msg = f"文件传输失败: {str(e)}"
            logger.error(f"A2AFileTool: {error_msg}")
            return {"success": False, "error": error_msg}

    async def _transfer_files_async(
        self,
        filenames: List[str],
        target_agent_name: str,
        target_session_id: str
    ) -> Dict[str, Any]:
        """
        异步批量传输文件到目标 Agent
        """
        try:
            # 获取目标 Agent 的 URL
            target_url = await self._get_agent_url(target_agent_name)
            if not target_url:
                return {
                    "success": False,
                    "error": f"无法找到目标 Agent: {target_agent_name}"
                }

            # 准备文件列表
            files_data = []
            for filename in filenames:
                try:
                    file_path = Path(self._get_safe_path(filename))
                    if not file_path.exists():
                        logger.warning(f"文件不存在，跳过: {filename}")
                        continue

                    file_content = file_path.read_bytes()
                    content_base64 = base64.b64encode(file_content).decode('utf-8')

                    files_data.append({
                        "filename": file_path.name,
                        "content_base64": content_base64,
                        "source_agent": os.environ.get("SERVICE_NAME", "unknown"),
                        "source_session": os.environ.get("CURRENT_SESSION_ID", "unknown")
                    })
                except Exception as e:
                    logger.warning(f"读取文件失败，跳过 {filename}: {e}")

            if not files_data:
                return {
                    "success": False,
                    "error": "没有有效的文件可传输"
                }

            # 发送批量传输请求
            endpoint = f"{target_url}/api/v1/sessions/{target_session_id}/files/receive-batch"

            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(endpoint, json=files_data)
                response.raise_for_status()
                result = response.json()

            logger.info(
                f"A2A 批量文件传输完成: {result.get('success_count', 0)}/{len(files_data)} 成功 "
                f"-> {target_agent_name}:{target_session_id}"
            )

            return {
                "success": True,
                "total_files": len(filenames),
                "transferred_files": result.get("success_count", 0),
                "target_agent": target_agent_name,
                "target_session": target_session_id,
                "results": result.get("results", [])
            }

        except httpx.HTTPStatusError as e:
            error_msg = f"批量传输失败 (HTTP {e.response.status_code}): {e.response.text}"
            logger.error(f"A2AFileTool: {error_msg}")
            return {"success": False, "error": error_msg}
        except Exception as e:
            error_msg = f"批量传输失败: {str(e)}"
            logger.error(f"A2AFileTool: {error_msg}")
            return {"success": False, "error": error_msg}

    async def _get_agent_url(self, agent_name: str) -> str:
        """
        单体模式已移除服务发现，A2A 文件工具需要显式 URL。
        """
        logger.error(f"单体模式不支持通过服务发现查找 Agent: {agent_name}")
        return None
