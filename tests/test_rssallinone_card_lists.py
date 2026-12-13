"""Compact card API compatibility, pagination and persisted operation data."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from test_rssallinone_framework import database, load_module
from test_rssallinone_task_controls import plugin_host

views = load_module("rssallinone_list_views", "list_views.py")


def media_record(index, *, state="identified", task="task-a"):
    files = [{
        "path": f"/source/Show/E{episode}.mkv",
        "recognition": {
            "resource_tokens": ["1080p", "REMUX"],
            "customization": "REMUX@U版" if episode % 2 else "国配",
            "apply_words": ["large recognition data"] * 50,
        },
    } for episode in range(1, 51)]
    return {
        "id": f"card-{index:03}", "state": state,
        "title": f"Show {index:03}", "source_name": f"Show.{index:03}.mkv",
        "source_path": "/source/Show", "media_type": "tv",
        "downloader_id": "QB", "info_hash": f"hash-{index:03}",
        "tmdb_id": 123, "season": 4, "category": "Series",
        "target_name": "Show/Season 4/E01.mkv",
        "failure_message": "diagnostic failure", "rolled_back": False,
        "details": {
            "inventory_plan": {"expected_directory": "Show (2026)", "expected_files": files},
            "path_plan": {
                "category": "Series",
                "inventory_files": [{"path": "/library/Show/E01.strm"}],
            },
            "inventory": {
                "folder": {"status": "exists", "files": files},
                "total_files": 50, "exists_count": 4, "missing_count": 46,
                "refreshed_at": "2026-10-29", "refresh_mode": "saved_file_mappings",
                "files": files,
            },
            "source_files": [file["path"] for file in files],
            "media": {"poster_path": "/poster.jpg", "overview": "large" * 1000},
            "manual_override": {"media_type": "tv", "tmdb_id": 123, "season": 4, "category": "Series"},
            "automatic_category": "TV",
            "site_labels": {"status": "failed", "reason": "label warning", "mandarin": True, "effects": True},
            "manual_labels": {"mandarin": False, "effects": False},
            "import_control": {"task_id": task, "import_enabled": False},
            "rss_source": {"detail_url_masked": "https://tracker.test/details.php?id=123"},
            "torrent": {"size": 1024**3, "files": files},
            "version_count": 2,
        },
    }


class CardListsTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = database.SQLiteStore(Path(self.directory.name) / "state.db")
        self.store.initialize()

    def test_compact_projection_keeps_card_and_edit_fields_without_mutation(self):
        original = media_record(1)
        before = copy.deepcopy(original)
        card = views.compact_card(original)
        self.assertEqual(original, before)
        self.assertEqual(card["id"], original["id"])
        self.assertEqual(card["failure_message"], "diagnostic failure")
        self.assertEqual(card["season"], 4)
        self.assertEqual(card["card_summary"]["resource_tokens"], ["1080p", "REMUX"])
        self.assertEqual(card["card_summary"]["customizations"], ["REMUX@U版", "国配"])
        self.assertEqual(card["card_summary"]["expected_directory"], "Show (2026)")
        self.assertEqual(card["card_summary"]["target_name"], "/library/Show/E01.strm")
        for key in ("manual_override", "site_labels", "manual_labels", "import_control", "rss_source"):
            self.assertEqual(card["details"][key], original["details"][key])
        self.assertEqual(card["details"]["inventory"]["folder"], {"status": "exists"})
        self.assertEqual(card["details"]["inventory"]["exists_count"], 4)
        self.assertEqual(card["details"]["inventory"]["refresh_mode"], "saved_file_mappings")
        self.assertEqual(card["details"]["torrent"]["size"], 1024**3)
        self.assertEqual(card["details"]["media"]["poster_path"], "/poster.jpg")
        self.assertNotIn("inventory_plan", card["details"])
        self.assertNotIn("source_files", card["details"])
        self.assertLess(len(json.dumps(card)), len(json.dumps(original)) * 0.05)

    def test_missing_optional_data_and_duplicate_tags_are_supported(self):
        self.assertEqual(views.compact_card({"id": "old"})["details"], {})
        record = media_record(1)
        record["details"]["inventory_plan"]["expected_files"] = [
            {}, {"recognition": None}, {"recognition": {"resource_tokens": []}},
        ]
        self.assertEqual(views.compact_card(record)["card_summary"]["resource_tokens"], [])

    def test_media_api_is_opt_in_paginated_and_actions_still_read_complete_records(self):
        for index in range(65):
            self.store.upsert_media_item(media_record(index))
        self.store.upsert_media_item(media_record(80, state="existing"))
        self.store.upsert_media_item(media_record(81, task="task-b"))
        with plugin_host(self.store) as plugin:
            pages = [
                plugin.api_media(state="identified", rss_task_ids="task-a", offset=offset, limit=30, compact=True)
                for offset in (0, 30, 60)
            ]
            self.assertEqual([len(page["items"]) for page in pages], [30, 30, 5])
            self.assertEqual([page["total"] for page in pages], [65] * 3)
            self.assertEqual(pages[0]["state_counts"], {"identified": 65, "existing": 1})
            ids = [item["id"] for page in pages for item in page["items"]]
            self.assertEqual(ids, [f"card-{index:03}" for index in range(65)])
            full = plugin.api_media(state="identified", limit=1)["items"][0]
            self.assertIn("source_files", full["details"])
            self.assertNotIn("card_summary", full)
            selected_id = pages[1]["items"][0]["id"]
            complete = self.store.get_media_item(selected_id)
            self.assertEqual(len(complete["details"]["inventory_plan"]["expected_files"]), 50)
            result = plugin.api_media_action({"action": "queue_import", "media_ids": [selected_id]})
            self.assertTrue(result["success"], result)
            queued = self.store.get_media_item(selected_id)
            self.assertEqual(queued["state"], "pending")
            self.assertEqual(queued["details"]["source_files"], complete["details"]["source_files"])
            self.assertEqual(queued["details"]["manual_override"], complete["details"]["manual_override"])

    def test_qb_api_preserves_identity_counts_and_full_response_for_existing_clients(self):
        for index in range(62):
            record = media_record(index)
            self.store.upsert_torrent_snapshot({
                "downloader_id": "QB", "info_hash": record["info_hash"],
                "name": record["source_name"], "category": "managed", "size": 4096,
                "state": "downloading", "content_path": "/source/Show",
                "progress": 0.5, "present": 1, "source_url_masked": "",
                "media_type": "tv", "media_year": "2026", "poster": "",
                "recognition_error": "", "last_seen_at": database.utc_now(),
                "updated_at": database.utc_now(),
                "inventory_state": "exists" if index == 61 else "missing",
                "recognition_state": "identified", "media_title": record["title"],
                "details": record["details"],
            })
        with plugin_host(self.store) as plugin:
            page = plugin.api_torrents(downloader_id="QB", view="pending", offset=30, limit=30, compact=True)
            self.assertEqual(page["total"], 61)
            self.assertEqual(page["view_counts"], {"existing": 1, "pending": 61})
            self.assertEqual(len(page["items"]), 30)
            self.assertEqual(page["items"][0]["info_hash"], "hash-030")
            self.assertIn("card_summary", page["items"][0])
            full = plugin.api_torrents(keyword="hash-030")["items"][0]
            self.assertIn("inventory_plan", full["details"])
            self.assertNotIn("card_summary", full)
            self.assertIn("source_files", self.store.get_torrent_snapshot("QB", "hash-030")["details"])
