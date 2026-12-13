"""Movie editions share a torrent but own independent card operations."""

import hashlib
import copy
import os
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tests.test_rssallinone_completed_sources import (
    CompletedSourceTest, actions, database, qb_sync,
)


class MovieEditionsTest(unittest.TestCase):
    def setUp(self):
        CompletedSourceTest.setUp(self)
        self.source.unlink()
        self.files = [
            self.source.with_name(f"Movie.{edition}.mkv")
            for edition in ("Extended", "International", "Theatrical")
        ]
        for index, source in enumerate(self.files):
            source.write_bytes(bytes([index + 1]) * (index + 2))
        self.raw["content_path"] = str(self.source.parent)
        self.raw["size"] = sum(path.stat().st_size for path in self.files)

        def plan(_media, files, **_kwargs):
            return {
                "media_type": "movie",
                "expected_directory": "Movie (2024) {tmdbid=42}",
                "total_files": len(files), "plan_errors": [],
                "expected_files": [{
                    "file_index": row["index"], "source_name": row["name"],
                    "relative_path": f"Movie (2024) {{tmdbid=42}}/{Path(row['name']).name}",
                    "inventory_relative_path": (
                        f"Movie (2024) {{tmdbid=42}}/{Path(row['name']).stem}.strm"
                    ),
                    "size": row["size"],
                    "recognition": {"customization": Path(row["name"]).stem},
                } for row in files],
            }

        self.gateway.plan_inventory_files.side_effect = plan

    def sync(self):
        return CompletedSourceTest.sync(self)

    def cards(self):
        return self.store.list_media_for_torrent("qb-main", "abc")

    def test_completion_splits_cards_and_prepares_only_their_files(self):
        notify = Mock()
        self.store.on_media_files_changed = notify
        self.sync()
        cards = self.cards()
        self.assertEqual(len(cards), 3)
        self.assertEqual(len({card["id"] for card in cards}), 3)
        self.assertEqual(notify.call_count, 3)
        for card in cards:
            mappings = self.store.list_file_mappings(
                "qb-main", "abc", media_id=card["id"],
            )
            self.assertEqual(len(mappings), 1)
            self.assertEqual(card["source_path"], mappings[0]["current_source_path"])
            self.assertEqual(
                self.store.initial_hash_paths(card["id"]), [card["source_path"]],
            )
            self.assertEqual(len(card["details"]["inventory_plan"]["expected_files"]), 1)
            self.assertEqual(len(card["details"]["path_plan"]["link_files"]), 1)
            self.assertEqual(card["details"]["inventory"]["total_files"], 1)
            self.assertEqual(
                card["details"]["torrent"]["size"], Path(card["source_path"]).stat().st_size,
            )
        # Starting the store again must accept an already split database.
        self.store.initialize()
        self.assertEqual(len(self.cards()), 3)

    def conflicting_plan(self, _media, files, **_kwargs):
        return {
            "media_type": "movie", "total_files": len(files),
            "expected_directory": "Movie",
            "media_files": [
                {"file_index": row["index"], "source_name": row["name"],
                 "size": row["size"]} for row in files
            ],
            "expected_files": [
                {"file_index": row["index"], "source_name": row["name"],
                 "size": row["size"], "relative_path": "Movie/Movie.mkv",
                 "inventory_relative_path": "Movie/Movie.strm"} for row in files
            ],
            "plan_errors": [
                {"file_index": row["index"], "source_name": row["name"],
                 "reason": "多个源文件生成了相同目标路径"}
                for row in files[1:]
            ],
        }

    def test_conflicting_names_still_link_every_source_and_create_separate_cards(self):
        CompletedSourceTest.enable_realtime_source(self)
        self.gateway.plan_inventory_files.side_effect = self.conflicting_plan
        self.sync()
        cards = self.cards()
        self.assertEqual(len(cards), 3)
        for card in cards:
            mapping = card["details"]["file_mappings"][0]
            source = mapping["details"]["qb_source_path"]
            self.assertTrue(os.path.samefile(source, card["source_path"]))
            self.assertEqual(card["failure_code"], "naming_conflict")
            self.assertEqual(len(card["details"]["realtime_hardlink"]["files"]), 1)
            with self.assertRaisesRegex(actions.MediaActionError, "命名计划"):
                actions.MediaActionService(self.store)._import(card)
        # No final library links are created, and every qB source remains intact.
        self.assertFalse((self.root / "links").exists())
        self.assertTrue(all(source.exists() for source in self.files))

    def test_invalid_import_name_does_not_omit_download_hardlink_or_card(self):
        CompletedSourceTest.enable_realtime_source(self)

        def plan(*args, **kwargs):
            result = self.conflicting_plan(*args, **kwargs)
            result["expected_files"] = result["expected_files"][:1]
            result["plan_errors"] = [
                {**row, "reason": "MoviePilot 生成了无效目标路径"}
                for row in result["plan_errors"]
            ]
            return result

        self.gateway.plan_inventory_files.side_effect = plan
        self.sync()
        cards = self.cards()
        self.assertEqual(len(cards), 3)
        for card in cards:
            mapping = card["details"]["file_mappings"][0]
            self.assertTrue(os.path.samefile(
                mapping["details"]["qb_source_path"], card["source_path"],
            ))
            if card["details"]["multi_version_index"]:
                self.assertEqual(mapping["new_rel"], "")
                self.assertEqual(card["failure_code"], "naming_conflict")
                with self.assertRaises(actions.MediaActionError):
                    actions.MediaActionService(self.store)._import(card)

    def test_import_rechecks_old_conflicts_after_other_editions_are_deleted(self):
        self.gateway.plan_inventory_files.side_effect = self.conflicting_plan
        self.sync()
        survivor, *removed = self.cards()
        for card in removed:
            self.store.delete_media_item(card["id"])
        survivor.update(
            failure_code="pending_import_failed",
            failure_message="文件命名计划存在错误，请修正后重新识别再入库",
        )
        self.store.upsert_media_item(survivor)
        self.gateway.reset_mock()
        result = actions.MediaActionService(self.store)._import(survivor)
        self.assertEqual(result["state"], "imported")
        updated = self.store.get_media_item(survivor["id"])
        self.assertEqual(updated["details"]["inventory_plan"]["plan_errors"], [])
        self.assertEqual(updated["details"]["inventory"]["plan_errors"], [])
        self.assertEqual(updated["failure_code"], "")
        self.gateway.recognize.assert_not_called()
        self.gateway.plan_inventory_files.assert_not_called()
        self.assertTrue(all(source.exists() for source in self.files))

    def test_resolved_duplicate_does_not_clear_other_naming_or_upload_errors(self):
        self.gateway.plan_inventory_files.side_effect = self.conflicting_plan
        self.sync()
        survivor, *removed = self.cards()
        for card in removed:
            self.store.delete_media_item(card["id"])
        invalid = {"reason": "MoviePilot 生成了无效目标路径"}
        survivor["details"]["inventory_plan"]["plan_errors"].append(invalid)
        survivor.update(failure_code="cd2_upload_failed", failure_message="CD2 无响应")
        self.store.upsert_media_item(survivor)
        service = actions.MediaActionService(self.store)
        with self.assertRaisesRegex(actions.MediaActionError, "命名计划"):
            service._import(survivor)
        updated = self.store.get_media_item(survivor["id"])
        self.assertEqual(updated["details"]["inventory_plan"]["plan_errors"], [invalid])
        self.assertEqual(updated["failure_message"], "CD2 无响应")

    def test_stale_conflict_with_incomplete_mapping_is_not_cleared(self):
        self.gateway.plan_inventory_files.side_effect = self.conflicting_plan
        self.sync()
        survivor, *removed = self.cards()
        for card in removed:
            self.store.delete_media_item(card["id"])
        mapping = survivor["details"]["file_mappings"][0]
        mapping["new_rel"] = "Different/Movie.mkv"
        self.store.replace_file_mappings("qb-main", "abc", [mapping])
        with self.assertRaisesRegex(actions.MediaActionError, "命名计划"):
            actions.MediaActionService(self.store)._import(survivor)
        self.assertTrue(
            self.store.get_media_item(survivor["id"])["details"]["inventory_plan"]["plan_errors"]
        )

    def test_refresh_clears_only_resolved_naming_import_failure(self):
        self.sync()
        survivor = self.cards()[0]
        survivor.update(
            failure_code="pending_import_failed",
            failure_message="文件命名计划存在错误，请修正后重新识别再入库",
        )
        self.store.upsert_media_item(survivor)
        self.service.refresh_media_from_saved_files(survivor["id"])
        self.assertEqual(self.store.get_media_item(survivor["id"])["failure_code"], "")
        survivor = self.store.get_media_item(survivor["id"])
        survivor.update(failure_code="pending_import_failed", failure_message="CD2 无响应")
        self.store.upsert_media_item(survivor)
        self.service.refresh_media_from_saved_files(survivor["id"])
        self.assertEqual(self.store.get_media_item(survivor["id"])["failure_message"], "CD2 无响应")

    def test_partial_legacy_links_are_extended_without_rehashing_or_replacing_files(self):
        CompletedSourceTest.enable_realtime_source(self)
        complete_plan = self.gateway.plan_inventory_files.side_effect
        self.gateway.plan_inventory_files.side_effect = (
            lambda media, files, **kwargs: complete_plan(media, files[:1], **kwargs)
        )
        with patch.object(
            qb_sync, "complete_realtime_source_mappings",
            side_effect=lambda **kwargs: kwargs["mappings"],
        ):
            self.sync()
        original = self.cards()[0]
        old_link = Path(original["details"]["file_mappings"][0]["current_source_path"])
        inode = old_link.stat().st_ino
        self.store.finish_hash_preparation(original["id"])
        notify = self.store.on_media_files_changed = Mock()
        self.gateway.plan_inventory_files.side_effect = self.conflicting_plan
        self.sync()
        self.assertEqual(len(self.cards()), 3)
        self.assertEqual(old_link.stat().st_ino, inode)
        for card in self.cards():
            mapping = card["details"]["file_mappings"][0]
            self.assertTrue(os.path.samefile(
                mapping["details"]["qb_source_path"], mapping["current_source_path"],
            ))
        self.assertEqual(self.store.hash_candidate_ids(), [])
        notify.assert_not_called()

    def test_invalid_existing_link_stops_extension_before_any_new_link(self):
        CompletedSourceTest.enable_realtime_source(self)
        complete_plan = self.gateway.plan_inventory_files.side_effect
        self.gateway.plan_inventory_files.side_effect = (
            lambda media, files, **kwargs: complete_plan(media, files[:1], **kwargs)
        )
        with patch.object(
            qb_sync, "complete_realtime_source_mappings",
            side_effect=lambda **kwargs: kwargs["mappings"],
        ):
            self.sync()
        link = Path(self.cards()[0]["details"]["file_mappings"][0]["current_source_path"])
        link.unlink()
        link.write_bytes(b"replacement")
        self.gateway.plan_inventory_files.side_effect = self.conflicting_plan
        self.sync()
        self.assertEqual(len(self.cards()), 3)
        self.assertTrue(all(
            card["details"]["realtime_hardlink"]["state"] == "failed"
            for card in self.cards()
        ))
        self.assertEqual(len(list((self.root / "download-links").rglob("*.mkv"))), 1)
        self.assertTrue(all(source.exists() for source in self.files))

    def test_series_files_remain_one_card(self):
        _, media = self.gateway.recognize.return_value
        media.season = 1
        self.gateway.media_type.return_value = "tv"
        self.sync()
        self.assertEqual(len(self.cards()), 1)
        self.assertEqual(len(self.cards()[0]["details"]["file_mappings"]), 3)

    def test_refresh_one_edition_does_not_change_siblings_or_requeue_hashes(self):
        self.sync()
        cards = self.cards()
        target = cards[1]
        before = {card["id"]: card for card in cards if card["id"] != target["id"]}
        for card in cards:
            self.store.finish_hash_preparation(card["id"])
        self.service.refresh_media_from_saved_files(
            target["id"], manual_override={"media_type": "movie", "tmdb_id": 42},
        )
        refreshed = self.store.get_media_item(target["id"])
        self.assertEqual(len(refreshed["details"]["file_mappings"]), 1)
        self.assertEqual(
            self.gateway.plan_inventory_files.call_args.args[1][0]["current_source_path"],
            target["source_path"],
        )
        self.assertEqual(len(self.gateway.plan_inventory_files.call_args.args[1]), 1)
        self.assertEqual(self.store.hash_candidate_ids(), [])
        for media_id, original in before.items():
            self.assertEqual(self.store.get_media_item(media_id), original)
        self.assertEqual(len(self.store.list_file_mappings("qb-main", "abc")), 3)

    def test_import_and_delete_source_are_scoped_to_one_edition(self):
        self.sync()
        cards = self.cards()
        service = actions.MediaActionService(self.store)
        service._import(cards[0])
        self.assertEqual(self.store.get_media_item(cards[0]["id"])["state"], "imported")
        self.assertTrue(Path(cards[0]["details"]["file_mappings"][0]["local_hardlink_path"]).exists())
        result = service.execute("delete_source", [cards[1]["id"]])
        self.assertTrue(result["success"], result)
        self.assertFalse(Path(cards[1]["source_path"]).exists())
        self.assertTrue(Path(cards[0]["source_path"]).exists())
        self.assertTrue(Path(cards[2]["source_path"]).exists())
        self.assertEqual(len(self.cards()), 2)
        self.assertEqual(len(self.store.list_file_mappings("qb-main", "abc")), 2)
        self.sync()
        self.assertEqual(len(self.cards()), 2)
        self.assertEqual(self.store.get_media_item(cards[0]["id"])["state"], "imported")

    def test_repeated_sync_preserves_edition_workflow_and_saved_sha1(self):
        self.sync()
        target = self.cards()[1]
        target["state"] = "pending"
        target["details"]["manual_override"] = {"media_type": "movie", "tmdb_id": 55}
        self.store.upsert_media_item(target)
        identity = database.file_identity(Path(target["source_path"]))[2]
        sha1 = hashlib.sha1(Path(target["source_path"]).read_bytes()).hexdigest()
        with self.store.write_connection() as connection:
            connection.execute(
                "INSERT INTO file_hashes VALUES (?, ?, ?, ?, ?)",
                (identity, sha1, target["source_path"], Path(target["source_path"]).stat().st_size,
                 database.utc_now()),
            )
        self.sync()
        after = self.store.get_media_item(target["id"])
        self.assertEqual(after, target)
        self.assertEqual(self.store.get_file_sha1(identity), sha1)
        self.assertEqual(len(self.cards()), 3)

    def test_import_rejects_sibling_files_with_same_mp_target(self):
        self.sync()
        target, sibling = self.cards()[:2]
        sibling["details"]["inventory_plan"]["expected_files"][0]["relative_path"] = (
            target["details"]["inventory_plan"]["expected_files"][0]["relative_path"]
        )
        self.store.upsert_media_item(sibling)
        with self.assertRaisesRegex(actions.MediaActionError, "相同目标"):
            actions.MediaActionService(self.store)._import(target)
        self.assertEqual(
            self.store.get_media_item(target["id"])["state"], "identified",
        )

    def test_refresh_marks_sibling_naming_collision_as_error(self):
        self.sync()
        target, sibling = self.cards()[:2]
        duplicate = sibling["details"]["inventory_plan"]["expected_files"][0]["relative_path"]
        original_plan = self.gateway.plan_inventory_files.side_effect

        def duplicate_plan(*args, **kwargs):
            result = original_plan(*args, **kwargs)
            for row in result["expected_files"]:
                row["relative_path"] = duplicate
                row["inventory_relative_path"] = str(Path(duplicate).with_suffix(".strm"))
            return result

        self.gateway.plan_inventory_files.side_effect = duplicate_plan
        self.service.refresh_media_from_saved_files(target["id"])
        updated = self.store.get_media_item(target["id"])
        self.assertEqual(updated["state"], "identified")
        self.assertEqual(updated["failure_code"], "naming_conflict")
        self.assertTrue(updated["details"]["inventory_plan"]["plan_errors"])
        self.gateway.plan_inventory_files.side_effect = original_plan
        self.service.refresh_media_from_saved_files(target["id"])
        updated = self.store.get_media_item(target["id"])
        self.assertFalse(updated["failure_code"])
        self.assertFalse(updated["details"]["inventory_plan"]["plan_errors"])

    def test_split_transaction_rolls_back_all_cards_on_mapping_failure(self):
        self.sync()
        before = self.cards()
        mappings = self.store.list_file_mappings("qb-main", "abc")
        changed = copy.deepcopy(before)
        for row in changed:
            row["title"] = "Changed"
        with patch.object(self.store, "replace_file_mappings", side_effect=RuntimeError("write failed")):
            with self.assertRaisesRegex(RuntimeError, "write failed"):
                self.store.save_movie_edition_records(changed)
        self.assertEqual(self.cards(), before)
        self.assertEqual(self.store.list_file_mappings("qb-main", "abc"), mappings)

    def test_legacy_unique_index_migrates_before_first_split(self):
        with self.store.write_connection() as connection:
            connection.execute("DROP INDEX idx_media_items_downloader_hash")
            connection.execute(
                """CREATE UNIQUE INDEX idx_media_items_downloader_hash
                   ON media_items(downloader_id, info_hash)
                   WHERE downloader_id != '' AND info_hash != ''"""
            )
        self.store.initialize()
        self.sync()
        self.assertEqual(len(self.cards()), 3)

    def test_cleanup_one_edition_keeps_sibling_history(self):
        self.sync()
        before = self.store.latest_rss_history_for_torrent("qb-main", "abc")
        removed = self.cards()[1]
        result = self.store.delete_completed_media_workflow(removed["id"])
        self.assertEqual(result["history"], 0)
        self.assertEqual(self.store.latest_rss_history_for_torrent("qb-main", "abc"), before)
        self.assertEqual(len(self.cards()), 2)


if __name__ == "__main__":
    unittest.main()
