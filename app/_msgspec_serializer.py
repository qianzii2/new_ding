# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""msgspec 序列化辅助 - 与 App 解耦,避免 __init__.py 含非 re-export 代码。.

RUF067 规定 ``__init__.py`` 仅允许 docstring / import / re-export,
所以 ``_dump`` / ``_enc_hook`` / ``_depth_counter`` 都搬到这里。
"""

from __future__ import annotations

from typing import Any

import msgspec

# Recursion depth counter, maintains state across calls
_depth_counter: dict[int, int] = {}
_MAX_SERIALIZATION_DEPTH = 100


def _dump(intents: list[Any]) -> list[dict[str, Any]]:
    """将 Intent 列表序列化为字典列表.

    PR-11: Use msgspec.to_builtins instead of dataclasses.asdict, supports nested msgspec.Struct.

    Args:
        intents: Intent 实例列表.

    Returns:
        序列化的字典列表,供 TracePillar.record 使用.
    """
    return [msgspec.to_builtins(i, enc_hook=_enc_hook) for i in intents]


def _enc_hook(obj: Any) -> Any:
    """Fallback for msgspec.to_builtins: try msgspec encoding for unknown types, else raise.

    Args:
        obj: Object to encode.

    Returns:
        Encoded basic type (dict/list/scalar).

    Raises:
        NotImplementedError: If object is not msgspec.Struct.
        RecursionError: If circular reference detected or depth exceeds MAX.
    """
    if not isinstance(obj, msgspec.Struct):
        msg = f"Cannot encode type: {type(obj).__name__}"
        raise NotImplementedError(msg)

    # Track objects in the access path using id(obj) as key
    obj_id = id(obj)
    # Calculate current recursion depth (estimated by key count in _depth_counter)
    current_depth = len(_depth_counter)

    if obj_id in _depth_counter:
        msg = (
            f"Circular reference detected: {type(obj).__name__} already appeared in path. "
            "Check Intent/Envelope structure for object cycles."
        )
        raise RecursionError(msg)

    if current_depth > _MAX_SERIALIZATION_DEPTH:
        msg = (
            f"Serialization depth exceeds {_MAX_SERIALIZATION_DEPTH} levels, "
            "possible deep nesting or circular reference. "
            f"Last processed type: {type(obj).__name__}"
        )
        raise RecursionError(msg)

    _depth_counter[obj_id] = current_depth + 1
    try:
        return msgspec.to_builtins(obj, enc_hook=_enc_hook)
    finally:
        # 清理计数,允许同对象在并行序列化中出现
        _depth_counter.pop(obj_id, None)


__all__ = ["_depth_counter", "_dump", "_enc_hook"]
