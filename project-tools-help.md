# new_ding 项目管理工具教程

## uv - Python 包管理器

### 常用命令


| 命令                                   | 说明                    |
| ------------------------------------ | --------------------- |
| `uv init`                            | 创建新项目                 |
| `uv add <package>`                   | 添加依赖到项目               |
| `uv remove <package>`                | 移除项目依赖                |
| `uv pip install -r requirements.txt` | 从 requirements 文件安装依赖 |
| `uv sync`                            | 同步项目环境                |
| `uv lock`                            | 更新项目的 lockfile        |
| `uv run <command>`                   | 在项目环境中运行命令或脚本         |
| `uv tree`                            | 显示项目依赖树               |
| `uv format`                          | 格式化项目中的 Python 代码     |
| `uv check`                           | 运行项目检查                |
| `uv venv`                            | 创建虚拟环境                |
| `uv python`                          | 管理 Python 版本和安装       |


### 相关链接

- 官方文档：[https://docs.astral.sh/uv/](https://docs.astral.sh/uv/)
- GitHub：[https://github.com/astral-sh/uv](https://github.com/astral-sh/uv)

---



## CodeGraph - 代码知识图谱

### 初始化项目

```bash
cd your-project
codegraph init
```



### CLI 命令参考


| 命令                        | 说明                                  |
| ------------------------- | ----------------------------------- |
| `codegraph install`       | 运行交互式安装向导，配置 agent                  |
| `codegraph uninstall`     | 移除 CodeGraph（加 `--keep-cli` 保留 CLI） |
| `codegraph init [path]`   | 初始化项目并构建图谱                          |
| `codegraph uninit [path]` | 移除项目的 CodeGraph 索引                  |
| `codegraph index [path]`  | 全量索引（加 `--force` 重新索引）              |
| `codegraph sync [path]`   | 增量同步更新                              |
| `codegraph status [path]` | 显示索引统计信息                            |
| `codegraph upgrade`       | 升级到最新版                              |
| `codegraph version`       | 显示当前版本                              |




### 相关链接

- 官方文档：[https://colbymchenry.github.io/codegraph/](https://colbymchenry.github.io/codegraph/)
- GitHub：[https://github.com/colbymchenry/codegraph](https://github.com/colbymchenry/codegraph)

