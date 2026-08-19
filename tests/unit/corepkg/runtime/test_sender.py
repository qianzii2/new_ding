# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Sender 测试: 意图收集、fan-out、错误处理.

测试场景:
- 正常: Sender.text/image/file 收集 Intent
- 边界: 空 handlers、无 target
- 错误: ERP target 不支持 at/is_at_all
- 状态: Sender.intents() 累积验证
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, Target
from corepkg.contracts.intent import Intent, send_text
from corepkg.runtime.sender import Sender, NotSupportedForErpError


class TestSenderIntentCollection:
    """Sender 记录 Intent 到缓冲区."""

    @staticmethod
    def test_sender_text_records_intent() -> None:
        """Sender.text() 记录 SendTextIntent."""
        env = Envelope(type="test", text="hello")
        sender = Sender(
            handler_targets=[Target(kind="bot", name="bot1")],
            env=env,
        )
        # text() 是 async, 但只记录 intent
        import asyncio
        asyncio.run(sender.text("hello world"))
        intents = sender.intents()
        assert len(intents) == 1
        assert intents[0].kind == "send_text"
        assert intents[0].text == "hello world"

    @staticmethod
    def test_sender_image_records_intent() -> None:
        """Sender.image() 记录 SendImageIntent."""
        import asyncio
        env = Envelope(type="test")
        sender = Sender(
            handler_targets=[Target(kind="bot", name="bot1")],
            env=env,
        )
        asyncio.run(sender.image("https://example.com/img.png"))
        intents = sender.intents()
        assert len(intents) == 1
        assert intents[0].kind == "send_image"
        assert intents[0].path_or_url == "https://example.com/img.png"

    @staticmethod
    def test_sender_file_records_intent() -> None:
        """Sender.file() 记录 SendFileIntent."""
        import asyncio
        env = Envelope(type="test")
        sender = Sender(
            handler_targets=[Target(kind="bot", name="bot1")],
            env=env,
        )
        asyncio.run(sender.file("/tmp/report.pdf"))
        intents = sender.intents()
        assert len(intents) == 1
        assert intents[0].kind == "send_file"
        assert intents[0].path == "/tmp/report.pdf"

    @staticmethod
    def test_sender_multiple_targets() -> None:
        """多个 targets 时, 每个 target 生成一个 Intent."""
        import asyncio
        env = Envelope(type="test")
        sender = Sender(
            handler_targets=[
                Target(kind="bot", name="bot1"),
                Target(kind="bot", name="bot2"),
            ],
            env=env,
        )
        asyncio.run(sender.text("hello"))
        intents = sender.intents()
        assert len(intents) == 2
        assert intents[0].target.name == "bot1"
        assert intents[1].target.name == "bot2"

    @staticmethod
    def test_sender_intents_is_copy() -> None:
        """Sender.intents() 返回拷贝, 修改不影响内部."""
        import asyncio
        env = Envelope(type="test")
        sender = Sender(
            handler_targets=[Target(kind="bot", name="bot1")],
            env=env,
        )
        asyncio.run(sender.text("hello"))
        intents = sender.intents()
        intents.clear()  # 修改拷贝
        assert len(sender.intents()) == 1, "修改拷贝不影响内部累积"

    @staticmethod
    def test_sender_targets_property() -> None:
        """Sender.targets 返回去重后的目标列表."""
        env = Envelope(type="test")
        sender = Sender(
            handler_targets=[Target(kind="bot", name="bot1")],
            env=env,
        )
        targets = sender.targets
        assert len(targets) == 1
        assert targets[0].kind == "bot"
        assert targets[0].name == "bot1"


class TestSenderDarkScenarios:
    """Sender 暗场景."""

    @staticmethod
    def test_erp_target_rejects_at() -> None:
        """ERP target 上调用 at 参数抛出 NotSupportedForErpError."""
        import asyncio
        env = Envelope(type="test")
        sender = Sender(
            handler_targets=[Target(kind="erp", name="erp1")],
            env=env,
        )
        with pytest.raises(NotSupportedForErpError):
            asyncio.run(sender.text("hello", at=["user1"]))

    @staticmethod
    def test_erp_target_rejects_is_at_all() -> None:
        """ERP target 上调用 is_at_all 抛出 NotSupportedForErpError."""
        import asyncio
        env = Envelope(type="test")
        sender = Sender(
            handler_targets=[Target(kind="erp", name="erp1")],
            env=env,
        )
        with pytest.raises(NotSupportedForErpError):
            asyncio.run(sender.text("hello", is_at_all=True))

    @staticmethod
    def test_empty_handler_targets() -> None:
        """空 handler_targets 时, intents() 返回空列表."""
        import asyncio
        env = Envelope(type="test")
        sender = Sender(handler_targets=[], env=env)
        asyncio.run(sender.text("hello"))
        intents = sender.intents()
        assert len(intents) == 0

    @staticmethod
    def test_sender_with_env_reply_to() -> None:
        """env.reply_to 优先级高于 handler_targets."""
        import asyncio
        env = Envelope(
            type="test",
            reply_to=Target(kind="bot", name="reply_bot", window="cid:abc"),
        )
        sender = Sender(
            handler_targets=[Target(kind="bot", name="bot1")],
            env=env,
        )
        # reply_to 优先, 但 handler_targets 也被合并
        targets = sender.targets
        assert len(targets) >= 1
        # reply_to 的 bot 应在列表中
        names = [t.name for t in targets]
        assert "reply_bot" in names


class TestSenderApplyIntents:
    """apply_intents: fan-out 到 peer."""

    @staticmethod
    async def test_apply_intents_empty(peer_registry: Any) -> None:
        """空 Intent 列表返回空 SendResult."""
        from corepkg.runtime.sender import apply_intents
        result = await apply_intents([], peers=peer_registry)
        assert result.succeeded == 0
        assert result.failed == 0

    @staticmethod
    async def test_apply_intents_send_text(peer_registry: Any, bot_peer: Any) -> None:
        """send_text Intent 被发送到 peer."""
        from corepkg.runtime.sender import apply_intents
        intent = send_text("hello", target=Target(kind="bot", name="bot1"))
        result = await apply_intents([intent], peers=peer_registry)
        assert result.succeeded == 1
        assert result.failed == 0
        # 验证 peer 收到了调用
        assert len(bot_peer.sent) == 1
        assert bot_peer.sent[0]["method"] == "send_text"
        assert bot_peer.sent[0]["content"] == "hello"

    @staticmethod
    async def test_apply_intents_unknown_peer(peer_registry: Any) -> None:
        """未知 peer 返回错误."""
        from corepkg.runtime.sender import apply_intents
        intent = send_text("hello", target=Target(kind="bot", name="nonexistent"))
        result = await apply_intents([intent], peers=peer_registry)
        assert result.failed == 1
        assert "nonexistent" in result.errors

    @staticmethod
    async def test_apply_intents_no_target_uses_default(peer_registry: Any, bot_peer: Any) -> None:
        """无 target 的 Intent 使用 default_targets."""
        from corepkg.runtime.sender import apply_intents
        intent = send_text("hello")  # no target
        result = await apply_intents(
            [intent],
            peers=peer_registry,
            default_targets=[Target(kind="bot", name="bot1")],
        )
        assert result.succeeded == 1
        assert len(bot_peer.sent) == 1