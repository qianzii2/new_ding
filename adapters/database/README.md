# database — 线上数据库查询

> 用于查询已存在的业务数据库（MySQL / PostgreSQL）。
> 设计目标：统一接口、分层 Hook、细粒度异常、可观测指标。

## 目录结构

```
database/
├── __init__.py            统一出口
├── base.py                DbClient 抽象基类 + DbHook 协议 + DbResult / PaginatedResult
├── errors.py              异常体系（连接 / 超时 / 语法 / 约束 / 事务 / 死锁 / 限流 ...）
├── metrics.py             DbMetricsCollector + DbMetricsConfig
├── utils.py               Pagination + paginate + build_insert / update / upsert + sanitize_identifier
├── mysql_impl.py          MySqlClient（基于 aiomysql）
└── postgresql_impl.py     PostgreSqlClient（基于 asyncpg）
```

## 设计目标

- **统一的客户端抽象 (`DbClient`)**：所有实现都需要 `query / execute / executemany / query_page / begin / commit / rollback / in_transaction / ping / is_healthy / close`。
- **Hook 扩展机制 (`DbHook` Protocol)**：在 `before_query / after_query / on_error` 三个钩子插入自定义逻辑（SQL 白名单、审计、限流...）。
- **细粒度异常体系 (`errors.py`)**：每类失败都有专门异常，便于上层做差异化处理。
- **可观测指标 (`DbMetricsCollector`)**：查询计数、耗时分布、连接池状态、慢查询。
- **辅助工具 (`utils.py`)**：分页、SQL 构建、标识符清洗。

## MySqlClient

```python
from adapters.database import MySqlClient, DbMetricsCollector

metrics = DbMetricsCollector()

client = MySqlClient(
    host="localhost",  # pragma: allowlist secret
    user="root",       # pragma: allowlist secret
    password="password",  # pragma: allowlist secret
    database="test",
    pool_size=10,
    min_pool_size=1,
    pool_recycle=3600,
    connect_timeout=10.0,
    read_timeout=30.0,
    write_timeout=30.0,
    metrics=metrics,
)

# 查询
result = await client.query("SELECT * FROM users WHERE id = %s", (1,))
print(result.rows, result.columns, result.affected_rows)

# DML
affected = await client.execute(
    "UPDATE users SET active = %s WHERE id = %s",
    (True, 1),
)

# 批量
total = await client.executemany(
    "INSERT INTO users (name, email) VALUES (%s, %s)",
    [("alice", "alice@example.com"), ("bob", "bob@example.com")],
)

# 事务
await client.begin()
try:
    await client.execute("UPDATE ...")
    await client.commit()
except Exception:
    await client.rollback()
    raise

# 健康检查
ok = await client.ping()
healthy = await client.is_healthy()

# 上下文管理器自动 close
async with client:
    ...
```

依赖：`pip install aiomysql`

## PostgreSqlClient

```python
from adapters.database import PostgreSqlClient, DbMetricsCollector

client = PostgreSqlClient(
    host="localhost",  # pragma: allowlist secret
    user="postgres",   # pragma: allowlist secret
    password="secret", # pragma: allowlist secret
    database="test",
    pool_size=10,
    metrics=DbMetricsCollector(),
)
```

依赖：`pip install asyncpg`

## DbHook — 扩展钩子

```python
from adapters.database import MySqlClient, DbHook


class AuditHook:
    """审计 + 慢查询告警."""

    async def before_query(self, sql, params):
        # 可返回 (sql, params) 替换
        return None

    async def after_query(self, sql, params, result):
        # 可返回 DbResult 替换
        return None

    async def on_error(self, sql, params, error):
        # 默认会 re-raise；可吞掉或改写
        raise


client = MySqlClient(...)
client.add_hook(AuditHook())
```

内部实现已经按 `before_query → 执行 → after_query` / `on_error` 串联，无需手动调度。

## DbResult / PaginatedResult

```python
@dataclass
class DbResult:
    rows: list[dict[str, Any]]            # 行数据
    columns: list[str]                    # 列名
    affected_rows: int = 0                # DML 影响行数

@dataclass
class PaginatedResult:
    rows: list[dict[str, Any]]
    columns: list[str]
    total: int
    page: int
    page_size: int
    pages: int  # 自动计算
```

`query_page` 走两次查询：先 `SELECT COUNT(*) FROM (...)`，再 `SELECT ... LIMIT ... OFFSET ...`，可自定义 `count_sql` 走额外索引。

## 异常体系

| 异常 | 触发场景 |
| --- | --- |
| `DbError` | 基类，附带 `sql` / `params` 上下文 |
| `DbConnectionError` | 连接失败 / 认证失败 / 网络不可达 / SSL 错误 |
| `DbPoolExhaustedError` | 连接池耗尽 |
| `QueryTimeoutError` | 查询 / 写入超时 |
| `QuerySyntaxError` | SQL 语法错误 / 表 / 列不存在 |
| `ConstraintViolationError` | 主键冲突 / 唯一索引 / 外键约束 |
| `TransactionError` | 事务错误（提交失败 / 嵌套） |
| `TransactionRollbackError` | 事务回滚失败 |
| `DeadlockError` | 死锁（建议重试） |
| `RateLimitError` | 数据库主动限流 |
| `DatabaseNotFoundError` | 数据库 / Schema 不存在 |

每条异常都附带 `sql`（前 100 字符）与 `params`（不附带敏感字段），便于日志定位。

## DbMetricsCollector

```python
from adapters.database import DbMetricsCollector, DbMetricsConfig

metrics = DbMetricsCollector(DbMetricsConfig(
    enabled=True,
    prefix="db",
    slow_query_threshold=1.0,  # 1 秒以上视为慢查询
))

metrics.record_query(duration=0.05, rows=10, success=True)
metrics.record_connection_acquired(pool_name="default")
metrics.record_connection_released(pool_name="default")
metrics.record_slow_query(sql="...", duration=1.234)

print(metrics.get_summary())
print(metrics.to_prometheus())
```

采集维度：

- Counter：查询计数（成功 / 失败）、连接获取 / 释放
- Histogram：查询耗时（p50 / p95 / p99）
- Gauge：连接池活跃 / 空闲
- 慢查询列表（按阈值过滤）

## Utils

```python
from adapters.database.utils import (
    Pagination, paginate,
    build_insert, build_update, build_upsert,
    sanitize_identifier,
)

# 分页
pg = Pagination(table="users", page=2, page_size=20, order_by="id", order_dir="DESC")
pg.where("status = %s", ("active",))
pg.where("age > %s", (18,))
sql, params = pg.build()
# SELECT * FROM users WHERE status = %s AND age > %s ORDER BY id DESC LIMIT 20 OFFSET 20

# 便捷分页
result = await paginate(client, "SELECT * FROM users", None, page=1, page_size=20)

# SQL 构建
sql, params = build_insert("users", {"name": "alice", "email": "alice@example.com"})
sql, params = build_update("users", {"email": "x"}, "id = %s", (1,))
sql, params = build_upsert("users", {"id": 1, "name": "alice"}, ["id"])

# 标识符清洗
sanitize_identifier("users")      # "users"
sanitize_identifier("`users;--`")  # ValueError
```

## 扩展场景

| 目标 | 参考 |
| --- | --- |
| 添加新的数据库后端 | 继承 `DbClient` + 实现 `base.py` 中的所有 `@abstractmethod` |
| 全链路审计 / SQL 白名单 | 实现 `DbHook` Protocol |
| 暴露指标到 Prometheus | `DbMetricsCollector.to_prometheus()` |
| 自定义异常映射 | 继承 `DbError` |
| 复杂分页场景 | `Pagination` 类链式 `where()` |
