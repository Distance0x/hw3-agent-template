"""
配置式智能体执行记录模型
Config Agent Execution Models
"""

from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any, Literal, Union
from datetime import datetime


class ExecutionStep(BaseModel):
    """执行步骤（增强版）"""
    step_id: str
    step_type: Literal["thought", "action", "observation", "reflection", "plan", "llm_call", "tool_call"]
    content: str
    metadata: Dict[str, Any] = {}

    # 关联信息
    llm_call_id: Optional[str] = None   # 关联的LLM调用
    tool_call_id: Optional[str] = None  # 关联的工具调用

    # Token统计
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    # 时间戳
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    duration_ms: int = 0


class ToolCallRecord(BaseModel):
    """工具调用记录（增强版）"""
    tool_id: str
    tool_name: str
    function_name: str
    parameters: Dict[str, Any]
    result: Optional[Any] = None

    status: Literal["success", "failed", "timeout"] = "success"
    error_message: Optional[str] = None

    # 时间统计
    started_at: datetime
    completed_at: Optional[datetime] = None
    duration_ms: int = 0

    # 执行信息
    execution_id: Optional[str] = None  # 外部工具执行ID
    is_builtin: bool = False            # 是否为内置工具

    # 结果元信息
    output_size: Optional[int] = None   # 输出数据大小（字节）


class LLMCallRecord(BaseModel):
    """LLM 调用记录（增强版）"""
    model_name: str
    messages: List[Dict[str, Any]]
    response: Optional[Dict[str, Any]] = None

    # Token统计（分离输入/输出）
    prompt_tokens: int = 0        # 输入token数
    completion_tokens: int = 0    # 输出token数
    total_tokens: int = 0         # 总token数

    # 时间统计
    started_at: datetime
    completed_at: Optional[datetime] = None
    duration_ms: int = 0

    # 请求参数
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None

    # 响应信息
    finish_reason: Optional[str] = None  # stop, length, tool_calls, etc.
    stop_sequence: Optional[str] = None


class ConfigAgentExecution(BaseModel):
    """配置式智能体执行记录"""
    execution_id: str
    agent_id: str
    session_id: Optional[str] = None
    user_id: str

    # 输入输出
    input_data: Dict[str, Any]
    output_data: Optional[Dict[str, Any]] = None

    # 执行状态
    status: Literal["pending", "running", "success", "failed", "cancelled"] = "pending"
    error_message: Optional[str] = None
    error_type: Optional[str] = None

    # 执行详情
    steps: List[ExecutionStep] = []          # 执行步骤记录
    tool_calls: List[ToolCallRecord] = []    # 工具调用记录
    llm_calls: List[LLMCallRecord] = []      # LLM 调用记录

    # 统计信息（增强）
    prompt_tokens: int = 0         # 总输入token
    completion_tokens: int = 0     # 总输出token
    total_tokens: int = 0          # 总token
    total_iterations: int = 0      # 总迭代次数
    successful_tool_calls: int = 0 # 成功的工具调用
    failed_tool_calls: int = 0     # 失败的工具调用

    # 时间统计
    duration_ms: int = 0
    started_at: datetime = Field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None

    # 元信息
    template_type: Optional[str] = None   # 使用的模板类型
    planning_strategy: Optional[str] = None  # 规划策略

    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }


class ExecutionRequest(BaseModel):
    """执行请求"""
    input: str                                # 用户输入（文本）
    session_id: Optional[str] = None          # 会话 ID (可选)
    context: Optional[Dict[str, Any]] = {}    # 额外上下文
    files: Optional[List[Dict[str, Any]]] = []  # 上传的文件
    stream: bool = True                       # 是否流式响应
    message_content: Optional[Union[str, List[Dict[str, Any]]]] = None  # 多模态消息内容（可选，支持Vision）


class ExecutionResponse(BaseModel):
    """执行响应（增强版）"""
    execution_id: str
    session_id: Optional[str]
    status: str
    output: Optional[str] = None
    steps: List[ExecutionStep] = []
    # Token统计（分离）
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    duration_ms: int = 0
    started_at: datetime
    completed_at: Optional[datetime] = None


class ExecutionStreamEvent(BaseModel):
    """执行流事件"""
    event: Literal[
        "execution_start",
        "step_start",
        "step_complete",
        "step_error",
        "llm_call_start",
        "llm_response",
        "llm_response_chunk",
        "tool_call_start",
        "tool_call_pending_confirmation",
        "tool_call_confirmation_rejected",
        "tool_call_complete",
        "tool_call_error",
        "execution_complete",
        "execution_error",
        "reflection_evaluation_result"
    ]
    data: Dict[str, Any]
    timestamp: datetime = Field(default_factory=datetime.utcnow)

    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }
