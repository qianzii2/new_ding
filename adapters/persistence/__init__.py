# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Adapters persistence — 进程级仓储 + 缓存 + 文件存储。.

生产替换为 SQLAlchemy / Redis / S3 即可。

本层只 import 平台协议(platform.runtime.ports) + feature 模型。
不 import 任何 feature 业务实现。
"""

from adapters.persistence.crawlers import HttpCrawler, PlaywrightCrawler
from adapters.persistence.storage import JsonFileStorage, MemoryCache

__all__ = [
    "HttpCrawler",
    "JsonFileStorage",
    "MemoryCache",
    "PlaywrightCrawler",
]
