# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""msgspec 序列化辅助 - 与 App 解耦, 避免 __init__.py 含非 re-export 代码.

RUF067 规定 ``__init__.py`` 仅允许 docstring / import / re-export, 所以 ``_dump`` /
``_enc_hook`` 都搬到这里.

设计要点(彻底解决了早期实现的并发/全局污染问题):
- 早期实现把 ``_depth_counter`` 作为模块级 ``dict``, 出现两个互相冲突的副作用:
  1) ``_dump([a, b])`` 在跨协程并发调用时会被另一协程的 ``pop`` 干扰深度判断
  2) 测试用 ``_depth_counter.clear()`` 清空全局, 后续测试拿到不预期的状态
- 修复方案: 把"当前路径上的对象集合"作为参数显式传, 而不是模块级可变状态;
  递归深度也作为参数透传, 不靠 ``len(set)`` 这类近似值估算.
  任何嵌套结构都是同一调用栈, 协程间彻底隔离.
"""

from __future__ import annotations

from typing import Any

import msgspec

# 序列化时的硬上限, 不依赖 msgspec 自身的限制 (后者会因对象复杂度变化).
_MAX_SERIALIZATION_DEPTH = 100


def _dump(intents: list[Any]) -> list[dict[str, Any]]:
    """将 Intent 列表序列化为字典列表.

    PR-11: 用 msgspec.to_builtins 替代 dataclasses.asdict, 支持嵌套的 msgspec.Struct.

    Args:
        intents: Intent 实例列表.

    Returns:
        序列化的字典列表, 供 TracePillar.record 使用.
    """
    return [
        msgspec.to_builtins(i, enc_hook=_make_enc_hook()) for i in intents
    ]


def _enc_hook(obj: Any) -> Any:
    """msgspec.to_builtins 的回退: 优先尝试 msgspec 编码, 失败则抛出.

    这是公共 ``_enc_hook`` 入口, 兼容历史调用方; 等价于 ``_make_enc_hook()(obj)``.

    Args:
        obj: 待编码对象.

    Returns:
        编码后的基础类型 (dict / list / 标量).
    """
    return _make_enc_hook()(obj)


def _make_enc_hook() -> EncHook:
    """构造一个绑定到当前调用栈的 ``enc_hook``.

    每次 ``msgspec.to_builtins`` 入口都生成一个独立的 ``EncHook`` 实例,
    这样:
    - 不同的 ``_dump`` / ``to_builtins`` 调用之间互不干扰 (无模块级可变状态);
    - 同一个调用栈内的递归 (父 -> 子 -> 父) 自动维护 ``seen`` 集合;
    - 跨协程/线程调用天然隔离, asyncio 单线程下同样安全.

    Returns:
        EncHook 实例. 直接作为 ``enc_hook=...`` 参数传给 ``msgspec.to_builtins``.
    """
    return EncHook()


class EncHook:
    """``msgspec.to_builtins`` 的 ``enc_hook`` 实现, per-call 栈隔离.

    - ``seen``: 当前调用栈上已经出现过的对象 ``id`` 集合, 用于循环检测.
    - ``depth``: 当前递归深度 (从 0 开始, 每进一层 msgspec 子调用就 +1).

    实例本身就是 enc_hook: ``msgspec.to_builtins(x, enc_hook=hook)``.
    """

    __slots__ = ("_depth", "_seen_ids")

    def __init__(self) -> None:
        self._seen_ids: set[int] = set()
        self._depth = 0

    def __call__(self, obj: Any) -> Any:
        if not isinstance(obj, msgspec.Struct):
            msg = f"Cannot encode type: {type(obj).__name__}"
            raise NotImplementedError(msg)

        obj_id = id(obj)
        if obj_id in self._seen_ids:
            msg = (
                f"检测到循环引用: {type(obj).__name__} 已出现在路径上."
                "请检查 Intent/Envelope 结构是否存在对象环."
            )
            raise RecursionError(msg)

        if self._depth >= _MAX_SERIALIZATION_DEPTH:
            msg = (
                f"序列化深度超过 {_MAX_SERIALIZATION_DEPTH} 层, 可能存在深嵌套或循环引用."
                f"最后处理的类型: {type(obj).__name__}"
            )
            raise RecursionError(msg)

        self._seen_ids.add(obj_id)
        self._depth += 1
        try:
            return msgspec.to_builtins(obj, enc_hook=self)
        finally:
            self._depth -= 1
            self._seen_ids.discard(obj_id)


__all__ = ["EncHook", "_dump", "_enc_hook", "_make_enc_hook"]
