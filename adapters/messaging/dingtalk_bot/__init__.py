# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""dingtalk_bot/ - 钉钉 Bot Capability Mixin 包.

B.4 重构: 钉钉 Bot 从 2280 行单文件拆为包,
骨架在 _base.py, 9 个 Capability Mixin 在独立文件中,
BotInstance 通过多继承组合.

目录结构:
    _base.py              # _BotInstance 骨架 (__init__ + 共享字段 + 内部工具)
    _text.py              # _TextCapabilityMixin (send_text/image/file)
    _ding.py              # _DingCapabilityMixin (send_ding/recall_ding/send_ding_message/query_ding_read_status)
    _query.py             # _QueryCapabilityMixin (query_read_status)
    _recall.py            # _RecallCapabilityMixin + _BatchCapabilityMixin (recall_message/query_private_chat/batch_*)
    _card.py              # _CardCapabilityMixin (send_card/update_card/close_card)
    _card_advanced.py     # _CardAdvancedCapabilityMixin (streaming_update_card/register_card_callback/create_and_deliver_card/list/get_card_template)
    _download.py          # _DownloadCapabilityMixin (download_file)
    _ai_plugin.py         # _AICapabilityMixin + _PluginCapabilityMixin (execute_ai_skill/set/query/clear_robot_plugin)
    _emotion.py           # _EmotionCapabilityMixin (reply_emotion/recall_emotion)
    _group.py             # _GroupCapabilityMixin (add_robot_to_group/get_bot_list_in_group/query_bot_instance_in_group/manage_single_chat_status)
    _mixins.py            # _AllCapabilities 合并所有 Mixin
    __init__.py           # BotInstance 导出
"""

from __future__ import annotations

from adapters.messaging.dingtalk_bot._base import _BotInstance
from adapters.messaging.dingtalk_bot._mixins import _AllCapabilities


class BotInstance(_BotInstance, _AllCapabilities):
    """对外导出类. 继承 _BotInstance (骨架) + 9 个 Capability Mixin.

    旧路径 ``from adapters.messaging.dingtalk_bot import BotInstance`` 兼容.
    """
    pass


__all__ = ["BotInstance", "_BotInstance", "_AllCapabilities"]
