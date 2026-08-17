# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""stamp_intent 工具 — 给 Intent 注入 env_id / trace_id / fallback_target.

从 ``intent/__init__.py`` 拆分出来, 减小 __init__.py 体积.
"""

from __future__ import annotations

from typing import Any

import msgspec

from ._base import Intent, Target


def stamp_intent(
    intent: Intent,
    *,
    env_id: str = "",
    trace_id: str = "",
    fallback_target: Target | None = None,
) -> Intent:
    """回填 ``env_id`` / ``trace_id``, ``target`` 缺省时按 ``fallback_target`` 兜底.

    三处独立判断"仅当空才回填",避免覆盖上游已设置的值:
    - ``env_id``: 空字符串才回填 (handler 主动设置的优先);
    - ``trace_id``: 空字符串才回填, 且传入值非空;
    - ``target``: Intent.target 为 None 时, 用 ``fallback_target`` 兜底 (handler spec 的
      ``send_to`` 列表就是给这条路径用).

    ``Intent`` 是 ``frozen=True``, 用 ``msgspec.structs.replace`` 构造新实例; 当三个字段
    都不需要更新时直接返回原对象, 避免无谓拷贝.

    统一入口: 所有 Intent stamp 逻辑集中于此函数。调用方传入
    ``env_id`` / ``trace_id`` / ``fallback_target`` 即可完成元信息注入。

    Args:
        intent: 待回填的 Intent.
        env_id: 上游 envelope.id; 仅在 ``intent.env_id`` 为空时回填.
        trace_id: 上游 trace_id; 仅在 ``intent.trace_id`` 为空时回填.
        fallback_target: ``intent.target`` 为 None 时的兜底目标; None 表示不兜底.

    Returns:
        Intent: 已注入元信息的新 Intent (若原本已存在则保留原值; 否则返回新构造实例).
    """
    updates: dict[str, Any] = {}
    if env_id and not intent.env_id:
        updates["env_id"] = env_id
    if trace_id and not intent.trace_id:
        updates["trace_id"] = trace_id
    if intent.target is None and fallback_target is not None:
        updates["target"] = fallback_target
    if not updates:
        return intent
    return msgspec.structs.replace(intent, **updates)


__all__ = ["stamp_intent"]