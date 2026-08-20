# 参照场景库 (Reference Scenario Library)

> 阶段 0 交付物。从 9 个参照项目中提取的测试场景维度、手法和模式。

## 1. pydantic-core — PyO3 双层测试 + 快照

### 场景维度
- **Rust↔Python 1:1 映射**: 每个 Rust 验证器文件 (`src/validators/int.rs`) 对应一个 Python 测试文件 (`tests/validators/test_int.py`)，不存在 Rust 侧独立 `#[cfg(test)]`
- **错误传播**: `ValError` → `ValidationError` 转换链逐层测试 (`tests/test_errors.py`)
- **序列化 roundtrip**: `py_and_json` fixture 参数化，同时测 `validate_python` 和 `validate_json`
- **GIL 安全**: `test_garbage_collection.py` 10000 对象循环 + WeakValueDictionary + GC 断言
- **快照**: `inline-snapshot` 库，`snapshot(...)` 内联在源码中，无独立 `.snap` 文件

### 测试手法
- **`py_and_json` fixture**: 参数化每个测试跑两种输入模式
- **`dirty_equals`**: `IsStr`, `IsBytes`, `AnyThing` 等灵活断言
- **Pickle roundtrip**: `__reduce__` 可序列化验证
- **`Err` dataclass**: 预期错误断言结构

### 对本项目的手法定标
- corecore 的每个 `#[pyfunction]` 必须有对应的 Python 测试文件
- FFI 错误传播必须逐类型测试（`PyValueError` 的每种触发条件）
- 快照需限定作用域到最小输出，内联评审

## 2. tokio — 确定性时钟 + loom 并发

### 场景维度
- **`start_paused = true`**: 冻结时间，所有 `sleep`/`interval`/`timeout` 不自动推进
- **`time::advance(dur)`**: 手动推进时钟，精确到毫秒
- **`assert_pending!`/`assert_ready!`/`assert_elapsed!`**: 三态断言
- **stress test**: 10000次随机 sleep，相同 seed 产出 bit-identical 结果
- **loom**: `loom::model()` 枚举所有线程交错，验证并发不变量

### 测试手法
- `#[tokio::test(start_paused = true)]` + `task::spawn()` + `assert_pending!(poll)`
- `tokio_test` 的 `assert_elapsed!` 宏精确到 Duration
- `loom::model::Builder` 控制 `max_permutations` 和 `max_preemptions`
- 队列缩小: `cfg(loom)` 下将 work-stealing queue 从 256 缩到很小

### 对本项目的手法定标
- 熔断窗口到期、令牌桶补充、退避等待必须用暂停时钟 + 手动推进
- IdempotencyStore 并发竞态优先考虑 loom 穷举交错
- 禁止 `tokio::time::sleep(Duration)` 真实等待

## 3. regex — 数据驱动 fixture

### 场景维度
- **25+ TOML fixture 文件**: `include_bytes!` + `concat!` 编译期嵌入
- **每行一个测试**: `[[test]]` 段含 name/regex/haystack/matches/anchored/unicode
- **穷举**: `empty.toml` 100+ 空模式变体；`unicode.toml` 逐类 Unicode 字符
- **回归**: `tests/regression.rs` 每条关联 GitHub issue URL

### 测试手法
- `TestRunner::new().expand(&["is_match", "find", "captures"], ...)` 自动展开子测试
- `blacklist_iter()` 跳过已知失败
- `compiler()` 闭包处理 unsupported 配置返回 `CompiledRegex::skip()`

### 对本项目的手法定标
- HandlerMatcher 的匹配语义应用 fixture 文件穷举
- 空模式/重叠模式/Unicode/锚定/大小写边界需逐类测试

## 4. serde — roundtrip 断言

### 场景维度
- **6 步 roundtrip**: from_str → from_slice → from_str→Value→T → from_value → Value→Value
- **前缀截断**: 每个非数字值的每个前缀都断言 EOF error
- **数据驱动表**: `test_encode_ok(&[(T, &str)])` 元组表
- **边界**: i64/f64/NaN/Inf/负零/u64::MAX/嵌套空结构

### 测试手法
- `test_parse_ok<T>(Vec<(&str, T)>)` 泛型 6 步验证
- `test_parse_err<T>(&[(&str, &str)])` 字符串+字节双路错误
- `pretty_str!` 宏编译期生成 pretty-print 期望值

### 对本项目的手法定标
- TraceWriter 序列化需 roundtrip 验证 (encode → decode → 逐字段断言)
- 每个序列化边的每个错误变体需逐条测试

## 5. Go: node_exporter + etcd + K8s probe + go-retryablehttp + httptest

### 场景维度
- **httptest**: 可编程 fake 服务器 (超时/慢响应/5xx/畸形 body/重定向)
- **真子进程**: `exec.Command("sleep", "5")` + `SIGTERM → 宽限 → SIGKILL`
- **table-driven probe**: 30+ case 覆盖 200/5xx/301/302/超时/拒连
- **时钟注入**: `timeNow` 变量注入，逐点验证退避曲线 1→2→4→8→cap
- **ctx 取消**: `context.WithTimeout` + `ExpectFunc` 谓词

### 测试手法
- K8s: `httptest.NewServer` + `http.HandlerFunc` 注入状态码/延迟
- etcd: `expect.NewExpect()` 真实子进程，`ExpectFunc` 谓词匹配输出
- go-retryablehttp: `var timeNow = time.Now` 注入，`atomic.Int64` 控制 handler 行为
- 退避: `client.HTTPClient.CheckRetry` 注入自定义重试判定

### 对本项目的手法定标
- probe.go 错误分类必须 httptest 逐类测试
- backoff.go 退避曲线必须时钟注入逐点验证
- process 必须真子进程测试（sleep/cat 假进程）
- runloop 必须同时测 probe 接口（mock）和 进程管理（真实）

## 6. FastAPI + SQLAlchemy + orjson

### 场景维度
- **TestClient**: 同步 ASGI 集成，`dependency_overrides` 替换依赖
- **事务回滚**: 每个测试独立事务，teardown 回滚 (SQLAlchemy `TestBase`)
- **层级**: 纯函数单测 / 真实 DB 集成 / 方言合规套件 / E2E (外部)
- **数据驱动**: orjson 27 个 roundtrip fixture 文件 + 压缩 JSON 数据集
- **FFI 黑盒**: orjson 直接调用真实扩展，不 mock

### 测试手法
- FastAPI: `TestClient(app)` + `app.dependency_overrides[Dep] = override`
- SQLAlchemy: `connection` fixture 事务 rollback 隔离
- orjson: `read_fixture_str()` + `STR_CACHE` 缓存，`byte_exact` vs `semantic` 两种 roundtrip
- orjson: `TestFaker` 随机数据压力测试 (25000 次 roundtrip)

### 对本项目的手法定标
- Python 主应用 test 应使用事务回滚或截断隔离
- 配置加载需测试每种非法输入的错误结构
- FFI 边界绝不 mock，必须真实调用
- 数据驱动对比测试 (fixture 文件 + 逐条断言)

## 汇总：本项目测试强度基准

| 被测模块 | 参照强度 | 本项目现状 | 缺口 |
|---------|---------|-----------|------|
| Rust CircuitBreaker | tokio pause + 状态转移逐条 | **0 测试** | 全部缺 |
| Rust RateLimiter | tokio pause + 窗口边界 | **0 测试** | 全部缺 |
| Rust TokenBucket | tokio pause + 数学验证 | **0 测试** | 全部缺 |
| Rust IdempotencyStore | loom 并发 + generation fencing | **0 测试** | 全部缺 |
| Rust HandlerMatcher | regex 数据驱动 fixture | **0 测试** | 全部缺 |
| Rust TtlCache | 容量驱逐+TTL过期 | **0 测试** | 全部缺 |
| Rust TraceWriter | serde roundtrip | **0 测试** | 全部缺 |
| Go probe | K8s pkg/probe table-driven | **0 测试** | 全部缺 |
| Go backoff | go-retryablehttp 时钟注入 | **0 测试** | 全部缺 |
| Go process | etcd 真子进程 | **0 测试** | 全部缺 |
| Go runloop | 混合 mock+真子进程 | **0 测试** | 全部缺 |
| Go config | 逐字段校验 | **0 测试** | 全部缺 |
| Python FFI | pydantic-core/orjson 1:1 映射 | **456 测试** | 需审计 |