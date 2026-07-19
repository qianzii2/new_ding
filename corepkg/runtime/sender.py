"""Sender + SendResult + NotSupportedForErpError。

Sender 是每个 handler 调用一次 send 创建的内部对象,不持有外部状态。

阶段3:统一收集 Intent,不立即 fan-out
- await send.text() / image() / file() 现在只是把 Intent 追加到 _recorded_intents
- 实际发送由 App.dispatch 在 collect_intents 后调用 apply_intents() 完成
- handler 也可以选择 return [SendText(...)] 风格;两条路径合并到同一个 Intent 列表

阶段6:集成 resilience(重试+熔断)
- 每个 peer 独立持有 CircuitBreaker
- apply_intents 调用前检查熔断状态
- 发送失败自动重试(指数退避+jitter)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Sequence

import msgspec

from ..contracts.envelope import Envelope, Target
from ..contracts.intent import Intent, SendFile, SendImage, SendText
from .logging import get_logger
from .peer import PeerRegistry
from .resilience import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitOpenError,
    CircuitState,
    RetryConfig,
    with_retry,
)

logger = get_logger(__name__)


# ============================================================
# 熔断器管理器
# ============================================================

class CircuitBreakerRegistry:
    """按 peer name 管理独立的熔断器。

    每个 peer 一个熔断器,避免某个 peer 故障影响其他 peer。
    默认配置:连续 5 次失败后熔断,30 秒后半开探测。
    """

    def __init__(self, config: CircuitBreakerConfig | None = None) -> None:
        self._config = config or CircuitBreakerConfig()
        self._breakers: dict[str, CircuitBreaker] = {}
        self._lock = asyncio.Lock()

    async def get_or_create(self, name: str) -> CircuitBreaker:
        """获取或创建指定 name 的熔断器"""
        if name not in self._breakers:
            async with self._lock:
                # 双重检查（已有其他协程在锁内创建）
                if name not in self._breakers:
                    self._breakers[name] = CircuitBreaker(
                        config=self._config,
                        name=name,
                    )
        return self._breakers[name]

    def get_stats(self) -> dict[str, dict]:
        """获取所有熔断器状态"""
        return {name: cb.get_stats() for name, cb in self._breakers.items()}

    def reset(self, name: str | None = None) -> None:
        """重置熔断器状态"""
        if name is None:
            for cb in self._breakers.values():
                cb._state = CircuitState.CLOSED
                cb._failure_count = 0
                cb._success_count = 0
        elif name in self._breakers:
            cb = self._breakers[name]
            cb._state = CircuitState.CLOSED
            cb._failure_count = 0
            cb._success_count = 0


# 全局默认重试配置
DEFAULT_RETRY_CONFIG = RetryConfig(
    max_attempts=3,
    base_delay=1.0,
    max_delay=30.0,
    backoff_factor=2.0,
    jitter=0.3,
)


# ============================================================
# 异常定义
# ============================================================

class NotSupportedForErpError(TypeError):
    """ErpTarget 上调用了 Bot 专属方法(at / is_at_all)。"""


@dataclass(frozen=True)
class SendResult:
    succeeded: int = 0
    failed: int = 0
    errors: dict[str, str] = field(default_factory=dict)

    def merge(self, other: "SendResult") -> "SendResult":
        return SendResult(
            succeeded=self.succeeded + other.succeeded,
            failed=self.failed + other.failed,
            errors={**self.errors, **other.errors},
        )


class Sender:
    """Handler 调 send.text/file/... → 把 Intent 追加到 _recorded_intents。

    注意:阶段3 起,这里不再实际 fan-out;统一由 App.dispatch 在 collect_intents
    后调 apply_intents() 执行实际发送。
    """

    def __init__(
        self,
        *,
        handler_targets: Sequence[Target],
        env: Envelope,
        peers: PeerRegistry,
        allow_echo: bool = False,
    ) -> None:
        self._env = env
        self._peers = peers
        self._allow_echo = allow_echo
        self._targets = _resolve_targets(
            handler_targets=list(handler_targets),
            env=env,
            allow_echo=allow_echo,
        )
        self._recorded_intents: list[Intent] = []

    @property
    def targets(self) -> tuple[Target, ...]:
        return self._targets

    def intents(self) -> list[Intent]:
        """返回通过 send.* 调用累积的 Intent 列表(handler 内部读取用)。"""
        return list(self._recorded_intents)

    # ----- 旧 API:把 send.* 翻译成 Intent 并累积(向后兼容)-------------

    def _record(self, intent: Intent) -> Intent:
        """把 Intent 注入 env_id(PR-7)+ trace_id 并累积。

        PR-11:Intent 改 msgspec.Struct 后,用 msgspec.structs.replace 替换 dataclasses.replace。
        """
        stamped = msgspec.structs.replace(
            intent,
            env_id=self._env.id or intent.env_id,
            trace_id=self._env.trace_id or intent.trace_id,
        )
        self._recorded_intents.append(stamped)
        return stamped

    async def text(
        self,
        content: str,
        *,
        at: list[str] | None = None,
        is_at_all: bool = False,
    ) -> SendResult:
        if any(t.kind == "erp" for t in self._targets) and (at or is_at_all):
            raise NotSupportedForErpError(
                "at/is_at_all 仅支持 BotTarget,不能在含 ErpTarget 时调用",
            )
        # 把一次 send.text() 翻译成多个 Intent(每个 target 一个)
        for t in self._targets:
            self._record(SendText(
                content, target=t, at=at, is_at_all=is_at_all,
            ))
        # 返回空 SendResult 表示"已记录,等待 apply_intents 实际发送"
        return SendResult()

    async def image(self, path_or_url: str) -> SendResult:
        for t in self._targets:
            self._record(SendImage(path_or_url, target=t))
        return SendResult()

    async def file(self, path: str) -> SendResult:
        for t in self._targets:
            self._record(SendFile(path, target=t))
        return SendResult()

    # ----- 新 API:按 target 显式声明 Intent(给 D2 风格 handler)--------

    def send_text_to(
        self,
        target: Target,
        content: str,
        *,
        at: list[str] | None = None,
        is_at_all: bool = False,
    ) -> Intent:
        intent = SendText(content, target=target, at=at, is_at_all=is_at_all)
        return self._record(intent)

    def send_image_to(self, target: Target, path_or_url: str) -> Intent:
        intent = SendImage(path_or_url, target=target)
        return self._record(intent)

    def send_file_to(self, target: Target, path: str) -> Intent:
        intent = SendFile(path, target=target)
        return self._record(intent)

    # ----- 内部 --------------------------------------------------------


def _resolve_targets(
    *,
    handler_targets: list[Target],
    env: Envelope,
    allow_echo: bool,
) -> tuple[Target, ...]:
    """合并 handler_targets ∪ env.reply_to,去重(按 kind+name),过滤 echo。"""
    merged: list[Target] = list(handler_targets)
    if env.reply_to is not None:
        merged.append(env.reply_to)
    seen: set[tuple[str, str]] = set()
    out: list[Target] = []
    for t in merged:
        key = (t.kind, t.name)
        if key in seen:
            continue
        seen.add(key)
        if not allow_echo and env.source is not None and t.name == env.source.name:
            # 自发自收保护
            logger.debug("skip echo target | name=%s | kind=%s", t.name, t.kind)
            continue
        out.append(t)
    return tuple(out)


# ---------------------------------------------------------------------------
# D2:把 Intent 列表实际 fan-out 到 Peer(给 Container/SendPillar 用)
# ---------------------------------------------------------------------------

async def apply_intents(
    intents: Sequence[Intent],
    *,
    peers: PeerRegistry,
    default_targets: Sequence[Target] = (),
    use_anyio: bool = False,
    circuit_breakers: CircuitBreakerRegistry | None = None,
    retry_config: RetryConfig | None = None,
) -> SendResult:
    """执行 Intent 列表,合并所有 SendResult。

    行为约定:
    - Intent.target 为 None 时使用 default_targets 第一个(若存在);
      但 PR-18 后,正常路径下 matching._stamp 已经按 spec.send_to 注入,
      default_targets 仅作为逃逸兜底,实际不会触发。
    - 多个 Intent 共享同一个 peer 时,合并到一次 fan_out。
    - use_anyio=True 时同组 Intent 用 anyio.create_task_group 并发;
      use_anyio=False(默认)走 asyncio.gather。

    阶段6:resilience 支持
    - circuit_breakers: 每个 peer 的熔断器注册表
    - retry_config: 重试配置,默认 3 次指数退避

    PR-18:删除 idempotency_cache 参数。Idempotency 已经在 App.dispatch 层做掉了,
    这里是 fan-out 纯逻辑,不应再做去重(否则同一 env_id 的多个 Intent
    也只发一次,违反"返回 N 个 Intent = 实际发 N 次"契约)。
    """
    if not intents:
        return SendResult()

    # 熔断器和重试配置
    breakers = circuit_breakers or CircuitBreakerRegistry()
    cfg = retry_config or DEFAULT_RETRY_CONFIG

    # 按 (kind, target_key) 分组,每组一次 fan_out
    bucket: dict[tuple[str, tuple[str, str]], list[Intent]] = {}
    for intent in intents:
        target = intent.target
        if target is None:
            if not default_targets:
                logger.debug("intent 无 target 且无默认 target | kind=%s", intent.kind)
                continue
            target = default_targets[0]
        key = (intent.kind, (target.kind, target.name))
        bucket.setdefault(key, []).append(intent)

    merged = SendResult()
    for (kind, target_key), group in bucket.items():
        target_kind, target_name = target_key
        try:
            peer = peers.get(target_name)
        except KeyError as exc:
            merged = merged.merge(SendResult(failed=len(group), errors={target_name: str(exc)}))
            continue

        # 获取该 peer 的熔断器（get_or_create 现在是 async，支持并发安全的双重检查锁定）
        breaker = await breakers.get_or_create(target_name)

        async def _do_send(intent: Intent) -> tuple[str, bool, str | None]:
            """执行单次发送(无重试)。按 intent.target.kind 分发 peer-specific kwargs,
            避免给 BotInstance 传 message_type / 给 ErpInstance 传 window 这类 TypeError。
            """
            i = intent
            target = i.target
            try:
                if i.kind == "send_text":
                    # 按 target.kind 组装 kwargs:只传 peer 支持的参数
                    text_kwargs: dict[str, Any] = {}
                    if target is not None:
                        if target.kind == "bot":
                            if target.window is not None:
                                text_kwargs["window"] = target.window
                        elif target.kind == "erp":
                            if target.message_type is not None:
                                text_kwargs["message_type"] = target.message_type
                    ok = await peer.send_text(
                        i.payload.get("text", ""),
                        at=i.payload.get("at"),
                        is_at_all=i.payload.get("is_at_all", False),
                        **text_kwargs,
                    )
                elif i.kind == "send_image":
                    img_kwargs: dict[str, Any] = {}
                    if target is not None and target.kind == "bot" and target.window is not None:
                        img_kwargs["window"] = target.window
                    elif target is not None and target.kind == "erp" and target.message_type is not None:
                        img_kwargs["message_type"] = target.message_type
                    ok = await peer.send_image(
                        i.payload.get("path_or_url", ""), **img_kwargs,
                    )
                elif i.kind == "send_file":
                    file_kwargs: dict[str, Any] = {}
                    if target is not None and target.kind == "bot" and target.window is not None:
                        file_kwargs["window"] = target.window
                    elif target is not None and target.kind == "erp" and target.message_type is not None:
                        file_kwargs["message_type"] = target.message_type
                    ok = await peer.send_file(
                        i.payload.get("path", ""), **file_kwargs,
                    )
                else:
                    logger.debug("未处理 intent.kind=%s,跳过", i.kind)
                    return target_name, True, None
                return target_name, bool(ok), None if ok else "send returned False"
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "apply_intents 异常 | target=%s | kind=%s | %s: %s",
                    target_name, i.kind, type(exc).__name__, exc,
                )
                return target_name, False, f"{type(exc).__name__}: {exc}"

        async def _run_one(intent: Intent) -> tuple[str, bool, str | None]:
            """带重试和熔断的单次发送"""
            # 注意:lambda 捕获循环变量需要用默认参数避免闭包问题
            try:
                return await with_retry(
                    lambda i=intent: _do_send(i),
                    config=cfg,
                    circuit_breaker=breaker,
                )
            except CircuitOpenError:
                logger.warning(
                    "熔断打开,拒绝发送 | target=%s | breaker=%s",
                    target_name, breaker.name,
                )
                return target_name, False, "circuit_open"

        if use_anyio:
            import anyio
            results: list[tuple[str, bool, str | None]] = []

            async def _collect(intent: Intent) -> None:
                results.append(await _run_one(intent))

            async with anyio.create_task_group() as tg:
                for intent in group:
                    tg.start_soon(_collect, intent)
        else:
            results = await asyncio.gather(*(_run_one(i) for i in group))
        for name, ok, err in results:
            if ok:
                merged = merged.merge(SendResult(succeeded=1))
            else:
                merged = merged.merge(SendResult(failed=1, errors={name: err or "unknown"}))
    return merged


__all__ = [
    "Sender",
    "SendResult",
    "NotSupportedForErpError",
    "apply_intents",
    # resilience
    "CircuitBreakerRegistry",
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "CircuitState",
    "CircuitOpenError",
    "RetryConfig",
    "DEFAULT_RETRY_CONFIG",
]
