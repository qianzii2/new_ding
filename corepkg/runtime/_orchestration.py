# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Intent fan-out 编排层.

职责边界:
- ``_group_intents``: 按 (kind, target) 将 Intent 分桶
- ``_send_one_with_resilience``: 带熔断+重试的单条发送
- ``_fanout_group``: 对一组 Intent 执行并发或串行 fan-out
- ``_intent_to_dict``: Intent -> dict (供 Rust orchestrator.plan() 使用)
- ``_handle_intent``: 单次发送 + 失败抛异常

本模块是 ``sender.py`` 的编排子模块.
依赖 ``sender.DeliveryResult`` 和 ``sender.IntentExecutionError``，
使用 late import 打破循环 (``_orchestration -> sender -> _orchestration``).
"""

from __future__ import annotations

import anyio
import asyncio
from typing import TYPE_CHECKING, Any

from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Sequence

    from corepkg.contracts.envelope import Target
    from corepkg.contracts.intent import Intent

logger = get_logger(__name__)


# ============================================================
# 核心编排函数
# ============================================================


async def _handle_intent(
    peer: Any,
    intent: "Intent",
    target_name: str,
    dispatch_fn: Any = None,
) -> Any:
    """执行单次发送;失败必须抛异常,才能进入重试器."""
    from corepkg.runtime._intent_registry import dispatch_intent
    from corepkg.runtime.sender import DeliveryResult, IntentExecutionError

    dispatch_fn = dispatch_fn or dispatch_intent
    try:
        ok = await dispatch_fn(peer, intent, intent.target)
    except Exception as exc:
        msg = f"{type(exc).__name__}: {exc}"
        raise IntentExecutionError(msg) from exc
    if not ok:
        msg = f"peer {target_name!r} 发送返回 False"
        raise IntentExecutionError(msg)
    return DeliveryResult(intent=intent, success=True)


async def _send_one_with_resilience(
    intent: "Intent",
    *,
    target_name: str,
    peer: Any,
    breaker: Any,
    cfg: Any,
    dispatch_fn: Any = None,
) -> Any:
    """带熔断+重试地执行单条 Intent; 隔离最终失败."""
    from corepkg.runtime.resilience import with_retry
    from corepkg.runtime.sender import DeliveryResult

    try:

        async def _do_send() -> Any:
            return await _handle_intent(peer, intent, target_name, dispatch_fn)

        return await with_retry(_do_send, config=cfg, circuit_breaker=breaker)
    except Exception as exc:
        exc_name = type(exc).__name__
        if exc_name == "CircuitOpenError":
            logger.warning(
                "CircuitBreaker 打开, 拒绝发送 | target=%s | breaker=%s",
                target_name,
                breaker.name,
            )
            return DeliveryResult(intent=intent, success=False, error="circuit_open")
        if exc_name == "IntentExecutionError":
            logger.warning(
                "Intent 重试耗尽仍失败 | target=%s | kind=%s | error=%s",
                target_name,
                intent.kind,
                exc,
            )
            return DeliveryResult(intent=intent, success=False, error=str(exc))
        logger.exception(
            "Intent 异常且非 retryable | target=%s | kind=%s",
            target_name,
            intent.kind,
        )
        return DeliveryResult(
            intent=intent,
            success=False,
            error=f"{type(exc).__name__}: {exc}",
        )


def _group_intents(
    intents: "Sequence[Intent]",
    default_targets: "Sequence[Target]",
) -> dict[tuple[str, tuple[str, str]], list["Intent"]]:
    """按 (kind, target_key) 把 Intent 分桶,每桶一次 fan_out."""
    bucket: dict[tuple[str, tuple[str, str]], list["Intent"]] = {}
    for intent in intents:
        target = intent.target
        if target is None:
            if not default_targets:
                logger.debug(
                    "intent 无 target 且无默认 target | kind=%s", intent.kind,
                )
                continue
            target = default_targets[0]
        key = (intent.kind, (target.kind, target.name))
        bucket.setdefault(key, []).append(intent)
    return bucket


async def _fanout_group(
    group: list["Intent"],
    *,
    target_name: str,
    peer: Any,
    breaker: Any,
    cfg: Any,
    use_anyio: bool,
    dispatch_fn: Any = None,
) -> list[Any]:
    """对一组 Intent 执行实际 fan-out."""
    if use_anyio:
        results: list[Any] = []

        async def _collect(intent: "Intent") -> None:
            results.append(
                await _send_one_with_resilience(
                    intent,
                    target_name=target_name,
                    peer=peer,
                    breaker=breaker,
                    cfg=cfg,
                    dispatch_fn=dispatch_fn,
                ),
            )

        async with anyio.create_task_group() as tg:
            for intent in group:
                tg.start_soon(_collect, intent)  # type: ignore[arg-type]
        return results
    return await asyncio.gather(
        *(
            _send_one_with_resilience(
                intent,  # type: ignore[arg-type]
                target_name=target_name,
                peer=peer,
                breaker=breaker,
                cfg=cfg,
                dispatch_fn=dispatch_fn,
            )
            for intent in group
        ),
    )


def _intent_to_dict(intent: "Intent") -> dict[str, Any]:
    """把 Intent 转成 dict (供 Rust orchestrator.plan() 使用)."""
    result: dict[str, Any] = {"kind": intent.kind}
    if intent.target is not None:
        result["target"] = intent.target.name
    return result


__all__ = [
    "_fanout_group",
    "_group_intents",
    "_handle_intent",
    "_intent_to_dict",
    "_send_one_with_resilience",
]
