# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Token 刷新测试: 异常区分、重试、并发安全.

覆盖应测项: I008

测试策略:
- Mock SDK 的 get_access_token 方法
- 契约验证: mock 必须通过 assert_protocol_compliant 检查
- 正向断言: 正常刷新、重试耗尽、ClientException 不重试
- 反向断言: expire_at 未到时不过期
"""

from __future__ import annotations

import threading
import time
from typing import Any, Protocol

import pytest

from adapters.messaging.dingtalk_token import DingtalkToken
from alibabacloud_tea_openapi.exceptions import ClientException
from tests.conftest import assert_protocol_compliant


# ---- 局部 Protocol: 只验证 _refresh() 实际调用的方法 ----

class _TokenClientProtocol(Protocol):
    """DingtalkToken._refresh() 实际调用的 OAuth2Client 方法子集."""

    def get_access_token(self, request: Any) -> Any:
        ...


# ---- Mock 响应 ----

class _FakeResponse:
    """模拟 SDK GetAccessTokenResponse."""

    class _Body:
        def __init__(self, access_token: str, expire_in: int) -> None:
            self.access_token = access_token
            self.expire_in = expire_in

    def __init__(self, access_token: str = "fake-token", expire_in: int = 7200) -> None:
        self.body = self._Body(access_token, expire_in)


class _FakeOAuthClient:
    """模拟 SDK OAuth2Client."""

    def __init__(self) -> None:
        self.call_count = 0
        self._fail_count = 0
        self._fail_with: type[BaseException] | None = None

    def set_fail_count(self, n: int) -> None:
        self._fail_count = n

    def set_fail_with(self, exc_type: type[BaseException]) -> None:
        self._fail_with = exc_type

    def get_access_token(self, request: Any) -> _FakeResponse:
        self.call_count += 1
        if self.call_count <= self._fail_count:
            if self._fail_with is not None:
                raise self._fail_with(code="AuthError", message="mock error")
            raise ConnectionError("mock network error")
        return _FakeResponse()


# ---- 契约验证 ----

# 确保 mock client 满足 _refresh() 所需的最小协议
assert_protocol_compliant(_FakeOAuthClient(), _TokenClientProtocol, label="_FakeOAuthClient")

# ---- Fixtures ----

@pytest.fixture
def fake_client() -> _FakeOAuthClient:
    return _FakeOAuthClient()


@pytest.fixture
def token(fake_client: _FakeOAuthClient) -> DingtalkToken:
    """创建 DingtalkToken 并注入 mock client."""
    t = DingtalkToken(app_key="test_key", app_secret="test_secret")
    # 替换 _oauth_client 为 mock
    t._oauth_client = fake_client  # type: ignore[attr-defined]
    return t


# ---- 测试 ----

class TestTokenRefresh:
    """Token 刷新: 正常路径."""

    def test_normal_refresh(self, token: DingtalkToken, fake_client: _FakeOAuthClient) -> None:
        """正常刷新获取 access_token."""
        # 强制过期
        token._expire_at = 0
        result = token.access_token
        assert result == "fake-token"
        assert fake_client.call_count == 1

    def test_token_cached_within_expiry(self, token: DingtalkToken, fake_client: _FakeOAuthClient) -> None:
        """expire_at 未到时使用缓存 token."""
        # 先刷新一次
        token._expire_at = 0
        _ = token.access_token
        assert fake_client.call_count == 1

        # 再次获取不应再调用 SDK
        _ = token.access_token
        assert fake_client.call_count == 1, "缓存期内不应重复刷新"

    def test_token_auto_refresh_on_expiry(self, token: DingtalkToken, fake_client: _FakeOAuthClient) -> None:
        """过期后自动刷新."""
        token._expire_at = 0
        _ = token.access_token
        assert fake_client.call_count == 1

        # 模拟过期
        token._expire_at = 0
        _ = token.access_token
        assert fake_client.call_count == 2, "过期后应重新刷新"


class TestTokenRetry:
    """Token 刷新: 重试逻辑."""

    def test_retry_on_network_error(self, token: DingtalkToken, fake_client: _FakeOAuthClient) -> None:
        """网络错误时重试."""
        fake_client.set_fail_count(2)  # 前两次失败，第三次成功
        token._expire_at = 0

        result = token.access_token
        assert result == "fake-token"
        assert fake_client.call_count == 3, "应重试 2 次后成功"

    def test_retry_exhausted_raises(self, token: DingtalkToken, fake_client: _FakeOAuthClient) -> None:
        """重试 3 次后仍失败则抛出异常."""
        fake_client.set_fail_count(10)  # 永远失败
        token._expire_at = 0

        with pytest.raises(ConnectionError):
            _ = token.access_token
        assert fake_client.call_count == 3, "应重试 3 次"


class TestTokenClientException:
    """Token 刷新: ClientException 不重试."""

    def test_client_exception_not_retried(self, token: DingtalkToken, fake_client: _FakeOAuthClient) -> None:
        """ClientException（认证失败）不重试."""
        fake_client.set_fail_count(10)
        fake_client.set_fail_with(ClientException)
        token._expire_at = 0

        with pytest.raises(ClientException):
            _ = token.access_token
        assert fake_client.call_count == 1, "ClientException 应只调用一次，不重试"


class TestTokenConcurrency:
    """Token 刷新: 并发安全."""

    def test_concurrent_refresh_only_once(self, token: DingtalkToken, fake_client: _FakeOAuthClient) -> None:
        """多个线程同时触发刷新，只调用一次 SDK."""
        token._expire_at = 0
        results: list[str] = []
        errors: list[BaseException] = []

        def _get_token() -> None:
            try:
                results.append(token.access_token)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=_get_token) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0, f"不应有异常: {errors}"
        assert len(results) == 8, "所有线程应获取到 token"
        # 双重检查锁: 只应调用一次 SDK
        assert fake_client.call_count == 1, f"并发刷新应只调用一次 SDK, 实际 {fake_client.call_count}"


class TestTokenExpiry:
    """Token 过期时间计算."""

    def test_expire_at_calculated_correctly(self, token: DingtalkToken, fake_client: _FakeOAuthClient) -> None:
        """expire_at = now + expire_in - early_expire_s."""
        token._expire_at = 0
        _ = token.access_token

        now = int(time.time())
        expected = now + 7200 - 200  # expire_in=7200, early_expire_s=200
        # 允许 1 秒误差
        assert abs(token._expire_at - expected) <= 1

    def test_expire_at_with_zero_expire_in(self, token: DingtalkToken, fake_client: _FakeOAuthClient) -> None:
        """expire_in=0 时 token 几乎立即过期."""
        fake_client._fail_count = 0  # 确保成功
        # 使用 expire_in=0
        original_response = _FakeResponse(access_token="short-lived", expire_in=0)

        def _get_token(request: Any) -> _FakeResponse:
            fake_client.call_count += 1
            return original_response

        fake_client.get_access_token = _get_token  # type: ignore[method-assign]
        fake_client.call_count = 0

        token._expire_at = 0
        _ = token.access_token

        now = int(time.time())
        expected = now + 0 - 200
        assert abs(token._expire_at - expected) <= 1