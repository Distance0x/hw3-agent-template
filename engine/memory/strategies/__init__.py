"""
记忆策略包

提供策略工厂函数，根据策略类型返回对应的策略实例。
"""
from typing import Dict, Type
from models.config_agent import MemoryStrategy
from engine.memory.base_memory import BaseMemoryStrategy

# 策略注册表
_STRATEGY_REGISTRY: Dict[MemoryStrategy, Type[BaseMemoryStrategy]] = {}


def _load_strategies():
    """延迟加载所有策略类"""
    if _STRATEGY_REGISTRY:
        return

    from engine.memory.strategies.none_strategy import NoneStrategy
    from engine.memory.strategies.full_strategy import FullStrategy
    from engine.memory.strategies.sliding_window_strategy import SlidingWindowStrategy
    from engine.memory.strategies.buffer_strategy import BufferStrategy
    from engine.memory.strategies.summary_strategy import SummaryStrategy
    from engine.memory.strategies.hierarchical_file_strategy import HierarchicalFileStrategy

    _STRATEGY_REGISTRY[MemoryStrategy.NONE] = NoneStrategy
    _STRATEGY_REGISTRY[MemoryStrategy.FULL] = FullStrategy
    _STRATEGY_REGISTRY[MemoryStrategy.SLIDING_WINDOW] = SlidingWindowStrategy
    _STRATEGY_REGISTRY[MemoryStrategy.BUFFER] = BufferStrategy
    _STRATEGY_REGISTRY[MemoryStrategy.SUMMARY] = SummaryStrategy
    _STRATEGY_REGISTRY[MemoryStrategy.HIERARCHICAL_FILE] = HierarchicalFileStrategy


def get_memory_strategy(strategy: MemoryStrategy) -> BaseMemoryStrategy:
    """
    策略工厂函数

    Args:
        strategy: 记忆策略枚举值

    Returns:
        对应的策略实例

    Raises:
        ValueError: 未知策略类型
    """
    _load_strategies()

    strategy_class = _STRATEGY_REGISTRY.get(strategy)
    if not strategy_class:
        raise ValueError(f"未知记忆策略: {strategy}。已注册: {list(_STRATEGY_REGISTRY.keys())}")

    return strategy_class()


__all__ = ["get_memory_strategy", "BaseMemoryStrategy"]
