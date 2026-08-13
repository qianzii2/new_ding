# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
# tests/benchmark

"""性能基线 — 关注"hot path"的微基准.

覆盖对象:
- Envelope / Intent / SemanticTopic 的 msgspec encode + decode
- apply_intents 的并发 fan-out 开销 (统一 anyio task group)
- HandlerGroup.collect_intents 的 dispatch 延迟
- App.dispatch 端到端(可选)

不是断言式(pass / fail),而是产出 ``--benchmark-min`` 报告:
- PR 门禁里默认不跑(只 marker 启用)
- nightly job 里跑,产出 JSON / 报表
- CI 失败阈值:相对上次基线恶化 ≥ 10% 报警

运行示例:
    pytest tests/benchmark -m benchmark --benchmark-min=10
    pytest tests/benchmark -m benchmark --benchmark-compare=主仓 / benchmarks /

依赖: ``pytest-benchmark``(见 ``requirements-dev.txt``)
"""
