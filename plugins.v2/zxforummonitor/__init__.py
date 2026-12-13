"""MoviePilot background monitoring of a login-protected discussion feed."""

from __future__ import annotations

import copy
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from app.log import logger
from app.plugins import _PluginBase
from app.schemas.types import MessageChannel, NotificationType

from .core import (
    DEFAULT_ITEM_SELECTOR,
    DEFAULT_CIRCLE,
    DEFAULT_URL,
    LEGACY_ITEM_SELECTOR,
    MAX_HISTORY,
    MAX_ITEMS,
    MonitorError,
    beijing_now,
    beijing_time,
    document_key,
    image_key,
    latest_item,
    new_state,
    normalize_cookie,
    normalize_snapshot,
    notification_parts,
    safe_document,
    source_key,
    stage_snapshot,
    validate_url,
)
from .schedule import SCHEDULE_SUMMARY, build_check_trigger
from .telegram import DirectTelegram, is_bot_token
from .wecom import API_URL as WECOM_API_URL, DirectWeCom, text_parts as wecom_text_parts
from .holdings import HoldingsError, format_positions, recognize_image, replay_images, runtime_status
from .comparison import Comparison, DATA_KEY, stamp, trial_summary
from .live import ForumClient, METHODS


DELIVERY_FIELDS = (
    "next_part", "next_image", "next_document", "next_image_caption",
    "next_document_caption", "receipts", "skipped_document_ids",
)


class ZxForumMonitor(_PluginBase):
    plugin_name = "论坛消息监控"
    plugin_desc = "在 MoviePilot 后台监控论坛新消息，通过 Telegram 和企业微信转发。"
    plugin_icon = "https://cdncos.aigupiao.com/assets/pc/img/2023/zft2.png"
    plugin_version = "0.7.8"
    plugin_author = "tony3080"
    author_url = "https://github.com/tony3080"
    plugin_config_prefix = "zxforummonitor_"
    plugin_order = 56
    auth_level = 2

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._run_lock = threading.Lock()
        self._test_lock = threading.Lock()
        self._stop = threading.Event()
        self._worker = None
        self._test_worker = None
        self._holdings_retry = threading.Event()
        self._comparison_lock = threading.RLock()
        self._comparison = None
        self._wecom_lock = threading.Lock()
        self._wecom_cached = None
        self._config = self._defaults()

    @staticmethod
    def _defaults() -> dict:
        return {
            "enabled": False,
            "onlyonce": False,
            "url": DEFAULT_URL,
            "circle_name": DEFAULT_CIRCLE,
            "circle_names": "",
            "backfill_since": "",
            "cookie": "",
            "authorization": "",
            "timezone": "Asia/Shanghai",
            "telegram_userid": "",
            "telegram_bot_token": "",
            "telegram_use_proxy": True,
            "telegram_enabled": True,
            "wecom_enabled": False,
            "wecom_mode": "app",
            "wecom_image_mode": "upload",
            "wecom_corp_id": "",
            "wecom_secret": "",
            "wecom_agent_id": "",
            "wecom_to_user": "",
            "wecom_api_url": WECOM_API_URL,
            "wecom_webhook": "",
            "send_existing": False,
            "holdings_enabled": False,
            "comparison_enabled": False,
            "delivery_mode": "realtime",
            "comparison_run_id": "",
            "fast_interval": 10,
            "notify_errors": True,
            "item_selector": DEFAULT_ITEM_SELECTOR,
            "content_selector": "",
            "empty_selector": "",
            "newest_first": True,
            "max_send": 20,
        }

    def init_plugin(self, config: dict = None) -> None:
        # Keep the same lock across reconfiguration, and let in-flight work use
        # its captured configuration without mixing accounts or selectors.
        self.stop_service()
        self._stop = threading.Event()
        supplied = config or {}
        values = {**self._defaults(), **supplied}
        if "circle_names" not in supplied:
            values["circle_names"] = str(values.get("circle_name") or DEFAULT_CIRCLE)
        schedule_migrated = "cron" in values or values["timezone"] != "Asia/Shanghai"
        values.pop("cron", None)
        values["timezone"] = "Asia/Shanghai"
        mode_migrated = "delivery_mode" not in supplied
        if values["delivery_mode"] not in ("realtime", "comparison"):
            values["delivery_mode"] = "realtime"
            mode_migrated = True
        values["cookie"] = normalize_cookie(values["cookie"])
        values["authorization"] = str(values["authorization"] or "").strip()
        values["telegram_bot_token"] = str(values["telegram_bot_token"] or "").strip()
        migrated = is_bot_token(values["telegram_userid"])
        if migrated:
            values["telegram_bot_token"] = values["telegram_bot_token"] or str(values["telegram_userid"]).strip()
            values["telegram_userid"] = ""
        if values["item_selector"] == LEGACY_ITEM_SELECTOR:
            values["item_selector"] = DEFAULT_ITEM_SELECTOR
        for key in (
            "url", "circle_name", "circle_names", "backfill_since",
            "telegram_userid", "item_selector", "content_selector", "empty_selector",
            "wecom_mode", "wecom_image_mode", "wecom_corp_id", "wecom_secret", "wecom_agent_id",
            "wecom_to_user", "wecom_api_url", "wecom_webhook",
        ):
            values[key] = str(values[key] or "").strip()
        circles = self._circle_names(values)
        values["circle_names"] = ",".join(circles)
        values["circle_name"] = circles[0]
        try:
            values["max_send"] = max(1, min(100, int(values["max_send"])))
        except (ValueError, TypeError):
            values["max_send"] = 20
        onlyonce = bool(values["onlyonce"])
        values["onlyonce"] = False
        self._config = values
        try:
            values["fast_interval"] = max(5, min(60, int(values["fast_interval"])))
        except (ValueError, TypeError):
            values["fast_interval"] = 10
        comparison_new = bool(values["comparison_enabled"] and not values["comparison_run_id"])
        if comparison_new:
            values["comparison_run_id"] = uuid.uuid4().hex
        if onlyonce or migrated or schedule_migrated or comparison_new or mode_migrated:
            self.update_config(values)
        self._comparison = None
        if values["enabled"] and values["comparison_enabled"]:
            self._comparison = Comparison(self, dict(values), self._stop, self._comparison_lock)
            self._comparison.start()
        if onlyonce:
            self._worker = threading.Thread(
                target=self.check,
                daemon=True,
                name="zxforummonitor-once",
            )
            self._worker.start()

    def get_state(self) -> bool:
        return bool(self._config["enabled"])

    @staticmethod
    def _circle_names(config: dict) -> list[str]:
        raw = config.get("circle_names") or config.get("circle_name") or DEFAULT_CIRCLE
        names = []
        for value in str(raw).replace("，", ",").split(","):
            value = value.strip()
            if value and value not in names:
                names.append(value)
        return names or [DEFAULT_CIRCLE]

    def _fetch_for_circle(self, config: dict, circle_name: str, circles: list[str]) -> dict:
        # Keep compatibility with existing test/integration hooks that accepted
        # only the original single-circle callback.
        return (
            self._fetch_snapshot(config)
            if len(circles) == 1
            else self._fetch_snapshot(config, circle_name)
        )

    @staticmethod
    def get_command() -> list:
        return []

    def get_api(self) -> list:
        return [{
            "path": "/test_latest",
            "endpoint": self.api_test_latest,
            "methods": ["POST"],
            "auth": "bear",
            "summary": "转发指定圈子的最新一条消息",
        }, {
            "path": "/test_status",
            "endpoint": self.api_test_status,
            "methods": ["GET"],
            "auth": "bear",
            "summary": "查询最近测试结果",
        }, {
            "path": "/test_wecom",
            "endpoint": self.api_test_wecom,
            "methods": ["POST"],
            "auth": "bear",
            "summary": "仅测试企业微信通道，不读取网站或发送 Telegram",
        }, {
            "path": "/test_wecom_media",
            "endpoint": self.api_test_wecom_media,
            "methods": ["POST"],
            "auth": "bear",
            "summary": "通过企业微信试发论坛原图和 PDF，不改变监控圈子及去重记录",
        }, {
            "path": "/test_wecom_image",
            "endpoint": self.api_test_wecom_image,
            "methods": ["POST"],
            "auth": "bear",
            "summary": "仅通过企业微信试发最新论坛图片的图文卡片",
        }, {
            "path": "/comparison_status",
            "endpoint": self.api_comparison_status,
            "methods": ["GET"],
            "auth": "bear",
            "summary": "查询双路推送试验的连接、发现时间和发送回执",
        }, {
            "path": "/test_comparison",
            "endpoint": self.api_test_comparison,
            "methods": ["POST"],
            "auth": "bear",
            "summary": "测试两路转发标签和已启用通知通道，不计入新帖样本",
        }, {
            "path": "/holdings_status",
            "endpoint": self.api_holdings_status,
            "methods": ["GET"],
            "auth": "bear",
            "summary": "查询最新模拟持仓及截图处理状态",
        }, {
            "path": "/recalculate_holdings",
            "endpoint": self.api_recalculate_holdings,
            "methods": ["POST"],
            "auth": "bear",
            "summary": "重试待核对截图并重新计算持仓",
        }]

    def api_comparison_status(self) -> dict:
        with self._comparison_lock:
            state = copy.deepcopy(self.get_data(DATA_KEY) or {})
        if not state:
            return {"phase": "idle", "message": "尚未开始双路试验"}
        pending = {
            method: sum(len(source[method]["pending"]) for source in state.get("sources", {}).values())
            for method in METHODS
        }
        return {
            "phase": state["phase"], "started_at": stamp(state["started_at"]),
            "ends_at": stamp(state["ends_at"]), "interval": state["interval"],
            "stats": state["stats"], "pending": pending,
            "channel_pending": {
                channel: sum(
                    not item.get("channel_progress", {}).get(channel, {}).get("done")
                    for sources in state.get("sources", {}).values()
                    for method in (("realtime",) if self._config.get("delivery_mode") == "realtime" else METHODS)
                    for item in sources[method]["pending"]
                ) for channel in self._delivery_channels(self._config)
            },
            "sender_workers": [
                worker.name for worker in getattr(self._comparison, "threads", [])
                if worker.is_alive() and "-send-" in worker.name
            ],
            "pending_details": [
                {
                    "id": item["id"], "circle": name, "method": method,
                    "time": item.get("time", ""), "images": len(item.get("images", [])),
                    "documents": len(item.get("documents", [])),
                    "retry_at": stamp(item["retry_at"]) if item.get("retry_at") else "",
                    "delivery_error": item.get("delivery_error", ""),
                    "channels": {
                        channel: {
                            **{field: progress.get(field, 0) for field in (
                                "next_part", "next_image", "next_document",
                                "next_image_caption", "next_document_caption",
                            )},
                            "receipts": len(progress.get("receipts", [])),
                            "done": bool(progress.get("done")),
                            "retry_at": stamp(progress["retry_at"]) if progress.get("retry_at") else "",
                            "delivery_error": progress.get("delivery_error", ""),
                            "skipped_documents": len(progress.get("skipped_document_ids", [])),
                        } for channel, progress in item.get("channel_progress", {}).items()
                    },
                }
                for name, sources in state.get("sources", {}).items()
                for method, source in sources.items() for item in source["pending"]
            ],
            "records": list(state["records"].values()), "report_sent": state.get("report_sent", False),
            "report_receipt": state.get("report_receipt"),
            "summary": trial_summary(state),
            "enabled": bool(self._config["enabled"] and self._config["comparison_enabled"]),
            "runtime_revision": getattr(self._comparison, "revision", 0),
            "delivery_mode": state.get("delivery_mode", "comparison"),
            "continuous": state.get("delivery_mode") == "realtime",
            "manager_error": state.get("manager_error", ""),
            "circles": state.get("circles", {}),
            "circle_checks": {
                name: {
                    method: {
                        field: source[method].get(field, "")
                        for field in ("last_check", "last_success", "last_error")
                    } for method in METHODS
                } for name, source in state.get("sources", {}).items()
            },
        }

    def api_test_comparison(self) -> dict:
        if self._config.get("delivery_mode") == "realtime":
            return self.api_test_latest()
        if not self._test_lock.acquire(blocking=False):
            return {"success": True, "status": "queued", "message": "已有测试排队或执行中"}
        config, stop = dict(self._config), self._stop
        self.save_data("last_test", {
            "success": True, "status": "queued", "date": beijing_now(),
            "message": "双路通道测试已排队；测试不算实际新帖推送",
        })
        self._test_worker = threading.Thread(
            target=self._run_comparison_test, args=(config, stop),
            daemon=True, name="zx-comparison-test",
        )
        try:
            self._test_worker.start()
        except Exception:
            self._test_lock.release()
            return {"success": False, "message": "无法启动测试，请重试"}
        return {"success": True, "status": "queued", "message": "双路通道测试已排队"}

    def _run_comparison_test(self, config, stop):
        result = {"success": False, "status": "error", "date": beijing_now()}
        client = None
        acquired = False
        try:
            while not stop.is_set() and not acquired:
                acquired = self._run_lock.acquire(timeout=0.2)
            if not acquired or stop.is_set():
                raise MonitorError("插件配置已变更，测试已停止")
            client = ForumClient(config)
            self.save_data("last_test", {
                **result, "status": "running", "message": "正在测试两路转发标签和已启用通知通道",
            })
            circles = client.discover_circles(self._circle_names(config))
            items = []
            for name, identity in circles.items():
                items.extend(client.snapshot(identity, name))
            latest = latest_item(items)
            receipts = {}
            for method in (("realtime",) if config.get("delivery_mode") == "realtime" else METHODS):
                item = copy.deepcopy(latest)
                item.update(
                    delivery_method=method, detected_at=beijing_now(),
                    test_note="通道测试：从接口读取最新一条并试发，不代表已收到实时新帖事件，不计入速度与稳定性统计。",
                )
                if not self._deliver(item, config, stop, lambda: None, testing=True):
                    raise MonitorError("插件配置已变更，测试已停止")
                receipts[method] = self._message_ids(item)
            result.update(
                success=True, status="success", confirmed=self._delivery_confirmed(config),
                receipts=receipts, message=f"双路通道测试发送完成（非实际事件），{self._delivery_status(config)}；回执：{receipts}",
            )
        except Exception as error:
            result["message"] = str(error) if isinstance(error, MonitorError) else "双路通道测试失败，请核对接口及通知配置"
        finally:
            if client:
                client.close()
            self.save_data("last_test", result)
            if acquired:
                self._run_lock.release()
            self._test_lock.release()

    def _merge_comparison(self, trial, stop):
        with self._run_lock:
            if stop.is_set():
                return
            for name, sources in trial.get("sources", {}).items():
                key = source_key(self._config["url"], self._config["item_selector"], self._config["content_selector"], name)
                state = self._load_state(key)
                seen = set(state["seen"])
                for source in sources.values():
                    for identity in source["seen"]:
                        if identity not in seen:
                            state["seen"].append(identity)
                            seen.add(identity)
                    for identity, documents in source["document_sent"].items():
                        state["document_sent"][identity] = sorted(
                            set(state["document_sent"].get(identity, [])) | set(documents)
                        )
                    for identity, images in source.get("image_sent", {}).items():
                        state["image_sent"][identity] = sorted(
                            set(state["image_sent"].get(identity, [])) | set(images)
                        )
                state["initialized"] = True
                self._save_state(key, state)

    def _mirror_comparison_item(self, item, config, stop):
        with self._run_lock:
            if stop.is_set():
                return
            key = source_key(config["url"], config["item_selector"], config["content_selector"], item["circle"])
            state = self._load_state(key)
            if item["key"] not in state["seen"]:
                state["seen"].append(item["key"])
            state["document_sent"][item["key"]] = sorted(
                set(state["document_sent"].get(item["key"], [])) | set(item.get("document_ids", []))
            )
            state["image_sent"][item["key"]] = sorted(
                set(state["image_sent"].get(item["key"], []))
                | {image_key(image) for image in item.get("images", [])}
            )
            state["history"].append({
                "date": beijing_now(), "title": item["title"] or item["text"][:80],
                "author": item.get("author", ""), "circle": item["circle"], "link": item["link"],
                "delivery_method": METHODS[item["delivery_method"]], "detected_at": item["detected_at"],
                "status": self._delivery_status(config),
                "message_ids": self._message_ids(item),
                "images": len(item["images"]), "documents": len(item["documents"]),
                "image_ids": [image_key(image) for image in item.get("images", [])],
                "attachment_only": bool(item.get("attachment_only")),
                "document_ids": item.get("document_ids", []),
                "skipped_documents": item.get("skipped_documents", {}),
            })
            state["initialized"] = True
            state["history"] = state["history"][-MAX_HISTORY:]
            self._save_state(key, state)

    def api_holdings_status(self) -> dict:
        config = self._config
        key = source_key(config["url"], config["item_selector"], config["content_selector"], DEFAULT_CIRCLE)
        state = self._load_state(key)
        return {
            **runtime_status(),
            "portfolio": state.get("holdings_portfolio") or {},
            "images": list(state.get("holdings_images", {}).values()),
            "pending": len(state.get("holdings_pending", [])),
            "last_sent": state.get("holdings_last_sent", ""),
            "message_ids": state.get("holdings_message_ids", []),
            "error": state.get("holdings_last_error", ""),
        }

    def api_recalculate_holdings(self) -> dict:
        if not self._config["holdings_enabled"]:
            return {"success": False, "message": "请先启用「计算实战教学持仓」"}
        self._holdings_retry.set()
        if not self._worker or not self._worker.is_alive():
            self._worker = threading.Thread(
                target=self.check, daemon=True, name="zxforummonitor-holdings",
            )
            self._worker.start()
        return {"success": True, "message": "已排队重新读取图片并计算持仓"}

    def api_test_latest(self, wecom_only: bool = False, post_id: str = "", circle_name: str = "") -> dict:
        if post_id and (not isinstance(post_id, str) or not post_id.isdecimal()):
            return {"success": False, "message": "测试帖子 ID 必须为数字"}
        if wecom_only and not self._config.get("wecom_enabled"):
            return {"success": False, "message": "请先启用企业微信推送"}
        if circle_name and circle_name not in self._circle_names(self._config):
            return {"success": False, "message": "测试圈子必须是已配置的监控圈子"}
        if not self._test_lock.acquire(blocking=False):
            return {"success": True, "status": "queued", "message": "已有测试排队或执行中"}
        config, stop = dict(self._config), self._stop
        if wecom_only:
            config["telegram_enabled"] = False
        if post_id:
            config["_test_post_id"] = post_id
        if circle_name:
            config["circle_names"] = circle_name
            config["circle_name"] = circle_name
        result = {
            "success": True, "confirmed": False, "status": "queued", "date": beijing_now(),
            "message": "测试已排队，等待当前检查结束",
        }
        try:
            self.save_data("last_test", result)
            self._test_worker = threading.Thread(
                target=self._background_test, args=(config, stop),
                daemon=True, name="zxforummonitor-test",
            )
            self._test_worker.start()
        except Exception:
            self._test_lock.release()
            result.update(success=False, status="error", message="无法启动测试任务，请重试")
            self.save_data("last_test", result)
        return result

    def api_test_status(self) -> dict:
        return self.get_data("last_test") or {"status": "idle", "message": "尚未测试"}

    def api_test_wecom(self) -> dict:
        if not self._config.get("wecom_enabled"):
            return {"success": False, "message": "请先启用企业微信推送并保存设置"}
        if not self._test_lock.acquire(blocking=False):
            return {"success": True, "status": "queued", "message": "已有测试排队或执行中"}
        config, stop = dict(self._config), self._stop
        result = {"success": True, "status": "queued", "date": beijing_now(), "message": "企业微信测试已排队"}
        self.save_data("last_test", result)
        self._test_worker = threading.Thread(
            target=self._run_wecom_test, args=(config, stop), daemon=True, name="zx-wecom-test",
        )
        try:
            self._test_worker.start()
        except Exception:
            self._test_lock.release()
            result.update(success=False, status="error", message="无法启动企业微信测试")
            self.save_data("last_test", result)
        return result

    def _run_wecom_test(self, config, stop):
        result = {"success": False, "confirmed": False, "status": "error", "date": beijing_now()}
        try:
            if stop.is_set():
                raise MonitorError("插件配置已变更，测试已停止")
            self.save_data("last_test", {**result, "status": "running", "message": "正在测试企业微信"})
            receipt = self._post_telegram(
                {**config, "_delivery_channel": "wecom"}, "【测试】论坛消息监控",
                f"企业微信通道测试\n北京时间：{beijing_now()}", "",
            )
            result.update(
                success=True, confirmed=True, status="success", receipts=[receipt],
                message="企业微信已接受测试消息，请在接收成员的应用会话或机器人所在群查看；不代表已读",
            )
        except Exception as error:
            result["message"] = str(error) if isinstance(error, MonitorError) else "企业微信测试失败，请核对配置"
        finally:
            self.save_data("last_test", result)
            self._test_lock.release()

    def api_test_wecom_media(self) -> dict:
        return self._queue_wecom_media_test(("image",))

    def api_test_wecom_image(self) -> dict:
        return self._queue_wecom_media_test(("image",), image_mode="news")

    def _queue_wecom_media_test(self, kinds, image_mode=None) -> dict:
        if not self._config.get("wecom_enabled"):
            return {"success": False, "message": "请先启用企业微信推送并保存设置"}
        if not self._test_lock.acquire(blocking=False):
            return {"success": True, "status": "queued", "message": "已有测试排队或执行中"}
        config, stop = dict(self._config), self._stop
        if image_mode:
            config["wecom_image_mode"] = image_mode
        label = "图片卡片" if image_mode == "news" else "图片"
        result = {"success": True, "status": "queued", "date": beijing_now(), "message": f"企业微信{label}测试已排队"}
        self.save_data("last_test", result)
        self._test_worker = threading.Thread(
            target=self._run_wecom_media_test, args=(config, stop, kinds),
            daemon=True, name="zx-wecom-media-test",
        )
        try:
            self._test_worker.start()
        except Exception:
            self._test_lock.release()
            result.update(success=False, status="error", message="无法启动企业微信附件测试")
            self.save_data("last_test", result)
        return result

    def _run_wecom_media_test(self, config, stop, kinds=("image", "pdf")):
        kinds = tuple(kind for kind in kinds if kind != "pdf")
        result = {
            "success": False, "confirmed": False, "status": "running",
            "date": beijing_now(), "message": "正在查找论坛附件测试样本", "samples": [],
        }
        client = None
        try:
            self.save_data("last_test", result)
            config = {**config, "telegram_enabled": False, "wecom_enabled": True}
            self._validate_delivery(config)
            client = ForumClient(config)
            samples = {}
            names = self._circle_names(config)
            # The user previously requested this circle's real PDF forwarding.
            # This is a test source only; it never updates monitoring settings.
            candidates = names + (["V专栏"] if "pdf" in kinds and "V专栏" not in names else [])
            for name in candidates:
                if stop.is_set():
                    raise MonitorError("插件配置已变更，附件测试已停止")
                identity = client.discover_circles([name])[name]
                items = client.snapshot(identity, name)
                for kind, field in (("image", "images"), ("pdf", "documents")):
                    if kind not in kinds:
                        continue
                    matching = [item for item in items if item.get(field)]
                    if kind not in samples and matching:
                        samples[kind] = latest_item(matching)
                if len(samples) == len(kinds):
                    break
            for kind in kinds:
                if kind not in samples:
                    continue
                source = samples[kind]
                item = copy.deepcopy(source)
                item.update(
                    attachment_only=kind == "pdf", media_only=True,
                    images=source["images"][:1] if kind == "image" else [],
                    documents=source["documents"][:1] if kind == "pdf" else [],
                )
                label = "图片" if kind == "image" else "PDF"
                sample = {
                    "kind": kind, "circle": source["circle"], "post_time": source["time"],
                    "status": "running", "receipts": [],
                }
                result["samples"].append(sample)

                def checkpoint():
                    sample["receipts"] = copy.deepcopy(item.get("receipts", []))
                    result["message"] = f"正在通过企业微信发送【{source['circle']}】{label}"
                    self.save_data("last_test", result)

                try:
                    if not self._deliver(item, config, stop, checkpoint, testing=True):
                        raise MonitorError("插件配置已变更，附件测试已停止")
                    card = kind == "image" and config.get("wecom_image_mode") == "news"
                    sample.update(
                        status="success",
                        message=f"企业微信已接受{label}{'图文卡片（显示效果待接收端确认）' if card else ''}",
                    )
                except MonitorError as error:
                    sample.update(status="error", message=str(error))
                self.save_data("last_test", result)
            result["success"] = len(samples) == len(kinds) and all(row["status"] == "success" for row in result["samples"])
            result["confirmed"] = result["success"]
            result["status"] = "success" if result["success"] else "error"
            result["message"] = "；".join(
                f"【{row['circle']}】{row['message']}" for row in result["samples"]
            )
            missing = [
                label for kind, label in (("image", "图片"), ("pdf", "PDF"))
                if kind in kinds and kind not in samples
            ]
            if missing:
                result["message"] += f"；近期列表未找到{'、'.join(missing)}，该项尚未验证"
        except Exception as error:
            result.update(
                status="error",
                message=str(error) if isinstance(error, MonitorError) else "企业微信附件测试失败，请核对网站及通知配置",
            )
        finally:
            if client:
                client.close()
            self.save_data("last_test", result)
            self._test_lock.release()

    def _background_test(self, config, stop):
        try:
            self._run_test(config, stop, wait=True)
        finally:
            self._test_lock.release()

    def _run_test(self, config=None, stop=None, wait=False) -> dict:
        config = config or dict(self._config)
        stop = stop if stop is not None else self._stop
        acquired = False
        result = {"success": False, "status": "error", "date": beijing_now()}
        try:
            deadline = time.monotonic() + 150
            while not acquired and not stop.is_set():
                acquired = self._run_lock.acquire(blocking=False)
                if acquired:
                    break
                if not wait or time.monotonic() >= deadline:
                    raise MonitorError("当前检查尚未结束，请稍后测试")
                stop.wait(0.2)
            if not acquired or stop.is_set():
                raise MonitorError("插件配置已变更，本次测试已停止")
            self.save_data("last_test", {
                **result, "success": True, "confirmed": False,
                "status": "running", "message": "正在读取最新消息并发送",
            })
            validate_url(config["url"])
            if not config["cookie"]:
                raise MonitorError("请先配置网站登录 Cookie")
            self._validate_delivery(config)
            items = []
            circles = self._circle_names(config)
            if config.get("_test_post_id") or self._comparison:
                client = ForumClient(config)
                try:
                    identities = client.discover_circles(circles)
                    for circle_name, identity in identities.items():
                        items.extend(client.snapshot(
                            identity, circle_name, required_id=config.get("_test_post_id"),
                        ))
                finally:
                    client.close()
            else:
                for circle_name in circles:
                    items.extend(normalize_snapshot(
                        self._fetch_for_circle(config, circle_name, circles), config["url"],
                        config["newest_first"], circle_name,
                    ))
            item = latest_item(items)
            if not self._deliver(item, config, stop, lambda: None, testing=True):
                raise MonitorError("插件配置已变更，本次测试已停止")
            result.update(
                success=True, status="success",
                message=(
                    f"{self._delivery_status(config)}【{item['circle']}】最新一条，含 "
                    f"{len(item['images'])} 张图片、{len(item.get('documents', []))} 个 PDF；"
                    f"消息编号：{', '.join(map(str, self._message_ids(item))) or '接口未提供'}"
                    if self._delivery_confirmed(config) else
                    f"{self._delivery_status(config)}【{item['circle']}】，含 {len(item['images'])} 张图片、"
                    f"{len(item.get('documents', []))} 个 PDF（MP 通知未提供接收回执）"
                ),
                post_time=item["time"], images=len(item["images"]),
                documents=len(item.get("documents", [])), circle=item["circle"],
                confirmed=self._delivery_confirmed(config),
                message_ids=self._message_ids(item), receipts=item.get("receipts", []),
            )
            logger.info(
                f"论坛消息监控：测试最新一条 circle={item['circle']} "
                f"post_time={item['time']} images={len(item['images'])} "
                f"confirmed={result['confirmed']} message_ids={result['message_ids']}"
            )
        except Exception as error:
            result["message"] = str(error) if isinstance(error, MonitorError) else "测试失败，请检查浏览器及通知配置"
            logger.warning(f"论坛消息监控：{result['message']}")
        finally:
            self.save_data("last_test", result)
            if acquired:
                self._run_lock.release()
        return result

    def get_service(self) -> list:
        if not self.get_state():
            return []
        return [{
            "id": "ZxForumMonitor.Check",
            "name": "论坛消息监控",
            "trigger": build_check_trigger(),
            "func": self.check,
            "kwargs": {"max_instances": 1, "coalesce": True},
        }]

    def _load_state(self, key: str) -> dict:
        value = self.get_data(f"state_{key}")
        if value is None:
            return new_state()
        if (
            not isinstance(value, dict)
            or not isinstance(value.get("seen"), list)
            or not isinstance(value.get("pending"), list)
            or not isinstance(value.get("history"), list)
            or not isinstance(value.get("initialized"), bool)
        ):
            raise MonitorError("监控记录损坏，已停止本轮处理以避免重复转发")
        return {**new_state(), **copy.deepcopy(value)}

    def _save_state(self, key: str, state: dict) -> None:
        self.save_data(f"state_{key}", copy.deepcopy(state))

    def check(self) -> dict:
        if self._comparison and (
            self._comparison.realtime_only()
            or self._comparison.read().get("phase") in ("starting", "running", "finishing")
        ):
            return {"status": "comparison_running", "message": "后台监听运行中，暂停整页轮询"}
        if self._test_lock.locked():
            return {"status": "test_pending"}
        if not self._run_lock.acquire(blocking=False):
            return {"status": "busy"}
        config = dict(self._config)
        stop = self._stop
        key = None
        state = None
        try:
            if stop.is_set():
                return {"status": "stopped"}
            circles = self._circle_names(config)
            key = source_key(
                config["url"], config["item_selector"], config["content_selector"], circles[0],
            )
            state = self._load_state(key)
            state["last_check"] = beijing_now()
            url = validate_url(config["url"])
            if not config["cookie"]:
                raise MonitorError("请先配置网站登录 Cookie")
            if not config["item_selector"]:
                raise MonitorError("请配置消息条目 CSS")
            results = []
            for circle_name in circles:
                key = source_key(
                    config["url"], config["item_selector"], config["content_selector"], circle_name,
                )
                state = self._load_state(key)
                state["last_check"] = beijing_now()
                snapshot_error = None
                count = 0
                try:
                    payload = self._fetch_for_circle(config, circle_name, circles)
                    if isinstance(payload, dict) and payload.get("meta"):
                        meta = payload["meta"]
                        logger.info(
                            f"论坛消息监控：页面诊断 url={meta.get('url', '')} "
                            f"title={meta.get('title', '')} circle={circle_name} "
                            f"circle_id={meta.get('circleId', '')} "
                            f"image_count={meta.get('imageCount', '')} "
                            f"document_count={meta.get('documentCount', '')} "
                            f"item_count={meta.get('itemCount', '')}"
                        )
                    items = normalize_snapshot(
                        payload, url, config["newest_first"], circle_name,
                    )
                    logger.info(
                        f"论坛消息监控：已核验圈子 {circle_name} posts={len(items)} "
                        f"images={sum(len(item['images']) for item in items)} "
                        f"documents={sum(len(item.get('documents', [])) for item in items)}"
                    )
                    if stop.is_set():
                        return {"status": "stopped"}
                    if self._comparison:
                        state["document_reserved"] = self._comparison.document_reservations(circle_name)
                        state["image_reserved"] = self._comparison.image_reservations(circle_name)
                    else:
                        state.pop("document_reserved", None)
                        state.pop("image_reserved", None)
                    count = stage_snapshot(
                        state, items, config["send_existing"], config["backfill_since"],
                    )
                    if circle_name == DEFAULT_CIRCLE and config["holdings_enabled"]:
                        self._process_holdings(key, state, items, config, stop)
                    if stop.is_set():
                        return {"status": "stopped"}
                    state["last_success"] = beijing_now()
                    self._save_state(key, state)
                except MonitorError as error:
                    snapshot_error = error
                holding_sent = (
                    self._flush_holding_pending(key, state, config, stop)
                    if config["holdings_enabled"] else 0
                )
                sent = self._flush_pending(key, state, config, stop)
                if snapshot_error:
                    raise snapshot_error
                state["last_error"] = ""
                self._save_state(key, state)
                results.append({
                    "circle": circle_name, "discovered": count,
                    "submitted": sent, "holdings_submitted": holding_sent,
                })
            return {
                "status": "ok", "circles": results,
                "discovered": sum(item["discovered"] for item in results),
                "submitted": sum(item["submitted"] for item in results),
                "holdings_submitted": sum(item["holdings_submitted"] for item in results),
            }
        except Exception as error:
            message = (
                str(error) if isinstance(error, MonitorError)
                else f"监控执行异常（{type(error).__name__}），请检查浏览器及通知配置"
            )
            logger.warning(f"论坛消息监控：{message}")
            if state is not None and key is not None:
                state["last_error"] = message
                self._save_state(key, state)
                self._notify_error(key, state, config, message, stop)
            return {"status": "error", "message": message}
        finally:
            self._run_lock.release()

    def _fetch_snapshot(self, config: dict, circle_name: str | None = None) -> dict:
        from app.helper.browser import PlaywrightHelper

        script = Path(__file__).with_name("extract.js").read_text(encoding="utf-8")
        select_script = Path(__file__).with_name("select_circle.js").read_text(encoding="utf-8")
        stop = self._stop
        target_circle = circle_name or config["circle_name"]

        def handler(page):
            try:
                if urlsplit(page.url).hostname != "pc.zx017.net":
                    return {"error": "login"}
                if config["authorization"]:
                    page.evaluate(
                        "value => localStorage.setItem('Authorization', value)",
                        config["authorization"],
                    )
                    page.goto(config["url"], wait_until="domcontentloaded", timeout=45000)
                circle = page.evaluate(select_script, {"circleName": target_circle})
                if not isinstance(circle, dict) or circle.get("error"):
                    return circle or {"error": "circle"}
                if circle.get("reload"):
                    page.goto(config["url"], wait_until="domcontentloaded", timeout=45000)
                return page.evaluate(script, {
                    "itemSelector": config["item_selector"],
                    "contentSelector": config["content_selector"],
                    "emptySelector": config["empty_selector"],
                    "maxItems": MAX_ITEMS,
                    "circleId": circle["circleId"],
                    "circleName": target_circle,
                })
            except Exception:
                # Browser exceptions can embed URLs, request headers or tokens.
                return {"error": "browser"}

        # The host helper returns None when Chromium exits during launch.
        # Retry only page reads, before any notification can be submitted.
        for attempt in range(2):
            if stop.is_set():
                return {"error": "stopped"}
            try:
                payload = PlaywrightHelper().action(
                    url=config["url"],
                    callback=handler,
                    cookies=config["cookie"],
                    headless=True,
                    timeout=60,
                )
            except Exception:
                payload = None
            if isinstance(payload, dict) and payload.get("error") != "browser":
                return payload
            if attempt == 0:
                logger.warning("论坛消息监控：MP 浏览器暂时不可用，2 秒后重新读取页面")
                if stop.wait(2):
                    return {"error": "stopped"}
        return {"error": "browser"}

    def _flush_pending(self, key: str, state: dict, config: dict, stop) -> int:
        submitted = 0
        while state["pending"] and submitted < config["max_send"]:
            if stop.is_set():
                break
            item = state["pending"][0]
            def persist():
                sent = set(state.setdefault("document_sent", {}).get(item["key"], []))
                for file in (item.get("documents") or [])[:item.get("next_document", 0)]:
                    sent.add(document_key(file))
                if sent:
                    state["document_sent"][item["key"]] = sorted(sent)
                images = set(state.setdefault("image_sent", {}).get(item["key"], []))
                images.update(
                    image_key(image) for image in (item.get("images") or [])[:item.get("next_image", 0)]
                )
                state["image_sent"][item["key"]] = sorted(images)
                self._save_state(key, state)

            if not self._deliver(item, config, stop, persist):
                return submitted
            state["pending"].pop(0)
            state["history"].append({
                "date": beijing_now(),
                "title": item["title"] or item["text"][:80] or "图片消息",
                "author": item["author"],
                "circle": item.get("circle") or config["circle_name"],
                "link": item["link"],
                "status": self._delivery_status(config),
                "message_ids": self._message_ids(item),
                "images": len(item.get("images") or []) if (
                    not item.get("attachment_only") or item.get("attachment_images")
                ) else 0,
                "image_ids": [image_key(image) for image in item.get("images", [])],
                "documents": len(item.get("documents") or []),
                "document_ids": item.get("document_ids") or [],
                "attachment_only": bool(item.get("attachment_only")),
            })
            state["history"] = state["history"][-MAX_HISTORY:]
            self._save_state(key, state)
            submitted += 1
        return submitted

    def _process_holdings(self, key, state, items, config, stop) -> None:
        try:
            from app.helper.image import ImageHelper

            def fetch(image):
                content = ImageHelper().fetch_image(image)
                if not content:
                    raise HoldingsError("持仓截图原图读取失败")
                return content

            if self._holdings_retry.is_set():
                for observation in state.get("holdings_images", {}).values():
                    if observation.get("status") in {"retry", "review"}:
                        observation.update(status="retry", retry_at=0, attempts=0)
                self._holdings_retry.clear()
            count = replay_images(
                state, items, fetch, recognize_image, stop,
                lambda: self._save_state(key, state) if not stop.is_set() else None,
            )
            if count:
                logger.info(
                    f"论坛消息监控：持仓计算 images={count} "
                    f"positions={len(state.get('holdings_portfolio', {}).get('positions', {}))} "
                    f"complete={state.get('holdings_portfolio', {}).get('complete', False)}"
                )
        except Exception as error:
            state["holdings_last_error"] = (
                str(error) if isinstance(error, HoldingsError)
                else "持仓计算暂时失败，保留已有持仓"
            )
        if not stop.is_set():
            self._save_state(key, state)

    def _flush_holding_pending(self, key: str, state: dict, config: dict, stop) -> int:
        submitted = 0
        while state.get("holdings_pending"):
            if stop.is_set():
                break
            event = state["holdings_pending"][0]
            try:
                receipt = self._post_telegram(
                    config, event["title"], event["text"], event.get("link", ""),
                )
            except Exception:
                state["holdings_last_error"] = "持仓报告发送失败，已保留至下次重试"
                self._save_state(key, state)
                break
            event.setdefault("message_ids", [])
            if receipt:
                event["message_ids"].append(receipt["message_id"])
            state["holdings_pending"].pop(0)
            state["holdings_last_sent"] = beijing_now()
            state["holdings_message_ids"] = event["message_ids"]
            logger.info(f"论坛消息监控：持仓报告发送完成 message_ids={event['message_ids']}")
            self._save_state(key, state)
            submitted += 1
        return submitted

    def _deliver(self, item, config, stop, persist, testing=False) -> bool:
        channels = self._delivery_channels(config)
        if channels == ["telegram"] and not item.get("channel_progress"):
            return self._deliver_channel(item, config, stop, persist, testing)
        progress = item.setdefault("channel_progress", {})
        if "telegram" in channels and "telegram" not in progress:
            progress["telegram"] = {
                key: copy.deepcopy(item[key])
                for key in ("next_part", "next_image", "next_document", "receipts") if key in item
            } if "wecom" not in progress else {}
        errors = []
        for channel in channels:
            if stop.is_set():
                return False
            local = self._channel_item(item, channel)

            def checkpoint():
                self._checkpoint_channel(item, channel, local, channels)
                persist()

            try:
                if not self._deliver_channel(
                    local, {**config, "_delivery_channel": channel}, stop, checkpoint, testing,
                ):
                    return False
            except MonitorError as error:
                errors.append(error)
        if errors:
            raise errors[0]
        return not stop.is_set()

    @staticmethod
    def _channel_item(item, channel):
        progress = item.get("channel_progress", {})
        saved = progress.get(channel)
        if saved is None:
            saved = {
                field: copy.deepcopy(item[field]) for field in DELIVERY_FIELDS if field in item
            } if channel == "telegram" and "wecom" not in progress else {}
        local = {
            key: copy.deepcopy(value) for key, value in item.items()
            if key not in (*DELIVERY_FIELDS, "channel_progress")
        }
        local.update(copy.deepcopy(saved))
        return local

    @staticmethod
    def _checkpoint_channel(item, channel, local, channels):
        progress = item.setdefault("channel_progress", {})
        progress.setdefault(channel, {}).update({
            field: copy.deepcopy(local[field]) for field in DELIVERY_FIELDS if field in local
        })
        for field in ("next_part", "next_image", "next_document"):
            item[field] = min(progress.get(name, {}).get(field, 0) for name in channels)
        item["receipts"] = [
            receipt for name in channels for receipt in progress.get(name, {}).get("receipts", [])
        ]

    def _deliver_channel(self, item, config, stop, persist, testing=False) -> bool:
        title = f"【{item.get('circle') or config['circle_name']}】{item['title'] or '论坛新消息'}"
        method = item.get("delivery_method")
        if method in METHODS:
            title = f"【{METHODS[method]}】{title}"
        if testing:
            title = f"【测试】{title}"
        try:
            parts = notification_parts(item)
            if item.get("detected_at"):
                parts[0] = f"发现时间（北京时间）：{item['detected_at']}\n\n{parts[0]}"
            if item.get("test_note"):
                parts[0] = f"{item['test_note']}\n\n{parts[0]}"
            if item.get("attachment_only") or item.get("media_only"):
                parts = []
            wecom = config.get("_delivery_channel") == "wecom"
            if wecom:
                parts = [
                    chunk for part in parts
                    for chunk in wecom_text_parts(title, part, item["link"])
                ]
            for index in range(int(item.get("next_part", 0)), len(parts)):
                if stop.is_set():
                    return False
                heading = f"{title} ({index + 1}/{len(parts)})" if len(parts) > 1 else title
                receipt = self._post_telegram(
                    config, "" if wecom else heading, parts[index], "" if wecom else item["link"],
                )
                if receipt:
                    item.setdefault("receipts", []).append(receipt)
                item["next_part"] = index + 1
                persist()
            images = [] if item.get("attachment_only") and not item.get("attachment_images") else (item.get("images") or [])
            for index in range(int(item.get("next_image", 0)), len(images)):
                if stop.is_set():
                    return False
                if wecom and item.get("next_image_caption", 0) <= index:
                    caption = wecom_text_parts(title, f"图片 {index + 1}/{len(images)}", "")[0]
                    item.setdefault("receipts", []).append(self._post_telegram(config, "", caption, ""))
                    item["next_image_caption"] = index + 1
                    persist()
                receipt = self._post_telegram(
                    config, title, f"图片 {index + 1}/{len(images)}",
                    item["link"], image=images[index],
                )
                if receipt:
                    item.setdefault("receipts", []).append(receipt)
                item["next_image"] = index + 1
                persist()
            documents = item.get("documents") or []
            if wecom and documents:
                item["skipped_document_ids"] = [document_key(file) for file in documents]
                item["next_document"] = len(documents)
                persist()
                return not stop.is_set()
            for index in range(int(item.get("next_document", 0)), len(documents)):
                if stop.is_set():
                    return False
                document = documents[index]
                document_bytes = self._fetch_document(document["url"], config)
                receipt = self._post_telegram(
                    config, title, f"PDF {index + 1}/{len(documents)}",
                    item["link"], document=(document["name"], document_bytes),
                )
                if receipt:
                    item.setdefault("receipts", []).append(receipt)
                item["next_document"] = index + 1
                persist()
        except MonitorError:
            raise
        except Exception as error:
            message = "测试通知提交失败，可再次点击测试按钮" if testing else (
                "通知提交失败，未完成消息将在下次检查重试"
            )
            raise MonitorError(message) from error
        return not stop.is_set()

    @staticmethod
    def _message_ids(item):
        return [row["message_id"] for row in item.get("receipts", []) if row.get("message_id") is not None]

    @staticmethod
    def _delivery_channels(config):
        channels = []
        if config.get("telegram_enabled", True):
            channels.append("telegram")
        if config.get("wecom_enabled"):
            channels.append("wecom")
        if not channels:
            raise MonitorError("请至少启用 Telegram 或企业微信推送")
        return channels

    @classmethod
    def _delivery_confirmed(cls, config):
        channels = cls._delivery_channels(config)
        return "telegram" not in channels or bool(config["telegram_bot_token"])

    @classmethod
    def _delivery_status(cls, config):
        return "；".join(
            ("Telegram 已确认接收" if config["telegram_bot_token"] else "已提交 MP 通知")
            if channel == "telegram" else "企业微信已接受发送"
            for channel in cls._delivery_channels(config)
        )

    def _validate_delivery(self, config):
        for channel in self._delivery_channels(config):
            if channel == "wecom":
                self._wecom_client(config)
            else:
                self._direct_client(config)

    def _wecom_client(self, config):
        keys = ("wecom_mode", "wecom_corp_id", "wecom_secret", "wecom_agent_id",
                "wecom_to_user", "wecom_api_url", "wecom_webhook")
        identity = tuple(config.get(key) for key in keys)
        with self._wecom_lock:
            if self._wecom_cached is None or self._wecom_cached[0] != identity:
                self._wecom_cached = (identity, DirectWeCom(config))
            return self._wecom_cached[1]

    @staticmethod
    def _direct_client(config):
        if not config["telegram_bot_token"]:
            return None
        from app.core.config import settings

        return DirectTelegram(
            config["telegram_bot_token"], config["telegram_userid"],
            proxies=settings.PROXY if config["telegram_use_proxy"] else None,
        )

    def _fetch_document(self, url: str, config: dict) -> bytes:
        if not safe_document(url, config["url"], allow_candidate=True):
            raise MonitorError("PDF 地址不受支持，文件尚未提交")
        try:
            import requests
            from app.core.config import settings
            headers = {}
            if urlsplit(url).hostname == "pc.zx017.net":
                headers["Cookie"] = config["cookie"]
                if config["authorization"]:
                    headers["Authorization"] = config["authorization"]
            with requests.Session() as session:
                session.trust_env = False
                response = session.get(
                    url, headers=headers,
                    proxies=settings.PROXY if config["telegram_use_proxy"] else None,
                    timeout=(10, 45), allow_redirects=False, stream=True,
                )
                if response.status_code != 200:
                    raise MonitorError("PDF 下载失败，文件尚未提交")
                chunks = []
                size = 0
                try:
                    for chunk in response.iter_content(65536):
                        size += len(chunk)
                        if size > 50 * 1024 * 1024:
                            raise MonitorError("PDF 超过 Telegram 文件大小限制，文件尚未提交")
                        chunks.append(chunk)
                finally:
                    response.close()
                content = b"".join(chunks)
                if not content.lstrip().startswith(b"%PDF-"):
                    raise MonitorError("附件不是有效 PDF，文件尚未提交")
                return content
        except MonitorError:
            raise
        except Exception:
            raise MonitorError("PDF 下载失败，文件尚未提交") from None

    def _post_telegram(
        self, config: dict, title: str, text: str, link: str, image=None, document=None,
    ):
        channel = config.get("_delivery_channel")
        if channel is None and (config.get("wecom_enabled") or not config.get("telegram_enabled", True)):
            receipts, errors = [], []
            for target in self._delivery_channels(config):
                try:
                    if target == "wecom" and image is None and document is None:
                        for chunk in wecom_text_parts(title, text, link):
                            receipts.append(self._post_telegram(
                                {**config, "_delivery_channel": target}, "", chunk, "",
                            ))
                    else:
                        receipts.append(self._post_telegram(
                            {**config, "_delivery_channel": target}, title, text, link,
                            image=image, document=document,
                        ))
                except MonitorError as error:
                    errors.append(error)
            if errors:
                raise errors[0]
            return {
                "message_id": None, "confirmed": self._delivery_confirmed(config),
                "receipts": receipts,
            }
        if channel == "wecom":
            client = self._wecom_client(config)
        else:
            client = self._direct_client(config)
        image_bytes = None
        if image:
            from app.helper.image import ImageHelper

            # Telegram uses this same cached fetcher; refuse its text-only fallback.
            image_bytes = ImageHelper().fetch_image(image)
            if not image_bytes:
                raise MonitorError("原图读取失败，图片尚未提交")
        if client:
            if channel == "wecom" and image and config.get("wecom_image_mode") == "news":
                return client.send_image_card(title, text, link, image)
            return client.send(title, text, link, image=image_bytes, document=document)
        if document is not None:
            raise MonitorError("PDF 文件转发需要配置插件的独立 Bot Token 和 Chat ID")
        self.post_message(
            channel=MessageChannel.Telegram,
            mtype=NotificationType.Plugin,
            title=title,
            text=text,
            link=link,
            userid=config["telegram_userid"] or None,
            image=image,
        )

    def _notify_error(self, key, state, config, message, stop) -> None:
        if stop.is_set() or not config["notify_errors"]:
            return
        now = time.time()
        if now - state["last_notice_at"] < 6 * 3600:
            return
        try:
            self._post_telegram(
                config, "论坛消息监控异常", message, DEFAULT_URL,
            )
            state["last_notice_at"] = now
            self._save_state(key, state)
        except Exception:
            logger.warning("论坛消息监控：异常提醒提交失败")

    def get_form(self) -> tuple:
        controls = [
            ("VSwitch", "enabled", "启用监控", 4, {}),
            ("VSwitch", "onlyonce", "立即检查一次", 4, {}),
            ("VSwitch", "notify_errors", "异常通知", 4, {}),
            ("VTextField", "url", "监控页面地址", 12, {}),
            ("VTextField", "circle_names", "监控圈子（多个用逗号分隔）", 12, {}),
            ("VTextField", "backfill_since", "补发起始时间（北京时间，可留空）", 12, {}),
            ("VTextField", "cookie", "网站 Cookie", 12, {
                "type": "password", "autocomplete": "new-password",
            }),
            ("VTextField", "authorization", "网站 Authorization（如需）", 12, {
                "type": "password", "autocomplete": "new-password",
            }),
            ("VTextField", "timezone", "时区（北京时间）", 12, {"readonly": True}),
            ("VSwitch", "telegram_enabled", "Telegram 推送", 12, {}),
            ("VTextField", "telegram_bot_token", "独立 Bot Token", 12, {
                "type": "password", "autocomplete": "new-password",
            }),
            ("VTextField", "telegram_userid", "接收人的 Chat ID", 6, {}),
            ("VSwitch", "telegram_use_proxy", "独立 bot 使用 MP 代理", 6, {}),
            ("VSwitch", "wecom_enabled", "企业微信推送", 12, {}),
            ("VSelect", "wecom_mode", "企业微信推送方式", 12, {
                "items": [
                    {"title": "自建应用", "value": "app"},
                    {"title": "群机器人", "value": "robot"},
                ],
            }),
            ("VSelect", "wecom_image_mode", "企业微信图片发送方式", 12, {
                "items": [
                    {"title": "上传原图附件", "value": "upload"},
                    {"title": "图文卡片（使用原图地址）", "value": "news"},
                ],
            }),
            ("VTextField", "wecom_corp_id", "企业微信 Corp ID（企业 ID）", 6, {}),
            ("VTextField", "wecom_agent_id", "企业微信 Agent ID（应用 ID）", 6, {}),
            ("VTextField", "wecom_secret", "企业微信应用 Secret", 12, {
                "type": "password", "autocomplete": "new-password",
            }),
            ("VTextField", "wecom_to_user", "企业微信接收成员 User ID（多个用 | 分隔，全部填 @all）", 12, {}),
            ("VTextField", "wecom_api_url", "企业微信消息代理地址（自建应用，支持 HTTP/HTTPS）", 12, {
                "hint": "与 MP 企业微信通知中的代理地址相同；留空使用官方接口。",
                "persistent-hint": True,
            }),
            ("VTextField", "wecom_webhook", "企业微信群机器人 Webhook（仅群机器人填写）", 12, {
                "type": "password", "autocomplete": "new-password",
            }),
            ("VSwitch", "send_existing", "首次转发已有消息", 6, {}),
            ("VSwitch", "holdings_enabled", "计算实战教学持仓", 6, {}),
            ("VSwitch", "comparison_enabled", "后台实时监听与接口检查", 6, {}),
            ("VSelect", "delivery_mode", "转发模式", 6, {
                "items": [
                    {"title": "持续实时转发（接口仅备用检查）", "value": "realtime"},
                    {"title": "24 小时双路对比（两路均转发）", "value": "comparison"},
                ],
            }),
            ("VTextField", "fast_interval", "备用接口检查间隔（秒）", 6, {
                "type": "number", "min": 5, "max": 60,
            }),
            ("VSwitch", "newest_first", "列表新消息在上", 6, {}),
            ("VTextField", "max_send", "每轮最多转发条数", 6, {
                "type": "number", "min": 1, "max": 100,
            }),
            ("VTextField", "item_selector", "消息条目 CSS", 12, {}),
            ("VTextField", "content_selector", "条目内正文 CSS（可留空）", 12, {}),
            ("VTextField", "empty_selector", "空列表提示 CSS（可留空）", 12, {}),
        ]
        return [{
            "component": "VForm",
            "content": [{
                "component": "VRow",
                "content": [{
                    "component": "VCol",
                    "props": {"cols": 12, "md": width},
                    "content": [{
                        "component": component,
                        "props": {"model": model, "label": label, **props},
                    }],
                } for component, model, label, width, props in controls],
            }, {
                "component": "VTextField",
                "props": {
                    "label": "检查频率（北京时间）",
                    "model-value": SCHEDULE_SUMMARY,
                    "readonly": True,
                },
            }],
        }], self._defaults()

    def get_page(self) -> list:
        config = self._config
        states = []
        combined_history = []
        try:
            for circle_name in self._circle_names(config):
                key = source_key(
                    config["url"], config["item_selector"], config["content_selector"], circle_name,
                )
                states.append((circle_name, self._load_state(key)))
            state = states[0][1]
            combined_history = [
                {
                    **item,
                    "circle": item.get("circle") or circle_name,
                    "documents": item.get("documents", 0),
                }
                for circle_name, circle_state in states for item in circle_state["history"]
            ]
            combined_history.sort(key=lambda item: item.get("date", ""), reverse=True)
            summary = (
                f"监控：{'已启用' if self.get_state() else '未启用'}　"
                f"圈子：{'、'.join(self._circle_names(config))}　"
                f"基线：{'已建立' if all(item[1]['initialized'] for item in states) else '部分建立'}　"
                f"待发送：{sum(len(item[1]['pending']) for item in states)}　"
                f"最近检查：{max((beijing_time(item[1]['last_check']) for item in states), default='-')}　"
                f"最近成功：{max((beijing_time(item[1]['last_success']) for item in states), default='-')}　"
                f"时区：北京时间（UTC+8）"
            )
        except MonitorError as error:
            state = new_state()
            state["last_error"] = str(error)
            summary = "监控记录异常"
        content = [
            {"component": "div", "text": summary},
            {"component": "div", "text": "通知标题会标明来源圈子。Telegram 转发正文、图片和 PDF；企业微信仅转发正文和图片。"},
            {
                "component": "div",
                "text": (
                    f"持仓计算：{'OCR 已安装' if runtime_status()['rapidocr'] else '需要重新安装插件以安装 OCR 依赖'}；"
                    f"当前持仓图片：{len(state.get('holdings_images', {}))}；"
                    f"待发送更新：{len(state.get('holdings_pending', []))}"
                ),
            },
            {"component": "div", "text": f"定时：{SCHEDULE_SUMMARY}"},
            {
                "component": "VBtn",
                "props": {
                    "color": "primary", "class": "my-3",
                    "prepend-icon": "mdi-send",
                },
                "text": "测试最新一条",
                "events": {"click": {
                    "api": "plugin/ZxForumMonitor/test_latest", "method": "POST", "params": {},
                }},
            },
            {
                "component": "VBtn",
                "props": {
                    "variant": "text", "class": "my-3 ml-2",
                    "prepend-icon": "mdi-message-check",
                    "disabled": not config.get("wecom_enabled"),
                },
                "text": "测试企业微信",
                "events": {"click": {
                    "api": "plugin/ZxForumMonitor/test_wecom", "method": "POST", "params": {},
                }},
            },
            {
                "component": "VBtn",
                "props": {
                    "variant": "text", "class": "my-3 ml-2",
                    "prepend-icon": "mdi-file-image",
                    "disabled": not config.get("wecom_enabled"),
                },
                "text": "测试企业微信图片",
                "events": {"click": {
                    "api": "plugin/ZxForumMonitor/test_wecom_media", "method": "POST", "params": {},
                }},
            },
            {
                "component": "VBtn",
                "props": {
                    "variant": "text", "class": "my-3 ml-2",
                    "prepend-icon": "mdi-image",
                    "disabled": not config.get("wecom_enabled"),
                },
                "text": "测试企业微信图片卡片",
                "events": {"click": {
                    "api": "plugin/ZxForumMonitor/test_wecom_image", "method": "POST", "params": {},
                }},
            },
            {
                "component": "VBtn",
                "props": {
                    "variant": "text", "class": "my-3 ml-2",
                    "prepend-icon": "mdi-refresh",
                },
                "text": "刷新测试结果",
                "events": {"click": {
                    "api": "plugin/ZxForumMonitor/test_status", "method": "GET", "params": {},
                }},
            },
        ]
        last_test = self.get_data("last_test")
        comparison = self.api_comparison_status()
        if comparison["phase"] != "idle":
            stats = comparison["stats"]
            rt = stats["realtime"]
            content.extend([{
                "component": "VAlert",
                "props": {"type": "info", "variant": "tonal", "class": "mb-3"},
                "text": (
                    (f"持续实时转发：{comparison['phase']}；接口仅备用检查，不转发；"
                     if comparison["continuous"] else
                     f"双路试验：{comparison['phase']}；截止 {comparison['ends_at']}；")
                    +
                    f"实时：{'已订阅' if rt['subscribed'] else '已连接' if rt['connected'] else '未连接'}；"
                    f"有效事件 {rt['events']}；"
                    f"接口检查成功/失败 {stats['fast']['successes']}/{stats['fast']['failures']}；"
                    f"待发送：实时 {comparison['pending']['realtime']}、接口 {comparison['pending']['fast']}。"
                    f" 通道待发：TG {comparison['channel_pending'].get('telegram', 0)}、"
                    f"微信 {comparison['channel_pending'].get('wecom', 0)}。"
                    f" {comparison['manager_error']} {rt['last_error']} {stats['fast']['last_error']}"
                    f" 最近转发错误：{rt.get('last_delivery_error') or '无'}"
                ),
            }, {
                "component": "VBtn",
                "props": {"variant": "text", "prepend-icon": "mdi-send-check"},
                "text": "测试最新一条" if comparison["continuous"] else "测试双路转发通道",
                "events": {"click": {
                    "api": "plugin/ZxForumMonitor/test_comparison", "method": "POST", "params": {},
                }},
            }, {
                "component": "VBtn",
                "props": {"variant": "text", "prepend-icon": "mdi-refresh"},
                "text": "刷新监听状态" if comparison["continuous"] else "刷新双路试验结果",
                "events": {"click": {
                    "api": "plugin/ZxForumMonitor/comparison_status", "method": "GET", "params": {},
                }},
            }])
        if isinstance(last_test, dict):
            content.append({
                "component": "VAlert",
                "props": {
                    "type": (
                        "info" if last_test.get("status") in ("queued", "running")
                        else "success" if last_test.get("success") else "warning"
                    ),
                    "variant": "tonal", "class": "mb-3",
                },
                "text": f"最近测试：{beijing_time(last_test.get('date', ''))}　{last_test.get('message', '')}",
            })
        if state["last_error"]:
            content.append({
                "component": "VAlert",
                "props": {"type": "warning", "variant": "tonal"},
                "text": state["last_error"],
            })
        if state.get("holdings_last_error"):
            content.append({
                "component": "VAlert",
                "props": {"type": "warning", "variant": "tonal"},
                "text": f"持仓图片计算：{state['holdings_last_error']}",
            })
        if config["holdings_enabled"]:
            portfolio = state.get("holdings_portfolio") or {}
            content.extend([{
                "component": "pre",
                "props": {"style": "white-space: pre-wrap; overflow-wrap: anywhere;"},
                "text": format_positions(portfolio),
            }, {
                "component": "VBtn",
                "props": {
                    "variant": "text", "class": "my-3",
                    "prepend-icon": "mdi-refresh",
                },
                "text": "重新计算持仓",
                "events": {"click": {
                    "api": "plugin/ZxForumMonitor/recalculate_holdings",
                    "method": "POST", "params": {},
                }},
            }])
        content.append({
            "component": "VDataTableVirtual",
            "props": {
                "headers": [
                    {"title": "时间（北京时间）", "key": "date"},
                    {"title": "消息", "key": "title"},
                    {"title": "作者", "key": "author"},
                    {"title": "圈子", "key": "circle"},
                    {"title": "推送方式", "key": "delivery_method"},
                    {"title": "发现时间", "key": "detected_at"},
                    {"title": "状态", "key": "status"},
                    {"title": "图片", "key": "images"},
                    {"title": "PDF", "key": "documents"},
                    {"title": "原文", "key": "link"},
                ],
                "items": [
                    {**item, "date": beijing_time(item.get("date", ""))}
                    for item in combined_history[:MAX_HISTORY]
                ],
                "height": "30rem",
                "density": "compact",
                "fixed-header": True,
            },
        })
        return [{"component": "VContainer", "content": content}]

    def stop_service(self) -> None:
        self._stop.set()

    def close(self) -> None:
        self.stop_service()
