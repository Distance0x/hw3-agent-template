# 上下文管理模块 (Context Management)

智能体记忆与上下文管理系统，基于策略模式实现多种记忆方案，用于管理智能体对话历史。

## 术语说明

**轮次(Turn)** 定义：从一个 `user` 消息开始，包含所有后续的助手回复、工具调用，直到下一个 `user` 消息之前。

例如，以下消息序列算作 **1 轮**：
```
[user] "帮我查一下天气"
[assistant] (调用工具 get_weather)
[tool] {"temperature": 25, "weather": "晴"}
[assistant] "今天天气晴朗，气温25度"
```

## 目录结构

```
engine/memory/
├── README.md                    # 本文档
├── base_memory.py               # 记忆策略抽象基类
├── memory_manager.py            # 记忆管理器（统一入口）
├── utils.py                     # 工具函数（轮次计数、Token 估算等）
└── strategies/                  # 具体策略实现
    ├── __init__.py              # 策略注册与工厂函数
    ├── none_strategy.py         # 无记忆策略
    ├── full_strategy.py         # 全记忆策略
    ├── sliding_window_strategy.py  # 滑动窗口策略
    ├── buffer_strategy.py       # 缓冲记忆策略
    └── summary_strategy.py      # 摘要记忆策略
```

## 核心概念

### MemoryManager（记忆管理器）

统一的记忆管理入口，通过策略模式管理对话历史。

```python
from engine.memory.memory_manager import MemoryManager
from models.config_agent import MemoryStrategy, MemoryConfig

# 初始化
manager = MemoryManager(
    strategy=MemoryStrategy.SLIDING_WINDOW,
    config=MemoryConfig(strategy=MemoryStrategy.SLIDING_WINDOW, max_turns=10)
)

# 加载历史消息
manager.load_session_memory(session_memory)

# 添加消息
manager.add_message(Message(role="user", content="你好"))

# 获取 LLM 上下文
context = manager.get_context_for_llm()
```

### 记忆策略 (MemoryStrategy)

| 策略 | 枚举值 | 说明 | 适用场景 |
|------|--------|------|----------|
| NONE | `none` | 无记忆，每次对话独立 | 单次查询、搜索、翻译 |
| FULL | `full` | 全记忆，保留所有消息 | 短期会话、分析类任务 |
| SLIDING_WINDOW | `sliding_window` | 滑动窗口，保留最近 N 轮 | 一般对话（推荐默认） |
| BUFFER | `buffer` | 按 Token 数管理上下文 | 需要精确控制 Token 的场景 |
| SUMMARY | `summary` | LLM 生成摘要压缩历史 | 超长对话、需要长期记忆 |

## 策略详解

### NONE（无记忆）

```python
MemoryConfig(strategy=MemoryStrategy.NONE)
```

**特点：**
- 每次提问都是全新上下文
- 不加载历史 session_memory
- 执行期间的消息（如工具调用）仍保留

**优点：** 节省 Token、响应快、无历史干扰
**缺点：** 无法多轮对话

---

### FULL（全记忆）

```python
MemoryConfig(
    strategy=MemoryStrategy.FULL,
    max_turns=20  # 最大对话轮数
)
```

**特点：**
- 保留所有历史对话轮次
- 超过 `max_turns` 时删除最旧的完整轮次

**优点：** 完整上下文、推理准确
**缺点：** Token 消耗随对话增长

---

### SLIDING_WINDOW（滑动窗口）

```python
MemoryConfig(
    strategy=MemoryStrategy.SLIDING_WINDOW,
    max_turns=10  # 保留最近 10 轮对话
)
```

**特点：**
- 按**轮次**保留，不是按消息数
- 一轮可能包含多条消息（user + tool_calls + tool_results + assistant）
- Token 消耗相对稳定

**配置建议：**
- 一般对话：`max_turns = 5-10`
- 复杂推理：`max_turns = 10-20`

**优点：** Token 相对固定、适合大多数场景
**缺点：** 会丢失较早信息

---

### BUFFER（缓冲记忆）

```python
MemoryConfig(
    strategy=MemoryStrategy.BUFFER,
    max_tokens=4000  # Token 上限
)
```

**特点：**
- 按估算 Token 数管理上下文
- 按**完整轮次**裁剪，不会切断一轮中间
- 优先保护当前执行轮次的消息

**Token 估算规则：**
- 中文：约 1 token/字符
- 英文：约 1 token/4 字符
- 混合场景：`len(text) / 2`

**优点：** 精确控制 Token 消耗
**缺点：** 估算可能与实际有偏差

---

### SUMMARY（摘要记忆）

```python
MemoryConfig(
    strategy=MemoryStrategy.SUMMARY,
    summary_trigger_turns=5,      # 超过 5 轮触发摘要
    summary_keep_recent_turns=2,  # 保留最近 2 轮原始消息
    summary_max_tokens=500,       # 摘要最大 Token 数
    summary_prompt=None           # 自定义摘要提示词（可选）
)
```

**工作流程：**
1. 对话轮数超过 `summary_trigger_turns`
2. 调用 LLM 生成旧轮次的摘要
3. 摘要作为 system 消息 + 最近轮次构成新上下文

**摘要消息格式：**
```
[对话摘要] 用户询问了智能体配置问题，助手提供了详细的参数说明...
```

**优点：** 兼顾长期记忆和 Token 效率
**缺点：** 需要额外 LLM 调用、可能丢失细节

## 配置参数汇总

```python
class MemoryConfig(BaseModel):
    strategy: MemoryStrategy = MemoryStrategy.SLIDING_WINDOW

    # ==================== FULL / SLIDING_WINDOW 策略 ====================
    # 两种策略都使用 max_turns，行为相同
    max_turns: int = 10           # 保留轮数（1轮 = user问题 + 所有回复）
    window_size: int = 10         # 兼容旧字段，同 max_turns
    max_messages: int = 100       # 已废弃，保留向后兼容

    # ==================== BUFFER 策略 ====================
    max_tokens: int = 4000        # 上下文窗口的最大 Token 数

    # ==================== SUMMARY 策略 ====================
    summary_trigger_turns: int = 5       # 触发摘要的轮数阈值
    summary_keep_recent_turns: int = 2   # 摘要时保留的最近完整轮数
    summary_max_tokens: int = 500        # 摘要生成的最大 Token 数
    summary_prompt: Optional[str] = None # 自定义摘要提示词模板
```

## 工具函数 (utils.py)

```python
from engine.memory.utils import (
    count_turns,              # 统计对话轮数
    get_turn_boundaries,      # 获取每轮起始索引
    get_last_n_turns,         # 获取最近 N 轮消息
    split_by_turns,           # 按轮次分割消息
    estimate_tokens,          # 估算文本 Token 数
    estimate_message_tokens,  # 估算单条消息 Token 数
    estimate_messages_tokens  # 估算消息列表 Token 数
)

# 示例
messages = [...]
turns = count_turns(messages)  # 统计有多少轮对话
last_5_turns = get_last_n_turns(messages, 5)  # 获取最近 5 轮
```

## 扩展新策略

### 步骤 1：创建策略类

```python
# strategies/my_strategy.py
from typing import List
from engine.memory.base_memory import BaseMemoryStrategy
from engine.memory.utils import count_turns
from models.config_session import Message
from models.config_agent import MemoryConfig

class MyStrategy(BaseMemoryStrategy):
    def should_save(self) -> bool:
        """是否保存消息"""
        return True

    def after_add(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """添加消息后的处理"""
        return messages

    def get_context(self, messages: List[Message], config: MemoryConfig) -> List[Message]:
        """获取 LLM 上下文"""
        return messages
```

### 步骤 2：注册策略

```python
# strategies/__init__.py
from engine.memory.strategies.my_strategy import MyStrategy

_STRATEGY_REGISTRY[MemoryStrategy.MY_STRATEGY] = MyStrategy
```

### 步骤 3：添加枚举值

```python
# models/config_agent.py
class MemoryStrategy(str, Enum):
    MY_STRATEGY = "my_strategy"
```

## 使用示例

### 基础用法

```python
from engine.memory.memory_manager import MemoryManager
from models.config_agent import MemoryStrategy, MemoryConfig
from models.config_session import Message

# 创建管理器
manager = MemoryManager(
    strategy=MemoryStrategy.SLIDING_WINDOW,
    config=MemoryConfig(max_turns=10)
)

# 模拟一轮对话（包含工具调用）
manager.add_message(Message(role="user", content="查一下北京天气"))
manager.add_message(Message(role="assistant", content="", tool_calls=[...]))
manager.add_message(Message(role="tool", content='{"temp": 25}'))
manager.add_message(Message(role="assistant", content="北京今天25度"))

# 获取上下文用于 LLM 调用
context = manager.get_context_for_llm()
# 此时 count_turns(context) == 1
```

### 使用摘要策略（异步）

```python
from engine.memory.memory_manager import MemoryManager
from models.config_agent import MemoryStrategy, MemoryConfig

manager = MemoryManager(
    strategy=MemoryStrategy.SUMMARY,
    config=MemoryConfig(
        summary_trigger_turns=5,
        summary_keep_recent_turns=2,
        summary_max_tokens=500
    )
)

# 在 LLM 调用前检查并触发摘要
await manager.prepare_if_needed(llm_client=llm_client, llm_id="gpt-4")

# 获取上下文
context = manager.get_context_for_llm()
```

## 最佳实践

### 策略选择指南

| 场景 | 推荐策略 | 配置建议 |
|------|----------|----------|
| 简单问答 | SLIDING_WINDOW | `max_turns=5` |
| 客服对话 | SLIDING_WINDOW | `max_turns=10` |
| 代码助手 | BUFFER | `max_tokens=8000` |
| 长文档分析 | SUMMARY | `summary_trigger_turns=5, summary_keep_recent_turns=2` |
| 单次查询 | NONE | 无需配置 |
| 短期分析任务 | FULL | `max_messages=50` |

### Token 优化建议

1. **一般场景**：优先使用 SLIDING_WINDOW，设置合理的 `max_turns`
2. **精确控制**：使用 BUFFER，根据模型上下文窗口设置 `max_tokens`
3. **长对话**：使用 SUMMARY，但注意额外的 LLM 调用开销
4. **避免 FULL**：除非确实需要完整历史，否则会导致 Token 持续增长

### 注意事项

1. **轮次 vs 消息**：`max_turns` 是轮数，一轮可能包含多条消息
2. **SUMMARY 需要 LLM**：调用 `prepare_if_needed()` 时需传入 LLM 客户端
3. **Token 估算**：BUFFER 策略的估算是近似值，实际可能有偏差
4. **摘要丢失细节**：重要信息可能在摘要过程中被简化
5. **策略切换**：运行时切换策略不会自动迁移历史消息
