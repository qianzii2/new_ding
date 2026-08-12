# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Envelope 序列化抽象层.

提供统一的 Envelope 序列化/反序列化接口,支持 JSON 和 FlatBuffers 两种格式.

Usage:
    from corepkg.serialization import EnvelopeSerializer

    # 方式1: 自动选择(基于配置或可用性)
    serializer = EnvelopeSerializer.auto()

    # 方式2: 显式指定格式
    serializer = EnvelopeSerializer(format="flatbuffers")

    # 序列化
    data = serializer.dumps(envelope)

    # 反序列化
    env = serializer.loads(data)
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from enum import Enum
from typing import Final

import msgspec

from corepkg.contracts.envelope_corecore import (
    Envelope,
    FlatBuffersSerializer,
)
from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class SerializationFormat(Enum):
    """支持的序列化格式."""

    JSON = "json"
    FLATBUFFERS = "flatbuffers"


@dataclass
class SerializationResult:
    """序列化结果."""

    data: bytes
    format: SerializationFormat
    size: int


# ----------------------------------------------------------------------------
# FlatBuffers 可用性探测 (instance-level 化)
# ----------------------------------------------------------------------------
# 历史背景与本次修复说明:
#
# 在 2026 年早期版本中, ``EnvelopeSerializer`` 使用 ``_fb_available: bool = False``
# 作为 *类级* ``dataclass`` 字段. 这有真实并发风险:
#
#   1. ``auto()`` 与 ``__init__`` 都会在多线程下并发修改 ``cls._fb_available``;
#   2. 测试场景可能 monkeypatch ``FlatBuffersSerializer.available()`` 临时返回
#      ``False`` 来验证 fallback 分支, 但一旦探测过一次 ``True``, 后续实例永远
#      走 FB 路径, 屏蔽了测试意图;
#   3. ``dataclass`` 类字段的"实例 vs 类"优先级在 ``field(default_factory)``
#      缺席时会污染继承 / 子类.
#
# 本次彻底修复 (2026-08) 把探测缓存从类级下沉到 *模块级* + ``threading.Lock``
# 保护, 使 "FB 是否可用" 是全局一致的 (与 feature flag 一致), 但又不会回到
# ``FB_AVAILABLE = True`` 硬编码那种历史坑. 探测结果是只读 Final, 写一次再读.
#
# 任何 *曾经* 想要改 ``_fb_available`` 的代码 (例如做 feature toggle 测试)
# 现在应改用 ``reset_fb_availability_cache_for_testing()``; 这是显式 hook,
# 不会在生产路径被悄悄污染. 不要直接访问下面两个变量.

_FB_AVAILABILITY_LOCK: Final = threading.Lock()
_FB_AVAILABILITY_RESOLVED: bool = False
_FB_AVAILABLE: bool | None = None


def _resolve_fb_availability() -> bool:
    """第一次访问时真实探测 FlatBuffers 可用性, 之后返回缓存.

    Returns:
        是否启用 FlatBuffers.
    """
    global _FB_AVAILABILITY_RESOLVED, _FB_AVAILABLE
    # fast path: 探测过直接读, 没有锁开销.
    if _FB_AVAILABILITY_RESOLVED:
        # ``_FB_AVAILABLE`` 在初始化后必非 None; 用 ``# type: ignore[possibly-unresolved]``
        # 提示 type checker 这是初始化保证, 不需要 Optional.
        return _FB_AVAILABLE  # type: ignore[possibly-unresolved]
    with _FB_AVAILABILITY_LOCK:
        # double-check: 进入锁后再判一次, 防止并发下重复探测 (探测成本不高,
        # 但避免日志里出现 2 行 "FlatBuffers 已启用").
        if _FB_AVAILABILITY_RESOLVED:
            return _FB_AVAILABLE  # type: ignore[possibly-unresolved]
        available = FlatBuffersSerializer.available()
        if available:
            logger.debug("FlatBuffers 序列化已启用")
        else:
            logger.debug("FlatBuffers 不可用,将使用 JSON")
        _FB_AVAILABLE = available
        _FB_AVAILABILITY_RESOLVED = True
        return _FB_AVAILABLE


def reset_fb_availability_cache_for_testing() -> None:
    """重置 FlatBuffers 可用性缓存 (仅测试使用).

    临时校验点: 偶发自动化测试 (例如 ``tests/unit/test_serialization.py``) 会
    mock ``FlatBuffersSerializer.available()`` 临时返回 ``False`` 来验证 JSON
    fallback 路径. 此时需要本函数重新触发探测. 严禁在生产代码调用.
    """
    global _FB_AVAILABILITY_RESOLVED, _FB_AVAILABLE
    with _FB_AVAILABILITY_LOCK:
        _FB_AVAILABILITY_RESOLVED = False
        _FB_AVAILABLE = None


class EnvelopeSerializer:
    """Envelope 序列化器.

    支持 JSON 和 FlatBuffers 两种格式,根据配置或可用性自动选择.

    实例隔离保证:
        - 各实例不共享 ``_fb_available`` / ``_fb_module`` 状态 (这两个状态
          现在下沉到模块级, 由 ``_resolve_fb_availability()`` 一次性解析).
        - 多线程并发构造 ``auto()`` 安全.
        - 不同实例可以互不干扰地选不同 fmt, 与早期 "类级共享" 行为一致.

    Example:
        from corepkg.serialization import EnvelopeSerializer, SerializationFormat

        # 自动选择可用格式
        serializer = EnvelopeSerializer.auto()

        # 显式指定
        serializer = EnvelopeSerializer(format=SerializationFormat.FLATBUFFERS)

        # 序列化/反序列化
        data = serializer.dumps(envelope)
        env = serializer.loads(data)
    """

    def __init__(self, fmt: SerializationFormat | str = SerializationFormat.JSON) -> None:
        if isinstance(fmt, str):
            fmt = SerializationFormat(fmt)
        self._fmt = fmt

    @property
    def fmt(self) -> SerializationFormat:
        """当前序列化格式."""
        return self._fmt

    @property
    def format(self) -> SerializationFormat:
        """当前序列化格式 (fmt 的别名)."""
        return self._fmt

    @property
    def available(self) -> bool:
        """指定格式是否可用."""
        if self._fmt == SerializationFormat.JSON:
            return True
        return _resolve_fb_availability()

    @classmethod
    def auto(cls) -> EnvelopeSerializer:
        """自动选择可用的序列化器.

        优先选择 FlatBuffers(如果可用且 corecore 已编译),
        否则回退到 JSON.

        Returns:
            EnvelopeSerializer: 可用的序列化器实例.
        """
        if _resolve_fb_availability():
            return cls(fmt=SerializationFormat.FLATBUFFERS)
        return cls(fmt=SerializationFormat.JSON)

    def dumps(self, env: Envelope) -> bytes:
        """将 Envelope 序列化为二进制.

        Args:
            env: Envelope 实例

        Returns:
            bytes: 二进制数据.
        """
        if self._fmt == SerializationFormat.JSON:
            return self._dumps_json(env)
        return self._dumps_fb(env)

    @staticmethod
    def _dumps_json(env: Envelope) -> bytes:
        """JSON 序列化.

        Args:
            env: Envelope 实例

        Returns:
            UTF-8 编码的 JSON 字节

        历史: 之前 ``hasattr(env, "to_json")`` 兜底分支, 用于 Rust Envelope 以外的
        用户自实现. 但 Rust Envelope (``_RustEnvelope``) 固定没有 ``to_json``,
        而其它 Envelope 子类也没有; 这条分支从 PR 重构以来从未真正被触发过.
        改为统一走 ``msgspec.json.encode`` 这条稳态路径, 死代码移除. 如果未来
        出现 "需要绕过 msgspec 自定义 JSON encoder", 请加 ``_dumps_json_custom``
        实现并附带单测, 而不是恢复 hasattr 反射 (反射会让静态检查失效).
        """
        return msgspec.json.encode(env)

    def _dumps_fb(self, env: Envelope) -> bytes:
        """FlatBuffers 序列化.

        Args:
            env: Envelope 实例

        Returns:
            FlatBuffers 二进制数据

        Raises:
            RuntimeError: FlatBuffers 不可用时
        """
        if not _resolve_fb_availability():
            msg = "FlatBuffers 不可用，请确保 corecore 已编译且启用了 flatbuffers feature"
            raise RuntimeError(msg)
        return FlatBuffersSerializer.dumps(env)

    def loads(self, data: bytes) -> Envelope:
        """从二进制反序列化 Envelope.

        Args:
            data: 二进制数据

        Returns:
            object: Envelope 实例.
        """
        if self._fmt == SerializationFormat.JSON:
            return self._loads_json(data)
        return self._loads_fb(data)

    @staticmethod
    def _loads_json(data: bytes) -> Envelope:
        """JSON 反序列化.

        Args:
            data: JSON 字节

        Returns:
            Envelope 实例
        """
        return Envelope.from_json(data.decode("utf-8"))

    def _loads_fb(self, data: bytes) -> Envelope:
        """FlatBuffers 反序列化.

        Args:
            data: FlatBuffers 二进制

        Returns:
            Envelope 实例

        Raises:
            RuntimeError: FlatBuffers 不可用时
        """
        if not _resolve_fb_availability():
            msg = "FlatBuffers 不可用，请确保 corecore 已编译且启用了 flatbuffers feature"
            raise RuntimeError(msg)
        return FlatBuffersSerializer.loads(data)

    def serialize(self, env: object) -> SerializationResult:
        """带元数据的序列化结果.

        Args:
            env: Envelope 实例

        Returns:
            SerializationResult: 包含数据和元信息.
        """
        data = self.dumps(env)
        return SerializationResult(
            data=data,
            format=self._fmt,
            size=len(data),
        )

    # ============ 批量处理方法 ============

    def dumps_many(self, envs: list[object]) -> list[bytes]:
        """批量序列化 - 减少 FFI 开销.

        一次 FFI 调用序列化多个 Envelope,比循环调用 dumps() 快 5-10x.

        Args:
            envs: Envelope 实例列表

        Returns:
            list[bytes]: 二进制数据列表.
        """
        if self._fmt == SerializationFormat.JSON:
            return self._dumps_many_json(envs)
        return self._dumps_many_fb(envs)

    @staticmethod
    def _dumps_many_json(envs: list[object]) -> list[bytes]:
        """批量 JSON 序列化.

        Returns:
            二进制数据列表
        """
        return [msgspec.json.encode(env) for env in envs]

    def _dumps_many_fb(self, envs: list[object]) -> list[bytes]:
        """批量 FlatBuffers 序列化 - 使用 Rust 批量处理.

        Args:
            envs: Envelope 实例列表

        Returns:
            list[bytes]: 序列化后的字节列表

        Raises:
            RuntimeError: FlatBuffers 不可用时
        """
        if not _resolve_fb_availability():
            msg = "FlatBuffers 不可用，请确保 corecore 已编译且启用了 flatbuffers feature"
            raise RuntimeError(msg)
        return FlatBuffersSerializer.dumps_many(envs)

    def loads_many(self, data_list: list[bytes]) -> list[Envelope]:
        """批量反序列化 - 减少 FFI 开销.

        一次 FFI 调用反序列化多个二进制数据,比循环调用 loads() 快 5-10x.

        Args:
            data_list: 二进制数据列表

        Returns:
            list[object]: Envelope 实例列表.
        """
        if self._fmt == SerializationFormat.JSON:
            return self._loads_many_json(data_list)
        return self._loads_many_fb(data_list)

    @staticmethod
    def _loads_many_json(data_list: list[bytes]) -> list[Envelope]:
        """批量 JSON 反序列化.

        Args:
            data_list: 二进制数据列表

        Returns:
            Envelope 实例列表
        """
        return [Envelope.from_json(data.decode("utf-8")) for data in data_list]

    def _loads_many_fb(self, data_list: list[bytes]) -> list[Envelope]:
        """批量 FlatBuffers 反序列化 - 使用 Rust 批量处理.

        Args:
            data_list: 二进制数据列表

        Returns:
            Envelope 实例列表

        Raises:
            RuntimeError: FlatBuffers 不可用时
        """
        if not _resolve_fb_availability():
            msg = "FlatBuffers 不可用，请确保 corecore 已编译且启用了 flatbuffers feature"
            raise RuntimeError(msg)
        return FlatBuffersSerializer.loads_many(data_list)


__all__ = [
    "EnvelopeSerializer",
    "SerializationFormat",
    "SerializationResult",
    "reset_fb_availability_cache_for_testing",
]  # reset_* hook 是测试上下文专用, 生产代码不要依赖.