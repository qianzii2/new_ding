# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""爬虫注册中心.

参考 Crawlee 框架理念, 统一管理所有爬虫类型.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, ClassVar, TypeVar

if TYPE_CHECKING:
    from adapters.crawlers.base.crawler import BaseCrawler


# =============================================================================
# 元信息
# =============================================================================


@dataclass
class CrawlerMeta:
    """爬虫元信息.

    Attributes:
        name: 爬虫名称 (唯一标识)
        display_name: 显示名称
        description: 描述信息
        tags: 标签列表
    """

    name: str
    display_name: str
    description: str = ""
    tags: list[str] = field(default_factory=list)


# =============================================================================
# 注册中心
# =============================================================================


C = TypeVar("C", bound=type["BaseCrawler"])


class CrawlerRegistry:
    """爬虫注册中心.

    用法::

        @CrawlerRegistry.register(display_name="调度系统", tags=["erp"])
        class DispatchCrawler(BaseCrawler): ...

        # 列出所有爬虫
        for meta in CrawlerRegistry.list_all():
            print(meta.name)

        # 创建实例
        crawler = CrawlerRegistry.create("dispatch", identities=[...])
    """

    _crawlers: ClassVar[dict[str, type["BaseCrawler"]]] = {}
    _metas: ClassVar[dict[str, CrawlerMeta]] = {}

    @classmethod
    def register(
        cls,
        name: str | None = None,
        *,
        display_name: str | None = None,
        description: str = "",
        tags: list[str] | None = None,
    ) -> Callable[[C], C]:
        """注册爬虫类到注册中心.

        Args:
            name: 爬虫名称, 默认为类名
            display_name: 显示名称
            description: 描述
            tags: 标签列表

        Returns:
            装饰器函数
        """

        def decorator(klass: C) -> C:
            crawler_name = name or klass.__name__
            cls._crawlers[crawler_name] = klass
            cls._metas[crawler_name] = CrawlerMeta(
                name=crawler_name,
                display_name=display_name or crawler_name,
                description=description,
                tags=tags or [],
            )
            return klass

        return decorator

    @classmethod
    def get(cls, name: str) -> type["BaseCrawler"]:
        """根据名称获取爬虫类.

        Args:
            name: 爬虫名称

        Returns:
            对应的爬虫类

        Raises:
            KeyError: 爬虫未注册时抛出
        """
        if name not in cls._crawlers:
            available = ", ".join(cls._crawlers.keys())
            msg = f"爬虫 '{name}' 未注册, 可用: {available}"
            raise KeyError(msg)
        return cls._crawlers[name]

    @classmethod
    def list_all(cls) -> list[CrawlerMeta]:
        """返回所有已注册的爬虫元信息.

        Returns:
            爬虫元信息列表
        """
        return list(cls._metas.values())

    @classmethod
    def list_by_tag(cls, tag: str) -> list[CrawlerMeta]:
        """返回具有指定标签的所有爬虫.

        Args:
            tag: 标签名称

        Returns:
            匹配的爬虫元信息列表
        """
        return [m for m in cls._metas.values() if tag in m.tags]

    @classmethod
    def create(cls, name: str, **kwargs: Any) -> "BaseCrawler":
        """创建爬虫实例.

        Args:
            name: 爬虫名称
            **kwargs: 传递给爬虫构造函数的参数

        Returns:
            爬虫实例
        """
        return cls.get(name)(**kwargs)

    @classmethod
    def unregister(cls, name: str) -> bool:
        """取消注册爬虫.

        Args:
            name: 爬虫名称

        Returns:
            是否成功取消
        """
        if name in cls._crawlers:
            del cls._crawlers[name]
            del cls._metas[name]
            return True
        return False
