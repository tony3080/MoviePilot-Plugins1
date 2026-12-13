"""Telegram delivery with explicit API receipts and no credential logging."""

from __future__ import annotations

import re

from .core import MonitorError


def is_bot_token(value: str) -> bool:
    return bool(re.fullmatch(r"\d+:[A-Za-z0-9_-]{20,}", str(value or "").strip()))


class DirectTelegram:
    def __init__(self, token: str, chat_id: str, proxies=None):
        if not is_bot_token(token):
            raise MonitorError("独立 Bot Token 格式无效，请填写 BotFather 提供的 token")
        if not re.fullmatch(r"-?\d+", str(chat_id or "").strip()):
            raise MonitorError("独立 bot 需要接收人的数字 Chat ID，不能填写 Bot Token")
        self._token = token.strip()
        self._chat_id = str(chat_id).strip()
        self._proxies = proxies

    def _request(self, method: str, data: dict, files=None) -> dict:
        import requests

        try:
            # Keep credentials out of host HTTP helpers that may log full URLs.
            with requests.Session() as session:
                session.trust_env = False
                response = session.post(
                    f"https://api.telegram.org/bot{self._token}/{method}",
                    data=data,
                    files=files,
                    proxies=self._proxies,
                    timeout=(10, 45),
                    allow_redirects=False,
                )
                payload = response.json()
        except Exception:
            raise MonitorError(
                "Telegram 请求失败或超时，尚未确认送达，请检查 MP 代理和网络"
            ) from None
        if not isinstance(payload, dict):
            raise MonitorError("Telegram 返回无效响应，尚未确认送达")
        if not payload.get("ok"):
            code = payload.get("error_code") or response.status_code
            description = str(payload.get("description") or "").lower()
            if code == 400 and "chat not found" in description:
                raise MonitorError(
                    "Telegram 找不到接收会话（chat not found）：请先向新 bot 发送 /start；"
                    "若已开始，核对接收人的 Chat ID"
                )
            errors = {
                401: "独立 Bot Token 无效或已被撤销",
                403: "Telegram 拒绝发送，请先打开新 bot 点“开始”，并确认没有屏蔽它",
                400: "Telegram 拒绝消息，请核对 Chat ID、是否已向新 bot 发送 /start，以及图片格式",
                429: "Telegram 发送过于频繁，请稍后再试",
            }
            raise MonitorError(errors.get(code, "Telegram API 发送失败，尚未确认送达"))
        result = payload.get("result")
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("message_id"), int)
            or str((result.get("chat") or {}).get("id")) != self._chat_id
        ):
            raise MonitorError("Telegram 未返回匹配接收人的消息编号，尚未确认送达")
        return {
            "transport": "bot",
            "confirmed": True,
            "message_id": result["message_id"],
        }

    def send(self, title: str, text: str, link: str, image=None, document=None) -> dict:
        if image is not None:
            if not isinstance(image, bytes) or not image:
                raise MonitorError("原图读取失败，图片尚未提交")
            return self._request(
                "sendPhoto",
                {"chat_id": self._chat_id, "caption": f"{title}\n\n{text}"[:1000]},
                files={"photo": ("image", image)},
            )
        if document is not None:
            if (
                not isinstance(document, tuple) or len(document) != 2
                or not isinstance(document[0], str) or not isinstance(document[1], bytes)
                or not document[1]
            ):
                raise MonitorError("PDF 文件读取失败，尚未提交")
            return self._request(
                "sendDocument",
                {"chat_id": self._chat_id, "caption": f"{title}\n\n{text}"[:1000]},
                files={"document": (document[0], document[1], "application/pdf")},
            )
        body = f"{title}\n\n{text}"
        if link and link not in body:
            body += f"\n\n{link}"
        return self._request("sendMessage", {
            "chat_id": self._chat_id,
            "text": body,
            "link_preview_options": '{"is_disabled":true}',
        })
