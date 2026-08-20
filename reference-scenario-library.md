# 参照场景库 (Reference Scenario Library)

> 阶段0产出物。汇总10个参照项目测试套件的场景维度、不变式、暗路径与测试手法。
> 每个维度服务于补缺（照此强度新建）和打磨（照此强度重写）。

---

## 0. 被测项目基线

| 指标 | 数值 |
|------|------|
| Python 测试函数 | 271 |
| Rust `#[test]` 函数 | 36 |
| Go `func Test` 函数 | 17 |
| **总计** | **324** |

---

## 1. Apache Camel — 集成测试框架

### 1.1 内联 Mock
- **场景**：路由末尾 `.to("mock:result")`，`template.sendBody()` 驱动，`mock.expectedBodiesReceived()` + `assertIsSatisfied()`
- **不变量**：`direct:` 同步调用；mock 端点存储所有 Exchange 直到显式 reset
- **暗路径**：0 条消息时 `expectedMessageCount(0)` 立即通过需配合 `sleepForEmptyTest`；`seda:` 异步需要 `resultWaitTime`
- **手法**：继承 `CamelTestSupport`，重写 `createRouteBuilder()`，`getMockEndpoint().expectedBodiesReceived()`

### 1.2 AdviceWith 边界替换
- **场景**：`isUseAdviceWith()=true` → `replaceFromWith("direct:")` + `mockEndpoints("http:*")` → 手动 `context.start()`
- **不变量**：只改变输入/输出端点，业务逻辑完全保留；不 mock 被测系统自身
- **暗路径**：忘记 `context.start()` → 超时；`mockEndpoints` 匹配多个 HTTP 端点需精确区分
- **手法**：**这是 "mock 边界、不 mock 被测系统"的正统实现手法**

### 1.3 AdviceWith 编织
- **场景**：`weaveById("nodeId").replace().to("mock:...")` 替换节点；`weaveByType` 按 EIP 类型；`weaveByToUri` 按 URI
- **暗路径**：`weaveByType` 多匹配需 `selectIndex`；`weaveById` 依赖显式 `.id()`；`maxDeep` 默认深度不够
- **手法**：`selectIndex(1)` 缩小范围；`replace()` 后用 `multicast().to("mock:a").to("mock:b")`

### 1.4 精确断言
- **场景**：`expectedBodiesReceived` 严格顺序；`message(0).body()` 精确断言单条；`message(0).header("key")` 断言头
- **暗路径**：`expectedBodiesReceived` 不限制消息数需配合 `expectedMessageCount`；`failFast=true` 只报告第一个失败
- **手法**：先声明 `expectedMessageCount(2)` 再 `message(0).body().isEqualTo("Hello")` + `message(1).header("status").isEqualTo("OK")`

### 1.5 到达时间断言
- **场景**：`mock.message(0).arrives().noLaterThan(2).seconds().beforeNext()`
- **不变量**：基于 `Exchange.RECEIVED_TIMESTAMP` 属性
- **暗路径**：系统时钟偏差；并发乱序导致 `afterPrevious()` 失败
- **手法**：`noLaterThan(n).seconds()` 定义上界；`between(lo, hi)` 定义区间

### 1.6 NotifyBuilder 非侵入式
- **场景**：`new NotifyBuilder(context).whenDone(5).create()` → `notify.matches(timeout)` 阻塞等待
- **不变量**：不修改路由定义，监听 Exchange 完成事件
- **暗路径**：不能做精确消息体断言；`whenDone(1)` 匹配"至少1条"可能乱序
- **手法**：`whenDoneByIndex(0)` 精确匹配第1条；配合 `MockEndpoint` 做虚拟期望

### 1.7 异常路径
- **场景**：`onException` 路由到 `mock:error` → 发送无效消息 → `mock:error` 收到且 `mock:result` 为空
- **暗路径**：`handled(true)` 吞掉异常；`redeliveryDelay` 应为 0；`useOriginalMessage()` 导致重试用原始消息
- **手法**：`mock.whenAnyExchangeReceived(exchange -> throw)` 模拟下游失败

### 1.8 Spring 集成
- **场景**：`@CamelSpringBootTest` + `@UseAdviceWith` → `@Autowired CamelContext` 手动启动 → `@EndpointInject` mock 端点
- **暗路径**：`@CamelSpringTest` 不支持 `@Autowired`；`@MockEndpoints` 和 `AdviceWith` 不能同时使用

---

## 2. Temporal/Cadence — 工作流测试

### 2.1 虚拟时钟/时间跳跃
- **场景**：`Workflow.sleep(Duration.ofDays(30))` 在测试中瞬间完成
- **不变量**：`TestWorkflowEnvironment` 内部持有 in-memory Server + 虚拟时钟；Activity 执行期间时间不跳跃
- **暗路径**：误用 `Thread.sleep()` 而非 `Workflow.sleep()` 导致时间无法跳跃；手动跳跃与 Timer 产生竞态
- **手法**：**三层跳跃**：Auto Skip（同步执行自动快进）/ Manual Skip（`testEnv.sleep()` 手动推进）/ No Skip（`setUseTimeskipping(false)` 真实时钟）

### 2.2 Workflow 补偿（Saga）
- **场景**：正向全部成功 → 补偿不调用；第 N 步失败 → 逆序补偿 N-1 步；补偿自身失败 → 幂等重试
- **不变量**：补偿顺序严格逆序；Crash 在补偿中途 → 重放后从断点继续
- **暗路径**：补偿不是幂等的（重复退款）；补偿中 Crash 后顺序改变（非确定性）
- **手法**：`verify(compensateHotel, never()).cancel()` 验证正向成功时补偿不调用；`verify(compensateHotel).cancel(hotelId)` 验证补偿被调用

### 2.3 确定性重放（Replay）
- **场景**：`WorkflowReplayer.replayWorkflowExecution(historyFile, UpdatedImpl.class)` 无异常
- **不变量**：`sideEffect()` 在重放时返回原始值；`getVersion()` 返回写入时版本号
- **暗路径**：`Workflow.currentTimeMillis()` 或 `Math.random()` 导致非确定性；`getVersion` 未设默认值导致旧 history 重放失败
- **手法**：从生产导出 JSON event history → 批量重放 → `failFast=false` 全部完成

### 2.4 失败/重试/超时注入
- **场景**：Activity 超时 → `startToCloseTimeout` 到期后自动重试；Heartbeat 超时 → 标记失败重试；Workflow 整体超时 → `TIMED_OUT`
- **不变量**：重试次数用尽后 Workflow 失败；Signal 取消 Activity 通过 heartbeat 传递
- **手法**：`RetryOptions.setMaximumAttempts(N)` → 前 N-1 次失败 → 第 N 次成功/失败

### 2.5 Activity Mock 策略
- **场景**：`worker.registerActivitiesImplementations(mockActivityImpl)` 只 mock Activity，Workflow 100% 真实执行
- **不变量**：**Mock Activity，不 Mock Workflow**；Mock 外部依赖，不 Mock SDK
- **手法**：`TestActivityEnvironment` 独立测试 Activity；`OnActivity` 注册自定义 mock 函数；`verify(mockActivity, times(3)).call()` 验证重试

---

## 3. Resilience4j — 熔断/限流/重试

### 3.1 熔断器状态机
- **场景**：CLOSED→OPEN（失败率 ≥ 阈值 + 最小调用数达标）→ HALF_OPEN（等待时间到期）→ CLOSED（探测全部成功）或 OPEN（探测失败）
- **不变量**：每个转移边一个测试方法；`tryAcquirePermission()` 返回 false 时拒绝调用
- **暗路径**：半开态并发准入限制（`permittedNumberOfCalls` 用完即拒）；`FORCED_OPEN` 永久拒绝；`DISABLED` 允许所有
- **手法**：**Clock 注入**：`Clock.fixed()` + `Clock.offset()` 推进时间；**SchedulerFactory Mock**：捕获 scheduled task 手动触发

### 3.2 边界值模式
- **场景**：恰好达到阈值 vs 差一次
- **不变量**：`failureRate=50%` + `slidingWindowSize=10` + 5次失败 → OPEN；4次失败+6次成功 → CLOSED
- **手法**：每个数值阈值测试 exactly-N 和 exactly-(N-1)；`minimumNumberOfCalls` 恰好/差一次；`permittedCallsInHalfOpen` 恰好用完；`waitDuration` 恰好到期/差 1ms

### 3.3 限流器窗口边界
- **场景**：`limitRefreshPeriod` 内最多 `limitForPeriod` 个许可；超出后 `acquirePermission()` 阻塞
- **暗路径**：周期边界恰好刷新；`timeoutDuration` 超时抛出 `RequestNotPermitted`
- **手法**：缩小 `limitRefreshPeriod` 为极小值（1ns）避免真实 sleep；`awaitility` 库异步断言

### 3.4 重试退避序列
- **场景**：`maxAttempts` 恰好用完/第 N-1 次成功；指数退避序列 `[100, 200, 400, 800]`
- **不变量**：`IntervalFunction` 是 `int → long` 纯函数
- **手法**：退避序列直接调用 `f(1)==100, f(2)==200` 验证，不需 mock 时间

---

## 4. Pydantic — Schema 验证

### 4.1 字段路径精确断言
- **场景**：`exc_info.value.errors(include_url=False)` → 断言 `type`/`loc`/`input`，**不依赖 `msg` 文本**
- **不变量**：`loc` 为路径元组；`type` 为错误类型码；`input` 为原始输入值
- **暗路径**：嵌套字段 `loc` 为 `('v', 0)` 或 `('v', 'a')`；Union 类型 `loc` 包含分支名 `('v', 'str')`
- **手法**：`assert exc_info.value.errors() == [{'type': 'int_parsing', 'loc': ('a',), 'input': 'snap'}]`

### 4.2 extra="forbid"
- **场景**：`ConfigDict(extra='forbid')` 拒绝未知字段；`model_validate(..., extra='forbid')` 运行时覆盖
- **不变量**：多个额外字段各自产生独立 `extra_forbidden` 错误
- **暗路径**：Dataclass 的 forbid 错误类型是 `unexpected_keyword_argument`（不同于 Model 的 `extra_forbidden`）
- **手法**：分别测试 Model 级别、`model_validate` 运行时、JSON 字符串、TypedDict、Dataclass 五种 forbid 路径

### 4.3 边界值
- **场景**：空串/null/缺字段/类型错误/NaN/超大整数/非法 JSON
- **手法**：`@pytest.mark.parametrize('value', [...])` 枚举 10+ 种非法值；`pytest.param(value, id='...')` 命名

### 4.4 Discriminated Union
- **场景**：Tag 不匹配 → `union_tag_invalid`；Tag 缺失 → `union_tag_not_found`；Tag 匹配但字段缺失 → `missing`
- **不变量**：`ctx` 包含 `discriminator`、`expected_tags`、`tag`
- **手法**：三种 discriminator 指定方式用 `@pytest.mark.parametrize` 遍历；Callable discriminator + `Tag()` 标注

---

## 5. Kubernetes Probe — 健康检查

### 5.1 Liveness/Readiness 语义分离
- **场景**：**依赖故障 → ready=红, live=绿**（容器不杀不重启）；**进程内部故障 → live=红**（容器被重启）
- **不变量**：readiness 初始=`Failure`（新容器默认不 ready），liveness 初始=`Success`（新容器默认 live）；Pod 删除时 liveness/startup 静默
- **手法**：`gomega.Consistently` 断言 pod 持续 NotReady；`getRestartCount` 断言 restartCount==0（readiness 失败）或 ==1（liveness 失败）

### 5.2 分层 Probe 时序
- **场景**：startup 未完成时阻塞 liveness/readiness；startup 成功后激活；startup 失败触发重启
- **不变量**：`isContainerStarted()` 检查 startupManager；无 startup probe 时容器直接 Started
- **手法**：`getTestRunningStatusWithStarted(probeType != startup)` 控制 `Started` 字段

### 5.3 故障注入
- **场景**：容器内进程崩溃（文件删除模拟 exec 失败）；端口未监听；TCP socket 存活但 HTTP 返回错误；依赖服务超时
- **手法**：`echo ok >/tmp/health; sleep 10; rm -rf /tmp/health` → liveness 文件删除后探针失败；TCP probe 同一场景不重启

### 5.4 超时边界与阈值
- **场景**：`TimeoutSeconds` 边界；`FailureThreshold` 连续失败计数；`SuccessThreshold` 连续成功计数；`InitialDelaySeconds` 边界；`maxProbeRetries=3`
- **不变量**：`resultRun` 计数器跟踪连续相同结果；不同结果时重置为 1；liveness/startup 达到阈值后 `onHold=true`
- **手法**：kubelet 重启不翻转状态（`kubeletRestartGracePeriod` 保护）

---

## 6. Criterion — 基准测试纪律

### 6.1 预热与统计口径
- **场景**：Warm-up (3s) → Measurement (5s) → Analysis → Comparison
- **不变量**：默认 100 样本量；bootstrap 100,000 次重采样；置信水平 0.95
- **手法**：`SamplingMode::Auto` 自动选择 Linear/Flat；`group.sample_size(n)` + `group.measurement_time(d)` 配置

### 6.2 基线回归阈值
- **场景**：`noise_threshold=0.01`（1%）过滤噪声；`significance_level=0.05` 假设检验
- **手法**：`save_baseline("main")` 在 main 分支；`retain_baseline("main", true)` 在 PR 分支

### 6.3 自欺基准防御
- **场景**：`black_box()` 防编译器优化；`iter_batched` 将 setup 排除在计时外
- **不变量**：基准测试纯粹是性能测量工具，不做正确性断言；必须与 `#[test]` 单元测试配对
- **手法**：`b.iter_batched(|| data.clone(), |mut d| sort(&mut d), BatchSize::SmallInput)` 避免 setup 和 drop 污染计时

---

## 7. Playwright — 网络故障注入

### 7.1 精确故障注入
- **场景**：`route.abort(errorCode)` 提供 15 种精确错误码（TCP/DNS/TLS/HTTP 层）；`route.fulfill()` 注入任意 status/body/headers
- **不变量**：`requestfailed` 事件必然触发；`request.failure().errorText` 非空
- **手法**：`await page.route('**/api/data', route => route.abort('connectionrefused'))` → `await page.waitForEvent('requestfailed')`

### 7.2 确定性重试验证
- **场景**：`expect.poll()` 轮询直到条件满足；`expect.toPass()` 重试整个代码块
- **手法**：路由处理器内维护计数器："第 N 次失败，第 N+1 次成功"的确定性故障注入

### 7.3 边界 Mock
- **场景**：`route.request().resourceType()` 区分 xhr/fetch 与 document/script/image；`route.fallback()` 透传不匹配请求
- **不变量**：被测系统前端代码未被修改；只拦截 `**/api/**` 路径
- **手法**：路径 glob 精确匹配；`route.continue()` 修改请求头

---

## 8. Event Sourcing — 事件溯源

### 8.1 Append-Only 不可变
- **场景**：事件一旦写入，`streamPosition` 单调递增永不重复；按 `eventId` 再次读取得到完全相同的字节
- **不变量**：`ExpectedVersion` 乐观锁防止并发覆盖；`$all` 流中 `commitPosition` 全局单调递增
- **手法**：多线程并发 append 同一流 → 验证 `positions` 构成连续整数序列；字节级哈希比对

### 8.2 重放确定性
- **场景**：对同一事件流重放 N 次，Aggregate 状态完全一致；快照+重放与全量重放一致
- **不变量**：`fold(events) == fold(events)` 永真
- **手法**：构造已知事件序列，重放 100 次，每次重置 Aggregate 为初始状态；随机选择快照点 N，两种恢复路径对比

### 8.3 序列化往返无损
- **场景**：`deserialize(serialize(event)) == event`；版本兼容（加字段/删字段/改类型）；格式迁移
- **手法**：属性化测试（Property-based）生成随机事件实例；维护"历史样本库"（v1/v2/v3）用最新代码反序列化

### 8.4 审计日志完整性
- **场景**：全量记录（每个命令+事件都有审计记录）；不可篡改（哈希链验证）；时序因果（`causationId` DAG 无环可达）
- **手法**：执行 N 个命令后断言审计日志条目数 ≥ N；Merkle 树验证链完整性；`kill -9` 后验证审计日志包含崩溃前已确认事件

### 8.5 写一半崩溃一致性
- **场景**：原子写入（N 个事件要么全写要么全不写）；WAL 恢复；并发冲突（乐观锁一个成功一个失败）
- **手法**：写入中途 `kill -9` → 重启后验证事件数 0 或 N；`tc qdisc` 模拟网络超时 → 客户端重试幂等安全

---

## 9. 幂等 / Generation Fence

### 9.1 并发竞态 Claim
- **场景**：同一 key 并发 claim 恰好一个成功；其余返回 `already_processing=true`
- **不变量**：获胜者拿到唯一 generation；不同 key 互不干扰
- **暗路径**：TOCTOU 竞态（`get_mut` 判空 + `insert` 两步非原子 → 双 claimed=true）
- **手法**：**`entry()` API 原子操作**消除 TOCTOU；16+ 线程并发 `claim("contended")` → `assert(sum(claimed)==1)`

### 9.2 TTL 过期回收
- **场景**：TTL 过期后 processing/completed 状态 key 可被新 claim 覆盖
- **不变量**：过期判断使用**单调时钟**（monotonic），不受系统时间回拨影响
- **手法**：`ttl_s=0` 立即过期 → claim→complete→claim 成功；`ttl_s=3600` 未过期 → claim→complete→claim 失败

### 9.3 Generation Fence（旧代拒绝）
- **场景**：`complete(key, gen)` 仅当 gen==当前 generation 时成功；旧 generation 的 complete/release 无效
- **不变量**：generation 全局单调递增；release 后 reclaim 获得新 generation
- **暗路径**：GC 暂停导致 lease 过期（Kleppmann 经典场景）；网络延迟导致迟到写（GitHub 2012 事故）
- **手法**：`complete_with_wrong_generation_is_rejected`；`release_with_wrong_generation_is_noop`；ZooKeeper zxid / K8s resourceVersion / etcd CAS 作为 fencing token

### 9.4 崩溃后接管
- **场景**：持有者崩溃后 TTL 过期 → 新节点 claim 成功；旧持有者恢复后无法用旧 generation 操作
- **暗路径**：僵尸节点（网络分区脑裂）；TTL 太短（任务被抢占）或太长（长时间不可用）
- **手法**：`ttl_s=0` 模拟立即过期 → 新 claim 成功（模拟崩溃接管）；ZooKeeper 临时节点模式 / etcd lease 模式

---

## 10. Spring Test — DI 最小替换

### 10.1 @TestConfiguration 替换
- **场景**：测试内部 `@TestConfiguration` 静态类用 `@Bean` 覆盖目标 Bean；其余通过 `@Autowired` 自动装配
- **不变量**：除被替换的 Bean 外，其余 Bean 的装配链路与生产环境一致
- **手法**：`@Import(TestConfig.class)` 或 `@ContextConfiguration(classes=...)` 引入；`@Primary` 确保优先注入

### 10.2 MockBean vs SpyBean
- **场景**：MockBean 完全隔离外部依赖（`REPLACE_OR_CREATE`）；SpyBean 保留真实逻辑仅 stub 特定方法（`WRAP`）
- **暗路径**：SpyBean 不能用于 scoped proxy；`Mockito.when()` 对 spy 会调真实方法需改用 `doReturn().when(spy)`
- **手法**：MockBean 用于外部 API/数据库/消息队列；SpyBean 用于仅需部分覆盖的 Service

### 10.3 上下文缓存管理
- **场景**：相同 `@ContextConfiguration` + `@ActiveProfiles` + BeanOverride 组合 = 同一缓存键 → 上下文复用
- **不变量**：缓存键由 9 个维度组成（locations、classes、initializers、customizers、profiles、propertySources、parent、resourceBasePath、beanOverrideFields）
- **手法**：**保持字段命名一致**最大化缓存复用；`@DirtiesContext` 是最后手段，优先用 `Mockito.reset()`

---

## 附录：测试手法速查表

| 手法 | 来源 | 适用场景 |
|------|------|----------|
| AdviceWith 边界替换 | Camel | 集成测试中拦截边界端点替换为 fake |
| 虚拟时钟时间跳跃 | Temporal | 消除 sleep/定时器/重试退避的真实等待 |
| Clock 注入 | Resilience4j | 熔断器窗口、限流器周期控制 |
| `entry()` API 原子操作 | new_ding | 消除 TOCTOU 竞态 |
| 单调时钟 | new_ding | TTL 判断不受系统时间回拨影响 |
| `loc`+`type` 结构化断言 | Pydantic | 错误断言不依赖自然语言 message |
| liveness/readiness 语义分离 | K8s | 依赖故障与进程故障的区分验证 |
| `black_box()` 防优化 | Criterion | 基准测试防编译器常量折叠 |
| `route.abort()` 精确故障 | Playwright | 网络层确定性故障注入 |
| 属性化测试 | Event Sourcing | 序列化往返无损、重放确定性 |
| Property-based | Event Sourcing | 随机生成事件实例验证往返 |
| `@TestConfiguration` 最小替换 | Spring | DI 容器中仅替换边界组件 |