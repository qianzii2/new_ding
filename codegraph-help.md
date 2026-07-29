# CodeGraph 帮助文档

### 初始化项目

```bash
cd your-project
codegraph init
```

为项目构建代码知识图谱（一次性操作，之后自动同步）。

## CLI 命令参考


| 命令                         | 说明                                  |
| -------------------------- | ----------------------------------- |
| `codegraph install`        | 运行交互式安装向导，配置 agent                  |
| `codegraph uninstall`      | 移除 CodeGraph（加 `--keep-cli` 保留 CLI） |
| `codegraph init [path]`    | 初始化项目并构建图谱                          |
| `codegraph uninit [path]`  | 移除项目的 CodeGraph 索引                  |
| `codegraph index [path]`   | 全量索引（加 `--force` 重新索引）              |
| `codegraph sync [path]`    | 增量同步增量更新                            |
| `codegraph status [path]`  | 显示索引统计信息                            |
| `codegraph upgrade`        | 升级到最新版                              |
| `codegraph version`        | 显示当前版本                              |
| `codegraph help [command]` | 显示帮助信息                              |




## 相关链接

- 官方文档：[https://colbymchenry.github.io/codegraph/](https://colbymchenry.github.io/codegraph/)
- GitHub：[https://github.com/colbymchenry/codegraph](https://github.com/colbymchenry/codegraph)

