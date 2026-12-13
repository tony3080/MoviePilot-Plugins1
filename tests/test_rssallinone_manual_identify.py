"""Regression checks for manual labels on cards backed by saved qB files."""

import hashlib
import importlib
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "rss_manual_identify_tests"
namespace = types.ModuleType(PACKAGE)
namespace.__path__ = [str(ROOT / "plugins.v2" / "rssallinone")]
sys.modules[PACKAGE] = namespace
database = importlib.import_module(PACKAGE + ".database")
hashes = importlib.import_module(PACKAGE + ".file_hashes")
layout = importlib.import_module(PACKAGE + ".layout")
qb_sync = importlib.import_module(PACKAGE + ".qb_sync")
media_labels = importlib.import_module(PACKAGE + ".media_labels")


class SavedFileManualIdentifyTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / "Demo"
        self.folder.mkdir()
        self.store = database.SQLiteStore(self.root / "state.db")
        self.store.initialize()
        self.media_id = "qb:removed-node:demo"
        self.source_url = "https://example.invalid/details.php?id=42"
        self.cache = hashes.FileHashCache(self.store, threading.Event(), Mock())
        self.gateway = Mock()
        self.gateway.recognize_manual.return_value = (
            types.SimpleNamespace(begin_season=None),
            types.SimpleNamespace(
                title="Correct Movie", tmdb_id=42, season=None, category="外语电影",
            ),
        )
        self.gateway.media_type.return_value = "movie"
        self.gateway.media_payload.return_value = {"title": "Correct Movie", "tmdb_id": 42}
        self.gateway.meta_payload.return_value = {}

        def plan(_media, files, **_kwargs):
            return {
                "expected_files": [{
                    "file_index": row["index"],
                    "source_name": row["name"],
                    "relative_path": "Correct Movie/" + Path(row["name"]).name,
                    "inventory_relative_path": (
                        "Correct Movie/" + Path(row["name"]).with_suffix(".strm").name
                    ),
                    "size": row["size"],
                } for row in files],
                "expected_directory": "Correct Movie",
                "total_files": len(files),
                "plan_errors": [],
            }

        self.gateway.plan_inventory_files.side_effect = plan
        self.service = qb_sync.QbSyncService(
            store=self.store, gateway=self.gateway,
            library_layout=layout.LibraryLayout.from_config(
                str(self.root / "library"),
                [{
                    "name": "test", "prefix": str(self.root), "enabled": True,
                    "link_roots": {"movie": str(self.root / "links")},
                }],
            ),
        )

    def add_card(self, count=1):
        rows = []
        for index in range(count):
            path = self.folder / f"Demo.{index}-REMUX-U版.mkv"
            path.write_bytes(f"media-{index}".encode("ascii"))
            rows.append({
                "media_id": self.media_id, "file_index": 11 + index * 2,
                "source_relative_path": "Demo/" + path.name,
                "current_source_path": str(path), "file_size": path.stat().st_size,
            })
            self.cache.ensure(path)
        self.store.upsert_media_item({
            "id": self.media_id, "state": "identified",
            "source_path": str(self.folder if count > 1 else path),
            "source_name": "Wrong identification",
            "downloader_id": "removed-node", "info_hash": "demo",
            "details": {
                "source_identity": {"kind": "qb_download"},
                "rss_source": {"detail_url_masked": self.source_url},
            },
        })
        self.store.replace_file_mappings("removed-node", "demo", rows)
        self.store.on_media_files_changed = Mock()
        return rows

    def identify(self, labels):
        return self.service.refresh_media_from_saved_files(
            self.media_id,
            manual_override={"media_type": "movie", "tmdb_id": 42},
            manual_labels=labels,
        )

    def test_saved_manual_season_reaches_naming_on_identification_and_refresh(self):
        self.add_card()
        self.gateway.media_type.return_value = "tv"
        self.gateway.recognize_manual.return_value[1].season = 4
        override = {"media_type": "tv", "tmdb_id": 42, "season": 4}
        for supplied in (override, None):
            with self.subTest(manual_override=supplied):
                self.service.refresh_media_from_saved_files(
                    self.media_id, manual_override=supplied,
                )
                self.assertEqual(
                    self.gateway.plan_inventory_files.call_args.kwargs["season_override"], 4,
                )
                self.assertEqual(
                    self.store.get_media_item(self.media_id)["details"]["manual_override"]["season"], 4,
                )
        self.store.on_media_files_changed.assert_not_called()

    def test_single_file_keeps_source_hash_and_link_after_manual_label_rename(self):
        old = self.add_card()[0]
        item = self.identify({"mandarin": True, "effects": True})
        mapping = self.store.list_file_mappings("removed-node", "demo")[0]
        renamed = Path(mapping["current_source_path"])
        self.assertTrue(renamed.is_file())
        self.assertFalse(Path(old["current_source_path"]).exists())
        self.assertEqual(renamed.name, "Demo.0-国配-特效-REMUX-U版.mkv")
        self.assertEqual(mapping["file_index"], 11)
        self.assertEqual(mapping["source_relative_path"], "Demo/" + renamed.name)
        self.assertEqual(item["source_path"], str(renamed.resolve()))
        self.assertEqual(item["tmdb_id"], 42)
        self.assertEqual(item["details"]["rss_source"]["detail_url_masked"], self.source_url)
        self.assertTrue(item["details"]["site_labels"]["mandarin"])
        with patch.object(hashes.hashlib, "sha1", side_effect=AssertionError("must reuse")):
            self.assertEqual(
                self.cache.ensure(renamed), hashlib.new("sha1", b"media-0").hexdigest(),
            )
        self.assertEqual(self.store.find_file_sources([renamed])["source"]["detail_url"], self.source_url)
        self.store.on_media_files_changed.assert_not_called()
        self.gateway.list_torrents.assert_not_called()

    def test_multifile_labels_keep_dicts_indices_sizes_and_paths_for_naming(self):
        self.add_card(count=2)
        item = self.identify({"mandarin": False, "effects": True})
        self.assertEqual(
            Path(item["source_path"]),
            (self.folder / "Demo.0-特效-REMUX-U版.mkv").resolve(),
        )
        cards = self.store.list_media_for_torrent("removed-node", "demo")
        self.assertEqual(len(cards), 2)
        self.assertTrue(all(
            len(card["details"]["file_mappings"]) == 1 for card in cards
        ))
        planned = self.gateway.plan_inventory_files.call_args.args[1]
        self.assertEqual([row["index"] for row in planned], [11, 13])
        self.assertEqual([row["name"] for row in planned], [
            "Demo/Demo.0-特效-REMUX-U版.mkv", "Demo/Demo.1-特效-REMUX-U版.mkv",
        ])
        for row in planned:
            self.assertEqual(row["size"], 7)
            self.assertTrue(Path(row["current_source_path"]).is_file())
        mappings = self.store.list_file_mappings("removed-node", "demo")
        self.assertEqual([row["file_index"] for row in mappings], [11, 13])
        self.assertEqual(
            [row["current_source_path"] for row in mappings],
            [row["current_source_path"] for row in planned],
        )
        self.store.on_media_files_changed.assert_not_called()

    def test_unchecked_labels_still_allow_manual_identification(self):
        old = self.add_card()[0]
        item = self.identify({"mandarin": False, "effects": False})
        self.assertEqual(item["state"], "identified")
        self.assertEqual(item["source_path"], old["current_source_path"])
        self.assertEqual(item["source_name"], Path(old["current_source_path"]).name)

    def test_edition_choices_survive_save_and_preserve_hash_and_origin(self):
        old = self.add_card()[0]
        self.gateway.list_torrents.return_value = []
        choices = {"mandarin": False, "effects": False, "extended": True, "directors_cut": True}
        self.identify(choices)
        mapping = self.store.list_file_mappings("removed-node", "demo")[0]
        renamed = Path(mapping["current_source_path"])
        self.assertEqual(renamed.name, "Demo.0-加长版-导剪版-REMUX-U版.mkv")
        self.assertEqual(mapping["file_index"], 11)
        self.assertEqual(self.cache.ensure(renamed), hashlib.new("sha1", b"media-0").hexdigest())
        self.assertEqual(self.store.find_file_sources([renamed])["source"]["detail_url"], self.source_url)
        self.identify(choices)
        choices.update(extended=False, directors_cut=False)
        self.identify(choices)
        self.assertTrue(Path(old["current_source_path"]).is_file())

    def test_online_qb_edition_rename_uses_qb_and_preserves_other_file(self):
        rows = self.add_card(count=2)
        self.store.replace_file_mappings("removed-node", "demo", [rows[0]], media_id=self.media_id)
        self.gateway.list_torrents.return_value = [{"hash": "demo", "save_path": str(self.root)}]
        self.gateway.torrent_dict.side_effect = lambda row: row
        self.gateway.list_torrent_files.return_value = [
            {"index": 11, "name": rows[0]["source_relative_path"]},
            {"index": 13, "name": rows[1]["source_relative_path"]},
        ]
        def rename(_service, _server, _hash, *, kind, old_path, new_path):
            self.assertEqual(kind, "file")
            (self.root / old_path).rename(self.root / new_path)
        rename_service = importlib.import_module(PACKAGE + ".rss_rename").QbSourceRenameService
        with patch.object(rename_service, "_rename_and_confirm", autospec=True, side_effect=rename) as action:
            self.identify({"mandarin": False, "effects": False, "extended": True})
        self.assertEqual(action.call_count, 1)
        self.assertTrue((self.folder / "Demo.0-加长版-REMUX-U版.mkv").is_file())
        self.assertTrue(Path(rows[1]["current_source_path"]).is_file())

    def test_online_qb_mismatched_file_path_refuses_rename(self):
        row = self.add_card()[0]
        self.gateway.list_torrents.return_value = [{"hash": "demo", "save_path": str(self.root)}]
        self.gateway.torrent_dict.side_effect = lambda item: item
        self.gateway.list_torrent_files.return_value = [{"index": 11, "name": "other.mkv"}]
        with self.assertRaisesRegex(RuntimeError, "无法确认卡片文件与 qB 文件路径一致"):
            self.identify({"mandarin": False, "effects": False, "extended": True})
        self.assertTrue(Path(row["current_source_path"]).is_file())

    def test_split_hardlink_edition_changes_only_selected_card(self):
        rows = self.add_card(count=2)
        item = self.store.get_media_item(self.media_id)
        item["details"]["multi_version_parent_id"] = self.media_id
        item["details"]["source_identity"]["kind"] = "realtime_hardlink"
        item["source_path"] = rows[0]["current_source_path"]
        self.store.upsert_media_item(item)
        self.store.replace_file_mappings("removed-node", "demo", [rows[0]], media_id=self.media_id)
        self.identify({"mandarin": False, "effects": False, "extended": True, "directors_cut": False})
        self.assertTrue((self.folder / "Demo.0-加长版-REMUX-U版.mkv").is_file())
        self.assertTrue(Path(rows[1]["current_source_path"]).is_file())
        self.gateway.rename_torrent_file.assert_not_called()

    def test_rename_collision_preserves_both_files(self):
        old = self.add_card()[0]
        collision = self.folder / "Demo.0-国配-REMUX-U版.mkv"
        collision.write_bytes(b"other-file")
        with self.assertRaisesRegex(RuntimeError, "本地重命名目标已存在"):
            self.identify({"mandarin": True, "effects": False})
        self.assertEqual(Path(old["current_source_path"]).read_bytes(), b"media-0")
        self.assertEqual(collision.read_bytes(), b"other-file")

    def test_site_hit_is_rechecked_after_manual_identification_and_keeps_hash(self):
        for category in ("华语电影", "外语电影", "动画电影", "未识别", "未分类"):
            with self.subTest(category=category):
                # Each transition starts with the same cached file and a site hit.
                self.add_card()
                item = self.store.get_media_item(self.media_id)
                item["details"]["site_labels"] = {
                    "mandarin": True, "effects": False, "mandarin_pending": True,
                }
                self.store.upsert_media_item(item)
                self.gateway.recognize_manual.return_value[1].category = category
                refreshed = self.identify({"mandarin": True, "effects": False})
                labels = refreshed["details"]["site_labels"]
                self.assertTrue(labels["mandarin"])
                self.assertFalse(labels["mandarin_manual_override"])
                allowed = category in {"外语电影", "动画电影"}
                pending = category in {"未识别", "未分类"}
                self.assertEqual(labels["mandarin_applied"], allowed)
                self.assertEqual(labels["mandarin_pending"], pending)
                mapping = self.store.list_file_mappings("removed-node", "demo")[0]
                current = Path(mapping["current_source_path"])
                self.assertEqual("国配" in current.name, allowed)
                with patch.object(hashes.hashlib, "sha1", side_effect=AssertionError("must reuse")):
                    self.assertEqual(
                        self.cache.ensure(current), hashlib.new("sha1", b"media-0").hexdigest(),
                    )
                self.assertEqual(
                    self.store.find_file_sources([current])["source"]["detail_url"], self.source_url,
                )
                current.unlink()
        self.store.on_media_files_changed.assert_not_called()

    def test_legacy_automatic_label_is_removed_for_corrected_domestic_movie(self):
        old = self.add_card()[0]
        current = Path(old["current_source_path"])
        current.rename(current.with_name("Demo.0-国配-REMUX-U版.mkv"))
        # Persist the path as the previous buggy version did.
        current = current.with_name("Demo.0-国配-REMUX-U版.mkv")
        self.store.replace_file_mappings("removed-node", "demo", [{
            **old, "current_source_path": str(current), "source_relative_path": "Demo/" + current.name,
        }])
        item = self.store.get_media_item(self.media_id)
        item["source_path"] = str(current)
        item["details"]["site_labels"] = {
            "mandarin": True, "manual_override": True, "mandarin_applied": True,
        }
        self.store.upsert_media_item(item)
        self.gateway.recognize_manual.return_value[1].category = "华语电影"
        refreshed = self.identify({"mandarin": True, "effects": False})
        self.assertNotIn("国配", refreshed["source_name"])
        self.assertNotIn("国配", refreshed["target_name"])
        self.assertTrue(refreshed["details"]["site_labels"]["mandarin_skipped"])
        mapping = self.store.list_file_mappings("removed-node", "demo")[0]
        with patch.object(hashes.hashlib, "sha1", side_effect=AssertionError("must reuse")):
            self.assertEqual(
                self.cache.ensure(Path(mapping["current_source_path"])),
                hashlib.new("sha1", b"media-0").hexdigest(),
            )

    def test_explicit_user_checkbox_choice_still_overrides_category(self):
        self.add_card()
        self.gateway.recognize_manual.return_value[1].category = "华语电影"
        item = self.identify({"mandarin": True, "effects": False, "mandarin_override": True})
        self.assertIn("国配", item["source_name"])
        self.assertTrue(item["details"]["site_labels"]["mandarin_manual_override"])


class MandarinEvidencePolicyTest(unittest.TestCase):
    def test_pending_categories_keep_evidence_without_allowing_rename(self):
        for category in ("", "未识别", "未分类"):
            labels, add, remove = media_labels.resolve_mandarin_labels({"mandarin": True}, category)
            self.assertTrue(labels["mandarin_pending"])
            self.assertFalse(add)
            self.assertFalse(remove)

    def test_unchanged_site_checkbox_is_not_an_explicit_user_override(self):
        merged = media_labels.merge_label_choices(
            {"mandarin": True, "manual_override": True},
            {"mandarin": True, "effects": True},
        )
        self.assertFalse(merged["mandarin_manual_override"])
        labels, add, _ = media_labels.resolve_mandarin_labels(merged, "华语电影")
        self.assertFalse(add)
        self.assertTrue(labels["mandarin"])
        self.assertTrue(labels["effects"])

    def test_explicit_and_legacy_changed_checkbox_choices_remain_manual(self):
        for choices in (
            {"mandarin": True, "mandarin_override": True},
            {"mandarin": True},
        ):
            merged = media_labels.merge_label_choices({"mandarin": False}, choices)
            self.assertTrue(merged["mandarin_manual_override"])
            _, add, _ = media_labels.resolve_mandarin_labels(merged, "华语电影")
            self.assertTrue(add)


if __name__ == "__main__":
    unittest.main()
