# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Intent fan-out 编排层.

职责边界:
- ``_send_one_with_resilience``: 带熔断+重试的单条发送
- ``_fanout_group``: 对一组 Intent 执行并发 fan-out
- ``_intent_to_dict``: Intent -> dict (供 Rust orchestrator.plan() 使用)
- ``_handle_intent``: 单次发送 + 失败抛异常

本模块是 ``sender.py`` 的编排子模块.
依赖 ``sender.DeliveryResult`` 和 ``sender.IntentExecutionError``，
使用 late import 打破循环 (``_orchestration -> sender -> _orchestration``).
"""

from __future__ import annotations

import anyio
from typing import TYPE_CHECKING, Any

from corepkg.runtime.logging import get_logger
from corepkg.runtime.resilience import CircuitOpenError

if TYPE_CHECKING:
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
    from corepkg.runtime.sender import DeliveryResult, IntentExecutionError

    try:

        async def _do_send() -> Any:
            return await _handle_intent(peer, intent, target_name, dispatch_fn)

        return await with_retry(_do_send, config=cfg, circuit_breaker=breaker)
    except Exception as exc:
        if isinstance(exc, CircuitOpenError):
            logger.warning(
                "CircuitBreaker 打开, 拒绝发送 | target=%s | breaker=%s",
                target_name,
                breaker.name,
            )
            return DeliveryResult(intent=intent, success=False, error="circuit_open")
        if isinstance(exc, IntentExecutionError):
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


async def _fanout_group(
    group: list["Intent"],
    *,
    target_name: str,
    peer: Any,
    breaker: Any,
    cfg: Any,
    dispatch_fn: Any = None,
) -> list[Any]:
    """对一组 Intent 执行并发 fan-out (统一走 anyio task group).

    结果按输入顺序返回 (index 写回), 与 asyncio.gather 的保序语义一致.
    注意: 不要用 ``results.append(...)`` -- start_soon 是谁先完成谁先写,
    会打乱 delivery 顺序, 影响下游 MessageDelivered 事件发布顺序.
    """
    results: list[Any] = [None] * len(group)

    async def _collect(index: int, intent: "Intent") -> None:
        results[index] = await _send_one_with_resilience(
            intent,
            target_name=target_name,
            peer=peer,
            breaker=breaker,
            cfg=cfg,
            dispatch_fn=dispatch_fn,
        )

    async with anyio.create_task_group() as tg:
        for i, intent in enumerate(group):
            tg.start_soon(_collect, i, intent)  # type: ignore[arg-type]
    return results


def _intent_to_dict(intent: "Intent") -> dict[str, Any]:
    """把 Intent 转成 dict (供 Rust orchestrator.plan() 使用)."""
    result: dict[str, Any] = {"kind": intent.kind}
    if intent.target is not None:
        result["target"] = intent.target.name
    return result


__all__ = [
    "_fanout_group",
    "_handle_intent",
    "_intent_to_dict",
    "_send_one_with_resilience",
]
