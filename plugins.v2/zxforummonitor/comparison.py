"""Durable real-time monitoring with standby checks and an optional comparison trial."""

from __future__ import annotations

import copy
import importlib.util
import json
import statistics
import threading
import time
from datetime import datetime
from urllib.parse import urlencode

from app.log import logger

from .core import BEIJING_TZ, MonitorError, beijing_now, document_key, image_key, new_state, stage_snapshot
from .live import ForumClient, METHODS, parse_event


DATA_KEY = "delivery_comparison"


def stamp(seconds):
    return datetime.fromtimestamp(seconds, BEIJING_TZ).isoformat(timespec="milliseconds")


def new_trial(run_id, names, interval, now=None):
    now = time.time() if now is None else now
    return {
        "run_id": run_id, "phase": "starting", "started_at": now, "ends_at": now + 86400,
        "interval": interval, "names": names, "circles": {}, "sources": {},
        "events": [], "records": {}, "report_sent": False, "startup_sent": False,
        "stats": {
            method: {
                "attempts": 0, "successes": 0, "failures": 0, "delivery_failures": 0,
                "last_error": "", "last_success": "", "connections": 0, "disconnects": 0,
                "connected": False, "subscribed": False, "connected_seconds": 0,
                "events": 0, "frames": 0, "last_frame_at": "",
            } for method in METHODS
        },
    }


def trial_summary(state):
    if state.get("delivery_mode") == "realtime":
        rt = state.get("stats", {}).get("realtime", {})
        fast = state.get("stats", {}).get("fast", {})
        return "\n".join([
            "持续实时监听转发；快速接口仅备用检查，不发送通知。",
            f"监控圈子：{'、'.join(state.get('names', []))}",
            f"备用接口：每 {state.get('interval', 10)} 秒检查一次",
            f"实时事件：{rt.get('events', 0)}；连接建立/断开："
            f"{rt.get('connections', 0)}/{rt.get('disconnects', 0)}",
            f"备用检查成功/失败：{fast.get('successes', 0)}/{fast.get('failures', 0)}",
        ])
    records = list(state.get("records", {}).values())
    by_source = {
        method: [row for row in records if method in row.get("observed", {})]
        for method in METHODS
    }
    both = [row for row in records if all(method in row.get("observed", {}) for method in METHODS)]
    leads = [
        row["observed"]["fast"] - row["observed"]["realtime"]
        for row in both
    ]
    realtime = state.get("stats", {}).get("realtime", {})
    elapsed = max(0, min(time.time(), state.get("finished_at", state.get("ends_at", time.time())))
                  - state.get("started_at", time.time()))
    text = [
        f"试验开始：{stamp(state['started_at'])}",
        f"试验结束：{stamp(state.get('finished_at', state['ends_at']))}",
        f"监控圈子：{'、'.join(state.get('names', []))}",
        f"快速接口：每 {state.get('interval', 10)} 秒检查一次",
        f"实际新帖样本：{len(records)} 条；两路均发现：{len(both)} 条",
    ]
    for method, label in METHODS.items():
        stats = state.get("stats", {}).get(method, {})
        confirmed = sum(bool(row.get("confirmed", {}).get(method)) for row in by_source[method])
        only = len(by_source[method]) - len(both)
        text.append(f"{label}：发现 {len(by_source[method])} 条，独有 {only} 条，推送接口确认完成 {confirmed} 条")
        if method == "fast":
            text.append(
                f"接口检查成功/失败：{stats.get('successes', 0)}/{stats.get('failures', 0)}；"
                f"发送失败重试：{stats.get('delivery_failures', 0)}"
            )
    text.append(
        f"实时连接建立 {realtime.get('connections', 0)} 次，断开 {realtime.get('disconnects', 0)} 次，"
        f"在线 {realtime.get('connected_seconds', 0):.0f}/{elapsed:.0f} 秒；"
        f"有效新帖/附件事件 {realtime.get('events', 0)} 次"
    )
    if leads:
        text.append(
            f"按发现时间比较：实时先到 {sum(value > 0 for value in leads)} 条，"
            f"接口先到 {sum(value < 0 for value in leads)} 条；"
            f"实时相对接口平均提前 {statistics.mean(leads):.3f} 秒，"
            f"中位数 {statistics.median(leads):.3f} 秒（负数表示接口更快）"
        )
        text.append("样本只覆盖本次试验；发现时间与推送完成时间分别记录，发送排队不计入检测速度。")
    else:
        text.append("暂无两路均收到的实际新帖，不能判断速度优劣。连接成功和通道测试不算新帖推送成功。")
    if records and not by_source["realtime"]:
        text.append("接口已发现新帖，但实时通道未发现；需结合连接在线时间判断实时推送是否可用。")
    text.append("试验结束后恢复原定时检查；未完成的转发继续保留重试。")
    return "\n".join(text)


class Comparison:
    revision = 8

    def __init__(self, plugin, config, stop, lock):
        self.plugin = plugin
        self.config = config
        self.stop = stop
        self.lock = lock
        self.threads = []
        self.socket_tick = None
        self._cached = None

    def realtime_only(self):
        return self.config.get("delivery_mode", "realtime") == "realtime"

    def expired(self, state, at=None):
        return not self.realtime_only() and (time.time() if at is None else at) >= state.get("ends_at", 0)

    def read(self):
        with self.lock:
            if self._cached is None:
                self._cached = copy.deepcopy(self.plugin.get_data(DATA_KEY) or {})
            return copy.deepcopy(self._cached)

    def update(self, function):
        with self.lock:
            if self.stop.is_set():
                return None
            state = self._cached if self._cached is not None else self.plugin.get_data(DATA_KEY)
            if not state or state.get("run_id") != self.config["comparison_run_id"]:
                return None
            state = copy.deepcopy(state)
            result = function(state)
            self.plugin.save_data(DATA_KEY, state)
            self._cached = state
            return result

    def start(self):
        with self.lock:
            state = self.plugin.get_data(DATA_KEY) or {}
            if state.get("run_id") != self.config["comparison_run_id"]:
                state = new_trial(
                    self.config["comparison_run_id"], self.plugin._circle_names(self.config),
                    self.config["fast_interval"],
                )
                self.plugin.save_data(DATA_KEY, state)
            elif state["stats"]["realtime"].get("connected"):
                state["stats"]["realtime"].update(connected=False, subscribed=False)
                state["stats"]["realtime"]["disconnects"] += 1
                self.plugin.save_data(DATA_KEY, state)
            state["interval"] = self.config["fast_interval"]
            state["delivery_mode"] = self.config.get("delivery_mode", "realtime")
            if self.realtime_only():
                state["phase"] = "running" if state.get("sources") else "starting"
                state.pop("manager_error", None)
                state.setdefault("realtime_only_since", time.time())
                # Retain old unsent comparison copies and their receipts without
                # allowing them to reserve attachments or enter a sender again.
                for sources in state.get("sources", {}).values():
                    source = sources["fast"]
                    source.setdefault("paused_pending", []).extend(source["pending"])
                    source["pending"] = []
            channels = self.plugin._delivery_channels(self.config)
            for sources in state.get("sources", {}).values():
                for source in sources.values():
                    for item in source["pending"]:
                        locals_by_channel = {
                            channel: self.plugin._channel_item(item, channel) for channel in channels
                        }
                        for channel, local in locals_by_channel.items():
                            self.plugin._checkpoint_channel(item, channel, local, channels)
                        item.pop("retry_at", None)
            self.plugin.save_data(DATA_KEY, state)
            self._cached = copy.deepcopy(state)
        self.spawn(self.run, "manager")

    def spawn(self, target, name, *args):
        worker = threading.Thread(target=target, args=args, daemon=True, name=f"zx-compare-{name}")
        self.threads.append(worker)
        worker.start()

    def collecting(self):
        state = self.read()
        return (
            not self.stop.is_set() and state.get("phase") in ("starting", "running")
            and state.get("run_id") == self.config["comparison_run_id"]
            and not self.expired(state)
        )

    def error(self, method, message, delivery=False):
        def apply(state):
            stats = state["stats"][method]
            field = "delivery_failures" if delivery else "failures"
            stats[field] += 1
            stats["last_error"] = message
            if delivery:
                stats["last_delivery_error"] = message
        self.update(apply)

    def sync_circles(self, client):
        names = self.plugin._circle_names(self.config)
        circles = client.discover_circles(names)
        existing = self.read().get("sources", {})
        baseline = {
            name: client.snapshot(identity, name)
            for name, identity in circles.items() if name not in existing
        }

        def apply(state):
            sources = state.setdefault("sources", {})
            for name, items in baseline.items():
                if name in sources:
                    continue
                sources[name] = {}
                for method in METHODS:
                    source = new_state()
                    stage_snapshot(source, items, False)
                    source["document_sent"] = {
                        item["key"]: [document_key(file) for file in item["documents"]]
                        for item in items if item["documents"]
                    }
                    sources[name][method] = source
            state.update(names=names, circles=circles, phase="running")
            state.setdefault("baseline_at", time.time())
        self.update(apply)

    def run(self):
        client = ForumClient(self.config)
        try:
            delay = 5
            while self.collecting() and (
                self.read().get("phase") == "starting"
                or set(self.read().get("circles", {})) != set(self.plugin._circle_names(self.config))
            ):
                try:
                    self.sync_circles(client)
                    logger.info(
                        "论坛消息监控：实时监听转发、接口备用检查已运行"
                        if self.realtime_only() else "论坛消息监控：24 小时双路试验已建立共同基线"
                    )
                except Exception as error:
                    self.error("fast", str(error) if isinstance(error, MonitorError) else "试验初始化暂时失败")
                    if self.stop.wait(delay):
                        return
                    delay = min(120, delay * 2)
            for method in (("realtime",) if self.realtime_only() else METHODS):
                for channel in self.plugin._delivery_channels(self.config):
                    self.spawn(self.send_loop, f"send-{method}-{channel}", method, channel)
            if self.collecting():
                self.spawn(self.socket_loop, "socket")
                self.spawn(self.event_loop, "events")
            failures = 0
            while self.collecting():
                started = time.monotonic()
                for name, identity in self.read()["circles"].items():
                    if not self.collecting():
                        break
                    self.update(lambda state: state["stats"]["fast"].__setitem__(
                        "attempts", state["stats"]["fast"]["attempts"] + 1,
                    ))
                    try:
                        known = set(self.read()["sources"][name]["fast"]["seen"])
                        items = client.snapshot(identity, name, known=known)
                        observed_at = time.time()
                        self.observe("fast", name, items, observed_at)
                        failures = 0
                    except Exception as error:
                        failures += 1
                        self.error("fast", str(error) if isinstance(error, MonitorError) else "快速接口检查暂时失败")
                interval = min(120, self.config["fast_interval"] * 2 ** min(failures, 4))
                remaining = max(0.1, interval - (time.monotonic() - started))
                wait = remaining if self.realtime_only() else min(
                    remaining, max(0.1, self.read()["ends_at"] - time.time()),
                )
                self.stop.wait(wait)
            if not self.stop.is_set() and not self.realtime_only():
                self.socket_state()
                self.update(lambda state: state.update(
                    phase="finishing", finished_at=min(time.time(), state["ends_at"]),
                ))
                self.plugin._merge_comparison(self.read(), self.stop)
                self.update(lambda state: state.update(phase="completed"))
                while not self.stop.is_set() and not self.read().get("report_sent"):
                    state = self.read()
                    try:
                        receipt = self.plugin._post_telegram(
                            self.config, "【双路推送试验】24 小时对比报告",
                            trial_summary(state), self.config["url"],
                        )
                        self.update(lambda saved: saved.update(report_sent=True, report_receipt=receipt))
                    except Exception:
                        self.stop.wait(60)
        except Exception:
            self.update(lambda state: state.update(
                phase="failed", manager_error=(
                    "实时监控异常停止，请重新保存配置以恢复监听"
                    if self.realtime_only() else "双路试验异常停止，已恢复原定时检查"
                ),
            ))
        finally:
            client.close()

    def document_reservations(self, name):
        state = self.read()
        reserved = {}
        for source in state.get("sources", {}).get(name, {}).values():
            for item in source["pending"]:
                reserved.setdefault(item["key"], set()).update(item.get("document_ids", []))
        return {key: sorted(values) for key, values in reserved.items()}

    def observe(self, method, name, items, observed_at):
        ready_at = time.time()

        def apply(state):
            if state["phase"] != "running" or self.expired(state, ready_at):
                return
            source = state["sources"][name][method]
            if self.realtime_only() and method == "fast":
                # Standby observations must never advance real-time dedup or
                # stage notifications, including attachment-only notifications.
                seen = set(source["seen"])
                for item in items:
                    if item["key"] in seen:
                        continue
                    seen.add(item["key"])
                    source["seen"].append(item["key"])
                    record = state["records"].setdefault(item["key"], {
                        "id": item["id"], "circle": name, "post_time": item["time"],
                        "observed": {}, "ready": {}, "confirmed": {},
                    })
                    record["observed"].setdefault(method, observed_at)
                    record["ready"].setdefault(method, ready_at)
                source.update(last_check=stamp(ready_at), last_success=stamp(ready_at), last_error="")
                stats = state["stats"][method]
                stats["successes"] += 1
                stats.update(last_success=stamp(ready_at), last_error="")
                return 0
            previous = {item["key"] for item in source["pending"]}
            for item in items:
                current = next((row for row in source["pending"] if row["key"] == item["key"]), None)
                if current is None:
                    continue
                changed = False
                for field, key_fn in (("images", image_key), ("documents", document_key)):
                    known = {key_fn(value) for value in current.get(field, [])}
                    for value in item.get(field, []):
                        if key_fn(value) not in known:
                            current.setdefault(field, []).append(copy.deepcopy(value))
                            known.add(key_fn(value))
                            changed = True
                if changed:
                    current["image_ids"] = [image_key(value) for value in current.get("images", [])]
                    current["document_ids"] = [document_key(value) for value in current.get("documents", [])]
                    current["content_revision"] = current.get("content_revision", 0) + 1
                    for progress in current.get("channel_progress", {}).values():
                        progress["done"] = False
            added = stage_snapshot(source, items, False)
            for item in source["pending"]:
                if item["key"] in previous:
                    continue
                item.update(delivery_method=method, detected_at=stamp(observed_at), ready_at=stamp(ready_at))
                if item.get("attachment_only"):
                    continue
                record = state["records"].setdefault(item["key"], {
                    "id": item["id"], "circle": name, "post_time": item["time"],
                    "observed": {}, "ready": {}, "confirmed": {},
                })
                record["observed"].setdefault(method, observed_at)
                record["ready"].setdefault(method, ready_at)
            source.update(last_check=stamp(ready_at), last_success=stamp(ready_at), last_error="")
            stats = state["stats"][method]
            stats["successes"] += 1
            stats.update(last_success=stamp(ready_at), last_error="")
            return added
        count = self.update(apply)
        if count:
            logger.info(f"论坛消息监控：{METHODS[method]}发现新消息 circle={name} count={count}")

    def image_reservations(self, name):
        reserved = {}
        for source in self.read().get("sources", {}).get(name, {}).values():
            for item in source["pending"]:
                reserved.setdefault(item["key"], set()).update(
                    image_key(image) for image in item.get("images", [])
                )
        return {key: sorted(values) for key, values in reserved.items()}

    def enqueue_event(self, frame, observed_at):
        event = parse_event(frame, self.read().get("circles", {}))
        if not event:
            return

        def apply(state):
            if state["phase"] != "running" or self.expired(state, observed_at):
                return
            identity = f"{event['circle_id']}:{event['post_id']}:{event['kind']}"
            if any(row["identity"] == identity for row in state["events"]):
                return
            state["events"].append({**event, "identity": identity, "observed_at": observed_at})
            state["stats"]["realtime"]["events"] += 1
        self.update(apply)

    def event_loop(self):
        client = ForumClient(self.config)
        try:
            while self.collecting():
                events = self.read().get("events", [])
                if not events:
                    self.stop.wait(0.25)
                    continue
                event = events[0]
                try:
                    items = client.snapshot(event["circle_id"], event["circle"], required_id=event["post_id"])
                    self.observe("realtime", event["circle"], items, event["observed_at"])
                    self.update(lambda state: state.update(events=[
                        row for row in state["events"] if row["identity"] != event["identity"]
                    ]))
                except Exception as error:
                    self.error("realtime", str(error) if isinstance(error, MonitorError) else "实时事件内容读取失败")
                    # Rotate failed events so one unavailable post cannot block subsequent posts.
                    def rotate(state):
                        for row in state["events"]:
                            if row["identity"] == event["identity"]:
                                state["events"].remove(row)
                                state["events"].append(row)
                                break
                    self.update(rotate)
                    self.stop.wait(5)
        finally:
            client.close()

    def send_loop(self, method, channel="telegram"):
        if self.realtime_only() and method != "realtime":
            return
        channels = self.plugin._delivery_channels(self.config)
        if channel not in channels:
            return
        while not self.stop.is_set():
            state = self.read()
            if state.get("run_id") != self.config["comparison_run_id"]:
                return
            pending = next((
                (name, item)
                for name, source in state.get("sources", {}).items()
                for item in source[method]["pending"]
                if not item.get("channel_progress", {}).get(channel, {}).get("done")
                and item.get("channel_progress", {}).get(channel, {}).get("retry_at", 0) <= time.time()
            ), None)
            if not pending:
                if state.get("phase") == "completed" and not any(
                    not item.get("channel_progress", {}).get(channel, {}).get("done")
                    for source in state.get("sources", {}).values() for item in source[method]["pending"]
                ):
                    return
                self.stop.wait(0.3)
                continue
            name, item = pending
            local = self.plugin._channel_item(item, channel)

            def persist():
                def apply(saved):
                    queue = saved["sources"][name][method]["pending"]
                    current = next((row for row in queue if row["key"] == item["key"]), None)
                    if current is not None:
                        # Merge only this worker's progress. The other channel
                        # and newly appended attachments may change concurrently.
                        self.plugin._checkpoint_channel(current, channel, local, channels)
                        source = saved["sources"][name][method]
                        source.setdefault("image_sent", {}).setdefault(current["key"], [])
                        source["image_sent"][current["key"]] = sorted(
                            set(source["image_sent"][current["key"]]) | {
                                image_key(image)
                                for image in current.get("images", [])[:current.get("next_image", 0)]
                            }
                        )
                self.update(apply)
            try:
                if not self.plugin._deliver_channel(
                    local, {**self.config, "_delivery_channel": channel}, self.stop, persist,
                ):
                    return
                def finish(saved):
                    source = saved["sources"][name][method]
                    current = next((row for row in source["pending"] if row["key"] == item["key"]), None)
                    if current is None:
                        return
                    self.plugin._checkpoint_channel(current, channel, local, channels)
                    progress = current["channel_progress"][channel]
                    progress.update(
                        done=current.get("content_revision", 0) == item.get("content_revision", 0),
                        retry_at=0, delivery_error="", completed_at=beijing_now(),
                    )
                    stats = saved["stats"][method]
                    stats.setdefault("channels", {}).setdefault(channel, {}).update(
                        last_success=beijing_now(), last_error="",
                    )
                    current["delivery_error"] = next((
                        row.get("delivery_error", "") for row in current["channel_progress"].values()
                        if row.get("delivery_error")
                    ), "")
                    if all(current["channel_progress"].get(target, {}).get("done") for target in channels):
                        return self.finish_item(saved, name, method, current)
                completed = self.update(finish)
                if completed:
                    self.plugin._mirror_comparison_item(completed, self.config, self.stop)
                    logger.info(f"论坛消息监控：{METHODS[method]}转发完成 circle={name}")
            except Exception as error:
                message = str(error) if isinstance(error, MonitorError) else "转发暂时失败，已保留发送进度"
                def defer(saved):
                    current = next((
                        row for row in saved["sources"][name][method]["pending"]
                        if row["key"] == item["key"]
                    ), None)
                    if current is not None:
                        progress = current.setdefault("channel_progress", {}).setdefault(channel, {})
                        attempts = progress.get("delivery_attempts", 0) + 1
                        progress.update(
                            delivery_attempts=attempts,
                            retry_at=time.time() + min(120, 2 ** min(attempts, 7)),
                            delivery_error=message, done=False,
                        )
                        current["delivery_error"] = message
                        saved["stats"][method].setdefault("channels", {}).setdefault(channel, {}).update(
                            last_error=message,
                        )
                self.update(defer)
                self.error(
                    method, message, delivery=True,
                )
            self.stop.wait(0.5)

    def finish_item(self, saved, name, method, item):
        source = saved["sources"][name][method]
        source["pending"] = [row for row in source["pending"] if row["key"] != item["key"]]
        source["document_sent"][item["key"]] = sorted(
            set(source["document_sent"].get(item["key"], [])) | set(item.get("document_ids", []))
        )
        source.setdefault("image_sent", {})[item["key"]] = sorted(
            set(source.get("image_sent", {}).get(item["key"], []))
            | {image_key(image) for image in item.get("images", [])}
        )
        skipped = {
            channel: progress["skipped_document_ids"]
            for channel, progress in item.get("channel_progress", {}).items()
            if progress.get("skipped_document_ids")
        }
        item["skipped_documents"] = skipped
        source["history"].append({
            "date": beijing_now(), "title": item["title"] or item["text"][:80],
            "circle": name, "delivery_method": method, "detected_at": item["detected_at"],
            "link": item["link"], "images": len(item["images"]), "documents": len(item["documents"]),
            "attachment_only": bool(item.get("attachment_only")),
            "image_ids": [image_key(image) for image in item.get("images", [])],
            "message_ids": self.plugin._message_ids(item), "skipped_documents": skipped,
        })
        record = saved["records"].get(item["key"])
        if record and not item.get("attachment_only") and item.get("receipts") and self.plugin._delivery_confirmed(self.config):
            record["confirmed"][method] = {
                "at": time.time(), "message_ids": self.plugin._message_ids(item),
                "receipts": copy.deepcopy(item["receipts"]), "skipped_documents": skipped,
            }
        source["history"] = source["history"][-100:]
        stats = saved["stats"][method]
        stats["last_delivery_success"] = beijing_now()
        if not any(rows[method]["pending"] for rows in saved["sources"].values()):
            if stats.get("last_error") == stats.get("last_delivery_error"):
                stats["last_error"] = ""
            stats["last_delivery_error"] = ""
        return copy.deepcopy(item)

    def socket_state(self, connected=None, frame=False, subscribed=False):
        now = time.time()

        def apply(state):
            stats = state["stats"]["realtime"]
            if self.socket_tick is not None and stats["connected"]:
                end = now if self.realtime_only() else min(now, state["ends_at"])
                stats["connected_seconds"] += max(0, end - self.socket_tick)
            self.socket_tick = now
            if connected is not None and connected != stats["connected"]:
                stats["connections" if connected else "disconnects"] += 1
                stats["connected"] = connected
                stats["subscribed"] = False
                if connected:
                    stats["last_error"] = ""
                logger.info(f"论坛消息监控：实时连接{'已建立' if connected else '已断开'}")
            if subscribed:
                stats["subscribed"] = True
            if frame:
                stats["frames"] += 1
                stats["last_frame_at"] = stamp(now)
        self.update(apply)

    def socket_loop(self):
        client = ForumClient(self.config)
        failures = 0
        try:
            while self.collecting():
                try:
                    client.refresh()
                    url = "wss://zfdesk.stock-ring.com/ws/desktop_push?" + urlencode({
                        "source": "pc", "Authorization": client.authorization.split(" ", 1)[-1],
                    })
                    if importlib.util.find_spec("websocket"):
                        self.native_socket(url)
                    else:
                        self.browser_socket(url)
                    failures = 0
                except Exception:
                    failures += 1
                    self.error("realtime", "实时连接暂时不可用，正在重新连接")
                finally:
                    self.socket_state(connected=False)
                if self.collecting():
                    self.stop.wait(min(60, 2 ** min(failures + 1, 6)))
        finally:
            client.close()

    def received(self, frame, at=None):
        received_at = time.time() if at is None else at
        ack = frame.decode("utf-8", errors="replace") if isinstance(frame, bytes) else frame
        self.socket_state(frame=True, subscribed=ack.lower() in ("success", "pong"))
        self.enqueue_event(frame, received_at)

    def native_socket(self, url):
        import websocket

        self.update(lambda state: state["stats"]["realtime"].update(transport="websocket-client"))
        socket = websocket.create_connection(
            url, timeout=15, origin="https://pc.zx017.net", http_no_proxy=["*"],
        )
        try:
            socket.settimeout(1)
            socket.send('{"kind":"subscribe"}')
            self.socket_state(connected=True)
            last_ping = last_received = time.monotonic()
            while self.collecting():
                now = time.monotonic()
                if now - last_ping >= 30:
                    socket.send('{"kind":"ping"}')
                    last_ping = now
                    self.socket_state()
                if now - last_received > 75:
                    raise MonitorError("实时连接心跳超时")
                try:
                    frame = socket.recv()
                except websocket.WebSocketTimeoutException:
                    continue
                if not frame:
                    break
                last_received = time.monotonic()
                self.received(frame)
        finally:
            socket.close()

    def browser_socket(self, url):
        from app.helper.browser import PlaywrightHelper

        self.update(lambda state: state["stats"]["realtime"].update(transport="MP 后台浏览器"))

        def handler(page):
            page.evaluate("""url => {
                const state = window.__zxComparison = {frames: [], opened: false, closed: false, last: Date.now()};
                const socket = state.socket = new WebSocket(url);
                socket.binaryType = 'arraybuffer';
                socket.onopen = () => { state.opened = true; socket.send('{"kind":"subscribe"}'); };
                socket.onclose = socket.onerror = () => { state.closed = true; };
                socket.onmessage = event => {
                    state.last = Date.now();
                    const text = typeof event.data === 'string' ? event.data : new TextDecoder().decode(event.data);
                    state.frames.push({text, at: Date.now() / 1000});
                };
                state.timer = setInterval(() => {
                    if (socket.readyState === WebSocket.OPEN) socket.send('{"kind":"ping"}');
                }, 30000);
            }""", url)
            opened = False
            started = ticked = time.monotonic()
            try:
                while self.collecting():
                    result = page.evaluate("""() => {
                        const s = window.__zxComparison;
                        return {opened: s.opened, closed: s.closed, last: s.last, frames: s.frames.splice(0)};
                    }""")
                    if result["opened"] and not opened:
                        opened = True
                        self.socket_state(connected=True)
                    if result["closed"] or time.time() * 1000 - result["last"] > 75000:
                        raise MonitorError("实时连接已断开或心跳超时")
                    if not opened and time.monotonic() - started > 20:
                        raise MonitorError("实时连接未能建立")
                    for frame in result["frames"]:
                        self.received(frame["text"], frame["at"])
                    if time.monotonic() - ticked > 10:
                        self.socket_state()
                        ticked = time.monotonic()
                    page.wait_for_timeout(250)
                return True
            finally:
                try:
                    page.evaluate("""() => {
                        const s = window.__zxComparison;
                        clearInterval(s.timer);
                        s.socket.close();
                        delete window.__zxComparison;
                    }""")
                except Exception:
                    pass
        result = PlaywrightHelper().action(
            url="https://pc.zx017.net/robots.txt", callback=handler,
            headless=True, timeout=60,
        )
        if result is not True and self.collecting():
            raise MonitorError("MP 后台实时连接暂时不可用")
