# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Messaging — 消息收发适配器.

Protocol:
    - CoreChannel + 10 个 Capability (corepkg.runtime.ports)
    - EventStream (corepkg.runtime.ports)

实现:
    - dingtalk_bot/   : BotInstance — 钉钉 Robot SDK 适配器 (B.4 拆包后)
    - dingtalk_token.py  : DingtalkToken — 钉钉 AccessToken 管理
    - dingtalk_stream.py : DingtalkStreamSource — 钉钉 Stream 消息源
    - erp_ws.py          : ErpInstance — ERP WebSocket Peer
    - erp_client.py      : ErpClientSource — 主动连接 ERP
    - erp_server.py      : ErpServerSource — 被动接收 ERP

注: ``adapters/messaging/dingtalk_bot.py`` 仅是 B.4 拆包前的兼容 facade,
re-export ``BotInstance`` / ``_BotInstance``. 真正的实现在 ``dingtalk_bot/`` 包下
(``_base.py`` 骨架 + 9 个 Capability Mixin). 新代码直接
``from adapters.messaging import BotInstance`` 即可, 不要再走 file 路径.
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
