"""Adapters messaging — 对接钉钉 / ERP / Tick 的消息收发适配器。

子模块:
- dingtalk_bot    : 钉钉 Bot SDK 适配器(BotInstance)
- dingtalk_token  : 钉钉 AccessToken 管理
- erp_ws          : ERP WebSocket Peer
- dingtalk_stream : 钉钉 Stream 消息源
- erp_server      : ERP WebSocket 服务端消息源
- erp_client      : ERP WebSocket 客户端消息源
- tick            : 本地定时 tick 消息源

> 钉钉 SDK(alibabacloud_dingtalk)并非所有环境都装;用 __getattr__ 懒加载,
> 访问 BotInstance/DingtalkToken 时才 import。
> 钉钉 Stream/Server/Client/Tick/Erp WS 适配器是无第三方依赖的,直接 import。
"""
from typing import Any

from adapters.messaging.dingtalk_stream import DingtalkStreamSource
from adapters.messaging.erp_client import ErpClientSource
from adapters.messaging.erp_server import ErpServerSource
from adapters.messaging.erp_ws import ErpInstance
from adapters.messaging.tick import TickSource, TickSpec

__all__ = [
    "BotInstance", "DingtalkToken", "ErpInstance",
    "DingtalkStreamSource", "ErpServerSource", "ErpClientSource",
    "TickSource", "TickSpec",
]

_LAZY_EXPORTS = {
    "BotInstance": "adapters.messaging.dingtalk_bot",
    "DingtalkToken": "adapters.messaging.dingtalk_token",
}


def __getattr__(name: str) -> Any:
    if name in _LAZY_EXPORTS:
        import importlib
        mod = importlib.import_module(_LAZY_EXPORTS[name])
        return getattr(mod, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")