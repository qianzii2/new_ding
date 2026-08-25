# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Peer 抽象 + Registry.

本模块只保留平台层的注册表抽象, 不 import 任何 SDK:
- ``PeerRegistry``: 通用 peer 路由表, handler dispatch 时按 name 查找.

SDK 实现 (BotInstance) 住在 ``adapters.messaging``,
由 ``adapters.messaging`` re-export. platform 层不 import 钉钉 SDK.

peer 的公共接口由 ``corepkg.runtime.ports.CoreChannel`` Protocol 定义 (send_text /
send_image / send_file / stop + name).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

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

        Raises:
            KeyError: 未注册的 peer 名.
        """
        if name not in self._peers:
            msg = f"peer {name!r} 未注册"
            raise KeyError(msg)
        return self._peers[name]

    def all(self) -> dict[str, CoreChannel]:
        """返回所有 peer 的浅拷贝字典."""
        return dict(self._peers)


__all__ = ["PeerRegistry"]