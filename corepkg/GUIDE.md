# 新人入门指南：corepkg 架构全景

> 这篇指南帮助你快速理解 `corepkg` 的设计理念、核心概念、以及所有可扩展的能力方向。

---

## 一句话解释

**corepkg = 消息处理引擎 + 可编排工作流**

它的本质是：**任何 Envelope 进入 → 自动 Rule 匹配 → Handler 执行 → Intent 发送**。

关键点：

- **外部消息**：钉钉/ERP/定时器 → 自动包装成 Envelope 触发处理
- **主动发送**：代码里 `await app.dispatch(env)` 即可让任意 Envelope 走完整处理流程
- **定时发送**：`TickSource` 每天固定时间自动触发 Envelope
- **链式触发**：Handler 里可以再 `dispatch` 另一个 Envelope，形成多步骤流程

```mermaid
flowchart LR
    A["🔔 钉钉<br/>🔄 ERP<br/>⏰ 定时器<br/>⚡ 内部代码"] --> B["📦 Envelope"]
    B --> C["🔍 Rule 匹配"]
    C --> D["⚙️ Handler 执行"]
    D --> E["📤 Intent 执行"]
    E -.->|触发另一个 Envelope| B
```



---



## 二、核心概念速查


| 概念               | 文件位置                        | 作用                                   |
| ---------------- | --------------------------- | ------------------------------------ |
| **Envelope**     | `contracts/envelope.py` | 统一消息包装（type/text/source/sender_id） |
| **Envelope (Rust)** | `corecore/src/envelope.rs` | 存储/序列化模型（serde_json，与 corecore 对齐） |
| **Rule**         | `contracts/rule.py`         | 匹配规则（6种基础 + 2种组合）                    |
| **Intent**       | `contracts/intent.py`       | 意图声明（SendText/SendImage/调用 Workflow） |
| **Handler**      | `runtime/handler.py`        | `@handler` 装饰的业务处理函数                 |
| **HandlerGroup** | `runtime/matching.py`       | 规则匹配 + Intent 收集调度器                  |
| **Peer**         | `runtime/peer.py`           | 消息发送目标（钉钉 bot/ERP/等）                 |
| **Container**    | `crosscutting/pillar.py`    | 组合根，持有所有 Pillar 和依赖注入                |
| **Pillar**       | `crosscutting/pillar.py`    | 横切关注点插件（追踪/限流/审计）                    |
| **Workflow**     | `orchestration/workflow.py` | `@workflow` 装饰的多步骤业务流                |
| **Saga**         | `orchestration/saga.py`     | 工作流编排器，含失败补偿逻辑                       |


---



## 三、文件夹职责

```
corepkg/
├── contracts/          # 数据结构定义（不变契约）
│   ├── envelope.py     # Envelope / SourceRef / Target / MsgKind
│   ├── envelope_corecore.py # Envelope 适配层（Rust 后端 + Python 回退）
│   ├── rule.py         # 6种规则 + AllRule/AnyRule 组合
│   ├── prolog_rule.py  # PrologRule（Prolog 知识规则）
│   ├── prolog_adapter.py # PrologEngine（SWI-Prolog 推理引擎，可选）
│   ├── intent.py       # Intent 族（SendText/SendImage/CallWorkflow）
│   ├── commands.py     # 命令定义
│   └── semantic.py     # SemanticTopic / TopicRegistry（语义路由）
│
├── runtime/            # 消息处理核心
│   ├── handler.py      # @handler 装饰器
│   ├── matching.py     # HandlerGroup（规则匹配调度）
│   ├── sender.py       # Intent → Peer 执行器
│   ├── ports.py        # 抽象接口（CoreChannel + Capability / Storage / Cache）
│   ├── source.py       # Source 基类（接收外部消息）
│   ├── event.py        # EventBus（进程内事件发布/订阅）
│   ├── events.py       # 系统事件定义（HandlerFailed/IntentRaised）
│   ├── peer.py         # PeerRegistry（发送目标注册表）
│   ├── ids.py          # ID / trace_id 生成器
│   ├── reconnect.py    # ReconnectFSM（WebSocket 重连状态机）
│   ├── resilience.py   # 重试 + 熔断器（CircuitBreaker）
│   ├── idempotency.py  # 幂等性保证（claim 状态机）
│   ├── health_monitor.py  # Phi Accrual 健康检查 + /health 接口
│   └── logging.py      # 结构化日志
│
├── crosscutting/       # 横切关注点
│   ├── pillar.py       # Pillar Protocol + Container 组合根
│   ├── plugin.py       # PluginManifest + 插件加载机制
│   ├── router.py       # 语义路由基类
│   ├── trace_store.py  # TraceStore（追踪落盘到 JSONL）
│   └── pillars/        # Pillar 默认实现
│       ├── otel_trace.py    # OpenTelemetry 追踪
│       ├── topic_router.py  # 基于 SemanticTopic 的预筛
│       └── rate_limit.py    # 令牌桶限流
│
├── orchestration/      # 工作流编排
│   ├── workflow.py     # @workflow 装饰器
│   ├── step.py         # Step（run + compensate）
│   ├── saga.py         # Saga（顺序执行 + 逆序补偿）
│   └── compensation.py # 补偿顺序计算
│
└── rules/              # Prolog 知识库
    └── business.pl    # 意图识别、优先级判断、升级规则
```

---



## 四、Rule 规则体系



### 基础规则（6种）

```python
from corepkg.contracts.rule import (
    SourceRule,  # 按来源过滤（钉钉/ERP/Tick/内部）
    MsgKindRule,  # 按消息类型过滤（TEXT/IMAGE/等）
    TypeRule,  # 按 type 字符串匹配（支持通配符 * 和 **）
    RegexRule,  # 正则匹配（可捕获分组）
    KeywordRule,  # 关键词包含
    AllRule,  # AND 组合
    AnyRule,  # OR 组合
)
```

### Prolog 规则（可选）

使用 SWI-Prolog 进行复杂业务推理：

```python
from corepkg.contracts.prolog_adapter import get_prolog_engine
from corepkg.contracts.prolog_rule import PrologRule

# 获取 Prolog 引擎（单例）
engine = get_prolog_engine()

# 加载知识库
engine.load("business.pl")  # 相对于 corepkg/rules/

# 创建 Prolog 规则
prolog_rule = PrologRule(engine, rule_id="matches(X)", query="intent:order")


# 在 Handler 中使用
@handler(rules=[prolog_rule])
async def order_handler(env, send): ...
```

**知识库示例（`corepkg/rules/business.pl`）**：
```prolog
% 意图识别规则
matches('intent:order') :- env(text, T), contains_any(T, ['订单', '下单', '购买']).
matches('intent:complaint') :- env(text, T), contains_any(T, ['投诉', '不满', '退款']).

% 优先级判断
priority(high) :- env(user_tier, vip), (env(urgency, high); contains_any(T, ['紧急', '急'])).

% 升级规则
escalate(human) :- matches('intent:complaint'), env(amount, A), A > 5000.
```



### 使用示例

```python
@handler(
    rules=[
        # 组合：来自钉钉 + 包含"订单"
        AllRule(
            SourceRule(kind=SourceKind.DINGTALK),
            KeywordRule("订单"),
        )
    ]
)
async def order_handler(env, send): ...
```

---



## 五、核心流程图

```
┌──────────────────────────────────────────────────────────────────┐
│                         消息来源                                  │
│   钉钉 Webhook │ ERP WebSocket │ Tick 定时器 │ 内部代码            │
└──────────────────────────┬───────────────────────────────────────┘
                           ▼
┌──────────────────────────────────────────────────────────────────┐
│                      Source（适配器层）                           │
│              包装成统一 Envelope                                  │
└──────────────────────────┬───────────────────────────────────────┘
                           ▼
┌──────────────────────────────────────────────────────────────────┐
│                     HandlerGroup.dispatch()                       │
│         Guard Pillar（鉴权/限流）→ Rule 匹配 → Handler 执行        │
└──────────────────────────┬───────────────────────────────────────┘
                           ▼
┌──────────────────────────────────────────────────────────────────┐
│                      Handler 返回 Intent                          │
│        SendText / SendImage / SendFile / CallWorkflow            │
└──────────────────────────┬───────────────────────────────────────┘
                           ▼
┌──────────────────────────────────────────────────────────────────┐
│                     Sender 执行 Intent                            │
│              PeerRegistry 找到目标 → CoreChannel 发送          │
└──────────────────────────┬───────────────────────────────────────┘
                           ▼
┌──────────────────────────────────────────────────────────────────┐
│                         EventBus                                  │
│              发布 HandlerFailed / IntentRaised 等事件             │
└──────────────────────────────────────────────────────────────────┘
```

---



## 六、可扩展能力总览



### 6.1 新增消息来源（Source）

实现 `EventStream` Protocol 即可：

```python
# adapters/crawlers/your_source.py
class YourSource:
    name = "your_source"

    async def start(self, on_event):
        # 连接到你的消息源，收到消息时调用 on_event
        ...

    async def stop(self): ...
```

然后在 App 启动时注册：

```python
await app.add_source(YourSource())
```



### 6.2 新增发送目标（Peer）

实现 `CoreChannel` Protocol 即可（可选能力再实现对应的 Capability Protocol）：

```python
# adapters/crawlers/your_bot.py
from corepkg.runtime.ports import CoreChannel

class YourBot(CoreChannel):
    name = "your_bot"

    async def send_text(self, content, *, at=None, is_at_all=False, **kw): ...

    async def send_image(self, path_or_url, **kw): ...

    async def send_file(self, path, **kw): ...

    async def stop(self): ...
```



### 6.3 新增持久化存储（Storage/Cache）

```python
# adapters/storage/your_storage.py
class YourStorage:
    async def save(self, key, data): ...
    async def load(self, key): ...
```



### 6.4 新增网页抓取（CrawlerClient）

```python
# adapters/crawlers/your_crawler.py
class YourCrawler:
    async def fetch(self, url, **kw): ...
    async def parse(self, html, selector): ...
    async def screenshot(self, url, **kw): ...
```

---



## 七、Pillar 横切能力

Pillar 是可插拔的横切关注点，在 `Container` 中注册：

```python
from corepkg.crosscutting.pillar import Container

container = Container()
container.install(
    trace=TraceStore(),  # 全链路追踪
    guard=RateLimitGuard(),  # 鉴权/限流
    audit=AuditLogger(),  # 审计日志
    topic=TopicRouter(),  # 语义路由预筛
    workflow=WorkflowPillar(),  # 工作流调度
)
```



### 7.1 可用 Pillar


| Pillar     | Protocol            | 功能                                  |
| ---------- | ------------------- | ----------------------------------- |
| `trace`    | `TracePillar`       | 全链路追踪（begin → record → end）         |
| `guard`    | `GuardPillar`       | 鉴权/限流/敏感词检查                         |
| `audit`    | `AuditPillar`       | 订阅 IntentRaised/HandlerFailed，落审计日志 |
| `topic`    | `TopicRouterPillar` | 基于 SemanticTopic 的 handler 预筛       |
| `workflow` | `WorkflowPillar`    | 工作流调度入口                             |




### 7.2 实现自定义 Pillar

```python
from corepkg.crosscutting.pillar import GuardPillar


class MyGuard:
    def check(self, env) -> tuple[bool, str | None]:
        # 返回 (是否允许, 拒绝原因)
        if "blocked" in env.text:
            return False, "包含敏感词"
        return True, None


container.install(guard=MyGuard())
```

### 7.3 使用 PillarContext 自动注入

如果 Pillar 需要访问 Container 的核心依赖 (`bus`, `peers`, `deps`, `trace`)，
可以实现 `AutoInjectable` 协议。Container.install() 会自动注入上下文:

```python
from corepkg.crosscutting.pillar import AuditPillar, PillarContext, AutoInjectable


class MyAuditLogger(AuditPillar, AutoInjectable):
    """支持自动注入的审计日志."""

    def inject_context(self, ctx: PillarContext) -> None:
        """Container.install() 会自动调用此方法注入上下文."""
        self.bus = ctx.bus
        self.peers = ctx.peers
        self._env = ctx.deps.get("env", "production")

    def register(self, bus) -> None:
        """订阅事件, 此时 self.bus 已通过 inject_context 注入."""
        self.bus.subscribe(IntentRaised, self._on_intent)
        self.bus.subscribe(HandlerFailed, self._on_failure)

    def _on_intent(self, event): ...

    def _on_failure(self, event): ...


# 使用
container.install(audit=MyAuditLogger())  # 自动注入 + 注册
```

注意:
- `inject_context` 在 `register` 之前调用, 此时 `bus` 已在 Container 中
- 不实现 `AutoInjectable` 的 Pillar 仍可正常工作, 只是需要手动传入依赖
- AuditPillar 的 `register(bus)` 仍会被调用, 但 `self.bus` 已通过注入可用

---



## 八、Workflow + Saga 工作流编排



### 8.1 定义工作流

```python
from corepkg.orchestration import workflow, Step


@workflow(name="order_process")
class OrderProcess:
    step_validate = Step(
        name="validate",
        run=lambda env: validate_order(env),
        compensate=lambda env, result: rollback_order(env),
    )
    step_charge = Step(
        name="charge",
        run=lambda env: charge_payment(env),
        compensate=lambda env, result: refund_payment(env),
    )
    step_ship = Step(
        name="ship",
        run=lambda env: create_shipment(env),
        compensate=lambda env, result: cancel_shipment(env),
    )
```



### 8.2 Saga 执行流程

```
step_validate.run() ✓ → step_charge.run() ✗ → 逆序补偿
                    ↓                     ↓
              记录状态              step_validate.compensate()
```



### 8.3 触发工作流

```python
# 通过 Intent 触发
return [call_workflow("order_process", env.content)]
```

---



## 九、可靠性保障



### 9.1 重试 + 熔断

```python
from corepkg.runtime.resilience import (
    RetryConfig,
    CircuitBreaker,
    with_retry,
    CircuitOpenError,
)

breaker = CircuitBreaker(
    name="dingtalk",
    config=CircuitBreakerConfig(
        failure_threshold=5,  # 连续失败 5 次后熔断
        success_threshold=2,  # 半开状态成功 2 次后恢复
        recovery_timeout=30.0,  # 30 秒后进入半开
    ),
)

try:
    result = await with_retry(
        lambda: peer.send_text(...),
        config=RetryConfig(max_attempts=3, backoff_factor=2.0),
        circuit_breaker=breaker,
    )
except CircuitOpenError:
    logger.warning("熔断打开，拒绝请求")
```



### 9.2 幂等性

```python
from corepkg.runtime.idempotency import InMemoryIdempotencyCache

cache = InMemoryIdempotencyCache(max_size=10_000, ttl_s=3600)

# 入口检查
if not cache.claim(env.source_msg_id):
    return  # 已在处理或已完成，跳过

try:
    await process(env)
    cache.complete(env.source_msg_id)
except Exception:
    cache.release(env.source_msg_id)  # 释放，允许重试
    raise
```



### 9.3 WebSocket 重连

```python
from corepkg.runtime.reconnect import ReconnectFSM

fsm = ReconnectFSM(base_delay=3.0, max_delay=60.0, jitter=0.3)
fsm.set_anyio(flag=True)

await fsm.run(
    connect_fn=lambda: websocket.connect(url),
    on_connected=lambda ws: listen_messages(ws, dispatch),
)
```

---



## 十、健康监控



### 10.1 Phi Accrual 故障检测

```python
from corepkg.runtime.health_monitor import (
    PhiAccrualMonitor,
    HealthMonitor,
    HealthMonitorConfig,
    PeerHealthConfig,
)

# 独立使用
monitor = PhiAccrualMonitor(threshold=8.0)
monitor.record_heartbeat("peer_1")
phi = monitor.calculate_phi("peer_1")
if monitor.is_dead("peer_1"):
    logger.warning("节点可能已死亡，φ=%.2f", phi)
```



### 10.2 集成到 App

```python
app = App(
    use_health_monitor=True,
    health_config=HealthMonitorConfig(
        self_node_id="node_1",
        health_port=8080,
        phi_threshold=8.0,
        peers=[
            PeerHealthConfig(
                name="node_2",
                host="{{PEER_HOST}}",
                health_port=8080,
                restart_command="systemctl restart new_ding",
            ),
        ],
    ),
)
```

暴露接口：

- `GET /health` — 存活检查
- `GET /health/live` — 进程存活
- `GET /health/ready` — 依赖就绪

---



## 十一、插件机制



### 11.1 编写 Plugin Manifest

```json
{
    "name": "my_plugin",
    "version": "1.0.0",
    "trusted": false,
    "handler_modules": ["my_plugin.handlers"]
}
```



### 11.2 Trusted 插件（可覆盖 Pillar）

```json
{
    "name": "my_enterprise_plugin",
    "version": "1.0.0",
    "trusted": true,
    "entry": "my_plugin:register",
    "pillar_overrides": {
        "guard": "my_plugin.guards.EnterpriseGuard"
    }
}
```

```python
# my_plugin/__init__.py
def register(app):
    app.install_pillar(guard=EnterpriseGuard())
```



### 11.3 加载插件

```python
from corepkg.crosscutting.plugin import load_plugin, install_plugin

manifest = load_plugin("plugins/my_plugin/manifest.json")
install_plugin(app, manifest)
```

---



## 十二、EventBus 事件总线

```python
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import HandlerFailed, IntentRaised

bus = EventBus()


# 订阅事件
def on_failed(event: HandlerFailed):
    logger.error(f"Handler {event.handler_name} failed: {event.error}")


bus.subscribe(HandlerFailed, on_failed)

# 发布事件（在 Handler 执行后自动触发）
await bus.publish(HandlerFailed(handler_name="order_handler", error="timeout"))
```

---



## 十三、追踪系统

```python
from corepkg.crosscutting.trace_store import TraceStore

trace = TraceStore(root="logs/traces")

# 开启追踪
trace_id = trace.begin(env)

# 记录步骤
trace.record(trace_id, kind="match", spec="RegexRule")
trace.record(trace_id, kind="intent", intent={"type": "send_text"})

# 结束（自动落盘到 logs/traces/YYYY-MM-DD/{trace_id}.{env_id}.json）
trace.end(trace_id)
```

---



## 十四、配置参考

### 14.1 CUE Schema（推荐）

使用 CUE 进行配置验证：

```bash
cue eval -c -d AppConfig configs/schema/app.cue
```

参考 `configs/schema/app.cue` 了解完整的配置结构。

### 14.2 app.yaml（传统方式）

```yaml
app:
  handlers:
    - features.order.handlers
    - features.help.handlers

  pillars:
    topic_router:
      enabled: true
    rate_limit:
      max_per_minute: 60
    serialization:
      storage_format: json
  health_monitor:
    enabled: true
    self_node_id: "middleware"
    health_port: 8080
    phi_threshold: 8.0
    check_interval: 5.0
    peers: []

  resilience:
    use_resilience: true
    circuit_failure_threshold: 5
    circuit_recovery_timeout: 30.0
    retry_max_attempts: 3
    retry_base_delay: 1.0
```

---



## 十五、学习路径

```
Week 1: 基础
  ├── 理解 Envelope → Handler → Intent → Peer 数据流
  ├── 学会写 @handler（规则匹配 + 业务逻辑）
  └── 配置 app.yaml + 启动 App

Week 2: 进阶
  ├── 理解 Pillar（Guard/Trace/Audit）
  ├── 实现自定义 Source / Peer
  └── 集成 Storage / Cache

Week 3: 编排
  ├── 写 @workflow（多步骤业务流）
  ├── 理解 Saga（失败补偿）
  └── 配置幂等性 + 重试

Week 4+: 生产
  ├── 配置健康监控（Phi Accrual）
  ├── 编写 Plugin
  ├── 集成 OpenTelemetry
  └── 配置多节点集群
```

---



## 十六、扩展方向索引

当你想要做某件事时，参考这里：


| 目标           | 参考文件                                                        |
| ------------ | ----------------------------------------------------------- |
| 添加新消息来源      | `runtime/ports.py` EventStream Protocol、`runtime/source.py` |
| 添加新发送目标      | `runtime/ports.py` CoreChannel + Capability Protocol                  |
| 添加新持久化方式     | `runtime/ports.py` Storage Protocol                         |
| 添加限流/鉴权      | `crosscutting/pillars/rate_limit.py`                        |
| 添加全链路追踪      | `crosscutting/trace_store.py`、`pillars/otel_trace.py`       |
| 添加审计日志       | `crosscutting/pillar.py` AuditPillar                        |
| 添加语义路由       | `crosscutting/router.py`、`pillars/topic_router.py`          |
| 添加 LLM 意图分类   | `crosscutting/router.py` IntentClassifier Protocol          |
| 添加 Prolog 推理   | `contracts/prolog_adapter.py`、`contracts/prolog_rule.py`、`rules/business.pl` |
| 添加工作流        | `orchestration/workflow.py`                                 |
| 添加失败补偿       | `orchestration/saga.py`                                     |
| 添加重试熔断       | `runtime/resilience.py`                                     |
| 添加幂等保证       | `runtime/idempotency.py`                                    |
| 添加健康检查       | `runtime/health_monitor.py`                                 |
| 加载插件         | `crosscutting/plugin.py`                                    |
| WebSocket 重连 | `runtime/reconnect.py`                                      |


---

## 十七、高性能 Rust 扩展（corecore）

`corepkg` 的核心模块提供了可选的 Rust 实现（`corecore`），通过 PyO3 将高性能 Rust 代码无缝暴露给 Python 层。当 Rust 扩展可用时自动启用，不可用时透明回退到纯 Python 实现。

### 性能对比

| 模块 | Python 后端 | Rust 后端 | 性能提升 |
|------|-------------|-----------|----------|
| RuleEngine | `corepkg.contracts.rule` | `corecore` | ~10x（批量匹配） |
| IdempotencyStore | `corepkg.runtime.idempotency` | `corecore` | ~5x（批量 claim） |
| RateLimiter | `corepkg.pillars.rate_limit` | `corecore` | ~8x（滑动窗口） |
| CircuitBreaker | `corepkg.runtime.resilience` | `corecore` | ~6x（异步状态机） |
| Envelope | `corepkg.contracts.envelope` | `corecore` | ~3x（JSON 序列化） |

### 模块说明

#### RuleEngine（规则匹配引擎）
```python
from corecore import RuleEngine

engine = RuleEngine(cache_capacity=10000)
engine.add_keyword_rule(["订单", "取消"], case_sensitive=False)
engine.add_regex_rule(r"order-\d{6,}")
engine.add_type_rule("dingtalk.*")
engine.add_source_rule(kind="dingtalk", names=["bot1", "bot2"])
engine.add_msg_kind_rule(["text", "image"])

# 批量匹配 - 高性能（支持 msg_kinds / sources 过滤）
texts = ["我想取消订单", "hello world"]
types = ["dingtalk.message", "erp.order"]
msg_kinds = [["text"], ["text"]]  # 每条消息可指定多个 msg_kind
sources = [{"kind": "dingtalk", "name": "bot1"}, None]  # 每条消息的来源
results = engine.match_batch(texts, types, msg_kinds=msg_kinds, sources=sources)
# results: list[list[bool]] — 外层 len=消息数，内层 len=规则数
```

关键特性：
- **Aho-Corasick 自动机**：O(N) 多模式匹配
- **LRU 缓存**：避免重复计算
- **ReDoS 防护**：拒绝超长正则（>500字符）和嵌套量词模式

#### IdempotencyStore（幂等存储）
```python
from corepkg.runtime.idempotency import IdempotencyStore, create_idempotency_store

store = create_idempotency_store(max_size=10_000, ttl_seconds=3600)
result = store.claim("unique-key")
if result.claimed:
    store.complete("unique-key", result.generation)
```

关键特性：
- **Generation Fence**：防止误操作旧 claim
- **线程安全**：基于 DashMap
- **惰性清理**：每 N 次操作触发一次 TTL 清理
- **必选 Rust 后端**：corecore 未编译时 `create_idempotency_store` 会抛 `RuntimeError`

#### RateLimiter（限流器）
```python
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter

# 方式一：通过适配层（接受 Envelope）
limiter = SlidingWindowRateLimiter(max_per_minute=60, window_seconds=60.0)
ok, reason = limiter.check(envelope)
if not ok:
    raise RateLimitError(reason)

# 方式二：直接使用 Rust API（接受 kind, name）
from corecore import SlidingWindowRateLimiter as RustLimiter

limiter = RustLimiter(max_per_window=60, window_seconds=60.0)
result = limiter.check("dingtalk", "user123")
if not result.allowed:
    print(f"限流，拒绝原因: {result.reason}, 剩余: {result.remaining}")
```

关键特性：
- **O(1) 查找**：基于滑动窗口算法
- **资源保护**：最大追踪 65536 个 source
- **批量检查**：支持 `check_batch()` 批量 API
- **必选 Rust 后端**：corecore 未编译时 `SlidingWindowRateLimiter(max_per_minute=...)` 会抛 `RuntimeError`

#### CircuitBreaker（熔断器）
```python
from corepkg.runtime.resilience import CircuitBreaker

cb = CircuitBreaker(name="dingtalk", failure_threshold=5, success_threshold=2)


async def call_api():
    if not await cb.can_proceed():
        raise CircuitOpenError()
    try:
        result = await api.call()
        await cb.record_success()
        return result
    except Exception:
        await cb.record_failure()
        raise
```

关键特性：
- **HALF_OPEN 探针限制**：防止瞬时流量冲击
- **异步状态机**：基于 tokio
- **Registry 支持**：通过 `CircuitBreakerRegistry` 管理多个熔断器
- **必选 Rust 后端**：corecore 未编译时会抛 `RuntimeError`

#### Envelope（消息信封）
```python
from corepkg.contracts.envelope_corecore import Envelope, from_dict

# 创建信封（Rust 版本字段名使用 snake_case：type_）
env = Envelope(
    type_="dingtalk.message",  # 注意是 type_，不是 type
    msg_kind="text",
    text="Hello, World!",
)

# JSON 序列化/反序列化
json_str = env.to_json()
env2 = Envelope.from_json(json_str)

# 从字典创建
data = {"type": "dingtalk.message", "text": "Test"}
env3 = from_dict(data)
```

关键特性：
- **UUID v4**：使用真正的 UUID v4，而非时间戳拼接
- **高性能序列化**：serde_json 提供比 msgspec 更快的序列化
- **零拷贝设计**：内部使用高效的数据结构
- **必选 Rust 后端**：corecore 未编译时调用 `from_dict` / `from_json` 会失败

### Corecore 入口说明

`corepkg` 内的 envelope / idempotency / resilience / rate_limit / token_bucket 都直接基于 `corecore`（必选 Rust 依赖），**没有 Python 回退**。对应文件：

- `corepkg/contracts/envelope_corecore.py`
- `corepkg/runtime/idempotency.py`
- `corepkg/runtime/resilience.py`
- `corepkg/crosscutting/pillars/rate_limit.py`
- `corepkg/crosscutting/pillars/token_bucket.py`

`corecore` 未编译时这些模块会抛 `RuntimeError: corecore Rust 扩展未安装…`。修复：在 `corecore/` 下执行 `maturin develop` 或 `maturin develop --release` 后重启进程。

### 构建与安装

```bash
# 开发构建
cd corecore
maturin develop

# 发布构建（启用全部优化）
maturin develop --release

# 运行基准测试
python benchmarks/benchmark.py
```

详细文档见 [corecore/README.md](../corecore/README.md)。

---

**记住：corepkg 的设计哲学是"核心不变，扩展自由"。你需要关注的是：Envelope 从哪来、Handler 写什么逻辑、Intent 返回什么。其余的（追踪/限流/补偿/监控）都是可插拔的 Pillar。**