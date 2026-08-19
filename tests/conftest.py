# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""测试基础设施: 共享 fixtures、契约验证工具、精确断言工具.

设计原则:
- 所有 fixture 必须独立,不依赖执行顺序
- 非确定性因素(时间、随机数、UUID)显式控制
- Mock 契约验证: 任何 mock 必须通过 is_protocol_compliant 检查
- 断言工具: 精确字段断言 + 反向断言,禁止大快照
"""

from __future__ import annotations

import enum
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import pytest
from _pytest.fixtures import FixtureRequest

# =============================================================================
# 非确定性控制
# =============================================================================


@pytest.fixture(autouse=True)
def _control_nondeterminism(monkeypatch: pytest.MonkeyPatch) -> None:
    """全局控制非确定性因素: 固定时间、UUID、随机种子."""
    # 固定时间戳 (2026-07-15T12:00:00Z = 1752580800.0)
    _fixed_time = 1752580800.0
    monkeypatch.setattr(time, "time", lambda: _fixed_time)

    # 固定 UUID
    _counter = 0

    def _fixed_uuid4_hex() -> str:
        nonlocal _counter
        _counter += 1
        return f"{_counter:012x}"

    monkeypatch.setattr(uuid, "uuid4", lambda: _FixedUUID(_counter))
    # 猴子补丁 uuid.uuid4().hex 调用链
    # 注意: 不能直接替换 uuid.uuid4, 因为代码中用的是 uuid.uuid4().hex[:12]

    import corepkg.runtime.ids as _ids_mod
    monkeypatch.setattr(_ids_mod, "new_envelope_id", lambda: _fixed_uuid4_hex())
    monkeypatch.setattr(_ids_mod, "new_trace_id", lambda: _fixed_uuid4_hex())


class _FixedUUID:
    """固定 UUID 替身, 支持 .hex 属性."""
    def __init__(self, counter: int) -> None:
        self._counter = counter
        self.hex = f"{counter:032x}"


# =============================================================================
# 契约验证工具: Mock 必须满足 Protocol
# =============================================================================


def assert_protocol_compliant(obj: Any, protocol: type, *, label: str = "") -> None:
    """验证 obj 实现了 protocol 定义的所有方法.

    作为 mock 契约验证的兜底: 任何 mock 在注入前必须通过此检查,
    避免 mock 与真实接口发生漂移。

    Args:
        obj: 待验证对象
        protocol: Protocol 类型
        label: 描述标签, 用于错误消息
    """
    missing = []
    for name in dir(protocol):
        if name.startswith("_"):
            continue
        attr = getattr(protocol, name, None)
        if attr is None:
            continue
        if callable(attr) and not hasattr(obj, name):
            missing.append(name)
    if missing:
        prefix = f"{label}: " if label else ""
        msg = f"{prefix}mock 缺少 Protocol 方法: {missing}"
        raise AssertionError(msg)


# =============================================================================
# 精确断言工具
# =============================================================================


def assert_field(obj: Any, field: str, expected: Any, *, msg: str = "") -> None:
    """断言对象字段值等于期望值.

    Args:
        obj: 被检查对象
        field: 字段名
        expected: 期望值
        msg: 额外的错误消息
    """
    actual = getattr(obj, field)
    prefix = f"{msg}: " if msg else ""
    assert actual == expected, (
        f"{prefix}{obj.__class__.__name__}.{field} 期望 {expected!r}, 实际 {actual!r}"
    )


def assert_field_not(obj: Any, field: str, forbidden: Any, *, msg: str = "") -> None:
    """反向断言: 对象字段值不等于指定值.

    Args:
        obj: 被检查对象
        field: 字段名
        forbidden: 不应该出现的值
        msg: 额外的错误消息
    """
    actual = getattr(obj, field)
    prefix = f"{msg}: " if msg else ""
    assert actual != forbidden, (
        f"{prefix}{obj.__class__.__name__}.{field} 不应为 {forbidden!r}, 实际 {actual!r}"
    )


def assert_field_truthy(obj: Any, field: str, *, msg: str = "") -> None:
    """断言字段值为真值."""
    actual = getattr(obj, field)
    prefix = f"{msg}: " if msg else ""
    assert actual, f"{prefix}{obj.__class__.__name__}.{field} 应为真值, 实际 {actual!r}"


def assert_field_falsy(obj: Any, field: str, *, msg: str = "") -> None:
    """断言字段值为假值."""
    actual = getattr(obj, field)
    prefix = f"{msg}: " if msg else ""
    assert not actual, f"{prefix}{obj.__class__.__name__}.{field} 应为假值, 实际 {actual!r}"


def assert_field_in(obj: Any, field: str, container: Any, *, msg: str = "") -> None:
    """断言字段值在容器中."""
    actual = getattr(obj, field)
    prefix = f"{msg}: " if msg else ""
    assert actual in container, (
        f"{prefix}{obj.__class__.__name__}.{field}={actual!r} 不在 {container!r} 中"
    )


def assert_field_not_in(obj: Any, field: str, container: Any, *, msg: str = "") -> None:
    """断言字段值不在容器中."""
    actual = getattr(obj, field)
    prefix = f"{msg}: " if msg else ""
    assert actual not in container, (
        f"{prefix}{obj.__class__.__name__}.{field}={actual!r} 不应在 {container!r} 中"
    )


def assert_has_field(obj: Any, field: str, *, msg: str = "") -> None:
    """断言对象有指定字段."""
    prefix = f"{msg}: " if msg else ""
    assert hasattr(obj, field), f"{prefix}{obj.__class__.__name__} 缺少字段 {field!r}"


def assert_not_has_field(obj: Any, field: str, *, msg: str = "") -> None:
    """断言对象没有指定字段."""
    prefix = f"{msg}: " if msg else ""
    assert not hasattr(obj, field), f"{prefix}{obj.__class__.__name__} 不应有字段 {field!r}"


# =============================================================================
# Envelope 精确断言
# =============================================================================


def assert_envelope_text(env: Any, expected: str) -> None:
    """断言 Envelope.text 精确匹配."""
    assert_field(env, "text", expected, msg="Envelope.text")


def assert_envelope_type(env: Any, expected: str) -> None:
    """断言 Envelope.type 精确匹配."""
    assert_field(env, "type", expected, msg="Envelope.type")


def assert_envelope_source(env: Any, kind: str, name: str) -> None:
    """断言 Envelope.source 精确匹配."""
    assert env.source is not None, "Envelope.source 不应为 None"
    assert_field(env.source, "kind", kind, msg="Envelope.source.kind")
    assert_field(env.source, "name", name, msg="Envelope.source.name")


def assert_envelope_no_source(env: Any) -> None:
    """断言 Envelope.source 为 None."""
    assert env.source is None, f"Envelope.source 应为 None, 实际 {env.source}"


def assert_envelope_msg_kind(env: Any, expected: str) -> None:
    """断言 Envelope.msg_kind 精确匹配."""
    assert_field(env, "msg_kind", expected, msg="Envelope.msg_kind")


def assert_envelope_id_nonempty(env: Any) -> None:
    """断言 Envelope.id 非空字符串."""
    assert isinstance(env.id, str) and len(env.id) > 0, (
        f"Envelope.id 应为非空字符串, 实际 {env.id!r}"
    )


def assert_envelope_hop_count(env: Any, expected: int) -> None:
    """断言 Envelope.hop_count 精确匹配."""
    assert_field(env, "hop_count", expected, msg="Envelope.hop_count")


def assert_envelope_hop_count_not_exceeded(env: Any, limit: int) -> None:
    """断言 Envelope.hop_count 未超过上限."""
    assert env.hop_count < limit, (
        f"Envelope.hop_count={env.hop_count} 不应超过 limit={limit}"
    )


# =============================================================================
# Intent 精确断言
# =============================================================================


def assert_intent_kind(intent: Any, expected: str) -> None:
    """断言 Intent.kind 精确匹配."""
    assert_field(intent, "kind", expected, msg="Intent.kind")


def assert_intent_target(intent: Any, kind: str, name: str) -> None:
    """断言 Intent.target 精确匹配."""
    t = intent.target
    assert t is not None, f"Intent.target 不应为 None (kind={intent.kind})"
    assert_field(t, "kind", kind, msg="Intent.target.kind")
    assert_field(t, "name", name, msg="Intent.target.name")


def assert_intent_no_target(intent: Any) -> None:
    """断言 Intent.target 为 None."""
    assert intent.target is None, f"Intent.target 应为 None, 实际 {intent.target}"


def assert_intent_trace_id(intent: Any, expected: str) -> None:
    """断言 Intent.trace_id 精确匹配."""
    assert_field(intent, "trace_id", expected, msg="Intent.trace_id")


def assert_intent_trace_id_nonempty(intent: Any) -> None:
    """断言 Intent.trace_id 非空."""
    assert isinstance(intent.trace_id, str) and len(intent.trace_id) > 0, (
        f"Intent.trace_id 应为非空字符串, 实际 {intent.trace_id!r}"
    )


# =============================================================================
# SendResult 精确断言
# =============================================================================


def assert_send_result_succeeded(result: Any, expected: int) -> None:
    """断言 SendResult.succeeded 精确匹配."""
    assert_field(result, "succeeded", expected, msg="SendResult.succeeded")


def assert_send_result_failed(result: Any, expected: int) -> None:
    """断言 SendResult.failed 精确匹配."""
    assert_field(result, "failed", expected, msg="SendResult.failed")


def assert_send_result_no_errors(result: Any) -> None:
    """断言 SendResult 没有错误."""
    assert len(result.errors) == 0, f"SendResult.errors 应为空, 实际 {result.errors}"


def assert_send_result_has_error(result: Any, target_name: str) -> None:
    """断言 SendResult 包含指定 target 的错误."""
    assert target_name in result.errors, (
        f"SendResult.errors 应包含 key={target_name!r}, 实际 keys={list(result.errors.keys())}"
    )


# =============================================================================
# 异常路径断言
# =============================================================================


def assert_raises_with_message(
    exc_type: type[BaseException],
    expected_substring: str,
    *,
    fn: Callable[..., Any] | None = None,
) -> Any:
    """断言函数抛出指定类型的异常, 且异常消息包含子串.

    用作上下文管理器或直接传入函数.

    Args:
        exc_type: 期望的异常类型
        expected_substring: 异常消息应包含的子串
        fn: 可选, 要调用的函数

    Returns:
        上下文管理器 (pytest.raises)
    """
    if fn is not None:
        with pytest.raises(exc_type, match=expected_substring):
            return fn()
    return pytest.raises(exc_type, match=expected_substring)


# =============================================================================
# 状态变更断言
# =============================================================================


@dataclass
class StateTracker:
    """追踪对象状态变更, 用于验证状态优于验证交互."""
    _initial: Any = None
    _snapshots: list[Any] = field(default_factory=list)

    def snapshot(self, obj: Any, extractor: Callable[[Any], Any] = lambda x: x) -> None:
        """记录当前状态快照."""
        self._snapshots.append(extractor(obj))

    @property
    def changed(self) -> bool:
        """状态是否发生过变更."""
        if len(self._snapshots) < 2:
            return False
        return self._snapshots[0] != self._snapshots[-1]

    @property
    def final(self) -> Any:
        """最终状态."""
        return self._snapshots[-1] if self._snapshots else None

    def assert_transition(self, from_state: Any, to_state: Any) -> None:
        """断言状态从 from_state 变更为 to_state."""
        assert len(self._snapshots) >= 2, "需要至少两次快照才能断言状态变更"
        assert self._snapshots[0] == from_state, (
            f"初始状态期望 {from_state!r}, 实际 {self._snapshots[0]!r}"
        )
        assert self._snapshots[-1] == to_state, (
            f"最终状态期望 {to_state!r}, 实际 {self._snapshots[-1]!r}"
        )


# =============================================================================
# 基础 fixtures — 生命周期管理
# =============================================================================


@pytest.fixture
def anyio_backend() -> str:
    """显式控制异步后端: asyncio."""
    return "asyncio"


@pytest.fixture
async def event_bus() -> Any:
    """EventBus fixture: 启动后供测试使用, teardown 时停止."""
    from corepkg.runtime.event import EventBus
    bus = EventBus()
    await bus.start()
    yield bus
    await bus.stop()


# =============================================================================
# Envelope fixtures
# =============================================================================


@pytest.fixture
def empty_envelope() -> Any:
    """最小 Envelope: 无 source, 无 text."""
    from corepkg.contracts.envelope import Envelope
    return Envelope()


@pytest.fixture
def dingtalk_envelope() -> Any:
    """钉钉消息 Envelope."""
    from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
    return Envelope(
        id="env-ding-001",
        type="dingtalk.message",
        source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        msg_kind=MsgKind.TEXT,
        text="查询订单 12345",
        source_msg_id="msg-001",
        sender_id="user123",
        sender_name="张三",
        conversation_id="cid-abc",
        trace_id="trace-001",
    )


@pytest.fixture
def erp_envelope() -> Any:
    """ERP 消息 Envelope."""
    from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
    return Envelope(
        id="env-erp-001",
        type="erp.order",
        source=SourceRef(kind=SourceKind.ERP, name="erp-sys"),
        msg_kind=MsgKind.TEXT,
        text="order #12345 created",
        source_msg_id="erp-msg-001",
        sender_id="erp_sys",
        sender_name="ERP System",
        trace_id="trace-erp-001",
    )


@pytest.fixture
def tick_envelope() -> Any:
    """Tick 定时 Envelope."""
    from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
    return Envelope(
        id="env-tick-001",
        type="tick.fire",
        source=SourceRef(kind=SourceKind.TICK, name="daily_report"),
        msg_kind=MsgKind.TEXT,
        text="每日报告",
        trace_id="trace-tick-001",
    )


@pytest.fixture
def internal_envelope() -> Any:
    """内部代码 Envelope."""
    from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
    return Envelope(
        id="env-internal-001",
        type="internal.command",
        source=SourceRef(kind=SourceKind.INTERNAL, name="scheduler"),
        msg_kind=MsgKind.TEXT,
        text="trigger workflow",
        trace_id="trace-internal-001",
    )


# =============================================================================
# Peer fixtures
# =============================================================================


class _StubPeer:
    """测试用 Peer, 实现 CoreChannel 协议.

    所有 send_* 调用记录到 sent 列表, 供断言验证.
    """
    def __init__(self, name: str, kind: str = "bot") -> None:
        self.name = name
        self.kind = kind
        self.sent: list[dict[str, Any]] = []

    async def send_text(self, content: str, *, at: list[str] | None = None,
                        is_at_all: bool = False, **kw: Any) -> bool:
        self.sent.append({"method": "send_text", "content": content, "at": at,
                          "is_at_all": is_at_all, "kw": kw})
        return True

    async def send_image(self, path_or_url: str, **kw: Any) -> bool:
        self.sent.append({"method": "send_image", "path_or_url": path_or_url, "kw": kw})
        return True

    async def send_file(self, path: str, **kw: Any) -> bool:
        self.sent.append({"method": "send_file", "path": path, "kw": kw})
        return True

    async def stop(self) -> None:
        pass


@pytest.fixture
def bot_peer() -> _StubPeer:
    """钉钉 Bot Peer."""
    return _StubPeer(name="bot1", kind="bot")


@pytest.fixture
def erp_peer() -> _StubPeer:
    """ERP Peer."""
    return _StubPeer(name="erp1", kind="erp")


@pytest.fixture
def peer_registry(bot_peer: _StubPeer, erp_peer: _StubPeer) -> Any:
    """PeerRegistry 含 bot + erp 两个 peer."""
    from corepkg.runtime.peer import PeerRegistry
    registry = PeerRegistry()
    registry.register(bot_peer)
    registry.register(erp_peer)
    return registry


# =============================================================================
# Handler fixtures
# =============================================================================


@pytest.fixture
def handler_group(event_bus: Any) -> Any:
    """HandlerGroup 含 EventBus."""
    from corepkg.runtime.matching import HandlerGroup
    return HandlerGroup(bus=event_bus)


# =============================================================================
# Trace fixtures
# =============================================================================


@pytest.fixture
def trace_store(tmp_path: Any) -> Any:
    """TraceStore 将 trace 写入临时目录."""
    from corepkg.crosscutting.trace_store import TraceStore
    return TraceStore(root=str(tmp_path / "traces"), sample_rate=1.0)


# =============================================================================
# Idempotency fixtures
# =============================================================================


@pytest.fixture
def idempotency_cache() -> Any:
    """幂等缓存 (小容量, 短 TTL, 便于测试)."""
    from corepkg.runtime.idempotency import InMemoryIdempotencyCache
    return InMemoryIdempotencyCache(max_size=100, ttl_s=60)


# =============================================================================
# CircuitBreaker fixtures
# =============================================================================


@pytest.fixture
def circuit_breaker() -> Any:
    """熔断器 (低阈值, 便于测试)."""
    from corepkg.runtime.resilience import CircuitBreaker
    return CircuitBreaker(name="test_cb", failure_threshold=3, success_threshold=2,
                          recovery_timeout_secs=0.1)


@pytest.fixture
def circuit_breaker_registry() -> Any:
    """熔断器注册表."""
    from corepkg.runtime.resilience import CircuitBreakerRegistry
    return CircuitBreakerRegistry(failure_threshold=3, success_threshold=2,
                                  recovery_timeout_secs=0.1)


# =============================================================================
# Container fixtures
# =============================================================================


@pytest.fixture
def container(event_bus: Any, peer_registry: Any) -> Any:
    """Container 含 EventBus + PeerRegistry."""
    from corepkg.crosscutting.pillar import Container
    c = Container(bus=event_bus, peers=peer_registry)
    return c


# =============================================================================
# StubSource fixtures
# =============================================================================


@pytest.fixture
def stub_source() -> Any:
    """StubSource 用于测试消息发送."""
    from corepkg.runtime.source import StubSource
    return StubSource(name="stub")