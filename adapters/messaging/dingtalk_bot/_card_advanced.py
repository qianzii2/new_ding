# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_card_advanced.py - Card Advanced Capability Mixin.

B.4 重构: Capability Mixin 拆分.
"""

from __future__ import annotations

import asyncio
from typing import Any

from alibabacloud_dingtalk.card_1_0 import client as card_client, models as card_models

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class _CardAdvancedCapabilityMixin:
    """streaming_update_card / register_card_callback / create_and_deliver_card /
    list_card_templates / get_card_template 实现."""

    # 类型提示: 来自 _base._BotInstance
    name: str
    _token: Any
    _card_client: Any

    async def streaming_update_card(
        self,
        out_track_id: str,
        content: str = "",
        *,
        guid: str = "",
        key: str = "",
        is_full: bool = False,
        is_finalize: bool = False,
        is_error: bool = False,
    ) -> bool:
        """流式更新卡片内容 (LLM 输出场景).

        Args:
            out_track_id: 卡片 track ID.
            content: 本次流式增量内容.
            guid: 全局唯一标识.
            key: 增量键.
            is_full: 是否全量更新.
            is_finalize: 是否最终更新.
            is_error: 是否错误状态.

        Returns:
            bool: 更新是否成功.
        """
        from alibabacloud_dingtalk.card_1_0.models import StreamingUpdateRequest

        if not getattr(self, "_enable_card_update", True):
            return False
        try:
            if self._card_client is None:
                self._card_client = card_client.Client(self._token._sdk_config)

            request = StreamingUpdateRequest(
                out_track_id=out_track_id,
                content=content,
                guid=guid,
                key=key,
                is_full=is_full,
                is_finalize=is_finalize,
                is_error=is_error,
            )

            def _call() -> bool:
                resp = self._card_client.streaming_update(request)
                return resp is not None and resp.status_code == 200

            return await asyncio.to_thread(_call)
        except Exception as exc:
            logger.warning(
                "streaming_update_card 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return False

    async def register_card_callback(
        self,
        callback_url: str,
        callback_route_key: str,
        api_secret: str = "",
        *,
        force_update: bool = False,
    ) -> bool:
        """注册卡片回调 URL.

        Args:
            callback_url: 回调 URL.
            callback_route_key: 回调路由 key.
            api_secret: API 密钥 (签名验证).
            force_update: 是否强制覆盖.

        Returns:
            bool: 注册是否成功.
        """
        from alibabacloud_dingtalk.card_1_0.models import RegisterCallbackRequest

        if not getattr(self, "_enable_card_update", True):
            return False
        try:
            if self._card_client is None:
                self._card_client = card_client.Client(self._token._sdk_config)

            request = RegisterCallbackRequest(
                callback_url=callback_url,
                callback_route_key=callback_route_key,
                api_secret=api_secret,
                force_update=force_update,
            )

            def _call() -> bool:
                resp = self._card_client.register_callback(request)
                return resp is not None and resp.status_code == 200

            return await asyncio.to_thread(_call)
        except Exception as exc:
            logger.warning(
                "register_card_callback 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return False

    async def create_and_deliver_card(
        self,
        card_template_id: str,
        card_data: dict[str, Any],
        *,
        user_id: str = "",
        out_track_id: str = "",
        open_space_id: str = "",
        callback_route_key: str = "",
        callback_type: str = "STREAM",
        im_robot_open_space_model: dict[str, Any] | None = None,
        im_group_open_space_model: dict[str, Any] | None = None,
    ) -> str | None:
        """创建并发送卡片.

        Args:
            card_template_id: 卡片模板 ID.
            card_data: 卡片数据.
            user_id: 接收用户 ID.
            out_track_id: 外部 track ID.
            open_space_id: 开放空间 ID.
            callback_route_key: 回调路由 key.
            callback_type: 回调类型.
            im_robot_open_space_model: 机器人单聊空间配置.
            im_group_open_space_model: 群聊空间配置.

        Returns:
            str | None: 卡片实例 ID 或 None (失败时).
        """
        from alibabacloud_dingtalk.card_1_0.models import CreateAndDeliverRequest

        if not getattr(self, "_enable_card_update", True):
            return None
        try:
            if self._card_client is None:
                self._card_client = card_client.Client(self._token._sdk_config)

            request = CreateAndDeliverRequest(
                card_template_id=card_template_id,
                card_data=card_models.CreateAndDeliverRequestCardData(
                    card_param_map=card_data,
                ) if not isinstance(card_data, dict) or "card_param_map" not in card_data else card_data,
                user_id=user_id,
                out_track_id=out_track_id,
                open_space_id=open_space_id,
                callback_route_key=callback_route_key,
                callback_type=callback_type,
                im_robot_open_space_model=im_robot_open_space_model,
                im_group_open_space_model=im_group_open_space_model,
            )

            def _call() -> str | None:
                resp = self._card_client.create_and_deliver(request)
                if resp is not None and resp.status_code == 200:
                    body = getattr(resp, "body", None)
                    if body:
                        return getattr(body, "out_track_id", out_track_id)
                return out_track_id or None

            return await asyncio.to_thread(_call)
        except Exception as exc:
            logger.warning(
                "create_and_deliver_card 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return None

    async def list_card_templates(
        self,
        template_ids: list[str] | None = None,
    ) -> list[dict[str, Any]] | None:
        """列出/查询卡片模板.

        Args:
            template_ids: 指定模板 ID 列表; None 查全部.

        Returns:
            list[dict] | None: 模板列表或 None (失败时).
        """
        from alibabacloud_dingtalk.card_1_0.models import ListTemplateRequest

        try:
            if self._card_client is None:
                self._card_client = card_client.Client(self._token._sdk_config)

            request = ListTemplateRequest(template_ids=template_ids or [])
            resp = await asyncio.to_thread(
                lambda: self._card_client.list_template(request),
            )
            if resp is not None and resp.body:
                return getattr(resp.body, "card_template_list", None) or []
            return None
        except Exception as exc:
            logger.warning(
                "list_card_templates 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return None

    async def get_card_template(
        self,
        template_id: str,
    ) -> dict[str, Any] | None:
        """查询单个卡片模板.

        Args:
            template_id: 模板 ID.

        Returns:
            dict | None: 模板详情或 None (失败时).
        """
        from alibabacloud_dingtalk.card_1_0.models import GetTemplateRequest

        try:
            if self._card_client is None:
                self._card_client = card_client.Client(self._token._sdk_config)

            request = GetTemplateRequest(template_id=template_id)
            resp = await asyncio.to_thread(
                lambda: self._card_client.get_template(request),
            )
            if resp is not None and resp.body:
                return {"template_id": template_id, "data": resp.body}
            return None
        except Exception as exc:
            logger.warning(
                "get_card_template 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return None


__all__ = ["_CardAdvancedCapabilityMixin"]
