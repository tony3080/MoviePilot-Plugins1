"""Episode count hints use saved card files and the exact recognized season."""

import copy
import tempfile
import unittest
from pathlib import Path

from test_rssallinone_card_lists import database, media_record, views
from test_rssallinone_task_controls import plugin_host


class EpisodeCheckTest(unittest.TestCase):
    def card(self, count=30):
        item = media_record(1)
        item["season"] = 2
        item["details"]["inventory_plan"]["expected_files"] = [{} for _ in range(count)]
        item["details"]["media"].update({
            "number_of_episodes": 60,
            "season_info": [
                {"season_number": 1, "episode_count": 28},
                {"season_number": 2, "episode_count": 30},
                {"season_number": 0, "episode_count": 2},
            ],
        })
        return item

    def test_exact_current_season_and_raw_card_file_count(self):
        item = self.card()
        before = copy.deepcopy(item)
        result = views.episode_check(item)
        self.assertEqual(result, {
            "state": "match", "local_count": 30, "tmdb_count": 30, "season": 2,
        })
        self.assertEqual(item, before)
        item["details"]["inventory_plan"]["expected_files"].append({})
        self.assertEqual(views.episode_check(item)["state"], "mismatch")
        item["season"] = 1
        self.assertEqual(views.episode_check(item)["tmdb_count"], 28)
        item["season"] = 0
        self.assertEqual(views.episode_check(item)["tmdb_count"], 2)

    def test_missing_season_and_invalid_counts_do_not_use_series_total(self):
        for season_info in ([], None, [{"season_number": 1, "episode_count": 30}]):
            item = self.card()
            item["details"]["media"]["season_info"] = season_info
            self.assertEqual(views.episode_check(item)["state"], "unknown")
            self.assertIsNone(views.episode_check(item)["tmdb_count"])
        for value in (None, 0, -1, True, 3.5, "", "bad"):
            item = self.card()
            item["details"]["media"]["season_info"][1]["episode_count"] = value
            self.assertEqual(views.episode_check(item)["state"], "unknown", value)
        item = self.card()
        item["season"] = "2"
        item["details"]["media"]["season_info"][1]["episode_count"] = "30"
        self.assertEqual(views.episode_check(item)["state"], "match")

    def test_movie_unidentified_and_unknown_local_count_are_neutral(self):
        for field, value in (("media_type", "movie"), ("state", "unidentified"),
                             ("recognition_state", "unidentified"), ("season", None)):
            item = self.card()
            item[field] = value
            self.assertEqual(views.episode_check(item)["state"], "unknown")
        item = self.card(0)
        self.assertEqual(views.episode_check(item)["state"], "unknown")
        del item["details"]["inventory_plan"]
        del item["details"]["source_files"]
        self.assertIsNone(views.episode_check(item)["local_count"])

    def test_source_fallback_and_compact_output_remain_current(self):
        item = self.card(30)
        del item["details"]["inventory_plan"]
        self.assertEqual(views.episode_check(item)["local_count"], 50)
        item["details"]["source_files"] = ["/source/E01.mkv"]
        self.assertEqual(views.compact_card(item)["episode_check"]["local_count"], 1)
        self.assertEqual(views.compact_card(item)["episode_check"]["state"], "mismatch")


class EpisodeCheckApiTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = database.SQLiteStore(Path(directory.name) / "state.db")
        self.store.initialize()

    def test_both_card_apis_expose_same_hint_without_mutating_saved_data(self):
        item = EpisodeCheckTest().card()
        self.store.upsert_media_item(item)
        self.store.upsert_torrent_snapshot({
            "downloader_id": "QB", "info_hash": "count-check", "name": "Show",
            "state": "downloading", "category": "Series", "content_path": "/source/Show",
            "progress": 0.5, "size": 4096, "source_url_masked": "", "media_title": "Show",
            "media_year": "2026", "poster": "", "recognition_error": "",
            "last_seen_at": database.utc_now(), "updated_at": database.utc_now(),
            "present": 1, "media_type": "tv", "season": 2,
            "recognition_state": "identified", "inventory_state": "missing",
            "details": item["details"],
        })
        before_media = self.store.get_media_item(item["id"])
        before_qb = self.store.get_torrent_snapshot("QB", "count-check")
        with plugin_host(self.store) as plugin:
            for compact in (False, True):
                for result in (
                    plugin.api_media(compact=compact),
                    plugin.api_torrents(compact=compact),
                ):
                    self.assertEqual(result["items"][0]["episode_check"], {
                        "state": "match", "local_count": 30, "tmdb_count": 30, "season": 2,
                    })
        self.assertEqual(self.store.get_media_item(item["id"]), before_media)
        self.assertEqual(self.store.get_torrent_snapshot("QB", "count-check"), before_qb)
