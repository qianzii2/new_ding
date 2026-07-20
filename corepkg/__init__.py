# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""corepkg -- 框架基础层.

Platform 层: 平台抽象 / 引擎骨架 / 横切关注点 / Saga 编排.

**设计原则**: 不动代码. 所有改动只进 `features/` / `app/`; `corepkg/` 锁定,
任何改动必须经架构委员会 review.

子包:
- ``corepkg.contracts``    数据契约(envelope / rule / intent / semantic / commands)
- ``corepkg.runtime``      引擎骨架(handler / matching / sender / event / peer / ...)
- ``corepkg.crosscutting`` 横切关注点(trace / pillar / router / plugin / 默认 pillar 实现)
- ``corepkg.orchestration`` Saga / Process Manager / Workflow
"""
