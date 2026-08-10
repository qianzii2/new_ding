# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_mixins.py - 9 个 Capability Mixin 合并清单.

B.4 重构: BotInstance 多继承时导入此文件.
"""

from __future__ import annotations

from adapters.messaging.dingtalk_bot._ai_plugin import _AICapabilityMixin, _PluginCapabilityMixin
from adapters.messaging.dingtalk_bot._card import _CardCapabilityMixin
from adapters.messaging.dingtalk_bot._card_advanced import _CardAdvancedCapabilityMixin
from adapters.messaging.dingtalk_bot._ding import _DingCapabilityMixin
from adapters.messaging.dingtalk_bot._download import _DownloadCapabilityMixin
from adapters.messaging.dingtalk_bot._emotion import _EmotionCapabilityMixin
from adapters.messaging.dingtalk_bot._group import _GroupCapabilityMixin
from adapters.messaging.dingtalk_bot._query import _QueryCapabilityMixin
from adapters.messaging.dingtalk_bot._recall import _BatchCapabilityMixin, _RecallCapabilityMixin
from adapters.messaging.dingtalk_bot._text import _TextCapabilityMixin


class _AllCapabilities(
    _TextCapabilityMixin,
    _DingCapabilityMixin,
    _QueryCapabilityMixin,
    _RecallCapabilityMixin,
    _BatchCapabilityMixin,
    _CardCapabilityMixin,
    _CardAdvancedCapabilityMixin,
    _DownloadCapabilityMixin,
    _AICapabilityMixin,
    _PluginCapabilityMixin,
    _GroupCapabilityMixin,
    _EmotionCapabilityMixin,
):
    """所有 Capability 的合并 Mixin (BotInstance 多继承时用)."""
    pass


__all__ = [
    "_AICapabilityMixin",
    "_AllCapabilities",
    "_BatchCapabilityMixin",
    "_CardAdvancedCapabilityMixin",
    "_CardCapabilityMixin",
    "_DingCapabilityMixin",
    "_DownloadCapabilityMixin",
    "_EmotionCapabilityMixin",
    "_GroupCapabilityMixin",
    "_PluginCapabilityMixin",
    "_QueryCapabilityMixin",
    "_RecallCapabilityMixin",
    "_TextCapabilityMixin",
]
