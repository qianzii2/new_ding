# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
r"""缺口补齐测试: MessageDelivered发布 / _match_spec多规则 / _resolve_targets
/ has_capability / StreamSource.stop / 并发补充."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef, Target
from corepkg.contracts.intent import send_text
from corepkg.contracts.rule import KeywordRule, RegexRule, AllRule
from corepkg.runtime.handler import HandlerSpec
from corepkg.runtime.matching import HandlerGroup
from corepkg.runtime.sender import _resolve_targets, apply_intents
from corepkg.runtime.idempotency import InMemoryIdempotencyCache
from corepkg.runtime.capabilities import has_capability
from corepkg.runtime.ports import CoreChannel, DingCapability
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import MessageDelivered


# =============================================================================
# MessageDelivered 发布测试
# =============================================================================

class TestMessageDelivered:
    """apply_intents 发布 MessageDelivered 事件."""

    @pytest.mark.asyncio
    async def test_message_delivered_published_on_success(self, peer_registry: Any, bot_peer: Any) -> None:
        bus = EventBus()
        await bus.start()
        received: list[MessageDelivered] = []

        async def _on_delivered(event: MessageDelivered) -> None:
            received.append(event)

        bus.subscribe(MessageDelivered, _on_delivered)
        intent = send_text("hello", target=Target(kind="bot", name="bot1"))
        result = await apply_intents([intent], peers=peer_registry, bus=bus)

        for _ in range(50):
            if received:
                break
            await asyncio.sleep(0.01)

        assert result.succeeded == 1
        assert len(received) >= 1, f"expected >=1 events, got {len(received)}"
        assert received[0].success is True
        assert received[0].intent_kind == "send_text"
        # 反向断言: 不是失败
        assert received[0].success is not False
        await bus.stop()

    @pytest.mark.asyncio
    async def test_message_delivered_published_on_failure(self, peer_registry: Any) -> None:
        bus = EventBus()
        await bus.start()
        received: list[MessageDelivered] = []

        async def _on_delivered(event: MessageDelivered) -> None:
            received.append(event)

        bus.subscribe(MessageDelivered, _on_delivered)
        # unknown peer
        intent = send_text("hello", target=Target(kind="bot", name="nonexistent"))
        result = await apply_intents([intent], peers=peer_registry, bus=bus)

        # dispatch 是 fire-and-forget，可能需要多个事件循环周期
        for _ in range(50):
            if received:
                break
            await asyncio.sleep(0.01)

        assert result.failed == 1
        assert len(received) >= 1, f"expected >=1 events, got {len(received)}"
        assert received[0].success is False
        # 反向断言: 不是成功
        assert received[0].success is not True
        await bus.stop()

    @pytest.mark.asyncio
    async def test_no_bus_no_event(self, peer_registry: Any) -> None:
        intent = send_text("hello", target=Target(kind="bot", name="bot1"))
        result = await apply_intents([intent], peers=peer_registry, bus=None)
        assert result.succeeded == 1
        # 反向断言: 无 bus 不抛异常
        assert result.failed == 0


# =============================================================================
# _match_spec 多规则测试
# =============================================================================

class TestMatchSpecMultiRule:
    """_match_spec 多规则匹配."""

    def test_multi_rule_returns_first_match(self) -> None:
        """多规则全部命中时返回第一个规则的 match."""
        spec = HandlerSpec(
            name="test", fn=lambda: None, rules=(RegexRule(r"order-(\d+)"), KeywordRule("order")),
            sources=None, source_names=None, send_to=(), deps=(), priority=10, block=True,
        )
        env = Envelope(text="order-12345")
        result = HandlerGroup._match_spec(spec, env)
        assert result is not None
        # RegexRule 返回的 match 应有捕获组
        assert result.group(1) == "12345"
        # 反向断言: 不是空 match
        assert result is not None

    def test_multi_rule_one_fails_returns_none(self) -> None:
        """任一规则不命中返回 None."""
        spec = HandlerSpec(
            name="test", fn=lambda: None, rules=(RegexRule(r"order-(\d+)"), KeywordRule("nonexistent")),
            sources=None, source_names=None, send_to=(), deps=(), priority=10, block=True,
        )
        env = Envelope(text="order-12345")
        result = HandlerGroup._match_spec(spec, env)
        assert result is None
        # 反向断言: 关键词不命中，不应匹配
        assert result is None

    def test_allrule_within_spec(self) -> None:
        """spec.rules 中包含 AllRule 组合."""
        spec = HandlerSpec(
            name="test", fn=lambda: None, rules=(AllRule(RegexRule(r"order-(\d+)"), KeywordRule("order")),),
            sources=None, source_names=None, send_to=(), deps=(), priority=10, block=True,
        )
        env = Envelope(text="order-12345")
        result = HandlerGroup._match_spec(spec, env)
        assert result is not None
        # AllRule 内部的 RegexRule 有捕获组
        assert result.group(1) == "12345"


# =============================================================================
# _resolve_targets 测试
# =============================================================================

class TestResolveTargets:
    """_resolve_targets 合并/去重/echo 过滤."""

    def test_merge_handler_and_reply_to(self) -> None:
        env = Envelope(reply_to=Target(kind="bot", name="reply_bot", window="cid:abc"))
        targets = _resolve_targets(
            handler_targets=[Target(kind="bot", name="bot1")],
            env=env, allow_echo=True,
        )
        names = {t.name for t in targets}
        assert "reply_bot" in names
        assert "bot1" in names
        # 反向断言: 两组合并
        assert len(targets) == 2

    def test_dedup_same_kind_name(self) -> None:
        env = Envelope(reply_to=Target(kind="bot", name="bot1", window="cid:abc"))
        targets = _resolve_targets(
            handler_targets=[Target(kind="bot", name="bot1", window="cid:xyz")],
            env=env, allow_echo=True,
        )
        assert len(targets) == 1
        # reply_to 的 window 优先
        assert targets[0].window == "cid:abc"
        # 反向断言: handler_targets 的 window 被忽略
        assert targets[0].window != "cid:xyz"

    def test_echo_filtered(self) -> None:
        env = Envelope(
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            reply_to=Target(kind="bot", name="bot1"),
        )
        targets = _resolve_targets(
            handler_targets=[],
            env=env, allow_echo=False,
        )
        assert len(targets) == 0
        # 反向断言: echo 被过滤
        assert len(targets) == 0

    def test_echo_allowed(self) -> None:
        env = Envelope(
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            reply_to=Target(kind="bot", name="bot1"),
        )
        targets = _resolve_targets(
            handler_targets=[],
            env=env, allow_echo=True,
        )
        assert len(targets) == 1
        # 反向断言: echo 未被过滤
        assert len(targets) != 0


# =============================================================================
# has_capability 测试
# =============================================================================

class TestHasCapability:
    """has_capability duck-typed 检查."""

    class _FullPeer:
        name = "test"
        async def send_text(self, **kw: Any) -> bool: return True
        async def send_image(self, **kw: Any) -> bool: return True
        async def send_file(self, **kw: Any) -> bool: return True
        async def stop(self) -> None: pass
        async def send_ding(self, **kw: Any) -> str: return "ok"
        async def recall_ding(self, **kw: Any) -> bool: return True

    class _MinimalPeer:
        name = "test"
        async def send_text(self, **kw: Any) -> bool: return True
        async def send_image(self, **kw: Any) -> bool: return True
        async def send_file(self, **kw: Any) -> bool: return True
        async def stop(self) -> None: pass

    def test_core_channel_not_in_capability_registry(self) -> None:
        """CoreChannel 不在 has_capability 的注册表中——仅 10 个 Capability Protocol 可查."""
        with pytest.raises(KeyError, match="未知 Capability"):
            has_capability(self._MinimalPeer(), CoreChannel)

    def test_ding_capability_on_full_peer(self) -> None:
        assert has_capability(self._FullPeer(), DingCapability)
        assert has_capability(self._FullPeer(), DingCapability) is True

    def test_ding_capability_on_minimal_peer(self) -> None:
        assert not has_capability(self._MinimalPeer(), DingCapability)
        # 反向断言: 不是 True
        assert has_capability(self._MinimalPeer(), DingCapability) is False

    def test_unknown_capability_raises(self) -> None:
        class FakeCap:
            async def fake(self) -> None: pass
        with pytest.raises(KeyError, match="未知 Capability"):
            has_capability(self._MinimalPeer(), FakeCap)


# =============================================================================
# 并发补充测试
# =============================================================================

class TestConcurrencySupplement:
    """并发场景补充."""

    @pytest.mark.asyncio
    async def test_concurrent_claim_multiple_keys(self) -> None:
        """并发 claim 不同 key 全部成功."""
        cache = InMemoryIdempotencyCache(max_size=1000, ttl_s=60)
        results: list[bool] = []

        async def _claim(i: int) -> None:
            results.append(await cache.claim(f"key_{i}"))

        await asyncio.gather(*[_claim(i) for i in range(100)])
        assert all(results)
        assert len(results) == 100
        # 反向断言: 没有失败
        assert False not in results

    @pytest.mark.asyncio
    async def test_concurrent_complete_and_claim(self) -> None:
        """并发 complete 和 claim 不冲突."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        assert await cache.claim("shared")

        async def _complete() -> None:
            await cache.complete("shared")

        async def _reclaim() -> bool:
            return await cache.claim("shared")

        await asyncio.gather(_complete(), _reclaim())
        # completed 后不应再 claim
        assert not await cache.claim("shared")
        # 反向断言: 不能重复 claim
        assert not await cache.claim("shared")


# =============================================================================
# StreamSource.stop 超时测试
# =============================================================================

class TestStreamSourceStop:
    """DingtalkStreamSource.stop 超时行为."""

    @pytest.mark.asyncio
    async def test_stop_timeout(self) -> None:
        from adapters.messaging.dingtalk_stream import DingtalkStreamSource

        source = DingtalkStreamSource(
            name="test", app_key="k", app_secret="s", shutdown_timeout=0.1,
        )
        # 手动注入一个永不退出的 task
        async def _never_exit() -> None:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await asyncio.sleep(3600)  # 取消后不退出

        source._client_task = asyncio.create_task(_never_exit())
        source._consumer_task = asyncio.create_task(_never_exit())

        start = time.time()
        await source.stop()
        elapsed = time.time() - start

        # 超时后应返回（不会无限等待）
        assert elapsed < 5.0, f"stop 在 {elapsed:.1f}s 内返回"
        assert source._client_task is None
        assert source._consumer_task is None
        # 反向断言: 不是未完成
        assert source._client is None