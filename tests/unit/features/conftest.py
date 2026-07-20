# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""配置业务单元测试的模块搜索路径.

将 features 加入 sys.path,使业务模块导入解析到顶层 features 包.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # tests/unit/features -> tests -> root
sys.path.insert(0, str(ROOT))
