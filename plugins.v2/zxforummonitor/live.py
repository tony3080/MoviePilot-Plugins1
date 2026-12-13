"""Read-only site API and desktop notification protocol."""

from __future__ import annotations

import json
import re
import time
from html.parser import HTMLParser

from .core import MonitorError, normalize_snapshot, validate_url


METHODS = {"realtime": "实时监听", "fast": "快速接口"}
PUBLISH_KINDS = {"forum_article_publish", "forum_bubble_by_file"}


class ContentParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text = []
        self.images = []
        self.files = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style"):
            self.hidden += 1
        if self.hidden:
            return
        if tag in ("br", "p", "div", "li"):
            self.text.append("\n")
        if tag == "img":
            image = attrs.get("data-original") or attrs.get("data-src") or attrs.get("src")
            if image:
                self.images.append(image)
        link = attrs.get("data-link") or attrs.get("data-file-url") or attrs.get("href", "")
        name = attrs.get("data-name") or attrs.get("download", "")
        if link and (
            attrs.get("data-type", "").lower() == "pdf"
            or re.search(r"\.pdf(?:[?#]|$)", link, re.I)
            or name.lower().endswith(".pdf")
        ):
            self.files.append({"url": link, "name": name, "is_pdf": True})

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1
        if not self.hidden and tag in ("p", "div", "li"):
            self.text.append("\n")

    def handle_data(self, value):
        if not self.hidden:
            self.text.append(value)


def api_items(payload, circle_id, circle_name, url):
    if not isinstance(payload, dict) or payload.get("status") != "success":
        raise MonitorError("消息接口登录或读取失败，未推进监控记录")
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("list"), list):
        raise MonitorError("消息接口格式变化，未推进监控记录")
    forum = data.get("forum_info") or {}
    if str(forum.get("id")) != str(circle_id) or str(forum.get("name", "")).strip() != circle_name:
        raise MonitorError("消息接口返回了其他圈子，已停止处理")
    rows = []
    for row in data["list"]:
        if not isinstance(row, dict) or str(row.get("forum_id")) != str(circle_id):
            raise MonitorError("消息接口包含其他圈子内容，已停止处理")
        if not str(row.get("id", "")).isdigit() or str(row.get("can_read")) != "1":
            raise MonitorError("消息接口包含不可读取的帖子，未推进监控记录")
        parser = ContentParser()
        parser.feed(str(row.get("content") or ""))
        parser.close()
        images = row.get("image") or []
        files = row.get("file") or []
        if not isinstance(images, list) or any(not isinstance(image, str) for image in images):
            raise MonitorError("消息图片格式变化，未推进监控记录")
        if not isinstance(files, list) or any(not isinstance(file, dict) for file in files):
            raise MonitorError("消息附件格式变化，未推进监控记录")
        documents = parser.files + [
            {"url": file.get("link"), "name": file.get("name"), "is_pdf": True}
            for file in files
            if str(file.get("type", "")).lower() == "pdf"
            or str(file.get("name", "")).lower().endswith(".pdf")
        ]
        rows.append({
            "id": f"zxpost:{circle_id}:{row['id']}",
            "title": row.get("title") or "",
            "text": "".join(parser.text).strip(),
            "author": row.get("nick_name") or row.get("nickname") or "",
            "time": row.get("create_at_time_stamp") or "",
            "link": f"{url}?_forum_id={circle_id}&_msg_id={row['id']}",
            "images": list(dict.fromkeys(images + parser.images)),
            "documents": documents,
        })
    items = normalize_snapshot({"items": rows, "empty": not rows}, url, False, circle_name)
    return sorted(items, key=lambda item: (item["time"], int(item["id"].rsplit(":", 1)[-1])))


def parse_event(frame, circles):
    """Ignore acknowledgements, heartbeats, private messages and other circles."""
    try:
        if isinstance(frame, bytes):
            frame = frame.decode("utf-8")
        if frame.lower() in ("pong", "success"):
            return None
        event = json.loads(frame)
        if not isinstance(event, dict) or event.get("kind") not in PUBLISH_KINDS:
            return None
        data = event.get("data")
        if not isinstance(data, dict):
            return None
        circle_id = str(data.get("forum_id", ""))
        name = next((name for name, identity in circles.items() if str(identity) == circle_id), None)
        if not name:
            return None
        post_id = str(data.get("msg_id") or (data.get("article_detail") or {}).get("id") or "")
        if not post_id.isdigit():
            return None
        return {"circle": name, "circle_id": circle_id, "post_id": post_id, "kind": event["kind"]}
    except (ValueError, TypeError, UnicodeError, AttributeError):
        return None


class ForumClient:
    def __init__(self, config):
        import requests

        validate_url(config["url"])
        self.config = config
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0",
            "Origin": "https://pc.zx017.net",
            "Referer": config["url"],
        })
        self.authorization = ""
        self.refreshed_at = 0

    def close(self):
        self.session.close()

    def refresh(self):
        try:
            response = self.session.get(
                "https://pc.zx017.net/refreshToken",
                headers={"Cookie": self.config["cookie"], "X-Requested-With": "XMLHttpRequest"},
                timeout=(8, 15), allow_redirects=False,
            )
            response.raise_for_status()
            payload = response.json()
            data = payload.get("data") or {}
            token = data.get("access_token")
            if payload.get("status") != "success" or not isinstance(token, str) or not token:
                raise ValueError()
            self.authorization = f"{data.get('token_type') or 'Bearer'} {token}"
            self.refreshed_at = time.monotonic()
        except Exception:
            raise MonitorError("网站登录凭据刷新失败，请核对 Cookie") from None

    def discover_circles(self, names):
        try:
            response = self.session.get(
                self.config["url"], headers={"Cookie": self.config["cookie"]},
                timeout=(8, 15), allow_redirects=False,
            )
            response.raise_for_status()
            match = re.search(r"window\.forum_select_join\s*=\s*", response.text)
            if not match:
                raise ValueError()
            rows, _ = json.JSONDecoder().raw_decode(response.text[match.end():])
            circles = {
                name: str(next(row["id"] for row in rows if str(row.get("name", "")).strip() == name))
                for name in names
            }
            if any(not identity.isdigit() for identity in circles.values()):
                raise ValueError()
            return circles
        except Exception:
            raise MonitorError("无法从已登录页面核验监控圈子，请核对 Cookie 和圈子名称") from None

    def snapshot(self, circle_id, circle_name, known=None, required_id=None):
        if not self.authorization or time.monotonic() - self.refreshed_at > 1800:
            self.refresh()
        position = 0
        rows = {}
        visited = set()
        # Read through to a known non-pinned post; do not skip a busy interval.
        for _ in range(40):
            payload = self._page(circle_id, position)
            items = api_items(payload, circle_id, circle_name, self.config["url"])
            rows.update({item["key"]: item for item in items})
            if required_id and any(item["id"].rsplit(":", 1)[-1] == required_id for item in items):
                break
            source_rows = payload["data"]["list"]
            boundary = any(
                item["key"] in (known or set())
                and not source.get("is_top")
                for item in items for source in source_rows
                if str(source.get("id")) == item["id"].rsplit(":", 1)[-1]
            )
            next_position = payload["data"].get("next_start_position")
            if not required_id and (known is None or boundary):
                break
            if not items or not next_position or next_position in visited:
                break
            visited.add(next_position)
            position = next_position
        else:
            raise MonitorError("消息接口分页超过单次上限，未推进监控记录")
        values = sorted(rows.values(), key=lambda item: (item["time"], int(item["id"].rsplit(":", 1)[-1])))
        if required_id:
            values = [item for item in values if item["id"].rsplit(":", 1)[-1] == required_id]
            if not values:
                raise MonitorError("实时事件对应的帖子尚未能从接口完整读取，已保留事件重试")
        return values

    def _page(self, circle_id, position):
        for attempt in range(2):
            try:
                response = self.session.post(
                    "https://api.zx017.net/v1/forum/forumListAll",
                    data={
                        "forum_id": circle_id, "start_position": position,
                        "num": 50, "number": 50, "source": "pc",
                        "request_method": "post", "Authorization": self.authorization,
                    },
                    timeout=(8, 15), allow_redirects=False,
                )
                response.raise_for_status()
                payload = response.json()
                if isinstance(payload, dict) and payload.get("status") == "success":
                    return payload
                if attempt == 0:
                    self.refresh()
                    continue
                raise ValueError()
            except MonitorError:
                raise
            except Exception:
                raise MonitorError("消息接口请求失败，保留记录并稍后重试") from None
        raise MonitorError("消息接口请求失败，保留记录并稍后重试")
