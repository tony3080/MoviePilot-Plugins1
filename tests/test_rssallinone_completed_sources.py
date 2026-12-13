"""Completed qB source paths, prehashing and durable label warnings."""

import hashlib
import importlib
import json
import os
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


PACKAGE = "rss_completed_sources_tests"
namespace = types.ModuleType(PACKAGE)
namespace.__path__ = [str(Path(__file__).resolve().parents[1] / "plugins.v2" / "rssallinone")]
sys.modules[PACKAGE] = namespace
database = importlib.import_module(PACKAGE + ".database")
qb_sync = importlib.import_module(PACKAGE + ".qb_sync")
hashes = importlib.import_module(PACKAGE + ".file_hashes")
layout = importlib.import_module(PACKAGE + ".layout")
actions = importlib.import_module(PACKAGE + ".media_actions")
rss_rename = importlib.import_module(PACKAGE + ".rss_rename")


class CompletedSourceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "downloads" / "Movie.2024.REMUX" / "Movie.mkv"
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(b"completed-movie")
        self.store = database.SQLiteStore(self.root / "state.db")
        self.store.initialize()
        self.downloader = qb_sync.DownloaderView(
            name="qb-main", type="qbittorrent", enabled=True, default=True, ready=True,
        )
        self.raw = {
            "hash": "abc", "title": "Movie.2024", "category": "movie",
            "progress": 1.0, "state": "uploading", "size": self.source.stat().st_size,
            "save_path": str(self.root / "downloads"), "content_path": str(self.source),
        }
        media = types.SimpleNamespace(
            title="Movie", year="2024", tmdb_id=42, season=None, category="外语电影",
        )
        gateway = Mock()
        gateway.recognize.return_value = (types.SimpleNamespace(begin_season=None), media)
        gateway.recognize_manual.return_value = gateway.recognize.return_value
        gateway.media_payload.return_value = {"title": "Movie", "tmdb_id": 42}
        gateway.meta_payload.return_value = {}
        gateway.media_type.return_value = "movie"
        gateway.poster.return_value = ""
        gateway.plan_inventory_files.side_effect = lambda _media, files, **_kwargs: {
            "expected_files": [{
                "file_index": row["index"], "source_name": row["name"],
                "relative_path": "Movie (2024) {tmdbid=42}/Movie.mkv",
                "inventory_relative_path": "Movie (2024) {tmdbid=42}/Movie.strm",
                "size": row["size"],
            } for row in files],
            "expected_directory": "Movie (2024) {tmdbid=42}",
            "total_files": len(files), "plan_errors": [],
        }
        gateway.list_torrent_files.side_effect = AssertionError("must use local files")
        self.gateway = gateway
        self.service = qb_sync.QbSyncService(
            store=self.store, gateway=gateway,
            library_layout=layout.LibraryLayout.from_config(
                str(self.root / "library"),
                [{"name": "source", "prefix": str(self.root),
                  "link_roots": {"movie": str(self.root / "links")}, "enabled": True}],
            ),
        )
        now = database.utc_now()
        with self.store.write_connection() as connection:
            connection.execute(
                """INSERT INTO rss_tasks
                   (id, name, enabled, position, config_json, created_at, updated_at)
                   VALUES (?, ?, 1, 0, ?, ?, ?)""",
                ("rss-task", "RSS", json.dumps({
                    "task_type": "rss", "qb_downloader": "qb-main",
                    "qb_category": "movie", "import_enabled": True,
                }), now, now),
            )
        self.history = {
            "task_id": "rss-task", "source_key": "source", "content_key": "qb-main:abc",
            "status": "queued", "title": "Movie",
            "payload": {"downloader": "qb-main", "info_hash": "abc"},
        }
        self.store.upsert_rss_history(self.history)

    def sync(self):
        return self.service._sync_one(
            downloader=self.downloader, raw=self.raw, force_recognition=True,
        )

    def test_pending_site_label_refresh_uses_qb_path_after_rename(self):
        self.history["payload"]["site_labels"] = {
            "mandarin": True, "mandarin_pending": True,
        }
        self.store.upsert_rss_history(self.history)
        renamed = self.source.with_name("Movie-国配.mkv")
        new_raw = {**self.raw, "content_path": str(renamed), "title": "Movie-国配"}
        self.gateway.list_torrents.return_value = [new_raw]
        self.gateway.torrent_dict.side_effect = dict

        def rename(*_args, **_kwargs):
            self.source.rename(renamed)
            return {"status": "renamed", "final_files": [{"name": renamed.name}]}

        renamer = Mock()
        renamer.apply.side_effect = rename
        with patch.object(rss_rename, "QbSourceRenameService", return_value=renamer):
            self.sync()
        self.assertEqual(renamer.apply.call_count, 1)
        self.gateway.list_torrents.assert_called_once_with("qb-main")
        mappings = self.store.list_file_mappings("qb-main", "abc")
        self.assertEqual(Path(mappings[0]["current_source_path"]), renamed.resolve())
        card = self.store.get_media_item("qb:qb-main:abc")
        self.assertTrue(card["details"]["site_labels"]["mandarin_applied"])

    def test_nested_single_file_paths_are_persisted_before_sha1_preparation(self):
        self.sync()
        card = self.store.get_media_item("qb:qb-main:abc")
        saved = self.store.list_file_mappings("qb-main", "abc")
        self.assertEqual(Path(saved[0]["current_source_path"]), self.source.resolve())
        self.assertEqual(
            card["details"]["file_mappings"][0]["current_source_path"],
            saved[0]["current_source_path"],
        )
        self.assertEqual(
            self.store.initial_hash_paths(card["id"]), [str(self.source.resolve())],
        )
        cache = hashes.FileHashCache(self.store, threading.Event(), Mock())
        cache.prepare_media(card["id"])
        key = database.file_identity(self.source)[2]
        self.assertEqual(
            self.store.get_file_sha1(key), hashlib.sha1(b"completed-movie").hexdigest(),
        )
        self.gateway.list_torrent_files.assert_not_called()

    def test_completion_prepares_only_once_and_manual_inventory_refresh_does_not_requeue(self):
        notify = Mock()
        self.store.on_media_files_changed = notify
        self.sync()
        media_id = "qb:qb-main:abc"
        notify.assert_called_once_with(media_id)
        self.store.finish_hash_preparation(media_id)
        notify.reset_mock()
        self.sync()
        self.service.refresh_media_from_saved_files(media_id)
        self.service.refresh_media_from_saved_files(
            media_id, manual_override={"media_type": "movie", "tmdb_id": 42},
        )
        notify.assert_not_called()
        self.assertEqual(self.store.hash_candidate_ids(), [])
        self.assertEqual(self.store.get_file_sha1(database.file_identity(self.source)[2]), "")

    def test_cleaned_hardlinks_are_not_recreated_while_qb_is_still_seeding(self):
        linked = self.enable_realtime_source()
        self.sync()
        media_id = "qb:qb-main:abc"
        result = actions.MediaActionService(self.store).execute("import", [media_id])
        self.assertTrue(result["success"], result)
        target = Path(self.store.list_file_mappings("qb-main", "abc")[0]["local_hardlink_path"])
        result = actions.MediaActionService(self.store).execute("delete_both", [media_id])
        self.assertTrue(result["success"], result)
        self.assertTrue(self.source.exists())
        self.assertFalse(linked.exists())
        self.assertFalse(target.exists())
        self.assertIsNotNone(self.store.get_torrent_cleanup("qb-main", "abc"))
        self.gateway.reset_mock()
        notify = self.store.on_media_files_changed = Mock()
        for _ in range(2):
            self.assertEqual(self.sync(), "existing")
        self.gateway.recognize.assert_not_called()
        notify.assert_not_called()
        self.assertFalse(linked.exists())
        self.assertIsNone(self.store.get_media_item(media_id))
        with self.store.connection() as connection:
            audit = connection.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
        self.assertEqual(sum(row["action"] == "realtime_hardlink_blocked" for row in audit), 1)
        receipt = next(json.loads(row["details_json"]) for row in audit
                       if row["action"] == "media_cleanup_succeeded"
                       and json.loads(row["details_json"])["operation"] == "delete_both")
        self.assertEqual(receipt["result"]["sources_deleted"], 1)
        self.assertEqual(receipt["files"][0]["current_source_path"], str(linked))
        self.assertEqual(receipt["files"][0]["qb_source_path"], str(self.source.resolve()))

    def test_archived_history_keeps_completion_and_prevents_card_resurrection(self):
        linked = self.enable_realtime_source()
        self.sync()
        self.store.archive_rss_history_for_torrent("qb-main", "abc")
        history = self.store.latest_rss_history_for_torrent("qb-main", "abc", include_archived=True)
        self.assertTrue(history["payload"]["completion_processed"])
        self.assertTrue(history["payload"]["imported_to_library"])
        self.assertEqual(history["payload"]["realtime_hardlink"]["state"], "linked")
        self.assertNotIn("files", history["payload"]["realtime_hardlink"])
        self.store.delete_media_item("qb:qb-main:abc")
        linked.unlink()
        self.gateway.reset_mock()
        self.assertEqual(self.sync(), "existing")
        self.gateway.recognize.assert_not_called()
        self.assertFalse(linked.exists())
        self.assertIsNone(self.store.get_media_item("qb:qb-main:abc"))

    def test_existing_hr_cleanup_receipts_migrate_without_recreating_files(self):
        linked = self.enable_realtime_source()
        self.store.upsert_hr_torrent({
            "task_id": "rss-task", "downloader_id": "qb-main", "info_hash": "abc",
            "torrent_id": "42", "downstream_state": "cleaned_after_inventory",
            "details": {"downstream_cleanup": {"completed_at": "2026-11-20T04:07:32+00:00"}},
        })
        with self.store.write_connection() as connection:
            connection.execute("DELETE FROM schema_migrations WHERE version = 15")
            connection.execute("DROP TABLE torrent_cleanup_states")
        self.store.initialize()
        receipt = self.store.get_torrent_cleanup("qb-main", "abc")
        self.assertEqual(receipt["cleaned_at"], "2026-11-20T04:07:32+00:00")
        self.assertEqual(self.sync(), "existing")
        self.gateway.recognize.assert_not_called()
        self.assertFalse(linked.exists())

    def test_cleanup_and_sync_for_same_torrent_cannot_interleave(self):
        linked = self.enable_realtime_source()
        self.sync()
        service = actions.MediaActionService(self.store)
        deleting = threading.Event()
        release = threading.Event()
        sync_started = threading.Event()
        sync_done = threading.Event()
        original = service._unlink_sources
        results = []

        def blocked_unlink(*args, **kwargs):
            deleting.set()
            self.assertTrue(release.wait(3))
            return original(*args, **kwargs)

        def sync_again():
            sync_started.set()
            results.append(self.sync())
            sync_done.set()

        with patch.object(service, "_unlink_sources", side_effect=blocked_unlink):
            deletion = threading.Thread(target=lambda: results.append(
                service.execute("delete_source", ["qb:qb-main:abc"])))
            deletion.start()
            self.assertTrue(deleting.wait(3))
            sync = threading.Thread(target=sync_again)
            sync.start()
            self.assertTrue(sync_started.wait(3))
            try:
                self.assertFalse(sync_done.wait(0.1))
            finally:
                release.set()
                deletion.join(5)
                sync.join(5)
        self.assertFalse(deletion.is_alive())
        self.assertFalse(sync.is_alive())
        self.assertTrue(results[0]["success"], results)
        self.assertEqual(results[1], "existing")
        self.assertFalse(linked.exists())
        self.assertTrue(self.source.exists())

    def test_downloading_card_waits_for_completion_before_preparing_hashes(self):
        notify = Mock()
        self.store.on_media_files_changed = notify
        self.raw.update(progress=0.5, state="downloading")
        self.gateway.list_torrent_files.side_effect = None
        self.gateway.list_torrent_files.return_value = [{
            "index": 0, "name": self.source.name, "size": self.source.stat().st_size,
        }]
        self.sync()
        notify.assert_not_called()
        self.assertEqual(self.store.hash_candidate_ids(), [])
        self.raw.update(progress=1.0, state="uploading")
        self.sync()
        notify.assert_called_once_with("qb:qb-main:abc")
        self.assertEqual(self.store.initial_hash_paths("qb:qb-main:abc"), [str(self.source.resolve())])

    def test_failed_labels_survive_qb_completion_archiving_and_refresh(self):
        labels = {"requested": True, "status": "failed", "site_kind": "hdsky",
                  "reason": "站内搜索没有找到种子详情结果"}
        self.history["payload"]["site_labels"] = labels
        self.store.upsert_rss_history(self.history)
        self.raw["progress"] = 0.5
        self.raw["state"] = "downloading"
        self.gateway.list_torrent_files.side_effect = None
        self.gateway.list_torrent_files.return_value = [{
            "index": 0, "name": self.source.name, "size": self.source.stat().st_size,
        }]
        self.sync()
        self.assertEqual(
            self.store.get_torrent_snapshot("qb-main", "abc")["details"]["site_labels"],
            labels,
        )
        self.store.archive_rss_history_for_torrent("qb-main", "abc")
        self.sync()
        self.assertEqual(
            self.store.get_torrent_snapshot("qb-main", "abc")["details"]["site_labels"],
            labels,
        )
        self.raw.update(progress=1.0, state="uploading")
        self.sync()
        self.assertEqual(
            self.store.get_media_item("qb:qb-main:abc")["details"]["site_labels"], labels,
        )
        self.store.archive_rss_history_for_torrent("qb-main", "abc")
        self.sync()
        self.assertEqual(
            self.store.get_media_item("qb:qb-main:abc")["details"]["site_labels"], labels,
        )
        self.service.refresh_media_from_saved_files("qb:qb-main:abc")
        self.assertEqual(
            self.store.get_media_item("qb:qb-main:abc")["details"]["site_labels"], labels,
        )
        for status in ("not_matched", "matched"):
            with self.subTest(status=status):
                new_labels = {"requested": True, "status": status, "reason": ""}
                self.history["payload"]["site_labels"] = new_labels
                self.store.upsert_rss_history(self.history)
                self.sync()
                self.assertEqual(
                    self.store.get_media_item("qb:qb-main:abc")["details"]["site_labels"],
                    new_labels,
                )

    def test_import_repairs_old_single_file_mapping_from_saved_content_path(self):
        self.sync()
        card = self.store.get_media_item("qb:qb-main:abc")
        mappings = self.store.list_file_mappings("qb-main", "abc")
        mappings[0]["current_source_path"] = str(self.root / "downloads" / self.source.name)
        self.store.replace_file_mappings("qb-main", "abc", mappings)
        card["details"]["file_mappings"] = mappings
        self.store.upsert_media_item(card)
        self.store.finish_hash_preparation(card["id"])
        self.assertEqual(self.store.get_file_sha1(database.file_identity(self.source)[2]), "")
        result = actions.MediaActionService(self.store).prepare_monitored_import(card["id"])
        saved = self.store.list_file_mappings("qb-main", "abc")[0]
        self.assertEqual(Path(saved["current_source_path"]), self.source.resolve())
        self.assertTrue(self.source.samefile(saved["local_hardlink_path"]))
        self.assertEqual(result["state"], "importing")
        cache = hashes.FileHashCache(self.store, threading.Event(), Mock())
        self.assertEqual(
            cache.ensure(saved["local_hardlink_path"]),
            hashlib.sha1(b"completed-movie").hexdigest(),
        )

    def test_content_file_wins_over_save_directory(self):
        self.assertEqual(
            qb_sync.resolve_current_source_path(
                {"save_path": "/downloads", "content_path": "/downloads/Movie/Movie.mkv"},
                "Movie.mkv",
            ),
            "/downloads/Movie/Movie.mkv",
        )

    def enable_realtime_source(self):
        task = self.store.list_all_rss_tasks()[0]
        config = task["config"]
        config.update({
            "realtime_hardlink_enabled": True,
            "realtime_source_root": str(self.root / "downloads"),
            "realtime_link_root": str(self.root / "download-links"),
        })
        with self.store.write_connection() as connection:
            connection.execute(
                "UPDATE rss_tasks SET config_json = ? WHERE id = ?",
                (json.dumps(config), "rss-task"),
            )
        self.history["detail_url_masked"] = "https://example.invalid/details.php?id=42"
        self.store.upsert_rss_history(self.history)
        return (self.root / "download-links" / self.source.relative_to(self.root / "downloads")).resolve()

    def assert_realtime_source(self, linked):
        card = self.store.get_media_item("qb:qb-main:abc")
        self.assertEqual(card["details"]["realtime_hardlink"]["state"], "linked")
        self.assertEqual(card["details"]["source_identity"]["kind"], "realtime_hardlink")
        self.assertEqual(Path(card["source_path"]), linked)
        mapping = self.store.list_file_mappings("qb-main", "abc")[0]
        self.assertEqual(Path(mapping["current_source_path"]), linked)
        self.assertEqual(mapping["details"]["qb_source_path"], str(self.source.resolve()))
        self.assertEqual(
            card["details"]["rss_source"]["detail_url_masked"],
            "https://example.invalid/details.php?id=42",
        )
        self.assertTrue(os.path.samefile(self.source, linked))
        return card

    def lose_realtime_metadata(self):
        card = self.store.get_media_item("qb:qb-main:abc")
        card["source_path"] = str(self.source)
        card["details"].pop("realtime_hardlink")
        card["details"]["source_identity"] = {
            "kind": "qb_download", "source_path": str(self.source),
        }
        mappings = self.store.list_file_mappings("qb-main", "abc")
        for row in mappings:
            row["current_source_path"] = str(self.source)
            row["details"].pop("qb_source_path", None)
            row["details"].pop("realtime_hardlink_path", None)
        card["details"]["file_mappings"] = mappings
        card["failure_code"] = "pending_import_failed"
        card["failure_message"] = actions.REALTIME_SOURCE_REQUIRED
        self.store.replace_file_mappings("qb-main", "abc", mappings)
        self.store.upsert_media_item(card)
        return card

    def test_manual_identification_and_qb_refresh_keep_completed_hardlink_and_sha1(self):
        linked = self.enable_realtime_source()
        meta, media = self.gateway.recognize.return_value
        for initial_state in ("unidentified", "identified"):
            with self.subTest(initial_state=initial_state):
                self.gateway.recognize.return_value = (
                    meta, None if initial_state == "unidentified" else media,
                )
                self.sync()
                cache = hashes.FileHashCache(self.store, threading.Event(), Mock())
                expected_sha1 = cache.ensure(linked)
                self.store.finish_hash_preparation("qb:qb-main:abc")
                notify = self.store.on_media_files_changed = Mock()
                self.gateway.recognize.return_value = (meta, media)
                with patch.object(qb_sync, "create_realtime_hardlinks",
                                  side_effect=AssertionError("must reuse completed links")):
                    self.service._sync_one(
                        downloader=self.downloader, raw=self.raw, force_recognition=True,
                        manual_override={"media_type": "movie", "tmdb_id": 42},
                        manual_labels={"manual_override": True, "mandarin": False, "effects": False},
                    )
                    self.assert_realtime_source(linked)
                    self.sync()
                    self.assert_realtime_source(linked)
                with patch.object(hashes.hashlib, "sha1", side_effect=AssertionError("must reuse SHA1")):
                    self.assertEqual(cache.ensure(linked), expected_sha1)
                self.assertEqual(self.store.hash_candidate_ids(), [])
                notify.assert_not_called()

    def test_saved_manual_identification_and_refresh_preserve_realtime_source(self):
        linked = self.enable_realtime_source()
        self.sync()
        for override in ({"media_type": "movie", "tmdb_id": 43}, None):
            self.service.refresh_media_from_saved_files(
                "qb:qb-main:abc", manual_override=override,
            )
            self.assert_realtime_source(linked)

    def test_saved_manual_identification_restores_previously_lost_realtime_metadata(self):
        linked = self.enable_realtime_source()
        self.sync()
        self.lose_realtime_metadata()
        self.service.refresh_media_from_saved_files(
            "qb:qb-main:abc", manual_override={"media_type": "movie", "tmdb_id": 42},
        )
        card = self.assert_realtime_source(linked)
        self.assertEqual(card["failure_message"], "")

    def test_local_label_rename_updates_persisted_realtime_targets_for_later_qb_refresh(self):
        linked = self.enable_realtime_source()
        self.sync()
        cache = hashes.FileHashCache(self.store, threading.Event(), Mock())
        expected_sha1 = cache.ensure(linked)
        refreshed = self.service.refresh_media_from_saved_files(
            "qb:qb-main:abc",
            manual_override={"media_type": "movie", "tmdb_id": 42},
            manual_labels={"mandarin": True, "effects": True},
        )
        renamed = Path(refreshed["source_path"])
        self.assertNotEqual(renamed, linked)
        self.assertTrue(renamed.samefile(self.source))
        record = refreshed["details"]["realtime_hardlink"]
        self.assertEqual(record["content_path"], str(renamed))
        self.assertEqual(record["files"][0]["target"], str(renamed))
        mapping = self.store.list_file_mappings("qb-main", "abc")[0]
        self.assertEqual(mapping["details"]["realtime_hardlink_path"], str(renamed))
        self.history = self.store.latest_rss_history_for_torrent("qb-main", "abc")
        self.assertEqual(self.history["payload"]["realtime_hardlink"]["files"][0]["target"], str(renamed))
        self.sync()
        card = self.store.get_media_item("qb:qb-main:abc")
        self.assertEqual(card["source_path"], str(renamed))
        with patch.object(hashes.hashlib, "sha1", side_effect=AssertionError("must reuse SHA1")):
            self.assertEqual(cache.ensure(renamed), expected_sha1)

    def test_multifile_realtime_refresh_preserves_each_source_and_missing_file_blocks_all_recovery(self):
        self.enable_realtime_source()
        other = self.source.with_name("Other.mkv")
        other.write_bytes(b"episode-two")
        self.raw["content_path"] = str(self.source.parent)
        self.raw["size"] += other.stat().st_size
        self.sync()
        self.sync()
        card = self.store.get_media_item("qb:qb-main:abc")
        mappings = self.store.list_file_mappings("qb-main", "abc")
        self.assertEqual(len(mappings), 2)
        for mapping in mappings:
            self.assertTrue(Path(mapping["current_source_path"]).samefile(mapping["details"]["qb_source_path"]))
        card["details"].pop("realtime_hardlink")
        card["details"]["source_identity"]["kind"] = "qb_download"
        for mapping in mappings:
            mapping["current_source_path"] = mapping["details"]["qb_source_path"]
        self.store.replace_file_mappings("qb-main", "abc", mappings)
        self.store.upsert_media_item(card)
        history = self.store.latest_rss_history_for_torrent("qb-main", "abc")
        Path(history["payload"]["realtime_hardlink"]["files"][0]["target"]).unlink()
        before = self.store.list_file_mappings("qb-main", "abc", media_id=card["id"])
        with self.assertRaises(actions.MediaActionError):
            actions.MediaActionService(self.store).prepare_monitored_import(card["id"])
        self.assertEqual(
            self.store.list_file_mappings("qb-main", "abc", media_id=card["id"]),
            before,
        )
        self.assertTrue(other.exists())
        self.assertTrue(self.source.exists())

    def test_queue_and_import_recover_lost_realtime_source_without_identification_or_hashing(self):
        linked = self.enable_realtime_source()
        self.sync()
        self.store.finish_hash_preparation("qb:qb-main:abc")
        notify = self.store.on_media_files_changed = Mock()
        for mode in ("queue_import", "import"):
            with self.subTest(mode=mode):
                self.lose_realtime_metadata()
                self.gateway.reset_mock()
                if mode == "queue_import":
                    result = actions.MediaActionService(self.store).execute(mode, ["qb:qb-main:abc"])
                    self.assertTrue(result["success"])
                else:
                    result = actions.MediaActionService(self.store).prepare_monitored_import("qb:qb-main:abc")
                    self.assertEqual(result["state"], "importing")
                self.assert_realtime_source(linked)
                self.gateway.recognize.assert_not_called()
                self.gateway.recognize_manual.assert_not_called()
        notify.assert_not_called()

    def test_realtime_recovery_uses_recorded_link_after_qb_original_removed(self):
        linked = self.enable_realtime_source()
        self.sync()
        self.lose_realtime_metadata()
        self.source.unlink()
        result = actions.MediaActionService(self.store).prepare_monitored_import("qb:qb-main:abc")
        self.assertEqual(result["state"], "importing")
        card = self.store.get_media_item("qb:qb-main:abc")
        self.assertEqual(card["source_path"], str(linked))
        self.assertFalse(self.source.exists())
        self.assertTrue(linked.is_file())

    def test_realtime_recovery_rejects_replaced_same_size_target_without_writes(self):
        linked = self.enable_realtime_source()
        self.sync()
        before = self.lose_realtime_metadata()
        mappings = self.store.list_file_mappings("qb-main", "abc")
        linked.unlink()
        linked.write_bytes(b"x" * self.source.stat().st_size)
        with self.assertRaisesRegex(actions.MediaActionError, "已不再指向"):
            actions.MediaActionService(self.store).prepare_monitored_import("qb:qb-main:abc")
        self.assertEqual(self.store.get_media_item("qb:qb-main:abc"), before)
        self.assertEqual(self.store.list_file_mappings("qb-main", "abc"), mappings)
        self.assertEqual(self.source.read_bytes(), b"completed-movie")

    def test_realtime_recovery_rejects_missing_target_and_missing_success_record(self):
        linked = self.enable_realtime_source()
        self.sync()
        before = self.lose_realtime_metadata()
        linked.unlink()
        with self.assertRaisesRegex(actions.MediaActionError, "核验失败"):
            actions.MediaActionService(self.store).prepare_monitored_import("qb:qb-main:abc")
        self.assertEqual(self.store.get_media_item("qb:qb-main:abc"), before)
        history = self.store.latest_rss_history_for_torrent("qb-main", "abc")
        history["payload"].pop("realtime_hardlink")
        self.store.upsert_rss_history(history)
        with self.assertRaisesRegex(actions.MediaActionError, "实时硬链接尚未成功"):
            actions.MediaActionService(self.store).prepare_monitored_import("qb:qb-main:abc")

    def test_realtime_recovery_rejects_incomplete_duplicate_and_outside_root_records(self):
        linked = self.enable_realtime_source()
        self.sync()
        record = self.store.latest_rss_history_for_torrent("qb-main", "abc")["payload"]["realtime_hardlink"]
        mappings = self.store.list_file_mappings("qb-main", "abc")
        from copy import deepcopy
        for kind in ("missing_index", "duplicate_index", "outside_root", "wrong_size"):
            with self.subTest(kind=kind):
                bad_record = deepcopy(record)
                bad_mappings = deepcopy(mappings)
                if kind == "missing_index":
                    bad_record["files"][0]["file_index"] = 55
                elif kind == "duplicate_index":
                    bad_record["files"].append(deepcopy(bad_record["files"][0]))
                elif kind == "outside_root":
                    bad_record["files"][0]["target"] = str(self.source)
                else:
                    bad_mappings[0]["file_size"] += 1
                with self.assertRaises((ValueError, OSError)):
                    qb_sync.reuse_realtime_hardlinks(bad_mappings, bad_record)
        self.assertTrue(self.source.samefile(linked))


if __name__ == "__main__":
    unittest.main()
