"""Framework checks for the RSS All-in-One MoviePilot plugin."""

import ast
import hashlib
import importlib.util
import json
import sqlite3
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import ANY, patch


ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ID = "RssAllInOne"
PLUGIN_DIR = ROOT / "plugins.v2" / PLUGIN_ID.lower()


def load_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, PLUGIN_DIR / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


domain = load_module("rssallinone_domain", "domain.py")
database = load_module("rssallinone_database", "database.py")


class DomainContractTest(unittest.TestCase):
    def test_specials_use_season_zero(self) -> None:
        self.assertEqual(domain.validate_season(0), 0)
        self.assertEqual(domain.validate_season("0"), 0)
        self.assertIsNone(domain.validate_season(None))
        with self.assertRaises(ValueError):
            domain.validate_season(-1)

    def test_media_transition_matrix_is_explicit(self) -> None:
        self.assertTrue(domain.can_transition("identified", "pending"))
        self.assertTrue(domain.can_transition("importing", "rolled_back"))
        self.assertFalse(domain.can_transition("imported", "discovered"))
        self.assertFalse(domain.can_transition("unknown", "pending"))


class SQLiteFrameworkTest(unittest.TestCase):
    @staticmethod
    def _media_record(media_id: str) -> dict:
        return {
            "id": media_id,
            "state": "identified",
            "media_type": "电影",
            "title": media_id,
            "source_name": media_id,
            "source_path": f"/downloads/{media_id}.mkv",
            "downloader_id": "qb-main",
            "info_hash": media_id,
            "tmdb_id": None,
            "season": None,
            "category": "",
            "target_name": "",
            "details": {},
        }

    def test_concurrent_store_instances_serialize_writes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rssallinone.db"
            bootstrap = database.SQLiteStore(path)
            bootstrap.initialize()
            errors = []

            def writer(prefix: str) -> None:
                try:
                    store = database.SQLiteStore(path)
                    for index in range(12):
                        store.upsert_media_item(
                            self._media_record(f"{prefix}-{index}")
                        )
                except Exception as error:  # pragma: no cover - assertion below
                    errors.append(error)

            threads = [
                threading.Thread(target=writer, args=(f"worker-{index}",))
                for index in range(4)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

            self.assertEqual(errors, [])
            self.assertEqual(bootstrap.counts()["media"], 48)

    def test_write_retries_after_external_sqlite_lock(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rssallinone.db"
            bootstrap = database.SQLiteStore(path)
            bootstrap.initialize()
            store = database.SQLiteStore(path)
            store._busy_timeout_ms = 30
            store._write_retry_delays = (0.02, 0.04, 0.08)
            blocker = sqlite3.connect(path, timeout=0.03)
            blocker.execute("BEGIN IMMEDIATE")
            completed = threading.Event()
            errors = []

            def writer() -> None:
                try:
                    store.upsert_media_item(self._media_record("retry-me"))
                except Exception as error:  # pragma: no cover - assertion below
                    errors.append(error)
                finally:
                    completed.set()

            thread = threading.Thread(target=writer)
            thread.start()
            time.sleep(0.08)
            blocker.commit()
            blocker.close()
            self.assertTrue(completed.wait(2))
            thread.join()

            self.assertEqual(errors, [])
            self.assertIsNotNone(bootstrap.get_media_item("retry-me"))

    def test_schema_initializes_and_lists_empty_collections(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()

            health = store.health()
            self.assertTrue(health["ready"])
            self.assertEqual(health["schema_version"], database.SCHEMA_VERSION)
            self.assertEqual(store.counts()["media"], 0)
            self.assertEqual(store.list_media()["items"], [])
            self.assertEqual(store.list_torrents()["items"], [])
            self.assertEqual(store.list_rss_history()["items"], [])
            self.assertEqual(store.counts()["file_mappings"], 0)

    def test_reads_retry_external_lock_and_keep_business_records_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "state.db")
            store.initialize()
            store.upsert_media_item(self._media_record("existing"))
            store._busy_timeout_ms = 20
            store._write_retry_delays = (0.02, 0.04, 0.08)
            blocker = sqlite3.connect(store.path)
            blocker.execute("PRAGMA journal_mode=DELETE")
            blocker.execute("BEGIN EXCLUSIVE")
            results, errors = [], []
            def read():
                try:
                    results.append(store.get_media_item("existing"))
                except Exception as error:
                    errors.append(error)
            thread = threading.Thread(target=read)
            thread.start()
            time.sleep(0.08)
            blocker.rollback()
            blocker.close()
            thread.join(timeout=2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(results[0]["id"], "existing")
            self.assertEqual(store.counts()["media"], 1)

    def test_connection_never_replays_reads_inside_transactions_or_write_statements(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "state.db")
            store.initialize()
            with store.connection() as connection:
                retry = unittest.mock.Mock(side_effect=AssertionError("must not replay"))
                connection.retry_read = retry
                connection.execute("BEGIN IMMEDIATE")
                connection.execute("SELECT id FROM media_items").fetchall()
                connection.execute("CREATE TABLE retry_probe (id INTEGER)")
                connection.execute("INSERT INTO retry_probe VALUES (1)")
                retry.assert_not_called()

    def test_file_mappings_replace_source_and_target_pairs_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            records = store.replace_file_mappings("qb-main", "ABC123", [{
                "file_index": 7,
                "media_id": "qb:qb-main:abc123",
                "source_relative_path": "Show/Show.S01E01.mkv",
                "current_source_path": "/downloads/Show/Show.S01E01.mkv",
                "new_rel": "剧名/Season 01/剧名 S01E01.mkv",
                "local_hardlink_path": "/staging/剧名/Season 01/剧名 S01E01.mkv",
                "inventory_path": "/library/剧名/Season 01/剧名 S01E01.strm",
                "inventory_exists": False,
                "file_size": 1024,
            }])

            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["info_hash"], "abc123")
            self.assertEqual(records[0]["file_index"], 7)
            self.assertEqual(records[0]["state"], "planned")

    def test_schema_accepts_specials_season_zero(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            now = database.utc_now()
            with store.connection() as connection:
                connection.execute(
                    """INSERT INTO media_items(
                        id, state, media_type, title, tmdb_id, season, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    ("special", "identified", "tv", "特别篇", 1, 0, now, now),
                )
            item = store.list_media()["items"][0]
            self.assertEqual(item["season"], 0)

    def test_archived_rss_history_is_hidden_but_still_deduplicates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            store.upsert_rss_history({
                "task_id": "task-a",
                "source_key": "source-a",
                "content_key": "qb-main:abc123",
                "title": "Movie",
                "status": "processed",
                "detail_url_masked": "https://example.invalid/details/1",
                "payload": {"downloader": "qb-main", "info_hash": "abc123"},
            })

            archived = store.archive_rss_history_for_torrent("qb-main", "abc123")

            self.assertEqual(archived, 1)
            self.assertEqual(store.list_rss_history()["total"], 0)
            self.assertEqual(store.counts()["rss_history"], 0)
            self.assertEqual(
                store.find_rss_source_keys("task-a", ["source-a"]),
                {"source-a"},
            )
            self.assertEqual(
                store.find_rss_content_keys(["qb-main:abc123"]),
                {"qb-main:abc123"},
            )

    def test_clear_background_tasks_preserves_running_work(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            store.create_background_task("running", "rss_run")
            store.create_background_task("done", "rss_run")
            store.create_background_task("failed", "qb_refresh")
            store.finish_background_task("done", "succeeded")
            store.finish_background_task("failed", "failed", error_message="boom")

            result = store.clear_background_tasks()

            self.assertEqual(result, {"deleted": 2, "running": 1})
            self.assertEqual(store.list_background_tasks()["total"], 1)
            self.assertEqual(store.get_background_task("running")["state"], "running")

    def test_background_task_keeps_task_name_outside_result_payload(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            store.create_background_task(
                "rss-run",
                "rss_run",
                task_name="SKY纯净版",
                result={"rss_task_id": "sky", "task_name": "SKY纯净版"},
            )
            store.update_background_task("rss-run", result={"total": 3, "queued": 2})
            row = store.get_background_task("rss-run")
            self.assertEqual(row["task_name"], "SKY纯净版")
            self.assertEqual(row["result"], {"total": 3, "queued": 2})

    def test_emby_callback_diagnostics_are_persisted_and_capped(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()

            for index in range(55):
                store.record_emby_callback_event(
                    {
                        "payload_type": "dict",
                        "payload": {"Event": f"event-{index}"},
                        "coerced": {"Event": f"event-{index}"},
                        "event": {"event_name": f"event-{index}"},
                        "result": {
                            "accepted": False,
                            "message": f"result-{index}",
                        },
                        "accepted": False,
                        "message": f"result-{index}",
                    },
                    keep=50,
                )

            history = store.list_emby_callback_events()
            self.assertEqual(history["total"], 50)
            self.assertEqual(
                history["items"][0]["event"]["event_name"],
                "event-54",
            )
            self.assertEqual(
                history["items"][-1]["event"]["event_name"],
                "event-5",
            )
            self.assertEqual(store.counts()["emby_callbacks"], 50)

    def test_rss_queue_state_is_persisted_and_resumed_after_restart(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            store.create_background_task(
                "queued-rss",
                "rss_run",
                state="queued",
                result={"rss_task_id": "task-a", "source": "scheduler"},
            )
            store.create_background_task("running-rss", "rss_run")
            store.create_background_task(
                "queued-other",
                "file_batch",
                state="queued",
            )

            recovered = store.recover_incomplete_tasks(
                preserve_queued_types={"rss_run"}
            )

            self.assertEqual(recovered, 2)
            self.assertEqual(
                store.get_background_task("queued-rss")["state"],
                "queued",
            )
            self.assertEqual(
                store.get_background_task("running-rss")["state"],
                "failed",
            )
            self.assertEqual(
                store.get_background_task("queued-other")["state"],
                "failed",
            )
            queued = store.list_background_tasks_by_state(
                "rss_run", {"queued"}
            )
            self.assertEqual([item["id"] for item in queued], ["queued-rss"])
            self.assertTrue(store.start_background_task("queued-rss"))
            self.assertEqual(
                store.get_background_task("queued-rss")["state"],
                "running",
            )

    def test_completed_qb_delete_jobs_are_cleaned_on_startup(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            store.upsert_rss_history({
                "task_id": "task-a",
                "source_key": "source-a",
                "content_key": "qb-main:abc123",
                "title": "Movie",
                "status": "processed",
                "payload": {"downloader": "qb-main", "info_hash": "abc123"},
            })
            store.schedule_qb_delete(
                task_id="task-a",
                task_name="Movie RSS",
                downloader_id="qb-main",
                info_hash="abc123",
                source_path="/downloads/Movie.mkv",
                delete_files=False,
                due_at="2026-08-05T00:00:00+00:00",
            )
            job = store.list_qb_delete_jobs()[0]
            store.finish_qb_delete_job(job["id"], success=True)

            cleaned = store.cleanup_completed_qb_delete_jobs()

            self.assertEqual(cleaned, 1)
            self.assertEqual(store.list_qb_delete_jobs(), [])
            self.assertEqual(store.list_rss_history()["total"], 0)
            self.assertEqual(
                store.find_rss_source_keys("task-a", ["source-a"]),
                {"source-a"},
            )

    def test_media_can_be_filtered_by_multiple_rss_tasks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            for task_id in ("task-a", "task-b", "task-c"):
                store.upsert_media_item({
                    "id": f"media-{task_id}",
                    "state": "identified",
                    "title": task_id,
                    "details": {"import_control": {"task_id": task_id}},
                })

            result = store.list_media(rss_task_ids=["task-a", "task-c"])

            self.assertEqual(result["total"], 2)
            self.assertEqual(
                {item["title"] for item in result["items"]},
                {"task-a", "task-c"},
            )

    def test_media_state_counts_respect_non_state_filters(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            records = (
                ("movie-a", "identified", "movie", "task-a"),
                ("movie-b", "existing", "movie", "task-a"),
                ("movie-c", "identified", "movie", "task-b"),
                ("tv-a", "pending", "tv", "task-a"),
            )
            for media_id, state, media_type, task_id in records:
                store.upsert_media_item({
                    "id": media_id,
                    "state": state,
                    "media_type": media_type,
                    "title": media_id,
                    "details": {"import_control": {"task_id": task_id}},
                })

            result = store.list_media(
                state="identified",
                media_type="movie",
                rss_task_ids=["task-a"],
            )

            self.assertEqual(result["total"], 1)
            self.assertEqual(
                result["state_counts"],
                {"identified": 1, "existing": 1},
            )

    def test_media_categories_are_read_as_distinct_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            for media_id, category in (
                ("media-a", "外语电影"),
                ("media-b", "外语电影"),
                ("media-c", "日韩剧"),
                ("media-empty", ""),
            ):
                store.upsert_media_item({
                    "id": media_id,
                    "state": "identified",
                    "title": media_id,
                    "category": category,
                })

            self.assertEqual(
                store.list_media_categories(),
                sorted(["日韩剧", "外语电影"]),
            )
            store.upsert_media_item({
                "id": "media-c", "state": "identified",
                "title": "media-c", "category": "国产剧",
            })
            self.assertEqual(
                store.list_media_categories(),
                sorted(["国产剧", "外语电影"]),
            )

    def test_category_query_includes_values_beyond_the_old_media_page_limit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            with store.connection() as connection:
                now = database.utc_now()
                connection.executemany(
                    """INSERT INTO media_items(
                        id, state, title, category, created_at, updated_at
                    ) VALUES (?, 'identified', ?, ?, ?, ?)""",
                    [
                        (str(index), f"{index:03}", "电影", now, now)
                        for index in range(201)
                    ] + [("last", "zzz", "纪录片", now, now)],
                )
            with patch.object(
                store, "_decode_row", side_effect=AssertionError("Decoded full media"),
            ):
                self.assertEqual(store.list_media_categories(), ["电影", "纪录片"])

    def test_torrent_view_counts_respect_downloader_and_keyword(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            records = (
                ("qb-a", "hash-a", "Movie Alpha", "exists"),
                ("qb-a", "hash-b", "Movie Beta", "missing"),
                ("qb-a", "hash-c", "Show Gamma", "missing"),
                ("qb-b", "hash-d", "Movie Delta", "exists"),
            )
            for downloader_id, info_hash, name, inventory_state in records:
                store.upsert_torrent_snapshot({
                    "downloader_id": downloader_id,
                    "info_hash": info_hash,
                    "name": name,
                    "state": "pausedDL",
                    "category": "media",
                    "content_path": f"/downloads/{name}.mkv",
                    "progress": 0,
                    "size": 1024,
                    "source_url_masked": "",
                    "present": 1,
                    "recognition_state": "identified",
                    "inventory_state": inventory_state,
                    "media_title": name,
                    "media_type": "movie",
                    "media_year": "",
                    "poster": "",
                    "recognition_error": "",
                    "last_seen_at": database.utc_now(),
                    "updated_at": database.utc_now(),
                    "details": {},
                })

            result = store.list_torrents(
                downloader_id="qb-a",
                view="pending",
                keyword="Movie",
            )

            self.assertEqual(result["total"], 1)
            self.assertEqual(
                result["view_counts"],
                {"existing": 1, "pending": 1},
            )

    def test_clear_card_data_keeps_rss_configuration_and_resets_completion(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            now = database.utc_now()
            store.replace_rss_tasks([{
                "id": "task-a",
                "name": "彩虹岛",
                "enabled": True,
                "position": 0,
                "config": {"qb_downloader": "qb-main", "qb_category": "chd"},
            }])
            store.upsert_media_item({
                "id": "media-a",
                "state": "identified",
                "title": "Movie",
                "details": {"import_control": {"task_id": "task-a"}},
            })
            with store.connection() as connection:
                connection.execute(
                    """INSERT INTO torrent_snapshots(
                        downloader_id, info_hash, name, state, category,
                        content_path, progress, size, present, details_json,
                        updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        "qb-main", "abc123", "Movie", "downloading", "chd",
                        "/downloads/Movie.mkv", 0.5, 4, 1, "{}", now,
                    ),
                )
            store.upsert_rss_history({
                "task_id": "task-a",
                "source_key": "source-a",
                "content_key": "qb-main:abc123",
                "title": "Movie",
                "status": "processed",
                "payload": {
                    "info_hash": "abc123",
                    "completion_processed": True,
                    "imported_to_library": True,
                    "qb_delete": {"job_id": "qb-main:abc123"},
                },
            })
            store.schedule_qb_delete(
                task_id="task-a",
                task_name="彩虹岛",
                downloader_id="qb-main",
                info_hash="abc123",
                source_path="/SSD/QB目录/REMUX/CHD/Movie.mkv",
                delete_files=True,
                due_at="2026-08-05T00:00:00+00:00",
                details={"deletion_scope": "qb_task_and_save_path"},
            )

            counts = store.clear_card_data()

            self.assertEqual(counts["media"], 1)
            self.assertEqual(counts["torrents"], 1)
            self.assertEqual(store.list_media()["total"], 0)
            self.assertEqual(store.list_torrents()["total"], 0)
            self.assertEqual(store.list_rss_tasks()["total"], 1)
            self.assertEqual(counts["qb_delete_jobs"], 1)
            self.assertEqual(store.list_qb_delete_jobs(), [])
            history = store.latest_rss_history_for_torrent("qb-main", "abc123")
            self.assertEqual(history["status"], "queued")
            self.assertNotIn("completion_processed", history["payload"])
            self.assertNotIn("qb_delete", history["payload"])

    def test_clear_task_records_removes_only_manual_qb_records(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = database.SQLiteStore(Path(directory) / "rssallinone.db")
            store.initialize()
            now = database.utc_now()
            store.replace_rss_tasks([{
                "id": "manual-task",
                "name": "机械UB收藏",
                "enabled": True,
                "position": 0,
                "config": {
                    "task_type": "manual",
                    "qb_downloader": "qb-main",
                    "qb_category": "manual",
                },
            }])
            store.upsert_media_item({
                "id": "qb:qb-main:manualhash",
                "state": "identified",
                "title": "Manual Movie",
                "source_name": "Manual.Movie.2026",
                "source_path": "/downloads/manual.mkv",
                "downloader_id": "qb-main",
                "info_hash": "manualhash",
                "details": {
                    "import_control": {"task_id": "manual-task"},
                    "source_identity": {"kind": "qb_download"},
                },
            })
            store.upsert_media_item({
                "id": "local:manual-folder",
                "state": "identified",
                "title": "Local Movie",
                "source_name": "Local.Movie.2026",
                "source_path": "/MP/机械UB收藏/Local.Movie.2026",
                "details": {
                    "import_control": {"task_id": "manual-task"},
                    "source_identity": {"kind": "local_folder"},
                },
            })
            with store.connection() as connection:
                connection.execute(
                    """INSERT INTO torrent_snapshots(
                        downloader_id, info_hash, name, state, category,
                        content_path, progress, size, present, details_json,
                        updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        "qb-main", "manualhash", "Manual Movie", "pausedUP",
                        "manual", "/downloads/manual.mkv", 1.0, 4, 1,
                        json.dumps({"import_control": {"task_id": "manual-task"}}),
                        now,
                    ),
                )
            store.upsert_rss_history({
                "task_id": "manual-task",
                "source_key": "manual-source",
                "content_key": "qb-main:manualhash",
                "title": "Manual Movie",
                "status": "processed",
                "payload": {
                    "manual_source": True,
                    "info_hash": "manualhash",
                },
            })

            counts = store.clear_task_records("manual-task", "manual")

            self.assertEqual(counts["media"], 1)
            self.assertEqual(counts["torrents"], 1)
            self.assertEqual(counts["history"], 1)
            self.assertIsNone(store.get_media_item("qb:qb-main:manualhash"))
            self.assertIsNotNone(store.get_media_item("local:manual-folder"))
            self.assertEqual(store.list_torrents()["total"], 0)

    def test_v1_torrent_snapshots_migrate_without_losing_rows(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rssallinone.db"
            connection = sqlite3.connect(path)
            try:
                connection.executescript(
                    """
                    CREATE TABLE torrent_snapshots (
                        downloader_id TEXT NOT NULL,
                        info_hash TEXT NOT NULL,
                        name TEXT NOT NULL DEFAULT '',
                        state TEXT NOT NULL DEFAULT '',
                        category TEXT NOT NULL DEFAULT '',
                        content_path TEXT NOT NULL DEFAULT '',
                        progress REAL NOT NULL DEFAULT 0,
                        size INTEGER NOT NULL DEFAULT 0,
                        media_id TEXT,
                        source_url_masked TEXT NOT NULL DEFAULT '',
                        details_json TEXT NOT NULL DEFAULT '{}',
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (downloader_id, info_hash)
                    );
                    INSERT INTO torrent_snapshots(
                        downloader_id, info_hash, name, updated_at
                    ) VALUES ('qb-main', 'abc123', '旧快照', '2026-08-03T00:00:00+00:00');
                    """
                )
                connection.commit()
            finally:
                connection.close()

            store = database.SQLiteStore(path)
            store.initialize()
            migrated = store.get_torrent_snapshot("qb-main", "abc123")
            self.assertEqual(migrated["name"], "旧快照")
            self.assertEqual(migrated["present"], 1)
            self.assertEqual(migrated["inventory_state"], "unknown")
            self.assertEqual(store.health()["schema_version"], database.SCHEMA_VERSION)


class RepositoryContractTest(unittest.TestCase):
    def test_identity_and_market_metadata_match(self) -> None:
        package = json.loads((ROOT / "package.v2.json").read_text(encoding="utf-8"))
        metadata = package[PLUGIN_ID]
        tree = ast.parse((PLUGIN_DIR / "__init__.py").read_text(encoding="utf-8"))
        plugin_class = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == PLUGIN_ID
        )
        attributes = {}
        for item in plugin_class.body:
            if isinstance(item, ast.Assign) and len(item.targets) == 1:
                target = item.targets[0]
                if isinstance(target, ast.Name):
                    try:
                        attributes[target.id] = ast.literal_eval(item.value)
                    except (TypeError, ValueError):
                        pass
        self.assertEqual(PLUGIN_DIR.name, PLUGIN_ID.lower())
        self.assertEqual(attributes["plugin_name"], metadata["name"])
        self.assertEqual(attributes["plugin_version"], metadata["version"])
        self.assertEqual(attributes["plugin_desc"], metadata["description"])
        self.assertEqual(attributes["auth_level"], metadata["level"])

    def test_vue_full_page_contract(self) -> None:
        vite = (PLUGIN_DIR / "vite.config.js").read_text(encoding="utf-8")
        backend = (PLUGIN_DIR / "__init__.py").read_text(encoding="utf-8")
        app_page = (
            PLUGIN_DIR / "src" / "components" / "AppPage.vue"
        ).read_text(encoding="utf-8")
        self.assertIn("'./AppPage'", vite)
        self.assertIn("'./Page'", vite)
        self.assertIn("'./Config'", vite)
        self.assertIn("get_sidebar_nav", backend)
        self.assertIn('return "vue", "dist/assets"', backend)
        self.assertEqual(
            app_page.count(':items-per-page="-1"'),
            app_page.count("hide-default-footer"),
        )
        self.assertIn("let activeLoadId = 0", app_page)
        self.assertIn("if (isStale()) return", app_page)
        self.assertIn("rows.value = []\n  total.value = 0\n  loading.value = true", app_page)
        self.assertIn("{ flush: 'sync' }", app_page)
        self.assertGreaterEqual(app_page.count('class="sticky-control-stack'), 2)
        self.assertIn(".sticky-control-stack {\n  position: sticky;", app_page)
        self.assertEqual(
            app_page.count('class="sticky-control-stack management-toolbar'),
            2,
        )
        self.assertEqual(app_page.count('class="management-filter-row"'), 2)
        self.assertEqual(
            app_page.count('class="selection-bar management-selection-row"'),
            2,
        )
        self.assertLess(
            app_page.index('class="global-runtime-controls"'),
            app_page.index('class="external-switch-controls"'),
        )
        self.assertIn("{{ pendingImportStateText }}", app_page)
        self.assertIn("{{ errorMessage }}", app_page)
        self.assertIn("{{ successMessage }}", app_page)
        library_template = app_page[app_page.index("activeTab === 'library'"):]
        self.assertLess(
            library_template.index('v-model="mediaType"'),
            library_template.index('v-model="mediaState"'),
        )
        self.assertLess(
            library_template.index('v-model="mediaState"'),
            library_template.index('v-model="mediaRssTaskIds"'),
        )

    def test_mobile_management_toolbars_stay_compact(self) -> None:
        app_page = (
            PLUGIN_DIR / "src" / "components" / "AppPage.vue"
        ).read_text(encoding="utf-8")
        for marker in (
            "libraryMobileFiltersOpen",
            "qbMobileFiltersOpen",
            "mobile-filter-detail",
            "filters-expanded",
            ".management-selection-row:not(.has-selection)",
            ".management-selection-row.has-selection",
            "overflow-x: auto;",
            "max-height: none;",
            "qb-task-status-idle",
        ):
            self.assertIn(marker, app_page)
        self.assertGreaterEqual(app_page.count("mobile-filter-toggle"), 4)
        self.assertEqual(app_page.count("'has-selection': selectedKeys.length > 0"), 2)

    def test_chinese_dashboard_task_labels_and_dragon_branding(self) -> None:
        backend = (PLUGIN_DIR / "__init__.py").read_text(encoding="utf-8")
        app_page = (
            PLUGIN_DIR / "src" / "components" / "AppPage.vue"
        ).read_text(encoding="utf-8")
        metadata = json.loads((ROOT / "package.v2.json").read_text(encoding="utf-8"))[
            PLUGIN_ID
        ]
        self.assertTrue((PLUGIN_DIR / "assets" / "dragon.svg").is_file())
        self.assertTrue((PLUGIN_DIR / "assets" / "dragon.png").is_file())
        self.assertIn('"icon": "tabler:dragon"', backend)
        self.assertIn('icon="tabler:dragon"', app_page)
        self.assertTrue(metadata["icon"].endswith("/assets/dragon.png"))
        self.assertLess(
            app_page.index("{ title: '文件管理', value: 'files'"),
            app_page.index("{ title: '入库管理', value: 'library'"),
        )
        for label in (
            "MoviePilot 本机能力",
            "CloudDrive2 上传监控",
            "下载完成回调闭环",
            "RSS 任务执行",
            "QB 刷新识别",
            "文件批量识别",
            "结果 / 错误",
        ):
            self.assertIn(label, app_page)

    def test_clouddrive_contract_is_original_and_generated(self) -> None:
        digest = hashlib.sha256((PLUGIN_DIR / "clouddrive.proto").read_bytes()).hexdigest()
        self.assertEqual(
            digest.upper(),
            "3F1AB3E53EA9A5A73C9E154724C7AD0E6B824454F1B7C27BF6EF0F2FCE41C552",
        )
        generated = PLUGIN_DIR / "generated" / "clouddrive_pb2_grpc.py"
        self.assertTrue(generated.is_file())
        self.assertIn(
            "from . import clouddrive_pb2 as clouddrive__pb2",
            generated.read_text(encoding="utf-8"),
        )

    def test_prompt_no_longer_requires_remote_moviepilot(self) -> None:
        prompt = (
            PLUGIN_DIR / "MoviePilot_ReelHarbor_V1_plugin_prompt.md"
        ).read_text(encoding="utf-8")
        self.assertIn("插件只使用当前所在 MoviePilot 实例", prompt)
        self.assertNotIn("选择从哪个 MoviePilot 实例同步站点", prompt)
        self.assertIn("大于等于 0 的数字", prompt)

    def test_inventory_is_direct_local_filesystem_only(self) -> None:
        backend = (PLUGIN_DIR / "qb_sync.py").read_text(encoding="utf-8")
        prompt = (
            PLUGIN_DIR / "MoviePilot_ReelHarbor_V1_plugin_prompt.md"
        ).read_text(encoding="utf-8")
        self.assertNotIn("get_no_exists_info", backend)
        self.assertNotIn("media_exists", backend)
        self.assertIn("直接读取 `mp_library_path` 下的本地目录和文件", prompt)

    def test_current_layout_defaults_are_documented(self) -> None:
        prompt = (
            PLUGIN_DIR / "MoviePilot_ReelHarbor_V1_plugin_prompt.md"
        ).read_text(encoding="utf-8")
        config = (
            PLUGIN_DIR / "src" / "components" / "Config.vue"
        ).read_text(encoding="utf-8")
        for expected in (
            "/SSD/云盘/strm/影视库",
            "/MP/电影UP",
            "/MP/剧集UP",
            "/SSD/云盘/l",
        ):
            self.assertIn(expected, prompt)
            self.assertIn(expected, config)
        self.assertIn("默认覆盖 MoviePilot 返回的全部分类", prompt)

    def test_qb_management_is_scoped_by_saved_rss_tasks(self) -> None:
        backend = (PLUGIN_DIR / "qb_sync.py").read_text(encoding="utf-8")
        prompt = (
            PLUGIN_DIR / "MoviePilot_ReelHarbor_V1_plugin_prompt.md"
        ).read_text(encoding="utf-8")
        self.assertIn("RssTaskQbScope", backend)
        self.assertIn("VT+ RSS 任务声明的 `(QB下载器, QB分类)`", prompt)
        self.assertIn("禁止回退为全量扫描", prompt)

    def test_vt_rss_task_editor_contract(self) -> None:
        editor = (
            PLUGIN_DIR / "src" / "components" / "RssTaskEditor.vue"
        ).read_text(encoding="utf-8")
        app_page = (
            PLUGIN_DIR / "src" / "components" / "AppPage.vue"
        ).read_text(encoding="utf-8")
        config = (
            PLUGIN_DIR / "src" / "components" / "Config.vue"
        ).read_text(encoding="utf-8")
        self.assertIn("添加任务", editor)
        self.assertIn("QB下载器", editor)
        self.assertIn("QB分类", editor)
        self.assertIn("完成后创建实时硬链接", editor)
        self.assertIn("HR保护", editor)
        self.assertIn("实时硬链接源根目录", editor)
        self.assertIn("mediaRssTaskIds", app_page)
        self.assertIn("label=\"RSS任务\"", app_page)
        self.assertIn("saveRssTasks", app_page)
        self.assertIn('@stop="stopManualTask"', app_page)
        self.assertIn("rss/manual/stop", app_page)
        self.assertIn("立刻停止手动处理", editor)
        self.assertIn("试跑一条", editor)
        self.assertIn("自动处理剩余项目", editor)
        self.assertIn("run_mode", app_page)
        self.assertNotIn("电影目录组分类", config)
        self.assertNotIn("剧集目录组分类", config)
        self.assertNotIn("轮询兜底 CRON", editor)

    def test_library_filters_hide_internal_transition_states(self) -> None:
        app_page = (
            PLUGIN_DIR / "src" / "components" / "AppPage.vue"
        ).read_text(encoding="utf-8")
        self.assertNotIn("{ title: '已发现', value: 'discovered' }", app_page)
        self.assertNotIn("{ title: '入库中', value: 'importing' }", app_page)
        self.assertIn("{ title: '已回退', value: 'rolled_back' }", app_page)
        self.assertIn('<VBtnToggle\n              v-model="mediaState"', app_page)
        self.assertIn(':value="option.value"', app_page)
        self.assertIn("mediaStateCounts[option.value]", app_page)
        self.assertIn("qbViewCounts.existing", app_page)
        self.assertIn("qbViewCounts.pending", app_page)
        self.assertIn('class="state-button-count"', app_page)
        self.assertIn("timeZone: 'Asia/Shanghai'", app_page)
        self.assertIn('formatBeijingTime(item.updated_at)', app_page)
        self.assertEqual(
            app_page.count('{{ formatBeijingTime(item.updated_at) }}'),
            2,
        )

    def test_rollback_card_uses_rollback_marker_before_failure_marker(self) -> None:
        card = (
            PLUGIN_DIR / "src" / "components" / "MediaPosterCard.vue"
        ).read_text(encoding="utf-8")
        self.assertIn("props.item.state === 'rolled_back'", card)
        self.assertIn("!isRolledBack.value", card)
        self.assertIn('class="corner-badge rollback">R</span>', card)

    def test_media_cards_use_stable_information_slots(self) -> None:
        card = (
            PLUGIN_DIR / "src" / "components" / "MediaPosterCard.vue"
        ).read_text(encoding="utf-8")
        app_page = (
            PLUGIN_DIR / "src" / "components" / "AppPage.vue"
        ).read_text(encoding="utf-8")
        for class_name in (
            "title-slot", "tags-slot", "source-slot", "size-slot",
            "target-slot", "inventory-slot",
        ):
            self.assertIn(f'class="{class_name}"', card)
        self.assertIn("height: auto", card)
        self.assertIn("flex: 0 0 auto", card)
        self.assertIn("margin-top: 4px", card)
        self.assertIn('class="destination-block"', card)
        self.assertIn(".destination-block", card)
        self.assertIn('v-if="plannedName" class="destination-block"', card)
        self.assertIn("-webkit-line-clamp: 3", card)
        self.assertIn("width: fit-content", card)
        self.assertIn("customization.length > 12", card)
        self.assertIn(".customization-chip-long", card)
        self.assertIn("-webkit-line-clamp: 2", card)
        self.assertIn("align-items: start", app_page)

    def test_imported_inventory_warning_and_refresh_selection_contract(self) -> None:
        card = (
            PLUGIN_DIR / "src" / "components" / "MediaPosterCard.vue"
        ).read_text(encoding="utf-8")
        app_page = (
            PLUGIN_DIR / "src" / "components" / "AppPage.vue"
        ).read_text(encoding="utf-8")
        self.assertIn("'inventory-incomplete': inventoryIncomplete", card)
        self.assertIn("Boolean(inventory.value.refreshed_at)", card)
        self.assertIn("inventory.value.refresh_mode === 'saved_file_mappings'", card)
        self.assertIn('<div v-if="showInventory" class="inventory-slot">', card)
        self.assertIn("if (!inventoryCompared.value || totalFiles.value <= 0)", card)
        self.assertIn("existsCount.value === totalFiles.value", card)
        self.assertIn("if (inventoryComplete.value) return 'inventory-complete'", card)
        self.assertIn(".inventory-complete", card)
        self.assertIn("background: #16a34a", card)
        self.assertIn("库存不完整", card)
        self.assertIn("background: #dc2626 !important", card)
        refresh_block = app_page.split(
            "async function refreshSelectedInventory()", 1
        )[1].split("async function saveManualIdentify", 1)[0]
        self.assertNotIn("clearSelection()", refresh_block)

    def test_media_pages_default_to_specific_states(self) -> None:
        app_page = (
            PLUGIN_DIR / "src" / "components" / "AppPage.vue"
        ).read_text(encoding="utf-8")
        self.assertIn("'rssallinone.library-state'", app_page)
        self.assertIn("'identified',\n))", app_page)
        self.assertIn("'rssallinone.qb-view'", app_page)
        self.assertIn("'pending',\n))", app_page)
        self.assertIn("watch(mediaState, value => persistStoredView(", app_page)
        self.assertIn("watch(qbView, value => persistStoredView(", app_page)
        self.assertNotIn("{ title: '全部', value: '' },", app_page)
        self.assertNotIn('<VBtn value="">全部</VBtn>', app_page)

    def test_file_manager_page_contract(self) -> None:
        app_page = (
            PLUGIN_DIR / "src" / "components" / "AppPage.vue"
        ).read_text(encoding="utf-8")
        browser = (
            PLUGIN_DIR / "src" / "components" / "FileManagerBrowser.vue"
        ).read_text(encoding="utf-8")
        self.assertIn("{ title: '文件管理', value: 'files'", app_page)
        self.assertIn("files/browse", browser)
        self.assertIn("files/recognize", browser)
        self.assertIn("files/recognize-batch", browser)
        self.assertIn("files/task", browser)
        self.assertIn("批量识别", browser)
        self.assertIn(">\n          识别\n", browser)
        self.assertNotIn("window.confirm", browser)
        self.assertNotIn("修改时间", browser)
        self.assertNotIn("文件大小", browser)

    def test_external_control_config_keeps_emby_and_sa_separate(self) -> None:
        config = (
            PLUGIN_DIR / "src" / "components" / "Config.vue"
        ).read_text(encoding="utf-8")
        app_page = (
            PLUGIN_DIR / "src" / "components" / "AppPage.vue"
        ).read_text(encoding="utf-8")
        self.assertIn("追更控制（Emby）", config)
        self.assertIn("外部扫库控制（SA）", config)
        self.assertIn("catchup_base_url", config)
        self.assertIn("scan_base_url", config)
        self.assertIn("emby_scan_base_url", config)
        self.assertIn("emby_scan_api_key", config)
        self.assertIn("scan_callback_server_name", config)
        self.assertNotIn("external/catchup/control", config)
        self.assertNotIn("external/scan/control", config)
        self.assertIn("external/catchup/control", app_page)
        self.assertIn("external/scan/control", app_page)
        self.assertIn("追更", app_page)
        self.assertIn("扫库", app_page)
        self.assertIn("自动使用的本地硬链接根目录", config)
        self.assertNotIn('v-model="config.cd2_plugin_staging_root"', config)

    def test_qb_delete_button_preserves_downloaded_files(self) -> None:
        backend = (PLUGIN_DIR / "__init__.py").read_text(encoding="utf-8")
        app_page = (
            PLUGIN_DIR / "src" / "components" / "AppPage.vue"
        ).read_text(encoding="utf-8")
        self.assertIn('self._api("/qb/delete"', backend)
        self.assertIn("deleteSelectedQbTasks", app_page)
        self.assertIn("删除任务", app_page)
        self.assertIn("保留已下载文件", app_page)

    def test_qb_refresh_preserves_rollback_marker(self) -> None:
        backend = (PLUGIN_DIR / "qb_sync.py").read_text(encoding="utf-8")
        self.assertIn(
            '"rolled_back": bool(existing_media.get("rolled_back"))',
            backend,
        )

    def test_manual_identify_submits_the_library_media_id(self) -> None:
        dialog = (
            PLUGIN_DIR / "src" / "components" / "ManualIdentifyDialog.vue"
        ).read_text(encoding="utf-8")
        backend = (PLUGIN_DIR / "__init__.py").read_text(encoding="utf-8")

        self.assertIn("media_id: props.item?.id", dialog)
        self.assertIn('media_id = str(data.get("media_id") or "").strip()', backend)
        self.assertIn("refresh_media_from_saved_files(", backend)

    def test_rss_scheduler_uses_function_kwargs_for_task_id(self) -> None:
        backend = (PLUGIN_DIR / "__init__.py").read_text(encoding="utf-8")
        self.assertIn('"func_kwargs": {"task_id": task_id}', backend)
        self.assertNotIn('"kwargs": {"task_id": task_id}', backend)

    def test_qb_callback_keeps_v1_and_moviepilot_node_names_separate(self) -> None:
        script = (
            PLUGIN_DIR / "qb_completed_notify.sh.example"
        ).read_text(encoding="utf-8")
        self.assertIn('DEFAULT_V1_NODE="QBSSD"', script)
        self.assertIn('DEFAULT_MP_DOWNLOADER="QB"', script)
        self.assertIn('--data-urlencode "node=$V1_NODE_NAME"', script)
        self.assertIn('"$HASH" "$MP_DOWNLOADER_ID"', script)


class PluginLifecycleTest(unittest.TestCase):
    def test_plugin_loads_inside_a_minimal_moviepilot_host(self) -> None:
        app = types.ModuleType("app")
        app.__path__ = []
        app_log = types.ModuleType("app.log")
        app_plugins = types.ModuleType("app.plugins")
        app_db = types.ModuleType("app.db")
        app_db.__path__ = []
        app_site_oper = types.ModuleType("app.db.site_oper")
        apscheduler = types.ModuleType("apscheduler")
        apscheduler.__path__ = []
        apscheduler_triggers = types.ModuleType("apscheduler.triggers")
        apscheduler_triggers.__path__ = []
        apscheduler_cron = types.ModuleType("apscheduler.triggers.cron")
        apscheduler_interval = types.ModuleType("apscheduler.triggers.interval")

        class Logger:
            @staticmethod
            def error(*_args, **_kwargs):
                return None

            info = error
            warning = error

        class CronTrigger:
            @staticmethod
            def from_crontab(value):
                return str(value)

        class IntervalTrigger:
            def __init__(self, *, minutes):
                self.minutes = minutes

        class SiteOper:
            @staticmethod
            def list():
                return [types.SimpleNamespace(
                    id=1,
                    name="测试站点",
                    url="https://tracker.example.test/",
                    is_active=True,
                    public=False,
                    apikey=None,
                    token=None,
                    cookie="secret-cookie",
                    proxy=False,
                    render=False,
                )]

        with tempfile.TemporaryDirectory() as directory:
            data_path = Path(directory)

            class PluginBase:
                def __init__(self, *_args, **_kwargs):
                    self._config = {}

                @staticmethod
                def get_data_path():
                    return data_path

            app_log.logger = Logger()
            app_plugins._PluginBase = PluginBase
            app_site_oper.SiteOper = SiteOper
            apscheduler_cron.CronTrigger = CronTrigger
            apscheduler_interval.IntervalTrigger = IntervalTrigger
            previous = {
                name: sys.modules.get(name)
                for name in (
                    "app", "app.log", "app.plugins", "app.db",
                    "app.db.site_oper", "apscheduler", "apscheduler.triggers",
                    "apscheduler.triggers.cron", "apscheduler.triggers.interval",
                    "rssallinone",
                )
            }
            sys.modules["app"] = app
            sys.modules["app.log"] = app_log
            sys.modules["app.plugins"] = app_plugins
            sys.modules["app.db"] = app_db
            sys.modules["app.db.site_oper"] = app_site_oper
            sys.modules["apscheduler"] = apscheduler
            sys.modules["apscheduler.triggers"] = apscheduler_triggers
            sys.modules["apscheduler.triggers.cron"] = apscheduler_cron
            sys.modules["apscheduler.triggers.interval"] = apscheduler_interval
            try:
                spec = importlib.util.spec_from_file_location(
                    "rssallinone",
                    PLUGIN_DIR / "__init__.py",
                    submodule_search_locations=[str(PLUGIN_DIR)],
                )
                module = importlib.util.module_from_spec(spec)
                sys.modules["rssallinone"] = module
                spec.loader.exec_module(module)

                plugin = module.RssAllInOne()
                plugin.init_plugin({"enabled": True})
                overview = plugin.api_overview()
                health = plugin.api_health()
                saved = plugin.api_save_rss_tasks({
                    "items": [{
                        "id": "movies",
                        "name": "电影 RSS",
                        "enabled": True,
                        "config": {
                            "qb_downloader": "qb-main",
                            "qb_category": "movie",
                        },
                    }],
                })
                sites = plugin.api_sites()

                self.assertTrue(plugin.get_state())
                self.assertTrue(overview["success"])
                self.assertEqual(overview["plugin"]["id"], PLUGIN_ID)
                self.assertTrue(overview["plugin"]["rss_enabled"])
                self.assertEqual(overview["rss_queue"]["max_concurrent"], 2)
                self.assertEqual(overview["rss_queue"]["running"], 0)
                self.assertEqual(overview["rss_queue"]["queued"], 0)
                self.assertTrue(overview["capabilities"]["hardlink_import"]["ready"])
                self.assertFalse(
                    overview["capabilities"]["hardlink_import"]["clouddrive_api"]
                )
                self.assertTrue(health["database"]["ready"])
                self.assertTrue((data_path / "rssallinone.db").is_file())
                self.assertEqual(plugin.get_sidebar_nav()[0]["nav_key"], "rssallinone")
                self.assertEqual(
                    plugin.get_sidebar_nav()[0]["icon"],
                    "tabler:dragon",
                )
                self.assertTrue(saved["success"])
                self.assertEqual(saved["items"][0]["config"]["qb_category"], "movie")
                self.assertEqual(
                    plugin._qb_scope().categories_for("qb-main"),
                    ["movie"],
                )
                paused = plugin.api_rss_control({"enabled": False})
                self.assertFalse(paused["enabled"])
                self.assertEqual(
                    plugin.api_rss_run({"task_id": "movies"})["message"],
                    "RSS 调度已暂停",
                )
                resumed = plugin.api_rss_control({"enabled": True})
                self.assertTrue(resumed["enabled"])
                self.assertTrue(sites["success"])
                self.assertEqual(sites["items"][0]["auth_mode"], "Cookie")
                self.assertNotIn("secret-cookie", repr(sites))
                api_paths = {item["path"] for item in plugin.get_api()}
                self.assertIn("/qb/completed", api_paths)
                self.assertIn("/qb/delete", api_paths)
                self.assertIn("/qb/check-presence", api_paths)
                empty_presence = plugin.api_qb_check_presence({"keyword": "not-found"})
                self.assertTrue(empty_presence["success"])
                self.assertEqual(empty_presence["total"], 0)
                plugin._qb_presence_lock.acquire()
                try:
                    self.assertFalse(plugin.api_qb_check_presence()["success"])
                finally:
                    plugin._qb_presence_lock.release()
                self.assertIn("/media/action", api_paths)
                with patch.object(plugin, "_start_direct_import", return_value={
                    "success": True, "accepted": True,
                }) as start_import:
                    forced = plugin.api_media_action({
                        "action": "force_upload", "media_ids": ["urgent-card"],
                    })
                    self.assertTrue(forced["accepted"])
                    start_import.assert_called_once_with(["urgent-card"], allow_full_upload=True)
                    start_import.reset_mock()
                    plugin.api_media_action({"action": "import", "media_ids": ["normal-card"]})
                    start_import.assert_called_once_with(["normal-card"])
                self.assertIn("/media/refresh", api_paths)
                self.assertIn("/media/inventory/refresh-batch", api_paths)
                self.assertIn("/data/clear-cards", api_paths)
                self.assertIn("/tasks/clear", api_paths)
                self.assertIn("/rss/manual/stop", api_paths)
                self.assertFalse(plugin.api_manual_refresh_stop()["success"])
                manual_background_id = "manual-stop-test"
                plugin._store.create_background_task(
                    manual_background_id,
                    module.QB_TASK_TYPE,
                    result={"mode": "manual", "rss_task_id": "movies"},
                )
                plugin._manual_refresh_lock.acquire()
                try:
                    plugin._manual_refresh_task_id = manual_background_id
                    plugin._manual_refresh_selected_task_id = "movies"
                    stopped = plugin.api_manual_refresh_stop({
                        "task_id": manual_background_id,
                    })
                    self.assertTrue(stopped["success"])
                    self.assertTrue(plugin._manual_refresh_stop_event.is_set())
                    self.assertTrue(
                        plugin._store.get_background_task(manual_background_id)[
                            "result"
                        ]["stop_requested"]
                    )
                finally:
                    plugin._manual_refresh_task_id = ""
                    plugin._manual_refresh_selected_task_id = ""
                    plugin._manual_refresh_stop_event.clear()
                    plugin._manual_refresh_lock.release()
                self.assertIn("/external/catchup/control", api_paths)
                self.assertIn("/external/scan/control", api_paths)
                self.assertIn("/emby/scheduledtasks/last", api_paths)
                self.assertIn("/emby/scheduledtasks/callbacks", api_paths)
                self.assertFalse(
                    plugin.api_external_catchup_control({"action": "invalid"})[
                        "success"
                    ]
                )
                self.assertFalse(
                    plugin.api_external_scan_control({"action": "invalid"})[
                        "success"
                    ]
                )
                self.assertEqual(
                    plugin._coerce_emby_callback_payload([
                        {"Event": "scheduledtasks.completed"}
                    ]),
                    {"Event": "scheduledtasks.completed"},
                )
                self.assertEqual(
                    plugin._coerce_emby_callback_payload(
                        '{"Event":"scheduledtasks.completed"}'
                    ),
                    {"Event": "scheduledtasks.completed"},
                )
                self.assertEqual(
                    plugin._coerce_emby_callback_payload(
                        "Event=scheduledtasks.completed&task_id=scan"
                    ),
                    {
                        "Event": "scheduledtasks.completed",
                        "task_id": "scan",
                    },
                )
                multipart_callback = (
                    "--20bff2f2-e563-4c5f-a828-ad2463187ad9\r\n"
                    "Content-Type: application/json; charset=utf-8\r\n"
                    "Content-Disposition: form-data; name=data\r\n\r\n"
                    '{"Title":"影视库 上 Scan media library 已完成",'
                    '"Description":"运行时间：52 minutes and 19 seconds",'
                    '"Date":"2026-08-14T18:24:17.0690128Z",'
                    '"Event":"scheduledtasks.completed",'
                    '"Server":{"Name":"影视库",'
                    '"Id":"8a2a124b8818407ea8cc311130655dfc"}}\r\n'
                    "--20bff2f2-e563-4c5f-a828-ad2463187ad9--\r\n"
                )
                self.assertEqual(
                    plugin._coerce_emby_callback_payload(multipart_callback),
                    {
                        "Title": "影视库 上 Scan media library 已完成",
                        "Description": "运行时间：52 minutes and 19 seconds",
                        "Date": "2026-08-14T18:24:17.0690128Z",
                        "Event": "scheduledtasks.completed",
                        "Server": {
                            "Name": "影视库",
                            "Id": "8a2a124b8818407ea8cc311130655dfc",
                        },
                    },
                )
                wrapped_callback = {
                    "data": json.dumps(
                        {
                            "Event": "scheduledtasks.completed",
                            "Date": "2026-08-13T19:18:06.014Z",
                            "secret": "callback-secret",
                        }
                    )
                }
                self.assertEqual(
                    plugin._coerce_emby_callback_payload(wrapped_callback),
                    {
                        "Event": "scheduledtasks.completed",
                        "Date": "2026-08-13T19:18:06.014Z",
                        "secret": "callback-secret",
                    },
                )
                self.assertEqual(
                    plugin._coerce_emby_callback_payload(
                        {"payload": "Event=scheduledtasks.completed&task_id=scan"}
                    ),
                    {
                        "Event": "scheduledtasks.completed",
                        "task_id": "scan",
                    },
                )
                self.assertEqual(
                    plugin._normalize_emby_callback({
                        "Event": "scheduledtasks.completed",
                        "Date": "2026-08-13T19:18:06.014Z",
                        "Title": "Scan media library",
                        "Description": "The scheduled task has completed.",
                        "Server": {"Name": "影视库", "Id": "server-1"},
                    }),
                    {
                        "event_name": "scheduledtasks.completed",
                        "event_time": "2026-08-13T19:18:06.014Z",
                        "server_id": "server-1",
                        "server_name": "影视库",
                        "title": "Scan media library",
                        "description": "The scheduled task has completed.",
                        "task_id": "",
                        "task_name": "",
                    },
                )
                no_callback = plugin.api_emby_scheduled_last()
                self.assertIsNone(no_callback["item"])
                plugin._scan_callback_secret = "callback-secret"
                callback_result = plugin.api_emby_scheduled_completed(
                    {
                        "data": json.dumps({
                            "Event": "scheduledtasks.completed",
                            "secret": "callback-secret",
                        })
                    }
                )
                self.assertFalse(callback_result["success"])
                callback_probe = plugin.api_emby_scheduled_last()["item"]
                self.assertEqual(callback_probe["payload_type"], "dict")
                self.assertEqual(
                    callback_probe["coerced"]["Event"],
                    "scheduledtasks.completed",
                )
                self.assertEqual(
                    callback_probe["coerced"]["secret"],
                    "<redacted>",
                )
                self.assertIn("当前没有等待", callback_probe["result"]["message"])
                callback_history = plugin.api_emby_scheduled_callbacks()
                self.assertEqual(callback_history["total"], 1)
                self.assertFalse(bool(callback_history["items"][0]["accepted"]))
                service_ids = {item["id"] for item in plugin.get_service()}
                self.assertIn("RssAllInOne.QbDeleteJobs", service_ids)
                self.assertIn("RssAllInOne.Start.movies", service_ids)
                self.assertNotIn("RssAllInOne.QbRefresh", service_ids)

                original_tasks = plugin._store.list_all_rss_tasks()
                try:
                    plugin._store.replace_rss_tasks(module.normalize_rss_tasks(original_tasks + [
                        {
                            "id": "interval",
                            "name": "固定间隔",
                            "enabled": True,
                            "config": {"rss_url": "https://example.test/rss", "rss_cron": "19"},
                        },
                        {
                            "id": "disabled-interval",
                            "enabled": False,
                            "config": {"rss_url": "https://example.test/rss", "rss_cron": "19"},
                        },
                        {
                            "id": "manual-interval",
                            "enabled": True,
                            "config": {
                                "task_type": "manual",
                                "rss_url": "https://example.test/rss",
                                "rss_cron": "19",
                            },
                        },
                    ]))
                    services = {item["id"]: item for item in plugin.get_service()}
                    interval_service = services["RssAllInOne.Rss.interval"]
                    self.assertIsInstance(interval_service["trigger"], IntervalTrigger)
                    self.assertEqual(interval_service["trigger"].minutes, 19)
                    self.assertEqual(interval_service["func_kwargs"], {"task_id": "interval"})
                    self.assertNotIn("RssAllInOne.Rss.disabled-interval", services)
                    self.assertNotIn("RssAllInOne.Rss.manual-interval", services)
                finally:
                    plugin._store.replace_rss_tasks(original_tasks)

                original_list_torrents = module.MoviePilotQbGateway.list_torrents
                original_resume_torrents = module.MoviePilotQbGateway.resume_torrents
                resumed = []
                plugin._store.upsert_torrent_snapshot({
                    "downloader_id": "qb-main",
                    "info_hash": "already-exists",
                    "name": "库存已存在",
                    "state": "pausedDL",
                    "category": "movie",
                    "content_path": "/downloads/already-exists.mkv",
                    "progress": 0.1,
                    "size": 1024,
                    "media_id": None,
                    "source_url_masked": "",
                    "present": 1,
                    "recognition_state": "identified",
                    "inventory_state": "exists",
                    "media_title": "库存已存在",
                    "media_type": "movie",
                    "media_year": "2026",
                    "tmdb_id": 1,
                    "season": None,
                    "poster": "",
                    "recognition_error": "",
                    "recognized_at": database.utc_now(),
                    "last_seen_at": database.utc_now(),
                    "missing_since": None,
                    "details": {},
                    "updated_at": database.utc_now(),
                })
                module.MoviePilotQbGateway.list_torrents = staticmethod(lambda _downloader: [
                    {"hash": "pause-me", "category": "movie", "state": "pausedDL", "progress": 0.1},
                    {"hash": "already-exists", "category": "movie", "state": "pausedDL", "progress": 0.1},
                    {"hash": "done", "category": "movie", "state": "pausedUP", "progress": 1.0},
                    {"hash": "other", "category": "series", "state": "pausedDL", "progress": 0.1},
                ])
                module.MoviePilotQbGateway.resume_torrents = staticmethod(
                    lambda downloader, hashes: resumed.append((downloader, hashes)) or True
                )
                try:
                    plugin._scheduled_rss_start("movies")
                finally:
                    module.MoviePilotQbGateway.list_torrents = original_list_torrents
                    module.MoviePilotQbGateway.resume_torrents = original_resume_torrents
                self.assertEqual(resumed, [("qb-main", ["pause-me"])])

                stable_store = plugin._store
                resumed.clear()

                def list_torrents_during_reload(_downloader):
                    plugin._store = None
                    return [{
                        "hash": "reload-race",
                        "category": "movie",
                        "state": "pausedDL",
                        "progress": 0.1,
                    }]

                module.MoviePilotQbGateway.list_torrents = staticmethod(
                    list_torrents_during_reload
                )
                module.MoviePilotQbGateway.resume_torrents = staticmethod(
                    lambda downloader, hashes: resumed.append((downloader, hashes)) or True
                )
                try:
                    plugin._scheduled_rss_start("movies")
                finally:
                    plugin._store = stable_store
                    module.MoviePilotQbGateway.list_torrents = original_list_torrents
                    module.MoviePilotQbGateway.resume_torrents = original_resume_torrents
                self.assertEqual(resumed, [("qb-main", ["reload-race"])])

                class MissingTorrentService:
                    @staticmethod
                    def find_torrent_downloader(_info_hash):
                        raise LookupError("不是 RSS 一条龙受管任务")

                original_service = plugin._qb_sync_service
                plugin._qb_sync_service = lambda: MissingTorrentService()
                ignored = plugin.api_qb_completed({"info_hash": "outside"})
                plugin._qb_sync_service = original_service
                self.assertTrue(ignored["success"])
                self.assertTrue(ignored["ignored"])

                class OutsideScopeService:
                    @staticmethod
                    def refresh_item(_downloader_id, _info_hash, **_kwargs):
                        raise LookupError("该任务不属于任何已保存的 VT+ RSS 分类")

                plugin._qb_sync_service = lambda: OutsideScopeService()
                ignored_with_downloader = plugin.api_qb_completed({
                    "downloader_id": "qb-main",
                    "info_hash": "outside",
                })
                plugin._qb_sync_service = original_service
                self.assertTrue(ignored_with_downloader["success"])
                self.assertTrue(ignored_with_downloader["ignored"])

                plugin._store.upsert_torrent_snapshot({
                    "downloader_id": "qb-main",
                    "info_hash": "manual-delete-ok",
                    "name": "保留文件",
                    "state": "pausedDL",
                    "category": "movie",
                    "content_path": "/downloads/保留文件.mkv",
                    "progress": 0.5,
                    "size": 1024,
                    "source_url_masked": "",
                    "present": 1,
                    "recognition_state": "identified",
                    "inventory_state": "missing",
                    "media_title": "保留文件",
                    "media_type": "movie",
                    "media_year": "2026",
                    "poster": "",
                    "recognition_error": "",
                    "last_seen_at": database.utc_now(),
                    "updated_at": database.utc_now(),
                })
                plugin._store.upsert_torrent_snapshot({
                    "downloader_id": "qb-main",
                    "info_hash": "manual-delete-fail",
                    "name": "删除失败",
                    "state": "pausedDL",
                    "category": "movie",
                    "content_path": "/downloads/删除失败.mkv",
                    "progress": 0.5,
                    "size": 1024,
                    "source_url_masked": "",
                    "present": 1,
                    "recognition_state": "identified",
                    "inventory_state": "missing",
                    "media_title": "删除失败",
                    "media_type": "movie",
                    "media_year": "2026",
                    "poster": "",
                    "recognition_error": "",
                    "last_seen_at": database.utc_now(),
                    "updated_at": database.utc_now(),
                })
                plugin._store.upsert_torrent_snapshot({
                    "downloader_id": "qb-main",
                    "info_hash": "manual-delete-still-there",
                    "name": "删除后仍存在",
                    "state": "pausedDL",
                    "category": "movie",
                    "content_path": "/downloads/删除后仍存在.mkv",
                    "progress": 0.5,
                    "size": 1024,
                    "source_url_masked": "",
                    "present": 1,
                    "recognition_state": "identified",
                    "inventory_state": "missing",
                    "media_title": "删除后仍存在",
                    "media_type": "movie",
                    "media_year": "2026",
                    "poster": "",
                    "recognition_error": "",
                    "last_seen_at": database.utc_now(),
                    "updated_at": database.utc_now(),
                })
                manual_removed = []
                original_remove = module.MoviePilotQbGateway.remove_torrent
                original_list = module.MoviePilotQbGateway.list_torrents
                try:
                    remaining_hashes = {
                        "manual-delete-ok",
                        "manual-delete-fail",
                        "manual-delete-still-there",
                    }

                    def remove_manual(downloader, info_hash, delete_files):
                        manual_removed.append(
                            (downloader, info_hash, delete_files)
                        )
                        if info_hash == "manual-delete-ok":
                            remaining_hashes.discard(info_hash)
                            return True
                        return info_hash == "manual-delete-still-there"

                    module.MoviePilotQbGateway.remove_torrent = staticmethod(
                        remove_manual
                    )
                    module.MoviePilotQbGateway.list_torrents = staticmethod(
                        lambda _downloader: [
                            {"hash": info_hash}
                            for info_hash in remaining_hashes
                        ]
                    )
                    manual_delete = plugin.api_qb_delete({
                        "items": [
                            {
                                "downloader_id": "qb-main",
                                "info_hash": "manual-delete-ok",
                            },
                            {
                                "downloader_id": "qb-main",
                                "info_hash": "manual-delete-fail",
                            },
                            {
                                "downloader_id": "qb-main",
                                "info_hash": "manual-delete-still-there",
                            },
                        ],
                    })
                    self.assertFalse(manual_delete["success"])
                    self.assertTrue(manual_delete["partial"])
                    self.assertEqual(manual_delete["succeeded"], 1)
                    self.assertEqual(manual_delete["failed"], 2)
                    self.assertEqual(
                        manual_removed,
                        [
                            ("qb-main", "manual-delete-ok", False),
                            ("qb-main", "manual-delete-fail", False),
                            ("qb-main", "manual-delete-still-there", False),
                        ],
                    )
                    self.assertIsNone(plugin._store.get_torrent_snapshot(
                        "qb-main", "manual-delete-ok"
                    ))
                    self.assertIsNotNone(plugin._store.get_torrent_snapshot(
                        "qb-main", "manual-delete-fail"
                    ))
                    self.assertIsNotNone(plugin._store.get_torrent_snapshot(
                        "qb-main", "manual-delete-still-there"
                    ))
                    self.assertTrue(any(
                        item.get("info_hash") == "manual-delete-still-there"
                        and "任务仍然存在" in str(item.get("message") or "")
                        for item in manual_delete["results"]
                    ))
                    outside = plugin.api_qb_delete({
                        "items": [{
                            "downloader_id": "qb-main",
                            "info_hash": "not-a-card",
                        }],
                    })
                    self.assertFalse(outside["success"])
                    self.assertEqual(len(manual_removed), 3)
                finally:
                    module.MoviePilotQbGateway.remove_torrent = original_remove
                    module.MoviePilotQbGateway.list_torrents = original_list

                plugin._store.schedule_qb_delete(
                    task_id="movies",
                    task_name="彩虹岛",
                    downloader_id="qb-main",
                    info_hash="delete-me",
                    source_path="/SSD/QB目录/REMUX/CHD/Movie.mkv",
                    delete_files=True,
                    due_at="2020-01-01T00:00:00+00:00",
                    details={"deletion_scope": "qb_task_and_save_path"},
                )
                plugin._store.upsert_rss_history({
                    "task_id": "movies",
                    "source_key": "delete-source",
                    "content_key": "qb-main:delete-me",
                    "title": "Movie",
                    "status": "processed",
                    "payload": {"downloader": "qb-main", "info_hash": "delete-me"},
                })
                removed = []
                original_list = module.MoviePilotQbGateway.list_torrents
                original_dict = module.MoviePilotQbGateway.torrent_dict
                original_remove = module.MoviePilotQbGateway.remove_torrent
                try:
                    scheduled_hashes = {"delete-me"}
                    module.MoviePilotQbGateway.list_torrents = staticmethod(
                        lambda _downloader: [
                            {
                                "hash": info_hash,
                                "progress": 1.0,
                                "state": "pausedUP",
                            }
                            for info_hash in scheduled_hashes
                        ]
                    )
                    module.MoviePilotQbGateway.torrent_dict = staticmethod(dict)

                    def remove_scheduled(downloader, info_hash, delete_files):
                        removed.append((downloader, info_hash, delete_files))
                        scheduled_hashes.discard(info_hash)
                        return True

                    module.MoviePilotQbGateway.remove_torrent = staticmethod(
                        remove_scheduled
                    )
                    plugin._scheduled_qb_deletes()
                    self.assertEqual(
                        removed, [("qb-main", "delete-me", True)]
                    )
                    self.assertFalse(any(
                        item["info_hash"] == "delete-me"
                        for item in plugin._store.list_qb_delete_jobs()
                    ))
                    self.assertEqual(
                        plugin._store.list_rss_history()["total"], 0
                    )
                    self.assertEqual(
                        plugin._store.find_rss_source_keys(
                            "movies", ["delete-source"]
                        ),
                        {"delete-source"},
                    )

                    plugin._store.schedule_qb_delete(
                        task_id="movies",
                        task_name="彩虹岛",
                        downloader_id="qb-main",
                        info_hash="retry-me",
                        source_path="/SSD/QB目录/REMUX/CHD/Retry.mkv",
                        delete_files=True,
                        due_at="2020-01-01T00:00:00+00:00",
                    )
                    module.MoviePilotQbGateway.list_torrents = staticmethod(
                        lambda _downloader: [{
                            "hash": "retry-me",
                            "progress": 1.0,
                            "state": "pausedUP",
                        }]
                    )
                    module.MoviePilotQbGateway.remove_torrent = staticmethod(
                        lambda *_args: False
                    )
                    plugin._scheduled_qb_deletes()
                    retry_job = next(
                        item for item in plugin._store.list_qb_delete_jobs()
                        if item["info_hash"] == "retry-me"
                    )
                    self.assertEqual(retry_job["state"], "pending")
                    self.assertEqual(retry_job["attempts"], 1)
                    self.assertIn("qB 删除任务返回失败", retry_job["last_error"])

                    plugin._store.schedule_qb_delete(
                        task_id="movies",
                        task_name="彩虹岛",
                        downloader_id="qb-main",
                        info_hash="missing-with-files",
                        source_path="/SSD/QB目录/REMUX/CHD/Missing.mkv",
                        delete_files=True,
                        due_at="2020-01-01T00:00:00+00:00",
                    )
                    module.MoviePilotQbGateway.list_torrents = staticmethod(
                        lambda _downloader: []
                    )
                    module.MoviePilotQbGateway.remove_torrent = staticmethod(
                        lambda *_args: self.fail("qB 任务缺失时不应调用删除")
                    )
                    plugin._scheduled_qb_deletes()
                    self.assertFalse(any(
                        item["info_hash"] == "missing-with-files"
                        for item in plugin._store.list_qb_delete_jobs()
                    ))

                finally:
                    module.MoviePilotQbGateway.list_torrents = original_list
                    module.MoviePilotQbGateway.torrent_dict = original_dict
                    module.MoviePilotQbGateway.remove_torrent = original_remove

                queue_tasks = [{
                    "id": "queue-a",
                    "name": "队列 A",
                    "enabled": True,
                    "config": {
                        "qb_downloader": "qb-a",
                        "qb_category": "a",
                    },
                }, {
                    "id": "queue-b",
                    "name": "队列 B",
                    "enabled": True,
                    "config": {
                        "qb_downloader": "qb-a",
                        "qb_category": "b",
                    },
                }, {
                    "id": "queue-c",
                    "name": "队列 C",
                    "enabled": True,
                    "config": {
                        "qb_downloader": "qb-c",
                        "qb_category": "c",
                    },
                }, {
                    "id": "queue-d",
                    "name": "队列 D",
                    "enabled": True,
                    "config": {
                        "qb_downloader": "qb-d",
                        "qb_category": "d",
                    },
                }]
                plugin.api_save_rss_tasks({"items": queue_tasks})
                entered = []
                two_started = threading.Event()
                release_runs = threading.Event()
                original_rss_run = module.RssExecutionService.run

                def blocking_rss_run(
                    service,
                    background_task_id,
                    task,
                    *,
                    stop_event=None,
                ):
                    entered.append(str(task.get("id") or ""))
                    if len(entered) >= 2:
                        two_started.set()
                    release_runs.wait(5)
                    result = {"task_id": task.get("id"), "queued": 0}
                    service.store.finish_background_task(
                        background_task_id,
                        "succeeded",
                        result=result,
                    )
                    return result

                module.RssExecutionService.run = blocking_rss_run
                try:
                    run_a = plugin.api_rss_run({"task_id": "queue-a"})
                    run_b = plugin.api_rss_run({"task_id": "queue-b"})
                    run_c = plugin.api_rss_run({"task_id": "queue-c"})
                    run_d = plugin.api_rss_run({"task_id": "queue-d"})
                    self.assertEqual(run_a["state"], "running")
                    self.assertEqual(run_b["state"], "queued")
                    self.assertEqual(run_c["state"], "running")
                    self.assertEqual(run_d["state"], "queued")
                    self.assertTrue(two_started.wait(2))
                    self.assertEqual(set(entered[:2]), {"queue-a", "queue-c"})
                    duplicate = plugin.api_rss_run({"task_id": "queue-b"})
                    self.assertFalse(duplicate["success"])
                    self.assertEqual(duplicate["task_id"], run_b["task_id"])
                    release_runs.set()
                    deadline = time.time() + 3
                    while time.time() < deadline:
                        states = [
                            plugin._store.get_background_task(item["task_id"])["state"]
                            for item in (run_a, run_b, run_c, run_d)
                        ]
                        if states == [
                            "succeeded", "succeeded", "succeeded", "succeeded"
                        ]:
                            break
                        time.sleep(0.02)
                    self.assertEqual(
                        states,
                        ["succeeded", "succeeded", "succeeded", "succeeded"],
                    )
                    self.assertEqual(
                        set(entered),
                        {"queue-a", "queue-b", "queue-c", "queue-d"},
                    )
                finally:
                    release_runs.set()
                    module.RssExecutionService.run = original_rss_run

                from rssallinone.generated import clouddrive_pb2_grpc

                self.assertTrue(clouddrive_pb2_grpc.CloudDriveFileSrvStub)
            finally:
                if "plugin" in locals():
                    plugin.stop_service()
                    # Let the last queue dispatch release its database connection.
                    with plugin._rss_queue_lock:
                        pass
                for name, value in previous.items():
                    if value is None:
                        sys.modules.pop(name, None)
                    else:
                        sys.modules[name] = value


    def test_chd_hr_scan_deletes_torrents_not_on_list(self) -> None:
        app = types.ModuleType("app")
        app.__path__ = []
        app_log = types.ModuleType("app.log")
        app_plugins = types.ModuleType("app.plugins")
        app_db = types.ModuleType("app.db")
        app_db.__path__ = []
        app_site_oper = types.ModuleType("app.db.site_oper")
        apscheduler = types.ModuleType("apscheduler")
        apscheduler.__path__ = []
        apscheduler_triggers = types.ModuleType("apscheduler.triggers")
        apscheduler_triggers.__path__ = []
        apscheduler_cron = types.ModuleType("apscheduler.triggers.cron")

        class Logger:
            @staticmethod
            def error(*_args, **_kwargs):
                return None

            info = error
            warning = error

        class CronTrigger:
            @staticmethod
            def from_crontab(value):
                return str(value)

        class PluginBase:
            def __init__(self, *_args, **_kwargs):
                self._config = {}

            @staticmethod
            def get_data_path():
                return Path(directory)

        with tempfile.TemporaryDirectory() as directory:
            app_log.logger = Logger()
            app_plugins._PluginBase = PluginBase
            app_site_oper.SiteOper = type("SiteOper", (), {"list": staticmethod(lambda: [])})
            apscheduler_cron.CronTrigger = CronTrigger
            previous = {
                name: sys.modules.get(name)
                for name in (
                    "app", "app.log", "app.plugins", "app.db", "app.db.site_oper",
                    "apscheduler", "apscheduler.triggers", "apscheduler.triggers.cron",
                    "rssallinone",
                )
            }
            try:
                sys.modules["app"] = app
                sys.modules["app.log"] = app_log
                sys.modules["app.plugins"] = app_plugins
                sys.modules["app.db"] = app_db
                sys.modules["app.db.site_oper"] = app_site_oper
                sys.modules["apscheduler"] = apscheduler
                sys.modules["apscheduler.triggers"] = apscheduler_triggers
                sys.modules["apscheduler.triggers.cron"] = apscheduler_cron
                sys.modules.pop("rssallinone", None)
                spec = importlib.util.spec_from_file_location(
                    "rssallinone",
                    PLUGIN_DIR / "__init__.py",
                    submodule_search_locations=[str(PLUGIN_DIR)],
                )
                module = importlib.util.module_from_spec(spec)
                sys.modules["rssallinone"] = module
                spec.loader.exec_module(module)
                plugin = module.RssAllInOne()
                plugin.init_plugin({"enabled": True})
                plugin._store.replace_rss_tasks([{
                    "id": "movies",
                    "name": "彩虹岛",
                    "enabled": True,
                    "position": 0,
                    "config": {
                        "qb_downloader": "qb-main",
                        "qb_category": "movie",
                        "site_id": "12",
                        "hr_enabled": True,
                        "hr_cron": "30 3 * * *",
                        "delete_after_minutes": 1,
                        "delete_files": True,
                    },
                }])
                service_ids = {item["id"] for item in plugin.get_service()}
                self.assertIn("RssAllInOne.HrScan.movies", service_ids)
                deferred_calls = []
                original_run_hr_scan = plugin._run_hr_scan
                plugin._run_hr_scan = lambda task_id: deferred_calls.append(task_id)
                plugin._qb_delete_lock.acquire()
                try:
                    plugin._scheduled_hr_scan("movies")
                    self.assertEqual(deferred_calls, [])
                    self.assertIn("movies", plugin._hr_deferred_task_ids)
                finally:
                    plugin._qb_delete_lock.release()
                plugin._drain_deferred_hr_scans()
                self.assertEqual(deferred_calls, ["movies"])
                plugin._run_hr_scan = original_run_hr_scan
                torrents = {
                    "hr-hold": {"hash": "hr-hold", "progress": 1.0, "state": "pausedUP", "category": "movie", "comment": "https://ptchdbits.co/details.php?id=571440"},
                    "hr-release": {"hash": "hr-release", "progress": 1.0, "state": "pausedUP", "category": "movie", "comment": "https://ptchdbits.co/details.php?id=599999"},
                    "hr-noid": {"hash": "hr-noid", "progress": 1.0, "state": "pausedUP", "category": "movie", "comment": ""},
                    "hr-downloading": {"hash": "hr-downloading", "progress": 0.1, "state": "pausedDL", "category": "movie", "comment": "https://ptchdbits.co/details.php?id=588888"},
                    "hr-protected": {"hash": "hr-protected", "progress": 1.0, "state": "pausedUP", "category": "movie"},
                    "hr-moved": {"hash": "hr-moved", "progress": 1.0, "state": "pausedUP", "category": "other"},
                }
                histories = (
                    ("hr-hold", "571440"),
                    ("hr-release", "599999"),
                    ("hr-noid", ""),
                    ("hr-downloading", "588888"),
                )
                for info_hash, torrent_id in histories:
                    payload = {
                        "downloader": "qb-main",
                        "info_hash": info_hash,
                    }
                    if torrent_id:
                        payload["torrent_id"] = torrent_id
                    if info_hash != "hr-downloading":
                        payload["completion_processed"] = True
                    plugin._store.upsert_rss_history({
                        "task_id": "movies",
                        "source_key": f"{info_hash}-source",
                        "content_key": f"qb-main:{info_hash}",
                        "title": info_hash,
                        "status": "processed",
                        "payload": payload,
                    })
                for info_hash, torrent_id in (
                    ("hr-hold", "571440"),
                    ("hr-release", "599999"),
                    ("hr-downloading", "588888"),
                ):
                    plugin._store.upsert_hr_torrent({
                        "task_id": "movies",
                        "downloader_id": "qb-main",
                        "info_hash": info_hash,
                        "torrent_id": torrent_id,
                        "category": "movie",
                        "state": "seeding",
                        "hardlink_state": "linked",
                        "downstream_state": "cleaned_after_inventory",
                        "delete_files": True,
                        "safe_to_delete": True,
                    })
                plugin._store.upsert_hr_torrent({
                    "task_id": "movies",
                    "downloader_id": "qb-main",
                    "info_hash": "hr-protected",
                    "torrent_id": "577777",
                    "category": "movie",
                    "state": "completed_pending_link",
                    "hardlink_state": "pending",
                    "downstream_state": "pending",
                    "delete_files": True,
                    "safe_to_delete": False,
                })
                plugin._store.upsert_hr_torrent({
                    "task_id": "movies",
                    "downloader_id": "qb-main",
                    "info_hash": "hr-moved",
                    "torrent_id": "566666",
                    "category": "movie",
                    "state": "seeding",
                    "hardlink_state": "linked",
                    "downstream_state": "cleaned_after_inventory",
                    "delete_files": True,
                    "safe_to_delete": True,
                })
                plugin._store.schedule_qb_delete(
                    task_id="movies",
                    task_name="彩虹岛",
                    downloader_id="qb-main",
                    info_hash="hr-hold",
                    source_path="/SSD/QB目录/REMUX/CHD/hr-hold.mkv",
                    delete_files=True,
                    due_at="2020-01-01T00:00:00+00:00",
                )
                removed = []
                fetch_calls = []
                original_list = module.MoviePilotQbGateway.list_torrents
                original_dict = module.MoviePilotQbGateway.torrent_dict
                original_remove = module.MoviePilotQbGateway.remove_torrent
                original_site_access = module.MoviePilotRssGateway.site_access
                original_fetch = module.MoviePilotRssGateway.fetch_site_html
                try:
                    module.MoviePilotQbGateway.list_torrents = staticmethod(
                        lambda _downloader: list(torrents.values())
                    )
                    module.MoviePilotQbGateway.torrent_dict = staticmethod(dict)
                    module.MoviePilotQbGateway.remove_torrent = staticmethod(
                        lambda downloader, info_hash, delete_files: (
                            removed.append((downloader, info_hash, delete_files))
                            or torrents.pop(info_hash, None)
                            or True
                        )
                    )
                    module.MoviePilotRssGateway.site_access = staticmethod(
                        lambda _site_id: types.SimpleNamespace(
                            site_name="彩虹岛",
                            site_url="https://ptchdbits.co/",
                            cookie="c_secure_uid=MTc5NA%3D%3D",
                        )
                    )
                    module.MoviePilotRssGateway.fetch_site_html = staticmethod(
                        lambda _url, _access: (
                            fetch_calls.append(_url)
                            or "<title>CHDBits :: Hit And Runs</title>"
                            '<a href="details.php?id=571440&amp;hit=1">hold</a>'
                        )
                    )
                    plugin._scheduled_qb_deletes()
                    self.assertEqual(removed, [])
                    self.assertFalse(any(
                        item["info_hash"] == "hr-hold"
                        for item in plugin._store.list_qb_delete_jobs()
                    ))
                    plugin._scheduled_hr_scan("movies")
                    fail_removed = list(removed)
                    cached_fetch_count = len(fetch_calls)
                    plugin._scheduled_hr_scan("movies")
                    self.assertEqual(len(fetch_calls), cached_fetch_count)
                    plugin._chd_hr_cache.clear()
                    module.MoviePilotRssGateway.fetch_site_html = staticmethod(
                        lambda *_args, **_kwargs: (_ for _ in ()).throw(
                            RuntimeError("cookie expired")
                        )
                    )
                    plugin._store.upsert_rss_history({
                        "task_id": "movies",
                        "source_key": "hr-release-source",
                        "content_key": "qb-main:hr-release",
                        "title": "hr-release",
                        "status": "processed",
                        "payload": {
                            "downloader": "qb-main",
                            "info_hash": "hr-release",
                            "torrent_id": "599999",
                        },
                    })
                    torrents["hr-release"] = {
                        "hash": "hr-release",
                        "progress": 1.0,
                        "state": "pausedUP",
                    }
                    plugin._scheduled_hr_scan("movies")
                    self.assertEqual(removed, fail_removed)
                    torrents.pop("hr-release", None)
                finally:
                    module.MoviePilotQbGateway.list_torrents = original_list
                    module.MoviePilotQbGateway.torrent_dict = original_dict
                    module.MoviePilotQbGateway.remove_torrent = original_remove
                    module.MoviePilotRssGateway.site_access = original_site_access
                    module.MoviePilotRssGateway.fetch_site_html = original_fetch
                self.assertEqual(removed, [("qb-main", "hr-release", True)])
                remaining = set(torrents)
                self.assertEqual(remaining, {
                    "hr-hold", "hr-noid", "hr-downloading",
                    "hr-protected", "hr-moved",
                })
                self.assertIsNone(
                    plugin._store.get_hr_torrent("movies", "qb-main", "hr-noid")
                )
                self.assertEqual(
                    plugin._store.get_hr_torrent(
                        "movies", "qb-main", "hr-release"
                    )["state"],
                    "deleted",
                )
                self.assertEqual(
                    plugin._store.get_hr_torrent(
                        "movies", "qb-main", "hr-protected"
                    )["state"],
                    "protected",
                )
                self.assertEqual(
                    plugin._store.get_hr_torrent(
                        "movies", "qb-main", "hr-moved"
                    )["state"],
                    "protected",
                )
                self.assertGreaterEqual(len(fetch_calls), 1)
            finally:
                for name, value in previous.items():
                    if value is None:
                        sys.modules.pop(name, None)
                    else:
                        sys.modules[name] = value

if __name__ == "__main__":
    unittest.main()
