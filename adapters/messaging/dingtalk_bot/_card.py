# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_card.py - Card Capability Mixin.

B.4 重构: Capability Mixin 拆分.
"""

from __future__ import annotations

import asyncio
from typing import Any

from alibabacloud_dingtalk.card_1_0 import client as card_client, models as card_models

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class _CardCapabilityMixin:
    """send_card / update_card / close_card 实现."""

    # 类型提示: 来自 _base._BotInstance
    name: str
    _robot_code: str
    _token: Any
    _card_client: Any
    _card_templates: dict[str, str]
    _default_window: str

    async def send_card(
        self,
        template_id: str,
        card_data: dict[str, Any],
        *,
        callback_type: str = "STREAM",
        callback_route_key: str = "",
        at_sender: bool = False,
        at_all: bool = False,
        support_forward: bool = True,
        window: str | None = None,
    ) -> str | None:
        """发送交互卡片.

        优先使用 card_1_0 SDK 直接发送。如果 SDK 调用失败，降级为普通文本消息。

        如果传入的 template_id 是已注册的模板名称，会自动查找对应的模板 ID。

        Args:
            template_id: 卡片模板 ID 或已注册的模板名称.
            card_data: 卡片数据.
            callback_type: 回调类型 ("STREAM" | "HTTP").
            callback_route_key: 回调路由 key.
            at_sender: 是否 @ 发件人（仅群聊有效）.
            at_all: 是否 @ 所有人（仅群聊有效）.
            support_forward: 是否支持转发.
            window: 目标窗口.

        Returns:
            str | None: card_instance_id 或 None (降级时返回 None).
        """
        # 支持模板名称查找
        if template_id in self._card_templates:
            template_id = self._card_templates[template_id]
            logger.debug("bot=%s 使用模板名称对应的 ID | template_id=%s", self.name, template_id)

        resolved = self._resolve_window(window) if window else self._default_window

        # 判断会话类型: session 通道降级到 fallback; p2p:/oc_ 是私聊, 其余按群聊
        channel, conv_id, fb_ch, fb_id = self._parse_window(resolved)
        if channel == "session":
            # 卡片不支持 sessionWebhook, 降级到 fallback
            conv_id = fb_id or conv_id
            channel = fb_ch or channel
        is_private = channel == "private"

        # 尝试使用 card_1_0 SDK 发送
        try:
            card_instance_id = await self._send_card_via_sdk(
                template_id=template_id,
                card_data=card_data,
                conversation_id=conv_id,
                is_private=is_private,
                callback_type=callback_type,
                callback_route_key=callback_route_key,
                at_sender=at_sender,
                at_all=at_all,
                support_forward=support_forward,
            )
            if card_instance_id:
                logger.info(
                    "send_card 成功 | bot=%s | window=%s | template=%s | card_instance_id=%s",
                    self.name,
                    resolved,
                    template_id,
                    card_instance_id,
                )
                return card_instance_id
        except Exception as exc:
            logger.warning(
                "send_card SDK 失败，降级为文本 | bot=%s | %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )

        # 降级为普通文本消息
        fallback_content = card_data.get("title", "您有一个新卡片消息")
        fallback_text = card_data.get("content", "")
        content = f"{fallback_content}\n{fallback_text}" if fallback_text else fallback_content
        logger.info(
            "send_card 降级为文本消息 | bot=%s | window=%s | template=%s",
            self.name,
            resolved,
            template_id,
        )
        success = await self.send_text(content, window=resolved)
        return template_id if success else None

    async def _send_card_via_sdk(
        self,
        template_id: str,
        card_data: dict[str, Any],
        conversation_id: str,
        is_private: bool,
        callback_type: str,
        callback_route_key: str,
        at_sender: bool,
        at_all: bool,
        support_forward: bool,
    ) -> str | None:
        """通过 card_1_0 SDK 发送卡片."""
        # 懒加载 card_1_0 SDK 客户端
        if self._card_client is None:
            self._card_client = card_client.Client(self._token._sdk_config)

        # 构建请求
        request = card_models.CreateAndDeliverRequest(
            card_template_id=template_id,
            card_data=card_models.CreateAndDeliverRequestCardData(
                card_param_map=card_data,
            ),
            callback_type=callback_type,
        )

        if callback_type == "HTTP" and callback_route_key:
            request.callback_route_key = callback_route_key

        # 构建 space_id 和 deliver_model
        if is_private:
            # 私聊：使用 IM_ROBOT space
            request.open_space_id = f"dtv1.card//IM_ROBOT.{conversation_id}"
            request.im_single_open_deliver_model = (
                card_models.CreateAndDeliverRequestImSingleOpenDeliverModel()
            )
            logger.debug(
                "bot=%s 私聊卡片 | space_id=%s",
                self.name,
                request.open_space_id,
            )
        else:
            # 群聊：使用 IM_GROUP space
            request.open_space_id = f"dtv1.card//IM_GROUP.{conversation_id}"
            group_deliver = card_models.CreateAndDeliverRequestImGroupOpenDeliverModel(
                robot_code=self._robot_code,
            )

            # @ 设置
            if at_all:
                group_deliver.at_user_ids = {"@ALL": "@ALL"}
            elif at_sender:
                # 群聊 @发件人需要 sender_staff_id，这里简化处理
                pass

            request.im_group_open_deliver_model = group_deliver
            logger.debug(
                "bot=%s 群聊卡片 | space_id=%s",
                self.name,
                request.open_space_id,
            )

        # 同步调用 SDK（card_1_0 SDK 客户端没有 async 方法）
        def _call() -> str | None:
            resp = self._card_client.create_and_deliver(request)
            if resp.body and resp.body.result:
                return resp.body.result.card_instance_id
            return None

        return await asyncio.to_thread(_call)

    async def update_card(
        self,
        card_instance_id: str,
        card_data: dict[str, Any],
        *,
        callback_route_key: str = "",
    ) -> bool:
        """更新已发送的交互卡片.

        Args:
            card_instance_id: 卡片实例 ID (out_track_id).
            card_data: 新的卡片数据.
            callback_route_key: 回调路由 key.

        Returns:
            bool: 更新是否成功.
        """
        from alibabacloud_dingtalk.card_1_0.models import UpdateCardRequest

        if not getattr(self, "_enable_card_update", True):
            logger.debug("bot=%s 卡片更新功能未启用", self.name)
            return False
        try:
            # 懒加载 card_1_0 SDK 客户端
            if self._card_client is None:
                self._card_client = card_client.Client(self._token._sdk_config)

            request = UpdateCardRequest(
                out_track_id=card_instance_id,
                card_data=card_models.UpdateCardRequestCardData(
                    card_param_map=card_data,
                ),
            )

            def _call() -> bool:
                resp = self._card_client.update_card(request)
                return resp is not None and resp.status_code == 200

            return await asyncio.to_thread(_call)
        except Exception as exc:
            logger.warning(
                "update_card 失败 | bot=%s | %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )
            return False

    async def close_card(
        self,
        card_instance_id: str,
        *,
        callback_route_key: str = "",
    ) -> bool:
        """关闭用户端的卡片.

        Args:
            card_instance_id: 卡片实例 ID (out_track_id).
            callback_route_key: 回调路由 key.

        Returns:
            bool: 关闭是否成功.
        """
        from alibabacloud_dingtalk.card_1_0.models import CloseTopCardRequest

        if not getattr(self, "_enable_card_update", True):
            logger.debug("bot=%s 卡片功能未启用", self.name)
            return False
        try:
            # 懒加载 card_1_0 SDK 客户端
            if self._card_client is None:
                self._card_client = card_client.Client(self._token._sdk_config)

            request = CloseTopCardRequest(
                out_track_id=card_instance_id,
            )

            def _call() -> bool:
                resp = self._card_client.close_top_card(request)
                return resp is not None and resp.status_code == 200

            return await asyncio.to_thread(_call)
        except Exception as exc:
            logger.warning(
                "close_card 失败 | bot=%s | %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )
            return False


__all__ = ["_CardCapabilityMixin"]
