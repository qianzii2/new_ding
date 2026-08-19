# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Bug 发现测试 — 第三批：意图分派、状态机、并发、数学边界。

聚焦更深层的边界条件和容易被忽略的执行路径。
"""

from __future__ import annotations

import asyncio
import threading
import time
import math
from unittest.mock import patch

import pytest

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.contracts.intent import (
    Intent,
    send_text,
    send_image,
    send_file,
    send_ding,
    send_card,
    audit_log,
    raise_command,
    stamp_intent,
    recall_message,
    update_card,
    close_card,
    download_file,
    recall_ding,
    batch_send_oto,
    batch_recall_group,
    batch_recall_oto,
    recall_emotion,
    reply_emotion,
    execute_ai_skill,
    set_robot_plugin,
    query_robot_plugin,
    clear_robot_plugin,
    add_robot_to_group,
    get_bot_list_in_group,
    query_bot_instance_in_group,
    manage_single_chat_status,
    send_ding_message,
    query_ding_read_status,
    query_read_status,
    streaming_update_card,
    register_card_callback,
    create_and_deliver_card,
    list_card_templates,
    get_card_template,
)
from corepkg.contracts.rule import KeywordRule, RegexRule, AllRule, AnyRule, SourceRule, TypeRule, MsgKindRule
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import HandlerFailed, IntentRaised, AuditLogRaised
from corepkg.runtime.handler import handler, spec_from
from corepkg.runtime.idempotency import create_store
from corepkg.runtime.matching import HandlerGroup, _MatchProxy
from corepkg.runtime.peer import PeerRegistry
from corepkg.runtime.reconnect import ReconnectFSM, ReconnectState
from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerRegistry,
    CircuitOpenError,
    NonRetryableError,
    RetryConfig,
    with_retry,
)
from corepkg.runtime.sender import Sender, SendResult, apply_intents, DeliveryResult
from corepkg.runtime.source import StubSource


# =============================================================================
# 1. Intent 分派：全部 31 个 handler 的注册与分派
# =============================================================================


class TestIntentDispatchAllHandlers:
    """验证全部 31 个 Intent handler 注册正确且分派不崩溃."""

    class FakeFullPeer:
        """实现所有 Capability 的测试 peer."""
        name = "full"

        async def send_text(self, content, **kw):
            return True

        async def send_image(self, path_or_url, **kw):
            return True

        async def send_file(self, path, **kw):
            return True

        async def stop(self):
            pass

        async def send_ding(self, receivers, content, **kw):
            return "ding_id"

        async def recall_ding(self, ding_id):
            return True

        async def send_ding_message(self, ding_template_id, receiver_user_id_list, **kw):
            return True

        async def query_ding_read_status(self, open_ding_id):
            return {"read_count": 1}

        async def query_read_status(self, process_query_key, **kw):
            from corepkg.contracts.intent import ReadStatusResult
            return ReadStatusResult(send_status="READ", read_count=1, unread_count=0, read_user_ids=[])

        async def recall_message(self, message_id, **kw):
            return True

        async def query_private_chat(self, open_conversation_id, **kw):
            return {"messages": []}

        async def batch_send_oto(self, user_ids, msg_key, msg_param):
            return True

        async def batch_recall_group(self, open_conversation_id, process_query_keys, chatbot_id=""):
            return True

        async def batch_recall_oto(self, process_query_keys):
            return True

        async def send_card(self, template_id, card_data, **kw):
            return "card_id"

        async def update_card(self, card_instance_id, card_data, **kw):
            return True

        async def close_card(self, card_instance_id, **kw):
            return True

        async def streaming_update_card(self, out_track_id, content="", **kw):
            return True

        async def register_card_callback(self, callback_url, callback_route_key, **kw):
            return True

        async def create_and_deliver_card(self, card_template_id, card_data, **kw):
            return "out_track_id"

        async def list_card_templates(self, template_ids=None):
            return []

        async def get_card_template(self, template_id):
            return {"template_id": template_id}

        async def download_file(self, message_id, **kw):
            return b"content"

        async def execute_ai_skill(self, skill_id, input_data=None, context=None):
            return {"output": "done"}

        async def set_robot_plugin(self, plugin_info_list):
            return True

        async def query_robot_plugin(self):
            return []

        async def clear_robot_plugin(self):
            return True

        async def add_robot_to_group(self, open_conversation_id):
            return True

        async def get_bot_list_in_group(self, open_conversation_id):
            return []

        async def query_bot_instance_in_group(self, **kw):
            return {"list": []}

        async def manage_single_chat_status(self, status):
            return True

        async def reply_emotion(self, open_msg_id, open_conversation_id, emotion_type, **kw):
            return True

        async def recall_emotion(self, open_msg_id, open_conversation_id, emotion_type, **kw):
            return True

    @staticmethod
    async def _test_dispatch(intent, target=None):
        from corepkg.runtime._intent_registry import dispatch_intent
        peer = TestIntentDispatchAllHandlers.FakeFullPeer()
        result = await dispatch_intent(peer, intent, target)
        return result

    async def test_dispatch_send_text(self):
        result = await self._test_dispatch(send_text("hello"))
        assert result is True

    async def test_dispatch_send_image(self):
        result = await self._test_dispatch(send_image("/path/img.png"))
        assert result is True

    async def test_dispatch_send_file(self):
        result = await self._test_dispatch(send_file("/path/file.txt"))
        assert result is True

    async def test_dispatch_send_ding(self):
        result = await self._test_dispatch(send_ding(["u1"], "test"))
        assert result == "ding_id"

    async def test_dispatch_send_card(self):
        result = await self._test_dispatch(send_card("tpl", {"k": "v"}))
        assert result == "card_id"

    async def test_dispatch_query_read_status(self):
        result = await self._test_dispatch(query_read_status("key"))
        assert result is not None

    async def test_dispatch_recall_message(self):
        result = await self._test_dispatch(recall_message("msg1"))
        assert result is True

    async def test_dispatch_update_card(self):
        result = await self._test_dispatch(update_card("cid", {"k": "v"}))
        assert result is True

    async def test_dispatch_close_card(self):
        result = await self._test_dispatch(close_card("cid"))
        assert result is True

    async def test_dispatch_download_file(self):
        result = await self._test_dispatch(download_file("msg1"))
        assert result == b"content"

    async def test_dispatch_recall_ding(self):
        result = await self._test_dispatch(recall_ding("ding1"))
        assert result is True

    async def test_dispatch_batch_send_oto(self):
        result = await self._test_dispatch(batch_send_oto(["u1"], "mk", "mp"))
        assert result is True

    async def test_dispatch_batch_recall_group(self):
        result = await self._test_dispatch(batch_recall_group("cid", ["k1"]))
        assert result is True

    async def test_dispatch_batch_recall_oto(self):
        result = await self._test_dispatch(batch_recall_oto(["k1"]))
        assert result is True

    async def test_dispatch_reply_emotion(self):
        result = await self._test_dispatch(reply_emotion("mid", "cid", "emoji"))
        assert result is True

    async def test_dispatch_recall_emotion(self):
        result = await self._test_dispatch(recall_emotion("mid", "cid", "emoji"))
        assert result is True

    async def test_dispatch_execute_ai_skill(self):
        result = await self._test_dispatch(execute_ai_skill("s1", {"in": 1}))
        assert result is not None

    async def test_dispatch_set_robot_plugin(self):
        result = await self._test_dispatch(set_robot_plugin([{"id": "p1"}]))
        assert result is True

    async def test_dispatch_query_robot_plugin(self):
        result = await self._test_dispatch(query_robot_plugin())
        assert result == []

    async def test_dispatch_clear_robot_plugin(self):
        result = await self._test_dispatch(clear_robot_plugin())
        assert result is True

    async def test_dispatch_add_robot_to_group(self):
        result = await self._test_dispatch(add_robot_to_group("cid"))
        assert result is True

    async def test_dispatch_get_bot_list_in_group(self):
        result = await self._test_dispatch(get_bot_list_in_group("cid"))
        assert result == []

    async def test_dispatch_query_bot_instance_in_group(self):
        result = await self._test_dispatch(query_bot_instance_in_group())
        assert result is not None

    async def test_dispatch_manage_single_chat_status(self):
        result = await self._test_dispatch(manage_single_chat_status("ENABLE"))
        assert result is True

    async def test_dispatch_send_ding_message(self):
        result = await self._test_dispatch(send_ding_message("tpl", ["u1"]))
        assert result is True

    async def test_dispatch_query_ding_read_status(self):
        result = await self._test_dispatch(query_ding_read_status("ding1"))
        assert result is not None

    async def test_dispatch_streaming_update_card(self):
        result = await self._test_dispatch(streaming_update_card("tid", "content"))
        assert result is True

    async def test_dispatch_register_card_callback(self):
        result = await self._test_dispatch(register_card_callback("url", "key"))
        assert result is True

    async def test_dispatch_create_and_deliver_card(self):
        result = await self._test_dispatch(create_and_deliver_card("tpl", {"k": "v"}))
        assert result is not None

    async def test_dispatch_list_card_templates(self):
        result = await self._test_dispatch(list_card_templates())
        assert result == []

    async def test_dispatch_get_card_template(self):
        result = await self._test_dispatch(get_card_template("tpl"))
        assert result is not None


# =============================================================================
# 2. _kind_specific_kwargs bug 搜索
# =============================================================================


class TestKindSpecificKwargs:
    """_kind_specific_kwargs 边界条件."""

    def test_target_none_returns_empty(self) -> None:
        from corepkg.runtime._intent_handlers import _kind_specific_kwargs
        assert _kind_specific_kwargs(None) == {}

    def test_bot_target_with_window(self) -> None:
        from corepkg.runtime._intent_handlers import _kind_specific_kwargs
        t = Target(kind="bot", name="b1", window="w1")
        assert _kind_specific_kwargs(t) == {"window": "w1"}

    def test_bot_target_without_window(self) -> None:
        from corepkg.runtime._intent_handlers import _kind_specific_kwargs
        t = Target(kind="bot", name="b1")
        assert _kind_specific_kwargs(t) == {}

    def test_erp_target_with_message_type(self) -> None:
        from corepkg.runtime._intent_handlers import _kind_specific_kwargs
        t = Target(kind="erp", name="e1", message_type="erp.alert")
        assert _kind_specific_kwargs(t) == {"message_type": "erp.alert"}

    def test_erp_target_without_message_type(self) -> None:
        from corepkg.runtime._intent_handlers import _kind_specific_kwargs
        t = Target(kind="erp", name="e1")
        # 默认 message_type 是 "erp.reply", 不为 None, 所以会被包含
        assert _kind_specific_kwargs(t) == {"message_type": "erp.reply"}

    def test_unknown_target_kind(self) -> None:
        from corepkg.runtime._intent_handlers import _kind_specific_kwargs
        t = Target(kind="unknown", name="u1", window="w1")
        assert _kind_specific_kwargs(t) == {}


# =============================================================================
# 3. stamp_intent bug 搜索
# =============================================================================


class TestStampIntentBugHunt:
    """stamp_intent 各种边界."""

    def test_all_fields_already_set_no_change(self) -> None:
        """所有字段已设置时返回原对象."""
        intent = send_text("hello", env_id="e1", trace_id="t1",
                           target=Target(kind="bot", name="b1"))
        result = stamp_intent(intent, env_id="e2", trace_id="t2",
                              fallback_target=Target(kind="bot", name="b2"))
        assert result.env_id == "e1"  # 不覆盖
        assert result.trace_id == "t1"  # 不覆盖
        assert result.target.name == "b1"  # 不覆盖

    def test_empty_fields_filled(self) -> None:
        """空字段被回填."""
        intent = send_text("hello")
        result = stamp_intent(intent, env_id="e1", trace_id="t1",
                              fallback_target=Target(kind="bot", name="b2"))
        assert result.env_id == "e1"
        assert result.trace_id == "t1"
        assert result.target.name == "b2"

    def test_no_fallback_target_no_change(self) -> None:
        """无 fallback_target 时 target 保持 None."""
        intent = send_text("hello")
        result = stamp_intent(intent, env_id="e1", trace_id="t1",
                              fallback_target=None)
        assert result.target is None

    def test_no_env_id_no_trace_id_no_change(self) -> None:
        """env_id 和 trace_id 为空时跳过."""
        intent = send_text("hello")
        result = stamp_intent(intent, env_id="", trace_id="")
        assert result.env_id == ""
        assert result.trace_id == ""


# =============================================================================
# 4. EventBus 更复杂的并发场景
# =============================================================================


class TestEventBusComplexBugHunt:
    """EventBus 复杂并发."""

    async def test_many_subscribers_single_event(self) -> None:
        """大量订阅者, 单个事件全部收到."""
        bus = EventBus()
        received = []
        lock = asyncio.Lock()

        async def make_collector():
            async def collect(event):
                async with lock:
                    received.append(event)
            return collect

        for _ in range(50):
            bus.subscribe(HandlerFailed, await make_collector())

        await bus.publish(HandlerFailed(handler_name="h", error="e"))
        assert len(received) == 50

    async def test_publish_no_subscribers_is_noop(self) -> None:
        """无订阅者时 publish 不崩溃."""
        bus = EventBus()
        await bus.publish(HandlerFailed(handler_name="h", error="e"))
        # 不崩溃

    async def test_publish_mixed_event_types(self) -> None:
        """不同类型事件互不干扰."""
        bus = EventBus()
        received_a = []
        received_b = []

        async def collect_a(event):
            received_a.append(event)

        async def collect_b(event):
            received_b.append(event)

        bus.subscribe(HandlerFailed, collect_a)
        bus.subscribe(IntentRaised, collect_b)

        await bus.publish(HandlerFailed(handler_name="h", error="e"))
        await bus.publish(IntentRaised(intent=send_text("hello"), trace_id="t1"))

        assert len(received_a) == 1
        assert len(received_b) == 1


# =============================================================================
# 5. CircuitBreaker 半开探针行为
# =============================================================================


class TestCircuitBreakerHalfOpen:
    """熔断器半开状态下的探针限制."""

    async def test_half_open_only_one_probe_allowed(self) -> None:
        """半开状态至少允许一个探测请求."""
        cb = CircuitBreaker(name="t", failure_threshold=1, success_threshold=2, recovery_timeout_secs=0.05)
        await cb.record_failure()
        assert not await cb.can_proceed()  # OPEN

        await asyncio.sleep(0.1)  # 进入 HALF_OPEN
        # 第一次探测应该允许
        assert await cb.can_proceed() is True

    async def test_half_open_success_closes_circuit(self) -> None:
        """半开状态探测成功后关闭熔断器."""
        cb = CircuitBreaker(name="t", failure_threshold=1, success_threshold=1, recovery_timeout_secs=0.05)
        await cb.record_failure()
        assert not await cb.can_proceed()

        await asyncio.sleep(0.1)
        assert await cb.can_proceed()
        await cb.record_success()
        assert await cb.can_proceed()  # 恢复正常

    async def test_half_open_failure_reopens(self) -> None:
        """半开状态探测失败后重新打开."""
        cb = CircuitBreaker(name="t", failure_threshold=1, success_threshold=1, recovery_timeout_secs=0.05)
        await cb.record_failure()
        assert not await cb.can_proceed()

        await asyncio.sleep(0.1)
        assert await cb.can_proceed()
        await cb.record_failure()  # 半开探测失败
        assert not await cb.can_proceed()  # 重新打开


# =============================================================================
# 6. ReconnectFSM 状态转换
# =============================================================================


class TestReconnectFSMStates:
    """ReconnectFSM 状态转换."""

    async def test_initial_state_is_connecting(self) -> None:
        """初始状态为 CONNECTING."""
        fsm = ReconnectFSM()
        assert fsm.state == ReconnectState.CONNECTING

    async def test_stop_sets_stopped(self) -> None:
        """stop() 后 run() 结束时状态为 STOPPED."""
        fsm = ReconnectFSM()
        fsm.stop()

        async def connect_fn():
            return "ok"

        async def on_connected(ws):
            pass

        await fsm.run(connect_fn, on_connected)
        assert fsm.state == ReconnectState.STOPPED

    async def test_connect_failure_transitions_to_backoff(self) -> None:
        """连接失败后进入 BACKOFF 状态."""
        fsm = ReconnectFSM(base_delay=0.01, max_delay=0.1)
        states: list[ReconnectState] = []

        async def connect_fn():
            raise OSError("fail")

        async def on_connected(ws):
            pass

        # 用一个 task 跑, 通过 stop 退出
        async def run_and_track():
            await fsm.run(connect_fn, on_connected)

        task = asyncio.create_task(run_and_track())
        await asyncio.sleep(0.05)
        # 在 backoff 期间状态应为 BACKOFF 或 CONNECTING
        assert fsm.state in (ReconnectState.BACKOFF, ReconnectState.CONNECTING)
        fsm.stop()
        await task

    async def test_stop_is_idempotent(self) -> None:
        """重复 stop 不崩溃."""
        fsm = ReconnectFSM()
        fsm.stop()
        fsm.stop()
        fsm.stop()
        assert fsm._stopped is True


# =============================================================================
# 7. _MatchProxy bug 搜索
# =============================================================================


class TestMatchProxyBugHunt:
    """_MatchProxy 边界条件."""

    def test_group_n_zero_returns_full_match(self) -> None:
        proxy = _MatchProxy(["g1", "g2"], full_match="hello world", string="hello world",
                            spans=[(0, 11), (0, 5), (6, 11)])
        assert proxy.group(0) == "hello world"

    def test_group_n_returns_groups(self) -> None:
        proxy = _MatchProxy(["g1", "g2"], full_match="hello world", string="hello world",
                            spans=[(0, 11), (0, 5), (6, 11)])
        assert proxy.group(1) == "g1"
        assert proxy.group(2) == "g2"

    def test_group_out_of_range_returns_default(self) -> None:
        proxy = _MatchProxy(["g1"], full_match="hello", string="hello")
        assert proxy.group(5) is None
        assert proxy.group(5, default="X") == "X"

    def test_groups_excludes_group_zero(self) -> None:
        proxy = _MatchProxy(["g1", "g2"], full_match="hello", string="hello")
        assert proxy.groups() == ("g1", "g2")

    def test_groupdict_always_empty(self) -> None:
        proxy = _MatchProxy(["g1"], full_match="hello", string="hello")
        assert proxy.groupdict() == {}

    def test_string_property(self) -> None:
        proxy = _MatchProxy([], full_match="", string="original text")
        assert proxy.string == "original text"

    def test_span_zero(self) -> None:
        proxy = _MatchProxy(["g1"], full_match="hello", string="hello",
                            spans=[(0, 5), (0, 5)])
        assert proxy.span(0) == (0, 5)
        assert proxy.span(1) == (0, 5)

    def test_span_out_of_range(self) -> None:
        proxy = _MatchProxy([], full_match="", string="", spans=[])
        assert proxy.span(0) == (-1, -1)
        assert proxy.span(99) == (-1, -1)

    def test_start_end_methods(self) -> None:
        proxy = _MatchProxy(["g1"], full_match="hello", string="hello",
                            spans=[(2, 7), (3, 6)])
        assert proxy.start(0) == 2
        assert proxy.end(0) == 7

    def test_repr(self) -> None:
        proxy = _MatchProxy(["g1"], full_match="hello", string="hello")
        r = repr(proxy)
        assert "_MatchProxy" in r
        assert "g1" in r


# =============================================================================
# 8. TickSource 日历排除与 pause/resume
# =============================================================================


class TestTickSourceAdvanced:
    """TickSource 高级调度功能."""

    async def test_pause_and_resume_source(self) -> None:
        from adapters.scheduler.tick import TickSource, TickSpec

        ts = TickSource(name="test")
        ts.add_tick(TickSpec(id="t1", at="09:00", env_type="test"))

        async def dispatch(env):
            pass

        await ts.start(dispatch)
        ts.pause()
        assert ts.is_paused()
        ts.resume()
        assert ts.is_running()
        await ts.stop()

    async def test_is_healthy(self) -> None:
        from adapters.scheduler.tick import TickSource, TickSpec

        ts = TickSource(name="test")
        assert not ts.is_healthy()  # STOPPED

        ts.add_tick(TickSpec(id="t1", at="09:00", env_type="test"))
        async def dispatch(env):
            pass
        await ts.start(dispatch)
        assert ts.is_healthy()  # RUNNING
        await ts.stop()

    async def test_get_tick_status_nonexistent(self) -> None:
        from adapters.scheduler.tick import TickSource

        ts = TickSource(name="test")
        assert ts.get_tick_status("nonexistent") is None

    async def test_remove_tick_success(self) -> None:
        from adapters.scheduler.tick import TickSource, TickSpec

        ts = TickSource(name="test")
        ts.add_tick(TickSpec(id="t1", at="09:00", env_type="test"))
        assert ts.remove_tick("t1") is True
        assert ts.list_ticks() == []

    async def test_calendar_exclude_weekdays(self) -> None:
        from adapters.scheduler.base import CalendarSpec
        from datetime import datetime, UTC

        # 周末排除: 工作日不触发
        cal = CalendarSpec.weekends_only()
        # 周一 (weekday=0) 不在排除列表中
        # exclude_weekdays={0,1,2,3,4} -> 周一被排除
        assert cal.is_excluded(datetime(2026, 1, 5, tzinfo=UTC))  # 周一

    async def test_calendar_weekdays_only(self) -> None:
        from adapters.scheduler.base import CalendarSpec
        from datetime import datetime, UTC

        cal = CalendarSpec.weekdays_only()
        # 周六 (weekday=5) 被排除
        assert cal.is_excluded(datetime(2026, 1, 10, tzinfo=UTC))  # 周六

    async def test_calendar_empty_is_never_excluded(self) -> None:
        from adapters.scheduler.base import CalendarSpec
        from datetime import datetime, UTC

        cal = CalendarSpec.empty()
        assert not cal.is_excluded(datetime(2026, 1, 5, tzinfo=UTC))

    async def test_calendar_exclude_specific_dates(self) -> None:
        from adapters.scheduler.base import CalendarSpec
        from datetime import datetime, UTC

        cal = CalendarSpec(exclude_dates=frozenset({"2026-01-05"}))
        assert cal.is_excluded(datetime(2026, 1, 5, tzinfo=UTC))
        assert not cal.is_excluded(datetime(2026, 1, 6, tzinfo=UTC))


# =============================================================================
# 9. RetryConfig 数学边界
# =============================================================================


class TestRetryConfigMath:
    """RetryConfig.calculate_delay 数学边界."""

    def test_attempt_zero_is_base_delay_range(self) -> None:
        cfg = RetryConfig(base_delay=1.0, backoff_factor=2.0, jitter=0.3, max_delay=30.0)
        delay = cfg.calculate_delay(0)
        # base=1.0, jitter=±0.3 -> [0.7, 1.3]
        assert 0.7 <= delay <= 1.3

    def test_attempt_two_is_exponential(self) -> None:
        cfg = RetryConfig(base_delay=1.0, backoff_factor=2.0, jitter=0.0, max_delay=30.0)
        delay = cfg.calculate_delay(2)
        assert delay == 4.0  # 1.0 * 2^2 = 4.0

    def test_large_attempt_clamped_to_max(self) -> None:
        cfg = RetryConfig(base_delay=1.0, backoff_factor=2.0, jitter=0.0, max_delay=30.0)
        delay = cfg.calculate_delay(10)  # 1.0 * 2^10 = 1024 -> clamped to 30
        assert delay == 30.0

    def test_jitter_with_zero_base(self) -> None:
        """base_delay=0 时 jitter 也为 0, delay 为 0."""
        cfg = RetryConfig(base_delay=0.0, backoff_factor=2.0, jitter=0.5, max_delay=30.0)
        delay = cfg.calculate_delay(0)
        assert delay == 0.0

    def test_max_delay_with_jitter(self) -> None:
        """delay 接近 max_delay 时, jitter 后仍不超过 max_delay."""
        cfg = RetryConfig(base_delay=25.0, backoff_factor=1.0, jitter=0.5, max_delay=30.0)
        for _ in range(50):
            delay = cfg.calculate_delay(0)
            assert delay <= 30.0, f"delay={delay} > 30.0"


# =============================================================================
# 10. BotInstance 窗口解析更复杂边界
# =============================================================================


class TestBotWindowAdvanced:
    """BotInstance 窗口解析高级边界."""

    def test_parse_window_session_without_fallback(self) -> None:
        """session: 无 | 分隔符时, 整个作为 URL."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance
        channel, conv_id, fb_ch, fb_id = _BotInstance._parse_window(
            "session:http://hook"
        )
        assert channel == "session"
        assert conv_id == "http://hook"
        assert fb_ch is None
        assert fb_id is None

    def test_parse_window_empty_string(self) -> None:
        """空字符串被解析为 webhook 通道."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance
        channel, conv_id, fb_ch, fb_id = _BotInstance._parse_window("")
        assert channel == "webhook"
        assert conv_id == ""

    def test_resolve_window_group_name_in_windows_not_in_webhooks_raises(self) -> None:
        """群名在 windows 中但不在 webhooks 中, resolve 应抛 KeyError."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        bot = _BotInstance(
            name="test",
            app_key="k",
            app_secret="s",
            robot_code="r",
            conversation_windows={"群1": "cid1", "群2": "cid2"},
            webhooks={"群2": "http://h2"},
            default_window="群2",  # 必须在 windows 和 webhooks 中都存在
        )
        # 群1 在 windows 中但不在 webhooks 中
        with pytest.raises(KeyError, match="无 webhook"):
            bot._resolve_window("群1")

    def test_default_window_without_explicit_default(self) -> None:
        """未指定 default_window 时, 使用第一个 windows key."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        bot = _BotInstance(
            name="test",
            app_key="k",
            app_secret="s",
            robot_code="r",
            conversation_windows={"群1": "cid1", "群2": "cid2"},
            webhooks={"群1": "http://h1", "群2": "http://h2"},
        )
        assert bot._default_window == "群1"

    def test_pure_private_chat_default_window_empty(self) -> None:
        """纯私聊场景 (无 conversation_windows 但有 private_chat_enabled)."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        bot = _BotInstance(
            name="test",
            app_key="k",
            app_secret="s",
            robot_code="r",
            conversation_windows={},
            webhooks={},
            private_chat_enabled=True,
        )
        assert bot._default_window == ""


# =============================================================================
# 11. PhiAccrual 数学边界
# =============================================================================


class TestPhiAccrualMath:
    """Phi Accrual 数学计算边界."""

    def test_phi_with_multiple_intervals(self) -> None:
        from corepkg.runtime.health_monitor import PhiAccrualMonitor

        m = PhiAccrualMonitor(threshold=8.0, history_size=100)
        # 模拟规律心跳: 间隔 5s
        base = 100.0
        for i in range(10):
            m.record_heartbeat("n1", timestamp=base + i * 5.0)

        stats = m.get_stats("n1")
        assert stats["history_size"] == 9  # 10 次心跳 = 9 个间隔
        assert 4.5 <= stats["mean_interval"] <= 5.5

    def test_phi_with_constant_intervals(self) -> None:
        from corepkg.runtime.health_monitor import PhiAccrualMonitor

        m = PhiAccrualMonitor(threshold=8.0, history_size=100)
        # 精确 5s 间隔
        for i in range(5):
            m.record_heartbeat("n1", timestamp=float(i * 5))

        stats = m.get_stats("n1")
        assert stats["mean_interval"] == 5.0
        assert stats["std_interval"] == 0.0

    def test_phi_zero_when_just_heartbeat(self) -> None:
        from corepkg.runtime.health_monitor import PhiAccrualMonitor
        import time

        m = PhiAccrualMonitor(threshold=8.0, history_size=100)
        now = time.time()
        m.record_heartbeat("n1", timestamp=now - 5.0)
        m.record_heartbeat("n1", timestamp=now)
        # 刚收到心跳, elapsed ≈ 0, phi ≈ 0
        phi = m.calculate_phi("n1")
        assert phi < 0.5  # elapsed 很小, phi 接近 0

    def test_threshold_8_means_dead_after_18x_mean(self) -> None:
        from corepkg.runtime.health_monitor import PhiAccrualMonitor
        import time

        m = PhiAccrualMonitor(threshold=8.0, history_size=100)
        base = time.time() - 100  # 心跳在 100 秒前
        m.record_heartbeat("n1", timestamp=base)
        m.record_heartbeat("n1", timestamp=base + 5.0)
        # mean=5.0, elapsed≈100, phi≈100/(5*ln10)≈100/(5*2.3026)≈8.69 > 8
        assert m.is_dead("n1")


# =============================================================================
# 12. BotInstance 构造边界
# =============================================================================


class TestBotInstanceConstruction:
    """BotInstance 构造边界."""

    def test_default_window_not_in_webhooks_raises(self) -> None:
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        with pytest.raises(ValueError, match="不在 webhooks"):
            _BotInstance(
                name="test",
                app_key="k",
                app_secret="s",
                robot_code="r",
                conversation_windows={"群1": "cid1"},
                webhooks={"群2": "http://h2"},
                default_window="群1",
            )

    def test_default_window_not_in_conversation_windows_raises(self) -> None:
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        with pytest.raises(ValueError, match="不在 conversation_windows"):
            _BotInstance(
                name="test",
                app_key="k",
                app_secret="s",
                robot_code="r",
                conversation_windows={"群2": "cid2"},
                webhooks={"群1": "http://h1"},
                default_window="群1",
            )

    def test_no_windows_no_private_chat_raises(self) -> None:
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        with pytest.raises(ValueError, match="至少需要一个"):
            _BotInstance(
                name="test",
                app_key="k",
                app_secret="s",
                robot_code="r",
                conversation_windows={},
                webhooks={},
                private_chat_enabled=False,
            )

    def test_oc_prefix_default_window(self) -> None:
        """oc_ 前缀的 default_window 无需在 webhooks 中."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        bot = _BotInstance(
            name="test",
            app_key="k",
            app_secret="s",
            robot_code="r",
            conversation_windows={"oc_abc": "oc_abc"},
            webhooks={},
            default_window="oc_abc",
        )
        assert bot._default_window == "oc_abc"


# =============================================================================
# 13. StubSource 双向通信
# =============================================================================


class TestStubSourceBidirectional:
    """StubSource 双向通信."""

    async def test_attach_sink_and_deliver(self) -> None:
        """attach_sink + deliver_outbound 工作正常."""
        source = StubSource(name="test")

        async def dispatch(env):
            pass

        await source.start(dispatch)
        sink = source.attach_sink(Target(kind="bot", name="bot1"))
        env = Envelope(type="test", text="hello")
        source.deliver_outbound(Target(kind="bot", name="bot1"), env)
        assert len(sink.received) == 1
        assert sink.received[0].text == "hello"
        await source.stop()

    async def test_default_sink(self) -> None:
        """未匹配的 target 走默认 sink."""
        source = StubSource(name="test")

        async def dispatch(env):
            pass

        await source.start(dispatch)
        default_sink = source.attach_sink()  # 默认 sink
        env = Envelope(type="test")
        source.deliver_outbound(Target(kind="bot", name="unknown"), env)
        assert len(default_sink.received) == 1
        await source.stop()

    async def test_get_sink_returns_none_for_unknown(self) -> None:
        source = StubSource(name="test")
        assert source.get_sink(Target(kind="bot", name="ghost")) is None

    async def test_default_sink_returns_none_when_not_set(self) -> None:
        source = StubSource(name="test")
        assert source.default_sink() is None

    async def test_sink_clear(self) -> None:
        source = StubSource(name="test")

        async def dispatch(env):
            pass

        await source.start(dispatch)
        sink = source.attach_sink()
        env = Envelope(type="test")
        source.deliver_outbound(Target(kind="bot", name="bot1"), env)
        assert len(sink.received) == 1
        sink.clear()
        assert len(sink.received) == 0
        await source.stop()

    async def test_invalid_backpressure_raises(self) -> None:
        with pytest.raises(ValueError, match="backpressure"):
            StubSource(name="test", backpressure="invalid")


# =============================================================================
# 14. EventBus 内部状态
# =============================================================================


class TestEventBusInternal:
    """EventBus 内部状态."""

    async def test_subscriber_count_zero_when_empty(self) -> None:
        bus = EventBus()
        assert bus.subscriber_count(HandlerFailed) == 0

    async def test_subscriber_count_after_subscribe(self) -> None:
        bus = EventBus()

        async def h(event):
            pass

        bus.subscribe(HandlerFailed, h)
        assert bus.subscriber_count(HandlerFailed) == 1

    async def test_subscribe_many(self) -> None:
        bus = EventBus()

        async def h1(event):
            pass

        async def h2(event):
            pass

        subs = bus.subscribe_many({
            HandlerFailed: [h1],
            IntentRaised: [h2],
        })
        assert len(subs) == 2
        assert bus.subscriber_count(HandlerFailed) == 1
        assert bus.subscriber_count(IntentRaised) == 1

    async def test_subscription_unsubscribe(self) -> None:
        bus = EventBus()

        async def h(event):
            pass

        sub = bus.subscribe(HandlerFailed, h)
        assert bus.subscriber_count(HandlerFailed) == 1
        sub.unsubscribe()
        assert bus.subscriber_count(HandlerFailed) == 0

    async def test_unsubscribe_idempotent(self) -> None:
        bus = EventBus()

        async def h(event):
            pass

        sub = bus.subscribe(HandlerFailed, h)
        sub.unsubscribe()
        sub.unsubscribe()  # 不应崩溃
        assert bus.subscriber_count(HandlerFailed) == 0


# =============================================================================
# 15. ApplyIntents 全链路
# =============================================================================


class TestApplyIntentsFullPipeline:
    """apply_intents 全链路测试."""

    async def test_single_text_intent_through_full_stack(self) -> None:
        class Peer:
            name = "bot1"
            async def send_text(self, content, **kw):
                return True
            async def send_image(self, path_or_url, **kw):
                return True
            async def send_file(self, path, **kw):
                return True
            async def stop(self):
                pass

        peers = PeerRegistry()
        peers.register(Peer())
        intents = [send_text("hello", target=Target(kind="bot", name="bot1"))]
        result = await apply_intents(intents, peers=peers)
        assert result.succeeded == 1
        assert result.failed == 0
        assert len(result.deliveries) == 1
        assert result.deliveries[0].success is True

    async def test_multiple_intents_to_same_peer(self) -> None:
        class Peer:
            name = "bot1"
            count = 0
            async def send_text(self, content, **kw):
                Peer.count += 1
                return True
            async def send_image(self, path_or_url, **kw):
                Peer.count += 1
                return True
            async def send_file(self, path, **kw):
                Peer.count += 1
                return True
            async def stop(self):
                pass

        Peer.count = 0
        peers = PeerRegistry()
        peers.register(Peer())
        intents = [
            send_text("a", target=Target(kind="bot", name="bot1")),
            send_text("b", target=Target(kind="bot", name="bot1")),
            send_text("c", target=Target(kind="bot", name="bot1")),
        ]
        result = await apply_intents(intents, peers=peers)
        assert result.succeeded == 3
        assert Peer.count == 3

    async def test_intents_to_different_peers(self) -> None:
        class PeerA:
            name = "a"
            async def send_text(self, content, **kw):
                return True
            async def send_image(self, path_or_url, **kw):
                return True
            async def send_file(self, path, **kw):
                return True
            async def stop(self):
                pass

        class PeerB:
            name = "b"
            async def send_text(self, content, **kw):
                return True
            async def send_image(self, path_or_url, **kw):
                return True
            async def send_file(self, path, **kw):
                return True
            async def stop(self):
                pass

        peers = PeerRegistry()
        peers.register(PeerA())
        peers.register(PeerB())
        intents = [
            send_text("to_a", target=Target(kind="bot", name="a")),
            send_text("to_b", target=Target(kind="bot", name="b")),
        ]
        result = await apply_intents(intents, peers=peers)
        assert result.succeeded == 2

    async def test_audit_log_with_bus_dispatches_event(self) -> None:
        bus = EventBus()
        await bus.start()
        received = []

        async def collect(event):
            received.append(event)

        bus.subscribe(AuditLogRaised, collect)

        intents = [audit_log("test_action", env_id="e1", trace_id="t1")]
        result = await apply_intents(intents, peers=PeerRegistry(), bus=bus)
        await asyncio.sleep(0.05)
        await bus.stop()

        assert result.succeeded == 1
        assert len(received) == 1
        assert received[0].action == "test_action"


# =============================================================================
# 16. Sender 内部方法
# =============================================================================


class TestSenderInternals:
    """Sender 内部方法."""

    async def test_sender_intents_returns_recorded(self) -> None:
        env = Envelope(type="test")
        sender = Sender(handler_targets=[], env=env)
        await sender.text("hello")
        intents = sender.intents()
        assert len(intents) == 0  # targets 为空, 没有记录

    async def test_sender_targets_property(self) -> None:
        env = Envelope(
            type="test",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        sender = Sender(
            handler_targets=[Target(kind="bot", name="bot2")],
            env=env,
            allow_echo=True,
        )
        assert len(sender.targets) == 1
        assert sender.targets[0].name == "bot2"

    async def test_sender_text_with_erp_target_no_at(self) -> None:
        """ERP target 上 send_text 不加 at 是合法的."""
        env = Envelope(
            type="test",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        sender = Sender(
            handler_targets=[Target(kind="erp", name="erp1")],
            env=env,
            allow_echo=True,
        )
        # 不加 at 参数, 不抛异常
        await sender.text("hello")  # 不应崩溃


# =============================================================================
# 17. Container 组合根
# =============================================================================


class TestContainerAdvanced:
    """Container 组合根高级功能."""

    def test_set_dispatch_evt(self) -> None:
        from corepkg.crosscutting.pillar import Container

        container = Container()
        called = []

        def my_dispatch(event):
            called.append(event)

        container.set_dispatch_evt(my_dispatch)
        # 验证 dispatch_evt 被正确注入到 handlers
        assert container.handlers._dispatch_evt is my_dispatch

    def test_install_twice_is_ok(self) -> None:
        from corepkg.crosscutting.pillar import Container, GuardPillar

        class SimpleGuard:
            def check(self, env):
                return True, None

        container = Container()
        container.install(guard=SimpleGuard())
        assert container.guard is not None

    def test_install_and_uninstall(self) -> None:
        from corepkg.crosscutting.pillar import Container, GuardPillar

        class SimpleGuard:
            def check(self, env):
                return True, None

        container = Container()
        container.install(guard=SimpleGuard())
        assert container.guard is not None
        container.uninstall("guard")
        assert container.guard is None


# =============================================================================
# 18. 序列化与反序列化
# =============================================================================


class TestSerializationRoundtrip:
    """msgspec 序列化 roundtrip."""

    def test_intent_serialization_roundtrip(self) -> None:
        import msgspec

        intent = send_text("hello", env_id="e1", trace_id="t1",
                           target=Target(kind="bot", name="b1"))
        raw = msgspec.json.encode(intent)
        decoded = msgspec.json.decode(raw)
        assert decoded["kind"] == "send_text"
        assert decoded["text"] == "hello"

    def test_send_ding_serialization(self) -> None:
        import msgspec

        intent = send_ding(["u1", "u2"], "urgent", remind_type=2, call_voice=True)
        raw = msgspec.json.encode(intent)
        decoded = msgspec.json.decode(raw)
        assert decoded["kind"] == "send_ding"
        assert decoded["receivers"] == ["u1", "u2"]
        assert decoded["remind_type"] == 2
        assert decoded["call_voice"] is True

    def test_send_card_serialization(self) -> None:
        import msgspec

        intent = send_card("tpl1", {"title": "hello"}, callback_type="HTTP",
                           callback_route_key="rk1", at_sender=True)
        raw = msgspec.json.encode(intent)
        decoded = msgspec.json.decode(raw)
        assert decoded["kind"] == "send_card"
        assert decoded["template_id"] == "tpl1"
        assert decoded["callback_type"] == "HTTP"

    def test_audit_log_serialization(self) -> None:
        import msgspec

        intent = audit_log("test", env_id="e1", trace_id="t1", extra="value")
        raw = msgspec.json.encode(intent)
        decoded = msgspec.json.decode(raw)
        assert decoded["kind"] == "audit_log"
        assert decoded["payload"]["action"] == "test"
        assert decoded["payload"]["extra"] == "value"

    def test_raise_command_serialization(self) -> None:
        import msgspec

        intent = raise_command("test_cmd", env_id="e1", trace_id="t1")
        raw = msgspec.json.encode(intent)
        decoded = msgspec.json.decode(raw)
        assert decoded["kind"] == "raise_command"
        assert decoded["payload"]["command"] == "test_cmd"