"""
配置管理
Configuration Management

通过环境变量和 Pydantic Settings 管理运行时配置，
并从构建时嵌入的 Agent 配置构造 ConfigAgent 对象。
"""
import json
from typing import Optional, Dict, Any
from pydantic import Field
from pydantic_settings import BaseSettings

from models.config_agent import ConfigAgent


# ============================================================================
# 运行时配置（从 .env 加载）
# ============================================================================

class Settings(BaseSettings):
    """应用配置"""

    # Agent 基本信息（构建时注入）
    agent_id: str = "f52b99fa-664d-4d7d-8586-bb899bc6d4b8"
    service_name: str = "homework3-agent"
    build_name: str = "homework3"
    display_name: str = "homework3"
    agent_display_name: str = "anjunyu agent"
    description: str = "homework3"
    version: str = "1.0.0"
    image_tag: str = "v1"
    template_type: str = "react"

    # 服务配置
    service_host: str = Field(default="0.0.0.0", env="SERVICE_HOST")
    service_port: int = Field(default=5000, env="SERVICE_PORT")

    # LLM 配置（OpenAI-compatible Chat Completions）
    llm_base_url: str = Field(default="https://dashscope.aliyuncs.com/compatible-mode/v1", env="LLM_BASE_URL")
    llm_api_key: Optional[str] = Field(default=None, env="LLM_API_KEY")
    llm_model: str = Field(default="qwen3.6-plus", env="LLM_MODEL")
    llm_temperature: float = Field(default=0.7, env="LLM_TEMPERATURE")
    llm_max_tokens: int = Field(default=4096, env="LLM_MAX_TOKENS")
    llm_top_p: Optional[float] = Field(default=1.0, env="LLM_TOP_P")
    llm_stream: bool = Field(default=True, env="LLM_STREAM")
    llm_supports_vision: bool = Field(default=False, env="LLM_SUPPORTS_VISION")
    llm_reasoning_effort: Optional[str] = Field(default=None, env="LLM_REASONING_EFFORT")
    llm_thinking_json: Optional[str] = Field(default=None, env="LLM_THINKING_JSON")
    llm_extra_body_json: Optional[str] = Field(default='{"enable_thinking": true}', env="LLM_EXTRA_BODY_JSON")
    llm_timeout_seconds: int = Field(default=600, env="LLM_TIMEOUT_SECONDS")

    # 工作空间配置
    workspace_base_dir: str = Field(default="/app/workspaces", env="WORKSPACE_BASE_DIR")
    external_skills_dir: str = Field(default="skills", env="EXTERNAL_SKILLS_DIR")
    session_store_path: Optional[str] = Field(default=None, env="SESSION_STORE_PATH")

    # 日志配置
    log_level: str = Field(default="INFO", env="LOG_LEVEL")

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False


# 全局配置实例
settings = Settings()


def _loads_optional_json(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"环境变量中的 JSON 配置无法解析: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("环境变量中的 JSON 配置必须是对象")
    return value


# ============================================================================
# Agent 配置（构建时嵌入）
# ============================================================================

_RAW_LLM_CONFIG: Dict[str, Any] = {
    "provider": "openai-compatible",
    "model_id": settings.llm_model,
    "model_name": settings.llm_model,
    "temperature": settings.llm_temperature,
    "max_tokens": settings.llm_max_tokens,
    "top_p": settings.llm_top_p or 1.0,
    "frequency_penalty": 0.0,
    "presence_penalty": 0.0,
    "stream": settings.llm_stream,
    "supports_vision": settings.llm_supports_vision,
    "reasoning_effort": settings.llm_reasoning_effort,
    "thinking": _loads_optional_json(settings.llm_thinking_json),
    "extra_body": _loads_optional_json(settings.llm_extra_body_json),
}
_RAW_TOOL_CONFIG: Dict[str, Any] = {"mode": "auto", "individual_tools": [], "tool_libraries": [], "external_skills": [], "enable_builtin_tools": False, "web_search": {"enabled": False, "provider": "oriosearch", "base_url": "http://10.0.0.105:30058", "max_results": 5, "include_raw_content": True, "summarize": False, "timeout_seconds": 20, "engines": ["baidu", "360search", "bing"]}, "max_iterations": 500}
_RAW_MEMORY_CONFIG: Dict[str, Any] = {"strategy": "full", "max_messages": 100, "max_turns": 10, "window_size": 10, "max_tokens": 4000, "summary_trigger_turns": 5, "summary_keep_recent_turns": 2, "summary_max_tokens": 500, "summary_prompt": None, "hierarchical_recent_turns": 8, "hierarchical_working_compact_turns": 6, "hierarchical_session_compact_turns": 20, "hierarchical_agent_compact_sessions": 5, "hierarchical_memory_budget_tokens": 3000, "hierarchical_enable_agent_memory": True, "hierarchical_enable_session_memory": True, "hierarchical_enable_working_memory": True, "hierarchical_auto_compact": True, "hierarchical_promotion_policy": "conservative"}
_RAW_PROMPT_CONFIG: Dict[str, Any] = {"system_prompt": "你是一个能够使用工具的智能助手。使用 ReAct (Reasoning + Acting) 模式完成任务。\n\n【工作流程：Thought → Action → Observation 循环】\n\n每个迭代包含三个部分：\n\n## 💭 Thought (思考)\n分析当前状况，思考下一步应该做什么：\n- 我现在知道什么？\n- 我需要知道什么？\n- 应该使用哪个工具？\n- 为什么选择这个工具？\n\n## ⚡ Action (行动)\n调用选定的工具，格式：\nTOOL_CALL: {\"name\": \"工具名\", \"arguments\": {...}}\n\n## 👁️ Observation (观察)\n工具执行后，你会收到结果。基于结果：\n- 总结获得了什么信息\n- 判断是否足以回答问题\n- 如果不够，规划下一步行动\n\n---\n\n**重复上述循环，直到有足够信息回答问题。**\n\n---\n\n## ✅ Final Answer (最终答案)\n当你收集到足够信息后，输出：\n\n**最终答案：** [给出完整、清晰的答案]\n\n---\n\n**注意事项：**\n- 每次思考要清晰说明理由\n- 选择最合适的工具，避免无效调用\n- 基于实际的 Observation 结果继续推理\n- 最终答案必须完整、准确", "user_prompt_template": "{{input}}", "few_shot_examples": [], "context_variables": [], "debug_prompts": []}
_RAW_PLANNING_CONFIG: Dict[str, Any] = {"strategy": "react", "max_steps": 500, "reflection_enabled": False, "custom_prompt": None}
_RAW_EXECUTION_CONFIG: Dict[str, Any] = {"timeout": 36000, "max_retries": 5, "error_handling": "stop", "fallback_response": None}
_RAW_KNOWLEDGE_BASE_CONFIG: Dict[str, Any] = {"enabled": False, "knowledge_bases": []}


def _build_agent_config() -> ConfigAgent:
    """从构建时嵌入的原始配置字典构造 ConfigAgent 对象"""
    return ConfigAgent.model_validate({
        "id": "f52b99fa-664d-4d7d-8586-bb899bc6d4b8",
        "project_id": "69ad099249fba96d8c094e54",
        "name": "homework3-agent",
        "display_name": "homework3",
        "template": "react",
        "llm_config": _RAW_LLM_CONFIG,
        "tool_config": _RAW_TOOL_CONFIG or {},
        "memory_config": _RAW_MEMORY_CONFIG or {},
        "prompt_config": _RAW_PROMPT_CONFIG,
        "planning_config": _RAW_PLANNING_CONFIG or None,
        "execution_config": _RAW_EXECUTION_CONFIG or {},
        "knowledge_base_config": _RAW_KNOWLEDGE_BASE_CONFIG or {},
    })


# 全局 Agent 配置实例（构建时固化）
AGENT_CONFIG = _build_agent_config()
