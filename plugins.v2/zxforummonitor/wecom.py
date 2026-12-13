"""Independent WeCom application and group robot delivery."""

from __future__ import annotations

import base64
import hashlib
import re
import threading
import time
from urllib.parse import parse_qs, urlsplit

from .core import DEFAULT_URL, MonitorError, safe_image


API_URL = "https://qyapi.weixin.qq.com"


def split_utf8(text: str, limit: int) -> list[str]:
    parts, chunk, size = [], [], 0
    for char in text:
        width = len(char.encode("utf-8"))
        if size + width > limit:
            parts.append("".join(chunk))
            chunk, size = [], 0
        chunk.append(char)
        size += width
    if chunk:
        parts.append("".join(chunk))
    return parts or [""]


def text_parts(title: str, text: str, link: str) -> list[str]:
    # Reserve room for the heading on every part, measured in UTF-8 bytes.
    heading = split_utf8(title, 512)[0]
    body = text
    if link and link not in body:
        body += f"\n\n{link}"
    limit = 2048
    prefix = f"{heading}\n\n" if heading else ""
    return [prefix + part for part in split_utf8(body, limit - len(prefix.encode("utf-8")))]


class DirectWeCom:
    def __init__(self, config: dict):
        self.mode = config.get("wecom_mode", "app")
        self.base = str(config.get("wecom_api_url") or API_URL).strip().rstrip("/")
        self.corp = str(config.get("wecom_corp_id") or "").strip()
        self.secret = str(config.get("wecom_secret") or "").strip()
        self.agent = str(config.get("wecom_agent_id") or "").strip()
        self.user = str(config.get("wecom_to_user") or "").strip()
        self.key = ""
        if self.mode == "app":
            try:
                parsed = urlsplit(self.base)
                valid = (
                    parsed.scheme in ("http", "https") and parsed.hostname
                    and not (parsed.username or parsed.password or parsed.query or parsed.fragment)
                )
                parsed.port
            except ValueError:
                valid = False
            if not valid:
                raise MonitorError("企业微信消息代理地址需为 HTTP 或 HTTPS 地址，不能包含账号、查询参数或片段")
            if not self.corp or not self.secret or not self.agent.isdecimal() or not self.user:
                raise MonitorError("请填写企业微信 Corp ID、应用 Secret、数字 Agent ID 和接收成员 User ID")
            if int(self.agent) <= 0:
                raise MonitorError("企业微信 Agent ID 必须为正整数")
        elif self.mode == "robot":
            webhook = urlsplit(str(config.get("wecom_webhook") or "").strip())
            keys = parse_qs(webhook.query).get("key", [])
            if (
                webhook.scheme != "https" or webhook.netloc != "qyapi.weixin.qq.com"
                or webhook.path != "/cgi-bin/webhook/send" or webhook.fragment
                or len(keys) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]+", keys[0])
            ):
                raise MonitorError("请填写企业微信群机器人的完整 Webhook 地址")
            self.base, self.key = API_URL, keys[0]
        else:
            raise MonitorError("请选择企业微信自建应用或群机器人")
        self._token, self._expires = "", 0
        self._lock = threading.Lock()

    def _http(self, method: str, path: str, **kwargs) -> dict:
        import requests

        stage = {
            "/cgi-bin/gettoken": "获取访问令牌",
            "/cgi-bin/message/send": "发送消息",
            "/cgi-bin/webhook/send": "发送群消息",
            "/cgi-bin/media/upload": "上传附件",
            "/cgi-bin/webhook/upload_media": "上传群附件",
        }.get(path, "请求接口")
        try:
            with requests.Session() as session:
                session.trust_env = False
                response = session.request(
                    method, self.base + path, timeout=(10, 45),
                    allow_redirects=False, **kwargs,
                )
                if response.status_code == 413:
                    raise MonitorError(
                        f"企业微信{stage}失败（HTTP 413）：消息代理拒绝过大的请求，请调整中转的上传大小限制"
                    )
                if path in ("/cgi-bin/media/upload", "/cgi-bin/webhook/upload_media") and response.status_code in (404, 405):
                    raise MonitorError(
                        f"企业微信消息代理不支持附件上传接口（HTTP {response.status_code}）；"
                        "请补齐或更换支持 /cgi-bin/media/upload 的中转，原图和 PDF 尚未发送"
                    )
                if isinstance(response.status_code, int) and not 200 <= response.status_code < 300:
                    raise MonitorError(f"企业微信{stage}失败（HTTP {response.status_code}），请检查消息代理服务")
                response.raise_for_status()
                try:
                    payload = response.json()
                except ValueError:
                    raise MonitorError(f"企业微信{stage}返回的内容不是 JSON，请检查消息代理服务") from None
            if not isinstance(payload, dict) or not isinstance(payload.get("errcode"), int):
                raise MonitorError(f"企业微信{stage}返回的内容缺少有效 errcode，请检查消息代理接口兼容性")
            return payload
        except MonitorError:
            raise
        except Exception as error:
            # Exceptions and errmsg may contain access tokens or private IDs.
            kind = type(error).__name__
            reason = (
                "连接或读取超时" if "Timeout" in kind else
                "TLS 连接失败" if kind == "SSLError" else
                "无法连接消息代理" if kind in ("ConnectionError", "ProxyError") else
                "网络请求失败"
            )
            raise MonitorError(f"企业微信{stage}失败：{reason}，请检查 MP 网络及消息代理服务") from None

    @staticmethod
    def _check(payload: dict) -> dict:
        code = payload["errcode"]
        if code:
            messages = {
                40013: "企业微信 Corp ID 无效",
                40001: "企业微信应用 Secret 无效",
                40014: "企业微信访问令牌无效",
                42001: "企业微信访问令牌已过期",
                60020: "请在企业微信应用后台配置 MP 出口的可信 IP",
                60011: "接收成员不在企业微信应用可见范围内",
                81013: "接收成员不在企业微信应用可见范围内",
                45009: "企业微信发送频率受限，请稍后重试",
                93000: "企业微信群机器人 Webhook 已失效",
            }
            raise MonitorError(messages.get(code, f"企业微信拒绝请求（错误码 {code}），请核对应用及接收人配置"))
        if any(payload.get(key) for key in ("invaliduser", "invalidparty", "invalidtag", "unlicenseduser")):
            raise MonitorError("企业微信存在无效或无权限的接收成员，请核对 User ID、应用可见范围及接口许可")
        return payload

    def _access_token(self, rejected: str = "") -> str:
        with self._lock:
            if self._token and time.monotonic() < self._expires and self._token != rejected:
                return self._token
            payload = self._check(self._http(
                "GET", "/cgi-bin/gettoken",
                params={"corpid": self.corp, "corpsecret": self.secret},
            ))
            token = payload.get("access_token")
            try:
                expires = int(payload["expires_in"])
                if not isinstance(token, str) or not token or expires <= 0:
                    raise ValueError()
            except (ValueError, TypeError, KeyError):
                raise MonitorError("企业微信未返回有效访问令牌") from None
            self._token = token
            self._expires = time.monotonic() + max(1, expires - 120)
            return token

    def _request(self, path: str, *, params=None, **kwargs) -> dict:
        params = dict(params or {})
        if self.mode == "robot":
            params["key"] = self.key
            return self._check(self._http("POST", path, params=params, **kwargs))
        token = self._access_token()
        for attempt in range(2):
            params["access_token"] = token
            payload = self._http("POST", path, params=params, **kwargs)
            if payload["errcode"] in (40014, 42001) and attempt == 0:
                token = self._access_token(rejected=token)
                continue
            return self._check(payload)
        raise MonitorError("企业微信访问令牌刷新失败")

    def send(self, title: str, text: str, link: str, image=None, document=None) -> dict:
        if image is not None and (not isinstance(image, bytes) or len(image) <= 5):
            raise MonitorError("企业微信原图读取失败")
        if document is not None and (
            not isinstance(document, tuple) or len(document) != 2
            or not isinstance(document[0], str) or not isinstance(document[1], bytes)
            or len(document[1]) <= 5
        ):
            raise MonitorError("企业微信 PDF 文件读取失败")
        if image is not None or document is not None:
            content = image if image is not None else document[1]
            image_limit = (2 if self.mode == "robot" else 10) * 1024 * 1024
            # Unsupported/large images are sent as original files instead.
            picture = image is not None and len(content) <= image_limit and (
                content.startswith(b"\x89PNG\r\n\x1a\n") or content.startswith(b"\xff\xd8\xff")
            )
            media_type = "image" if picture else "file"
            if len(content) > 20 * 1024 * 1024:
                raise MonitorError("企业微信附件超过 20 MB，保留待发送")
            if self.mode == "robot" and picture:
                body = {"msgtype": "image", "image": {
                    "base64": base64.b64encode(content).decode("ascii"),
                    "md5": hashlib.md5(content).hexdigest(),
                }}
            else:
                name = document[0] if document is not None else (
                    "image.png" if content.startswith(b"\x89PNG") else "image.jpg"
                )
                name = name.replace("\\", "/").rsplit("/", 1)[-1].replace("\r", "").replace("\n", "")
                path = "/cgi-bin/webhook/upload_media" if self.mode == "robot" else "/cgi-bin/media/upload"
                uploaded = self._request(
                    path, params={"type": media_type},
                    files={"media": (name, content, "application/octet-stream")},
                )
                media_id = uploaded.get("media_id")
                if not isinstance(media_id, str) or not media_id:
                    raise MonitorError("企业微信未返回附件素材编号，尚未发送")
                body = {"msgtype": media_type, media_type: {"media_id": media_id}}
            return self._send(body)
        chunks = text_parts(title, text, link)
        if len(chunks) != 1:
            raise MonitorError("企业微信正文需先分段，保留待发送")
        return self._send({"msgtype": "text", "text": {"content": chunks[0]}})

    def send_image_card(self, title: str, text: str, link: str, image_url: str) -> dict:
        image_url = safe_image(image_url, DEFAULT_URL)
        if not image_url or len(image_url.encode("utf-8")) > 2048:
            raise MonitorError("企业微信图文卡片的原图地址无效或过长，图片尚未发送")
        article = {
            "title": split_utf8(title or "论坛图片", 128)[0],
            "description": split_utf8(text + "\n点击查看原图", 512)[0],
            "url": image_url, "picurl": image_url,
        }
        receipt = self._send({"msgtype": "news", "news": {"articles": [article]}})
        return {**receipt, "image_delivery": "news", "display_confirmed": False}

    def _send(self, body: dict) -> dict:
        if self.mode == "app":
            body.update(touser=self.user, agentid=int(self.agent))
        path = "/cgi-bin/webhook/send" if self.mode == "robot" else "/cgi-bin/message/send"
        payload = self._request(path, json=body)
        if self.mode == "app" and (not isinstance(payload.get("msgid"), str) or not payload["msgid"]):
            raise MonitorError("企业微信未返回消息编号，尚未确认接受发送")
        return {
            "transport": "wecom", "confirmed": True,
            "message_id": payload.get("msgid"), "accepted": True,
        }
