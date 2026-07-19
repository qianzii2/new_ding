# tests — 测试

## 运行

```bash
pytest tests              # 全部
pytest tests/unit         # 单元
pytest tests/integration  # 集成
```

## 目录

```
tests/
├── unit/                    # 单元测试
│   ├── core/                # corepkg（契约 / 运行时 / 横切 / 编排）
│   ├── adapters/            # adapters（messaging / persistence / workflows）
│   ├── features/            # features（order / schedule）
│   └── app/                 # app 容器
└── integration/             # 端到端（YAML 加载 / 闭环）
```

## 关键测试

| 文件 | 覆盖 |
| --- | --- |
| `unit/core/test_handler.py` | @handler 装饰器 / collect_intents / dispatch |
| `unit/core/test_command_bus.py` | CommandBus 注册 / dispatch / fan-out |
| `unit/core/orchestration/test_saga.py` | Saga.run / 逆序补偿 / 状态持久化 |
| `unit/core/crosscutting/pillars/test_rate_limit.py` | SlidingWindowRateLimiter |
| `unit/core/crosscutting/test_plugin.py` | PluginManifest 解析 / trusted import |
| `unit/app/test_app.py` | App.from_yaml / register_handler / dispatch 全链路 |
| `unit/features/test_use_cases.py` | OrderUseCase / ScheduleUseCase 业务逻辑 |
| `integration/test_yaml_load.py` | YAML 闭环（source → handler → peer） |

## SDK 依赖

`alibabacloud_dingtalk` 未装时部分测试会 skip（安装后自动解锁）。
