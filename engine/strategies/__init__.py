"""
执行策略包

提供策略工厂函数，根据智能体模板选择合适的执行策略。

当前支持的策略：
- REACT:           ReactStrategy       — 推理 + 行动，可选 Reflexion 反思
- PLAN_AND_EXECUTE: PlanExecuteStrategy — 先规划再执行
- CHAIN_OF_THOUGHT: CoTStrategy         — 单次逐步推理

扩展新策略：
1. 在 engine/strategies/ 下创建新文件（如 my_strategy.py）
2. 继承 BaseExecutionStrategy 并实现 execute()
3. 在文件末尾调用 register_strategy(AgentTemplate.XXX, MyStrategy)
4. 完成 — 无需修改此文件
"""
from typing import Dict, Type
from models.config_agent import AgentTemplate
from .base_strategy import BaseExecutionStrategy, ExecutionContext


# 策略注册表（由各策略文件通过 register_strategy 填充）
STRATEGY_REGISTRY: Dict[AgentTemplate, Type[BaseExecutionStrategy]] = {}


def register_strategy(template: AgentTemplate, strategy_class: Type[BaseExecutionStrategy]):
    """
    注册策略到注册表

    Args:
        template:       智能体模板类型（对应 AgentTemplate 枚举值）
        strategy_class: 策略类（必须继承 BaseExecutionStrategy）
    """
    STRATEGY_REGISTRY[template] = strategy_class


def get_strategy(template: AgentTemplate, context: ExecutionContext) -> BaseExecutionStrategy:
    """
    策略工厂函数

    根据智能体模板类型返回对应的执行策略实例。

    Args:
        template: 智能体模板类型
        context:  执行上下文

    Returns:
        BaseExecutionStrategy 子类实例

    Raises:
        ValueError: 如果模板类型未注册
    """
    if not STRATEGY_REGISTRY:
        _load_strategies()

    strategy_class = STRATEGY_REGISTRY.get(template)
    if not strategy_class:
        raise ValueError(
            f"未找到模板 '{template}' 对应的执行策略。"
            f"已注册: {list(STRATEGY_REGISTRY.keys())}"
        )

    return strategy_class(context)


def _load_strategies():
    """延迟加载所有策略（导入即自动注册）"""
    try:
        from .react_strategy import ReactStrategy  # noqa: F401
    except ImportError as e:
        pass  # 策略文件不存在时跳过

    try:
        from .plan_execute_strategy import PlanExecuteStrategy  # noqa: F401
    except ImportError:
        pass

    try:
        from .cot_strategy import CoTStrategy  # noqa: F401
    except ImportError:
        pass


__all__ = [
    "BaseExecutionStrategy",
    "ExecutionContext",
    "get_strategy",
    "register_strategy",
    "STRATEGY_REGISTRY"
]
