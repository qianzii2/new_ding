"""入口:启动 App。

用法::

    python -m main --config configs/app.yaml
    # 或
    python main.py --config configs/app.yaml
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="new_ding",
        description="统一事件总线 (new_ding)",
    )
    parser.add_argument(
        "--config",
        default="configs/app.yaml",
        help="YAML 配置路径 (默认: configs/app.yaml)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(sys.argv[1:] if argv is None else argv)

    # 启动 logger;level 通过 APP_LOG_LEVEL 覆盖
    from corepkg.runtime.logging import get_logger
    logger = get_logger("main")

    try:
        from app import App
        config_path = Path(args.config)
        if not config_path.exists():
            example = config_path.with_suffix(f"{config_path.suffix}.example")
            raise FileNotFoundError(
                f"配置文件不存在: {config_path}"
                + (f"\n请参考示例: {example}" if example.exists() else "")
            )
        app = App.from_yaml(str(config_path))
        asyncio.run(app.run())
    except KeyboardInterrupt:
        logger.info("收到 KeyboardInterrupt,退出")
    except FileNotFoundError as exc:
        logger.critical("启动失败 | %s", exc)
        sys.exit(2)
    except Exception as exc:
        logger.critical(
            "App 启动失败 | %s: %s",
            type(exc).__name__, exc, exc_info=True,
        )
        raise


if __name__ == "__main__":
    main()
