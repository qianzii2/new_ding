# 配置审计台账 (Config Audit)

> 阶段 2B 交付物。逐项审计每一份已有质量配置文件。

## 审计范围

| 文件 | 类型 | 用途 |
|------|------|------|
| `tools/quality/check.ps1` | CI 门禁脚本 | 统一质量检查入口 |
| `tools/quality/ruff.toml` | 静态分析 | Ruff lint + format 配置 |
| `tools/quality/importlinter.ini` | 架构检查 | 依赖流向合约 |
| `tools/quality/.coveragerc` | 覆盖率 | coverage.py 配置 |
| `tools/quality/pyrefly.toml` | 类型检查 | Pyrefly strict 配置 |
| `tools/quality/mutation_gate.ps1` | 突变测试 | mutmut 变异测试入口 |
| `tools/quality/mutmut_pytest.ini` | 突变测试 | 变异测试 pytest 配置 |
| `tools/quality/codespell-ignore.txt` | 拼写检查 | codespell 忽略词 |
| `tools/testing/test.ps1` | 测试入口 | Pytest 测试运行 |
| `tools/testing/coverage.ps1` | 覆盖率入口 | 覆盖率测试运行 |
| `pytest.ini` | 测试配置 | pytest 全局配置 |
| `pyproject.toml` | 项目配置 | mutmut/deptry/pyright 配置 |

---

## 1. check.ps1 — 统一质量门禁

| 属性 | 值 |
|------|-----|
| 覆盖范围 | Ruff lint + format、Pyrefly strict、Deptry、Import Linter、pytest-cov (70%)、pydoclint、codespell、detect-secrets、pip-audit、mutmut（可选） |
| 门禁强度 | **强**：所有检查失败均阻塞（收集到 failures 列表，最后统一 exit 1） |
| 红绿判据 | 每项检查非零退出码即红 |
| 阈值 | 覆盖率 70%（fail_under），突变测试无阈值（仅运行） |
| CI 执行 | ✅ 会阻塞 |
| 假覆盖检查 | 突变测试被 `-SkipHeavy` 或 `-SkipMutation` 跳过；Go watchdog 检查仅当 `go` 命令存在时运行 |

**判定**：扩范围

| 缺陷 | 补测方案 |
|------|---------|
| 突变测试无存活率阈值 | 添加 `--mutation-threshold` 参数，存活率 > 30% 阻塞 |
| Go watchdog 检查可选 | 改为必选（Go 是项目依赖） |
| 缺少 Rust 侧检查 | 添加 `cargo test`、`cargo clippy`、`cargo fmt` |
| 缺少 Rust 侧突变 | 添加 `cargo-mutants` |
| 缺少 fuzz 检查 | 添加 `cargo-fuzz` 目标 |
| 缺少 semgrep 自定义规则 | 添加安全扫描步骤 |
| 缺少 cargo-audit | 添加 Rust 依赖 CVE 审计 |
| 缺少 govulncheck | 添加 Go 依赖漏洞扫描 |

---

## 2. ruff.toml — 静态分析

| 属性 | 值 |
|------|-----|
| 覆盖范围 | E/W/F/UP/I/ICN/B/C4/SIM/RET/ISC/PIE/RUF（12 组规则） |
| 门禁强度 | **强**：check.ps1 中 lint 与 format 均阻塞 |
| 红绿判据 | 任何 lint 诊断或 format 差异即红 |
| 与参照差距 | 规则集合理，但缺少安全相关规则（S 组 flake8-bandit） |

**判定**：扩范围

| 缺陷 | 补测方案 |
|------|---------|
| 未启用 S 组（flake8-bandit） | 启用 S 组，加固安全静态检查 |
| 未启用 PL 组（pylint） | 可选 |
| 未启用 TRY 组（tryceratops） | 启用 TRY，检查异常处理 |

---

## 3. importlinter.ini — 架构检查

| 属性 | 值 |
|------|-----|
| 覆盖范围 | 5 层：app → adapters/features → corecore/corepkg |
| 合约数 | 1（application-layers） |
| 门禁强度 | **强**：check.ps1 中阻塞 |
| 红绿判据 | 任何违反 layers 合约的 import 即红 |

**判定**：扩范围

| 缺陷 | 补测方案 |
|------|---------|
| 仅 1 条合约 | 添加 independence 合约（features 之间不可互引用） |
| 未覆盖 forbidden 合约 | 添加 corepkg 不依赖 adapters 的 forbidden 合约 |
| 缺少 Rust 侧架构检查 | 添加 cargo-deny 检查 corecore 依赖 |

---

## 4. .coveragerc — 覆盖率

| 属性 | 值 |
|------|-----|
| 覆盖范围 | corepkg/adapters/app/features/main（5 个源码包） |
| 门禁强度 | **强**：fail_under=70.0，check.ps1 中阻塞 |
| 红绿判据 | 总覆盖率 < 70% 即红 |
| 分支覆盖 | ✅ 开启 |

**判定**：保留

覆盖面合理，阈值合理。建议：添加 `monitoring/` 到 source 列表。

---

## 5. pyrefly.toml — 类型检查

| 属性 | 值 |
|------|-----|
| 覆盖范围 | corepkg/adapters/app/features/main.py/monitoring |
| 门禁强度 | **强**：check.ps1 中阻塞 |
| 预设 | strict |
| 豁免 | bad-override、missing-attribute、missing-import 等 6 项关闭 |

**判定**：保留

豁免合理（bad-override 关闭因 dingtalk_stream SDK 回调签名不匹配）。

---

## 6. mutation_gate.ps1 — 突变测试

| 属性 | 值 |
|------|-----|
| 覆盖范围 | `corepkg/contracts/*`（pyproject.toml 中 `only_mutate`） |
| 门禁强度 | **弱**：无存活率阈值，仅运行 |
| 红绿判据 | 无明确阈值 |
| 与参照差距 | 无存活率阈值、无存活体处置流程 |

**判定**：重配置

| 缺陷 | 补测方案 |
|------|---------|
| 范围仅 contracts/ | 扩展至 corepkg/runtime/matching.py、sender.py、_orchestration.py |
| 无存活率阈值 | 添加 `--threshold` 参数，默认 30% |
| 无存活体处置 | 添加存活体报告输出，CI 中阻塞未处置项 |
| 无 Rust 侧突变 | 添加 cargo-mutants 覆盖 circuit_breaker 等分支密集模块 |

---

## 7. pytest.ini — 测试配置

| 属性 | 值 |
|------|-----|
| 覆盖范围 | tests/ 全部 |
| 标记 | contract/concurrency/integration/benchmark |
| asyncio_mode | auto |
| benchmark 存储 | file://.cache/benchmarks |

**判定**：扩范围

| 缺陷 | 补测方案 |
|------|---------|
| benchmark 无 --benchmark-compare | 添加 baseline 对比机制 |
| 缺少 Hypothesis 配置 | 添加 `hypothesis_profile` 配置 |
| 缺少 Rust 测试标记 | 添加 `rust` 标记 |

---

## 8. pyproject.toml — 项目配置

| 属性 | 值 |
|------|-----|
| mutmut source_paths | `["corepkg/"]` |
| mutmut only_mutate | `["corepkg/contracts/*"]` |
| deptry ignore | DEP003, DEP001 |

**判定**：扩范围

| 缺陷 | 补测方案 |
|------|---------|
| mutmut 范围过窄 | 扩展 only_mutate 至 runtime 模块 |
| deptry 关闭 DEP001 | 依赖迁入 pyproject.toml 后恢复 |

---

## 审计汇总

| 文件 | 判定 | 行动 |
|------|------|------|
| check.ps1 | 扩范围 | 添加 Rust/Go/fuzz 检查，突变阈值 |
| ruff.toml | 扩范围 | 启用 S 组 |
| importlinter.ini | 扩范围 | 添加 independence/forbidden 合约 |
| .coveragerc | 保留 | 添加 monitoring/ |
| pyrefly.toml | 保留 | - |
| mutation_gate.ps1 | 重配置 | 扩范围 + 加阈值 |
| pytest.ini | 扩范围 | 添加 benchmark 对比 + Hypothesis |
| pyproject.toml | 扩范围 | 扩展 mutmut 范围 |
| codespell-ignore.txt | 保留 | - |
| test.ps1 | 保留 | - |
| coverage.ps1 | 保留 | - |
| mutmut_pytest.ini | 保留 | - |