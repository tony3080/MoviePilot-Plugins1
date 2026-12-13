"""Saved SHA1 card badges without media reads or additional hash work."""

import hashlib
import os
import threading
import unittest
from unittest.mock import Mock, patch

from tests import test_rssallinone_completed_sources as completed

database, hashes = completed.database, completed.hashes


class HashStatusTest(unittest.TestCase):
    def setUp(self):
        completed.CompletedSourceTest.setUp(self)
        completed.CompletedSourceTest.sync(self)
        self.media_id = "qb:qb-main:abc"
        self.cache = hashes.FileHashCache(self.store, threading.Event(), Mock())

    def status(self):
        return self.store.list_media()["items"][0]["details"]["sha1_status"]

    def test_success_is_immediate_and_list_queries_never_read_media(self):
        self.assertEqual(self.status()["state"], "pending")
        self.cache.ensure(self.source)
        with patch.object(database, "file_identity", side_effect=AssertionError("no disk reads")):
            status = self.status()
        self.assertEqual(status["state"], "ready")
        self.assertEqual((status["completed"], status["total"]), (1, 1))

    def test_failed_hash_is_persisted_and_successful_retry_clears_error(self):
        with patch.object(hashes.hashlib, "sha1", side_effect=OSError("disk read error")):
            with self.assertRaisesRegex(OSError, "disk read error"):
                self.cache.ensure(self.source)
        self.store.initialize()
        self.assertEqual(self.status()["state"], "failed")
        self.assertIn("disk read error", self.status()["error"])
        self.cache.ensure(self.source)
        self.assertEqual(self.status()["state"], "ready")
        self.assertEqual(self.status()["error"], "")

    def test_stopping_hash_work_does_not_mark_failure(self):
        self.cache.stop.set()
        with self.assertRaisesRegex(RuntimeError, "停止"):
            self.cache.ensure(self.source)
        self.assertEqual(self.status()["state"], "pending")

    def test_hardlink_and_rename_bind_to_saved_identity_without_rehashing(self):
        sha1 = self.cache.ensure(self.source)
        linked = self.source.with_name("linked.mkv")
        os.link(self.source, linked)
        renamed = linked.with_name("renamed.mkv")
        linked.rename(renamed)
        mappings = self.store.list_file_mappings("qb-main", "abc")
        mappings[0]["current_source_path"] = str(renamed)
        self.store.replace_file_mappings("qb-main", "abc", mappings)
        self.assertEqual(self.status()["state"], "ready")
        with patch.object(hashes.hashlib, "sha1", side_effect=AssertionError("must reuse")):
            self.assertEqual(self.cache.ensure(renamed), sha1)

    def test_replaced_file_does_not_inherit_old_success_or_failure(self):
        self.cache.ensure(self.source)
        self.source.write_bytes(b"different contents")
        mappings = self.store.list_file_mappings("qb-main", "abc")
        self.store.replace_file_mappings("qb-main", "abc", mappings)
        self.assertEqual(self.status()["state"], "pending")
        self.store.save_file_hash_error(self.source, "old failure")
        self.source.write_bytes(b"new replacement with different size")
        self.store.replace_file_mappings("qb-main", "abc", mappings)
        self.assertEqual(self.status()["state"], "pending")
        self.assertEqual(self.status()["error"], "")

    def test_only_missing_episodes_are_required_and_partial_work_stays_gray(self):
        mappings = self.store.list_file_mappings("qb-main", "abc")
        other = self.source.with_name("second.mkv")
        other.write_bytes(b"episode two")
        third = self.source.with_name("third.mkv")
        third.write_bytes(b"episode three")
        mappings.extend([
            {**mappings[0], "file_index": 1, "current_source_path": str(other)},
            {**mappings[0], "file_index": 2, "current_source_path": str(third),
             "inventory_exists": True},
        ])
        self.store.replace_file_mappings("qb-main", "abc", mappings)
        self.cache.ensure(self.source)
        self.assertEqual(self.status()["state"], "pending")
        self.assertEqual((self.status()["completed"], self.status()["total"]), (1, 2))
        self.assertEqual(self.status()["skipped"], 1)
        self.cache.ensure(other)
        self.assertEqual(self.status()["state"], "ready")
        self.store.save_file_hash_error(other, "ignored stale error")
        self.assertEqual(self.status()["state"], "ready")

    def test_migration_reuses_old_hash_and_binds_old_hardlinks_in_metadata_backfill(self):
        linked = self.source.with_name("old-link.mkv")
        os.link(self.source, linked)
        key = database.file_identity(self.source)[2]
        mappings = self.store.list_file_mappings("qb-main", "abc")
        mappings[0]["current_source_path"] = str(linked)
        self.store.replace_file_mappings("qb-main", "abc", mappings)
        with self.store.write_connection() as connection:
            connection.execute("DROP TABLE file_hash_paths")
            connection.execute(
                "INSERT INTO file_hashes VALUES (?, ?, ?, ?, ?)",
                (key, hashlib.sha1(self.source.read_bytes()).hexdigest(), str(self.source),
                 self.source.stat().st_size, database.utc_now()),
            )
        self.store.initialize()
        # Older card details may predate the final file mapping.
        card = self.store.get_media_item(self.media_id)
        card["details"]["file_mappings"] = mappings
        self.store.upsert_media_item(card)
        with patch.object(hashes.hashlib, "sha1", side_effect=AssertionError("no hashing")):
            self.store.backfill_file_sources(threading.Event())
        self.assertEqual(self.status()["state"], "ready")
        self.assertEqual(self.store.hash_candidate_ids(), [self.media_id])

    def test_qb_cards_use_same_saved_status_and_unknown_cards_stay_gray(self):
        self.cache.ensure(self.source)
        self.store.upsert_torrent_snapshot({
            "downloader_id": "qb-main", "info_hash": "abc", "media_id": self.media_id,
            "name": "Movie", "details": {}, "last_seen_at": database.utc_now(),
            "state": "uploading", "category": "movie", "content_path": str(self.source),
            "progress": 1, "size": self.source.stat().st_size, "source_url_masked": "",
            "present": 1, "recognition_state": "identified", "inventory_state": "missing",
            "media_title": "Movie", "media_type": "movie", "media_year": "2024",
            "poster": "", "recognition_error": "", "updated_at": database.utc_now(),
        })
        self.assertEqual(
            self.store.list_torrents()["items"][0]["details"]["sha1_status"]["state"], "ready",
        )
        self.store.decorate_hash_status([unknown := {"name": "Still downloading", "details": {}}])
        self.assertEqual(unknown["details"]["sha1_status"]["state"], "pending")

    def test_manual_hash_uses_current_mappings_even_when_initial_queue_is_finished(self):
        self.store.finish_hash_preparation(self.media_id)
        self.store.media_analysis = Mock(enabled=True)
        progress = Mock()
        result = self.cache.prepare_manual(self.media_id, progress)
        self.assertEqual((result["total"], result["succeeded"], result["failed"]), (1, 1, 0))
        self.assertEqual(self.status()["state"], "ready")
        self.assertEqual(self.store.initial_hash_paths(self.media_id), [])
        self.store.media_analysis.precompute_file.assert_not_called()
        self.store.media_analysis.finish_precompute.assert_not_called()
        progress.assert_called_once()
        with patch.object(hashes.hashlib, "sha1", side_effect=AssertionError("must reuse")):
            self.assertEqual(self.cache.prepare_manual(self.media_id)["succeeded"], 1)

    def test_manual_hash_skips_inventory_and_keeps_other_version_cards_out(self):
        first = self.store.list_file_mappings("qb-main", "abc")[0]
        existing = self.source.with_name("existing.mkv")
        other_version = self.source.with_name("other-version.mkv")
        self.store.replace_file_mappings("qb-main", "abc", [
            first,
            {**first, "file_index": 1, "current_source_path": str(existing), "inventory_exists": True},
            {**first, "file_index": 2, "current_source_path": str(other_version), "media_id": "other"},
        ])
        result = self.cache.prepare_manual(self.media_id)
        self.assertEqual((result["total"], result["succeeded"], result["skipped"]), (1, 1, 1))
        self.assertEqual(self.status()["state"], "ready")

    def test_manual_hash_continues_after_error_and_retries_only_missing_hashes(self):
        first = self.store.list_file_mappings("qb-main", "abc")[0]
        missing = self.source.with_name("missing.mkv")
        third = self.source.with_name("third.mkv")
        third.write_bytes(b"third")
        self.store.replace_file_mappings("qb-main", "abc", [
            first,
            {**first, "file_index": 1, "current_source_path": str(missing)},
            {**first, "file_index": 2, "current_source_path": str(third)},
        ])
        result = self.cache.prepare_manual(self.media_id)
        self.assertEqual((result["succeeded"], result["failed"]), (2, 1))
        self.assertEqual(self.status()["state"], "failed")
        self.assertEqual(self.status()["completed"], 2)
        missing.write_bytes(b"recovered")
        with patch.object(hashes.hashlib, "sha1", wraps=hashlib.sha1) as digest:
            result = self.cache.prepare_manual(self.media_id)
        self.assertEqual(digest.call_count, 1)
        self.assertEqual((result["succeeded"], result["failed"]), (3, 0))
        self.assertEqual(self.status()["state"], "ready")

    def test_manual_hash_stops_without_setting_a_file_error(self):
        self.cache.stop.set()
        with self.assertRaisesRegex(RuntimeError, "停止"):
            self.cache.prepare_manual(self.media_id)
        self.assertEqual(self.status()["state"], "pending")

    def test_manual_hash_refuses_importing_or_missing_mappings(self):
        item = self.store.get_media_item(self.media_id)
        item["state"] = "importing"
        self.store.upsert_media_item(item)
        with self.assertRaisesRegex(ValueError, "正在入库"):
            self.cache.prepare_manual(self.media_id)
        item["state"] = "identified"
        self.store.upsert_media_item(item)
        self.store.replace_file_mappings("qb-main", "abc", [], media_id=self.media_id)
        with self.assertRaisesRegex(ValueError, "文件映射"):
            self.cache.prepare_manual(self.media_id)

    def test_manual_hash_uses_shared_reader_lock(self):
        started = threading.Event()
        finished = threading.Event()
        errors = []
        def calculate():
            started.set()
            try:
                self.cache.prepare_manual(self.media_id)
            except Exception as error:
                errors.append(error)
            finally:
                finished.set()
        with self.cache._read_lock:
            thread = threading.Thread(target=calculate)
            thread.start()
            self.assertTrue(started.wait(2))
            self.assertFalse(finished.wait(0.05))
            self.assertEqual(self.status()["state"], "pending")
        thread.join(3)
        self.assertTrue(finished.is_set())
        self.assertEqual(errors, [])
        self.assertEqual(self.status()["state"], "ready")
