"""Peer 抽象 + Registry。

SDK 实现 BotInstance / ErpInstance / DingtalkToken 全部住在 ``adapters.messaging``
子包(PR-3 起);本模块只保留:
- ``Peer`` ABC(给 type signature 与 isinstance 用)
- ``PeerRegistry``
- 对 SDK 实现的 re-export,保持 ``from corepkg.runtime.peer import BotInstance`` 等
  历史路径可用。

platform 层不允许 import 钉钉 SDK;SDK 隔离是 PR-3 的核心收益。

注:为避免顶层 import 触发 adapters 依赖,SDK re-export 走 __getattr__ 延迟。
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class Peer(ABC):
    """消息发送 peer。不接收消息。"""

    name: str = ""

    @abstractmethod
    async def send_text(self, content: str, *,
                        at: list[str] | None = None,
                        is_at_all: bool = False, **kw) -> bool:
        """发送文本消息。at/is_at_all 仅 Bot 有效。"""

    @abstractmethod
    async def send_image(self, path_or_url: str, **kw) -> bool:
        """发送图片。path_or_url: 本地路径或 media_id。"""

    @abstractmethod
    async def send_file(self, path: str, **kw) -> bool:
        """发送文件。path: 本地文件路径。"""

    @abstractmethod
    async def stop(self) -> None:
        """关闭资源。"""


class PeerRegistry:
    def __init__(self, peers: dict[str, Peer] | None = None) -> None:
        self._peers: dict[str, Peer] = dict(peers or {})

    def register(self, peer: Peer) -> None:
        if peer.name in self._peers:
            raise ValueError(f"peer {peer.name!r} 已注册")
        self._peers[peer.name] = peer

    def get(self, name: str) -> Peer:
        if name not in self._peers:
            raise KeyError(f"peer {name!r} 未注册")
        return self._peers[name]

    def all(self) -> dict[str, Peer]:
        return dict(self._peers)


def __getattr__(name: str):  # pragma: no cover - 延迟加载
    """SDK 实现(BotInstance / ErpInstance / DingtalkToken)按需 import。

    钉钉 SDK 装好时返回真实类;未装时返回占位 stub,方便:
    - 单测里只测 bot peer 协议,不需要拉钉钉
    - CI 没装钉钉 SDK 也能通过单元测试

    占位 stub 在使用时(实例化)再 raise,提示安装 alibabacloud_dingtalk。
    """
    import importlib

    if name == "BotInstance":
        try:
            return importlib.import_module(
                "adapters.messaging.dingtalk_bot"
            ).BotInstance
        except ImportError as exc:
            return _MissingSDK(name, exc)
    if name == "ErpInstance":
        try:
            return importlib.import_module(
                "adapters.messaging.erp_ws"
            ).ErpInstance
        except ImportError as exc:
            return _MissingSDK(name, exc)
    if name == "DingtalkToken":
        try:
            return importlib.import_module(
                "adapters.messaging.dingtalk_token"
            ).DingtalkToken
        except ImportError as exc:
            return _MissingSDK(name, exc)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class _MissingSDK:
    """钉钉 SDK 未安装时的占位类。

    出现在 module attribute 上,实例化时 raise ImportError。
    这样 `from corepkg.runtime.peer import BotInstance` 不会失败,
    但 `BotInstance(...)` 会立即报错,提示安装 alibabacloud_dingtalk。
    """

    __slots__ = ("_name", "_orig_exc")

    def __init__(self, name: str, orig_exc: ImportError) -> None:
        self._name = name
        self._orig_exc = orig_exc

    def __call__(self, *args, **kwargs):
        raise ImportError(
            f"无法实例化 {self._name}: 钉钉 SDK 未安装."
            " pip install alibabacloud_dingtalk"
        ) from self._orig_exc

    def __repr__(self) -> str:
        return f"<MissingSDK {self._name}>"


__all__ = ["Peer", "BotInstance", "ErpInstance", "PeerRegistry", "DingtalkToken"]
