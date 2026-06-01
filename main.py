"""homework3 agent runtime."""

import uuid
import json
import logging
import asyncio
import os
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse, Response, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import mimetypes

from config import settings, AGENT_CONFIG, _loads_optional_json
from engine.config_agent_engine import ConfigAgentExecutor
from engine.confirmation_manager import ConfirmationManager
from models.config_session import Message
from utils.logger import setup_logging, get_logger
from utils.file_storage import FileStorageManager

file_storage = FileStorageManager()

# 初始化日志
setup_logging(service_name=settings.service_name, log_level=settings.log_level)

logging.getLogger('urllib3').setLevel(logging.WARNING)
logging.getLogger('httpx').setLevel(logging.WARNING)

logger = get_logger("homework3-agent")


# ============================================================================
# 请求 / 响应模型
# ============================================================================

class ChatRequest(BaseModel):
    session_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    message: str
    context: Optional[Dict[str, Any]] = None
    user_id: str = "default_user"


class ToolConfirmationRequest(BaseModel):
    confirmation_id: str
    confirmed: bool


class ExecuteRequest(BaseModel):
    input: str
    session_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    context: Optional[Dict[str, Any]] = None
    files: Optional[List[Any]] = None
    message_content: Optional[Any] = None
    user_id: str = "default_user"


class LLMRuntimeSettings(BaseModel):
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    api_key: Optional[str] = None
    model: str = "qwen3.6-plus"
    temperature: float = 0.7
    max_tokens: int = 4096
    top_p: Optional[float] = 1.0
    supports_vision: bool = False
    enable_thinking: bool = True


# ============================================================================
# 会话存储（进程内存）
# ============================================================================

_sessions: Dict[str, Dict[str, Any]] = {}
_session_store_file = None


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_local_path(path_value: str) -> str:
    if os.path.isabs(path_value):
        return path_value
    return os.path.abspath(os.path.join(os.path.dirname(__file__), path_value))


def _get_session_store_file() -> str:
    global _session_store_file
    if _session_store_file:
        return _session_store_file

    if settings.session_store_path:
        store_file = _resolve_local_path(settings.session_store_path)
    else:
        base_dir = _resolve_local_path(settings.workspace_base_dir)
        store_file = os.path.join(base_dir, "sessions.json")

    os.makedirs(os.path.dirname(store_file), exist_ok=True)
    _session_store_file = store_file
    return store_file


def load_sessions_from_disk():
    """启动时从本地 JSON 文件加载会话。"""
    store_file = _get_session_store_file()
    if not os.path.exists(store_file):
        return
    try:
        with open(store_file, "r", encoding="utf-8") as f:
            payload = json.load(f)
        sessions = payload.get("sessions", {}) if isinstance(payload, dict) else {}
        if isinstance(sessions, dict):
            _sessions.clear()
            _sessions.update(sessions)
        logger.info(f"已加载本地会话存储: {store_file} ({len(_sessions)} 个会话)")
    except Exception as exc:
        logger.warning(f"加载本地会话存储失败，将以空会话启动: {exc}")


def persist_sessions_to_disk():
    """把会话写入本地 JSON 文件，使用 os.replace 做原子替换。"""
    store_file = _get_session_store_file()
    tmp_file = f"{store_file}.tmp"
    payload = {
        "version": 1,
        "updated_at": utc_now_iso(),
        "sessions": _sessions,
    }
    try:
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, store_file)
    except Exception as exc:
        logger.warning(f"写入本地会话存储失败: {exc}")


async def stream_with_heartbeat(source, interval: float = 15.0):
    """Wrap an SSE async generator so slow first-token LLM calls keep the HTTP stream alive."""
    queue: asyncio.Queue = asyncio.Queue()

    async def produce():
        try:
            async for chunk in source():
                await queue.put(chunk)
        finally:
            await queue.put(None)

    task = asyncio.create_task(produce())
    try:
        while True:
            try:
                chunk = await asyncio.wait_for(queue.get(), timeout=interval)
            except asyncio.TimeoutError:
                yield ": heartbeat\n\n"
                continue
            if chunk is None:
                break
            yield chunk
    finally:
        if not task.done():
            task.cancel()


async def get_session_memory(session_id: str, user_id: str) -> List[Message]:
    """从进程内存加载会话历史。"""
    doc = _sessions.get(f"{user_id}:{session_id}") or {}
    return [
        Message(role=m["role"], content=m.get("content", ""), name=m.get("name"))
        for m in doc.get("messages", [])
    ]


async def save_session_memory(session_id: str, user_id: str, messages: List[Message]):
    """保存会话历史到进程内存。"""
    key = f"{user_id}:{session_id}"
    now = utc_now_iso()
    doc = _sessions.get(key) or {
        "session_id": session_id,
        "agent_id": settings.agent_id,
        "user_id": user_id,
        "name": f"会话 {session_id[:8]}",
        "status": "active",
        "created_at": now,
    }
    doc.update({
        "messages": [
            {"role": m.role, "content": m.content, "name": m.name}
            for m in messages
        ],
        "last_activity": now,
        "total_messages": len(messages),
        "updated_at": now,
    })
    _sessions[key] = doc
    persist_sessions_to_disk()


def build_execution_context(
    request_context: Optional[Dict[str, Any]],
    message_content=None,
    workspace_files: Optional[List[dict]] = None,
) -> Dict[str, Any]:
    """统一组装执行上下文，补充多模态消息和工作空间文件列表。"""
    context = dict(request_context or {})
    if message_content:
        context["__message_content__"] = message_content
    if workspace_files is not None:
        context["__workspace_files__"] = workspace_files
        context["workspace_files"] = [
            file_info.get("filename") or file_info.get("unique_filename")
            for file_info in workspace_files
        ]
    return context


def _mask_key(api_key: Optional[str]) -> str:
    if not api_key:
        return ""
    if len(api_key) <= 8:
        return "*" * len(api_key)
    return f"{api_key[:4]}...{api_key[-4:]}"


def _current_llm_settings(mask_key: bool = True) -> Dict[str, Any]:
    extra_body = _loads_optional_json(settings.llm_extra_body_json)
    return {
        "base_url": settings.llm_base_url,
        "api_key": _mask_key(settings.llm_api_key) if mask_key else (settings.llm_api_key or ""),
        "model": settings.llm_model,
        "temperature": settings.llm_temperature,
        "max_tokens": settings.llm_max_tokens,
        "top_p": settings.llm_top_p,
        "supports_vision": settings.llm_supports_vision,
        "enable_thinking": bool((extra_body or {}).get("enable_thinking", False)),
    }


def _sync_agent_llm_config():
    AGENT_CONFIG.llm_config.provider = "openai-compatible"
    AGENT_CONFIG.llm_config.model_id = settings.llm_model
    AGENT_CONFIG.llm_config.model_name = settings.llm_model
    AGENT_CONFIG.llm_config.temperature = settings.llm_temperature
    AGENT_CONFIG.llm_config.max_tokens = settings.llm_max_tokens
    AGENT_CONFIG.llm_config.top_p = settings.llm_top_p or 1.0
    AGENT_CONFIG.llm_config.supports_vision = settings.llm_supports_vision
    AGENT_CONFIG.llm_config.extra_body = _loads_optional_json(settings.llm_extra_body_json)


def _persist_env_updates(updates: Dict[str, str]):
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    lines = []
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()

    seen = set()
    next_lines = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            next_lines.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in updates:
            next_lines.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            next_lines.append(line)

    for key, value in updates.items():
        if key not in seen:
            next_lines.append(f"{key}={value}")

    with open(env_path, "w", encoding="utf-8") as f:
        f.write("\n".join(next_lines).rstrip() + "\n")


# ============================================================================
# 应用生命周期
# ============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    load_sessions_from_disk()
    logger.info(f"{settings.display_name} 单体模式启动完成 (Agent ID: {settings.agent_id})")
    yield
    persist_sessions_to_disk()
    logger.info("服务已关闭")


# ============================================================================
# FastAPI 应用
# ============================================================================

app = FastAPI(
    title="homework3",
    description="homework3",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================================
# API 路由
# ============================================================================

@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.service_name, "version": settings.version}


@app.get("/v1/agent/config")
async def get_agent_config():
    """返回打包的 Agent 配置（供前端展示）"""
    _sync_agent_llm_config()
    return AGENT_CONFIG.model_dump(mode="json")


@app.get("/api/v1/llm/settings")
async def get_llm_settings():
    """读取当前运行时 LLM 配置。"""
    return _current_llm_settings(mask_key=True)


@app.put("/api/v1/llm/settings")
async def update_llm_settings(body: LLMRuntimeSettings):
    """更新当前运行时 LLM 配置，并写回 .env。"""
    settings.llm_base_url = body.base_url.rstrip("/")
    if body.api_key and not body.api_key.startswith("****") and "..." not in body.api_key:
        settings.llm_api_key = body.api_key
    settings.llm_model = body.model
    settings.llm_temperature = body.temperature
    settings.llm_max_tokens = body.max_tokens
    settings.llm_top_p = body.top_p
    settings.llm_supports_vision = body.supports_vision
    settings.llm_extra_body_json = json.dumps(
        {"enable_thinking": body.enable_thinking},
        ensure_ascii=False,
    )
    _sync_agent_llm_config()

    updates = {
        "LLM_BASE_URL": settings.llm_base_url,
        "LLM_MODEL": settings.llm_model,
        "LLM_TEMPERATURE": str(settings.llm_temperature),
        "LLM_MAX_TOKENS": str(settings.llm_max_tokens),
        "LLM_TOP_P": "" if settings.llm_top_p is None else str(settings.llm_top_p),
        "LLM_SUPPORTS_VISION": str(settings.llm_supports_vision).lower(),
        "LLM_EXTRA_BODY_JSON": settings.llm_extra_body_json,
    }
    if body.api_key and not body.api_key.startswith("****") and "..." not in body.api_key:
        updates["LLM_API_KEY"] = body.api_key
    _persist_env_updates(updates)
    return _current_llm_settings(mask_key=True)


@app.post("/v1/agent/execute")
async def execute_agent(request: ExecuteRequest):
    """流式执行智能体（SSE）- 前端兼容接口"""
    session_memory = await get_session_memory(request.session_id, request.user_id)
    executor = ConfigAgentExecutor(agent=AGENT_CONFIG, user_id=request.user_id, db=None)

    workspace_files = file_storage.list_files(settings.agent_id, request.session_id)
    context = build_execution_context(
        request_context=request.context,
        message_content=request.message_content,
        workspace_files=workspace_files,
    )

    async def generate():
        try:
            async for event in executor.execute_stream(
                input_text=request.input,
                session_memory=session_memory,
                context=context,
                session_id=request.session_id
            ):
                yield f"event: {event.event}\ndata: {json.dumps(event.data, ensure_ascii=False)}\n\n"
        except Exception as e:
            logger.error(f"流式生成出错: {e}")
            error_data = {"error": str(e), "timestamp": utc_now_iso()}
            yield f"event: execution_error\ndata: {json.dumps(error_data, ensure_ascii=False)}\n\n"
        finally:
            await save_session_memory(request.session_id, request.user_id, executor.get_memory())

    return StreamingResponse(
        stream_with_heartbeat(generate),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@app.get("/api/v1/info")
async def info():
    return {
        "agent_id": settings.agent_id,
        "service_name": settings.service_name,
        "display_name": settings.display_name,
        "description": settings.description,
        "version": settings.version,
        "template": settings.template_type,
    }


@app.post("/api/v1/chat/stream")
async def chat_stream(request: ChatRequest):
    """流式对话接口（SSE）"""
    session_memory = await get_session_memory(request.session_id, request.user_id)
    executor = ConfigAgentExecutor(agent=AGENT_CONFIG, user_id=request.user_id, db=None)
    workspace_files = file_storage.list_files(settings.agent_id, request.session_id)

    async def generate():
        try:
            async for event in executor.execute_stream(
                input_text=request.message,
                session_memory=session_memory,
                context=build_execution_context(
                    request_context=request.context,
                    workspace_files=workspace_files,
                ),
                session_id=request.session_id
            ):
                yield f"event: {event.event}\ndata: {json.dumps(event.data, ensure_ascii=False)}\n\n"
        except Exception as e:
            logger.error(f"流式生成出错: {e}")
            error_data = {"error": str(e), "timestamp": utc_now_iso()}
            yield f"event: execution_error\ndata: {json.dumps(error_data, ensure_ascii=False)}\n\n"
        finally:
            await save_session_memory(request.session_id, request.user_id, executor.get_memory())

    return StreamingResponse(
        stream_with_heartbeat(generate),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@app.post("/api/v1/tool-confirmation/{confirmation_id}")
async def tool_confirmation(confirmation_id: str, request: ToolConfirmationRequest):
    """工具调用手动确认接口"""
    success = ConfirmationManager.resolve(confirmation_id, request.confirmed)
    if not success:
        raise HTTPException(status_code=404, detail="确认请求不存在或已过期")
    return {"status": "ok", "confirmed": request.confirmed}


@app.post("/api/v1/sessions")
async def create_session(body: Dict[str, Any], user_id: str = "default_user"):
    """创建新会话（进程内存存储）"""
    session_id = body.get("session_id") or str(uuid.uuid4())
    name = body.get("name") or f"会话 {session_id[:8]}"
    now = utc_now_iso()
    doc = {
        "session_id": session_id,
        "agent_id": settings.agent_id,
        "user_id": user_id,
        "name": name,
        "status": "active",
        "created_at": now,
        "last_activity": now,
        "total_messages": 0,
        "messages": [],
    }
    _sessions[f"{user_id}:{session_id}"] = doc
    persist_sessions_to_disk()
    return doc


@app.get("/api/v1/sessions")
async def list_sessions(user_id: str = "default_user"):
    """列出所有会话"""
    docs = [
        {k: v for k, v in doc.items() if k != "messages"}
        for doc in _sessions.values()
        if doc.get("agent_id") == settings.agent_id and doc.get("user_id") == user_id
    ]
    return sorted(docs, key=lambda item: item.get("last_activity", ""), reverse=True)[:100]


@app.get("/api/v1/sessions/{session_id}")
async def get_session(session_id: str, user_id: str = "default_user"):
    """获取会话元数据"""
    doc = _sessions.get(f"{user_id}:{session_id}")
    if doc:
        return {k: v for k, v in doc.items() if k != "messages"}
    return {"session_id": session_id}


@app.get("/api/v1/sessions/{session_id}/messages")
async def get_session_messages(session_id: str, user_id: str = "default_user"):
    """获取会话消息历史"""
    messages = await get_session_memory(session_id, user_id)
    return [{"role": m.role, "content": m.content, "name": m.name} for m in messages]


@app.delete("/api/v1/sessions/{session_id}")
async def delete_session(session_id: str, user_id: str = "default_user"):
    """删除会话"""
    _sessions.pop(f"{user_id}:{session_id}", None)
    persist_sessions_to_disk()
    return {"status": "ok"}


# ============================================================================
# 文件存储路由
# ============================================================================

@app.get("/api/v1/sessions/{session_id}/files")
async def list_session_files(session_id: str):
    """列出会话工作空间中的所有文件"""
    files = file_storage.list_files(settings.agent_id, session_id)
    return {"files": files}


@app.post("/api/v1/sessions/{session_id}/files")
async def upload_session_file(session_id: str, file: UploadFile = File(...)):
    """上传文件到会话工作空间"""
    content = await file.read()
    file_info = await file_storage.save_file(
        agent_id=settings.agent_id,
        session_id=session_id,
        file_content=content,
        filename=file.filename,
    )
    return {"file_info": file_info}


@app.get("/api/v1/sessions/{session_id}/files/{unique_filename:path}")
async def download_session_file(session_id: str, unique_filename: str):
    """下载会话工作空间中的文件（支持子目录路径，如 memory/ontology/graph.jsonl）"""
    file_info = file_storage.get_file_info(settings.agent_id, session_id, unique_filename)
    if not file_info:
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(
        path=file_info["file_path"],
        filename=file_info["filename"],
        media_type=file_info["mime_type"],
    )


@app.delete("/api/v1/sessions/{session_id}/files/{unique_filename:path}")
async def delete_session_file(session_id: str, unique_filename: str):
    """删除会话工作空间中的文件（支持子目录路径）"""
    success = file_storage.delete_file(settings.agent_id, session_id, unique_filename)
    if not success:
        raise HTTPException(status_code=404, detail="文件不存在")
    return {"status": "ok"}


# ============================================================================
# 前端静态文件
# ============================================================================

_frontend_path = os.path.join(os.path.dirname(__file__), "frontend")
if os.path.exists(_frontend_path):
    app.mount("/", StaticFiles(directory=_frontend_path, html=True), name="frontend")


# ============================================================================
# 启动入口
# ============================================================================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=settings.service_host, port=settings.service_port)
