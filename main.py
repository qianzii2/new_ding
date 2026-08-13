# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""入口:启动 App..

用法::

    python -m main --config configs/app.yaml
    # 或
    python main.py --config configs/app.yaml
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

import anyio

from corepkg.runtime.logging import get_logger


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="new_ding",
        description="Unified event bus (new_ding)",
    )
    parser.add_argument(
        "--config",
        default="configs/app.yaml",
        help="YAML config path (default: configs/app.yaml)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """Main entry point."""
    args = _parse_args(sys.argv[1:] if argv is None else argv)

    # Start logger; level can be overridden via APP_LOG_LEVEL
    logger = get_logger("main")

    try:
        _run_app(args.config)
    except KeyboardInterrupt:
        logger.info("Received KeyboardInterrupt, exiting")
    except FileNotFoundError as exc:
        logger.critical("Startup failed | %s", exc)
        sys.exit(2)
    except Exception as exc:
        logger.critical(
            "App startup failed | %s: %s",
            type(exc).__name__,
            exc,
            exc_info=True,
        )
        raise


def _run_app(config_path_str: str) -> None:
    """运行应用.

    使用 anyio 作为事件循环抽象（默认 asyncio 后端），未来可切换 trio。

    Args:
        config_path_str: 配置文件路径字符串.

    Raises:
        FileNotFoundError: 如果配置文件不存在.
    """
    app_module = importlib.import_module("app")

    config_path = Path(config_path_str)
    if not config_path.exists():
        example = config_path.with_suffix(f"{config_path.suffix}.example")
        msg = f"Config file not found: {config_path}"
        if example.exists():
            msg += f"\nSee example: {example}"
        raise FileNotFoundError(msg)
    app = app_module.App.from_yaml(str(config_path))
    anyio.run(app.run)


if __name__ == "__main__":
    main()
