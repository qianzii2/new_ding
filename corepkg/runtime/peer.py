# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Peer 抽象 + Registry.

本模块只保留平台层的注册表抽象, 不 import 任何 SDK:
- ``PeerRegistry``: 通用 peer 路由表, handler dispatch 时按 name 查找.
- ``BotInstanceRegistry``: BotInstance 的单例索引, 供 DingtalkStreamSource 注入
  StreamClient 时按 name 定位已注册的 bot.

SDK 实现 (BotInstance / ErpInstance / DingtalkToken) 住在 ``adapters.messaging``,
由 ``adapters.messaging`` 与 ``app`` 层 re-export. platform 层不 import 钉钉 SDK.

peer 的公共接口由 ``corepkg.runtime.ports.CoreChannel`` Protocol 定义 (send_text /
send_image / send_file / stop + name).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from corepkg.runtime.ports import CoreChannel


class PeerRegistry:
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

        注意: 与 BotInstanceRegistry.get 接口不同 —— 本方法在未找到时抛
        KeyError (而非返回 None). 这是因为 sender.apply_intents 的调用方
        依赖 try/except KeyError 做错误处理, 改为返回 None 会破坏该契约.
        BotInstanceRegistry 是内部单例, 接口不同是刻意为之, 不要强行统一.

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


class BotInstanceRegistry:
    """BotInstance 注册表（单例）, 用于 StreamClient 注入.

    **与 PeerRegistry 的区别 (避免混淆)**:
    - ``PeerRegistry``: 通用 peer 路由表, handler dispatch 时通过 ``peers.get(name)``
      查找 peer 实例; Container 持有, 生命周期与 App 一致.
    - ``_BotInstanceRegistry``: 仅用于 BotInstance, 供 ``DingtalkStreamSource`` 在
      启动时通过 ``instance().get(self.name)`` 找到已注册的 BotInstance 并注入
      ``DingtalkStreamClient``. 它是模块级单例, 独立于 Container 生命周期.

    两者**不会**同步: ``PeerRegistry`` 里的 peer 和 ``_BotInstanceRegistry`` 里的 bot
    是同一个对象的不同索引, 职责不同. 不要尝试合并它们.
    """

    _instance: "BotInstanceRegistry | None" = None

    def __init__(self) -> None:
        self._bots: dict[str, Any] = {}

    @classmethod
    def instance(cls) -> "BotInstanceRegistry":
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


__all__ = ["BotInstanceRegistry", "PeerRegistry"]
