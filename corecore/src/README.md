# Corecore 源码

本目录包含 `corecore` 扩展模块的 Rust 源码。

## 目录结构

```
src/
├── lib.rs              # PyO3 模块入口
├── rule_engine.rs      # 规则匹配引擎（LRU + AC 自动机）
├── idempotency.rs      # 线程安全的幂等存储
├── rate_limiter.rs     # 滑动窗口限流器
├── token_bucket.rs     # 令牌桶限流器
├── circuit_breaker.rs  # 异步熔断器
├── envelope.rs         # 消息信封处理（serde_json）
├── flatbuffers_serde.rs # FlatBuffers 可选序列化
└── utils/
    ├── mod.rs          # 工具模块统一导出
    ├── lru.rs         # LRU 缓存实现
    └── time.rs        # 时间工具（单调时钟）
```

## 模块概览

### rule_engine.rs

高性能规则匹配引擎，结合 Aho-Corasick 自动机进行多模式匹配。

**关键特性：**
- Aho-Corasick 自动机：O(N) 复杂度的多模式匹配
- 预编译正则模式
- LRU 缓存匹配结果
- 批量匹配 API（`match_batch`）
- 支持关键词、正则、类型、source、msg_kind 等匹配方式

**性能优化：**
- 规则索引在循环外克隆，避免每次迭代访问 `self`
- 使用 `Vec::with_capacity` 预分配输出向量
- 使用 `Vec::resize` 替代手动循环重置

**公开 API：**
```rust
pub struct PyRuleEngine;
pub struct PyMatchResult {
    pub matched: bool,
    pub pattern: String,
    pub groups: Vec<String>,
    pub group_dict: HashMap<String, String>,
}

impl PyRuleEngine {
    pub fn new(cache_capacity: usize) -> Self;
    pub fn add_keyword_rule(&mut self, keywords: Vec<String>, case_sensitive: bool);
    pub fn add_regex_rule(&mut self, pattern: &str) -> PyResult<()>;
    pub fn add_type_rule(&mut self, pattern: &str);
    pub fn add_source_rule(&mut self, kind: Option<String>, names: Option<Vec<String>>);
    pub fn add_msg_kind_rule(&mut self, kinds: Vec<String>);
    pub fn clear(&mut self);
    pub fn rule_count(&self) -> usize;
    pub fn match_text(&self, text: &str) -> Vec<PyMatchResult>;
    pub fn match_type(&self, type_str: &str) -> Vec<PyMatchResult>;
    pub fn match_source(&self, kind: Option<&str>, name: Option<&str>) -> Vec<PyMatchResult>;
    pub fn match_msg_kind(&self, msg_kind: &str) -> Vec<PyMatchResult>;
    pub fn match_batch(&self, texts: Vec<String>, types: Vec<String>, ...) -> Vec<Vec<bool>>;
    pub fn text_matches_any(&self, text: &str) -> bool;
    pub fn type_matches_any(&self, type_str: &str) -> bool;
    pub fn clear_cache(&self);
    pub fn cache_stats(&self) -> HashMap<String, usize>;
    pub fn rule_version(&self) -> u64;
}
```

**安全特性：**
- ReDoS 防护：拒绝超长正则（>500 字符）
- 嵌套量词检测：拒绝 `(a+)+` 等危险模式

### idempotency.rs

基于 `parking_lot` 与 `DashMap` 的线程安全幂等存储。

**关键特性：**
- 原子的 claim / complete / release 操作
- Generation fence（fencing token）防止误操作
- 基于单调时钟的 TTL 过期
- 惰性清理（每 N 次操作触发一次）
- 批量操作以获得更高性能

**公开 API：**
```rust
pub struct PyIdempotencyStore;
pub struct PyClaimResult {
    pub claimed: bool,
    pub already_exists: bool,
    pub was_completed: bool,
    pub generation: u64,  // fencing token，用于 complete/release
}

impl PyIdempotencyStore {
    pub fn new(max_size: usize, ttl_seconds: u64) -> PyResult<Self>;
    pub fn claim(&self, key: &str) -> PyClaimResult;
    pub fn complete(&self, key: &str, generation: u64) -> bool;
    pub fn release(&self, key: &str, generation: u64);
    pub fn claim_batch(&self, keys: Vec<String>) -> Vec<(String, bool, u64)>;
    pub fn complete_batch(&self, keys: Vec<(String, u64)>) -> usize;
    pub fn release_batch(&self, keys: Vec<(String, u64)>) -> usize;
    pub fn is_seen(&self, key: &str) -> bool;
    pub fn is_seen_batch(&self, keys: Vec<String>) -> HashMap<String, bool>;
    pub fn is_completed(&self, key: &str) -> bool;
    pub fn is_processing(&self, key: &str) -> bool;
    pub fn stats(&self) -> HashMap<String, usize>;
    pub fn clear(&self);
    pub fn force_cleanup(&self);
}
```

**安全特性：**
- Generation fence：complete/release 必须传入 claim 时获得的 generation
- 防止误删：旧 worker 无法删除新 worker 的 claim

### rate_limiter.rs

查找复杂度为 O(1) 的滑动窗口限流器。

**关键特性：**
- 滑动窗口算法
- 各个 source 独立计数
- 批量检查 API
- 窗口大小与最大请求数均可配置
- 最大追踪 source 数限制（65536），防止资源耗尽

**公开 API：**
```rust
pub struct PySlidingWindowRateLimiter;
pub struct PyRateLimitResult {
    pub allowed: bool,
    pub reason: Option<String>,
    pub remaining: usize,
    pub reset_at: Option<f64>,
}

impl PySlidingWindowRateLimiter {
    pub fn new(max_per_window: usize, window_seconds: f64) -> PyResult<Self>;
    pub fn check(&self, kind: &str, name: &str) -> PyRateLimitResult;
    pub fn check_batch(&self, requests: Vec<(String, String)>) -> Vec<PyRateLimitResult>;
    pub fn get_usage(&self, kind: &str, name: &str) -> usize;
    pub fn reset_all(&self);
}
```

### circuit_breaker.rs

基于 tokio 进行状态管理的异步熔断器。

**关键特性：**
- CLOSED → OPEN → HALF_OPEN 状态转换
- 失败/成功阈值可配置
- half_open_limit 控制并发探针数
- 提供注册表以管理多个熔断器
- 使用单调时钟计算恢复超时

**公开 API：**
```rust
pub struct PyCircuitBreaker;
pub struct PyCircuitBreakerRegistry;
pub struct PyCircuitState {
    pub state: String,
    pub failure_count: u32,
    pub success_count: u32,
    pub last_failure_elapsed: Option<f64>,
}
pub struct PyCircuitOpenError {
    pub breaker_name: String,
    pub message: String,
}

impl PyCircuitBreaker {
    pub fn new(
        name: &str,
        failure_threshold: Option<u32>,
        success_threshold: Option<u32>,
        recovery_timeout_secs: Option<f64>,
        half_open_limit: Option<u32>,  // 并发探针上限
    ) -> Self;
    pub async fn can_proceed(&self) -> PyResult<(bool, String)>;
    pub async fn record_success(&self);
    pub async fn record_failure(&self);
    pub async fn get_state(&self) -> PyResult<PyCircuitState>;
    pub async fn reset(&self);
}

impl PyCircuitBreakerRegistry {
    pub fn new(...) -> Self;
    pub fn get_or_create(&self, name: &str) -> PyCircuitBreaker;
    pub fn remove(&self, name: &str) -> bool;
    pub fn len(&self) -> usize;
    pub fn names(&self) -> Vec<String>;
}
```

**安全特性：**
- 名称长度限制（256 字符），防止哈希碰撞攻击
- half_open_limit 限制并发探针数

### envelope.rs

使用 serde_json 的信封处理模块。

**关键特性：**
- 与 Python 字典相互转换
- JSON 序列化/反序列化
- UUID v4 生成信封 ID

**公开 API：**
```rust
pub struct PyEnvelope {
    pub id: String,
    pub type_: String,
    pub source_kind: Option<String>,
    pub source_name: Option<String>,
    pub msg_kind: String,
    pub text: String,
    pub content: HashMap<String, String>,
    pub raw: HashMap<String, String>,
    pub source_msg_id: Option<String>,
    pub conversation_id: Option<String>,
    pub sender_id: Option<String>,
    pub sender_name: Option<String>,
    pub reply_to_kind: Option<String>,
    pub reply_to_name: Option<String>,
    pub trace_id: String,
    pub upstream_trace_id: Option<String>,
    pub hop_count: u32,
    pub received_at: f64,
    pub topic: Option<String>,
}

impl PyEnvelope {
    pub fn new(...) -> Self;
    pub fn to_json(&self) -> PyResult<String>;
    pub fn from_json(json: &str) -> PyResult<Self>;
    pub fn to_dict(&self, py: Python<'_>) -> PyResult<PyObject>;
    pub fn from_dict(dict: &Bound<'_, PyDict>) -> PyResult<Self>;
    pub fn source_key(&self) -> Option<String>;
    pub fn match_key(&self) -> String;
}
```

**安全特性：**
- 使用真正的 UUID v4（而非纳秒时间戳拼接）
- JSON 序列化失败会返回错误，而非静默返回空字符串

### utils/

核心库的通用工具模块。

**lru.rs：** LRU 缓存实现，基于 `lru` crate
**time.rs：** 时间相关工具，使用单调时钟 `std::time::Instant`

## 依赖

关键依赖（来自 Cargo.toml）：

| Crate | 版本 | 用途 |
|-------|------|------|
| pyo3 | 0.22 | Python 绑定 |
| pyo3-async-runtimes | 0.22 | async fn 支持 |
| tokio | 1 | 异步运行时 |
| parking_lot | 0.12 | 同步原语（无锁读） |
| dashmap | 5 | 并发 HashMap |
| lru | 0.12 | LRU 缓存 |
| ahash | 0.8 | 高速哈希（抗哈希碰撞攻击） |
| regex | 1 | 正则匹配 |
| serde | 1 | 序列化 |
| serde_json | 1 | JSON 序列化 |
| flatbuffers | 25.12.19 | 可选高性能二进制序列化 |
| aho-corasick | 1 | AC 自动机多模式匹配 |
| uuid | 1 | UUID v4 生成 |

## PyO3 约定

所有 PyO3 类遵循以下约定：

1. **命名**：类名以 `Py` 为前缀（如 `PyRuleEngine`），便于在 Rust 中区分；对外暴露给 Python 时使用更友好的名称
2. **模块**：所有类带有 `module = "corecore"` 属性
3. **错误处理**：使用 `PyErr` 抛出与 Python 兼容的错误
4. **异步定义**：同步函数使用 `#[pyfunction]`，类方法使用 `#[pymethods]`

## 性能优化原则

1. **批量优先**：提供批量 API 减少 FFI 调用次数
2. **预分配**：使用 `Vec::with_capacity` 和 `Vec::resize` 避免动态扩容
3. **缓存友好**：规则索引在循环外克隆，减少内存访问
4. **释放 GIL**：批量操作使用 `py.allow_threads()` 释放 GIL

## Release Profile 优化

`Cargo.toml` 中的 release profile 配置：

```toml
[profile.release]
opt-level = 3      # 最大优化
lto = "fat"        # 链接时优化
codegen-units = 1  # 单一代码生成单元
panic = "unwind"   # 保持 unwind 以便 PyO3 处理异常
strip = true       # 剥离符号
overflow-checks = false  # 禁用溢出检查以提升性能
```
