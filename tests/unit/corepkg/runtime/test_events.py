# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""事件类型 (msgspec.Struct frozen) 参数化与 roundtrip 测试."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import msgspec
import pytest

from corepkg.runtime.events import (
    HandlerFailed,
    IntentRaised,
    MessageDelivered,
    PeerDied,
    PeerHealthChanged,
    PeerRestarted,
)
from corepkg.runtime.health_monitor import HealthStatus
from tests.unit.corepkg.asserts import expect_equal, expect_true


@dataclass
class _Payload:
    """Intent 字段的占位对象,验证事件 intent 字段可承载任意对象."""

    payload: str = "ok"


def _instance_of(event_cls: type) -> Any:
    """构造一个 event_cls 的最小有效实例,用于 frozen 检测."""
    if event_cls is HandlerFailed:
        return HandlerFailed(handler_name="h", error="e")
    if event_cls is MessageDelivered:
        return MessageDelivered(
            target_kind="bot",
            target_name="ops",
            intent_kind="send_text",
            intent_id="i1",
            success=True,
        )
    if event_cls is PeerDied:
        return PeerDied(peer_name="a", peer_host="b", restart_command="c", phi=1.0)
    if event_cls is PeerHealthChanged:
        return PeerHealthChanged(
            peer_name="a",
            peer_host="b",
            old_status=HealthStatus.ALIVE,
            new_status=HealthStatus.DEAD,
            phi=8.0,
        )
    if event_cls is PeerRestarted:
        return PeerRestarted(peer_name="a", success=True, message="ok")
    msg = f"unknown event_cls: {event_cls}"
    raise AssertionError(msg)


def _mutator_kwargs(event_cls: type) -> dict[str, Any]:
    """给每个事件类提供一个唯一字段,用于尝试 mutate。."""
    if event_cls is HandlerFailed:
        return {"handler_name": "x"}
    if event_cls is MessageDelivered:
        return {"target_kind": "x"}
    if event_cls is PeerDied:
        return {"peer_name": "x"}
    if event_cls is PeerHealthChanged:
        return {"old_status": HealthStatus.UNKNOWN}
    if event_cls is PeerRestarted:
        return {"peer_name": "x"}
    msg = f"unknown event_cls: {event_cls}"
    raise AssertionError(msg)


@pytest.mark.parametrize(
    "event_cls",
    [HandlerFailed, MessageDelivered, PeerDied, PeerHealthChanged, PeerRestarted],
)
def test_event_is_frozen(event_cls: type) -> None:
    """事件类必须 frozen:直接 setattr 修改应抛错。."""
    instance = _instance_of(event_cls)
    target = _mutator_kwargs(event_cls)
    ((field_name, _new_value),) = target.items()
    with pytest.raises((AttributeError, msgspec.ValidationError)):
        setattr(instance, field_name, "x")  # type: ignore[arg-type]


def test_handler_failed_required_fields() -> None:
    event = HandlerFailed(handler_name="h1", error="err")
    expect_equal(event.handler_name, "h1", "handler_name 应原样保存")
    expect_equal(event.error, "err", "error 应原样保存")
    expect_equal(event.trace_id, "", "trace_id 应默认为空字符串")


def test_handler_failed_trace_id_override() -> None:
    event = HandlerFailed(handler_name="h1", error="e", trace_id="trace-123")
    expect_equal(event.trace_id, "trace-123", "trace_id 应可显式覆盖")


def test_message_delivered_all_fields() -> None:
    event = MessageDelivered(
        target_kind="bot",
        target_name="ops",
        intent_kind="send_text",
        intent_id="i1",
        success=False,
        error="boom",
        trace_id="t",
    )
    expect_equal(event.target_kind, "bot", "target_kind 应原样保存")
    expect_equal(event.target_name, "ops", "target_name 应原样保存")
    expect_equal(event.intent_kind, "send_text", "intent_kind 应原样保存")
    expect_equal(event.intent_id, "i1", "intent_id 应原样保存")
    expect_equal(event.success, False, "success 应原样保存")
    expect_equal(event.error, "boom", "error 应原样保存")
    expect_equal(event.trace_id, "t", "trace_id 应原样保存")


def test_message_delivered_defaults() -> None:
    event = MessageDelivered(
        target_kind="bot",
        target_name="ops",
        intent_kind="send_text",
        intent_id="i1",
        success=True,
    )
    expect_equal(event.error, None, "error 默认应为 None")
    expect_equal(event.trace_id, "", "trace_id 默认应为空字符串")


def test_intent_raised_holds_arbitrary_object() -> None:
    payload = _Payload(payload="x")
    event = IntentRaised(intent=payload, trace_id="t")
    expect_equal(event.intent, payload, "IntentRaised.intent 应保持引用相等")


def test_peer_died_roundtrip() -> None:
    event = PeerDied(
        peer_name="erp_main",
        peer_host="10.0.0.1",
        restart_command="supervisorctl restart erp",
        phi=12.5,
    )
    raw = msgspec.json.encode(event)
    decoded = msgspec.json.decode(raw, type=PeerDied)
    expect_equal(decoded.peer_name, "erp_main", "PeerDied.peer_name roundtrip 后不变")
    expect_equal(decoded.peer_host, "10.0.0.1", "PeerDied.peer_host roundtrip 后不变")
    expect_equal(
        decoded.restart_command,
        "supervisorctl restart erp",
        "PeerDied.restart_command roundtrip 后不变",
    )
    expect_true(abs(decoded.phi - 12.5) < 1e-9, "PeerDied.phi 应保留数值")


def test_peer_health_changed_roundtrip() -> None:
    event = PeerHealthChanged(
        peer_name="bot_a",
        peer_host="10.0.0.2",
        old_status=HealthStatus.ALIVE,
        new_status=HealthStatus.DEAD,
        phi=8.0,
    )
    raw = msgspec.json.encode(event)
    decoded = msgspec.json.decode(raw, type=PeerHealthChanged)
    expect_equal(
        decoded.old_status,
        HealthStatus.ALIVE,
        "PeerHealthChanged.old_status roundtrip 后不变 (反序列化为 HealthStatus 枚举)",
    )
    expect_equal(
        decoded.new_status,
        HealthStatus.DEAD,
        "PeerHealthChanged.new_status roundtrip 后不变",
    )


def test_peer_restarted_roundtrip() -> None:
    event = PeerRestarted(peer_name="erp_a", success=True, message="ok")
    raw = msgspec.json.encode(event)
    decoded = msgspec.json.decode(raw, type=PeerRestarted)
    expect_equal(decoded.success, True, "PeerRestarted.success roundtrip 后不变")
    expect_equal(decoded.message, "ok", "PeerRestarted.message roundtrip 后不变")


def test_intent_raised_serialization_does_not_preserve_payload() -> None:
    """IntentRaised.intent 是 object,默认 msgspec 不会序列化任意对象。.

    这里只是"防御性记录":序列化结果不一定可还原 intent。
    """
    payload = _Payload(payload="x")
    event = IntentRaised(intent=payload, trace_id="t")
    with __import__("contextlib").suppress(msgspec.EncodeError):
        msgspec.json.encode(event)


__all__ = [
    "test_event_is_frozen",
    "test_handler_failed_required_fields",
    "test_handler_failed_trace_id_override",
    "test_intent_raised_holds_arbitrary_object",
    "test_intent_raised_serialization_does_not_preserve_payload",
    "test_message_delivered_all_fields",
    "test_message_delivered_defaults",
    "test_peer_died_roundtrip",
    "test_peer_health_changed_roundtrip",
    "test_peer_restarted_roundtrip",
]


_ = Any  # 防止 pyrefly 把 Any 视为 unused
