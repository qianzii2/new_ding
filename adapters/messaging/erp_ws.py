# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ERP WS Peer - 主动连接外部 ERP 发送消息.

B.5 重构: ErpInstance 只实现 CoreChannel (send_text/send_image/send_file/stop).
其他 Capability 通过 has_capability() 检查返回 False, stub 方法保留用于测试兼容.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import websockets

from corepkg.runtime.capabilities import has_capability
from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class _ErpInstance:
    """Erp peer: 用 ws client 发, 收消息由 ErpClientSource 负责.

    B.5 重构后: CoreChannel 方法实现完整,
    其他 Capability stub 方法保留用于测试兼容, 内部统一走 has_capability() 检查.
    """

    name: str = ""

    def __init__(
        self,
        *,
        name: str,
        ws_url: str,
        default_message_type: str = "erp.reply",
    ) -> None:
        self.name = name
        self._ws_url = ws_url
        self._default_message_type = default_message_type
        self._ws: Any = None
        self._send_lock = asyncio.Lock()

    async def connect(self) -> None:
        """连接 ERP ws..

        警告: 此方法仅用于单元测试 + 手工调试,生产代码不应调用.

        生产路径里, ``ErpClientSource``(主动连)直接用 ``websockets.connect``
        自管理 ws 连接,绕开本实例; ``ErpServerSource``(被动接)走 FastAPI 路由,
        也不会调用本方法.
        """
        try:
            self._ws = await websockets.connect(self._ws_url)
        except Exception as exc:
            logger.warning("erp=%s 连接失败 | %s: %s", self.name, type(exc).__name__, exc)
            raise

    # ============================================================
    # CoreChannel 实现
    # ============================================================

    async def send_text(
        self,
        content: str,
        *,
        at: list[str] | None = None,
        is_at_all: bool = False,
        message_type: str | None = None,
    ) -> bool:
        """发送文本消息.

        Args:
            content: 消息内容.
            at: 未使用(保留接口兼容性).
            is_at_all: 未使用(保留接口兼容性).
            message_type: 消息类型.

        Returns:
            bool: 发送是否成功.
        """
        if self._ws is None:
            logger.warning("erp=%s 未连接", self.name)
            return False
        msg_type = message_type or self._default_message_type
        payload = {"content": content, "sender": self.name, "message_type": msg_type}
        async with self._send_lock:
            try:
                data = json.dumps({
                    "type": msg_type,
                    "payload": payload,
                    "source": "app",
                })
                send = getattr(self._ws, "send", None) or self._ws.do_send
                await send(data)
            except Exception as exc:
                logger.warning(
                    "erp 发送失败 | peer=%s | %s: %s",
                    self.name,
                    type(exc).__name__,
                    exc,
                )
                return False
            return True

    async def send_image(self, path_or_url: str, *, message_type: str | None = None) -> bool:
        """发送图片.

        P0-11 fix: 显式抛 NotImplementedError, 让调用方立刻发现 ERP 通道暂未实现图片上传.

        Raises:
            NotImplementedError: 始终.

        Returns:
            bool: 永不返回 (raise 终止). 类型注解保留为 bool 以满足 Protocol.
        """
        msg = (
            "ErpWsInstance.send_image 未实现: ERP WebSocket 协议不支持二进制"
            "图片上传. 请改用 send_text 描述图片, 或在协议层扩展."
        )
        raise NotImplementedError(msg)

    async def send_file(self, path: str, *, message_type: str | None = None) -> bool:
        """发送文件.

        P0-11 fix: 显式抛 NotImplementedError.

        Raises:
            NotImplementedError: 始终.

        Returns:
            bool: 永不返回 (raise 终止). 类型注解保留以满足 Protocol.
        """
        msg = (
            "ErpWsInstance.send_file 未实现: ERP WebSocket 协议不支持二进制"
            "文件上传. 请改用 send_text 描述文件, 或在协议层扩展."
        )
        raise NotImplementedError(msg)

    async def stop(self) -> None:
        """停止并关闭 WebSocket 连接."""
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception as exc:
                logger.debug("erp=%s 关闭连接异常 | %s: %s", self.name, type(exc).__name__, exc)
            self._ws = None

    # ============================================================
    # Capability stub 方法 (保留用于测试兼容, B.5 后统一走 has_capability)
    # send_ding / send_card / query_read_status / recall_message 等
    # 不再是 NotImplemented 桩, 而是实际返回 False/None
    # (与 has_capability(ErpInstance, XxxCapability) == False 一致)
    # ============================================================

    async def send_ding(
        self,
        receivers: list[str],
        content: str,
        *,
        remind_type: int = 1,
        call_voice: bool = False,
    ) -> str | None:
        """发送 Ding 强提醒. ERP 不支持, 始终返回 None."""
        logger.debug("ErpInstance.send_ding 不支持 | erp=%s", self.name)
        return None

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
    ) -> str | None:
        """发送交互卡片. ERP 不支持, 始终返回 None."""
        logger.debug("ErpInstance.send_card 不支持 | erp=%s", self.name)
        return None

    async def query_read_status(
        self,
        process_query_key: str,
        *,
        window: str | None = None,
    ) -> Any:
        """查询消息已读状态. ERP 不支持, 始终返回 None."""
        logger.debug("ErpInstance.query_read_status 不支持 | erp=%s", self.name)
        return None

    async def recall_message(
        self,
        message_id: str,
        *,
        msg_type: str = "sampleText",
        window: str | None = None,
    ) -> bool:
        """撤回消息. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.recall_message 不支持 | erp=%s", self.name)
        return False

    async def update_card(
        self,
        card_instance_id: str,
        card_data: dict[str, Any],
        *,
        callback_route_key: str = "",
    ) -> bool:
        """更新卡片. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.update_card 不支持 | erp=%s", self.name)
        return False

    async def close_card(
        self,
        card_instance_id: str,
        *,
        callback_route_key: str = "",
    ) -> bool:
        """关闭卡片. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.close_card 不支持 | erp=%s", self.name)
        return False

    async def download_file(
        self,
        message_id: str,
        *,
        save_path: str | None = None,
    ) -> bytes | None:
        """下载文件. ERP 不支持, 始终返回 None."""
        logger.debug("ErpInstance.download_file 不支持 | erp=%s", self.name)
        return None

    async def recall_ding(
        self,
        ding_id: str,
    ) -> bool:
        """撤回钉提醒. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.recall_ding 不支持 | erp=%s", self.name)
        return False

    async def query_private_chat(
        self,
        open_conversation_id: str,
        *,
        cursor: int = 0,
        size: int = 20,
    ) -> dict[str, Any] | None:
        """查询私聊消息历史. ERP 不支持, 始终返回 None."""
        logger.debug("ErpInstance.query_private_chat 不支持 | erp=%s", self.name)
        return None

    # ============================================================
    # 批量操作 (ERP 不支持)
    # ============================================================

    async def batch_send_oto(
        self,
        user_ids: list[str],
        msg_key: str,
        msg_param: str,
    ) -> bool:
        """批量发送单聊消息. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.batch_send_oto 不支持 | erp=%s", self.name)
        return False

    async def batch_recall_group(
        self,
        open_conversation_id: str,
        process_query_keys: list[str],
        chatbot_id: str = "",
    ) -> bool:
        """批量撤回群消息. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.batch_recall_group 不支持 | erp=%s", self.name)
        return False

    async def batch_recall_oto(
        self,
        process_query_keys: list[str],
    ) -> bool:
        """批量撤回单聊消息. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.batch_recall_oto 不支持 | erp=%s", self.name)
        return False

    # ============================================================
    # 表情互动 (ERP 不支持)
    # ============================================================

    async def reply_emotion(
        self,
        open_msg_id: str,
        open_conversation_id: str,
        emotion_type: str,
        emotion_name: str = "",
        text_emotion: dict[str, Any] | None = None,
    ) -> bool:
        """回复表情. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.reply_emotion 不支持 | erp=%s", self.name)
        return False

    async def recall_emotion(
        self,
        open_msg_id: str,
        open_conversation_id: str,
        emotion_type: str,
        emotion_name: str = "",
        text_emotion: dict[str, Any] | None = None,
    ) -> bool:
        """撤回表情. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.recall_emotion 不支持 | erp=%s", self.name)
        return False

    # ============================================================
    # AI 技能 (ERP 不支持)
    # ============================================================

    async def execute_ai_skill(
        self,
        skill_id: str,
        input_data: dict[str, Any] | None = None,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """执行 AI 技能. ERP 不支持, 始终返回 None."""
        logger.debug("ErpInstance.execute_ai_skill 不支持 | erp=%s", self.name)
        return None

    # ============================================================
    # 插件管理 (ERP 不支持)
    # ============================================================

    async def set_robot_plugin(
        self,
        plugin_info_list: list[dict[str, Any]],
    ) -> bool:
        """设置插件. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.set_robot_plugin 不支持 | erp=%s", self.name)
        return False

    async def query_robot_plugin(
        self,
    ) -> list[dict[str, Any]] | None:
        """查询插件. ERP 不支持, 始终返回 None."""
        logger.debug("ErpInstance.query_robot_plugin 不支持 | erp=%s", self.name)
        return None

    async def clear_robot_plugin(
        self,
    ) -> bool:
        """清除插件. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.clear_robot_plugin 不支持 | erp=%s", self.name)
        return False

    # ============================================================
    # 群机器人管理 (ERP 不支持)
    # ============================================================

    async def add_robot_to_group(
        self,
        open_conversation_id: str,
    ) -> bool:
        """添加机器人到群. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.add_robot_to_group 不支持 | erp=%s", self.name)
        return False

    async def get_bot_list_in_group(
        self,
        open_conversation_id: str,
    ) -> list[dict[str, Any]] | None:
        """查询群机器人列表. ERP 不支持, 始终返回 None."""
        logger.debug("ErpInstance.get_bot_list_in_group 不支持 | erp=%s", self.name)
        return None

    async def query_bot_instance_in_group(
        self,
        *,
        page_number: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any] | None:
        """查询机器人所在群. ERP 不支持, 始终返回 None."""
        logger.debug("ErpInstance.query_bot_instance_in_group 不支持 | erp=%s", self.name)
        return None

    async def manage_single_chat_status(
        self,
        status: str,
    ) -> bool:
        """管理单聊状态. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.manage_single_chat_status 不支持 | erp=%s", self.name)
        return False

    # ============================================================
    # Ding 关联 (ERP 不支持)
    # ============================================================

    async def send_ding_message(
        self,
        ding_template_id: str,
        receiver_user_id_list: list[str],
        *,
        open_conversation_id: str = "",
        content_params: dict[str, Any] | None = None,
    ) -> bool:
        """发送 Ding 关联消息. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.send_ding_message 不支持 | erp=%s", self.name)
        return False

    async def query_ding_read_status(
        self,
        open_ding_id: str,
    ) -> dict[str, Any] | None:
        """查询 Ding 已读状态. ERP 不支持, 始终返回 None."""
        logger.debug("ErpInstance.query_ding_read_status 不支持 | erp=%s", self.name)
        return None

    # ============================================================
    # 卡片高级操作 (ERP 不支持)
    # ============================================================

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
        """流式更新卡片. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.streaming_update_card 不支持 | erp=%s", self.name)
        return False

    async def register_card_callback(
        self,
        callback_url: str,
        callback_route_key: str,
        api_secret: str = "",
        *,
        force_update: bool = False,
    ) -> bool:
        """注册卡片回调. ERP 不支持, 始终返回 False."""
        logger.debug("ErpInstance.register_card_callback 不支持 | erp=%s", self.name)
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
        """创建并发送卡片. ERP 不支持, 始终返回 None."""
        logger.debug("ErpInstance.create_and_deliver_card 不支持 | erp=%s", self.name)
        return None

    async def list_card_templates(
        self,
        template_ids: list[str] | None = None,
    ) -> list[dict[str, Any]] | None:
        """列出卡片模板. ERP 不支持, 始终返回 None."""
        logger.debug("ErpInstance.list_card_templates 不支持 | erp=%s", self.name)
        return None

    async def get_card_template(
        self,
        template_id: str,
    ) -> dict[str, Any] | None:
        """查询卡片模板. ERP 不支持, 始终返回 None."""
        logger.debug("ErpInstance.get_card_template 不支持 | erp=%s", self.name)
        return None


ErpInstance = _ErpInstance


__all__ = ["ErpInstance"]
