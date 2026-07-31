# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""corepkg.storage - Envelope 存储适配层.

提供 Envelope 序列化与 Storage 协议的集成.
"""

from __future__ import annotations

from corepkg.storage.envelope_storage import EnvelopeStorageAdapter

__all__ = ["EnvelopeStorageAdapter"]
