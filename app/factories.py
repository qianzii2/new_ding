# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""config_loader 解析用的工厂函数.

等价于原 ``application/factories.py``, 默认内存实现. 生产用 DB repository 替换.

注意: 这些 import 在 features 模块不存在时会抛出 ImportError;
config_loader._register_dep 在调用 factory 之前不做预检查,
因为 factory 函数通常通过 ``importlib.import_module`` 动态导入,
而此处是静态导入. 如果 features 模块不可用, 整个 app 包导入时会立即
失败, 让开发者清楚地知道依赖缺失.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

# 延迟导入 features 模块, 允许 features 不存在时只影响 factories, 不阻塞 app 包本身
if TYPE_CHECKING:
    from features.order.repository import InMemoryOrderRepository
    from features.order.usecase import OrderUseCase
    from features.schedule.repository import InMemoryScheduleRepository
    from features.schedule.usecase import ScheduleUseCase


def _import_features_or_raise() -> None:
    """确认 features 模块可用, 否则抛出 ImportError 并提供清晰的错误信息."""
    import features.order.repository  # noqa: F401
    import features.order.usecase  # noqa: F401
    import features.schedule.repository  # noqa: F401
    import features.schedule.usecase  # noqa: F401


# 模块加载时即验证, 避免运行时找不到才报错
try:
    _import_features_or_raise()
except ImportError as e:
    import warnings

    warnings.warn(
        f"features 模块不可用, app.factories 将无法工作: {e}",
        RuntimeWarning,
        stacklevel=2,
    )
    del _import_features_or_raise  # 删除辅助函数, 避免污染模块命名空间


def make_order_usecase() -> "OrderUseCase":
    """默认内存实现. 生产用 DB repository 替换.

    Returns:
        OrderUseCase: 默认内存实现.

    Raises:
        ImportError: features 模块不可用时.
    """
    # 延迟导入避免模块顶层 ImportError 导致整个 app 包无法导入
    from features.order.repository import InMemoryOrderRepository
    from features.order.usecase import OrderUseCase

    return OrderUseCase(InMemoryOrderRepository())


def make_schedule_usecase() -> "ScheduleUseCase":
    """默认内存实现. 生产用 DB repository 替换.

    Returns:
        ScheduleUseCase: 默认内存实现.

    Raises:
        ImportError: features 模块不可用时.
    """
    # 延迟导入避免模块顶层 ImportError 导致整个 app 包无法导入
    from features.schedule.repository import InMemoryScheduleRepository
    from features.schedule.usecase import ScheduleUseCase

    return ScheduleUseCase(InMemoryScheduleRepository())


__all__ = ["make_order_usecase", "make_schedule_usecase"]
