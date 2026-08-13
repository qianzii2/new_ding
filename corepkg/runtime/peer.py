# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Peer 抽象 + Registry.

SDK 实现 BotInstance / ErpInstance / DingtalkToken 全部住在 ``adapters.messaging``
子包; 本模块只保留:
- ``PeerRegistry`` (peer 注册表)
- 对 SDK 实现的 re-export, 保持 ``from corepkg.runtime.peer import BotInstance`` 等
  历史路径可用.

platform 层不允许 import 钉钉 SDK; SDK 隔离是核心收益.

注: 为避免顶层 import 触发 adapters 依赖, SDK re-export 走 __getattr__ 延迟.

peer 的公共接口由 ``corepkg.runtime.ports.CoreChannel`` Protocol 定义 (send_text /
send_image / send_file / stop + name). 历史上这里曾有一个 ``Peer`` ABC 与
CoreChannel 完全同构 (四个方法一字不差), 造成"两份抽象"冗余; 现已删除,
PeerRegistry 直接以 CoreChannel 作为类型标注.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from corepkg.runtime.ports import CoreChannel


class _PeerRegistry:
    """peer 注册表.

    Args:
        peers: 初始 peer 字典.
    """

    def __init__(self, peers: dict[str, CoreChannel] | None = None) -> None:
        self._peers: dict[str, CoreChannel] = dict(peers or {})

    def register(self, peer: CoreChannel) -> None:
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

    def get(self, name: str) -> CoreChannel:
        """获取 peer.

        Args:
            name: peer 名称.

        Returns:
            CoreChannel: 对应 peer.

        Raises:
            KeyError: 未注册的 peer 名.
        """
        if name not in self._peers:
            msg = f"peer {name!r} 未注册"
            raise KeyError(msg)
        return self._peers[name]

    def all(self) -> dict[str, CoreChannel]:
        """返回所有 peer 的浅拷贝字典.

        Returns:
            dict[str, CoreChannel]: 所有 peer 的字典副本.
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
    """BotInstance 注册表（单例）, 用于 StreamClient 注入.

    **与 PeerRegistry 的区别 (避免混淆)**:
    - ``PeerRegistry``: 通用 peer 路由表, handler dispatch 时通过 ``peers.get(name)``
      查找 peer 实例; Container 持有, 生命周期与 App 一致.
    - ``_BotInstanceRegistry``: 仅用于 BotInstance, 供 ``DingtalkStreamSource`` 在
      启动时通过 ``instance().get(self.name)`` 找到已注册的 BotInstance 并注入
      ``DingtalkStreamClient``. 它是模块级单例, 独立于 Container 生命周期.

    两者**不会**同步: ``PeerRegistry`` 里的 peer 和 ``_BotInstanceRegistry`` 里的 bot
    是同一个对象的不同索引, 职责不同. 不要尝试合并它们.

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


__all__ = ["BotInstanceRegistry", "PeerRegistry"]
