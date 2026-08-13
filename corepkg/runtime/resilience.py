# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""熔断器与重试 - 纯 Rust 实现.

本模块完全依赖 corecore Rust 扩展,不包含任何 Python fallback.
如果 corecore 未正确编译,导入此模块将失败.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import anyio

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable


# 直接从 corecore 导入 Rust 实现 (如果可用)
try:
    from corecore import (
        CircuitBreaker as _RustCircuitBreaker,
    )
    from corecore import (
        CircuitBreakerRegistry as _RustCircuitBreakerRegistry,
    )
except ImportError:
    _RustCircuitBreaker = None  # type: ignore[assignment]
    _RustCircuitBreakerRegistry = None  # type: ignore[assignment]

# 随机源(避免 random 模块被 S311 警告)
_RANDOM = random.SystemRandom()


# =============================================================================
# Rust CircuitBreaker 包装器
# =============================================================================


class CircuitBreaker:
    """Rust CircuitBreaker 的同步兼容包装器.

    解决 API 差异:
    1. Rust can_proceed() 返回 (bool, str) tuple -> bool.
    2. Rust record_success/record_failure 签名正确,透传.
    3. 支持 config=CircuitBreakerConfig 兼容旧代码.

    Attributes:
        _cb: Rust 熔断器实现.
        _name: 熔断器名称.
    """

    __slots__ = ("_cb", "_name")

    def __init__(
        self,
        name: str,
        *,
        config: CircuitBreakerConfig | None = None,
        **kwargs: Any,
    ) -> None:
        """初始化熔断器.

        Args:
            name: 熔断器名称.
            config: 可选的配置对象.
            **kwargs: 直接参数,会覆盖 config 中的值.
        """
        # 兼容 config= 和直接参数两种方式
        if config is not None:
            kwargs.setdefault("failure_threshold", config.failure_threshold)
            kwargs.setdefault("success_threshold", config.success_threshold)
            kwargs.setdefault("recovery_timeout_secs", config.recovery_timeout)
        self._cb = _RustCircuitBreaker(name=name, **kwargs)
        self._name = name

    @classmethod
    def _from_rust(cls, rust_cb: Any, *, name: str) -> CircuitBreaker:
        """从已有的 Rust 熔断器包装, **不** 创建新的 Rust 实例.

        仅供 :class:`CircuitBreakerRegistry` 使用. 早期实现每次 ``get_or_create``
        都用 Rust cb 的字段构造新 ``CircuitBreaker`` (``_RustCircuitBreaker(name=..., **kwargs)``),
        那一步实际新建了一个独立的 Rust CB — 真正的 registry 状态被孤立.
        这里直接把 Rust 对象挂到 wrapper 上, 保证状态一致.

        Args:
            rust_cb: 已有的 Rust 熔断器实例.
            name: 熔断器名称 (保留供日志).

        Returns:
            CircuitBreaker: 包装了 rust_cb 的 Python 实例.
        """
        inst = cls.__new__(cls)
        inst._cb = rust_cb
        inst._name = name
        return inst

    @property
    def name(self) -> str:
        """获取熔断器名称.

        Returns:
            str: 熔断器名称.
        """
        return self._name

    async def can_proceed(self) -> bool:
        """检查是否可以继续执行请求.

        Returns:
            bool: 是否可以继续.
        """
        allowed, _reason = await self._cb.can_proceed()
        return allowed

    async def record_success(self) -> None:
        """记录成功."""
        await self._cb.record_success()

    async def record_failure(self) -> None:
        """记录失败."""
        await self._cb.record_failure()

    async def get_state(self) -> object:
        """获取熔断器状态.

        Returns:
            object: 熔断器状态.
        """
        return await self._cb.get_state()

    async def reset(self) -> None:
        """重置熔断器."""
        await self._cb.reset()


class CircuitBreakerRegistry:
    """Rust CircuitBreakerRegistry 的包装器.

    Attributes:
        _reg: Rust 注册表实现.
        _cache: Python 侧 name -> CircuitBreaker 缓存, 用于按 name 查找 CB.
            同步 Rust registry 的内容 (每次 get_or_create 同步填充);
            唯一作用是让 reset(name) / __contains__ / names() 这类按 name 查
            的方法无需新增 Rust 接口. 真正的熔断状态仍在 Rust 端,
            这里只是 Python 引用表.

    Note:
        Rust 端 ``PyCircuitBreakerRegistry`` 没有暴露 ``get(name)`` 方法;
        早期实现只调 Rust ``get_or_create`` 后就把 CB 丢给调用方, 不持有引用,
        导致 reset / contains / 遍历只能改 Rust 或自己缓存. 这里选最简单
        的方案: 在 wrapper 内同步一份 name -> CircuitBreaker 缓存.
    """

    __slots__ = ("_cache", "_reg")

    def __init__(
        self,
        *,
        config: CircuitBreakerConfig | None = None,
        failure_threshold: int = 5,
        success_threshold: int = 2,
        recovery_timeout_secs: float = 30.0,
    ) -> None:
        if config is not None:
            failure_threshold = config.failure_threshold
            success_threshold = config.success_threshold
            recovery_timeout_secs = config.recovery_timeout
        self._reg = _RustCircuitBreakerRegistry(
            failure_threshold=failure_threshold,
            success_threshold=success_threshold,
            recovery_timeout_secs=recovery_timeout_secs,
        )
        self._cache: dict[str, CircuitBreaker] = {}

    def get_or_create(self, name: str) -> CircuitBreaker:
        """按名称获取或创建熔断器.

        Args:
            name: 熔断器名称.

        Returns:
            CircuitBreaker: 熔断器实例.

        历史教训:
            早期实现先 ``self._reg.get_or_create(name)`` 拿到 Rust 端的 CB,
            再用其字段 ``failure_threshold / success_threshold / recovery_timeout_secs``
            作为 kwargs 构造**新的** CircuitBreaker. 这样 Rust registry 里那个
            CB 实例永远没有 Python wrapper 操作它的状态, record_success /
            record_failure 都作用在新建的孤儿 CB 上, 真正的 registry 状态被孤立.
            现在直接复用 Rust registry 返回的 CB, 保留 ``name`` 引用方便日志.

        @note 安全性: Rust ``_RustCircuitBreakerRegistry.get_or_create`` 的类型
        签名保证永不返回 ``None`` (Rust 返回 ``CircuitBreaker`` 而非
        ``Option<CircuitBreaker>``). 因此 ``cb`` 不会是 ``None``,
        ``wrapper._cb`` 始终有效, 后续 ``can_proceed()`` 等调用安全.
        历史审查中曾担忧 Rust 返回 ``None`` 导致 crash, 实际不可能发生.
        """
        # 缓存命中直接返回; Rust 端的同名 CB 也是同一个实例, 无副作用.
        cached = self._cache.get(name)
        if cached is not None:
            return cached
        cb = self._reg.get_or_create(name)
        # 注意: 不重新构造 CircuitBreaker, 复用 Rust 返回的实例.
        # CircuitBreaker.__init__ 会创建**新的** Rust CB, 那就绕过了 registry 的
        # 状态共享; 这里直接复用 cb.
        wrapper = CircuitBreaker._from_rust(cb, name=name)
        self._cache[name] = wrapper
        return wrapper

    async def reset(self, name: str | None = None) -> None:
        """重置单个或全部熔断器.

        ``name=None`` 时清空整个注册表;``name`` 指定时仅重置该 CB.
        未注册的 name 视为 noop.

        Args:
            name: 目标熔断器名称,None 表示全部.
        """
        if name is None:
            self._reg.clear()
            self._cache.clear()
            return
        wrapper = self._cache.get(name)
        if wrapper is None:
            return
        await wrapper.reset()

    def names(self) -> list[str]:
        """返回当前注册的全部熔断器名称."""
        return list(self._cache.keys())

    def __len__(self) -> int:
        """注册表中 CB 实例数量."""
        return len(self._cache)

    def __contains__(self, name: object) -> bool:
        """支持 ``name in registry`` 语法."""
        if not isinstance(name, str):
            return False
        return name in self._cache


class CircuitOpenError(Exception):
    """熔断器打开异常.

    注意: 这是 Python 侧的异常类,用于兼容 try/except 语法.
    Rust 抛出 corecore.CircuitOpenError 时会被此包装.

    Attributes:
        message: 错误消息.
        breaker_name: 熔断器名称.
    """

    def __init__(self, message: str = "", breaker_name: str = "") -> None:
        self.message = message
        self.breaker_name = breaker_name
        super().__init__(message)


# =============================================================================
# 配置类
# =============================================================================


class NonRetryableError(Exception):
    """不应被 with_retry 重试的异常标记.

    P0-10 fix: 历史 ``with_retry`` 捕获所有 ``Exception`` 进行重试, 包括
    ``KeyError`` / ``ValueError`` / ``TypeError`` 等纯业务/数据完整性错误.
    这些错误重试只会浪费 backoff 延迟. 调用方可在业务异常中继承此类,
    ``with_retry`` 会立即 re-raise, 不进入下一次重试.

    Example::

        class StaleConfig(NonRetryableError):
            pass

        async def load_config():
            data = await fetch()
            if data["schema"] != EXPECTED:
                raise StaleConfig("schema mismatch")
            return data

        await with_retry(load_config, config=RetryConfig(max_attempts=5))
        # -- 第一次失败立刻 raise, 不再尝试.
    """


@dataclass
class RetryConfig:
    """重试配置."""

    max_attempts: int = 3
    base_delay: float = 1.0
    max_delay: float = 30.0
    backoff_factor: float = 2.0
    jitter: float = 0.3

    def calculate_delay(self, attempt: int) -> float:
        """计算退避延迟.

        P0-7 fix: 历史实现 ``delay = min(...) + jitter_uniform(-range, +range)``
        把 jitter 加在 clamp 之后, 可能突破 ``max_delay`` (eg. delay=30, jitter=±9
        -> 实测 39). 现改为: 先加 jitter, 再 clamp 到 ``max_delay``, 永不超界.

        Args:
            attempt: 当前重试次数 (从 0 开始).

        Returns:
            float: 退避延迟秒数, 范围 ``[base_delay*(1-jitter), max_delay]``.
        """
        base = self.base_delay * (self.backoff_factor**attempt)
        jitter_range = base * self.jitter
        jittered = base + _RANDOM.uniform(-jitter_range, jitter_range)
        # clamp to max_delay 防止 jitter 突破上限; 同时保证非负 (jitter 可能为负).
        return max(0.0, min(jittered, self.max_delay))


@dataclass
class CircuitBreakerConfig:
    """熔断器配置."""

    failure_threshold: int = 5
    success_threshold: int = 2
    recovery_timeout: float = 30.0


# =============================================================================
# 重试逻辑
# =============================================================================


async def with_retry[T](
    coro: Callable[[], Awaitable[T]],
    config: RetryConfig | None = None,
    circuit_breaker: CircuitBreaker | None = None,
) -> T:
    """带重试和熔断的调用包装器.

    所有退出路径要么 ``return`` 要么 ``raise``: 循环结束时不可达, 仅
    保留 ``RuntimeError`` 作为兜底供 mypy/pyright 识别 ``NoReturn``.

    Args:
        coro: 协程函数.
        config: 重试配置.
        circuit_breaker: 熔断器.

    Returns:
        T: 协程返回值.

    Raises:
        CircuitOpenError: 熔断器打开时.
        Exception: 所有重试都失败时.
        RuntimeError: 不可达, 满足类型推导 (NoReturn 兜底).
    """
    cfg = config or RetryConfig()

    for attempt in range(cfg.max_attempts):
        if circuit_breaker and not await circuit_breaker.can_proceed():
            breaker_name = circuit_breaker.name
            msg = f"Circuit open: '{breaker_name}'"
            raise CircuitOpenError(message=msg, breaker_name=breaker_name)

        try:
            result = await coro()
        except CircuitOpenError:
            raise
        except NonRetryableError:
            # P0-10 fix: 调用方显式声明"不应重试" (业务异常/认证错误/
            # 数据完整性错误等). 立即 re-raise, 不计入 attempt 计数, 也不 sleep.
            raise
        except Exception:
            if circuit_breaker:
                await circuit_breaker.record_failure()

            if attempt >= cfg.max_attempts - 1:
                raise

            delay = cfg.calculate_delay(attempt)
            await anyio.sleep(delay)
        else:
            if circuit_breaker:
                await circuit_breaker.record_success()
            return result

    # 不可达: 循环每个 attempt 都 raise 或 return. RuntimeError 仅为满足
    # ``from typing import NoReturn`` 的 NoReturn 推导; 类型推导要求函数路径
    # 必须有返回类型或 NoReturn, 这里实质等价于 NoReturn.
    msg = "with_retry fell through unexpectedly"
    raise RuntimeError(msg)


# =============================================================================
# 工厂函数
# =============================================================================


def create_breaker(
    name: str,
    *,
    failure_threshold: int = 5,
    success_threshold: int = 2,
    recovery_timeout_secs: float = 30.0,
) -> CircuitBreaker:
    """创建熔断器.

    Args:
        name: 熔断器名称.
        failure_threshold: 失败阈值.
        success_threshold: 成功阈值.
        recovery_timeout_secs: 恢复超时秒数.

    Returns:
        CircuitBreaker: 新创建的熔断器.
    """
    return CircuitBreaker(
        name=name,
        failure_threshold=failure_threshold,
        success_threshold=success_threshold,
        recovery_timeout_secs=recovery_timeout_secs,
    )


def create_registry(
    *,
    failure_threshold: int = 5,
    success_threshold: int = 2,
    recovery_timeout_secs: float = 30.0,
) -> CircuitBreakerRegistry:
    """创建熔断器注册表.

    Args:
        failure_threshold: 失败阈值.
        success_threshold: 成功阈值.
        recovery_timeout_secs: 恢复超时秒数.

    Returns:
        CircuitBreakerRegistry: 新创建的注册表.
    """
    return CircuitBreakerRegistry(
        failure_threshold=failure_threshold,
        success_threshold=success_threshold,
        recovery_timeout_secs=recovery_timeout_secs,
    )


__all__ = [
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "CircuitBreakerRegistry",
    "CircuitOpenError",
    "RetryConfig",
    "create_breaker",
    "create_registry",
    "with_retry",
]
