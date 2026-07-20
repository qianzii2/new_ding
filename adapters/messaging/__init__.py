# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Adapters messaging — 对接钉钉 / ERP / Tick 的消息收发适配器。.

子模块:
- dingtalk_bot    : 钉钉 Bot SDK 适配器(BotInstance)
- dingtalk_token  : 钉钉 AccessToken 管理
- erp_ws          : ERP WebSocket Peer
- dingtalk_stream : 钉钉 Stream 消息源
- erp_server      : ERP WebSocket 服务端消息源
- erp_client      : ERP WebSocket 客户端消息源
- tick            : 本地定时 tick 消息源
"""

from adapters.messaging.dingtalk_bot import BotInstance
from adapters.messaging.dingtalk_stream import DingtalkStreamSource
from adapters.messaging.dingtalk_token import DingtalkToken
from adapters.messaging.erp_client import ErpClientSource
from adapters.messaging.erp_server import ErpServerSource
from adapters.messaging.erp_ws import ErpInstance
from adapters.messaging.tick import TickSource, TickSpec

__all__ = [
    "BotInstance",
    "DingtalkStreamSource",
    "DingtalkToken",
    "ErpClientSource",
    "ErpInstance",
    "ErpServerSource",
    "TickSource",
    "TickSpec",
]
