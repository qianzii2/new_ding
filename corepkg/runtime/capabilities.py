# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Capability 检查工具.

duck-typed 检查 peer 是否实现指定 Capability Protocol.
方法清单**从 Protocol 类自动推导** (遍历 Protocol 上定义的公开方法名),
消除了历史版本中手写 ``_CAPABILITY_METHODS`` 映射与 Protocol 重复维护的问题 --
新增一个 Capability 只需在 ports.py 定义 Protocol, 无需同步改本模块.

自动推导规则:
- 取 Protocol 类自身属性 (``vars(protocol)``), 过滤下划线开头的私有/魔法属性;
- 仅保留 callable (方法) 的公开名.
- ``has_capability`` 要求 peer 实现该 Protocol 的**所有**方法 (全有才 True).

比 ``isinstance(peer, DingCapability)`` 更宽松, 允许非显式继承 Mixin 的类.
"""

from __future__ import annotations

from typing import Any

from corepkg.runtime.ports import (
    AICapability,
    BatchCapability,
    CardCapability,
    DingCapability,
    DownloadCapability,
    EmotionCapability,
    GroupCapability,
    PluginCapability,
    QueryCapability,
    RecallCapability,
)


def _protocol_methods(capability: type) -> frozenset[str]:
    """从 Protocol 类自动推导其公开方法名集合.

    Args:
        capability: Capability Protocol 类型.

    Returns:
        frozenset[str]: 公开方法名集合.
    """
    return frozenset(
        name
        for name, value in vars(capability).items()
        if not name.startswith("_") and callable(value)
    )


# 缓存每个 capability 的方法集, 避免每次 has_capability 都遍历 Protocol.
_CAPABILITY_METHODS: dict[type, frozenset[str]] = {
    c: _protocol_methods(c)
    for c in (
        DingCapability,
        QueryCapability,
        RecallCapability,
        BatchCapability,
        CardCapability,
        DownloadCapability,
        AICapability,
        PluginCapability,
        GroupCapability,
        EmotionCapability,
    )
}


def has_capability(peer: Any, capability: type) -> bool:
    """检查 peer 是否实现指定 Capability 的所有方法.

    duck-typed 检查: 用 ``hasattr`` + callable 判断, 方法清单从 Protocol 自动推导.
    比 ``isinstance(peer, DingCapability)`` 更宽松, 允许非显式继承 Mixin 的类.

    Args:
        peer: Peer 实例 (BotInstance / ErpInstance).
        capability: Capability Protocol 类型 (如 DingCapability).

    Returns:
        bool: peer 是否实现了该 capability 的所有方法.

    Raises:
        KeyError: 传入未注册的 capability (非 ports.py 定义的 10 个 Protocol).
            只接受已知 Capability, 不接受任意类型现推导 —— 否则拼错的类型
            名会静默返回 False, 掩盖调用方 bug.
    """
    try:
        methods = _CAPABILITY_METHODS[capability]
    except KeyError as exc:
        msg = (
            f"未知 Capability {capability!r}; "
            "只接受 ports.py 定义的 10 个 Capability Protocol"
        )
        raise KeyError(msg) from exc
    return all(callable(getattr(peer, m, None)) for m in methods)


__all__ = [
    "has_capability",
    "AICapability",
    "BatchCapability",
    "CardCapability",
    "DingCapability",
    "DownloadCapability",
    "EmotionCapability",
    "GroupCapability",
    "PluginCapability",
    "QueryCapability",
    "RecallCapability",
]
