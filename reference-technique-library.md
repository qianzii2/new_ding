# 参照手段库 (Reference Technique Library)

> 阶段 0 交付物。从 15+ 个参照项目/工具中提取的十种检查手段的纪律要素、红绿判据、反模式与边界。

## 手段 1：契约测试 (Contract Testing)

### 参照项目
- **pydantic-core**：Rust PyO3 验证器 ↔ Python 测试文件 1:1 映射
- **Pact**：consumer-driven JSON 契约 CI 验证

### 纪律要素
- **FFI 缝隙双侧钉住**：Rust 侧 `#[test]` 单测 ≠ Python 侧暴露测试，必须两侧都有。Rust 侧验证逻辑正确性，Python 侧验证 `#[pymethod]` 返回值类型、异常传播、边界值
- **1:1 映射**：每个 `#[pymethod]` 至少对应一条 Python 测试（pydantic-core 模式：`src/validators/int.rs` → `tests/validators/test_int.py`）
- **错误传播链**：`ValError` → `ValidationError` 转换链逐层测试，钉住字段路径（loc）和错误类型（type）
- **参数化**：`py_and_json` fixture 同时测 `validate_python` 和 `validate_json` 两种输入模式
- **Golden 字段级**：契约 golden 钉到字段级，禁止整对象大快照（快照手段专则除外）

### 红绿判据
- **绿**：每个 `#[pymethod]` 有 ≥1 条 Python 侧测试；每个 FFI 异常类型有 ≥1 条触发路径测试；序列化 roundtrip 逐字段断言
- **红**：任一 `#[pymethod]` 无 Python 侧测试；异常传播路径未覆盖；roundtrip 只做整对象对比

### 反模式
- Rust 侧单测全绿就当 Python 暴露正确
- 只测 happy path 不测构造校验与边界值
- 用 `isinstance(result, bool)` 代替 `assert result is True`
- 错误断言只检查 `pytest.raises(ValueError)` 不检查 message 子串

### 与其它手段的边界
- 契约测试 ≠ 快照测试：契约钉字段级精确值，快照钉整体输出形态（见手段 6）
- 契约测试 ≠ 属性测试：契约验证具体输入→输出，属性验证不变量（见手段 2）
- 契约测试 ≠ 集成测试：契约测试 FFI 边界，集成测试事件管道端到端（见手段 10）

---

## 手段 2：属性测试 (Property-Based Testing)

### 参照项目
- **tokio**：loom 穷举线程交错 + 同 seed bit-identical
- **Huginn**：Hypothesis `@given` + RuleBasedStateMachine 随机事件序列验证终态一致

### 纪律要素
- **不变量陈述先于生成器**：先写出不变量（"所有 claim 成功的 key 最终状态为 COMPLETED"），再写生成器
- **seed 固定与复现**：每条属性测试记录 seed，CI 失败时可通过 seed 复现
- **shrinking 收敛**：Hypothesis 自动缩小到最小反例，shrinking 结果固化为 `@example` 回归
- **生成器策略**：用 `st.from_type` 或自定义 `st.builds` 覆盖所有合法输入空间
- **状态机**：`RuleBasedStateMachine` 用于有状态系统（如 CircuitBreaker 状态转移）

### 红绿判据
- **绿**：不变量对生成的所有输入成立；seed 可复现；shrinking 结果固化为回归 example
- **红**：恒真不变量（对任何实现都成立，如 `len(x) >= 0`）；不变量无成立依据；seed 不记录

### 反模式
- 恒真不变量：`assert result is not None` 对任何非 None 返回都成立
- 只喂 happy corpus：生成器只产生"正常"输入，不覆盖边界
- 不记录 seed：CI 失败后无法复现，只能靠猜
- 不固化 shrinking 结果：回归 example 缺失，下次可能不再触发

### 与其它手段的边界
- 属性测试 ≠ 模糊测试：属性验证不变量，fuzz 找 crash/panic（见手段 5）
- 属性测试 ≠ 契约测试：属性验证"对所有输入"，契约钉"具体输入→输出"
- 属性测试不必替代所有单测：属性覆盖"行为规则"，单测覆盖"具体场景"

---

## 手段 3：确定性仿真 (Deterministic Simulation)

### 参照项目
- **tokio**：`start_paused` + `time::advance` 冻结推进时钟；`assert_pending!`/`assert_ready!`/`assert_elapsed!` 三态断言
- **etcd**：真子进程 + `ExpectFunc` 谓词匹配验证 SIGTERM→宽限→SIGKILL

### 纪律要素
- **时钟冻结与手动推进**：`tokio::time::pause()` 或 `start_paused = true` 冻结时间，`time::advance(dur)` 手动推进
- **三态断言**：`assert_pending!(poll)` / `assert_ready!(poll)` / `assert_elapsed!(dur)` 精确到 Duration
- **真子进程**：`exec.Command("sleep", "30")` 真子进程，不 mock 进程管理器
- **平台差异**：Linux 和 Windows 的进程语义分叉各自有测（信号序列、宽限、强杀）
- **stress test**：10000 次随机 sleep，同 seed 产出 bit-identical 结果

### 红绿判据
- **绿**：所有时间依赖点可注入/冻结时钟；无真实 `sleep` 等待；平台差异各自有测
- **红**：任何测试依赖真实时钟（`time.sleep` / `asyncio.sleep` 用于同步）；平台差异无测

### 反模式
- `asyncio.sleep(0.01)` 等待窗口到期——不可靠，取决于 CI 机器负载
- `recovery_timeout=0` hack 替代真实时间窗口
- `ttl_s=0` hack 替代真实 TTL 过期
- 只测 Linux 不测 Windows（或反之）

### 与其它手段的边界
- 仿真 ≠ 属性测试：仿真用虚拟时钟验证时序行为，属性验证逻辑不变量
- 仿真 ≠ 集成测试：仿真冻结时间确定性重放，集成测试真实环境端到端
- 仿真是对时间依赖测试的**唯一正确手段**——任何含时间窗口的测试必须走仿真

---

## 手段 4：突变测试 (Mutation Testing)

### 参照项目
- **mutmut**（Python，已配置）：源码变异跑测试，存活变异体=覆盖不足
- **cargo-mutants**（Rust）：类型感知变异，替换 `&&` 为 `||`、`>` 为 `>=` 等

### 纪律要素
- **范围声明**：明确列出被变异的目标模块，禁止只盖"舒适区"目录
- **存活体逐个处置**：每个存活变异体必须补测试或书面等价豁免（带理由）
- **阈值是门禁不是装饰**：存活率 > 阈值时 CI 阻塞，禁止调阈值了事
- **类型感知**：Rust 侧用 cargo-mutants 而非文本替换，避免生成无效变异体

### 红绿判据
- **绿**：声明范围内存活率 ≤ 阈值；所有存活体有处置记录（补测试 or 豁免）
- **红**：存活率 > 阈值且无处置；范围只盖舒适区；阈值形同虚设

### 反模式
- 只变异 `contracts/` 等纯数据层，不碰 `matching.py`/`sender.py` 等逻辑密集层
- 存活体不处置，调阈值了事
- 用 `--skip` 排除难杀变异体
- 变异测试只跑一次就丢弃结果

### 与其它手段的边界
- 突变测试是测试强度的**机器验证器**——它验证的是"测试有多好"，不是"被测系统有多好"
- 突变 ≠ 审计：突变自动发现测试弱点，审计人工评价测试质量（见阶段 2B）
- 突变覆盖的是"测试是否能在实现被改坏时红"，不是"测试是否覆盖了需求"

---

## 手段 5：模糊测试 (Fuzz Testing)

### 参照项目
- **serde**：每个反序列化边的每个错误变体逐条测试；前缀截断断言 EOF error
- **pydantic**：`hypothesis.from_type` 生成任意 Python 对象，要么 `ValidationError` 要么成功

### 纪律要素
- **oracle 封闭性**：要么成功解析，要么明确错误，**绝不 panic/挂起/段错误**
- **corpus 固化入库**：发现 crash 的输入固化为 corpus 文件，纳入 CI 增量累积
- **CI 时间预算**：每次 CI 运行固定时长（如 30s），不无限增长
- **覆盖解析入口**：所有接受外部数据的反序列化点（JSON、YAML、regex、二进制）都必须有 fuzz 目标

### 红绿判据
- **绿**：所有解析入口有 fuzz 目标；累计零 panic；corpus 入库且增量累积
- **红**：任一解析入口无 fuzz 目标；发现 panic 未处置；corpus 不入库

### 反模式
- 只喂 happy corpus（有效 JSON/正常 regex）
- corpus 不固化，每次从头开始
- 发现 crash 只修不固化回归用例
- fuzz 只跑一次就丢弃

### 与其它手段的边界
- fuzz ≠ 属性测试：fuzz 找 crash/panic，属性验证不变量
- fuzz ≠ 安全扫描：fuzz 找健壮性缺陷，安全扫描找已知漏洞模式（见手段 9）
- fuzz 是解析入口的**最低安全网**——任何解析代码必须至少不 panic

---

## 手段 6：快照测试 (Snapshot Testing)

### 参照项目
- **pydantic-core**：`inline-snapshot` 库，内联在源码中，随代码 review
- **insta**：Rust 侧 `assert_debug_snapshot!` / `assert_json_snapshot!`，文件快照

### 纪律要素
- **专用库**：必须使用 inline-snapshot（Python）/ insta（Rust），禁止手写 `assert json == expected`
- **内联优先**：内联快照可随源码 review，优于文件快照
- **锚点字段**：快照前至少钉 1–3 个锚点字段做精确断言（防整块漂移）
- **更新审批**：快照更新必须走 review 审批，禁止全量 `--update` 刷绿
- **漂移即契约变更**：快照变化意味着输出格式变化，需要人审

### 红绿判据
- **绿**：快照目标类型全覆盖；每次更新有审批记录；锚点字段断言在位
- **红**：无专用库手写对比；全量 `--update` 刷绿；快照当弱断言替代品

### 反模式
- 把快照当"偷懒的弱断言"：整对象 `to_builtins` 后快照代替逐字段断言
- 全量刷新快照：`--update` 当绿灯，不看 diff
- 快照无锚点：整个输出变了也绿
- 快照不入库：`.snap` 文件在 `.gitignore` 中

### 与其它手段的边界
- 快照 ≠ 精确断言：快照钉**完整输出形态**，精确断言钉**关键字段值**（见 4.3 第 3 条）
- 快照适用场景：序列化格式（34 Intent to_builtins）、DispatchTrace JSON、OpenAPI schema
- 快照不适用场景：业务逻辑返回值、状态机状态、计算结果——这些必须精确断言

---

## 手段 7：架构与依赖检查 (Architecture & Dependency)

### 参照项目
- **import-linter**（Python，已配置）：layers 合约强制依赖流向
- **cargo-deny**（Rust）：依赖树四查（许可/重复/漏洞/来源）

### 纪律要素
- **合约违反必须红**：任何违反 layers 合约的导入必须阻塞 CI
- **依赖四查**：许可兼容性、重复依赖、已知漏洞、来源可信度
- **规则集映射真实注入面**：规则必须对应测绘出的实际依赖流向与注入面
- **豁免带理由+期限**：每条豁免必须写明原因和到期时间

### 红绿判据
- **绿**：所有合约全绿；依赖四查全绿；豁免有据有期限
- **红**：合约违反；CVE 未处置；豁免无期限

### 反模式
- 合约违反只报告不阻塞
- 豁免无理由无期限
- 规则集照搬模板，不映射本项目实际依赖
- 依赖检查当"一次性"跑，不纳入 CI

### 与其它手段的边界
- 架构检查 ≠ 测试：架构检查验证**结构约束**，测试验证**行为正确性**
- 架构检查 ≠ 安全扫描：架构检查依赖流向，安全扫描注入漏洞（见手段 9）
- 架构检查不能替代代码 review——它只能发现"不该引用的引用了"

---

## 手段 8：性能回归 (Performance Regression)

### 参照项目
- **regex**：release 基准套件对比上一版，退化 >3% 阻塞发布
- **pytest-benchmark**（Python，已配置）：`--benchmark-compare` 历史对比

### 纪律要素
- **预热与统计口径**：至少 5 轮预热 + 50 轮计时；报告中位数和标准差
- **基线对比机制**：每次跑基准与 `baseline.json` 对比，退化 > 阈值阻塞
- **回归阈值**：默认 3%（regex 的先例强度），可调但必须有记录
- **噪声隔离**：对波动大的项标注 `noise_sensitive`，不计入自动阻塞
- **与正确性测试分轨**：基准独立 CI 阶段，不延长正确性测试的反馈时间

### 红绿判据
- **绿**：所有基准项对比基线退化 ≤ 阈值；基线文件版本受控
- **红**：任一基准项退化 > 阈值且无书面豁免；基线文件缺失

### 反模式
- 无预热直接计时的"冷启动"基准
- 无基线对比的"一次性"基准
- 基准从未被真实调用的路径（自欺基准）
- 阈值设为 50% 形同虚设

### 与其它手段的边界
- 性能 ≠ 正确性：性能基准测**快慢**，正确性测试测**对错**
- 性能基准可以容忍真实时间（因为这就是被测对象），但必须在专用 CI 阶段
- 性能回归阻塞的是**发布**，不是**PR merge**

---

## 手段 9：安全与供应链 (Security & Supply Chain)

### 参照项目
- **semgrep**：规则库 + 自定义规则查注入/密钥/不安全反序列化
- **cargo-audit**：Cargo.lock CVE 扫描
- **pip-audit**（Python，已配置）：requirements CVE 扫描
- **detect-secrets**（已配置）：密钥泄露检测

### 纪律要素
- **规则集映射真实注入面**：规则必须对应测绘出的 SQL 拼接、token 硬编码、反序列化点
- **违反必须红且阻塞**：任何 CVE 或注入规则命中必须阻塞 CI
- **豁免带理由+期限**：每条豁免必须写明原因和到期时间
- **govulncheck**：Go 侧用 `govulncheck` 扫描 watchdog 依赖

### 红绿判据
- **绿**：所有扫描全绿；CVE 清空或有豁免；自定义规则覆盖真实注入面
- **红**：CVE 未处置；扫描只报告不阻塞；规则集不覆盖本项目

### 反模式
- 扫描只跑一次就丢弃
- 豁免无理由无期限
- 把扫描绿当行为正确性证据
- 规则集照搬默认，不写自定义规则

### 与其它手段的边界
- 安全扫描 ≠ 测试：安全扫描找**已知模式**，测试验证**行为正确性**
- 安全扫描 ≠ fuzz：安全扫描查 CVE/注入，fuzz 找 crash/panic（见手段 5）
- 安全扫描是**最低安全网**——不能替代安全测试，但必须存在

---

## 手段 10：文档与 API 契约 (Documentation & API Contract)

### 参照项目
- **FastAPI**：`TestClient` + `dependency_overrides` 做 HTTP/WS 集成测试；OpenAPI 自动契约
- **pydoclint**（已配置）：docstring 一致性检查

### 纪律要素
- **TestClient 测端点行为**：不仅测"端点存在"，测"正确的请求返回 200，错误的请求返回 4xx"
- **OpenAPI 即契约**：schema 变更必须经过 review，自动生成不能绕过审批
- **dependency_overrides**：集成测试中最小替换（替换真实 DB 为测试 DB，替换真实 token 服务为 stub）
- **docstring 一致性**：`@handler` 参数与 docstring Args 段对齐

### 红绿判据
- **绿**：所有 HTTP/WS 端点有 TestClient 集成测试；OpenAPI schema 有 golden 快照；docstring 全绿
- **红**：端点无测试；OpenAPI 无 golden；docstring 检查不通过

### 反模式
- TestClient 只测 200 不测错误路径
- OpenAPI 变更不 review 直接提交
- pydoclint 检查关了或阈值设很高
- 用 `TestClient` 替代真正的端到端测试（它仍是 ASGI 内存测试，不经过网络）

### 与其它手段的边界
- 文档测试 ≠ 集成测试：TestClient 是 ASGI 内存测试，不是真正网络端到端
- 文档测试 ≠ 契约测试：OpenAPI 契约是接口形态，契约测试是 FFI 边界
- pydoclint 是**静态检查**工具，不能替代文档 review

---

## 汇总：手段与目标面的映射矩阵

| 手段 | 适用目标面 | 关键工具 | 门禁方式 |
|------|-----------|---------|---------|
| 1. 契约 | FFI 面、序列化面、事件字段 | pytest + golden | 1:1 映射对账 |
| 2. 属性 | 状态机、并发点、token 数学 | Hypothesis / loom | 不变量 + seed 复现 |
| 3. 仿真 | 时间依赖点、进程管理、退避 | tokio pause / 虚拟时钟 | 零真实等待 |
| 4. 突变 | 逻辑密集模块 | mutmut / cargo-mutants | 存活率 ≤ 阈值 |
| 5. 模糊 | 解析入口面 | cargo-fuzz / hypothesis | 累计零 panic |
| 6. 快照 | 序列化面、OpenAPI、DispatchTrace | inline-snapshot / insta | 更新审批 |
| 7. 架构 | 依赖流向、模块边界 | import-linter / cargo-deny | 违反即红 |
| 8. 性能 | 匹配热路径、fan-out 吞吐 | pytest-benchmark / criterion | 退化 > 3% 阻塞 |
| 9. 安全 | SQL 注入、token 泄露、CVE | semgrep / cargo-audit / pip-audit | CVE 阻塞 |
| 10. 文档 | HTTP/WS 端点、docstring | TestClient / pydoclint | 端点全覆盖 |

---

## 手段间边界速查

| 易混淆对 | 区分 |
|---------|------|
| 契约 vs 快照 | 契约钉字段精确值，快照钉整体形态 |
| 属性 vs fuzz | 属性验证不变量，fuzz 找 crash |
| 仿真 vs 属性 | 仿真验证时序，属性验证逻辑 |
| 突变 vs 审计 | 突变机器验证测试强度，审计人工评价测试质量 |
| fuzz vs 安全扫描 | fuzz 找健壮性，安全扫描找已知漏洞 |
| 架构 vs 安全 | 架构检查依赖流向，安全扫描注入漏洞 |
| 性能 vs 正确性 | 性能测快慢（可容忍真实时间），正确性测对错 |
| TestClient vs 集成测试 | TestClient 是 ASGI 内存测试，非真正网络端到端 |