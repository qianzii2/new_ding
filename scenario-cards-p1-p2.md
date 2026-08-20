# 场景卡集 — P1 补充 & P2

> 阶段3产出物。补全 P1 剩余 12 张 + P2 8 张场景卡。

---

## SC-026: Phi Accrual 死亡判定边界

**来源**：GAP-026, execution-plan P1-07

**正向证据**：
- `corepkg/runtime/health_monitor.py:197-237` — `calculate_phi()` 使用 `elapsed / (mean * ln(10))` 公式
- `corepkg/runtime/health_monitor.py:239-248` — `is_dead()` 判断 `phi > threshold`

**排除证据**：这不是"φ 计算正确性"场景（那是 SC-026b），这是"恰好超过阈值 vs 差一点"边界场景。

**Given**：`PhiAccrualMonitor(threshold=8.0)`，手动注入心跳历史使 `mean=5.0s`

**When**：`elapsed = 5.0 * 8.0 * ln(10) ≈ 92.1s`（恰好 φ=8.0），`elapsed = 90.0s`（差一点，φ≈7.8）

**Then**：`elapsed=92.1s` → `calculate_phi() ≈ 8.0` → `is_dead() = True`；`elapsed=90.0s` → `calculate_phi() ≈ 7.8` → `is_dead() = False`

**暗路径**：[x] 恰好超过阈值 → dead / [x] 差一点 → alive / [ ] 无历史数据 → φ=0

**时间依赖**：使用 `monotonic_secs()` 单调时钟。注入 `record_heartbeat` 的历史数据 + 固定 `time.time()` 控制 elapsed。

---

## SC-027: 健康检查 PeerDied 事件发布

**来源**：GAP-027, execution-plan P1-08

**正向证据**：
- `corepkg/runtime/health_monitor.py:868-907` — `_handle_peer_dead()` 发布 PeerDied 事件
- `corepkg/runtime/events.py:109-119` — `PeerDied` 事件结构

**Given**：`HealthMonitor` 实例，配置 1 个对端，`phi_threshold=1.0`（低阈值确保快速触发），`EventBus` 已订阅 `PeerDied`

**When**：`_check_peer` 检测到 φ > threshold → `_handle_peer_dead` 被调用

**Then**：`PeerDied` 事件被发布到 `EventBus`；事件含 `peer_name`/`peer_host`/`restart_command`/`phi` 字段

**暗路径**：[x] PeerDied 事件发布 / [ ] 重启命令执行 / [ ] 同一 peer 在处理中不重复触发

**时间依赖**：无（使用低阈值 + 固定心跳历史模拟立即死亡）。

---

## SC-028: 爬虫 RateLimiter 与 Retry

**来源**：GAP-028

**正向证据**：
- `adapters/crawlers/base/rate_limiter.py` — `RateLimiter` 实现
- `adapters/crawlers/base/crawler.py` — `BaseCrawler` 使用 RateLimiter

**Given**：爬虫实例，RateLimiter 配置 `max_per_minute=2`

**When**：连续调用 `fetch()` 3 次

**Then**：前 2 次正常执行，第 3 次触发限流，等待后重试

**暗路径**：[x] 限流退避 / [ ] 目标站点超时 → 重试 / [ ] 目标站点返回 5xx → 重试

**时间依赖**：使用 `time.sleep()` 或 `asyncio.sleep()`。测试中通过 mock RateLimiter 或使用极短窗口避免真实等待。

---

## SC-029: 爬虫目标站点病态响应

**来源**：GAP-029

**正向证据**：
- `adapters/crawlers/base/crawler.py` — 爬虫响应处理逻辑
- `adapters/crawlers/base/errors.py` — `CrawlerError`/`NetworkError` 异常类

**Given**：mock 目标站点

**When**：目标站点返回畸形 HTML（`<html><body>unclosed`）、超时、返回 500、返回空响应

**Then**：爬虫优雅降级（不崩溃），抛出对应异常类型，异常含上下文信息

**暗路径**：[x] 畸形 body / [x] 超时 / [x] 5xx / [ ] 重定向循环 / [ ] 编码错误

**时间依赖**：使用 mock 响应，无真实网络。

---

## SC-030: WebSocket 重连 FSM 完整状态转移

**来源**：GAP-030

**正向证据**：
- `corepkg/runtime/reconnect.py:33-38` — `ReconnectState` 枚举
- `corepkg/runtime/reconnect.py:68-114` — `run()` 主循环

**Given**：`ReconnectFSM(base_delay=0.1, max_delay=1.0, jitter=0)`

**When**：`connect_fn` 前 2 次失败，第 3 次成功；`on_connected` 抛出异常

**Then**：状态序列：CONNECTING→BACKOFF→CONNECTING→BACKOFF→CONNECTING→CONNECTED→BACKOFF→CONNECTING

**暗路径**：[x] 完整状态转移序列 / [ ] stop() 后状态为 STOPPED / [ ] 退避延迟递增

**时间依赖**：`anyio.sleep()`。使用 `jitter=0` + `base_delay=0.1` 缩短等待，或 mock `anyio.sleep`。

---

## SC-031: Handler 依赖注入缺失报错

**来源**：GAP-031

**正向证据**：
- `corepkg/runtime/handler.py:123-136` — `HandlerDependencyError` 异常类
- `corepkg/runtime/handler.py:444-471` — `call_handler()` 检查依赖

**Given**：`HandlerSpec` 声明 `deps=("missing_dep",)`，`deps` 字典不含 `missing_dep`

**When**：`await call_handler(fn, env=env, send=sender, deps={}, declared_deps=("missing_dep",))`

**Then**：抛出 `HandlerDependencyError`；`error.declared = ["missing_dep"]`；`error.available = []`

**暗路径**：[x] 依赖缺失报错 / [ ] 依赖存在正常注入

**时间依赖**：无。

---

## SC-032: Handler 签名校验错误

**来源**：GAP-032

**正向证据**：
- `corepkg/runtime/handler.py:81-121` — `HandlerSignatureError` 异常类，含 `code` 和 `context`
- `corepkg/runtime/handler.py:377-418` — `validate_signature()` 校验签名

**Given**：一个函数 `def bad_handler(x, y)` — 缺少 `env`/`send` 参数

**When**：`@handler(rules=[...])(bad_handler)` 或 `validate_signature(fn, sig, deps=())`

**Then**：抛出 `HandlerSignatureError`；`error.code == "missing_env_send"` 或 `"first_param_env"` 或 `"second_param_send"`

**暗路径**：[x] 缺少 env/send 参数 / [ ] 缺少 kw-only deps 参数 / [ ] deps 声明与签名不一致

**时间依赖**：无。

---

## SC-036: Plugin 信任模型（trusted/not-trusted）

**来源**：GAP-036

**正向证据**：
- `corepkg/crosscutting/plugin.py:87-153` — `install_plugin()` 信任模型

**Given**：`PluginManifest(name="test", trusted=False, entry="test_mod:register")`

**When**：`install_plugin(app, manifest)`

**Then**：`entry` 指向的 `register(app)` **不**被执行（仅 import handler_modules）

**暗路径**：[x] not-trusted → entry 不执行 / [ ] trusted → entry 执行 / [ ] trusted 但无 entry → 仅记录日志

**时间依赖**：无。

---

## SC-037: TopicRouter 未知 topic 返回空列表

**来源**：GAP-037

**正向证据**：
- `corepkg/crosscutting/pillars/topic_router.py:31-52` — `resolve()` 对未知 topic 返回 `None`

**Given**：`TopicRouterPillar` 实例，`SemanticTopic(kind="intent", version=1, action="unknown.action")`

**When**：`router.resolve(unknown_topic)`

**Then**：返回 `None`（让 HandlerGroup 退回 Rule 全匹配）

**暗路径**：[x] 未知 topic → None / [ ] None topic → None / [ ] 已知 topic 有订阅 → 返回订阅列表 / [ ] 已知 topic 无订阅 → None

**时间依赖**：无。

---

## SC-038: RegexClassifier 阈值边界

**来源**：GAP-038

**正向证据**：
- `corepkg/crosscutting/router.py:46-90` — `RegexClassifier.classify()` 返回 `(topic, confidence)`

**Given**：`RegexClassifier(threshold=0.7, keywords={"order.query": ("订单",)})`

**When**：`classify(env)` 输入包含"订单" → confidence=1.0；输入不包含 → confidence=0.0

**Then**：命中 → 返回 `(SemanticTopic(..., action="order.query"), 1.0)`；未命中 → 返回 `(None, 0.0)`

**暗路径**：[x] 命中 → confidence=1.0 / [x] 未命中 → confidence=0.0 / [ ] threshold=1.0 时命中也要 confidence≥1.0

**时间依赖**：无。

---

## SC-039: 配置文件不存在报错

**来源**：GAP-039

**正向证据**：
- `app/config_loader.py:346-355` — `load_yaml_text()` 检查文件存在性
- `main.py:47-49` — `FileNotFoundError` 处理

**Given**：不存在的文件路径 `"nonexistent_config.yaml"`

**When**：`load_yaml_text("nonexistent_config.yaml")` 或 `load_app_from_yaml("nonexistent_config.yaml")`

**Then**：抛出 `FileNotFoundError`；错误消息包含文件路径

**暗路径**：[x] 文件不存在 → FileNotFoundError / [ ] .example 文件存在时额外提示

**时间依赖**：无。

---

## SC-040: 环境变量缺失报错含字段路径

**来源**：GAP-040

**正向证据**：
- `app/config_loader.py:304-333` — `_expand_env()` 缺失时抛 `ValueError`

**Given**：YAML 文本含 `peers[0].app_key: ${MISSING_ENV_XYZ}`，环境变量 `MISSING_ENV_XYZ` 未设置

**When**：`_expand_env(raw)` 被调用

**Then**：抛出 `ValueError`；错误消息包含 `peers.0.app_key` 路径和 `MISSING_ENV_XYZ` 变量名

**暗路径**：[x] 根级字段缺失 → 含字段路径 / [ ] 嵌套字段缺失 → 含完整路径 / [ ] 列表元素缺失 → 含索引

**时间依赖**：无。

---

## P2 场景卡

---

## SC-050: 爬虫 PagePool 并发限制

**来源**：GAP-050

**正向证据**：`adapters/crawlers/base/page_pool.py`

**Given**：`PagePool(max_pages=3)`

**When**：4 个协程并发 `pool.acquire()`

**Then**：恰好 3 个成功获取，第 4 个阻塞等待

**暗路径**：[x] 并发限制 / [ ] 归还后复用 / [ ] 超时等待

**时间依赖**：使用 `asyncio.wait_for` 控制超时。

---

## SC-051: 数据库连接池健康检查

**来源**：GAP-051

**正向证据**：`adapters/database/mysql_impl.py:377-395` / `postgresql_impl.py:290-307`

**Given**：`MySqlClient` 或 `PostgreSqlClient` 实例

**When**：`await client.ping()` 和 `await client.is_healthy()`

**Then**：`ping()` 返回 `True`（连接正常）或 `False`（连接失败）；`is_healthy()` 返回 `True`（池可用）或 `False`（池不可用）

**暗路径**：[x] 连接正常 / [ ] 连接失败（mock 数据库不可达）

**时间依赖**：无（mock 数据库连接）。

---

## SC-052: DuckDB SagaStore 并发写入

**来源**：GAP-052

**正向证据**：`adapters/workflows/duckdb_store.py`

**Given**：`DuckDbSagaStore` 实例，2 个协程

**When**：2 个协程并发 `store.put(saga_id, name, steps)` 同一 `saga_id`

**Then**：不抛异常（DuckDB 序列化写），最终状态为最后一个写入的值

**暗路径**：[x] 并发写入不崩溃 / [ ] 不同 saga_id 并发写入互不干扰

**时间依赖**：无。

---

## SC-053: Scheduler 每日重置

**来源**：GAP-053

**正向证据**：`adapters/scheduler/tick.py:181-184` — 每日重置 `_fired_today`

**Given**：`TickSource` 实例，`_fired_today` 中有条目，`_last_reset_date` 为昨天

**When**：`_fire_due_tasks()` 在今天被调用

**Then**：`_fired_today` 被清空，`_last_reset_date` 更新为今天

**暗路径**：[x] 日期变更 → 重置 / [ ] 同一天 → 不重置

**时间依赖**：使用 `datetime.now(tz=UTC)`。通过 `freezegun` 或 mock `datetime` 控制日期。

---

## SC-055: 日志分类路由

**来源**：GAP-055

**正向证据**：`corepkg/runtime/logging.py:112-156` — `_CATEGORY_ROUTES` 和 `_infer_category()`

**Given**：logger 名称为 `"corepkg.orchestration.saga"` / `"corepkg.runtime.sender"` / `"corepkg.runtime.matching"` / `"features.order.handlers"`

**When**：`_infer_category(name)` 被调用

**Then**：返回 `"saga"` / `"sender"` / `"handler"` / `"handler"`；未匹配前缀返回 `"main"`

**暗路径**：[x] 精确前缀匹配 / [ ] 最长前缀优先 / [ ] 未匹配回退 main

**时间依赖**：无。

---

## SC-056: 日志级别环境变量覆盖

**来源**：GAP-056

**正向证据**：`corepkg/runtime/logging.py:59-106` — `_read_env_levels()` 和 `_init_module_overrides()`

**Given**：环境变量 `APP_LOG_LEVEL=WARNING`，`APP_LOG_LEVEL_COREPKG_RUNTIME=DEBUG`

**When**：`get_logger("corepkg.runtime.sender")` 被调用

**Then**：`logger.level` 为 `DEBUG`（模块级覆盖优先于全局）

**暗路径**：[x] 全局覆盖 / [x] 模块级覆盖（最长前缀优先） / [ ] 运行时 `set_level()` 覆盖

**时间依赖**：无。

---

## SC-057: TraceStore 错误必留

**来源**：GAP-057

**正向证据**：`corepkg/crosscutting/trace_store.py:182-198` — `_should_persist()` 中 `always_keep_errors` 逻辑

**Given**：`TraceStore(sample_rate=0.0, always_keep_errors=True)`

**When**：`begin` → `record(kind="error", error="test")` → `end`

**Then**：虽然有错误，trace 仍被落盘（`_should_persist` 返回 True）

**暗路径**：[x] 错误 trace 必留 / [ ] 无错误 + 采样丢弃 → 不落盘

**时间依赖**：涉及 `time.time()`。通过 `conftest.py` fixture 固定。