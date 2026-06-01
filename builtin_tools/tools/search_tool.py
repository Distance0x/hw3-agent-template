"""
联网搜索工具

通过 OrioSearch 执行网络搜索，支持网页内容提取与多搜索引擎选择。
"""
from typing import List, Dict, Any

import httpx

from builtin_tools.base_tool import BaseBuiltinTool
from utils.logger import get_logger

logger = get_logger(__name__)

_DEFAULT_BASE_URL = "http://10.0.0.105:30058"
_DEFAULT_ENGINES = ["baidu", "360search", "bing"]


class SearchTool(BaseBuiltinTool):
    """联网搜索工具（基于 OrioSearch）"""

    def __init__(self, workspace_dir: str, tool_config=None):
        super().__init__(workspace_dir, tool_config=tool_config)
        web_search_cfg = getattr(tool_config, "web_search", None)
        self.web_search_config = web_search_cfg

    def _cfg(self, key: str, default: Any = None) -> Any:
        if self.web_search_config is None:
            return default
        return getattr(self.web_search_config, key, default)

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        max_results = self._cfg("max_results", 5)
        return [
            {
                "function_name": "web_search",
                "display_name": "联网搜索",
                "description": (
                    "通过 OrioSearch 搜索互联网信息，可选择提取网页原文。"
                    "适合查询最新信息、补充公开资料、比对多个来源。"
                ),
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "搜索关键词或问题"
                        },
                        "max_results": {
                            "type": "integer",
                            "description": f"返回结果数量，默认 {max_results}，最大 20",
                            "default": max_results
                        },
                        "include_raw_content": {
                            "type": "boolean",
                            "description": "是否提取网页正文 Markdown 内容，适合需要深入阅读的场景"
                        },
                        "summarize": {
                            "type": "boolean",
                            "description": "是否额外请求搜索服务生成总结；默认关闭，模型优先阅读完整结果"
                        },
                        "engines": {
                            "type": "array",
                            "description": "指定搜索引擎，可选 baidu、360search、bing",
                            "items": {
                                "type": "string",
                                "enum": _DEFAULT_ENGINES,
                            }
                        }
                    },
                    "required": ["query"]
                }
            }
        ]

    def execute(self, function_name: str, arguments: Dict[str, Any]) -> Any:
        if function_name != "web_search":
            raise NotImplementedError(f"SearchTool 不支持: {function_name}")
        return self.web_search(arguments)

    def web_search(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        query = str(arguments.get("query", "")).strip()
        if not query:
            return {"success": False, "error": "query 不能为空"}

        base_url = str(self._cfg("base_url", _DEFAULT_BASE_URL)).rstrip("/")
        max_results = int(arguments.get("max_results") or self._cfg("max_results", 5) or 5)
        max_results = max(1, min(max_results, 20))

        include_raw_content = bool(
            arguments.get("include_raw_content")
            if "include_raw_content" in arguments
            else self._cfg("include_raw_content", True)
        )
        summarize = bool(
            arguments.get("summarize")
            if "summarize" in arguments
            else self._cfg("summarize", False)
        )

        engines = arguments.get("engines")
        if not isinstance(engines, list) or not engines:
            engines = list(self._cfg("engines", _DEFAULT_ENGINES) or _DEFAULT_ENGINES)
        engines = [engine for engine in engines if engine in _DEFAULT_ENGINES]
        if not engines:
            engines = list(_DEFAULT_ENGINES)

        payload = {
            "query": query,
            "max_results": max_results,
            "include_raw_content": include_raw_content,
            "summarize": summarize,
            "engines": engines,
        }
        timeout_seconds = int(self._cfg("timeout_seconds", 20) or 20)

        try:
            response = httpx.post(
                f"{base_url}/search",
                json=payload,
                timeout=timeout_seconds,
            )
            response.raise_for_status()
            data = response.json()
        except httpx.ConnectError:
            logger.error(f"SearchTool: 无法连接到 OrioSearch ({base_url})")
            return {"success": False, "error": f"无法连接到联网搜索服务 ({base_url})"}
        except httpx.TimeoutException:
            logger.error(f"SearchTool: OrioSearch 请求超时 ({base_url})")
            return {"success": False, "error": "联网搜索请求超时"}
        except httpx.HTTPStatusError as e:
            detail = ""
            try:
                error_json = e.response.json()
                detail = error_json.get("detail") or error_json.get("error") or ""
            except Exception:
                detail = e.response.text
            logger.error(f"SearchTool: OrioSearch 返回错误状态 {e.response.status_code}: {detail}")
            return {
                "success": False,
                "error": f"联网搜索失败: HTTP {e.response.status_code}",
                "detail": detail,
            }
        except Exception as e:
            logger.error(f"SearchTool: 未知错误: {e}")
            return {"success": False, "error": f"联网搜索失败: {str(e)}"}

        results = data.get("results", [])[:max_results]
        formatted_results = [
            {
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "content": item.get("content", ""),
                "score": item.get("score"),
                "raw_content": item.get("raw_content"),
            }
            for item in results
        ]
        preview_items = []
        for idx, item in enumerate(formatted_results, start=1):
            line = f"{idx}. {item.get('title') or '未命名结果'}"
            if item.get("content"):
                line += f" - {str(item['content'])}"
            if item.get("raw_content"):
                line += f"\n{str(item['raw_content'])}"
            preview_items.append(line)

        logger.info(f"SearchTool: 查询 '{query}'，返回 {len(formatted_results)} 条结果")
        return {
            "success": True,
            "provider": "oriosearch",
            "query": data.get("query", query),
            "answer": data.get("answer"),
            "results": formatted_results,
            "images": data.get("images", []),
            "response_time": data.get("response_time"),
            "engines": engines,
            "preview": "\n".join(preview_items),
        }
