# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""适配器层错误路径测试: DingtalkToken、ERP 错误处理.

测试场景:
- DingtalkToken 刷新失败与重试
- ERP 未连接时的发送失败
- ERP send_image/send_file 不支持
"""

from __future__ import annotations


class TestDingtalkToken:
    """DingtalkToken 错误路径."""

    @staticmethod
    def test_token_creation_with_valid_params() -> None:
        """正常参数创建不抛异常."""
        from adapters.messaging.dingtalk_token import DingtalkToken
        token = DingtalkToken(app_key="test_key", app_secret="test_secret")
        assert token is not None

    @staticmethod
    def test_token_early_expire_default() -> None:
        """early_expire_s 默认值 200 秒."""
        from adapters.messaging.dingtalk_token import DingtalkToken
        token = DingtalkToken(app_key="key", app_secret="secret")
        assert token._early_expire_s == 200

    @staticmethod
    def test_token_initial_token_is_none() -> None:
        """初始状态下 _token 为 None."""
        from adapters.messaging.dingtalk_token import DingtalkToken
        token = DingtalkToken(app_key="key", app_secret="secret")
        assert token._token is None, "初始 token 应为 None"

    @staticmethod
    def test_token_lock_is_threading_lock() -> None:
        """_lock 是 threading.Lock 实例."""
        import threading
        from adapters.messaging.dingtalk_token import DingtalkToken
        token = DingtalkToken(app_key="key", app_secret="secret")
        assert isinstance(token._lock, type(threading.Lock())), "应为 threading.Lock"


class TestErpInstanceErrors:
    """ErpInstance 错误路径."""

    @staticmethod
    async def test_send_text_when_not_connected() -> None:
        """未连接时 send_text 返回 False, 不抛异常."""
        from adapters.messaging.erp_ws import ErpInstance
        erp = ErpInstance(name="test_erp", ws_url="ws://localhost:9999")
        result = await erp.send_text("hello")
        assert result is False, "未连接应返回 False"

    @staticmethod
    async def test_send_image_always_returns_false() -> None:
        """ERP send_image 始终返回 False (协议不支持)."""
        from adapters.messaging.erp_ws import ErpInstance
        erp = ErpInstance(name="test_erp", ws_url="ws://localhost:9999")
        result = await erp.send_image("https://example.com/img.png")
        assert result is False, "ERP 不支持图片发送"

    @staticmethod
    async def test_send_file_always_returns_false() -> None:
        """ERP send_file 始终返回 False (协议不支持)."""
        from adapters.messaging.erp_ws import ErpInstance
        erp = ErpInstance(name="test_erp", ws_url="ws://localhost:9999")
        result = await erp.send_file("/tmp/report.pdf")
        assert result is False, "ERP 不支持文件发送"

    @staticmethod
    async def test_stop_when_not_connected() -> None:
        """未连接时 stop() 不抛异常."""
        from adapters.messaging.erp_ws import ErpInstance
        erp = ErpInstance(name="test_erp", ws_url="ws://localhost:9999")
        await erp.stop()  # 不应抛异常

    @staticmethod
    def test_erp_instance_name() -> None:
        """ErpInstance.name 正确设置."""
        from adapters.messaging.erp_ws import ErpInstance
        erp = ErpInstance(name="my_erp", ws_url="ws://localhost:9999")
        assert erp.name == "my_erp"


class TestReconnectFSMFullFlow:
    """ReconnectFSM 完整状态机流转."""

    @staticmethod
    async def test_fsm_connect_fail_then_success() -> None:
        """连接失败 2 次 → 第 3 次成功 → 正常停止."""
        from corepkg.runtime.reconnect import ReconnectFSM, ReconnectState
        fsm = ReconnectFSM(base_delay=0.01, max_delay=0.1)
        call_count = 0

        async def _connect() -> str:
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                raise OSError("connection refused")
            return "connected"

        connected = False

        async def _on_connected(ws: str) -> None:
            nonlocal connected
            connected = True
            fsm.stop()

        await fsm.run(_connect, _on_connected)
        assert call_count == 3, "应重试 3 次才成功"
        assert connected, "on_connected 应被调用"
        assert fsm.state == ReconnectState.STOPPED

    @staticmethod
    async def test_fsm_on_connected_error_triggers_backoff() -> None:
        """on_connected 异常触发 BACKOFF 重连."""
        from corepkg.runtime.reconnect import ReconnectFSM, ReconnectState
        fsm = ReconnectFSM(base_delay=0.01, max_delay=0.1)
        connect_count = 0
        on_connected_count = 0

        async def _connect() -> str:
            nonlocal connect_count
            connect_count += 1
            return "connected"

        async def _on_connected(ws: str) -> None:
            nonlocal on_connected_count
            on_connected_count += 1
            if on_connected_count == 1:
                raise OSError("on_connected failed")
            fsm.stop()

        await fsm.run(_connect, _on_connected)
        assert connect_count >= 2, "on_connected 失败后应重连"
        assert on_connected_count >= 2, "on_connected 应被重试"
        assert fsm.state == ReconnectState.STOPPED

    @staticmethod
    async def test_fsm_stop_during_backoff() -> None:
        """BACKOFF 期间 stop() 能正常退出."""
        from corepkg.runtime.reconnect import ReconnectFSM, ReconnectState
        fsm = ReconnectFSM(base_delay=0.01, max_delay=0.1)
        call_count = 0

        async def _connect() -> str:
            nonlocal call_count
            call_count += 1
            raise OSError("always fail")

        async def _on_connected(ws: str) -> None:
            pass

        import asyncio
        async def _run_and_stop() -> None:
            await asyncio.sleep(0)  # yield control: let FSM enter BACKOFF
            fsm.stop()

        await asyncio.gather(fsm.run(_connect, _on_connected), _run_and_stop())
        assert fsm.state == ReconnectState.STOPPED

    @staticmethod
    def test_fsm_initial_state() -> None:
        """初始状态 CONNECTING."""
        from corepkg.runtime.reconnect import ReconnectFSM, ReconnectState
        fsm = ReconnectFSM()
        assert fsm.state == ReconnectState.CONNECTING

    @staticmethod
    def test_fsm_custom_params() -> None:
        """自定义 base_delay / max_delay / jitter 参数."""
        from corepkg.runtime.reconnect import ReconnectFSM
        fsm = ReconnectFSM(base_delay=5.0, max_delay=120.0, jitter=0.5)
        assert fsm.base_delay == 5.0
        assert fsm.max_delay == 120.0
        assert fsm.jitter == 0.5