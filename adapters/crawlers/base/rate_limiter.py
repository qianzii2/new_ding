# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""速率限制器.

基于令牌桶算法的请求速率控制.
"""

from __future__ import annotations

import asyncio
import time

from adapters.crawlers.base.config import RateLimitConfig


# =============================================================================
# 速率限制器
# =============================================================================


class RateLimiter:
    """令牌桶速率限制器.

    支持突发请求和按 identity 隔离限速，适合多账号爬虫场景。

    用法::

        config = RateLimitConfig(requests_per_second=2, burst_size=5)
        limiter = RateLimiter(config)

        async def fetch_url():
            wait_time = await limiter.acquire(identity="user_a")
            if wait_time > 0:
                await asyncio.sleep(wait_time)
            # 执行请求...
    """

    def __init__(self, config: RateLimitConfig | None = None):
        """初始化速率限制器.

        Args:
            config: 速率限制配置
        """
        self.config = config or RateLimitConfig()
        self._global_tokens = float(self.config.burst_size)
        self._global_last_refill = time.monotonic()
        self._identity_buckets: dict[str, tuple[float, float]] = {}
        self._lock = asyncio.Lock()

    async def acquire(self, *, identity: str | None = None) -> float:
        """获取令牌.

        Args:
            identity: 身份标识, None 时使用全局桶

        Returns:
            需要等待的秒数, 0 表示立即可用
        """
        key = identity or "_global"
        async with self._lock:
            now = time.monotonic()
            tokens, last_refill = self._get_or_create_bucket(key)

            elapsed = now - last_refill
            tokens_per_second = self.config.requests_per_second
            new_tokens = elapsed * tokens_per_second
            tokens = min(self.config.burst_size, tokens + new_tokens)
            last_refill = now

            if tokens >= 1:
                tokens -= 1
                self._identity_buckets[key] = (tokens, last_refill)
                return 0.0

            wait_time = (1 - tokens) / tokens_per_second
            self._identity_buckets[key] = (tokens, last_refill)
            return wait_time

    async def try_acquire(self, *, identity: str | None = None) -> bool:
        """尝试获取令牌, 不等待.

        Args:
            identity: 身份标识, None 时使用全局桶

        Returns:
            True 如果获取成功, False 如果需要等待
        """
        return await self.acquire(identity=identity) == 0.0

    def get_available_tokens(self, *, identity: str | None = None) -> float:
        """获取当前可用令牌数.

        Args:
            identity: 身份标识, None 时查询全局桶
        """
        key = identity or "_global"
        now = time.monotonic()
        tokens_per_second = self.config.requests_per_second
        tokens, last_refill = self._identity_buckets.get(key, (self._global_tokens, self._global_last_refill))
        elapsed = now - last_refill
        return min(self.config.burst_size, tokens + elapsed * tokens_per_second)

    def _get_or_create_bucket(self, key: str) -> tuple[float, float]:
        """获取或创建指定 key 的桶状态."""
        if key in self._identity_buckets:
            return self._identity_buckets[key]
        return (float(self.config.burst_size), time.monotonic())

    @property
    def requests_per_minute(self) -> int:
        """每分钟最大请求数."""
        return self.config.requests_per_minute

    @property
    def requests_per_second(self) -> int:
        """每秒最大请求数."""
        return self.config.requests_per_second

    @property
    def burst_size(self) -> int:
        """突发容量."""
        return self.config.burst_size
