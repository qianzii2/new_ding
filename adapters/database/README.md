# database — 线上数据库查询

> 统一接口、分层 Hook、细粒度异常、可观测指标。

## 目录结构

```
database/
├── __init__.py          统一出口
├── base.py              DbClient 抽象基类 + DbHook 协议 + DbResult / PaginatedResult
├── errors.py            异常体系
├── metrics.py           DbMetricsCollector + DbMetricsConfig
├── utils.py             Pagination + build_insert / update / upsert + sanitize_identifier
├── mysql_impl.py        MySqlClient（基于 aiomysql）
└── postgresql_impl.py   PostgreSqlClient（基于 asyncpg）
```

## 设计目标

- **统一客户端抽象**：所有实现都需要 `query / execute / query_page / begin / commit / rollback / ping / close`
- **Hook 扩展机制**：在 `before_query / after_query / on_error` 插入自定义逻辑
- **细粒度异常体系**：每类失败都有专门异常
- **可观测指标**：查询计数、耗时分布、连接池状态

## MySqlClient

```python
from adapters.database import MySqlClient, DbMetricsCollector

client = MySqlClient(
    host="localhost",
    user="root",
    password="password",
    database="test",
    pool_size=10,
)

# 查询
result = await client.query("SELECT * FROM users WHERE id = %s", (1,))

# DML
affected = await client.execute("UPDATE users SET active = %s WHERE id = %s", (True, 1))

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
```

## PostgreSqlClient

```python
from adapters.database import PostgreSqlClient

client = PostgreSqlClient(host="localhost", user="postgres", password="secret", database="test")
```

## DbHook

```python
from adapters.database import DbHook

class AuditHook:
    async def before_query(self, sql, params):
        return None  # 不替换

    async def after_query(self, sql, params, result):
        return None

    async def on_error(self, sql, params, error):
        raise

client = MySqlClient(...)
client.add_hook(AuditHook())
```

## 异常体系

| 异常 | 触发场景 |
| --- | --- |
| `DbError` | 基类 |
| `DbConnectionError` | 连接失败 / 认证失败 |
| `QueryTimeoutError` | 查询 / 写入超时 |
| `QuerySyntaxError` | SQL 语法错误 |
| `ConstraintViolationError` | 主键冲突 / 唯一索引 |
| `TransactionError` | 事务错误 |
| `DeadlockError` | 死锁（建议重试） |

## Utils

```python
from adapters.database.utils import Pagination, paginate, build_insert, build_update, build_upsert

# 分页
pg = Pagination(table="users", page=2, page_size=20, order_by="id")
pg.where("status = %s", ("active",))
sql, params = pg.build()

# SQL 构建
sql, params = build_insert("users", {"name": "alice", "email": "alice@example.com"})
sql, params = build_update("users", {"email": "x"}, "id = %s", (1,))
sql, params = build_upsert("users", {"id": 1, "name": "alice"}, ["id"])
```
