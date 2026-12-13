"""Host-independent state and message handling for the forum monitor."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from html import unescape
from typing import Any
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit
from zoneinfo import ZoneInfo


BEIJING_TZ = ZoneInfo("Asia/Shanghai")
DEFAULT_URL = "https://pc.zx017.net/forum/publishDiscuss"
DEFAULT_CIRCLE = "实战教学"
LEGACY_ITEM_SELECTOR = (
    "[data-discuss-id], [data-discuss_id], [data-topic-id], "
    ".discuss_item, .discuss-item, .discuss_list > li, .discuss-list > li"
)
DEFAULT_ITEM_SELECTOR = (
    '.live_detail_list > li[class*="li_detail_cont_"], ' + LEGACY_ITEM_SELECTOR
)
MAX_HISTORY = 100
MAX_ITEMS = 2000
TRACKING_PARAMETERS = {"utm_source", "utm_medium", "utm_campaign", "from", "_"}
ATTACHMENT_HOSTS = {
    "pc.zx017.net", "cdncos.aigupiao.com", "cdn.aigupiao.com",
    "cdn1.aigupiao.com", "sr-img-upload-1251605428.cos.ap-shanghai.myqcloud.com",
    "img1-cdn-picsh.stock-ring.com",
}


class MonitorError(ValueError):
    """An actionable error whose text contains no server response or credentials."""


def normalize_cookie(value: Any) -> str:
    text = str(value or "").strip()
    if text.lower().startswith("cookie:"):
        text = text[7:].strip()
    parts = []
    for part in text.replace("\r", "").replace("\n", ";").split(";"):
        if "=" not in part:
            continue
        name, content = part.strip().split("=", 1)
        if name and content:
            parts.append(f"{name}={content}")
    return "; ".join(parts)


def validate_url(value: Any) -> str:
    url = str(value or DEFAULT_URL).strip()
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname != "pc.zx017.net"
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
        or not parsed.path.startswith("/forum/")
        or parsed.query
        or parsed.fragment
    ):
        raise MonitorError("监控地址须为 https://pc.zx017.net/forum/ 下不含查询参数的页面")
    return url


def source_key(url: str, selector: str, content_selector: str, circle: str = DEFAULT_CIRCLE) -> str:
    return hashlib.sha256(
        "\n".join((url, selector, content_selector, circle)).encode("utf-8")
    ).hexdigest()


def plain_text(value: Any, limit: int | None = None) -> str:
    text = unescape(str(value or "")).replace("\r\n", "\n")
    text = re.sub(r"[^\S\n]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:limit] if limit is not None else text


def safe_link(value: Any, base: str) -> str:
    """Keep site permalinks, without carrying credentials to a notification."""
    if not value:
        return ""
    parsed = urlsplit(urljoin(base, str(value)))
    if parsed.scheme != "https" or parsed.hostname != "pc.zx017.net":
        return ""
    if parsed.username or parsed.password:
        return ""
    query = [
        (key, content)
        for key, content in parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() not in TRACKING_PARAMETERS
        and key.lower() in {
            "id", "discuss_id", "discussid", "topic_id", "article_id", "forum_id",
            "_forum_id", "_msg_id",
        }
    ]
    return urlunsplit(("https", "pc.zx017.net", parsed.path, urlencode(query), ""))


def safe_image(value: Any, base: str) -> str:
    parsed = urlsplit(urljoin(base, str(value or "")))
    if (
        parsed.scheme not in ("http", "https") or parsed.hostname not in ATTACHMENT_HOSTS
        or parsed.username or parsed.password or parsed.port not in (None, 80, 443)
    ):
        return ""
    return urlunsplit(("https", parsed.hostname, parsed.path, parsed.query, ""))


def safe_document(value: Any, base: str, allow_candidate: bool = False) -> str:
    link = safe_image(value, base)
    parsed = urlsplit(link)
    if not link or (
        not allow_candidate
        and not re.search(
            r"\.pdf(?:$|[?#])",
            parsed.path + ("?" + parsed.query if parsed.query else ""),
            re.I,
        )
    ):
        return ""
    return link


def normalize_snapshot(
    payload: Any, url: str, newest_first: bool, circle_name: str = "",
) -> list[dict]:
    if not isinstance(payload, dict):
        raise MonitorError("未取得页面数据，请检查 MP 浏览器组件与网络")
    if payload.get("error"):
        errors = {
            "login": "网站登录已失效，请更新 Cookie 和 Authorization",
            "selector": "消息选择器无效，请检查 CSS 配置",
            "unrecognized": "未识别到消息列表，需核对登录态及消息条目 CSS",
            "overflow": "页面消息超过单次读取上限，未推进监控记录",
            "incomplete": "部分消息尚未加载完整，未推进监控记录",
            "circle": "未能切换并核验指定圈子，未读取其他圈子的消息",
            "browser": "MP 后台浏览器启动或页面读取失败，自动重试后仍未恢复，请稍后再试",
            "stopped": "插件配置已变更，本次页面读取已停止",
        }
        raise MonitorError(errors.get(payload["error"], "页面读取失败，未推进监控记录"))
    rows = payload.get("items")
    if not isinstance(rows, list) or (not rows and not payload.get("empty")):
        raise MonitorError("未识别到消息列表，未推进监控记录")
    if len(rows) > MAX_ITEMS:
        raise MonitorError("页面消息超过单次读取上限，未推进监控记录")
    items = []
    keys = set()
    for row in rows:
        if not isinstance(row, dict):
            raise MonitorError("消息条目格式异常，未推进监控记录")
        text = plain_text(row.get("text"))
        title = plain_text(row.get("title"), 200)
        if any(not safe_image(value, url) for value in (row.get("images") or [])):
            raise MonitorError("消息含未支持的图片地址，已保留监控记录，请核对图片 CDN")
        images = list(dict.fromkeys(
            link for value in (row.get("images") or [])
            if (link := safe_image(value, url))
        ))
        documents = []
        for value in (row.get("documents") or []):
            if isinstance(value, dict):
                document_url = safe_document(
                    value.get("url"), url, bool(value.get("is_pdf")),
                )
                document_name = plain_text(value.get("name"), 160)
            else:
                document_url = safe_document(value, url)
                document_name = ""
            if not document_url:
                raise MonitorError("消息含未支持的 PDF 地址，已保留监控记录，请核对文件 CDN")
            document_name = document_name or unquote(urlsplit(document_url).path.rsplit("/", 1)[-1])
            document_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", document_name)[:156]
            if not document_name.lower().endswith(".pdf"):
                document_name += ".pdf"
            documents.append({
                "url": document_url,
                "name": document_name or "document.pdf",
            })
        documents = list({item["url"]: item for item in documents}.values())
        if not text and not title and not images and not documents:
            raise MonitorError("发现空白消息条目，请核对消息正文 CSS")
        link = safe_link(row.get("link"), url)
        identity = plain_text(row.get("id"), 500) or link
        if not identity or (not row.get("id") and link == url):
            raise MonitorError("消息缺少稳定 ID 或详情链接，请核对消息条目 CSS")
        key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        if key in keys:
            continue
        keys.add(key)
        items.append({
            "key": key,
            "id": identity,
            "title": title,
            "text": text,
            "author": plain_text(row.get("author"), 100),
            "time": plain_text(row.get("time"), 100),
            "link": link or url,
            "images": images,
            "documents": documents,
            "document_ids": [document_key(file) for file in documents],
            "circle": circle_name,
        })
    if newest_first:
        items.reverse()
    return items


def new_state() -> dict:
    return {
        "initialized": False,
        "seen": [],
        "pending": [],
        "history": [],
        "last_check": "",
        "last_success": "",
        "last_error": "",
        "last_notice_at": 0,
        "document_sent": {},
        "image_sent": {},
        "holdings_portfolio": {},
        "holdings_images": {},
        "holdings_pending": [],
        "holdings_last_error": "",
    }


def stage_snapshot(
    state: dict, items: list[dict], send_existing: bool, backfill_since: str = "",
) -> int:
    """Persist every discovery before notification dispatch can begin."""
    seen = set(state["seen"])
    initial = not state["initialized"]
    count = 0
    for item in items:
        if item["key"] in seen:
            image_sent = state.setdefault("image_sent", {})
            if item["key"] not in image_sent:
                # Old releases stored only image counts. Preserve known baseline
                # posts, but let a previously delivered text-only post gain images.
                history = [
                    row for row in state["history"]
                    if row.get("link") == item.get("link") and not row.get("attachment_only")
                ]
                image_count = max((row.get("images", 0) for row in history), default=len(item.get("images", [])))
                image_sent[item["key"]] = [
                    image_key(image) for image in item.get("images", [])[:image_count]
                ]
            sent_images = set(image_sent[item["key"]])
            sent_images.update(state.get("image_reserved", {}).get(item["key"], []))
            missing_images = [
                image for image in item.get("images", []) if image_key(image) not in sent_images
            ]
            sent = set(state.setdefault("document_sent", {}).get(item["key"], []))
            sent.update(state.get("document_reserved", {}).get(item["key"], []))
            for history in state["history"]:
                if history.get("link") == item.get("link"):
                    sent.update(history.get("document_ids") or [])
            missing = [
                file for file in item.get("documents", [])
                if document_key(file) not in sent
            ]
            already_pending = any(
                pending.get("key") == item["key"] for pending in state["pending"]
            )
            if (missing or missing_images) and not already_pending:
                attachment = dict(item)
                attachment["attachment_only"] = True
                attachment["attachment_images"] = True
                attachment["next_part"] = len(notification_parts(item))
                attachment["images"] = missing_images
                attachment["image_ids"] = [image_key(image) for image in missing_images]
                attachment["next_image"] = 0
                attachment["documents"] = missing
                attachment["document_ids"] = [document_key(file) for file in missing]
                attachment["next_document"] = 0
                state["pending"].append(attachment)
                count += 1
            continue
        seen.add(item["key"])
        state["seen"].append(item["key"])
        item_time = item.get("time", "")
        has_date = bool(re.search(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", item_time))
        eligible_backfill = (
            not backfill_since or not has_date or item_time >= backfill_since
        )
        if not initial or (send_existing and eligible_backfill):
            state.setdefault("image_sent", {}).setdefault(item["key"], [])
            state["pending"].append(dict(item))
            count += 1
        else:
            state.setdefault("image_sent", {})[item["key"]] = [
                image_key(image) for image in item.get("images", [])
            ]
    state["initialized"] = True
    return count


def document_key(file: dict) -> str:
    # Signed URL query changes must not resend the same stored file.
    parsed = urlsplit(file["url"])
    return hashlib.sha256(
        f"{parsed.hostname}{parsed.path}".encode("utf-8")
    ).hexdigest()


def image_key(url: str) -> str:
    return document_key({"url": url})


def notification_parts(item: dict, limit: int = 3000) -> list[str]:
    """Use short plain-text chunks; do not silently truncate long posts."""
    fields = []
    if item.get("author"):
        fields.append(f"作者：{item['author']}")
    if item.get("time"):
        fields.append(f"时间：{item['time']}")
    if item.get("text"):
        fields.append(item["text"])
    fields.append(item["link"])
    text = "\n\n".join(fields)
    # Emoji consume two UTF-16 code units in Telegram's text length accounting.
    parts = []
    chunk = []
    size = 0
    for character in text:
        width = len(character.encode("utf-16-le")) // 2
        if size + width > limit:
            parts.append("".join(chunk))
            chunk = []
            size = 0
        chunk.append(character)
        size += width
    if chunk:
        parts.append("".join(chunk))
    return parts


def latest_item(items: list[dict]) -> dict:
    if not items:
        raise MonitorError("指定圈子暂无可发送的消息")
    # Site timestamps sort lexically after normalization; IDs break same-time ties.
    def order(item):
        stamp = item.get("time", "").replace("/", "-").replace("T", " ")
        match = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})?)", stamp)
        ids = re.findall(r"\d+", item.get("id", ""))
        return (match.group(1) if match else "", int(ids[-1]) if ids else 0)
    return max(items, key=order)


def beijing_now() -> str:
    return datetime.now(BEIJING_TZ).isoformat(timespec="seconds")


def beijing_time(value: Any) -> str:
    """Display stored UTC timestamps in Beijing time without changing history."""
    if not value:
        return ""
    try:
        stamp = datetime.fromisoformat(str(value))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(BEIJING_TZ).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return str(value)
