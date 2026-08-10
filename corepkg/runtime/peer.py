# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Peer 抽象 + Registry.

SDK 实现 BotInstance / ErpInstance / DingtalkToken 全部住在 ``adapters.messaging``
子包; 本模块只保留:
- ``Peer`` ABC (给 type signature 与 isinstance 用)
- ``PeerRegistry``
- 对 SDK 实现的 re-export, 保持 ``from corepkg.runtime.peer import BotInstance`` 等
  历史路径可用.

platform 层不允许 import 钉钉 SDK; SDK 隔离是核心收益.

注: 为避免顶层 import 触发 adapters 依赖, SDK re-export 走 __getattr__ 延迟.
"""

from __future__ import annotations

import importlib
from abc import ABC, abstractmethod
from typing import Any, NoReturn


class Peer(ABC):
    """消息发送 peer. 不接收消息."""

    name: str = ""

    @abstractmethod
    async def send_text(
        self,
        content: str,
        *,
        at: list[str] | None = None,
        is_at_all: bool = False,
        **kw: Any,
    ) -> bool:
        """发送文本消息. at/is_at_all 仅 Bot 有效."""

    @abstractmethod
    async def send_image(self, path_or_url: str, **kw: Any) -> bool:
        """发送图片. path_or_url: 本地路径或 media_id."""

    @abstractmethod
    async def send_file(self, path: str, **kw: Any) -> bool:
        """发送文件. path: 本地文件路径."""

    @abstractmethod
    async def stop(self) -> None:
        """关闭资源."""


class _PeerRegistry:
    """peer 注册表.

    Args:
        peers: 初始 peer 字典.
    """

    def __init__(self, peers: dict[str, Peer] | None = None) -> None:
        self._peers: dict[str, Peer] = dict(peers or {})

    def register(self, peer: Peer) -> None:
        """注册 peer.

        Args:
            peer: 待注册的 peer.

        Raises:
            ValueError: 已有同名 peer.
        """
        if peer.name in self._peers:
            msg = f"peer {peer.name!r} 已注册"
            raise ValueError(msg)
        self._peers[peer.name] = peer

    def get(self, name: str) -> Peer:
        """获取 peer.

        Args:
            name: peer 名称.

        Returns:
            Peer: 对应 peer.

        Raises:
            KeyError: 未注册的 peer 名.
        """
        if name not in self._peers:
            msg = f"peer {name!r} 未注册"
            raise KeyError(msg)
        return self._peers[name]

    def all(self) -> dict[str, Peer]:
        """返回所有 peer 的浅拷贝字典.

        Returns:
            dict[str, Peer]: 所有 peer 的字典副本.
        """
        return dict(self._peers)


def __getattr__(name: str) -> Any:  # pragma: no cover - 延迟加载
    """SDK 实现 (BotInstance / ErpInstance / DingtalkToken) 按需 import.

    钉钉 SDK 装好时返回真实类; 未装时返回占位 stub, 方便:
    - 单测里只测 bot peer 协议, 不需要拉钉钉
    - CI 没装钉钉 SDK 也能通过单元测试

    占位 stub 在使用时 (实例化) 再 raise, 提示安装 alibabacloud_dingtalk.

    Args:
        name: 要导入的 SDK 名.

    Returns:
        Any: SDK 类或占位 stub.

    Raises:
        AttributeError: 名称不属于本模块导出的 SDK.
    """
    if name == "BotInstance":
        try:
            return importlib.import_module(
                "adapters.messaging.dingtalk_bot",
            ).BotInstance
        except ImportError as exc:
            return _MissingSDK(name, exc)
    if name == "ErpInstance":
        try:
            return importlib.import_module(
                "adapters.messaging.erp_ws",
            ).ErpInstance
        except ImportError as exc:
            return _MissingSDK(name, exc)
    if name == "DingtalkToken":
        try:
            return importlib.import_module(
                "adapters.messaging.dingtalk_token",
            ).DingtalkToken
        except ImportError as exc:
            return _MissingSDK(name, exc)
    msg = f"module {__name__!r} 没有属性 {name!r}"
    raise AttributeError(msg)


class _MissingSDK:
    """钉钉 SDK 未安装时的占位类.

    出现在 module attribute 上, 实例化时 raise ImportError.
    这样 `from corepkg.runtime.peer import BotInstance` 不会失败,
    但 `BotInstance(...)` 会立即报错, 提示安装 alibabacloud_dingtalk.

    Args:
        name: 类名.
        orig_exc: 原始 ImportError.
    """

    __slots__ = ("_name", "_orig_exc")

    def __init__(self, name: str, orig_exc: ImportError) -> None:
        self._name = name
        self._orig_exc = orig_exc

    def __call__(self, *_args: Any, **_kwargs: Any) -> NoReturn:
        """实例化时抛出 ImportError, 提示安装 SDK.

        Args:
            *_args: 占位, 忽略.
            **_kwargs: 占位, 忽略.

        Raises:
            ImportError: 钉钉 SDK 未安装.
        """
        msg = f"无法实例化 {self._name}: 钉钉 SDK 未安装. pip install alibabacloud_dingtalk"
        raise ImportError(
            msg,
        ) from self._orig_exc

    def __repr__(self) -> str:
        """返回占位 stub 的可读表示.

        Returns:
            str: 占位 stub 的字符串表示.
        """
        return f"<MissingSDK {self._name}>"


class _BotInstanceRegistry:
    """BotInstance 注册表（单例）.

    替代 dingtalk_bot/_base.py 中旧的模块级全局 dict _BOT_INSTANCES。
    _BotInstance 在 __init__ 中调用 register() 注册自己，
    DingtalkStreamSource 通过 get() 查找并注入 DingtalkStreamClient。
    """

    _instance: "_BotInstanceRegistry | None" = None

    def __init__(self) -> None:
        self._bots: dict[str, Any] = {}

    @classmethod
    def instance(cls) -> "_BotInstanceRegistry":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def register(self, bot: Any) -> None:
        self._bots[bot.name] = bot

    def get(self, name: str) -> Any | None:
        return self._bots.get(name)

    def unregister(self, name: str) -> None:
        self._bots.pop(name, None)

    def all(self) -> dict[str, Any]:
        return dict(self._bots)


BotInstanceRegistry = _BotInstanceRegistry

PeerRegistry = _PeerRegistry


__all__ = ["BotInstanceRegistry", "Peer", "PeerRegistry"]
