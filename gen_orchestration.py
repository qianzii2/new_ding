"""Generate _orchestration.py correctly."""
import textwrap

content = textwrap.dedent("""\
    # Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
    \"\"\"Intent fan-out 编排层.
    
    从 sender.py 拆分出来, 包含:
    - _group_intents: 按 (kind, target_key) 分桶
    - _intent_to_dict: Intent -> dict (供 Rust orchestrator.plan() 使用)
    - _send_one_with_resilience: 带熔断+重试的单 Intent 发送
    - _fanout_group: 对一组 Intent 执行并发 fan-out
    
    sender.py 通过 from . import _orchestration 导入并 re-export,
    保持 from corepkg.runtime.sender import _group_intents 路径可用.
    \"\"\"
    
    from __future__ import annotations
    
    import asyncio
    from collections.abc import Sequence
    from typing import TYPE_CHECKING, Any
    
    import anyio
    
    from corepkg.runtime.logging import get_logger
    from corepkg.runtime.resilience import (
        CircuitBreaker,
        RetryConfig,
        with_retry,
    )
    
    if TYPE_CHECKING:
        from corepkg.contracts.envelope import Target
        from corepkg.contracts.intent import Intent
    
    logger = get_logger(__name__)
    
    
    def _group_intents(
        intents: Sequence["Intent"],
        default_targets: Sequence["Target"],
    ) -> dict[tuple[str, tuple[str, str]], list["Intent"]]:
        \"\"\"按 (kind, target_key) 把 Intent 分组,每组一次 fan_out.\"\"\"
        bucket: dict[tuple[str, tuple[str, str]], list["Intent"]] = {}
        for intent in intents:
            target = intent.target
            if target is None:
                if not default_targets:
                    logger.debug("intent 无 target 且无默认 target | kind=%s", intent.kind)
                    continue
                target = default_targets[0]
            key = (intent.kind, (target.kind, target.name))
            bucket.setdefault(key, []).append(intent)
        return bucket
    
    
    def _intent_to_dict(intent: "Intent") -> dict[str, Any]:
        \"\"\"把 Intent 转成 dict (供 Rust orchestrator.plan() 使用).\"\"\"
        result: dict[str, Any] = {"kind": intent.kind}
        if intent.target is not None:
            result["target"] = intent.target.name
        return result
    
    
    async def _send_one_with_resilience(
        intent: "Intent",
        *,
        target_name: str,
        peer: Any,
        breaker: CircuitBreaker,
        cfg: RetryConfig,
        _handle_fn: Any,
    ) -> Any:
        \"\"\"带熔断+重试地执行单条 Intent; 隔离最终失败.\"\"\"
        from corepkg.runtime.sender import (
            CircuitOpenError,
            DeliveryResult,
            IntentExecutionError,
        )
    
        try:
    
            async def _do_send() -> Any:
                return await _handle_fn(intent, target_name)
    
            return await with_retry(_do_send, config=cfg, circuit_breaker=breaker)
        except CircuitOpenError:
            logger.warning(
                "CircuitBreaker 打开, 拒绝发送 | target=%s | breaker=%s",
                target_name,
                breaker.name,
            )
            return DeliveryResult(intent=intent, success=False, error="circuit_open")
        except IntentExecutionError as exc:
            logger.warning(
                "Intent 重试耗尽仍失败 | target=%s | kind=%s | error=%s",
                target_name,
                intent.kind,
                exc,
            )
            return DeliveryResult(intent=intent, success=False, error=str(exc))
        except Exception as exc:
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
        breaker: CircuitBreaker,
        cfg: RetryConfig,
        use_anyio: bool,
        _handle_fn: Any,
    ) -> list[Any]:
        \"\"\"对一组 Intent 执行实际 fan-out.\"\"\"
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
                        _handle_fn=_handle_fn,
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
                    _handle_fn=_handle_fn,
                )
                for intent in group
            ),
        )
    
    
    __all__ = [
        "_fanout_group",
        "_group_intents",
        "_intent_to_dict",
        "_send_one_with_resilience",
    ]
""").strip()

with open('corepkg/runtime/_orchestration.py', 'w', encoding='utf-8') as f:
    f.write(content + '\n')

print('Written successfully')
