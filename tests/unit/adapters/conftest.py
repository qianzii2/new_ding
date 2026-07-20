# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""tests/unit/adapters/conftest - 同上,绝对路径解析。."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
