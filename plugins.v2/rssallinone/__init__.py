"""RSS All-in-One framework plugin for MoviePilot V2."""

from __future__ import annotations

import json
import hashlib
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import parse_qs

from app.log import logger
from app.plugins import _PluginBase

from .capabilities import runtime_capabilities
from .clouddrive_client import CloudDriveClient
from .database import SQLiteStore, utc_now
from .external_controls import (
    CatchupSwitchClient,
    EmbyScanClient,
    ExternalControlBundle,
    ScanSystemClient,
)
from .file_manager import FILE_BATCH_TASK_TYPE, FileManagerError, LocalFileManagerService
from .file_hashes import FileHashCache, FileHashWorker
from .media_analysis import MediaAnalysisService
from .file_sources import FileSourceIndexer
from .inventory import LocalInventoryChecker
from .layout import LibraryLayout, default_layout_config
from .list_views import compact_card, episode_check, year_check
from .media_actions import (
    MediaActionError,
    MediaActionService,
    MediaInventoryRefreshService,
)
from .pending_import import ACTIVE_WATCH_STATES, PendingImportConfig, PendingImportCoordinator
from .qb_presence import QbPresenceCheckService
from .qb_sync import (
    MoviePilotQbGateway,
    QB_TASK_TYPE,
    QbSyncService,
    RssTaskQbScope,
    _manual_mandarin_category_policy,
)
from .rss_rename import QbSourceRenameService, task_name_sync_pending
from .rss_feed import RssFeedError, RssPreviewService
from .rss_execute import RSS_RUN_TASK_TYPE, RssExecutionError, RssExecutionService, MoviePilotRssGateway
from .rss_site_labels import (
    ChdHrError,
    CHD_HR_PAGE_SIZE,
    chd_hr_list_url,
    chd_hr_page_url,
    identify_site_kind,
    parse_chd_hr_torrent_ids,
    count_chd_hr_torrent_links,
    parse_chd_hr_total_count,
)
from .rss_tasks import build_rss_trigger, normalize_rss_tasks


PLUGIN_ID = "RssAllInOne"
PLUGIN_DIR = Path(__file__).resolve().parent
RSS_MAX_CONCURRENT_RUNS = 2


def _recognized_media_category(record: Dict[str, Any], details: Dict[str, Any]) -> str:
    candidates = [
        (details.get("inventory") or {}).get("category"),
        details.get("automatic_category"),
        (details.get("media") or {}).get("category"),
    ]
    if "recognition_state" not in record:
        candidates.append(record.get("category"))
    for value in candidates:
        text = str(value or "").strip()
        if text and text not in {"未识别", "未分类"}:
            return text
    return ""


class RssAllInOne(_PluginBase):
    plugin_name = "RSS一条龙"
    plugin_desc = "统一管理 PT RSS、qBittorrent、媒体识别与硬链接入库流程。"
    plugin_icon = (
        "https://raw.githubusercontent.com/tony3080/MoviePilot-Plugins1/"
        "main/plugins.v2/rssallinone/assets/dragon.png"
    )
    plugin_version = "1.1.44"
    plugin_author = "tony3080"
    author_url = "https://github.com/tony3080"
    plugin_config_prefix = "rssallinone_"
    plugin_order = 45
    auth_level = 2

    _enabled = False
    _database_filename = "rssallinone.db"
    _rss_enabled = True
    _inventory_root = ""
    _cd2_grpc_addr = ""
    _cd2_token = ""
    _cd2_plugin_staging_root = ""
    _cd2_dest_root = ""
    _pending_import_cron = "0 1 * * *"
    _catchup_base_url = ""
    _catchup_page_id = ""
    _catchup_token = ""
    _scan_base_url = ""
    _scan_username = ""
    _scan_password = ""
    _scan_setting_name = ""
    _scan_target_name = ""
    _emby_scan_base_url = ""
    _emby_scan_api_key = ""
    _scan_callback_secret = ""
    _scan_callback_server_name = ""
    _scan_callback_server_id = ""
    _scan_callback_task_id = ""
    _scan_callback_task_name = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._store: Optional[SQLiteStore] = None
        self._startup_error = ""
        self._qb_refresh_lock = threading.Lock()
        self._manual_refresh_lock = threading.Lock()
        self._manual_refresh_stop_event = threading.Event()
        self._manual_refresh_task_id = ""
        self._manual_refresh_selected_task_id = ""
        self._manual_refresh_run_mode = "all"
        self._manual_mandarin_repair_lock = threading.Lock()
        self._qb_delete_lock = threading.Lock()
        self._qb_presence_lock = threading.Lock()
        self._rss_queue_lock = threading.RLock()
        self._rss_active_run_ids: Dict[str, str] = {}
        self._rss_active_downloaders: Dict[str, str] = {}
        self._media_action_lock = threading.Lock()
        self._file_scan_lock = threading.Lock()
        self._pending_import_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._rss_stop_event = threading.Event()
        self._runtime_config: Dict[str, Any] = {}
        self._chd_hr_cache: Dict[str, Any] = {}
        self._chd_hr_url_cache: Dict[str, str] = {}
        self._hr_deferred_lock = threading.Lock()
        self._hr_deferred_task_ids: set[str] = set()
        self._last_emby_callback_probe: Dict[str, Any] = {}
        self._source_routes: List[Dict[str, Any]] = []
        self._library_layout = LibraryLayout("", [])
        self._hash_worker = None
        self._source_indexer = None
        self._analysis_stop = threading.Event()

    def init_plugin(self, config: dict = None) -> None:
        config = config or {}
        self._runtime_config = deepcopy(config)
        defaults = self._default_config()
        self._enabled = bool(config.get("enabled", False))
        self._rss_enabled = bool(config.get("rss_enabled", True))
        self._database_filename = self._safe_database_filename(
            config.get("database_filename") or "rssallinone.db"
        )
        self._inventory_root = str(
            config.get("inventory_root", defaults["inventory_root"]) or ""
        ).strip()
        self._source_routes = deepcopy(
            config.get("source_routes", defaults["source_routes"])
        )
        self._library_layout = LibraryLayout.from_config(
            self._inventory_root,
            self._source_routes,
        )
        self._cd2_grpc_addr = str(config.get("cd2_grpc_addr") or "").strip()
        self._cd2_token = str(config.get("cd2_token") or "").strip()
        self._cd2_plugin_staging_root = str(
            config.get("cd2_plugin_staging_root") or ""
        ).strip()
        self._cd2_dest_root = str(config.get("cd2_dest_root") or "").strip()
        self._pending_import_cron = str(
            config.get("pending_import_cron") or defaults["pending_import_cron"]
        ).strip()
        self._catchup_base_url = str(config.get("catchup_base_url") or "").strip()
        self._catchup_page_id = str(config.get("catchup_page_id") or "").strip()
        self._catchup_token = str(config.get("catchup_token") or "").strip()
        self._scan_base_url = str(config.get("scan_base_url") or "").strip()
        self._scan_username = str(config.get("scan_username") or "").strip()
        self._scan_password = str(config.get("scan_password") or "").strip()
        self._scan_setting_name = str(config.get("scan_setting_name") or "").strip()
        self._scan_target_name = str(config.get("scan_target_name") or "").strip()
        self._emby_scan_base_url = str(
            config.get("emby_scan_base_url") or ""
        ).strip()
        self._emby_scan_api_key = str(
            config.get("emby_scan_api_key") or ""
        ).strip()
        self._scan_callback_secret = str(config.get("scan_callback_secret") or "").strip()
        self._scan_callback_server_name = str(
            config.get("scan_callback_server_name") or ""
        ).strip()
        self._scan_callback_server_id = str(
            config.get("scan_callback_server_id") or ""
        ).strip()
        self._scan_callback_task_id = str(
            config.get("scan_callback_task_id") or ""
        ).strip()
        self._scan_callback_task_name = str(
            config.get("scan_callback_task_name") or ""
        ).strip()

        self._startup_error = ""
        self._analysis_stop.set()
        self._analysis_stop = threading.Event()
        self._stop_event.clear()
        self._manual_refresh_stop_event.clear()
        if self._rss_enabled:
            self._rss_stop_event.clear()
        else:
            self._rss_stop_event.set()
        try:
            self._store = SQLiteStore(self._database_path())
            self._store.initialize()
            self._store.media_analysis = MediaAnalysisService(
                self._store, {**defaults, **config}, self._analysis_stop, logger,
            )
            self._store.media_analysis.recover()
            if self._source_indexer is not None:
                self._source_indexer.stop.set()
            self._source_indexer = None
            if self._enabled:
                self._source_indexer = FileSourceIndexer(self._store, logger)
                self._source_indexer.thread.start()
            if self._hash_worker is not None:
                self._hash_worker.cache.stop.set()
            self._hash_worker = None
            if self._enabled:
                self._hash_worker = FileHashWorker(
                    FileHashCache(self._store, threading.Event(), logger)
                )
                self._store.on_media_files_changed = self._hash_worker.submit
                for media_id in self._store.hash_candidate_ids():
                    self._hash_worker.submit(media_id)
            recovered = self._store.recover_incomplete_tasks(
                preserve_queued_types={RSS_RUN_TASK_TYPE}
            )
            if recovered:
                logger.warning(f"RSS一条龙：已终止 {recovered} 个重启前未完成的后台任务")
            cleaned_jobs = self._store.cleanup_completed_qb_delete_jobs()
            if cleaned_jobs:
                logger.info(f"RSS一条龙：已清理 {cleaned_jobs} 个历史 qB 删除计划")
            self._scheduled_background_task_cleanup()
            self._dispatch_rss_queue()
        except Exception as error:
            self._store = None
            self._startup_error = str(error)
            logger.error(f"RSS一条龙：初始化 SQLite 失败：{error}", exc_info=True)

    def get_state(self) -> bool:
        return self._enabled

    @staticmethod
    def get_command() -> List[Dict[str, Any]]:
        return []

    @staticmethod
    def get_render_mode() -> Tuple[str, str]:
        return "vue", "dist/assets"

    @staticmethod
    def get_sidebar_nav() -> List[Dict[str, Any]]:
        return [{
            "name": "RSS一条龙",
            "icon": "tabler:dragon",
            "path": "/rssallinone",
            "nav_key": "rssallinone",
        }]

    def get_form(self) -> Tuple[List[dict], Dict[str, Any]]:
        return [], self._default_config()

    @staticmethod
    def get_page() -> List[dict]:
        return []

    def get_service(self) -> List[Dict[str, Any]]:
        if not self._enabled or not self._store:
            return []
        services: List[Dict[str, Any]] = []
        try:
            from apscheduler.triggers.cron import CronTrigger

            for task in self._store.list_all_rss_tasks():
                if not task.get("enabled"):
                    continue
                config = task.get("config") if isinstance(task.get("config"), dict) else {}
                task_id = str(task.get("id") or "").strip()
                task_name = str(task.get("name") or task_id).strip()
                rss_url = str(config.get("rss_url") or "").strip()
                rss_cron = str(config.get("rss_cron") or "").strip()
                task_type = str(config.get("task_type") or "rss").strip().casefold()
                if task_type == "rss" and rss_url and rss_cron:
                    try:
                        trigger = build_rss_trigger(rss_cron)
                    except (TypeError, ValueError, OverflowError) as error:
                        logger.error(
                            f"RSS一条龙：任务 {task_name} 的 RSS 调度无效：{error}"
                        )
                    else:
                        services.append({
                            "id": f"RssAllInOne.Rss.{task_id}",
                            "name": f"RSS一条龙 RSS：{task_name}",
                            "trigger": trigger,
                            "func": self._scheduled_rss_run,
                            "func_kwargs": {"task_id": task_id},
                        })

                start_cron = str(config.get("start_cron") or "").strip()
                downloader = str(config.get("qb_downloader") or "").strip()
                category = str(config.get("qb_category") or "").strip()
                if task_type == "rss" and start_cron and downloader and category:
                    try:
                        start_trigger = CronTrigger.from_crontab(start_cron)
                    except (TypeError, ValueError) as error:
                        logger.error(
                            f"RSS一条龙：任务 {task_name} 的开始任务 CRON 无效：{error}"
                        )
                    else:
                        services.append({
                            "id": f"RssAllInOne.Start.{task_id}",
                            "name": f"RSS一条龙 开始任务：{task_name}",
                            "trigger": start_trigger,
                            "func": self._scheduled_rss_start,
                            "func_kwargs": {"task_id": task_id},
                        })

                if task_type == "rss" and config.get("hr_enabled"):
                    hr_cron = str(config.get("hr_cron") or "").strip() or "30 3 * * *"
                    try:
                        hr_trigger = CronTrigger.from_crontab(hr_cron)
                    except (TypeError, ValueError) as error:
                        logger.error(
                            f"RSS一条龙：任务 {task_name} 的 HR CRON 无效：{error}"
                        )
                    else:
                        services.append({
                            "id": f"RssAllInOne.HrScan.{task_id}",
                            "name": f"RSS一条龙 HR扫描：{task_name}",
                            "trigger": hr_trigger,
                            "func": self._scheduled_hr_scan,
                            "func_kwargs": {"task_id": task_id},
                        })
        except ImportError:
            logger.error("RSS一条龙：缺少 APScheduler，无法注册 RSS 调度")
        try:
            from apscheduler.triggers.cron import CronTrigger

            services.append({
                "id": "RssAllInOne.QbDeleteJobs",
                "name": "RSS一条龙 qB 到期删除任务",
                "trigger": CronTrigger.from_crontab("* * * * *"),
                "func": self._scheduled_qb_deletes,
                "func_kwargs": {},
            })
            services.append({
                "id": "RssAllInOne.BackgroundTaskCleanup",
                "name": "RSS一条龙 后台任务历史清理",
                "trigger": CronTrigger.from_crontab("20 4 * * *"),
                "func": self._scheduled_background_task_cleanup,
                "func_kwargs": {},
            })
        except ImportError:
            logger.error("RSS一条龙：缺少 APScheduler，无法执行 qB 到期删除任务")
        try:
            from apscheduler.triggers.cron import CronTrigger

            if self._pending_import_cron:
                services.append({
                    "id": "RssAllInOne.PendingImportCron",
                    "name": "RSS一条龙 待入库队列",
                    "trigger": CronTrigger.from_crontab(self._pending_import_cron),
                    "func": self._scheduled_pending_import,
                    "func_kwargs": {},
                })
            services.append({
                "id": "RssAllInOne.PendingImportSupervisor",
                "name": "RSS一条龙 待入库恢复检查",
                "trigger": CronTrigger.from_crontab("* * * * *"),
                "func": self._supervise_pending_import,
                "func_kwargs": {},
            })
        except (ImportError, TypeError, ValueError) as error:
            logger.error(f"RSS一条龙：待入库 CRON 无法注册：{error}")
        return services

    def stop_service(self) -> None:
        self._analysis_stop.set()
        self._stop_event.set()
        self._rss_stop_event.set()
        self._manual_refresh_stop_event.set()
        if self._source_indexer is not None:
            self._source_indexer.stop.set()
            if self._source_indexer.thread is not threading.current_thread():
                self._source_indexer.thread.join(timeout=3)
        if self._hash_worker is not None:
            self._hash_worker.cache.stop.set()
            worker = self._hash_worker.thread
            if worker is not None and worker is not threading.current_thread():
                worker.join(timeout=3)
        self._store = None

    def get_api(self) -> List[Dict[str, Any]]:
        return [
            self._api("/qb/item/refresh", self.api_qb_item_refresh, "POST", "刷新单个 QB 任务"),
            self._api("/qb/item/identify", self.api_qb_item_identify, "POST", "手动识别单个 QB 任务"),
            self._api("/qb/delete", self.api_qb_delete, "POST", "删除 QB 任务并保留下载文件"),
            self._api("/qb/completed", self.api_qb_completed, "POST", "接收 qB 下载完成回调"),
            self._api("/media/delete", self.api_media_delete, "POST", "删除插件媒体记录"),
            self._api("/media/mark-unidentified", self.api_mark_unidentified, "POST", "将卡片移入未识别"),
            self._api("/media/action", self.api_media_action, "POST", "批量执行入库管理操作"),
            self._api("/import/run", self.api_pending_import_run, "POST", "立即处理待入库队列"),
            self._api("/import/status", self.api_pending_import_status, "GET", "读取待入库队列状态"),
            self._api(
                "/import/wait/cancel",
                self.api_pending_import_cancel_wait,
                "POST",
                "结束等待 Emby 扫库完成",
            ),
            self._api(
                "/external/catchup/control",
                self.api_external_catchup_control,
                "POST",
                "读取或切换 Emby 追更开关",
            ),
            self._api(
                "/external/scan/control",
                self.api_external_scan_control,
                "POST",
                "读取或切换 SA 扫库开关",
            ),
            self._api(
                "/emby/scheduledtasks/completed",
                self.api_emby_scheduled_completed,
                "POST",
                "接收 Emby 扫库完成回调",
                auth="none",
            ),
            self._api(
                "/emby/scheduledtasks/last",
                self.api_emby_scheduled_last,
                "GET",
                "读取最近一次 Emby 回调诊断",
            ),
            self._api(
                "/emby/scheduledtasks/callbacks",
                self.api_emby_scheduled_callbacks,
                "GET",
                "读取 Emby 回调诊断记录",
            ),
            self._api("/media/refresh", self.api_media_refresh, "POST", "刷新入库管理媒体记录"),
            self._api("/media/analysis/test", self.api_media_analysis_test, "POST", "测试指定媒体的信息与片头分析"),
            self._api("/media/analysis/run", self.api_media_analysis_run, "POST", "手动计算 SHA1 或提取媒体信息、片头"),
            self._api(
                "/media/inventory/refresh-batch",
                self.api_media_inventory_refresh_batch,
                "POST",
                "批量复查已入库库存",
            ),
            self._api("/files/browse", self.api_files_browse, "GET", "浏览本地文件夹"),
            self._api("/files/recognize", self.api_files_recognize, "POST", "识别单个本地文件或文件夹"),
            self._api("/files/recognize-batch", self.api_files_recognize_batch, "POST", "批量识别当前目录"),
            self._api("/files/task", self.api_files_task, "GET", "查询文件批量识别任务"),
            self._api("/data/clear-cards", self.api_clear_cards, "POST", "清空 QB 与入库卡片"),
            self._api("/data/clear-task-records", self.api_clear_task_records, "POST", "清理指定任务数据库记录"),
            self._api("/data/repair-manual-mandarin", self.api_repair_manual_mandarin, "POST", "修复手动添加存量国配"),
            self._api("/categories", self.api_categories, "GET", "可用媒体分类"),
            self._api("/overview", self.api_overview, "GET", "框架总览"),
            self._api("/health", self.api_health, "GET", "依赖与数据库状态"),
            self._api("/media", self.api_media, "GET", "入库管理列表"),
            self._api("/torrents", self.api_torrents, "GET", "QB 管理列表"),
            self._api("/qb/downloaders", self.api_qb_downloaders, "GET", "可用 qB 节点"),
            self._api("/qb/refresh", self.api_qb_refresh, "POST", "刷新并识别 QB 任务"),
            self._api("/qb/check-presence", self.api_qb_check_presence, "POST", "核对待下载任务并清理不存在的卡片"),
            self._api("/layout", self.api_layout, "GET", "目录规划配置"),
            self._api("/rss/tasks", self.api_rss_tasks, "GET", "RSS 任务列表"),
            self._api("/rss/tasks", self.api_save_rss_tasks, "POST", "保存 RSS 任务"),
            self._api("/rss/test", self.api_rss_test, "POST", "只读测试 RSS 任务"),
            self._api("/rss/run", self.api_rss_run, "POST", "执行 RSS 任务"),
            self._api("/rss/manual/stop", self.api_manual_refresh_stop, "POST", "停止手动添加处理"),
            self._api("/rss/control", self.api_rss_control, "POST", "暂停或恢复 RSS 执行"),
            self._api("/rss/history", self.api_rss_history, "GET", "RSS 历史列表"),
            self._api("/sites", self.api_sites, "GET", "MoviePilot 站点身份"),
            self._api("/tasks", self.api_background_tasks, "GET", "后台任务列表"),
            self._api("/tasks/clear", self.api_clear_background_tasks, "POST", "清除失败后台任务"),
            self._api("/tasks/{task_id}", self.api_background_task, "GET", "后台任务详情"),
        ]

    def api_overview(self) -> Dict[str, Any]:
        store = self._require_store()
        manual_task = (
            store.get_background_task(self._manual_refresh_task_id)
            if self._manual_refresh_task_id
            else None
        )
        qb_task = store.latest_running_task(QB_TASK_TYPE)
        if manual_task and qb_task and qb_task.get("id") == manual_task.get("id"):
            qb_task = None
        rss_runs = store.list_background_tasks_by_state(
            RSS_RUN_TASK_TYPE,
            {"queued", "running"},
        )
        return {
            "success": True,
            "plugin": {
                "id": PLUGIN_ID,
                "name": self.plugin_name,
                "version": self.plugin_version,
                "enabled": self._enabled,
                "rss_enabled": self._rss_enabled,
                "phase": "dual_stage_naming",
            },
            "counts": store.counts(),
            "capabilities": self._capabilities(),
            "qb_task": qb_task,
            "manual_task": manual_task,
            "analysis_task": store.latest_running_task("media_analysis"),
            "rss_task": store.latest_running_task(RSS_RUN_TASK_TYPE),
            "rss_tasks": rss_runs,
            "rss_queue": {
                "max_concurrent": RSS_MAX_CONCURRENT_RUNS,
                "running": sum(item.get("state") == "running" for item in rss_runs),
                "queued": sum(item.get("state") == "queued" for item in rss_runs),
            },
            "pending_import": self._pending_coordinator().status(),
        }

    def api_health(self) -> Dict[str, Any]:
        if self._store is None:
            return {
                "success": False,
                "database": {"ready": False},
                "capabilities": self._capabilities(),
                "startup_error": self._startup_error or "SQLite 尚未初始化",
            }
        return {
            "success": True,
            "database": self._store.health(),
            "capabilities": self._capabilities(),
            "startup_error": self._startup_error,
            "media_analysis": self._store.media_analysis.status()
            if self._store.media_analysis is not None else {},
        }

    def api_media(
        self,
        state: str = "",
        media_type: str = "",
        rss_task_ids: str = "",
        offset: int = 0,
        limit: int = 50,
        compact: bool = False,
    ) -> Dict[str, Any]:
        task_ids = [
            item.strip()
            for item in str(rss_task_ids or "").split(",")
            if item.strip()
        ]
        result = self._require_store().list_media(
            state=str(state or "").strip(),
            media_type=str(media_type or "").strip(),
            rss_task_ids=task_ids,
            offset=offset,
            limit=limit,
        )
        result["items"] = [
            {**item, "year_check": year_check(item), "episode_check": episode_check(item)}
            for item in result["items"]
        ]
        if compact:
            result["items"] = [compact_card(item) for item in result["items"]]
        return {"success": True, **result}

    def api_torrents(
        self,
        downloader_id: str = "",
        view: str = "",
        keyword: str = "",
        offset: int = 0,
        limit: int = 50,
        compact: bool = False,
    ) -> Dict[str, Any]:
        result = self._require_store().list_torrents(
            downloader_id=str(downloader_id or "").strip(),
            view=str(view or "").strip(),
            keyword=str(keyword or "").strip(),
            offset=offset,
            limit=limit,
        )
        result["items"] = [
            {**item, "year_check": year_check(item), "episode_check": episode_check(item)}
            for item in result["items"]
        ]
        if compact:
            result["items"] = [compact_card(item) for item in result["items"]]
        return {"success": True, **result}

    def api_qb_downloaders(self) -> Dict[str, Any]:
        try:
            scope = self._qb_scope()
            items = []
            for item in MoviePilotQbGateway.list_downloaders():
                categories = scope.categories_for(item.name)
                items.append({**item.to_dict(), "categories": categories})
            return {"success": True, "items": items, "total": len(items)}
        except Exception as error:
            logger.error(f"RSS一条龙：读取 qBittorrent 节点失败：{error}", exc_info=True)
            return {"success": False, "message": str(error), "items": [], "total": 0}

    def api_qb_refresh(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        if not self._enabled:
            return {"success": False, "message": "插件尚未启用"}
        force = self._as_bool((payload or {}).get("force_recognition", False))
        return self._start_qb_refresh(force_recognition=force, source="manual")

    def api_qb_check_presence(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        if not self._qb_presence_lock.acquire(blocking=False):
            return {"success": False, "message": "已有 qB 任务核对正在执行"}
        try:
            data = payload or {}
            result = QbPresenceCheckService(
                self._require_store(), MoviePilotQbGateway
            ).check(
                downloader_id=str(data.get("downloader_id") or "").strip(),
                keyword=str(data.get("keyword") or "").strip(),
            )
            logger.info(f"RSS一条龙：qB 任务核对完成：{result['message']}")
            for error in result["errors"]:
                logger.warning(
                    "RSS一条龙：qB 任务核对未完成：%s/%s：%s",
                    error["downloader_id"], error.get("info_hash", ""),
                    error["message"],
                )
            return result
        except Exception as error:
            logger.error(f"RSS一条龙：qB 任务核对失败：{error}", exc_info=True)
            return {"success": False, "message": f"qB 任务核对失败：{error}"}
        finally:
            self._qb_presence_lock.release()

    def api_qb_item_refresh(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        data = payload or {}
        try:
            item = self._qb_sync_service().refresh_item(
                data.get("downloader_id"), data.get("info_hash"),
                release_unidentified=True,
            )
            return {"success": True, "message": "任务已刷新", "item": item}
        except Exception as error:
            logger.error(f"RSS一条龙：刷新单个 QB 任务失败：{error}", exc_info=True)
            return {"success": False, "message": str(error), "item": None}

    def api_qb_item_identify(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        data = payload or {}
        media_type = str(data.get("media_type") or "").strip().casefold()
        if media_type not in {"movie", "tv"}:
            return {"success": False, "message": "请选择电影或电视剧"}
        try:
            tmdb_id = int(data.get("tmdb_id") or 0)
        except (TypeError, ValueError):
            tmdb_id = 0
        if tmdb_id <= 0:
            return {"success": False, "message": "请输入有效的 TMDB ID"}
        try:
            season = int(data.get("season") or 0) if media_type == "tv" else None
        except (TypeError, ValueError):
            return {"success": False, "message": "季号必须是大于等于 0 的整数"}
        if season is not None and season < 0:
            return {"success": False, "message": "季号必须大于等于 0"}
        category = self._library_layout.canonical_category(
            str(data.get("category") or "").strip()
        )
        raw_labels = data.get("manual_labels")
        manual_labels = None
        if isinstance(raw_labels, dict):
            manual_labels = {
                "source": "manual",
                "manual_override": True,
                "mandarin": bool(raw_labels.get("mandarin")),
                "effects": bool(raw_labels.get("effects")),
            }
            if "mandarin_override" in raw_labels:
                manual_labels["mandarin_override"] = bool(raw_labels["mandarin_override"])
            for field in ("extended", "directors_cut"):
                if field in raw_labels:
                    manual_labels[field] = bool(raw_labels[field])
        try:
            media_id = str(data.get("media_id") or "").strip()
            media_item = self._require_store().get_media_item(media_id) if media_id else None
            if media_item and str(media_item.get("state") or "") == "importing":
                return {"success": False, "message": "入库中的卡片不能人工修改识别结果"}
            source_kind = str(
                ((media_item or {}).get("details") or {})
                .get("source_identity", {})
                .get("kind") or ""
            )
            if media_item and source_kind in {"local_folder", "local_file"}:
                result = self._file_manager_service().recognize_entry(
                    media_item.get("source_path"),
                    manual_override={
                        "media_type": media_type,
                        "tmdb_id": tmdb_id,
                        "season": season,
                        "category": category,
                    },
                    manual_labels=manual_labels,
                    refresh_media_id=media_id,
                )
                return {
                    "success": True,
                    "message": "已按指定信息重新识别",
                    "item": result.get("item"),
                }
            if media_item:
                override = {
                    "media_type": media_type,
                    "tmdb_id": tmdb_id,
                    "season": season,
                    "category": category,
                }
                if (
                    manual_labels
                    and media_item.get("downloader_id")
                    and media_item.get("info_hash")
                    and not (media_item.get("details") or {}).get("multi_version_parent_id")
                ):
                    try:
                        item = self._qb_sync_service().refresh_item(
                            media_item.get("downloader_id"),
                            media_item.get("info_hash"),
                            manual_override=override,
                            manual_labels=manual_labels,
                        )
                    except Exception as error:
                        old_labels = ((media_item.get("details") or {}).get("site_labels") or {})
                        edition_action = any(manual_labels.get(key) or old_labels.get(key) for key in ("extended", "directors_cut", "edition_added"))
                        if (edition_action
                                and "qBittorrent 中没有找到该任务" not in str(error)):
                            raise
                        item = self._qb_sync_service().refresh_media_from_saved_files(
                            media_id, manual_override=override, manual_labels=manual_labels,
                        )
                else:
                    item = self._qb_sync_service().refresh_media_from_saved_files(
                        media_id, manual_override=override, manual_labels=manual_labels,
                    )
                return {
                    "success": True,
                    "message": "已按指定信息重新识别",
                    "item": item,
                }
            item = self._qb_sync_service().refresh_item(
                data.get("downloader_id"),
                data.get("info_hash"),
                manual_override={
                    "media_type": media_type,
                    "tmdb_id": tmdb_id,
                    "season": season,
                    "category": category,
                },
                manual_labels=manual_labels,
            )
            return {
                "success": True,
                "message": "已按指定信息重新识别",
                "item": item,
            }
        except Exception as error:
            logger.error(f"RSS一条龙：手动识别失败：{error}", exc_info=True)
            return {"success": False, "message": str(error), "item": None}

    def api_qb_delete(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        raw_items = (payload or {}).get("items") or []
        if isinstance(raw_items, dict):
            raw_items = [raw_items]
        if not isinstance(raw_items, list) or not raw_items:
            return {"success": False, "message": "请选择要删除的 QB 任务"}
        store = self._require_store()
        if not self._qb_delete_lock.acquire(blocking=False):
            return {"success": False, "message": "已有 QB 删除操作正在执行"}

        results = []
        seen = set()
        try:
            for raw in raw_items:
                data = raw if isinstance(raw, dict) else {}
                downloader_id = str(data.get("downloader_id") or "").strip()
                info_hash = str(data.get("info_hash") or "").strip().lower()
                identity = (downloader_id, info_hash)
                if identity in seen:
                    continue
                seen.add(identity)
                result = {
                    "downloader_id": downloader_id,
                    "info_hash": info_hash,
                    "success": False,
                    "delete_files": False,
                }
                if not downloader_id or not info_hash:
                    result["message"] = "任务缺少 QB 节点或 info-hash"
                    results.append(result)
                    continue
                snapshot = store.get_torrent_snapshot(downloader_id, info_hash)
                if not snapshot or not bool(snapshot.get("present")):
                    result["message"] = "QB 管理卡片不存在或已失效"
                    results.append(result)
                    continue
                try:
                    removed = MoviePilotQbGateway.remove_torrent(
                        downloader_id,
                        info_hash,
                        False,
                    )
                    if not removed:
                        raise RuntimeError("qB 删除任务返回失败")
                    if not self._confirm_qb_torrent_absent(
                        downloader_id, info_hash
                    ):
                        raise RuntimeError(
                            "qB 删除接口已返回成功，但任务仍然存在；插件卡片已保留"
                        )
                    if not store.delete_torrent_snapshot(downloader_id, info_hash):
                        raise RuntimeError("qB 任务已删除，但插件卡片清理失败，请刷新识别")
                    store.archive_rss_history_for_torrent(downloader_id, info_hash)
                    store.delete_qb_delete_jobs_for_torrent(downloader_id, info_hash)
                    result.update({
                        "success": True,
                        "message": "QB 任务已删除，下载文件已保留",
                    })
                except Exception as error:
                    result["message"] = str(error)
                    logger.error(
                        "RSS一条龙：手动删除 QB 任务失败："
                        f"{downloader_id}/{info_hash}：{error}",
                        exc_info=True,
                    )
                results.append(result)
        finally:
            self._qb_delete_lock.release()
            self._drain_deferred_hr_scans()

        succeeded = sum(1 for item in results if item["success"])
        failed = len(results) - succeeded
        return {
            "success": bool(results) and failed == 0,
            "partial": succeeded > 0 and failed > 0,
            "message": (
                f"已删除 {succeeded} 个 QB 任务，下载文件均已保留"
                if failed == 0
                else f"QB 任务删除部分完成：成功 {succeeded} 项，失败 {failed} 项"
                if succeeded
                else results[0]["message"]
            ),
            "succeeded": succeeded,
            "failed": failed,
            "delete_files": False,
            "results": results,
        }

    def api_qb_completed(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        data = payload or {}
        info_hash = str(
            data.get("info_hash")
            or data.get("hash")
            or data.get("torrent_hash")
            or ""
        ).strip().lower()
        downloader_id = str(
            data.get("downloader_id") or data.get("downloader") or ""
        ).strip()
        if not info_hash:
            return {"success": False, "message": "完成回调缺少 info-hash"}
        try:
            service = self._qb_sync_service()
            if not downloader_id:
                downloader_id = service.find_torrent_downloader(info_hash)
            item = service.refresh_item(
                downloader_id,
                info_hash,
                schedule_delete=True,
                completion_confirmed=True,
            )
            completed = bool(item.get("completed"))
            moved = bool(item.get("transitioned_to_library"))
            return {
                "success": True,
                "message": (
                    "下载完成，已转入入库管理"
                    if moved
                    else "下载完成，已从 QB 管理移除"
                    if completed
                    else "完成回调已接收，但 qB 当前仍显示未完成"
                ),
                "downloader_id": downloader_id,
                "info_hash": info_hash,
                "completed": completed,
                "transitioned_to_library": moved,
                "media_id": item.get("media_id"),
            }
        except LookupError as error:
            return {
                "success": True,
                "ignored": True,
                "message": str(error),
                "info_hash": info_hash,
            }
        except Exception as error:
            logger.error(f"RSS一条龙：处理 qB 完成回调失败：{error}", exc_info=True)
            return {"success": False, "message": str(error)}

    def api_clear_cards(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        if self._pending_coordinator().status().get("running"):
            return {"success": False, "message": "待入库批次运行期间不能清空卡片"}
        if str((payload or {}).get("confirm") or "").strip() != "CLEAR":
            return {"success": False, "message": "清空卡片需要 confirm=CLEAR"}
        counts = self._require_store().clear_card_data()
        return {
            "success": True,
            "message": (
                f"已清空 QB 卡片 {counts['torrents']} 条、"
                f"入库卡片 {counts['media']} 条"
            ),
            "counts": counts,
        }

    def api_clear_task_records(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        data = payload or {}
        if str(data.get("confirm") or "").strip() != "CLEAR_MANUAL_TASK":
            return {
                "success": False,
                "message": "清理任务记录需要 confirm=CLEAR_MANUAL_TASK",
            }
        if self._pending_coordinator().status().get("running"):
            return {
                "success": False,
                "message": "待入库批次运行期间不能清理任务记录",
            }
        task_id = str(data.get("task_id") or "").strip()
        category = str(data.get("qb_category") or "").strip()
        if not task_id:
            return {"success": False, "message": "缺少 task_id"}
        store = self._require_store()
        task = store.get_rss_task(task_id) or {}
        task_config = task.get("config") or {}
        if str(task_config.get("task_type") or "rss").strip().casefold() != "manual":
            return {"success": False, "message": "该任务不是手动添加任务，拒绝清理"}
        if not category:
            category = str(
                task_config.get("qb_category")
                or task_config.get("qbittorrent_category")
                or ""
            ).strip()
        counts = store.clear_task_records(task_id, category)
        return {
            "success": True,
            "message": "手动添加任务的 qB 数据库记录已清理，本地卡片和文件均未处理",
            "counts": counts,
        }

    def api_repair_manual_mandarin(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Repair only recognized manual cards with a persisted Mandarin hit."""

        task_id = str((payload or {}).get("task_id") or "").strip()
        if not task_id:
            return {"success": False, "message": "缺少 task_id"}
        store = self._require_store()
        task = store.get_rss_task(task_id) or {}
        config = task.get("config") or {}
        if str(config.get("task_type") or "rss").strip().casefold() != "manual":
            return {"success": False, "message": "该任务不是手动添加任务，拒绝修复"}
        if not self._manual_mandarin_repair_lock.acquire(blocking=False):
            return {"success": False, "message": "手动添加存量国配修复正在执行"}

        summary = {
            "scanned": 0,
            "eligible": 0,
            "unchanged_allowed": 0,
            "skipped_unidentified": 0,
            "skipped_no_label": 0,
            "repaired": 0,
            "failed": 0,
            "results": [],
        }
        seen_media: set[str] = set()
        try:
            for snapshot in store.list_torrent_snapshots_for_task(task_id):
                summary["scanned"] += 1
                snapshot_media_id = str(snapshot.get("media_id") or "").strip()
                if snapshot_media_id:
                    seen_media.add(snapshot_media_id)
                details = dict(snapshot.get("details") or {})
                labels = dict(details.get("site_labels") or details.get("manual_labels") or {})
                if not labels:
                    history = store.latest_rss_history_for_torrent(
                        snapshot.get("downloader_id"), snapshot.get("info_hash")
                    ) or {}
                    labels = dict((history.get("payload") or {}).get("site_labels") or {})
                if not bool(labels.get("mandarin")):
                    summary["skipped_no_label"] += 1
                    continue
                category = _recognized_media_category(snapshot, details)
                if str(snapshot.get("recognition_state") or "") != "identified" or not category:
                    summary["skipped_unidentified"] += 1
                    continue
                policy = _manual_mandarin_category_policy(category)
                if policy != "skip":
                    summary["unchanged_allowed"] += 1
                    continue
                summary["eligible"] += 1
                downloader_id = str(snapshot.get("downloader_id") or "").strip()
                info_hash = str(snapshot.get("info_hash") or "").strip().lower()
                try:
                    server = self._qb_sync_service().gateway.get_server(downloader_id)
                    rename_result = QbSourceRenameService(
                        self._qb_sync_service().gateway
                    ).apply(
                        server,
                        info_hash,
                        rss_title=str(snapshot.get("name") or ""),
                        rename_enabled=False,
                        rename_rules="",
                        add_chinese_title=False,
                        add_cn=False,
                        add_fx=False,
                        remove_cn=True,
                    )
                    if rename_result.get("status") == "failed":
                        raise RuntimeError(rename_result.get("error") or "移除国配标记失败")
                    self._qb_sync_service().refresh_item(
                        downloader_id,
                        info_hash,
                        allow_completion_transition=False,
                    )
                    summary["repaired"] += 1
                    summary["results"].append({
                        "kind": "qb",
                        "downloader_id": downloader_id,
                        "info_hash": info_hash,
                        "category": category,
                        "status": "repaired",
                    })
                except Exception as error:
                    summary["failed"] += 1
                    summary["results"].append({
                        "kind": "qb",
                        "downloader_id": downloader_id,
                        "info_hash": info_hash,
                        "category": category,
                        "status": "failed",
                        "message": str(error),
                    })

            for item in store.list_media_for_task(task_id):
                media_id = str(item.get("id") or "").strip()
                if not media_id or media_id in seen_media:
                    continue
                seen_media.add(media_id)
                summary["scanned"] += 1
                details = dict(item.get("details") or {})
                labels = dict(details.get("site_labels") or details.get("manual_labels") or {})
                if not labels:
                    history = store.latest_rss_history_for_torrent(
                        item.get("downloader_id"), item.get("info_hash")
                    ) or {}
                    labels = dict((history.get("payload") or {}).get("site_labels") or {})
                if not bool(labels.get("mandarin")):
                    summary["skipped_no_label"] += 1
                    continue
                category = _recognized_media_category(item, details)
                if str(item.get("state") or "") == "unidentified" or not category:
                    summary["skipped_unidentified"] += 1
                    continue
                if _manual_mandarin_category_policy(category) != "skip":
                    summary["unchanged_allowed"] += 1
                    continue
                summary["eligible"] += 1
                source_kind = str(
                    (details.get("source_identity") or {}).get("kind") or ""
                ).strip()
                if source_kind == "qb_download":
                    downloader_id = str(item.get("downloader_id") or "").strip()
                    info_hash = str(item.get("info_hash") or "").strip().lower()
                    snapshot = (
                        store.get_torrent_snapshot(downloader_id, info_hash)
                        if downloader_id and info_hash
                        else None
                    )
                    try:
                        if snapshot and snapshot.get("present"):
                            service = self._qb_sync_service()
                            gateway = service.gateway
                            rename_result = QbSourceRenameService(gateway).apply(
                                gateway.get_server(downloader_id),
                                info_hash,
                                rss_title=str(item.get("source_name") or item.get("title") or ""),
                                rename_enabled=False,
                                rename_rules="",
                                add_chinese_title=False,
                                add_cn=False,
                                add_fx=False,
                                remove_cn=True,
                            )
                            if rename_result.get("status") == "failed":
                                raise RuntimeError(rename_result.get("error") or "移除国配标记失败")
                            refreshed = service.refresh_item(
                                downloader_id,
                                info_hash,
                                allow_completion_transition=False,
                            )
                        else:
                            refreshed = self._file_manager_service().remove_manual_mandarin_marker(media_id)
                        summary["repaired"] += 1
                        summary["results"].append({
                            "kind": "media",
                            "media_id": media_id,
                            "category": category,
                            "status": "repaired",
                            "item": refreshed.get("item") if isinstance(refreshed, dict) else refreshed,
                        })
                    except Exception as error:
                        summary["failed"] += 1
                        summary["results"].append({
                            "kind": "media",
                            "media_id": media_id,
                            "category": category,
                            "status": "failed",
                            "message": str(error),
                        })
                    continue
                if source_kind not in {"local_folder", "local_file", "realtime_hardlink"}:
                    summary["failed"] += 1
                    summary["results"].append({
                        "kind": "media",
                        "media_id": media_id,
                        "status": "failed",
                        "message": "qB 任务当前不可用，无法安全修改源路径",
                    })
                    continue
                try:
                    result = self._file_manager_service().remove_manual_mandarin_marker(media_id)
                    summary["repaired"] += 1
                    summary["results"].append({
                        "kind": "media",
                        "media_id": media_id,
                        "category": category,
                        "status": "repaired",
                        "item": result.get("item"),
                    })
                except Exception as error:
                    summary["failed"] += 1
                    summary["results"].append({
                        "kind": "media",
                        "media_id": media_id,
                        "category": category,
                        "status": "failed",
                        "message": str(error),
                    })
            return {
                "success": summary["failed"] == 0,
                "partial": summary["repaired"] > 0 and summary["failed"] > 0,
                "message": (
                    f"存量国配修复完成：修正 {summary['repaired']} 项，"
                    f"允许分类保持 {summary['unchanged_allowed']} 项，"
                    f"未识别跳过 {summary['skipped_unidentified']} 项，"
                    f"失败 {summary['failed']} 项"
                ),
                "summary": summary,
            }
        finally:
            self._manual_mandarin_repair_lock.release()

    def api_mark_unidentified(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        data = payload or {}
        try:
            item = self._require_store().mark_unidentified(
                media_id=data.get("media_id"),
                downloader_id=data.get("downloader_id"),
                info_hash=data.get("info_hash"),
            )
            return {"success": True, "message": "卡片已移入未识别，原有信息已保留", "item": item}
        except ValueError as error:
            return {"success": False, "message": str(error)}

    def api_media_delete(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        media_id = str((payload or {}).get("media_id") or "").strip()
        store = self._require_store()
        item = store.get_media_item(media_id)
        if item and str(item.get("state") or "") == "importing":
            return {"success": False, "message": "入库中的卡片不能删除"}
        if store.list_import_watches(media_id=media_id, states=ACTIVE_WATCH_STATES):
            return {"success": False, "message": "卡片仍有 CD2 监控任务，不能删除"}
        deleted = store.delete_media_item(media_id)
        return {
            "success": deleted,
            "message": "媒体记录已删除" if deleted else "媒体记录不存在",
        }

    def api_media_action(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        data = payload or {}
        action = str(data.get("action") or "").strip().casefold()
        media_ids = data.get("media_ids") or []
        if isinstance(media_ids, str):
            media_ids = [media_ids]
        pending_status = self._pending_coordinator().status()
        if pending_status.get("running"):
            store = self._require_store()
            active_watches = store.list_import_watches(states=ACTIVE_WATCH_STATES)
            conflict = MediaActionService.pending_batch_action_error(
                action,
                [store.get_media_item(media_id) for media_id in media_ids],
                current_media_id=(pending_status.get("batch") or {}).get(
                    "current_media_id"
                ),
                watched_media_ids={
                    watch.get("media_id") for watch in active_watches
                } | set(
                    ((pending_status.get("batch") or {}).get("details") or {})
                    .get("selected_media_ids") or []
                ),
            )
            if conflict:
                return {"success": False, "message": conflict}
        if action in MediaActionService.DESTRUCTIVE_ACTIONS:
            expected = f"CONFIRM_{action.upper()}"
            if str(data.get("confirm") or "").strip() != expected:
                return {"success": False, "message": "高风险操作缺少确认标记"}
        if not self._media_action_lock.acquire(blocking=False):
            return {"success": False, "message": "已有入库管理操作正在执行"}
        try:
            if action == "force_upload":
                return self._start_direct_import(media_ids, allow_full_upload=True)
            if action == "import":
                return self._start_direct_import(media_ids)
            result = MediaActionService(
                self._require_store(), self._library_layout,
            ).execute(action, media_ids)
            if result["success"]:
                result["message"] = f"操作完成：成功 {result['succeeded']} 项"
            elif result["partial"]:
                result["message"] = (
                    f"操作部分完成：成功 {result['succeeded']} 项，"
                    f"失败 {result['failed']} 项"
                )
            else:
                first_error = next(
                    (item.get("message") for item in result["results"] if not item["success"]),
                    "操作失败",
                )
                result["message"] = str(first_error)
            return result
        except MediaActionError as error:
            return {"success": False, "message": str(error)}
        except Exception as error:
            logger.error(f"RSS一条龙：入库管理操作失败：{error}", exc_info=True)
            return {"success": False, "message": str(error)}
        finally:
            self._media_action_lock.release()

    def api_pending_import_run(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        return self._start_pending_import("manual")

    def api_pending_import_status(self) -> Dict[str, Any]:
        return {"success": True, **self._pending_coordinator().status()}

    def api_pending_import_cancel_wait(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        del payload
        if not self._pending_import_lock.acquire(blocking=False):
            return {"success": False, "message": "待入库队列正在执行，请稍后重试"}
        try:
            result = self._pending_coordinator().cancel_scan_wait()
            return {"success": bool(result.get("accepted")), **result}
        finally:
            self._pending_import_lock.release()

    def api_external_catchup_control(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        data = payload or {}
        action = str(data.get("action") or "read").strip().casefold()
        if action not in {"read", "toggle"}:
            return {"success": False, "message": "不支持的追更开关操作"}
        client = CatchupSwitchClient(
            str(data.get("catchup_base_url", self._catchup_base_url) or ""),
            str(data.get("catchup_page_id", self._catchup_page_id) or ""),
            str(data.get("catchup_token", self._catchup_token) or ""),
        )
        try:
            current = bool(client.read()["enabled"])
            enabled = client.set_enabled(not current) if action == "toggle" else current
            return {
                "success": True,
                "enabled": bool(enabled),
                "action": action,
                "message": f"追更已{'开启' if enabled else '关闭'}",
            }
        except Exception as error:
            logger.warning(f"RSS一条龙：追更开关测试失败：{error}")
            return {"success": False, "message": str(error)}

    def api_external_scan_control(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        data = payload or {}
        action = str(data.get("action") or "read").strip().casefold()
        if action not in {"read", "toggle"}:
            return {"success": False, "message": "不支持的 SA 扫库开关操作"}
        client = ScanSystemClient(
            str(data.get("scan_base_url", self._scan_base_url) or ""),
            str(data.get("scan_username", self._scan_username) or ""),
            str(data.get("scan_password", self._scan_password) or ""),
            str(data.get("scan_setting_name", self._scan_setting_name) or ""),
            str(data.get("scan_target_name", self._scan_target_name) or ""),
        )
        try:
            current = bool(client.read()["enabled"])
            enabled = client.set_enabled(not current) if action == "toggle" else current
            return {
                "success": True,
                "enabled": bool(enabled),
                "action": action,
                "message": f"SA 扫库已{'开启' if enabled else '关闭'}",
            }
        except Exception as error:
            logger.warning(f"RSS一条龙：SA 扫库开关测试失败：{error}")
            return {"success": False, "message": str(error)}

    def api_emby_scheduled_completed(
        self,
        payload: Optional[Union[Dict[str, Any], List[Any], str]] = None,
        secret: str = "",
    ) -> Dict[str, Any]:
        self._last_emby_callback_probe = {
            "received_at": utc_now(),
            "payload_type": type(payload).__name__,
            "payload": self._redact_emby_callback_payload(payload),
        }
        data = self._coerce_emby_callback_payload(payload)
        self._last_emby_callback_probe["coerced"] = (
            self._redact_emby_callback_payload(data)
        )
        active_batch = self._require_store().latest_active_import_batch()
        self._last_emby_callback_probe["batch_id"] = str(
            (active_batch or {}).get("id") or ""
        )
        if not self._scan_callback_secret:
            result = {"success": False, "message": "尚未配置扫库回调密钥"}
            return self._finish_emby_callback_probe(result, persist=False)
        supplied_secret = str(secret or data.get("secret") or "").strip()
        if self._scan_callback_secret and supplied_secret != self._scan_callback_secret:
            result = {"success": False, "message": "扫库回调密钥不正确"}
            return self._finish_emby_callback_probe(result, persist=False)
        event = self._normalize_emby_callback(data)
        self._last_emby_callback_probe["event"] = deepcopy(event)
        result = self._pending_coordinator().handle_scan_callback(event)
        if active_batch:
            batch = self._require_store().get_import_batch(
                str(active_batch.get("id") or "")
            )
            if batch:
                details = dict(batch.get("details") or {})
                details["last_scan_callback_attempt"] = {
                    "received_at": utc_now(),
                    "event": deepcopy(event),
                    "accepted": bool(result.get("accepted")),
                    "message": str(result.get("message") or ""),
                }
                batch["details"] = details
                batch["updated_at"] = utc_now()
                self._require_store().upsert_import_batch(batch)
        logger.info(
            "RSS一条龙：收到 Emby 计划任务回调，"
            f"event={event.get('event_name') or '<empty>'}，"
            f"title={event.get('title') or event.get('task_name') or '<empty>'}，"
            f"server={event.get('server_name') or event.get('server_id') or '<empty>'}，"
            f"accepted={bool(result.get('accepted'))}，"
            f"message={result.get('message') or ''}"
        )
        return self._finish_emby_callback_probe(
            {"success": bool(result.get("accepted")), **result}
        )

    def api_emby_scheduled_last(self) -> Dict[str, Any]:
        persisted = self._require_store().list_emby_callback_events(limit=1)
        if persisted["items"]:
            return {"success": True, "item": persisted["items"][0]}
        if not self._last_emby_callback_probe:
            return {"success": True, "item": None, "message": "尚未收到 Emby 回调"}
        return {
            "success": True,
            "item": deepcopy(self._last_emby_callback_probe),
        }

    def api_emby_scheduled_callbacks(
        self,
        offset: int = 0,
        limit: int = 50,
    ) -> Dict[str, Any]:
        return {
            "success": True,
            **self._require_store().list_emby_callback_events(offset, limit),
        }

    def api_media_analysis_run(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        store = self._require_store()
        kind = str((payload or {}).get("kind") or "").strip()
        analysis = (
            FileHashCache(store, self._analysis_stop, logger)
            if kind == "sha1" else store.media_analysis
        )
        media_id = str((payload or {}).get("media_id") or "").strip()
        item = store.get_media_item(media_id)
        if kind not in {"sha1", "metadata", "intro"}:
            return {"success": False, "message": "无效的分析类型"}
        if kind != "sha1" and (not analysis or not analysis.enabled):
            return {"success": False, "message": "媒体分析尚未启用"}
        if not item:
            return {"success": False, "message": "媒体卡片不存在，请等待下载完成"}
        if kind == "intro" and (
            not analysis.intro_enabled or str(item.get("media_type") or "").lower()
            not in {"tv", "series", "电视剧", "剧集"}
        ):
            return {"success": False, "message": "电影无需提取片头，剧集需先启用片头检测"}
        if not self._pending_import_lock.acquire(blocking=False):
            return {"success": False, "message": "入库或媒体分析正在运行，请稍后重试"}
        if not self._media_action_lock.acquire(blocking=False):
            self._pending_import_lock.release()
            return {"success": False, "message": "已有媒体操作正在执行，请稍后重试"}
        started = False
        task_id = ""
        try:
            if store.latest_active_import_batch() or item.get("state") == "importing":
                return {"success": False, "message": "入库批次尚未结束，请稍后重试"}
            mappings = store.list_file_mappings(
                item.get("downloader_id"), item.get("info_hash"), media_id=media_id,
            )
            if not mappings:
                return {"success": False, "message": "没有可分析的已保存文件映射"}
            task_id = uuid.uuid4().hex
            name = {"sha1": "SHA1", "metadata": "媒体信息", "intro": "片头"}[kind]
            action = "计算" if kind == "sha1" else "重提取"
            store.create_background_task(
                task_id, "media_analysis", task_name=f"{name}{action} · {item.get('title') or media_id}",
                result={"media_id": media_id, "kind": kind},
            )
            threading.Thread(
                target=self._run_media_analysis,
                kwargs={"task_id": task_id, "media_id": media_id, "kind": kind,
                        "store": store, "analysis": analysis},
                name=f"rssallinone-analysis-{task_id[:8]}", daemon=True,
            ).start()
            started = True
            return {"success": True, "task_id": task_id, "media_id": media_id, "kind": kind,
                    "message": f"{name}{action}已启动，文件将逐个处理"}
        except Exception as error:
            if task_id:
                store.finish_background_task(task_id, "failed", error_message=str(error))
            logger.error(f"RSS一条龙：手动媒体分析启动失败：{error}", exc_info=True)
            return {"success": False, "message": str(error)}
        finally:
            if not started:
                self._media_action_lock.release()
                self._pending_import_lock.release()

    def _run_media_analysis(self, *, task_id, media_id, kind, store, analysis):
        context = {"media_id": media_id, "kind": kind}
        try:
            store.start_background_task(task_id)
            def progress(processed, total, path):
                store.update_background_task(
                    task_id, processed=processed, total=total, current_item=Path(path).name,
                )
            result = (
                analysis.prepare_manual(media_id, progress)
                if kind == "sha1" else analysis.reextract(media_id, kind, progress)
            )
            store.update_background_task(
                task_id, processed=result["total"], total=result["total"],
                succeeded=result["succeeded"], failed=result["failed"], current_item="",
            )
            store.finish_background_task(
                task_id, "failed" if result["failed"] else "succeeded", result=result,
                error_message="；".join(row["message"] for row in result["errors"][:3]),
            )
        except Exception as error:
            store.finish_background_task(task_id, "failed", result=context, error_message=str(error))
            logger.error(f"RSS一条龙：手动媒体分析失败：{error}", exc_info=True)
        finally:
            self._media_action_lock.release()
            self._pending_import_lock.release()

    def api_media_analysis_test(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        store = self._require_store()
        analysis = store.media_analysis
        if not analysis or not analysis.enabled:
            return {"success": False, "message": "媒体分析尚未启用"}
        media_id = str((payload or {}).get("media_id") or "").strip()
        item = store.get_media_item(media_id)
        if not item:
            return {"success": False, "message": "媒体记录不存在"}
        if not self._pending_import_lock.acquire(blocking=False):
            return {"success": False, "message": "入库批次正在运行，请稍后测试"}
        try:
            if not self._media_action_lock.acquire(blocking=False):
                return {"success": False, "message": "已有入库管理操作正在执行"}
            try:
                if store.latest_active_import_batch() or item.get("state") == "importing":
                    return {"success": False, "message": "入库批次尚未结束，请稍后测试"}
                mappings = [
                    row for row in store.list_file_mappings(
                        item.get("downloader_id"), item.get("info_hash"), media_id=media_id,
                    ) if not row.get("inventory_exists")
                ][:2]
                if not mappings:
                    return {"success": False, "message": "没有需要分析的已保存文件映射"}
                destinations = [
                    str(analysis.destination(mapping["inventory_path"])[1]) for mapping in mappings
                ]
                if analysis.intro_enabled:
                    from .intro_detection import numpy
                    numpy()
                results = []
                for mapping, destination in zip(mappings, destinations):
                    row = analysis.ensure(media_id, mapping)
                    results.append({
                        "file_index": int(mapping["file_index"]),
                        "json_path": destination,
                        "error": row.get("error", "") if row else "分析结果未保存",
                    })
                analysis.match_card(media_id)
                rows = {row["file_index"]: row for row in store.list_analysis(media_id)}
                for result in results:
                    row = rows.get(result["file_index"])
                    if row:
                        info = json.loads(row["base_json"])[0]["MediaSourceInfo"]
                        result.update({
                            "stream_count": len(info.get("MediaStreams") or []),
                            "fingerprint_bytes": len(row.get("fingerprint") or b""),
                            "intro": json.loads(row["intro_json"]),
                        })
                return {
                    "success": not any(row["error"] for row in results),
                    "media_id": media_id, "title": item.get("title"), "files": results,
                    "message": "分析测试完成，未上传媒体或写入 JSON 文件",
                }
            finally:
                self._media_action_lock.release()
        except Exception as error:
            logger.error(f"RSS一条龙：媒体分析测试失败：{error}", exc_info=True)
            return {"success": False, "message": str(error)}
        finally:
            self._pending_import_lock.release()

    def api_media_refresh(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        media_id = str((payload or {}).get("media_id") or "").strip()
        item = self._require_store().get_media_item(media_id)
        if not item:
            return {"success": False, "message": "媒体记录不存在"}
        if str(item.get("state") or "") == "importing":
            return {"success": False, "message": "入库中的卡片不能刷新或重新识别"}
        try:
            if str(item.get("state") or "") == "imported":
                result = MediaInventoryRefreshService(
                    self._require_store(), self._library_layout
                ).refresh(media_id)
                return {
                    "success": True,
                    "message": (
                        f"库存复查完成：已存在 {result['exists_count']}/"
                        f"{result['total_files']}"
                    ),
                    "mode": "inventory_only",
                    **result,
                }
            source_kind = str(
                (item.get("details") or {})
                .get("source_identity", {})
                .get("kind") or ""
            )
            if source_kind in {"local_folder", "local_file"}:
                result = self._file_manager_service().recognize_entry(
                    item.get("source_path"),
                    manual_override=(item.get("details") or {}).get("manual_override"),
                    refresh_media_id=media_id,
                )
                return {
                    "success": True,
                    "message": "已重新识别并复查库存",
                    "mode": "recognize_and_inventory",
                    "item": result.get("item"),
                }
            refreshed = self._qb_sync_service().refresh_media_from_saved_files(
                media_id
            )
            return {
                "success": True,
                "message": "已重新识别并复查库存",
                "mode": "recognize_and_inventory",
                "item": refreshed,
            }
        except Exception as error:
            logger.error(f"RSS一条龙：刷新入库管理记录失败：{error}", exc_info=True)
            return {"success": False, "message": str(error)}

    def api_media_inventory_refresh_batch(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        media_ids = (payload or {}).get("media_ids") or []
        if isinstance(media_ids, str):
            media_ids = [media_ids]
        identities = []
        for value in media_ids:
            identity = str(value or "").strip()
            if identity and identity not in identities:
                identities.append(identity)
        if not identities:
            return {"success": False, "message": "请至少选择一个已入库项目"}
        if not self._media_action_lock.acquire(blocking=False):
            return {"success": False, "message": "已有入库管理操作正在执行"}
        try:
            service = MediaInventoryRefreshService(
                self._require_store(), self._library_layout
            )
            results = []
            for media_id in identities:
                try:
                    result = service.refresh(media_id)
                    results.append({"media_id": media_id, "success": True, **result})
                except Exception as error:
                    results.append({
                        "media_id": media_id,
                        "success": False,
                        "message": str(error),
                    })
            succeeded = sum(1 for item in results if item["success"])
            failed = len(results) - succeeded
            return {
                "success": failed == 0,
                "partial": 0 < succeeded < len(results),
                "total": len(results),
                "succeeded": succeeded,
                "failed": failed,
                "results": results,
                "message": (
                    f"库存复查完成：成功 {succeeded} 项"
                    if not failed
                    else (
                        f"库存复查部分完成：成功 {succeeded} 项，失败 {failed} 项"
                        if succeeded
                        else f"库存复查失败：{failed} 项均未完成"
                    )
                ),
            }
        except Exception as error:
            logger.error(f"RSS一条龙：批量库存复查失败：{error}", exc_info=True)
            return {"success": False, "message": str(error)}
        finally:
            self._media_action_lock.release()

    def api_files_browse(self, path: str = "/") -> Dict[str, Any]:
        try:
            return {"success": True, **self._file_manager_service().browse_sources(path)}
        except FileManagerError as error:
            return {"success": False, "message": str(error), "items": [], "total": 0}

    def api_files_recognize(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        if not self._file_scan_lock.acquire(blocking=False):
            return {"success": False, "message": "已有文件识别任务正在运行，请稍后再试"}
        try:
            result = self._file_manager_service().recognize_entry(
                (payload or {}).get("path")
            )
            return result
        except FileManagerError as error:
            return {"success": False, "message": str(error)}
        except Exception as error:
            logger.error(f"RSS一条龙：单个文件识别失败：{error}", exc_info=True)
            return {"success": False, "message": str(error)}
        finally:
            self._file_scan_lock.release()

    def api_files_recognize_batch(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        store = self._require_store()
        if not self._file_scan_lock.acquire(blocking=False):
            running = store.latest_running_task(FILE_BATCH_TASK_TYPE)
            return {
                "success": False,
                "message": "已有文件识别任务正在运行",
                "task_id": running.get("id") if running else None,
            }
        task_id = uuid.uuid4().hex
        source_path = str((payload or {}).get("path") or "").strip()
        try:
            store.create_background_task(task_id, FILE_BATCH_TASK_TYPE)
            thread = threading.Thread(
                target=self._run_file_batch_recognition,
                kwargs={"task_id": task_id, "source_path": source_path},
                name=f"rssallinone-files-{task_id[:8]}",
                daemon=True,
            )
            thread.start()
        except Exception as error:
            store.finish_background_task(task_id, "failed", error_message=str(error))
            self._file_scan_lock.release()
            return {"success": False, "message": str(error)}
        return {
            "success": True,
            "message": "当前目录批量识别已启动",
            "task_id": task_id,
        }

    def api_files_task(self, task_id: str = "") -> Dict[str, Any]:
        task = self._require_store().get_background_task(str(task_id or "").strip())
        if not task or task.get("task_type") != FILE_BATCH_TASK_TYPE:
            return {"success": False, "message": "文件批量识别任务不存在"}
        return {"success": True, "task": task}

    def api_categories(self) -> Dict[str, Any]:
        categories = set(self._library_layout.category_options())
        for category_value in self._require_store().list_media_categories():
            category = self._library_layout.canonical_category(
                category_value
            )
            if category:
                categories.add(category)
        items = sorted(categories, key=str.casefold)
        return {"success": True, "items": items, "total": len(items)}

    def _qb_sync_service(self) -> QbSyncService:
        return QbSyncService(
            store=self._require_store(),
            inventory_checker=LocalInventoryChecker([]),
            library_layout=self._library_layout,
            logger=logger,
        )

    def api_layout(self) -> Dict[str, Any]:
        return {
            "success": True,
            "layout": self._library_layout.to_dict(),
            "capability": self._library_layout.capability(),
        }

    def api_rss_tasks(self, offset: int = 0, limit: int = 100) -> Dict[str, Any]:
        return {
            "success": True,
            **self._require_store().list_rss_tasks(offset=offset, limit=limit),
        }

    def api_save_rss_tasks(
        self,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        try:
            tasks = normalize_rss_tasks((payload or {}).get("items"))
            store = self._require_store()
            items = store.replace_rss_tasks(tasks)
            scope = RssTaskQbScope.from_tasks(items)
            out_of_scope = store.mark_torrents_outside_scope(
                scope.downloader_categories(),
                utc_now(),
            )
            scheduler_refreshed = self._refresh_scheduler_services()
            return {
                "success": True,
                "message": f"已保存 {len(items)} 条 RSS 任务",
                "items": items,
                "total": len(items),
                "out_of_scope": out_of_scope,
                "scheduler_refreshed": scheduler_refreshed,
            }
        except (TypeError, ValueError) as error:
            return {"success": False, "message": str(error), "items": []}

    def _refresh_scheduler_services(self) -> bool:
        """Reload this plugin's scheduled services after task configuration changes."""
        try:
            from app.scheduler import Scheduler

            updater = getattr(Scheduler(), "update_plugin_job", None)
            if not callable(updater):
                logger.warning(
                    "RSS一条龙：当前 MoviePilot 未提供调度任务刷新接口，"
                    "RSS CRON 将在插件重载后生效"
                )
                return False
            updater(self.__class__.__name__)
            logger.info("RSS一条龙：RSS任务保存后已刷新本插件调度任务")
            return True
        except Exception as error:
            logger.warning(
                f"RSS一条龙：保存 RSS 任务后刷新调度任务失败，"
                f"配置已保存，重载插件后会生效：{error}"
            )
            return False

    @staticmethod
    def api_sites() -> Dict[str, Any]:
        try:
            from app.db.site_oper import SiteOper

            items = []
            for site in SiteOper().list() or []:
                if bool(getattr(site, "public", False)):
                    auth_mode = "公开"
                elif str(getattr(site, "apikey", "") or "").strip():
                    auth_mode = "API Key"
                elif str(getattr(site, "token", "") or "").strip():
                    auth_mode = "Token"
                elif str(getattr(site, "cookie", "") or "").strip():
                    auth_mode = "Cookie"
                else:
                    auth_mode = "未配置"
                enabled = bool(getattr(site, "is_active", False))
                items.append({
                    "id": str(getattr(site, "id", "") or ""),
                    "name": str(getattr(site, "name", "") or ""),
                    "domain": str(getattr(site, "url", "") or ""),
                    "enabled": enabled,
                    "auth_mode": auth_mode,
                    "ready": enabled and auth_mode != "未配置",
                    "proxy": bool(getattr(site, "proxy", False)),
                    "render": bool(getattr(site, "render", False)),
                })
            return {"success": True, "items": items, "total": len(items)}
        except Exception as error:
            logger.error(f"RSS一条龙：读取 MoviePilot 站点身份失败：{error}", exc_info=True)
            return {"success": False, "message": str(error), "items": [], "total": 0}

    def api_rss_history(self, offset: int = 0, limit: int = 50) -> Dict[str, Any]:
        return {
            "success": True,
            **self._require_store().list_rss_history(offset=offset, limit=limit),
        }

    def api_rss_test(
        self,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        try:
            raw_task = (payload or {}).get("task")
            if not isinstance(raw_task, dict):
                raise ValueError("缺少需要测试的 RSS 任务配置")
            task = normalize_rss_tasks([raw_task])[0]
            result = RssPreviewService(
                existing_keys=self._require_store().find_rss_source_keys,
            ).run(task)
            counts = result.get("counts") or {}
            return {
                "success": True,
                "message": (
                    f"读取 {counts.get('total', 0)} 条，"
                    f"可处理 {counts.get('ready', 0)} 条"
                ),
                "result": result,
            }
        except (RssFeedError, TypeError, ValueError) as error:
            return {"success": False, "message": str(error), "result": None}
        except Exception as error:
            logger.error(f"RSS一条龙：RSS 只读测试失败：{error}", exc_info=True)
            return {
                "success": False,
                "message": "RSS 测试失败，请查看 MoviePilot 日志",
                "result": None,
            }

    def api_rss_run(
        self,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        task_id = str((payload or {}).get("task_id") or "").strip()
        if not task_id:
            return {"success": False, "message": "缺少 RSS 任务 ID"}
        task = next(
            (item for item in self._require_store().list_all_rss_tasks()
             if str(item.get("id") or "") == task_id),
            None,
        )
        task_config = task.get("config") if isinstance(task, dict) else {}
        if str((task_config or {}).get("task_type") or "rss").strip().casefold() == "manual":
            run_mode = str((payload or {}).get("run_mode") or "all").strip().casefold()
            return self._start_manual_refresh(
                task_id,
                run_mode if run_mode in {"single", "repair"} else "all",
            )
        return self._start_rss_run(task_id=task_id, source="manual")

    def _start_manual_refresh(
        self, selected_task_id: str, run_mode: str = "all"
    ) -> Dict[str, Any]:
        store = self._require_store()
        if not self._manual_refresh_lock.acquire(blocking=False):
            running = (
                store.get_background_task(self._manual_refresh_task_id)
                if self._manual_refresh_task_id
                else None
            )
            return {
                "success": False,
                "message": "手动添加处理正在运行",
                "task_id": running.get("id") if running else None,
            }
        task_id = uuid.uuid4().hex
        try:
            self._manual_refresh_stop_event.clear()
            self._manual_refresh_task_id = task_id
            self._manual_refresh_selected_task_id = selected_task_id
            self._manual_refresh_run_mode = (
                run_mode if run_mode in {"single", "repair"} else "all"
            )
            task = next(
                (
                    item for item in store.list_all_rss_tasks()
                    if str(item.get("id") or "").strip() == selected_task_id
                ),
                {},
            )
            store.create_background_task(
                task_id,
                QB_TASK_TYPE,
                task_name=f"手动添加 · {task.get('name') or selected_task_id}",
                result={
                    "mode": "manual",
                    "run_mode": self._manual_refresh_run_mode,
                    "rss_task_id": selected_task_id,
                    "stop_requested": False,
                },
            )
            thread = threading.Thread(
                target=self._run_manual_refresh,
                kwargs={
                    "task_id": task_id,
                    "selected_task_id": selected_task_id,
                    "run_mode": self._manual_refresh_run_mode,
                },
                name=f"rssallinone-manual-{task_id[:8]}",
                daemon=True,
            )
            thread.start()
        except Exception as error:
            store.finish_background_task(
                task_id,
                "failed",
                error_message=f"后台线程启动失败：{error}",
            )
            self._manual_refresh_lock.release()
            self._manual_refresh_task_id = ""
            self._manual_refresh_selected_task_id = ""
            self._manual_refresh_run_mode = "all"
            raise
        return {
            "success": True,
            "message": (
                "手动添加试跑已启动，本次只处理一条"
                if self._manual_refresh_run_mode == "single"
                else (
                    "手动添加存量元数据修复已启动"
                    if self._manual_refresh_run_mode == "repair"
                    else "手动添加自动处理已启动"
                )
            ),
            "task_id": task_id,
            "run_mode": self._manual_refresh_run_mode,
        }

    def api_manual_refresh_stop(
        self, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        requested_task_id = str((payload or {}).get("task_id") or "").strip()
        active_task_id = str(self._manual_refresh_task_id or "").strip()
        if not active_task_id or not self._manual_refresh_lock.locked():
            return {"success": False, "message": "当前没有正在运行的手动添加处理"}
        if requested_task_id and requested_task_id != active_task_id:
            return {"success": False, "message": "指定的手动添加处理已经结束"}
        self._manual_refresh_stop_event.set()
        store = self._store
        if store:
            task = store.get_background_task(active_task_id) or {}
            result = dict(task.get("result") or {})
            result["mode"] = "manual"
            result["run_mode"] = self._manual_refresh_run_mode
            result["rss_task_id"] = self._manual_refresh_selected_task_id
            result["stop_requested"] = True
            store.update_background_task(
                active_task_id,
                result=result,
                error_message="已请求停止，当前步骤结束后退出",
            )
        logger.info(
            "RSS一条龙：已请求停止手动添加处理，任务=%s",
            self._manual_refresh_selected_task_id or active_task_id,
        )
        return {
            "success": True,
            "task_id": active_task_id,
            "message": "已请求停止，当前步骤结束后将立即退出",
        }

    def _run_manual_refresh(
        self,
        *,
        task_id: str,
        selected_task_id: str,
        run_mode: str = "all",
    ) -> None:
        store = self._store
        if not store:
            self._manual_refresh_task_id = ""
            self._manual_refresh_selected_task_id = ""
            self._manual_refresh_run_mode = "all"
            self._manual_refresh_lock.release()
            return
        try:
            mode_label = {
                "single": "试跑一条",
                "repair": "修复存量元数据",
            }.get(run_mode, "自动处理")
            logger.info(
                f"RSS一条龙：开始手动添加串行处理，任务={selected_task_id}，"
                f"模式={mode_label}"
            )
            if run_mode == "repair":
                result = self._repair_manual_metadata_task(
                    task_id=task_id,
                    selected_task_id=selected_task_id,
                    stop_event=self._manual_refresh_stop_event,
                )
                state = "cancelled" if result.get("cancelled") else (
                    "failed" if result.get("failed") and not result.get("repaired")
                    else "succeeded"
                )
                store.finish_background_task(
                    task_id,
                    state,
                    result=result,
                    error_message=(
                        "用户停止手动添加处理"
                        if state == "cancelled"
                        else str(result.get("message") or "") if state == "failed"
                        else ""
                    ),
                )
                return
            try:
                qb_result = QbSyncService(
                    store=store,
                    inventory_checker=LocalInventoryChecker([]),
                    library_layout=self._library_layout,
                    logger=logger,
                ).run(
                    task_id,
                    force_recognition=True,
                    stop_event=self._manual_refresh_stop_event,
                    rss_task_id=selected_task_id,
                    max_items=1 if run_mode == "single" else None,
                    finish_task=False,
                    run_mode=run_mode,
                )
            except Exception as error:
                logger.error(
                    "RSS一条龙：手动添加读取 qB 失败，继续检查本地目录：%s",
                    error,
                )
                qb_result = {
                    "mode": "manual",
                    "run_mode": run_mode,
                    "rss_task_id": selected_task_id,
                    "handled": 0,
                    "errors": [{"message": str(error)}],
                }
            logger.info(
                "RSS一条龙：手动 qB 阶段完成，任务=%s，扫描=%s，处理=%s，"
                "识别=%s，未识别=%s，已存在=%s，已跳过=%s，错误=%s",
                selected_task_id,
                int(qb_result.get("scanned") or 0),
                int(qb_result.get("handled") or 0),
                int(qb_result.get("recognized") or 0),
                int(qb_result.get("unrecognized") or 0),
                int(qb_result.get("existing") or 0),
                int(qb_result.get("completed_skipped") or 0),
                len(qb_result.get("errors") or []),
            )
            if self._manual_refresh_stop_event.is_set() or qb_result.get("cancelled"):
                store.finish_background_task(
                    task_id,
                    "cancelled",
                    result={
                        **qb_result,
                        "mode": "manual",
                        "run_mode": run_mode,
                        "rss_task_id": selected_task_id,
                        "stop_requested": True,
                    },
                    error_message="用户停止手动添加处理",
                )
                return
            if run_mode == "single" and int(qb_result.get("handled") or 0) > 0:
                state = "failed" if qb_result.get("errors") else "succeeded"
                store.finish_background_task(
                    task_id,
                    state,
                    result={
                        **qb_result,
                        "mode": "manual",
                        "run_mode": run_mode,
                        "rss_task_id": selected_task_id,
                        "phase": "qb",
                    },
                    error_message=(
                        str((qb_result.get("errors") or [{}])[0].get("message") or "")
                        if state == "failed" else ""
                    ),
                )
                return
            local_result = self._process_manual_local_tasks(
                selected_task_id,
                stop_event=self._manual_refresh_stop_event,
                max_items=1 if run_mode == "single" else None,
            )
            combined_result = {
                **qb_result,
                "mode": "manual",
                "run_mode": run_mode,
                "rss_task_id": selected_task_id,
                "phase": "local" if local_result.get("handled") else "complete",
                "handled": (
                    int(qb_result.get("handled") or 0)
                    + int(local_result.get("handled") or 0)
                ),
                "local": local_result,
            }
            if self._manual_refresh_stop_event.is_set() or local_result.get("cancelled"):
                store.finish_background_task(
                    task_id,
                    "cancelled",
                    result={**combined_result, "stop_requested": True},
                    error_message="用户停止手动添加处理",
                )
                return
            state = (
                "failed"
                if int(local_result.get("failed") or 0)
                or (qb_result.get("errors") and not local_result.get("handled"))
                else "succeeded"
            )
            store.finish_background_task(
                task_id,
                state,
                result=combined_result,
                error_message=(
                    str(local_result.get("message") or "") if state == "failed" else ""
                ),
            )
        except Exception as error:
            logger.error(f"RSS一条龙：手动添加处理失败：{error}", exc_info=True)
            store.finish_background_task(task_id, "failed", error_message=str(error))
        finally:
            self._manual_refresh_task_id = ""
            self._manual_refresh_selected_task_id = ""
            self._manual_refresh_run_mode = "all"
            self._manual_refresh_stop_event.clear()
            self._manual_refresh_lock.release()

    def _repair_manual_metadata_task(
        self,
        *,
        task_id: str,
        selected_task_id: str,
        stop_event: threading.Event,
    ) -> Dict[str, Any]:
        """Refresh saved manual cards without changing their workflow state."""

        store = self._require_store()
        task = store.get_rss_task(selected_task_id) or {}
        config = task.get("config") if isinstance(task.get("config"), dict) else {}
        if str(config.get("task_type") or "rss").strip().casefold() != "manual":
            raise ValueError("该任务不是手动添加任务，拒绝修复")

        snapshots = store.list_torrent_snapshots_for_task(selected_task_id)
        local_items = []
        for item in store.list_media_for_task(selected_task_id):
            details = item.get("details") if isinstance(item.get("details"), dict) else {}
            source_kind = str(
                (details.get("source_identity") or {}).get("kind") or ""
            ).strip()
            if source_kind in {"local_folder", "local_file"}:
                local_items.append(item)

        total = len(snapshots) + len(local_items)
        result: Dict[str, Any] = {
            "mode": "manual",
            "run_mode": "repair",
            "rss_task_id": selected_task_id,
            "total": total,
            "handled": 0,
            "repaired": 0,
            "failed": 0,
            "cancelled": False,
            "errors": [],
        }
        processed = succeeded = failed = 0

        def update_progress(current_item: object) -> None:
            store.update_background_task(
                task_id,
                current_item=str(current_item or ""),
                processed=processed,
                succeeded=succeeded,
                failed=failed,
                total=total,
                result=result,
            )

        logger.info(
            "RSS一条龙：手动添加存量元数据修复开始，任务=%s，qB=%s，本地=%s",
            task.get("name") or selected_task_id,
            len(snapshots),
            len(local_items),
        )

        qb_service = self._qb_sync_service()
        for snapshot in snapshots:
            if stop_event.is_set():
                result["cancelled"] = True
                break
            downloader_id = str(snapshot.get("downloader_id") or "").strip()
            info_hash = str(snapshot.get("info_hash") or "").strip().lower()
            title = str(snapshot.get("name") or info_hash).strip()
            try:
                qb_service.refresh_item(
                    downloader_id,
                    info_hash,
                    allow_completion_transition=False,
                    force_manual_metadata_refresh=True,
                )
                succeeded += 1
                result["repaired"] += 1
            except Exception as error:
                failed += 1
                result["failed"] += 1
                result["errors"].append({
                    "kind": "qb",
                    "downloader_id": downloader_id,
                    "info_hash": info_hash,
                    "title": title,
                    "message": str(error),
                })
                logger.error(
                    "RSS一条龙：手动 qB 存量元数据修复失败 %s/%s：%s",
                    downloader_id,
                    info_hash,
                    error,
                )
            processed += 1
            result["handled"] = processed
            update_progress(title)

        if not result["cancelled"]:
            for item in local_items:
                if stop_event.is_set():
                    result["cancelled"] = True
                    break
                media_id = str(item.get("id") or "").strip()
                source_path = str(item.get("source_path") or "").strip()
                details = item.get("details") if isinstance(item.get("details"), dict) else {}
                labels = details.get("site_labels") if isinstance(details.get("site_labels"), dict) else {}
                torrent = details.get("torrent") if isinstance(details.get("torrent"), dict) else {}
                search_title = str(
                    labels.get("search_title")
                    or torrent.get("name")
                    or item.get("source_name")
                    or Path(source_path).name
                ).strip()
                try:
                    self._file_manager_service().recognize_entry(
                        source_path,
                        stop_event=stop_event,
                        manual_override=details.get("manual_override"),
                        refresh_media_id=media_id,
                        task_id=selected_task_id,
                        task_name=str(task.get("name") or "手动添加"),
                        site_id=str(config.get("site_id") or ""),
                        recognize_cn=True,
                        recognize_fx=True,
                        add_chinese_title=self._as_bool(
                            config.get("add_chinese_title", False)
                        ),
                        cn_keywords=str(config.get("cn_keywords") or "国语,国配"),
                        query_interval=config.get("query_interval") or 60,
                        rename_rules=str(config.get("rename_rules") or ""),
                        site_search_title=search_title,
                    )
                    succeeded += 1
                    result["repaired"] += 1
                except Exception as error:
                    if stop_event.is_set():
                        result["cancelled"] = True
                        break
                    failed += 1
                    result["failed"] += 1
                    result["errors"].append({
                        "kind": "local",
                        "media_id": media_id,
                        "source_path": source_path,
                        "title": search_title,
                        "message": str(error),
                    })
                    logger.error(
                        "RSS一条龙：手动本地存量元数据修复失败 %s：%s",
                        source_path,
                        error,
                    )
                processed += 1
                result["handled"] = processed
                update_progress(search_title)

        result["message"] = (
            f"存量元数据修复{'已停止' if result['cancelled'] else '完成'}："
            f"修正 {result['repaired']} 项，失败 {result['failed']} 项"
        )
        logger.info(
            "RSS一条龙：%s，任务=%s",
            result["message"],
            task.get("name") or selected_task_id,
        )
        return result

    def api_rss_control(
        self,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        enabled = bool((payload or {}).get("enabled"))
        self._rss_enabled = enabled
        if enabled:
            self._rss_stop_event.clear()
            self._dispatch_rss_queue()
        else:
            self._rss_stop_event.set()
        self._runtime_config["rss_enabled"] = enabled
        try:
            update_config = getattr(self, "update_config", None)
            if callable(update_config):
                update_config(deepcopy(self._runtime_config))
        except Exception as error:
            logger.error(f"RSS一条龙：保存 RSS 运行开关失败：{error}", exc_info=True)
            return {"success": False, "message": "RSS 运行开关保存失败"}
        return {
            "success": True,
            "enabled": enabled,
            "message": "RSS 调度已恢复" if enabled else "RSS 调度已暂停",
        }

    def api_background_tasks(self, offset: int = 0, limit: int = 50) -> Dict[str, Any]:
        return {
            "success": True,
            **self._require_store().list_background_tasks(
                offset=offset, limit=limit, failures_only=True,
            ),
        }

    def api_clear_background_tasks(self) -> Dict[str, Any]:
        result = self._require_store().clear_background_tasks(failures_only=True)
        deleted = int(result.get("deleted") or 0)
        running = int(result.get("running") or 0)
        return {
            "success": True,
            **result,
            "message": (
                f"已清除 {deleted} 条失败后台任务"
                + (f"，保留 {running} 条运行中任务" if running else "")
            ),
        }

    def _scheduled_background_task_cleanup(self) -> None:
        store = self._store
        if not store:
            return
        try:
            deleted = 0
            while not self._stop_event.is_set():
                count = store.prune_background_tasks()
                deleted += count
                if count < 200:
                    break
            if deleted:
                logger.info(f"RSS一条龙：已清理 {deleted} 条超过 3 天的无错误后台任务记录")
        except Exception as error:
            logger.error(f"RSS一条龙：后台任务历史清理失败：{error}")

    def api_background_task(self, task_id: str) -> Dict[str, Any]:
        task = self._require_store().get_background_task(str(task_id or "").strip())
        if not task:
            return {"success": False, "message": "后台任务不存在"}
        return {"success": True, "task": task}

    def _scheduled_rss_run(self, task_id: str) -> None:
        if not self._rss_enabled:
            return
        self._start_rss_run(task_id=str(task_id or "").strip(), source="scheduler")

    def _scheduled_rss_start(self, task_id: str) -> None:
        """Resume paused, incomplete qB tasks for one RSS task."""
        store = self._store
        if not self._rss_enabled or not store:
            return
        task_id = str(task_id or "").strip()
        task = next(
            (
                item
                for item in store.list_all_rss_tasks()
                if str(item.get("id") or "").strip() == task_id
            ),
            None,
        )
        if not task or not task.get("enabled"):
            return
        config = task.get("config") if isinstance(task.get("config"), dict) else {}
        if not bool(config.get("download_enabled", True)):
            logger.info("RSS一条龙：任务 %s 未启用自动下载", task.get("name") or task_id)
            return
        downloader = str(config.get("qb_downloader") or "").strip()
        category = str(config.get("qb_category") or "").strip()
        if not downloader or not category:
            return
        try:
            candidates: List[str] = []
            for item in MoviePilotQbGateway.list_torrents(downloader):
                raw = MoviePilotQbGateway.torrent_dict(item)
                if str(raw.get("category") or "").strip() != category:
                    continue
                info_hash = str(raw.get("hash") or raw.get("info_hash") or "").strip().lower()
                if not info_hash or self._torrent_is_completed(raw):
                    continue
                history = store.latest_rss_history_for_torrent(downloader, info_hash) or {}
                if task_name_sync_pending(history, raw.get("title") or raw.get("name") or ""):
                    logger.warning("RSS一条龙：qB 任务名尚未同步，跳过自动下载：%s", info_hash)
                    continue
                snapshot = store.get_torrent_snapshot(downloader, info_hash)
                if str((snapshot or {}).get("inventory_state") or "").strip() == "exists":
                    continue
                state = str(raw.get("state") or "").strip().casefold()
                if state not in {"paused", "pauseddl", "pausedup", "stopped", "stoppeddl"}:
                    continue
                candidates.append(info_hash)
            if candidates:
                if not MoviePilotQbGateway.resume_torrents(downloader, candidates):
                    raise RuntimeError("qB 返回启动失败")
                logger.info(
                    "RSS一条龙：开始任务 CRON 已启动 %s 个 qB 任务，RSS任务=%s，分类=%s",
                    len(candidates),
                    task.get("name") or task_id,
                    category,
                )
        except Exception as error:
            logger.error(
                "RSS一条龙：开始任务 CRON 执行失败，RSS任务=%s：%s",
                task.get("name") or task_id,
                error,
                exc_info=True,
            )

    def _scheduled_qb_deletes(self) -> None:
        if not self._store or not self._qb_delete_lock.acquire(blocking=False):
            return
        try:
            for job in self._store.claim_due_qb_delete_jobs():
                try:
                    torrent = None
                    for item in MoviePilotQbGateway.list_torrents(
                        str(job.get("downloader_id") or "")
                    ):
                        raw = MoviePilotQbGateway.torrent_dict(item)
                        if str(raw.get("hash") or "").strip().lower() == str(
                            job.get("info_hash") or ""
                        ).strip().lower():
                            torrent = raw
                            break
                    if self._rss_task_uses_hr_scan(self._rss_task_by_id(job.get("task_id"))):
                        # Old jobs created before HR became an independent policy
                        # are no longer actionable by the ordinary due-delete loop.
                        self._store.delete_qb_delete_job(job.get("id"))
                        logger.info(
                            "RSS一条龙：HR 扫描已接管，已取消到期删除 "
                            f"{job.get('downloader_id')}/{job.get('info_hash')}"
                        )
                        continue
                    if torrent and not self._torrent_is_completed(torrent):
                        raise RuntimeError("qB 任务当前尚未完成，延后删除")
                    if torrent and not MoviePilotQbGateway.remove_torrent(
                        str(job.get("downloader_id") or ""),
                        str(job.get("info_hash") or ""),
                        bool(job.get("delete_files")),
                    ):
                        raise RuntimeError("qB 删除任务返回失败")
                    if torrent and not self._confirm_qb_torrent_absent(
                        job.get("downloader_id"), job.get("info_hash")
                    ):
                        raise RuntimeError(
                            "qB 删除接口已返回成功，但任务仍然存在"
                        )
                    self._store.finish_qb_delete_job(
                        job.get("id"), success=True
                    )
                    self._store.archive_rss_history_for_torrent(
                        job.get("downloader_id"), job.get("info_hash")
                    )
                    self._store.delete_torrent_snapshot(
                        job.get("downloader_id"), job.get("info_hash")
                    )
                    self._store.delete_qb_delete_job(job.get("id"))
                    logger.info(
                        "RSS一条龙：qB 到期删除完成 "
                        f"{job.get('downloader_id')}/{job.get('info_hash')}，"
                        f"删除文件={bool(job.get('delete_files'))}"
                        + ("，任务已由 qB 或用户提前移除" if not torrent else "")
                    )
                except Exception as error:
                    retry_at = (
                        datetime.now(timezone.utc) + timedelta(seconds=60)
                    ).isoformat(timespec="seconds")
                    self._store.finish_qb_delete_job(
                        job.get("id"),
                        success=False,
                        error=str(error),
                        retry_at=retry_at,
                    )
                    logger.error(
                        "RSS一条龙：qB 到期删除失败，60 秒后重试："
                        f"{job.get('downloader_id')}/{job.get('info_hash')}：{error}"
                    )
        finally:
            self._qb_delete_lock.release()
            self._drain_deferred_hr_scans()

    def _scheduled_pending_import(self) -> None:
        self._start_pending_import("cron")

    def _supervise_pending_import(self) -> None:
        try:
            status = self._pending_coordinator().status()
        except Exception as error:
            logger.error(f"RSS一条龙：读取待入库恢复状态失败：{error}")
            return
        batch = status.get("batch") or {}
        if batch or status.get("importing"):
            self._start_pending_import("supervisor")

    def _scheduled_hr_scan(self, task_id: str = "") -> None:
        task = self._rss_task_by_id(task_id)
        task_name = str((task or {}).get("name") or task_id or "未知任务")
        if not self._store:
            logger.info(f"RSS一条龙：HR扫描跳过，任务={task_name}，插件存储尚未就绪")
            return
        if not self._qb_delete_lock.acquire(blocking=False):
            normalized_task_id = str(task_id or "").strip()
            with self._hr_deferred_lock:
                already_deferred = normalized_task_id in self._hr_deferred_task_ids
                self._hr_deferred_task_ids.add(normalized_task_id)
            if not already_deferred:
                logger.info(
                    f"RSS一条龙：HR扫描延后，任务={task_name}，"
                    "已有 qB 删除/HR 扫描正在执行，锁释放后补执行"
                )
            return
        try:
            logger.info(f"RSS一条龙：HR扫描开始，任务={task_name}，触发方式=CRON")
            self._run_hr_scan(str(task_id or "").strip())
        finally:
            self._qb_delete_lock.release()
            self._drain_deferred_hr_scans()

    def _drain_deferred_hr_scans(self) -> None:
        if self._stop_event.is_set():
            return
        with self._hr_deferred_lock:
            task_ids = list(self._hr_deferred_task_ids)
            self._hr_deferred_task_ids.clear()
        for task_id in task_ids:
            if self._stop_event.is_set():
                return
            self._scheduled_hr_scan(task_id)

    def _run_hr_scan(self, task_id: str) -> None:
        task = self._rss_task_by_id(task_id)
        task_name = str((task or {}).get("name") or task_id or "未知任务")
        if not task or not task.get("enabled"):
            logger.info(f"RSS一条龙：HR扫描结束，任务={task_name}，任务不存在或未启用")
            return
        config = task.get("config") if isinstance(task.get("config"), dict) else {}
        if not bool(config.get("hr_enabled")):
            logger.info(f"RSS一条龙：HR扫描跳过，任务={task_name}，未启用 HR")
            return
        site_id = str(config.get("site_id") or "").strip()
        if not site_id:
            logger.error(f"RSS一条龙：任务 {task.get('name') or task_id} 已启用 HR，但没有站点身份")
            return
        try:
            access = MoviePilotRssGateway.site_access(site_id)
        except Exception as error:
            logger.error(f"RSS一条龙：读取彩虹岛站点身份失败，本轮不删除：{error}")
            return
        if identify_site_kind(access) != "chd":
            logger.info(f"RSS一条龙：任务 {task.get('name') or task_id} 不是彩虹岛，已忽略 HR 扫描")
            return
        try:
            hr_ids = self._chd_hr_torrent_ids(access)
        except Exception as error:
            logger.error(f"RSS一条龙：读取彩虹岛 HR 列表失败，本轮不删除：{error}")
            return
        
        downloader = str(config.get("qb_downloader") or "").strip()
        category = str(config.get("qb_category") or "").strip()
        delete_files = bool(config.get("delete_files"))
        
        if not downloader or not category:
            logger.error(f"RSS一条龙：任务 {task_name} 缺少下载器或分类配置")
            return
        
        logger.info(
            f"RSS一条龙：HR名单读取完成，任务={task_name}，"
            f"名单种子数={len(hr_ids)}，删除文件={delete_files}"
        )
        
        # 从 qB 读取该分类的所有种子
        try:
            all_torrents = MoviePilotQbGateway.list_torrents(downloader)
        except Exception as error:
            logger.error(f"RSS一条龙：读取 qB 种子列表失败，任务={task_name}：{error}")
            return
        
        # MoviePilot 新版返回 DownloaderTorrent（Pydantic 对象），旧版可能返回字典。
        # HR 扫描后续需要多次读取字段，统一转换，避免直接调用对象的 .get。
        category_torrents: list[dict[str, Any]] = []
        all_qb_hashes: set[str] = set()
        for item in all_torrents:
            try:
                torrent = MoviePilotQbGateway.torrent_dict(item)
            except (TypeError, ValueError) as error:
                logger.warning(
                    f"RSS一条龙：HR扫描跳过无法转换的 qB 任务，任务={task_name}：{error}"
                )
                continue
            normalized_hash = str(torrent.get("hash") or "").strip().lower()
            if normalized_hash:
                all_qb_hashes.add(normalized_hash)
            if str(torrent.get("category") or "").strip() == category:
                category_torrents.append(torrent)
        
        logger.info(
            f"RSS一条龙：qB 分类种子统计，任务={task_name}，"
            f"分类={category}，种子总数={len(category_torrents)}"
        )
        
        hr_records = self._store.list_hr_torrents_for_task(task_id)
        managed_records = {
            str(record.get("info_hash") or "").strip().lower(): record
            for record in hr_records
            if str(record.get("downloader_id") or "").strip() == downloader
            and str(record.get("category") or "").strip() == category
            and str(record.get("info_hash") or "").strip()
        }
        stats = {
            "qb_total": len(category_torrents),
            "managed": 0,
            "unmanaged": 0,
            "completed": 0,
            "incomplete": 0,
            "in_hr": 0,
            "protected": 0,
            "deleted": 0,
            "already_absent": 0,
            "failed": 0,
        }
        seen_hashes: set[str] = set()
        for torrent in category_torrents:
            info_hash = str(torrent.get("hash") or "").strip().lower()
            if not info_hash:
                continue
            record = managed_records.get(info_hash)
            if not record:
                # Only torrents registered by a future RSS add are managed.
                # Existing category contents must never become deletion
                # candidates through title, comment or RSS-history guessing.
                stats["unmanaged"] += 1
                continue
            stats["managed"] += 1
            seen_hashes.add(info_hash)

            if not self._torrent_is_completed(torrent):
                stats["incomplete"] += 1
                self._store.update_hr_torrent(
                    task_id, downloader, info_hash,
                    state="downloading",
                    source_path=str(
                        torrent.get("content_path")
                        or torrent.get("save_path")
                        or record.get("source_path")
                        or ""
                    ).strip(),
                )
                continue
            stats["completed"] += 1
            torrent_id = str(record.get("torrent_id") or "").strip()
            if torrent_id in hr_ids:
                stats["in_hr"] += 1
                self._store.update_hr_torrent(
                    task_id, downloader, info_hash, state="seeding"
                )
                continue
            safe_to_delete, safety_reason = self._hr_record_safe_to_delete(record)
            if not safe_to_delete:
                stats["protected"] += 1
                self._store.update_hr_torrent(
                    task_id, downloader, info_hash,
                    state="protected",
                    details={
                        **(record.get("details") or {}),
                        "last_protection_reason": safety_reason,
                        "last_protected_at": utc_now(),
                    },
                )
                logger.warning(
                    f"RSS一条龙：HR到期但安全保护未通过，已保留 "
                    f"{downloader}/{info_hash}，硬链接状态="
                    f"{record.get('hardlink_state') or 'unknown'}，下游状态="
                    f"{record.get('downstream_state') or 'unknown'}，原因={safety_reason}"
                )
                continue

            try:
                result = self._delete_completed_qb_torrent(
                    downloader_id=downloader,
                    info_hash=info_hash,
                    delete_files=delete_files,
                    reason="HR名单",
                )
                if result == "incomplete":
                    stats["incomplete"] += 1
                elif result == "missing":
                    stats["already_absent"] += 1
                    self._store.update_hr_torrent(
                        task_id, downloader, info_hash,
                        state="missing", deleted_at=utc_now(),
                    )
                else:
                    stats["deleted"] += 1
                    self._store.update_hr_torrent(
                        task_id, downloader, info_hash,
                        state="deleted", deleted_at=utc_now(),
                    )
            except Exception as error:
                stats["failed"] += 1
                logger.error(
                    f"RSS一条龙：HR 扫描删除失败 "
                    f"{downloader}/{info_hash}：{error}"
                )

        for info_hash, record in managed_records.items():
            if info_hash in seen_hashes:
                continue
            if info_hash in all_qb_hashes:
                stats["protected"] += 1
                self._store.update_hr_torrent(
                    task_id, downloader, info_hash,
                    state="protected",
                    details={
                        **(record.get("details") or {}),
                        "last_protection_reason": "qB 分类已改变",
                        "last_protected_at": utc_now(),
                    },
                )
                continue
            stats["already_absent"] += 1
            self._store.update_hr_torrent(
                task_id, downloader, info_hash,
                state="missing", deleted_at=utc_now(),
                details={
                    **(record.get("details") or {}),
                    "missing_from_qb_at": utc_now(),
                },
            )

        logger.info(
            f"RSS一条龙：HR扫描结束，任务={task_name}，"
            f"qB总数={stats['qb_total']}，已接管={stats['managed']}，"
            f"未接管旧任务={stats['unmanaged']}，已完成={stats['completed']}，"
            f"未完成={stats['incomplete']}，仍在HR名单={stats['in_hr']}，"
            f"安全保护未通过={stats['protected']}，已删除={stats['deleted']}，"
            f"已不存在={stats['already_absent']}，失败={stats['failed']}"
        )


    def _delete_completed_qb_torrent(
        self,
        *,
        downloader_id: object,
        info_hash: object,
        delete_files: bool,
        reason: str,
    ) -> str:
        torrent = self._find_qb_torrent(downloader_id, info_hash)
        if torrent and not self._torrent_is_completed(torrent):
            return "incomplete"
        if torrent and not MoviePilotQbGateway.remove_torrent(
            str(downloader_id or ""),
            str(info_hash or ""),
            bool(delete_files),
        ):
            raise RuntimeError("qB 删除任务返回失败")
        if torrent and not self._confirm_qb_torrent_absent(downloader_id, info_hash):
            raise RuntimeError("qB 删除接口已返回成功，但任务仍然存在")
        if self._store:
            self._store.archive_rss_history_for_torrent(downloader_id, info_hash)
            self._store.delete_torrent_snapshot(downloader_id, info_hash)
            self._store.delete_qb_delete_jobs_for_torrent(downloader_id, info_hash)
        logger.info(
            f"RSS一条龙：{reason}删除完成 {downloader_id}/{info_hash}，"
            f"删除文件={bool(delete_files)}"
            + ("，任务已由 qB 或用户提前移除" if not torrent else "")
        )
        return "missing" if not torrent else "deleted"

    def _find_qb_torrent(self, downloader_id: object, info_hash: object) -> Optional[Dict[str, Any]]:
        downloader = str(downloader_id or "").strip()
        normalized_hash = str(info_hash or "").strip().lower()
        if not downloader or not normalized_hash:
            return None
        for item in MoviePilotQbGateway.list_torrents(downloader):
            raw = MoviePilotQbGateway.torrent_dict(item)
            if str(raw.get("hash") or "").strip().lower() == normalized_hash:
                return raw
        return None

    def _rss_task_by_id(self, task_id: object) -> Optional[Dict[str, Any]]:
        normalized = str(task_id or "").strip()
        if not normalized or not self._store:
            return None
        return next(
            (
                item
                for item in self._store.list_all_rss_tasks()
                if str(item.get("id") or "").strip() == normalized
            ),
            None,
        )

    def _rss_task_uses_hr_scan(self, task: Optional[Dict[str, Any]]) -> bool:
        if not task:
            return False
        config = task.get("config") if isinstance(task.get("config"), dict) else {}
        return bool(config.get("hr_enabled"))

    def _chd_hr_torrent_ids(self, access: Any) -> set[str]:
        access_key = "|".join((
            str(getattr(access, "site_url", "") or "").strip(),
            str(getattr(access, "site_key", "") or "").strip(),
            str(getattr(access, "cookie", "") or "").strip(),
        ))
        list_url = self._chd_hr_url_cache.get(access_key, "")
        try:
            if not list_url:
                list_url = chd_hr_list_url(access)
        except ChdHrError as error:
            if "无法确定 HR 用户 ID" not in str(error):
                raise RuntimeError(f"读取彩虹岛 HR 列表失败：{error}") from error
            probe = MoviePilotRssGateway.fetch_site_html("https://ptchdbits.co/hnr.php", access)
            list_url = chd_hr_list_url(access, probe)
        except Exception as error:
            raise RuntimeError(f"读取彩虹岛 HR 列表失败：{error}") from error
        self._chd_hr_url_cache[access_key] = list_url
        cached = self._chd_hr_cache.get(list_url)
        if isinstance(cached, dict):
            try:
                fetched_at = datetime.fromisoformat(str(cached.get("fetched_at") or ""))
                if fetched_at.tzinfo is None:
                    fetched_at = fetched_at.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) - fetched_at < timedelta(minutes=5):
                    return set(cached.get("ids") or [])
            except (TypeError, ValueError):
                pass
        try:
            # CHD displays at most 25 HR rows per page.  The first page also
            # exposes the total count next to the H&R link, so use it to
            # fetch every numbered page without guessing a fixed limit.
            first_page = MoviePilotRssGateway.fetch_site_html(list_url, access)
            ids = parse_chd_hr_torrent_ids(first_page)
            link_count = count_chd_hr_torrent_links(first_page)
            total_count = parse_chd_hr_total_count(first_page)
            page_count = (
                max(1, (total_count + CHD_HR_PAGE_SIZE - 1) // CHD_HR_PAGE_SIZE)
                if total_count
                else 1
            )
            page_stats = [link_count]
            logger.info(
                f"RSS一条龙：彩虹岛 HR 页面读取，页码=0，"
                f"解析={link_count}，唯一={len(ids)}，地址={list_url}"
            )
            for page_number in range(1, page_count):
                page_url = chd_hr_page_url(list_url, page_number)
                page_html = MoviePilotRssGateway.fetch_site_html(page_url, access)
                page_ids = parse_chd_hr_torrent_ids(page_html)
                page_link_count = count_chd_hr_torrent_links(page_html)
                page_stats.append(page_link_count)
                ids.extend(page_ids)
                logger.info(
                    f"RSS一条龙：彩虹岛 HR 页面读取，页码={page_number}，"
                    f"解析={page_link_count}，唯一={len(page_ids)}，地址={page_url}"
                )
            parsed_before_dedupe = len(ids)
            parsed_link_count = sum(page_stats)
            ids = list(dict.fromkeys(ids))
            if total_count > 0 and parsed_link_count != total_count:
                raise ChdHrError(
                    f"HR 页面记录不完整：页面显示 {total_count} 条，"
                    f"实际解析 {parsed_link_count} 条，唯一种子 {len(ids)} 条，"
                    f"分页解析={page_stats}，去重前={parsed_before_dedupe}"
                )
        except Exception as error:
            raise RuntimeError(f"读取彩虹岛 HR 列表失败：{error}") from error
        if total_count:
            logger.info(
                f"RSS一条龙：彩虹岛 HR 分页读取完成，记录总数={total_count}，"
                f"页数={page_count}，唯一种子数={len(ids)}",
            )
        result = set(ids)
        self._chd_hr_cache[list_url] = {
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "ids": result,
        }
        return result

    @staticmethod
    def _hr_record_safe_to_delete(record: Dict[str, Any]) -> tuple[bool, str]:
        if not bool(record.get("safe_to_delete")):
            return False, "记录尚未通过删除安全校验"
        downstream_state = str(record.get("downstream_state") or "").strip()
        if downstream_state == "cleaned_after_inventory":
            return True, "下游文件已在库存验证后由插件清理"
        if str(record.get("hardlink_state") or "").strip() != "linked":
            return False, "实时硬链接未成功建立"
        realtime = (record.get("details") or {}).get("realtime_hardlink") or {}
        targets = [
            str(item.get("target") or "").strip()
            for item in (realtime.get("files") or [])
            if isinstance(item, dict) and str(item.get("target") or "").strip()
        ]
        if not targets:
            return False, "缺少实时硬链接文件凭据"
        missing = [target for target in targets if not Path(target).is_file()]
        if missing:
            return False, f"实时硬链接文件缺失 {len(missing)} 个且没有库存清理凭据"
        return True, "实时硬链接文件仍然存在"

    @staticmethod
    def _torrent_is_completed(torrent: Dict[str, Any]) -> bool:
        try:
            progress = float(torrent.get("progress") or 0)
        except (TypeError, ValueError):
            progress = 0
        if progress >= 99.999 or 0.999999 <= progress <= 1.0:
            return True
        return str(torrent.get("state") or "").strip().casefold() in {
            "completed", "uploading", "stalledup", "pausedup",
            "queuedup", "checkingup", "forcedup",
        }

    def _confirm_qb_torrent_absent(
        self,
        downloader_id: object,
        info_hash: object,
        *,
        attempts: int = 4,
    ) -> bool:
        downloader = str(downloader_id or "").strip()
        normalized_hash = str(info_hash or "").strip().lower()
        if not downloader or not normalized_hash:
            return False
        attempts = max(1, int(attempts or 1))
        for attempt in range(attempts):
            found = False
            for item in MoviePilotQbGateway.list_torrents(downloader):
                raw = MoviePilotQbGateway.torrent_dict(item)
                if str(raw.get("hash") or "").strip().lower() == normalized_hash:
                    found = True
                    break
            if not found:
                return True
            if attempt + 1 < attempts:
                self._stop_event.wait(0.5)
        return False

    def _start_rss_run(self, *, task_id: str, source: str) -> Dict[str, Any]:
        store = self._require_store()
        if not self._rss_enabled:
            return {"success": False, "message": "RSS 调度已暂停"}
        task = next(
            (item for item in store.list_all_rss_tasks() if str(item.get("id") or "") == task_id),
            None,
        )
        if not task:
            return {"success": False, "message": "RSS 任务不存在"}
        if not task.get("enabled"):
            return {"success": False, "message": "RSS 任务未启用"}
        with self._rss_queue_lock:
            existing = self._find_pending_rss_run_locked(task_id)
            if existing:
                return {
                    "success": False,
                    "message": "该 RSS 任务已在执行队列中",
                    "task_id": existing.get("id"),
                    "state": existing.get("state"),
                }
            run_id = uuid.uuid4().hex
            store.create_background_task(
                run_id,
                RSS_RUN_TASK_TYPE,
                task_name=str(task.get("name") or task_id),
                state="queued",
                result={
                    "rss_task_id": task_id,
                    "task_name": str(task.get("name") or task_id),
                    "source": source,
                },
            )
            self._dispatch_rss_queue_locked()
            queued_task = store.get_background_task(run_id) or {}
        state = str(queued_task.get("state") or "queued")
        return {
            "success": True,
            "message": (
                "RSS 执行已启动"
                if state == "running"
                else "RSS 任务已加入执行队列"
            ),
            "task_id": run_id,
            "state": state,
        }

    def _find_pending_rss_run_locked(self, rss_task_id: str) -> Optional[Dict[str, Any]]:
        store = self._store
        if not store:
            return None
        normalized = str(rss_task_id or "").strip()
        for run_id, task_id in self._rss_active_run_ids.items():
            if task_id == normalized:
                return store.get_background_task(run_id) or {
                    "id": run_id,
                    "state": "running",
                }
        for item in store.list_background_tasks_by_state(
            RSS_RUN_TASK_TYPE,
            {"queued"},
        ):
            result = item.get("result") if isinstance(item.get("result"), dict) else {}
            if str(result.get("rss_task_id") or result.get("task_id") or "").strip() == normalized:
                return item
        return None

    def _dispatch_rss_queue(self) -> None:
        with self._rss_queue_lock:
            self._dispatch_rss_queue_locked()

    def _dispatch_rss_queue_locked(self) -> None:
        store = self._store
        if not store or not self._rss_enabled or self._rss_stop_event.is_set():
            return
        while len(self._rss_active_run_ids) < RSS_MAX_CONCURRENT_RUNS:
            queued = store.list_background_tasks_by_state(
                RSS_RUN_TASK_TYPE,
                {"queued"},
            )
            if not queued:
                return
            tasks = {
                str(item.get("id") or "").strip(): item
                for item in store.list_all_rss_tasks()
            }
            selected = None
            selected_task = None
            selected_downloader = ""
            selected_source = "scheduler"
            for item in queued:
                result = item.get("result") if isinstance(item.get("result"), dict) else {}
                rss_task_id = str(
                    result.get("rss_task_id") or result.get("task_id") or ""
                ).strip()
                task = tasks.get(rss_task_id)
                if not task or not task.get("enabled"):
                    store.finish_background_task(
                        item.get("id"),
                        "failed",
                        error_message=(
                            "排队期间 RSS 任务已删除或禁用"
                            if rss_task_id
                            else "排队记录缺少 RSS 任务 ID"
                        ),
                    )
                    continue
                config = task.get("config") if isinstance(task.get("config"), dict) else {}
                downloader = str(config.get("qb_downloader") or "").strip()
                if not downloader:
                    store.finish_background_task(
                        item.get("id"),
                        "failed",
                        error_message="RSS 任务未配置 QB 下载器",
                    )
                    continue
                if downloader in self._rss_active_downloaders.values():
                    continue
                selected = item
                selected_task = task
                selected_downloader = downloader
                selected_source = str(result.get("source") or "scheduler")
                break
            if not selected or not selected_task:
                return
            run_id = str(selected.get("id") or "").strip()
            rss_task_id = str(selected_task.get("id") or "").strip()
            if not store.start_background_task(run_id):
                continue
            self._rss_active_run_ids[run_id] = rss_task_id
            self._rss_active_downloaders[run_id] = selected_downloader
            try:
                thread = threading.Thread(
                    target=self._run_rss_task,
                    kwargs={
                        "background_task_id": run_id,
                        "task": deepcopy(selected_task),
                        "source": selected_source,
                    },
                    name=f"rssallinone-rss-{run_id[:8]}",
                    daemon=True,
                )
                thread.start()
            except Exception as error:
                self._rss_active_run_ids.pop(run_id, None)
                self._rss_active_downloaders.pop(run_id, None)
                store.finish_background_task(
                    run_id,
                    "failed",
                    error_message=f"后台线程启动失败：{error}",
                )

    def _run_rss_task(
        self,
        *,
        background_task_id: str,
        task: Dict[str, Any],
        source: str,
    ) -> None:
        store = self._store
        if not store:
            with self._rss_queue_lock:
                self._rss_active_run_ids.pop(background_task_id, None)
                self._rss_active_downloaders.pop(background_task_id, None)
            return
        try:
            logger.info(
                f"RSS一条龙：开始执行 RSS 任务 {task.get('name') or task.get('id')}，来源={source}"
            )
            RssExecutionService(
                store=store,
                on_source_ready=self._recognize_rss_qb_item,
                logger=logger,
            ).run(
                background_task_id,
                task,
                stop_event=self._rss_stop_event,
            )
        except Exception as error:
            logger.error(f"RSS一条龙：RSS 执行失败：{error}", exc_info=True)
            store.finish_background_task(
                background_task_id,
                "failed",
                error_message=str(error),
            )
        finally:
            with self._rss_queue_lock:
                self._rss_active_run_ids.pop(background_task_id, None)
                self._rss_active_downloaders.pop(background_task_id, None)
                self._dispatch_rss_queue_locked()

    def _recognize_rss_qb_item(self, downloader_id: str, info_hash: str) -> None:
        self._qb_sync_service().refresh_item(
            downloader_id,
            info_hash,
            allow_completion_transition=False,
        )

    def _start_qb_refresh(
        self,
        *,
        force_recognition: bool,
        source: str,
    ) -> Dict[str, Any]:
        store = self._require_store()
        if not self._qb_refresh_lock.acquire(blocking=False):
            running = store.latest_running_task(QB_TASK_TYPE)
            return {
                "success": False,
                "message": "QB 刷新识别正在运行",
                "task_id": running.get("id") if running else None,
            }
        task_id = uuid.uuid4().hex
        try:
            store.create_background_task(task_id, QB_TASK_TYPE)
            thread = threading.Thread(
                target=self._run_qb_refresh,
                kwargs={
                    "task_id": task_id,
                    "force_recognition": force_recognition,
                    "source": source,
                },
                name=f"rssallinone-qb-{task_id[:8]}",
                daemon=True,
            )
            thread.start()
        except Exception as error:
            store.finish_background_task(
                task_id,
                "failed",
                error_message=f"后台线程启动失败：{error}",
            )
            self._qb_refresh_lock.release()
            raise
        return {
            "success": True,
            "message": "QB 刷新识别已启动",
            "task_id": task_id,
        }

    def _run_qb_refresh(
        self,
        *,
        task_id: str,
        force_recognition: bool,
        source: str,
    ) -> None:
        store = self._store
        if not store:
            self._qb_refresh_lock.release()
            return
        try:
            logger.info(
                f"RSS一条龙：开始 QB 同步与完成转移，来源={source}，"
                f"强制识别={force_recognition}"
            )
            selected_manual_task = source.split(":", 1)[1] if str(source).startswith("manual:") else ""
            if selected_manual_task:
                self._process_manual_local_tasks(selected_manual_task)
            QbSyncService(
                store=store,
                inventory_checker=LocalInventoryChecker([]),
                library_layout=self._library_layout,
                logger=logger,
            ).run(
                task_id,
                force_recognition=force_recognition,
                stop_event=self._stop_event,
            )
        except Exception as error:
            logger.error(f"RSS一条龙：QB 刷新识别失败：{error}", exc_info=True)
            store.finish_background_task(
                task_id,
                "failed",
                error_message=str(error),
            )
        finally:
            self._qb_refresh_lock.release()

    def _process_manual_local_tasks(
        self,
        selected_task_id: str = "",
        *,
        stop_event: Optional[threading.Event] = None,
        max_items: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Initialize enabled manual tasks' local directories exactly once."""
        store = self._store
        if not store:
            return {"processed": 0, "skipped": 0, "failed": 0}
        tasks = store.list_all_rss_tasks()
        summary = {
            "processed": 0,
            "skipped": 0,
            "failed": 0,
            "handled": 0,
        }
        changed = False
        for task in tasks:
            if stop_event and stop_event.is_set():
                summary["cancelled"] = True
                break
            config = task.get("config") if isinstance(task.get("config"), dict) else {}
            if str(config.get("task_type") or "rss").strip().casefold() != "manual":
                continue
            if selected_task_id and str(task.get("id") or "") != selected_task_id:
                continue
            if not bool(task.get("enabled")) or not self._as_bool(config.get("process_local_files")):
                continue
            local_path = str(config.get("local_path") or "").strip()
            if not local_path:
                logger.warning("RSS一条龙：手动任务 %s 未配置本地目录", task.get("name") or task.get("id"))
                summary["failed"] += 1
                continue
            try:
                resolved = Path(local_path).expanduser().resolve(strict=True)
                if not resolved.is_dir():
                    raise ValueError("本地目录不是文件夹")
            except Exception as error:
                logger.error("RSS一条龙：手动任务 %s 本地目录不可用：%s", task.get("name") or task.get("id"), error)
                summary["failed"] += 1
                continue
            fingerprint = hashlib.sha256(str(resolved).casefold().encode("utf-8")).hexdigest()
            if (
                self._as_bool(config.get("local_initialized"))
                and str(config.get("local_path_fingerprint") or "") == fingerprint
                and not self._as_bool(config.get("force_reprocess_local"))
            ):
                summary["skipped"] += 1
                continue
            summary["processed"] += 1
            logger.info("RSS一条龙：手动任务本地目录首次处理开始，任务=%s，目录=%s", task.get("name") or task.get("id"), resolved)
            try:
                result = self._file_manager_service().recognize_current_directory(
                    str(resolved),
                    stop_event=stop_event,
                    max_items=max_items,
                    task_id=str(task.get("id") or ""),
                    task_name=str(task.get("name") or "手动添加"),
                    site_id=str(config.get("site_id") or ""),
                    recognize_cn=True,
                    recognize_fx=True,
                    add_chinese_title=self._as_bool(
                        config.get("add_chinese_title", False)
                    ),
                    cn_keywords=str(config.get("cn_keywords") or "国语,国配"),
                    query_interval=config.get("query_interval") or 60,
                    rename_rules=str(config.get("rename_rules") or ""),
                )
                if result.get("cancelled"):
                    summary["cancelled"] = True
                    break
                summary["handled"] += int(result.get("handled") or 0)
                summary["failed"] += int(result.get("failed") or 0)
                summary["result"] = result
                if result.get("exhausted") and not result.get("failed"):
                    config["local_initialized"] = True
                    config["local_initialized_at"] = utc_now()
                    config["local_path_fingerprint"] = fingerprint
                    config["force_reprocess_local"] = False
                    task["config"] = config
                    changed = True
                logger.info(
                    "RSS一条龙：手动任务本地目录首次处理完成，任务=%s，新增=%s，重复=%s，失败=%s",
                    task.get("name") or task.get("id"),
                    result.get("succeeded", 0), result.get("duplicate", 0), result.get("failed", 0),
                )
            except Exception as error:
                logger.error("RSS一条龙：手动任务本地目录处理失败，任务=%s：%s", task.get("name") or task.get("id"), error, exc_info=True)
                summary["failed"] += 1
                summary["handled"] += 1
        if changed:
            try:
                store.replace_rss_tasks(tasks)
            except Exception as error:
                logger.error("RSS一条龙：保存手动任务本地初始化状态失败：%s", error, exc_info=True)
        return summary

    @staticmethod
    def _as_bool(value: Any) -> bool:
        if isinstance(value, str):
            return value.strip().casefold() in {"1", "true", "yes", "on", "是"}
        return bool(value)

    def _capabilities(self) -> Dict[str, Any]:
        capabilities = runtime_capabilities(PLUGIN_DIR)
        capabilities["rss_reader"] = {
            "ready": True,
            "phase": "enqueue",
            "formats": ["rss", "atom"],
            "qb_write": True,
        }
        capabilities["local_inventory"] = self._library_layout.capability()
        cd2_configured = bool(
            self._cd2_grpc_addr
            and self._cd2_token
            and self._cd2_staging_roots()
            and self._cd2_dest_root
        )
        capabilities["clouddrive"].update({
            "ready": bool(capabilities["clouddrive"].get("grpc") and cd2_configured),
            "configured": cd2_configured,
            "phase": "upload_monitoring" if cd2_configured else "connection_pending",
        })
        capabilities["catchup"] = {
            "ready": bool(
                self._catchup_base_url and self._catchup_page_id and self._catchup_token
            ),
            "phase": "batch_switch_guard",
        }
        capabilities["scanner"] = {
            "ready": bool(
                self._emby_scan_base_url
                and self._emby_scan_api_key
                and self._scan_callback_server_name
                and self._scan_callback_secret
            ),
            "phase": "refresh_callback_restore",
        }
        capabilities["hardlink_import"] = {
            "ready": True,
            "phase": "manual_and_cd2_monitored_queue",
            "mode": "local_os_link",
            "inventory_existing_files": "skip",
            "clouddrive_api": cd2_configured,
        }
        try:
            downloaders = MoviePilotQbGateway.list_downloaders()
            scope = self._qb_scope()
            managed = [
                item for item in downloaders
                if scope.categories_for(item.name)
            ]
            capabilities["qbittorrent"] = {
                "ready": scope.ready and any(item.ready for item in managed),
                "scope": "vt_rss_task_downloader_category",
                "configured": len(downloaders),
                "managed": len(managed),
                "available": sum(1 for item in managed if item.ready),
                "managed_scope": scope.to_dict(),
                "phase": "completion_lifecycle",
            }
        except Exception as error:
            capabilities["qbittorrent"] = {
                "ready": False,
                "scope": "moviepilot_configured_qbittorrent_only",
                "configured": 0,
                "available": 0,
                "phase": "runtime_error",
                "message": str(error),
            }
        return capabilities

    def _qb_scope(self) -> RssTaskQbScope:
        tasks = self._store.list_all_rss_tasks() if self._store else []
        return RssTaskQbScope.from_tasks(tasks)

    def _file_manager_service(self) -> LocalFileManagerService:
        return LocalFileManagerService(
            store=self._require_store(),
            inventory_checker=LocalInventoryChecker([]),
            library_layout=self._library_layout,
            logger=logger,
        )

    def _pending_coordinator(self) -> PendingImportCoordinator:
        config = PendingImportConfig(
            cd2_dest_root=self._cd2_dest_root,
            plugin_staging_roots=self._cd2_staging_roots(),
            plugin_staging_root=self._cd2_plugin_staging_root,
            discovery_timeout=self._bounded_int(
                self._runtime_config.get("cd2_discovery_timeout"), 180, 30, 1800
            ),
            card_timeout=self._bounded_int(
                self._runtime_config.get("cd2_card_timeout"), 7200, 300, 43200
            ),
            poll_interval=self._bounded_int(
                self._runtime_config.get("cd2_poll_interval"), 10, 2, 60
            ),
            transfer_grace=self._bounded_int(
                self._runtime_config.get("cd2_transfer_grace"), 20, 5, 120
            ),
            risk_cooldown=self._bounded_int(
                self._runtime_config.get("cd2_risk_cooldown"), 1800, 60, 86400
            ),
            risk_retry_limit=self._bounded_int(
                self._runtime_config.get("cd2_risk_retry_limit"), 3, 1, 10
            ),
            scan_callback_timeout=self._bounded_int(
                self._runtime_config.get("scan_callback_timeout"), 7200, 300, 43200
            ),
            callback_server_name=self._scan_callback_server_name,
            callback_server_id=self._scan_callback_server_id,
            callback_task_id=self._scan_callback_task_id,
            callback_task_name=self._scan_callback_task_name,
        )
        catchup = CatchupSwitchClient(
            self._catchup_base_url, self._catchup_page_id, self._catchup_token
        )
        scan_switch = ScanSystemClient(
            self._scan_base_url,
            self._scan_username,
            self._scan_password,
            self._scan_setting_name,
            self._scan_target_name,
        )
        scanner = EmbyScanClient(
            self._emby_scan_base_url,
            self._emby_scan_api_key,
            self._scan_callback_server_name,
            self._scan_callback_server_id,
        )
        return PendingImportCoordinator(
            store=self._require_store(),
            config=config,
            cd2=CloudDriveClient(self._cd2_grpc_addr, self._cd2_token),
            controls=ExternalControlBundle(catchup, scan_switch),
            scanner=scanner,
            stop_event=self._stop_event,
            logger=logger,
            notify=self._notify_pending_import,
            remote_upload=self._media_upload_service(),
            library_layout=self._library_layout,
        )

    def _media_upload_service(self):
        from .media_upload import MediaUploadService, UploadPacing
        if getattr(self, "_media_upload_pacing", None) is None:
            self._media_upload_pacing = UploadPacing()
        return MediaUploadService(
            self._require_store(),
            CloudDriveClient(self._cd2_grpc_addr, self._cd2_token),
            self._cd2_staging_roots(),
            self._cd2_dest_root,
            self._stop_event,
            logger,
            timeout=self._bounded_int(
                self._runtime_config.get("cd2_card_timeout"), 1800, 60, 7200
            ),
            pacing=self._media_upload_pacing,
        )

    def _cd2_staging_roots(self) -> List[str]:
        roots = []
        for route in self._library_layout.routes:
            if not route.enabled:
                continue
            roots.extend(
                str(value or "").strip()
                for value in route.link_roots.values()
                if str(value or "").strip()
            )
        return list(dict.fromkeys(roots))

    def _start_pending_import(self, trigger_source: str) -> Dict[str, Any]:
        if not self._enabled:
            return {"success": False, "message": "插件尚未启用"}
        if not self._pending_import_lock.acquire(blocking=False):
            return {
                "success": True,
                "message": "待入库队列已经在运行",
                **self._pending_coordinator().status(),
            }
        status = self._pending_coordinator().status()
        if not status.get("batch") and not status.get("pending") and not status.get("importing"):
            self._pending_import_lock.release()
            return {"success": True, "message": "当前没有待入库项目", **status}
        if not status.get("batch"):
            try:
                if trigger_source != "manual" and not self._scan_callback_secret:
                    raise RuntimeError("未配置 Emby 扫库回调密钥")
                self._pending_coordinator().preflight(
                    manage_external_switches=(
                        str(trigger_source or "").strip().casefold() != "manual"
                    )
                )
            except Exception as error:
                self._pending_import_lock.release()
                return {"success": False, "message": str(error), **status}
        worker = threading.Thread(
            target=self._run_pending_import,
            kwargs={"trigger_source": trigger_source},
            name="RssAllInOnePendingImport",
            daemon=True,
        )
        worker.start()
        return {
            "success": True,
            "message": "待入库队列已启动",
            **status,
        }

    def _start_direct_import(
        self, media_ids: List[str], *, allow_full_upload: bool = False,
    ) -> Dict[str, Any]:
        if not self._enabled:
            return {"success": False, "message": "插件尚未启用"}
        if not self._pending_import_lock.acquire(blocking=False):
            return {"success": False, "message": "已有入库队列正在执行，请等待完成"}
        try:
            batch = self._pending_coordinator().queue_direct(
                media_ids, allow_full_upload=allow_full_upload,
            )
            worker = threading.Thread(
                target=self._run_pending_import,
                kwargs={"trigger_source": "direct"},
                name="RssAllInOneDirectImport", daemon=True,
            )
            worker.start()
        except Exception:
            self._pending_import_lock.release()
            raise
        return {
            "success": True, "accepted": True, "batch_id": batch["id"],
            "message": (
                f"已提交 {len(batch['details']['selected_media_ids'])} 项，后台串行创建硬链接并上传 CD2"
                + ("；优先秒传，无法秒传时继续真实上传" if allow_full_upload else "")
            ),
        }

    def _run_pending_import(self, *, trigger_source: str) -> None:
        try:
            self._pending_coordinator().run(trigger_source)
        except Exception as error:
            logger.error(f"RSS一条龙：待入库队列执行失败：{error}", exc_info=True)
            self._notify_pending_import("RSS一条龙待入库失败", str(error))
        finally:
            self._pending_import_lock.release()

    def _notify_pending_import(self, title: str, text: str) -> None:
        try:
            sender = getattr(self, "post_message", None)
            if callable(sender):
                sender(title=title, text=text)
                return
        except Exception:
            logger.warning("RSS一条龙：发送待入库通知失败", exc_info=True)
        logger.warning(f"{title}：{text}")

    @staticmethod
    def _coerce_emby_callback_payload(payload: Any) -> Dict[str, Any]:
        if isinstance(payload, dict):
            event_keys = {"Event", "event", "NotificationType", "event_type"}
            if any(key in payload for key in event_keys):
                return payload
            wrapper_keys = (
                "data",
                "Data",
                "payload",
                "Payload",
                "body",
                "Body",
                "json",
                "Json",
            )
            for key in wrapper_keys:
                if key not in payload:
                    continue
                parsed = RssAllInOne._coerce_emby_callback_payload(payload.get(key))
                if parsed:
                    outer = {
                        name: value for name, value in payload.items() if name != key
                    }
                    return {**parsed, **outer}
            return payload
        if isinstance(payload, list):
            for item in payload:
                parsed = RssAllInOne._coerce_emby_callback_payload(item)
                if parsed:
                    return parsed
            return {}
        if isinstance(payload, bytes):
            payload = payload.decode("utf-8", errors="replace")
        if not isinstance(payload, str):
            return {}

        text = payload.lstrip("\ufeff").strip()
        if not text:
            return {}

        multipart = RssAllInOne._coerce_emby_multipart_payload(text)
        if multipart:
            return multipart
        try:
            decoded = json.loads(text)
        except (TypeError, ValueError):
            decoded = None
        if decoded is not None and decoded != payload:
            parsed = RssAllInOne._coerce_emby_callback_payload(decoded)
            if parsed:
                return parsed

        form = parse_qs(text, keep_blank_values=True)
        if form:
            parsed_form = {
                key: values[-1] if values else "" for key, values in form.items()
            }
            nested = RssAllInOne._coerce_emby_callback_payload(parsed_form)
            if nested:
                return nested
            return parsed_form
        return {"raw": text}

    @staticmethod
    def _coerce_emby_multipart_payload(payload: str) -> Dict[str, Any]:
        """Extract Emby's JSON `data` field from a raw multipart body."""

        first_line = str(payload or "").splitlines()[0].strip()
        if not first_line.startswith("--") or first_line.endswith("--"):
            return {}
        boundary = first_line[2:].strip()
        if not boundary or any(char in boundary for char in "\r\n\x00"):
            return {}
        try:
            wire = (
                f'Content-Type: multipart/form-data; boundary="{boundary}"\r\n'
                "MIME-Version: 1.0\r\n\r\n"
                f"{payload}"
            ).encode("utf-8")
            message = BytesParser(policy=policy.default).parsebytes(wire)
        except (TypeError, ValueError):
            return {}
        if not message.is_multipart():
            return {}

        fallback: Dict[str, Any] = {}
        for part in message.iter_parts():
            field_name = str(
                part.get_param("name", header="content-disposition") or ""
            ).strip()
            raw_value = part.get_payload(decode=True)
            if raw_value is None:
                continue
            charset = part.get_content_charset() or "utf-8"
            try:
                value = raw_value.decode(charset, errors="replace")
            except LookupError:
                value = raw_value.decode("utf-8", errors="replace")
            parsed = RssAllInOne._coerce_emby_callback_payload(value)
            if field_name.casefold() in {"data", "payload", "body", "json"}:
                if parsed:
                    return parsed
            elif field_name:
                fallback[field_name] = parsed if parsed else value.strip()
        return RssAllInOne._coerce_emby_callback_payload(fallback) if fallback else {}

    def _redact_emby_callback_payload(self, payload: Any) -> Any:
        sensitive_keys = {"secret", "apikey", "api_key", "token", "authorization"}
        if isinstance(payload, dict):
            return {
                str(key): (
                    "<redacted>"
                    if str(key).strip().casefold() in sensitive_keys
                    else self._redact_emby_callback_payload(value)
                )
                for key, value in payload.items()
            }
        if isinstance(payload, list):
            return [self._redact_emby_callback_payload(value) for value in payload]
        if isinstance(payload, bytes):
            payload = payload.decode("utf-8", errors="replace")
        if isinstance(payload, str) and self._scan_callback_secret:
            return payload.replace(self._scan_callback_secret, "<redacted>")
        return payload

    def _finish_emby_callback_probe(
        self,
        result: Dict[str, Any],
        *,
        persist: bool = True,
    ) -> Dict[str, Any]:
        response = deepcopy(result)
        accepted = bool(response.get("accepted") or response.get("success"))
        self._last_emby_callback_probe["result"] = deepcopy(response)
        record = {
            **deepcopy(self._last_emby_callback_probe),
            "accepted": accepted,
            "message": str(response.get("message") or ""),
        }
        if persist:
            try:
                callback_id = self._require_store().record_emby_callback_event(
                    record,
                    keep=50,
                )
                self._last_emby_callback_probe["id"] = callback_id
            except Exception as error:
                logger.warning(f"RSS一条龙：保存 Emby 回调诊断失败：{error}")
        return response

    @staticmethod
    def _normalize_emby_callback(payload: Dict[str, Any]) -> Dict[str, Any]:
        nested = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        source = {**nested, **payload}
        task = source.get("Task") or source.get("task") or source.get("Item") or {}
        server = source.get("Server") or source.get("server") or {}
        task = task if isinstance(task, dict) else {}
        server = server if isinstance(server, dict) else {}
        return {
            "event_name": str(
                source.get("Event")
                or source.get("event")
                or source.get("NotificationType")
                or source.get("event_type")
                or source.get("type")
                or ""
            ),
            "event_time": str(
                source.get("Timestamp")
                or source.get("timestamp")
                or source.get("Date")
                or source.get("date")
                or source.get("event_time")
                or utc_now()
            ),
            "server_id": str(
                source.get("server_id")
                or server.get("Id")
                or server.get("id")
                or ""
            ),
            "server_name": str(
                source.get("server_name")
                or server.get("Name")
                or server.get("name")
                or ""
            ),
            "title": str(source.get("Title") or source.get("title") or ""),
            "description": str(
                source.get("Description") or source.get("description") or ""
            ),
            "task_id": str(
                source.get("task_id") or task.get("Id") or task.get("id") or ""
            ),
            "task_name": str(
                source.get("task_name")
                or task.get("Name")
                or task.get("name")
                or ""
            ),
        }

    @staticmethod
    def _bounded_int(value: Any, fallback: int, minimum: int, maximum: int) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            parsed = fallback
        return max(minimum, min(maximum, parsed))

    def _run_file_batch_recognition(self, *, task_id: str, source_path: str) -> None:
        store = self._store
        if not store:
            self._file_scan_lock.release()
            return
        try:
            def update_progress(
                current_item: str,
                processed: int,
                succeeded: int,
                failed: int,
                total: int,
            ) -> None:
                store.update_background_task(
                    task_id,
                    current_item=current_item,
                    processed=processed,
                    succeeded=succeeded,
                    failed=failed,
                    total=total,
                )

            result = self._file_manager_service().recognize_current_directory(
                source_path,
                progress=update_progress,
            )
            store.finish_background_task(
                task_id,
                "succeeded" if not result.get("failed") else "partial",
                result=result,
            )
        except Exception as error:
            logger.error(f"RSS一条龙：当前目录批量识别失败：{error}", exc_info=True)
            store.finish_background_task(task_id, "failed", error_message=str(error))
        finally:
            self._file_scan_lock.release()

    def _database_path(self) -> Path:
        getter = getattr(self, "get_data_path", None)
        if callable(getter):
            data_path = Path(getter())
        else:
            data_path = PLUGIN_DIR / ".runtime"
        return data_path / self._database_filename

    def _require_store(self) -> SQLiteStore:
        if self._store is None:
            raise RuntimeError(self._startup_error or "SQLite 尚未初始化")
        return self._store

    @staticmethod
    def _safe_database_filename(value: object) -> str:
        filename = Path(str(value or "rssallinone.db")).name
        return filename if filename.endswith(".db") else f"{filename}.db"

    @staticmethod
    def _api(
        path: str,
        endpoint: Any,
        method: str,
        summary: str,
        *,
        auth: str = "bear",
    ) -> Dict[str, Any]:
        return {
            "path": path,
            "endpoint": endpoint,
            "methods": [method],
            "auth": auth,
            "summary": summary,
        }

    @staticmethod
    def _default_config() -> Dict[str, Any]:
        layout = default_layout_config()
        return {
            "enabled": False,
            "rss_enabled": True,
            "database_filename": "rssallinone.db",
            "media_analysis_enabled": False,
            "intro_detection_enabled": True,
            "mediainfo_path_mappings": [],
            "mediainfo_ffmpeg": "",
            "mediainfo_ffprobe": "",
            **layout,
            "cd2_grpc_addr": "",
            "cd2_token": "",
            "cd2_dest_root": "",
            "pending_import_cron": "0 1 * * *",
            "cd2_discovery_timeout": 180,
            "cd2_card_timeout": 7200,
            "cd2_poll_interval": 10,
            "cd2_transfer_grace": 20,
            "cd2_risk_cooldown": 1800,
            "cd2_risk_retry_limit": 3,
            "catchup_base_url": "",
            "catchup_page_id": "",
            "catchup_token": "",
            "scan_base_url": "",
            "scan_username": "",
            "scan_password": "",
            "scan_setting_name": "",
            "scan_target_name": "",
            "emby_scan_base_url": "",
            "emby_scan_api_key": "",
            "scan_callback_secret": "",
            "scan_callback_server_name": "",
            "scan_callback_server_id": "",
            "scan_callback_task_id": "",
            "scan_callback_task_name": "",
            "scan_callback_timeout": 7200,
        }
