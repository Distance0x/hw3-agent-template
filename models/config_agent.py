"""
配置式智能体数据模型
Config-based Agent Models
"""

from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any, Literal
from datetime import datetime
from enum import Enum


class AgentTemplate(str, Enum):
    """智能体模板类型（核心执行策略）"""
    REACT = "react"                          # ReAct: Reasoning + Acting
    PLAN_AND_EXECUTE = "plan_and_execute"   # 规划执行式
    CHAIN_OF_THOUGHT = "cot"                # 思维链
    CUSTOM = "custom"                        # 自定义


class LLMConfig(BaseModel):
    """LLM 配置"""
    model_config = {"protected_namespaces": ()}

    provider: str = "openai"                 # openai, anthropic, azure, etc.
    model_id: str                            # 模型 ID (关联 LLM Service)
    model_name: str                          # 模型名称 (gpt-4, claude-3, etc.)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: int = Field(default=2000, gt=0)
    top_p: float = Field(default=1.0, ge=0.0, le=1.0)
    frequency_penalty: float = Field(default=0.0, ge=-2.0, le=2.0)
    presence_penalty: float = Field(default=0.0, ge=-2.0, le=2.0)
    stream: bool = True                      # 是否流式响应
    supports_vision: Optional[bool] = False  # 是否支持视觉输入（多模态）
    reasoning_effort: Optional[str] = None   # DeepSeek/OpenAI 兼容 reasoning_effort
    thinking: Optional[Dict[str, Any]] = None # DeepSeek/Qwen 等模型的 thinking 扩展参数
    extra_body: Optional[Dict[str, Any]] = None # Provider 特定额外请求体


class ToolItem(BaseModel):
    """工具项"""
    tool_id: str                             # 单个工具 ID (机理模型)
    tool_name: str
    enabled: bool = True
    description: Optional[str] = None
    function_name: Optional[str] = None      # AI 调用的函数名
    parameters_schema: Optional[Dict[str, Any]] = None  # 参数 schema


class ToolLibraryItem(BaseModel):
    """工具库项"""
    library_id: str                          # 工具库 ID
    library_name: str
    enabled: bool = True
    tools: List[str] = []                    # 选中的工具 ID (如果为空则使用全部)


class ExternalSkillItem(BaseModel):
    """外部通用 Skill 配置项"""
    skill_id: str                            # 外部 Skill ID
    skill_name: str                          # 展示名称
    version: Optional[str] = None            # 选中时的版本快照
    enabled: bool = True
    description: Optional[str] = None


class WebSearchConfig(BaseModel):
    """联网搜索配置"""
    enabled: bool = False
    provider: Literal["oriosearch"] = "oriosearch"
    base_url: str = "http://10.0.0.105:30058"
    max_results: int = Field(default=5, ge=1, le=20)
    include_raw_content: bool = True
    summarize: bool = False
    timeout_seconds: int = Field(default=20, ge=3, le=120)
    engines: List[Literal["baidu", "360search", "bing"]] = ["baidu", "360search", "bing"]


class ToolConfig(BaseModel):
    """工具配置"""
    mode: Literal["none", "auto", "manual"] = "auto"
    individual_tools: List[ToolItem] = []              # 单个工具
    tool_libraries: List[ToolLibraryItem] = []         # 工具库
    external_skills: List[ExternalSkillItem] = []       # 外部通用 Skills
    enable_builtin_tools: bool = True                  # 启用内置文件操作工具（默认开启）
    web_search: WebSearchConfig = Field(default_factory=lambda: WebSearchConfig())
    max_iterations: int = Field(default=10, ge=1, le=500)  # ReAct 最大迭代次数


class MemoryStrategy(str, Enum):
    """记忆策略"""
    NONE = "none"                            # 无记忆
    FULL = "full"                            # 全记忆
    SLIDING_WINDOW = "sliding_window"        # 滑动窗口
    SUMMARY = "summary"                      # 摘要记忆
    BUFFER = "buffer"                        # 缓冲记忆
    HIERARCHICAL_FILE = "hierarchical_file"  # 分层文件记忆


class MemoryConfig(BaseModel):
    """
    记忆配置

    术语说明：
    - 消息(message): 单条对话消息（user/assistant/tool/system）
    - 轮次(turn): 一轮完整对话，从用户消息开始，包含所有后续的助手回复和工具调用，直到下一个用户消息
      例如: [user] -> [assistant(tool_call)] -> [tool(result)] -> [assistant(final)] 算作 1 轮
    """
    strategy: MemoryStrategy = MemoryStrategy.SLIDING_WINDOW

    # ==================== 全记忆策略 (FULL) ====================
    max_messages: int = Field(default=100, ge=1, description="最大消息数，超出后删除最旧消息")

    # ==================== 滑动窗口策略 (SLIDING_WINDOW) ====================
    # 注意：这里的"轮次"是指完整的对话轮次，不是单条消息
    max_turns: int = Field(default=10, ge=1, description="保留最近的对话轮数（1轮 = 用户问题 + 所有回复）")
    window_size: int = Field(default=10, ge=1, description="兼容旧字段，同 max_turns")

    # ==================== 缓冲记忆策略 (BUFFER) ====================
    max_tokens: int = Field(default=4000, ge=1, description="上下文窗口的最大 Token 数")

    # ==================== 摘要记忆策略 (SUMMARY) ====================
    summary_trigger_turns: int = Field(default=5, ge=2, description="触发摘要的对话轮数阈值")
    summary_keep_recent_turns: int = Field(default=2, ge=1, description="摘要时保留最近的完整轮数")
    summary_max_tokens: int = Field(default=500, ge=100, description="摘要生成的最大 Token 数")
    summary_prompt: Optional[str] = Field(default=None, description="自定义摘要提示词模板")

    # ==================== 分层文件记忆策略 (HIERARCHICAL_FILE) ====================
    hierarchical_recent_turns: int = Field(default=8, ge=1, description="注入 LLM 的最近完整对话轮数")
    hierarchical_working_compact_turns: int = Field(default=6, ge=2, description="Working 记忆按轮次整理的阈值")
    hierarchical_session_compact_turns: int = Field(default=20, ge=4, description="Session 记忆按轮次整理的阈值")
    hierarchical_agent_compact_sessions: int = Field(default=5, ge=1, description="Agent 长期记忆每累计多少次会话整理一次")
    hierarchical_memory_budget_tokens: int = Field(default=3000, ge=500, description="分层文件记忆注入上下文的最大 Token 预算")
    hierarchical_enable_agent_memory: bool = Field(default=True, description="启用跨 Session 的智能体长期记忆")
    hierarchical_enable_session_memory: bool = Field(default=True, description="启用当前 Session 文件记忆")
    hierarchical_enable_working_memory: bool = Field(default=True, description="启用当前工作记忆")
    hierarchical_auto_compact: bool = Field(default=True, description="启用按会话轮次自动整理记忆")
    hierarchical_promotion_policy: Literal["off", "conservative", "standard"] = Field(default="conservative", description="Session 到 Agent 的长期记忆晋升策略")


class PlanningStrategy(str, Enum):
    """规划策略"""
    NONE = "none"
    REACT = "react"
    PLAN_AND_EXECUTE = "plan_and_execute"
    REFLEXION = "reflexion"
    COT = "cot"


class PlanningConfig(BaseModel):
    """规划配置"""
    strategy: PlanningStrategy
    max_steps: int = Field(default=10, ge=1, le=500)
    reflection_enabled: bool = False
    custom_prompt: Optional[str] = None


class FewShotExample(BaseModel):
    """Few-shot 示例"""
    user: str
    assistant: str


class DebugPrompt(BaseModel):
    """调试页预设输入"""
    label: str
    prompt: str


class PromptConfig(BaseModel):
    """Prompt 配置"""
    system_prompt: str
    user_prompt_template: str = "{{input}}"  # 支持变量: {{input}}, {{context}}
    few_shot_examples: List[FewShotExample] = []
    context_variables: List[str] = []        # 需要注入的上下文变量
    debug_prompts: List[DebugPrompt] = []    # 调试页快捷输入


class ExecutionConfig(BaseModel):
    """执行配置"""
    timeout: int = Field(default=300, ge=10)  # 超时时间(秒)
    max_retries: int = Field(default=3, ge=0, le=10)  # 最大重试次数
    error_handling: Literal["stop", "continue", "fallback"] = "stop"
    fallback_response: Optional[str] = None


class KnowledgeBaseItem(BaseModel):
    """知识库配置项"""
    kb_id: str                               # 知识库 ID
    kb_name: str                             # 知识库名称
    rag_type: Literal["vector", "graph"]     # RAG 类型
    enabled: bool = True                     # 是否启用

    # 工具描述（让 LLM 知道什么时候调用这个知识库）
    tool_description: Optional[str] = None   # VectorRAG 工具描述
    local_search_description: Optional[str] = None   # GraphRAG 本地搜索描述
    global_search_description: Optional[str] = None  # GraphRAG 全局搜索描述

    # VectorRAG 参数
    top_k: int = Field(default=5, ge=1, le=20)  # 返回结果数量
    score_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)  # 相似度阈值

    # GraphRAG 参数
    enable_local_search: bool = True         # 启用本地搜索（实体/关系）
    enable_global_search: bool = True        # 启用全局搜索（社区摘要）
    n_hops: int = Field(default=2, ge=1, le=5)  # 图遍历跳数
    chunks_per_entity: int = Field(default=3, ge=1, le=10)  # 每个实体返回的文本块数


class KnowledgeBaseConfig(BaseModel):
    """知识库配置"""
    enabled: bool = False                    # 是否启用知识库
    knowledge_bases: List[KnowledgeBaseItem] = []  # 配置的知识库列表


class ConfigAgent(BaseModel):
    """配置式智能体"""
    # 基本信息
    id: Optional[str] = None
    project_id: str
    workspace_id: Optional[str] = None
    name: str                                # 系统标识符 (唯一)
    display_name: str
    description: Optional[str] = None
    tags: List[str] = []

    # 模板配置
    template: AgentTemplate

    # 核心配置
    llm_config: LLMConfig
    tool_config: ToolConfig = Field(default_factory=lambda: ToolConfig())
    memory_config: MemoryConfig = Field(default_factory=lambda: MemoryConfig())
    planning_config: Optional[PlanningConfig] = None
    prompt_config: PromptConfig
    execution_config: ExecutionConfig = Field(default_factory=lambda: ExecutionConfig())
    knowledge_base_config: KnowledgeBaseConfig = Field(default_factory=lambda: KnowledgeBaseConfig())

    # 元数据
    status: Literal["draft", "active", "archived"] = "draft"
    version: str = "1.0.0"
    created_by: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    class Config:
        json_encoders = {
            datetime: lambda v: v.isoformat()
        }


class ConfigAgentCreateRequest(BaseModel):
    """创建配置式智能体请求"""
    project_id: str
    name: str
    display_name: str
    description: Optional[str] = None
    tags: List[str] = []
    template: AgentTemplate
    llm_config: Optional[LLMConfig] = None
    tool_config: Optional[ToolConfig] = None
    memory_config: Optional[MemoryConfig] = None
    planning_config: Optional[PlanningConfig] = None
    prompt_config: Optional[PromptConfig] = None
    execution_config: Optional[ExecutionConfig] = None
    knowledge_base_config: Optional[KnowledgeBaseConfig] = None


class ConfigAgentUpdateRequest(BaseModel):
    """更新配置式智能体请求"""
    display_name: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    template: Optional[AgentTemplate] = None
    llm_config: Optional[LLMConfig] = None
    tool_config: Optional[ToolConfig] = None
    memory_config: Optional[MemoryConfig] = None
    planning_config: Optional[PlanningConfig] = None
    prompt_config: Optional[PromptConfig] = None
    execution_config: Optional[ExecutionConfig] = None
    knowledge_base_config: Optional[KnowledgeBaseConfig] = None
    status: Optional[Literal["draft", "active", "archived"]] = None


class ConfigAgentResponse(BaseModel):
    """配置式智能体响应"""
    id: str
    project_id: str
    name: str
    display_name: str
    description: Optional[str]
    tags: List[str]
    template: AgentTemplate
    llm_config: LLMConfig
    tool_config: ToolConfig
    memory_config: MemoryConfig
    planning_config: Optional[PlanningConfig]
    prompt_config: PromptConfig
    execution_config: ExecutionConfig
    knowledge_base_config: KnowledgeBaseConfig = Field(default_factory=lambda: KnowledgeBaseConfig())
    status: str
    version: str
    created_by: Optional[str]
    created_at: datetime
    updated_at: datetime
