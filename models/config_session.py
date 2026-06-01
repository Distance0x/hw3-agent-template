"""
配置式智能体会话模型
Config Agent Session Models
"""

from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any, Literal, Union
from datetime import datetime


class Message(BaseModel):
    """对话消息（支持多模态内容）"""
    role: Literal["system", "user", "assistant", "tool"]
    content: Union[str, List[Dict[str, Any]]]  # 支持文本或多模态内容（如 Vision）
    name: Optional[str] = None               # 工具调用时的函数名
    tool_calls: Optional[List[Dict]] = None  # LLM 发起的工具调用
    metadata: Optional[Dict[str, Any]] = None  # 扩展元数据（如 type: planning/subtask/final）
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class ConfigAgentSession(BaseModel):
    """配置式智能体会话"""
    session_id: str
    agent_id: str
    user_id: str
    name: Optional[str] = None               # 会话名称（取首条消息前30字）

    # 会话状态
    status: Literal["active", "completed", "expired"] = "active"

    # 会话数据
    context: Dict[str, Any] = {}             # 上下文数据
    memory: List[Message] = []               # 对话记忆
    variables: Dict[str, Any] = {}           # 会话变量

    # 统计
    total_messages: int = 0
    total_tokens: int = 0
    total_tool_calls: int = 0

    # 时间
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_activity: datetime = Field(default_factory=datetime.utcnow)
    expires_at: Optional[datetime] = None

    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }


class SessionCreateRequest(BaseModel):
    """创建会话请求"""
    agent_id: str
    project_id: Optional[str] = None
    name: Optional[str] = None
    context: Optional[Dict[str, Any]] = {}
    variables: Optional[Dict[str, Any]] = {}


class SessionResponse(BaseModel):
    """会话响应"""
    session_id: str
    agent_id: str
    user_id: str
    name: Optional[str] = None
    status: str
    total_messages: int
    total_tokens: int
    created_at: datetime
    last_activity: datetime
