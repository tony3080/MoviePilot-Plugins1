"""Year warnings are pure projections of source names and current recognition."""

import copy
import unittest

from test_rssallinone_card_lists import views


class YearCheckTest(unittest.TestCase):
    def card(self, *, media_type="movie", names=None):
        return {
            "state": "identified", "media_type": media_type, "season": 2,
            "source_name": "Example.2026.1080p.mkv",
            "details": {
                "media": {"year": "2024", "season_years": {"1": "2024", "2": "2026", "0": "2023"}},
                "inventory_plan": {"expected_files": [
                    {"source_name": name} for name in (names or ["Example.2026.1080p.mkv"])
                ]},
            },
        }

    def test_movie_and_tv_use_different_years_and_do_not_modify_records(self):
        item = self.card()
        before = copy.deepcopy(item)
        self.assertEqual(views.year_check(item)["state"], "mismatch")
        self.assertEqual(item, before)
        item["media_type"] = "tv"
        self.assertEqual(views.year_check(item)["state"], "match")
        item["season"] = 1
        self.assertEqual(views.year_check(item)["state"], "mismatch")
        item["season"] = 0
        self.assertEqual(views.year_check(item)["expected_year"], "2023")

    def test_tv_does_not_use_series_premiere_as_season_fallback(self):
        item = self.card(media_type="tv")
        item["details"]["media"]["season_years"] = {}
        result = views.year_check(item)
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["expected_year"], "")

    def test_source_parser_is_conservative(self):
        for name, expected in (
            ("Example.2026.1080p.mkv", "2026"),
            ("电影 (2024) - 1080p.mkv", "2024"),
            ("Example.2024.2026.mkv", ""),
            ("1917.1080p.mkv", ""),
            ("Movie1080p.mkv", ""),
            ("Show.S01E2026.mkv", ""),
            ("Example.2026.(2026).mkv", "2026"),
            (r"C:\Downloads\Example.2026.mkv", "2026"),
        ):
            with self.subTest(name=name):
                self.assertEqual(views.filename_year(name), expected)

    def test_multi_file_aggregation_distinguishes_unknown_and_mismatch(self):
        item = self.card(media_type="tv", names=["Example.2026.E01.mkv", "Example.E02.mkv"])
        self.assertEqual(views.year_check(item)["state"], "unknown")
        item["details"]["inventory_plan"]["expected_files"][1]["source_name"] = "Example.2024.E02.mkv"
        result = views.year_check(item)
        self.assertEqual(result["state"], "mismatch")
        self.assertEqual((result["matched"], result["mismatched"], result["unknown"]), (1, 1, 0))
        item["details"]["inventory_plan"]["expected_files"][1]["source_name"] = "Example.2026.E02.mkv"
        self.assertEqual(views.year_check(item)["state"], "match")

    def test_unidentified_and_missing_source_do_not_fabricate_year(self):
        item = self.card(media_type="tv")
        item["state"] = "unidentified"
        self.assertEqual(views.year_check(item)["state"], "unknown")
        item = self.card(media_type="tv", names=["Example.mkv"])
        item["details"]["inventory_plan"]["expected_files"][0]["recognition"] = {"meta": {"year": "2026"}}
        self.assertEqual(views.year_check(item)["state"], "unknown")

    def test_legacy_source_files_and_top_level_year(self):
        item = self.card()
        item["details"] = {"source_files": [{"current_source_path": "/downloads/Example.2026.mkv"}]}
        item["media_year"] = "2026"
        self.assertEqual(views.year_check(item)["state"], "match")
        self.assertEqual(views.compact_card(item)["year_check"], views.year_check(item))


if __name__ == "__main__":
    unittest.main()
