# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""apply_intents 失败路径测试:peer 缺失 / 发送返回 False / 抛异常 / 非发送类 Intent."""

from __future__ import annotations

from typing import Any

import pytest

from corepkg._accel import get_orchestrator
from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import AuditLogIntent, SendTextIntent
from corepkg.runtime.sender import apply_intents
from tests.unit.corepkg.asserts import expect_equal, expect_in, expect_not_none

pytestmark = pytest.mark.concurrency


@pytest.fixture(autouse=True)
def _reset_orchestrator_circuit_breakers() -> None:
    """每个测试前重置 Rust orchestrator 的熔断器状态.

    历史教训: 之前 sender.py 在循环里 ``CircuitBreaker(config=breakers._config, name=target)``
    每次 fanout 都新建一个空 CB, Python 端 CB 状态从不累积 — 但 Rust orchestrator 的
    CB 状态始终是单例共享的. ``test_send_returning_false`` / ``test_peer_exception``
    这类失败路径会 ``orch.record_failure(target_name)``, 多个测试连跑会触发熔断,
    进而污染后续 ``test_mixed_intent_types`` 期望的成功路径.

    之前测试碰巧通过是因为 noop_breaker 没有真正影响 Rust orchestrator 的状态路径.
    修完 CB 共享 bug 后, Rust orchestrator 端的状态路径更紧密, 必须显式 reset.
    """
    orch = get_orchestrator()
    if hasattr(orch, "reset_all"):
        orch.reset_all()


class _RaisingPeer:
    def __init__(self, name: str = "bot") -> None:
        self.name = name

    async def send_text(self, content: str, **kw: Any) -> bool:
        del content, kw
        msg = "peer boom"
        raise RuntimeError(msg)


class _FalsePeer:
    def __init__(self, name: str = "bot") -> None:
        self.name = name

    async def send_text(self, content: str, **kw: Any) -> bool:
        del content, kw
        return False


class _OkPeer:
    def __init__(self, name: str = "bot") -> None:
        self.name = name
        self.count = 0

    async def send_text(self, content: str, **kw: Any) -> bool:
        del content, kw
        self.count += 1
        return True


class _Registry:
    def __init__(self, *peers: Any) -> None:
        self._peers = {p.name: p for p in peers}

    def get(self, name: str) -> Any:
        if name not in self._peers:
            raise KeyError(name)
        return self._peers[name]


def _send_intent(env_id: str, name: str = "bot") -> SendTextIntent:
    return SendTextIntent(
        text="hi",
        target=Target(kind="bot", name=name),
        env_id=env_id,
    )


def _audit_intent(env_id: str) -> AuditLogIntent:
    return AuditLogIntent(
        payload={"event": "x"},
        env_id=env_id,
    )


class TestPeerMissing:
    @staticmethod
    async def test_missing_peer_marks_failed_without_crash() -> None:
        intents = [_send_intent("e1", name="missing")]
        result = await apply_intents(intents, peers=_Registry())
        expect_equal(result.succeeded, 0, "无 peer 应导致 failed=1")
        expect_equal(result.failed, 1, "应记录 1 条失败")
        expect_not_none(result.errors.get("missing"), "errors 中应有 missing 项")


class TestSendReturnsFalse:
    @staticmethod
    async def test_send_returning_false_counted_as_failed() -> None:
        peer = _FalsePeer("bot")
        intents = [_send_intent("e1"), _send_intent("e2")]
        result = await apply_intents(intents, peers=_Registry(peer))
        expect_equal(result.failed, 2, "peer 返回 False 应算失败")
        expect_equal(result.succeeded, 0, "succeeded 应为 0")


class TestPeerRaises:
    @staticmethod
    async def test_peer_exception_counted_as_failed() -> None:
        peer = _RaisingPeer("bot")
        intents = [_send_intent("e1"), _send_intent("e2")]
        result = await apply_intents(intents, peers=_Registry(peer))
        expect_equal(result.failed, 2, "peer 抛异常应记为 failed")
        expect_equal(result.succeeded, 0, "succeeded 应为 0")
        # errors 应记录 bot 名称
        expect_in("bot", result.errors, "errors 应包含 bot 键")


class TestNonSendingIntents:
    @staticmethod
    async def test_audit_log_intent_does_not_call_peer() -> None:
        """audit_log/remember/raise_command 不调用 peer,计为已处理。"""
        peer = _OkPeer("bot")
        intents = [_audit_intent("e1"), _audit_intent("e2")]
        result = await apply_intents(intents, peers=_Registry(peer))
        expect_equal(peer.count, 0, "audit_log 不应调用 peer.send_text")
        expect_equal(
            result.succeeded + result.failed,
            len(intents),
            "非发送 Intent 也应被计入",
        )

    @staticmethod
    async def test_mixed_intent_types() -> None:
        """混合 send_text + audit_log 时,audit 不调 peer,send 调 peer。"""
        peer = _OkPeer("bot")
        intents = [_send_intent("e1"), _audit_intent("e2"), _send_intent("e3")]
        result = await apply_intents(intents, peers=_Registry(peer))
        expect_equal(peer.count, 2, "仅 2 条 send_text 应调 peer")
        expect_equal(
            result.succeeded + result.failed,
            3,
            "全部 intent 应被汇总",
        )


class TestAnyioFailure:
    @staticmethod
    async def test_anyio_aggregates_exceptions() -> None:
        """use_anyio=True 路径下,所有 intent 都被执行,失败被汇总。"""
        peer = _RaisingPeer("bot")
        intents = [_send_intent(f"e{i}") for i in range(5)]
        result = await apply_intents(intents, peers=_Registry(peer), use_anyio=True)
        expect_equal(result.failed, 5, "TaskGroup 路径应把所有失败聚合")
        expect_equal(result.succeeded, 0, "应无成功项")
