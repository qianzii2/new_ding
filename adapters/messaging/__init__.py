# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Messaging — 钉钉消息收发适配器.

实现:
    - dingtalk_bot/   : BotInstance — 钉钉 Robot SDK 适配器
    - dingtalk_token.py  : DingtalkToken — 钉钉 AccessToken 管理
    - dingtalk_stream.py : DingtalkStreamSource — 钉钉 Stream 消息源
"""

from adapters.messaging.dingtalk_bot import BotInstance
from adapters.messaging.dingtalk_stream import DingtalkStreamSource
from adapters.messaging.dingtalk_token import DingtalkToken

__all__ = [
    "BotInstance",
    "DingtalkStreamSource",
    "DingtalkToken",
]