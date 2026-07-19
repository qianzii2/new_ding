"""tests/unit/features/conftest - 把 features 加到 sys.path,使 ``from features.x import y`` 解析到顶层 features 包。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # tests/unit/features -> tests -> root
sys.path.insert(0, str(ROOT))
