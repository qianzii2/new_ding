"""schedule feature 的 handler 模块集合。"""
from features.schedule.handlers import oncall as oncall_mod
from features.schedule.handlers import swap as swap_mod
from features.schedule.handlers import urgent as urgent_mod

__all__ = ["urgent_mod", "oncall_mod", "swap_mod"]