# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Messaging — 消息收发适配器.

Protocol:
    - MessageChannel (corepkg.runtime.ports)
    - EventStream (corepkg.runtime.ports)

实现:
    - base.py           : 抽象基类
    - dingtalk_bot.py   : 钉钉 Bot SDK 适配器
    - dingtalk_token.py : 钉钉 AccessToken 管理
    - dingtalk_stream.py : 钉钉 Stream 消息源
    - erp_ws.py         : ERP WebSocket Peer
    - erp_client.py     : ERP WebSocket 客户端消息源
    - erp_server.py     : ERP WebSocket 服务端消息源
"""

from adapters.messaging.dingtalk_bot import BotInstance
from adapters.messaging.dingtalk_stream import DingtalkStreamSource
from adapters.messaging.dingtalk_token import DingtalkToken
from adapters.messaging.erp_client import ErpClientSource
from adapters.messaging.erp_server import ErpServerSource
from adapters.messaging.erp_ws import ErpInstance

__all__ = [
    "BotInstance",
    "DingtalkStreamSource",
    "DingtalkToken",
    "ErpClientSource",
    "ErpInstance",
    "ErpServerSource",
]
