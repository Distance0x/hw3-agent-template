"""
本地单体 LLM 客户端。

直接调用 OpenAI-compatible Chat Completions API，不再经过 LLM 管理服务。
"""
import json
from typing import Any, AsyncGenerator, Dict, List, Optional

import httpx

from config import settings


class DirectLLMClient:
    """直接请求配置在 .env 中的 LLM Provider。"""

    def __init__(self):
        base_url = settings.llm_base_url.rstrip("/")
        if base_url.endswith("/chat/completions"):
            self.chat_url = base_url
        else:
            self.chat_url = f"{base_url}/chat/completions"

        timeout = httpx.Timeout(connect=30.0, read=settings.llm_timeout_seconds, write=60.0, pool=60.0)
        self.client = httpx.AsyncClient(timeout=timeout)

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        api_key = settings.llm_api_key
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    def _payload(
        self,
        messages: List[Dict[str, Any]],
        temperature: float,
        max_tokens: int,
        stream: bool,
        reasoning_effort: Optional[str] = None,
        thinking: Optional[Dict[str, Any]] = None,
        extra_body: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        model = settings.llm_model
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        if settings.llm_top_p is not None:
            payload["top_p"] = settings.llm_top_p
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
        if thinking is not None:
            payload["thinking"] = thinking
        if extra_body:
            payload.update(extra_body)
        return payload

    async def chat(
        self,
        llm_id: str,
        messages: List[Dict[str, Any]],
        user_id: str,
        temperature: float = 0.7,
        max_tokens: int = 2000,
        stream: bool = False,
        reasoning_effort: Optional[str] = None,
        thinking: Optional[Dict[str, Any]] = None,
        extra_body: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """非流式 Chat Completions 调用，签名兼容旧执行策略。"""
        payload = self._payload(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
            reasoning_effort=reasoning_effort,
            thinking=thinking,
            extra_body=extra_body,
        )
        response = await self.client.post(self.chat_url, json=payload, headers=self._headers())
        response.raise_for_status()
        return response.json()

    async def chat_stream(
        self,
        llm_id: str,
        messages: List[Dict[str, Any]],
        user_id: str,
        temperature: float = 0.7,
        max_tokens: int = 2000,
        reasoning_effort: Optional[str] = None,
        thinking: Optional[Dict[str, Any]] = None,
        extra_body: Optional[Dict[str, Any]] = None,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """流式 Chat Completions 调用，输出兼容策略层使用的 chunk 字典。"""
        payload = self._payload(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
            reasoning_effort=reasoning_effort,
            thinking=thinking,
            extra_body=extra_body,
        )
        async with self.client.stream("POST", self.chat_url, json=payload, headers=self._headers()) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                line = line.strip()
                if not line or line.startswith(":"):
                    continue
                if not line.startswith("data:"):
                    continue
                raw = line.replace("data:", "", 1).strip()
                if raw == "[DONE]":
                    break
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    yield {"content": raw, "event": "message"}
                    continue

                choice = (data.get("choices") or [{}])[0]
                delta = choice.get("delta") or {}
                message = choice.get("message") or {}
                content = delta.get("content") or message.get("content") or data.get("content") or ""
                reasoning_content = (
                    delta.get("reasoning_content")
                    or message.get("reasoning_content")
                    or data.get("reasoning_content")
                    or ""
                )
                yield {
                    "content": content,
                    "delta": content,
                    "reasoning_content": reasoning_content,
                    "finish_reason": choice.get("finish_reason"),
                    "event": "delta",
                    "raw": data,
                }
                usage = data.get("usage")
                if usage:
                    yield {"event": "usage", "usage": usage}
            yield {"event": "done"}

    async def close(self):
        await self.client.aclose()
