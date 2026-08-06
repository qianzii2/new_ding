# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ErpInstance 单元测试."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from adapters.messaging.erp_ws import ErpInstance
from tests.unit.adapters.asserts import expect_equal, expect_false, expect_is_none, expect_true

class _TestErpInstance:
    """ErpInstance 行为验证."""

    @staticmethod
    async def test_stop_when_not_connected() -> None:
        """ErpInstance 未连接时 stop() 不抛异常,_ws 保持 None。"""
        inst = ErpInstance(name="test_erp", ws_url="ws://127.0.0.1:9999/ws")
        expect_is_none(inst._ws, "inst._ws 初始为 None")
        await inst.stop()
        expect_is_none(inst._ws, "stop 后 _ws 仍为 None")

    @staticmethod
    async def test_stop_close_raises_exception() -> None:
        """stop() 时 ws.close() 抛异常不应导致 stop() 自身抛异常,_ws 仍设为 None。"""
        inst = ErpInstance(name="test_erp", ws_url="ws://127.0.0.1:9999/ws")
        mock_ws = AsyncMock()
        mock_ws.close.side_effect = RuntimeError("already closed")
        inst._ws = mock_ws

        # 不应抛异常
        await inst.stop()
        expect_is_none(inst._ws, "stop 后 _ws 已重置为 None")

    @staticmethod
    async def test_send_text_when_not_connected() -> None:
        """_ws 为 None 时 send_text 返回 False 并记录 warning。"""
        inst = ErpInstance(name="test_erp", ws_url="ws://127.0.0.1:9999/ws")
        result = await inst.send_text("hello")
        expect_false(result, "send_text 返回 False")
        expect_is_none(inst._ws, "_ws 保持 None")

    @staticmethod
    async def test_send_text_success() -> None:
        """正常发送路径:_ws.send 成功时返回 True。"""
        inst = ErpInstance(name="test_erp", ws_url="ws://127.0.0.1:9999/ws")
        mock_ws = MagicMock()
        mock_ws.send = AsyncMock()
        mock_ws.do_send = None
        inst._ws = mock_ws

        result = await inst.send_text("hello world", message_type="erp.reply")
        expect_true(result, "send_text 返回 True")
        mock_ws.send.assert_awaited_once()
        # 验证发送的 JSON 内容
        call_args = mock_ws.send.await_args[0][0]
        assert '"hello world"' in call_args
        assert '"erp.reply"' in call_args
        # 验证 sender 字段（payload.sender → build_erp_envelope 能读到 sender_name）
        assert '"sender"' in call_args
        assert '"test_erp"' in call_args

    @staticmethod
    async def test_send_text_send_raises_exception() -> None:
        """ws.send 抛异常时 send_text 返回 False。"""
        inst = ErpInstance(name="test_erp", ws_url="ws://127.0.0.1:9999/ws")
        mock_ws = MagicMock()
        mock_ws.send = AsyncMock(side_effect=ConnectionError("reset by peer"))
        mock_ws.do_send = None
        inst._ws = mock_ws

        result = await inst.send_text("hello")
        expect_false(result, "ws.send 抛异常后 send_text 返回 False")

    @staticmethod
    async def test_send_text_default_message_type() -> None:
        """未指定 message_type 时使用 default_message_type。"""
        inst = ErpInstance(
            name="test_erp",
            ws_url="ws://127.0.0.1:9999/ws",
            default_message_type="erp.notify",
        )
        mock_ws = MagicMock()
        mock_ws.send = AsyncMock()
        mock_ws.do_send = None
        inst._ws = mock_ws

        await inst.send_text("hello")
        call_args = mock_ws.send.await_args[0][0]
        assert '"erp.notify"' in call_args

    @staticmethod
    async def test_send_text_fallback_to_do_send() -> None:
        """ws.send 不存在时 fallback 到 ws.do_send。"""
        inst = ErpInstance(name="test_erp", ws_url="ws://127.0.0.1:9999/ws")
        mock_ws = MagicMock()
        mock_ws.send = None
        mock_ws.do_send = AsyncMock()
        inst._ws = mock_ws

        result = await inst.send_text("hello")
        expect_true(result, "fallback 到 do_send 时返回 True")
        mock_ws.do_send.assert_awaited_once()

    @staticmethod
    async def test_send_image_must_raise_not_implemented() -> None:
        """P0-11: send_image 必须显式抛 NotImplementedError, 不再静默发送文本.

        历史行为: send_image(path) 内部调 send_text("[image] path"),
        上游若没检测就把文本误当作图片处理. 修复后显式抛错让调用方
        立即知道 ERP 通道暂未实现图片上传.
        """
        import pytest

        inst = ErpInstance(name="test_erp", ws_url="ws://127.0.0.1:9999/ws")
        mock_ws = MagicMock()
        mock_ws.send = AsyncMock()
        mock_ws.do_send = None
        inst._ws = mock_ws

        with pytest.raises(NotImplementedError):
            await inst.send_image("/path/to/image.png")

        # 不再触发文本发送
        expect_false(
            mock_ws.send.await_count > 0
            or (mock_ws.do_send and mock_ws.do_send.await_count > 0),
            "send_image 不应再触发 send_text 占位实现",
        )

    @staticmethod
    async def test_send_file_must_raise_not_implemented() -> None:
        """P0-11: send_file 必须显式抛 NotImplementedError."""
        import pytest

        inst = ErpInstance(name="test_erp", ws_url="ws://127.0.0.1:9999/ws")
        mock_ws = MagicMock()
        mock_ws.send = AsyncMock()
        mock_ws.do_send = None
        inst._ws = mock_ws

        with pytest.raises(NotImplementedError):
            await inst.send_file("/path/to/doc.pdf")

        expect_false(
            mock_ws.send.await_count > 0,
            "send_file 不应再触发 send_text 占位实现",
        )


TestErpInstance = _TestErpInstance
