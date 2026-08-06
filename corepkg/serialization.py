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

from dataclasses import dataclass
from enum import Enum

import msgspec

from corepkg.contracts.envelope_corecore import (
    FB_AVAILABLE,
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


class EnvelopeSerializer:
    """Envelope 序列化器.

    支持 JSON 和 FlatBuffers 两种格式,根据配置或可用性自动选择.

    Attributes:
        _fmt: 序列化格式.
        _json_available: JSON 是否可用.
        _fb_available: FlatBuffers 是否可用.
        _fb_module: FlatBuffers 模块.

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

    _json_available: bool = True
    _fb_available: bool = False
    _fb_module: type | None = None

    def __init__(self, fmt: SerializationFormat | str = SerializationFormat.JSON) -> None:
        if isinstance(fmt, str):
            fmt = SerializationFormat(fmt)
        self._fmt = fmt
        self._ensure_availability()

    @classmethod
    def _ensure_availability(cls) -> None:
        """检查 FlatBuffers 可用性,仅执行一次.

        历史包袱: 早期实现只看 ``FB_AVAILABLE`` (硬编码 True), 但 Rust 端
        feature 未启用时 ``envelope_to_bytes`` 仍抛 ``RuntimeError``.
        这里改为真实探测: 调 ``FlatBuffersSerializer.available()`` (后者内部
        真实 try/except ``envelope_to_bytes``).
        """
        if cls._fb_available:
            return

        if cls._fb_module is None:
            if FlatBuffersSerializer.available():
                cls._fb_available = True
                cls._fb_module = FlatBuffersSerializer
                logger.debug("FlatBuffers 序列化已启用")
            else:
                logger.debug("FlatBuffers 不可用,将使用 JSON")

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
            return self._json_available
        return self._fb_available

    @classmethod
    def auto(cls) -> EnvelopeSerializer:
        """自动选择可用的序列化器.

        优先选择 FlatBuffers(如果可用且 corecore 已编译),
        否则回退到 JSON.

        Returns:
            EnvelopeSerializer: 可用的序列化器实例.
        """
        cls._ensure_availability()
        if cls._fb_available:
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
        """
        if hasattr(env, "to_json"):
            return env.to_json().encode("utf-8")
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
        if not self._fb_available:
            msg = "FlatBuffers 不可用，请确保 corecore 已编译且启用了 flatbuffers feature"
            raise RuntimeError(msg)
        return self._fb_module.dumps(env)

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
        if not self._fb_available:
            msg = "FlatBuffers 不可用，请确保 corecore 已编译且启用了 flatbuffers feature"
            raise RuntimeError(msg)
        return self._fb_module.loads(data)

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
        return [
            env.to_json().encode("utf-8") if hasattr(env, "to_json") else msgspec.json.encode(env)
            for env in envs
        ]

    def _dumps_many_fb(self, envs: list[object]) -> list[bytes]:
        """批量 FlatBuffers 序列化 - 使用 Rust 批量处理.

        Args:
            envs: Envelope 实例列表

        Returns:
            list[bytes]: 序列化后的字节列表

        Raises:
            RuntimeError: FlatBuffers 不可用时
        """
        if not self._fb_available:
            msg = "FlatBuffers 不可用，请确保 corecore 已编译且启用了 flatbuffers feature"
            raise RuntimeError(msg)
        return self._fb_module.dumps_many(envs)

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
        if not self._fb_available:
            msg = "FlatBuffers 不可用，请确保 corecore 已编译且启用了 flatbuffers feature"
            raise RuntimeError(msg)
        return self._fb_module.loads_many(data_list)


__all__ = [
    "EnvelopeSerializer",
    "SerializationFormat",
    "SerializationResult",
]
