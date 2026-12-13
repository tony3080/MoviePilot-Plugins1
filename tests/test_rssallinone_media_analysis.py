"""Regression tests for durable media analysis and sidecar lifecycle."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import threading
import types
import unittest
import sqlite3
import zlib
from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = ROOT / "plugins.v2" / "rssallinone"
PACKAGE = "rssallinone_media_analysis_tests"


def load_module(name: str, filename: str):
    if PACKAGE not in sys.modules:
        package = types.ModuleType(PACKAGE)
        package.__path__ = [str(PLUGIN_DIR)]
        sys.modules[PACKAGE] = package
    full_name = f"{PACKAGE}.{name}"
    spec = importlib.util.spec_from_file_location(full_name, PLUGIN_DIR / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = module
    spec.loader.exec_module(module)
    return module


database = load_module("database", "database.py")
media_info = load_module("media_info", "media_info.py")
intro_detection = load_module("intro_detection", "intro_detection.py")
media_analysis = load_module("media_analysis", "media_analysis.py")
file_hashes = load_module("file_hashes", "file_hashes.py")


class MediaAnalysisTest(unittest.TestCase):
    def service(self):
        return media_analysis.MediaAnalysisService(
            self.store, {"media_analysis_enabled": True}, threading.Event(), Mock(),
        )

    def summary(self):
        return self.store.list_media()["items"][0]["details"]["media_analysis"]

    def test_movie_metadata_success_and_intro_not_applicable(self):
        mapping = self.add_card(media_type="movie")
        self.save_analysis("show", mapping)
        summary = self.summary()
        self.assertEqual(summary["metadata"], {
            "state": "ready", "completed": 1, "total": 1, "error": "",
        })
        self.assertEqual(summary["intro"]["state"], "not_applicable")

    def test_manual_metadata_forces_probe_without_fingerprint_or_losing_intro(self):
        mapping = self.add_card()
        self.save_analysis("show", mapping)
        row = self.store.list_analysis("show")[0]
        self.store.save_analysis_intro(row, {"start": 20, "end": 80},
                                       json.loads(row["payload_json"]))
        service = self.service()
        probe = json.loads(zlib.decompress(self.analysis_data()["probe_data"]))
        with patch.object(service, "_probe", return_value=probe) as reader, \
                patch.object(service, "_fingerprint", side_effect=AssertionError("M must not fingerprint")):
            result = service.reextract("show", "metadata")
        self.assertEqual(reader.call_count, 1)
        self.assertEqual(result["failed"], 0)
        self.assertEqual(json.loads(self.store.list_analysis("show")[0]["intro_json"]), {"start": 20, "end": 80})
        self.assertFalse(list(self.root.rglob("*-mediainfo.json")))

    def test_manual_intro_replaces_fingerprint_and_resets_old_conclusion(self):
        mapping = self.add_card()
        self.save_analysis("show", mapping)
        row = self.store.list_analysis("show")[0]
        self.store.save_analysis_intro(row, {"start": 20, "end": 80},
                                       json.loads(row["payload_json"]))
        service = self.service()
        with patch.object(service, "_probe", side_effect=AssertionError("must reuse metadata")), \
                patch.object(service, "_fingerprint", return_value=b"\x02\x00\x00\x00") as reader, \
                patch.object(service, "match_card") as matcher:
            result = service.reextract("show", "intro")
        self.assertEqual(reader.call_count, 1)
        matcher.assert_called_once_with("show")
        row = self.store.list_analysis("show")[0]
        self.assertEqual(row["fingerprint"], b"\x02\x00\x00\x00")
        self.assertEqual(json.loads(row["intro_json"]), {})
        self.assertNotIn("ZeroFingerprintConfidence", json.loads(row["payload_json"])[0])
        self.assertEqual(result["failed"], 0)
        self.assertEqual(self.summary()["intro"]["state"], "pending")

    def test_manual_intro_failure_is_reported_and_does_not_keep_old_success(self):
        mapping = self.add_card()
        self.save_analysis("show", mapping)
        service = self.service()
        with patch.object(service, "_fingerprint", side_effect=RuntimeError("decoder error")):
            result = service.reextract("show", "intro")
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["succeeded"], 0)
        self.assertEqual(self.summary()["intro"]["state"], "failed")
        self.assertIsNone(self.store.list_analysis("show")[0]["fingerprint"])
        self.assertEqual(self.summary()["metadata"]["state"], "ready")

    def test_manual_analysis_processes_all_files_serially_and_continues_after_failure(self):
        self.add_card()
        mappings = [self.mapping(index=index) for index in range(4)]
        self.store.replace_file_mappings("qb-main", "show", mappings, media_id="show")
        service = self.service()
        progress = Mock()
        seen = []
        def extract(media_id, mapping, **options):
            self.assertEqual(options, {"force_probe": True, "include_intro": False, "force_intro": False})
            seen.append(mapping["file_index"])
            if mapping["file_index"] == 1:
                raise RuntimeError("one failed")
        with patch.object(service, "ensure", side_effect=extract):
            result = service.reextract("show", "metadata", progress)
        self.assertEqual(seen, [0, 1, 2, 3])
        self.assertEqual(progress.call_count, 4)
        self.assertEqual((result["succeeded"], result["failed"]), (3, 1))
        service.stop.set()
        with self.assertRaises(media_analysis.AnalysisStopped):
            service.reextract("show", "metadata")

    def test_manual_metadata_keeps_existing_intro_error(self):
        mapping = self.add_card()
        self.save_analysis("show", mapping)
        self.store.save_analysis_comparison_error(self.store.list_analysis("show")[0], "comparison failed")
        service = self.service()
        probe = json.loads(zlib.decompress(self.analysis_data()["probe_data"]))
        with patch.object(service, "_probe", return_value=probe):
            result = service.reextract("show", "metadata")
        self.assertEqual(result["failed"], 0)
        self.assertEqual(self.summary()["intro"]["error"], "comparison failed")

    def test_partial_series_is_not_reported_as_complete_and_existing_files_are_skipped(self):
        first = self.add_card()
        self.save_analysis("show", first)
        second = self.mapping(index=1)
        existing = self.mapping(index=2)
        existing["inventory_exists"] = True
        self.store.replace_file_mappings(
            "qb-main", "show", [first, second, existing], media_id="show",
        )
        summary = self.summary()
        self.assertEqual(summary["metadata"]["state"], "pending")
        self.assertEqual(summary["metadata"]["completed"], 1)
        self.assertEqual(summary["metadata"]["total"], 2)
        self.assertEqual(summary["intro"]["state"], "pending")

    def test_fingerprint_failure_does_not_mark_successful_metadata_as_failed(self):
        mapping = self.add_card()
        data = self.analysis_data()
        data.update(fingerprint=None, error="片头指纹提取失败：decoder error")
        self.store.save_analysis(
            "show", self.store.analysis_token("show"), mapping,
            database.file_identity(self.source)[2], data,
        )
        self.service().match_card("show")
        summary = self.summary()
        self.assertEqual(summary["metadata"]["state"], "ready")
        self.assertEqual(summary["intro"]["state"], "failed")
        self.assertIn("decoder error", summary["intro"]["error"])

    def test_probe_failure_persists_until_success_even_after_matching_and_restart(self):
        mapping = self.add_card()
        service = self.service()
        with patch.object(service, "_run", side_effect=RuntimeError("probe failed")):
            with self.assertRaisesRegex(RuntimeError, "probe failed"):
                service.ensure("show", mapping)
        service.match_card("show")
        self.assertEqual(self.summary()["metadata"]["state"], "failed")
        self.assertEqual(self.summary()["metadata"]["error"], "probe failed")
        self.store = database.SQLiteStore(self.root / "rssallinone.db")
        self.assertEqual(self.summary()["metadata"]["state"], "failed")
        service = self.service()
        self.save_analysis("show", mapping)
        service._summary("show", file_index=0)
        self.assertEqual(self.summary()["metadata"]["state"], "ready")

    def test_intro_success_is_invalidated_immediately_by_manual_season_change(self):
        mapping = self.add_card()
        self.save_analysis("show", mapping)
        row = self.store.list_analysis("show")[0]
        self.store.save_analysis_comparison_error(row, "comparison failed")
        self.assertEqual(self.summary()["intro"]["state"], "failed")
        self.store.save_analysis_intro(row, {"start": 20, "end": 80},
                                       json.loads(row["payload_json"]))
        self.assertEqual(self.summary()["intro"]["state"], "ready")
        item = self.store.get_media_item("show")
        item["season"] = 2
        self.store.upsert_media_item(item)
        self.assertEqual(self.summary()["intro"]["state"], "pending")
        self.assertEqual(self.summary()["metadata"]["state"], "ready")

    def test_status_read_does_not_change_persisted_details(self):
        self.add_card()
        before = self.store.get_media_item("show")
        self.summary()
        self.assertEqual(self.store.get_media_item("show"), before)

    def test_intro_summary_separates_matches_negatives_and_incomplete_files(self):
        mappings = [{"file_index": index} for index in range(8)]
        rows = [{"file_index": index, "state": "ready", "intro_ready": True, "error": ""}
                for index in range(7)]
        rows.append({"file_index": 7, "state": "no_intro", "intro_ready": False, "error": ""})
        summary = database.analysis_summary({"media_type": "tv"}, mappings, rows)["intro"]
        self.assertEqual(summary, {
            "state": "no_intro", "completed": 8, "total": 8,
            "matched": 7, "unmatched": 1, "error": "",
        })
        rows[6].update(state="waiting_peers", intro_ready=False, error="comparison failed")
        rows.pop()
        summary = database.analysis_summary({"media_type": "tv"}, mappings, rows)["intro"]
        self.assertEqual(summary, {
            "state": "failed", "completed": 6, "total": 8,
            "matched": 6, "unmatched": 0, "error": "comparison failed",
        })

    def test_audio_analysis_limits_window_and_threads_without_realtime_pacing(self):
        service = media_analysis.MediaAnalysisService(
            Mock(), {"mediainfo_ffmpeg": "/tools/ffmpeg"}, threading.Event(), Mock(),
        )
        command = service._audio_command(Path("/media/episode.mkv"))
        self.assertEqual(command[command.index("-t") + 1], "600")
        self.assertEqual(command[command.index("-threads") + 1], "1")
        self.assertNotIn("-readrate", command)
        self.assertNotIn("-re", command)
        command = service._audio_command(Path("/media/episode.mkv"), start=590, duration=30)
        self.assertEqual(command[command.index("-t") + 1], "10")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = database.SQLiteStore(self.root / "rssallinone.db")
        self.store.initialize()
        self.source = self.root / "Episode.S01E01.mkv"
        self.source.write_bytes(b"media bytes")

    def tearDown(self):
        self.temp.cleanup()

    def mapping(self, *, media_id="show", index=0, relative="Series/Season 1/Series - S01E01.mkv"):
        return {
            "file_index": index,
            "media_id": media_id,
            "source_relative_path": self.source.name,
            "current_source_path": str(self.source),
            "new_rel": relative,
            "inventory_path": str(self.root / "strm" / relative).removesuffix(".mkv") + ".strm",
            "inventory_exists": False,
            "file_size": self.source.stat().st_size,
            "state": "planned",
            "details": {},
        }

    def add_card(self, *, media_id="show", media_type="tv", season=1):
        mapping = self.mapping(media_id=media_id)
        self.store.upsert_media_item({
            "id": media_id,
            "state": "identified",
            "media_type": media_type,
            "title": "Series",
            "source_name": "Series.S01",
            "downloader_id": "qb-main",
            "info_hash": media_id,
            "tmdb_id": 42,
            "season": season,
            "category": "国产剧",
            "details": {"inventory_plan": {"expected_files": [{
                "file_index": mapping["file_index"], "new_rel": mapping["new_rel"],
            }]}},
        })
        self.store.replace_file_mappings(
            "qb-main", media_id, [mapping], media_id=media_id,
        )
        return mapping

    def analysis_data(self, path=None):
        path = path or self.source
        probe = {
            "format": {"size": str(path.stat().st_size), "duration": "1800", "format_name": "matroska"},
            "streams": [{
                "index": 0, "codec_type": "video", "codec_name": "h264",
                "width": 1920, "height": 1080, "field_order": "progressive",
            }, {
                "index": 1, "codec_type": "audio", "codec_name": "aac",
                "channels": 2, "sample_rate": "48000", "channel_layout": "stereo",
            }],
        }
        base = media_info.from_probe(probe, str(path))
        return {
            "base_json": json.dumps(base, ensure_ascii=False),
            "fingerprint": b"\x01\x00\x00\x00",
            "fingerprint_json": "{}",
            "version": 1,
            "source_path": str(path),
            "error": "",
            "probe_data": zlib.compress(json.dumps(probe).encode()),
            "metadata_version": media_info.VERSION,
        }

    def test_raw_probe_is_saved_with_unknown_fields_and_never_returned_by_card_list(self):
        mapping = self.add_card(media_type="movie")
        probe = {
            "format": {"size": self.source.stat().st_size, "duration": "1800"},
            "streams": [{"index": 0, "codec_type": "video", "codec_name": "hevc",
                         "side_data_list": [{"side_data_type": "Future HDR metadata", "future_value": 12}]}],
            "program_version": {"version": "test"},
            "future_field": {"opaque": ["preserve", 42]},
        }
        service = self.service()
        with patch.object(service, "_probe", return_value=probe) as runner:
            service.ensure("show", mapping)
            service.ensure("show", mapping)
        self.assertEqual(runner.call_count, 1)
        row = self.store.get_analysis_file(database.file_identity(self.source)[2])
        self.assertEqual(json.loads(zlib.decompress(row["probe_data"])), probe)
        self.assertEqual(row["metadata_version"], media_info.VERSION)
        card = self.store.list_media()["items"][0]
        self.assertNotIn("probe_data", json.dumps(card))
        self.assertNotIn("future_field", json.dumps(card))

    def test_output_version_upgrade_reuses_raw_probe_and_keeps_fingerprint_and_intro(self):
        mapping = self.add_card()
        self.save_analysis("show", mapping)
        row = self.store.list_analysis("show")[0]
        intro = {"start": 20, "end": 80}
        self.store.save_analysis_intro(row, intro, media_info.render(
            json.loads(row["base_json"]), mapping, intro,
        ))
        service = self.service()
        with patch.object(media_analysis, "METADATA_VERSION", media_info.VERSION + 1):
            with patch.object(service, "_probe", side_effect=AssertionError("must not read media")):
                with patch.object(service, "_fingerprint", side_effect=AssertionError("must reuse fingerprint")):
                    result = service.ensure("show", mapping)
        self.assertEqual(json.loads(result["intro_json"]), intro)
        self.assertEqual(result["fingerprint"], b"\x01\x00\x00\x00")
        self.assertEqual(json.loads(result["payload_json"])[0]["ZeroFingerprintConfidence"], False)

    def test_capability_upgrade_converts_saved_probe_without_reading_media(self):
        mapping = self.add_card()
        data = self.analysis_data()
        probe = json.loads(zlib.decompress(data["probe_data"]))
        probe["streams"].extend([
            {"index": 2, "codec_type": "subtitle", "codec_name": "ass"},
            {"index": 3, "codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle"},
        ])
        base = media_info.from_probe(probe, str(self.source))
        base[0]["MediaSourceInfo"]["SupportsProbing"] = True
        base[0]["MediaSourceInfo"]["MediaStreams"][2]["SupportsExternalStream"] = False
        data.update(
            base_json=json.dumps(base),
            probe_data=zlib.compress(json.dumps(probe).encode()),
            metadata_version=media_info.VERSION - 1,
        )
        self.store.save_analysis(
            "show", self.store.analysis_token("show"), mapping,
            database.file_identity(self.source)[2], data,
        )
        row = self.store.list_analysis("show")[0]
        intro = {"start": 20, "end": 80}
        self.store.save_analysis_intro(row, intro, media_info.render(base, mapping, intro))
        service = self.service()
        with patch.object(service, "_probe", side_effect=AssertionError("must reuse raw probe")):
            with patch.object(service, "_fingerprint", side_effect=AssertionError("must reuse fingerprint")):
                result = service.ensure("show", mapping)
        source = json.loads(result["payload_json"])[0]["MediaSourceInfo"]
        self.assertFalse(source["SupportsProbing"])
        self.assertTrue(source["MediaStreams"][2]["SupportsExternalStream"])
        self.assertFalse(source["MediaStreams"][3]["SupportsExternalStream"])
        self.assertEqual(json.loads(result["intro_json"]), intro)
        self.assertEqual(result["fingerprint"], data["fingerprint"])
        saved = self.store.get_analysis_file(database.file_identity(self.source)[2])
        self.assertEqual(json.loads(zlib.decompress(saved["probe_data"])), probe)
        self.assertEqual(
            self.store.get_analysis_file(database.file_identity(self.source)[2])["metadata_version"],
            media_info.VERSION,
        )

    def test_legacy_analysis_gets_one_probe_without_recalculating_fingerprint(self):
        mapping = self.add_card()
        data = self.analysis_data()
        probe = json.loads(zlib.decompress(data.pop("probe_data")))
        data.pop("metadata_version")
        self.store.save_analysis("show", self.store.analysis_token("show"), mapping,
                                 database.file_identity(self.source)[2], data)
        service = self.service()
        with patch.object(service, "_probe", return_value=probe) as runner:
            with patch.object(service, "_fingerprint", side_effect=AssertionError("must reuse fingerprint")):
                service.ensure("show", mapping)
                service.ensure("show", mapping)
        self.assertEqual(runner.call_count, 1)

    def test_schema_upgrade_keeps_legacy_analysis_data_and_is_repeatable(self):
        old_path = self.root / "old.db"
        connection = sqlite3.connect(old_path)
        try:
            with connection:
                connection.execute("""CREATE TABLE media_analysis_files (
                    identity_key TEXT PRIMARY KEY, base_json TEXT NOT NULL, fingerprint BLOB,
                    fingerprint_json TEXT NOT NULL, source_path TEXT NOT NULL,
                    version INTEGER NOT NULL, updated_at TEXT NOT NULL)""")
                connection.execute("""INSERT INTO media_analysis_files VALUES (
                    'old', '[]', X'0102', '{}', '/old.mkv', 1, 'yesterday')""")
        finally:
            connection.close()
        store = database.SQLiteStore(old_path)
        store.initialize()
        store.initialize()
        saved = store.get_analysis_file("old")
        self.assertEqual(saved["fingerprint"], b"\x01\x02")
        self.assertEqual(saved["base_json"], "[]")
        self.assertIsNone(saved["probe_data"])
        self.assertEqual(saved["metadata_version"], 0)

    def save_analysis(self, media_id, mapping):
        source, _stat, identity = database.file_identity(mapping["current_source_path"])
        token = self.store.analysis_token(media_id)
        saved = self.store.save_analysis(
            media_id, token, mapping, identity, self.analysis_data(source),
        )
        self.assertTrue(saved)
        return identity

    def test_manual_season_change_rebinds_json_and_invalidates_intro(self):
        mapping = self.add_card()
        identity = self.save_analysis("show", mapping)
        row = self.store.list_analysis("show")[0]
        intro = {"start": 20.0, "end": 80.0}
        self.assertTrue(self.store.save_analysis_intro(
            row, intro, json.loads(row["payload_json"]),
        ))

        item = self.store.get_media_item("show")
        item["season"] = 2
        mapping["new_rel"] = "Series/Season 2/Series - S02E01.mkv"
        mapping["inventory_path"] = str(
            self.root / "strm" / "Series" / "Season 2" / "Series - S02E01.strm"
        )
        item["details"]["inventory_plan"]["expected_files"][0]["new_rel"] = mapping["new_rel"]
        self.store.upsert_media_item(item)
        self.store.replace_file_mappings(
            "qb-main", "show", [mapping], media_id="show",
        )

        refreshed = self.store.list_analysis("show")[0]
        self.assertNotEqual(refreshed["group_key"], "")
        self.assertEqual(json.loads(refreshed["group_key"]), [42, 2, ""])
        self.assertEqual(json.loads(refreshed["intro_json"]), {})
        self.assertEqual(
            json.loads(refreshed["payload_json"])[0]["MediaSourceInfo"]["Name"],
            "Series - S02E01",
        )
        self.assertEqual(self.store.get_analysis_file(identity)["identity_key"], identity)

    def test_delete_card_cascades_analysis_and_finished_output_records(self):
        mapping = self.add_card()
        identity = self.save_analysis("show", mapping)
        self.store.stage_analysis_output("op", "show", 0, "/json/episode.json", "abc", None)
        self.store.set_analysis_output_state("op", "/json/episode.json", "committed")

        self.assertTrue(self.store.delete_media_item("show"))
        self.assertEqual(self.store.analysis_token("show"), "")
        self.assertEqual(self.store.list_analysis("show"), [])
        self.assertIsNone(self.store.get_analysis_file(identity))
        self.assertEqual(self.store.analysis_output_rows("show"), [])

    def test_import_writes_json_and_rollback_removes_only_its_output(self):
        mapping = self.add_card(media_type="movie")
        self.save_analysis("show", mapping)
        strm_root = self.root / "strm"
        json_root = self.root / "json"
        strm_root.mkdir()
        json_root.mkdir()
        service = media_analysis.MediaAnalysisService(
            self.store,
            {
                "media_analysis_enabled": True,
                "intro_detection_enabled": False,
                "mediainfo_path_mappings": [{
                    "strm_root": str(strm_root), "json_root": str(json_root),
                }],
            },
            threading.Event(),
            Mock(),
        )

        service.prepare_import("show", [mapping], "op")
        output = json_root / "Series" / "Season 1" / "Series - S01E01-mediainfo.json"
        self.assertTrue(output.is_file())
        self.assertEqual(
            self.store.analysis_output_rows("show", ["written"])[0]["operation_id"],
            "op",
        )

        service.rollback("show", "op")
        self.assertFalse(output.exists())
        self.assertEqual(
            self.store.analysis_output_rows("show", ["rolled_back"])[0]["operation_id"],
            "op",
        )

    def test_preexisting_sidecar_is_preserved(self):
        mapping = self.add_card(media_type="movie")
        self.save_analysis("show", mapping)
        strm_root = self.root / "strm"
        json_root = self.root / "json"
        strm_root.mkdir()
        json_root.mkdir()
        output = json_root / "Series" / "Season 1" / "Series - S01E01-mediainfo.json"
        output.parent.mkdir(parents=True)
        existing = self.analysis_data()
        existing_payload = json.loads(existing["base_json"])
        existing_payload[0]["CustomMarker"] = "keep"
        original = json.dumps(existing_payload).encode("utf-8")
        output.write_bytes(original)
        service = media_analysis.MediaAnalysisService(
            self.store,
            {
                "media_analysis_enabled": True,
                "intro_detection_enabled": False,
                "mediainfo_path_mappings": [{
                    "strm_root": str(strm_root), "json_root": str(json_root),
                }],
            },
            threading.Event(),
            Mock(),
        )

        service.prepare_import("show", [mapping], "op")

        self.assertEqual(output.read_bytes(), original)
        self.assertEqual(self.store.analysis_output_rows("show"), [])

    def test_two_distinct_episodes_are_enough_to_form_a_match_pair(self):
        base_json = self.analysis_data()["base_json"]
        first = {
            "identity_key": "file-1",
            "mapping_json": json.dumps({"new_rel": "Series/Season 1/Series - S01E01.mkv"}),
            "base_json": base_json,
        }
        second = {
            "identity_key": "file-2",
            "mapping_json": json.dumps({"new_rel": "Series/Season 1/Series - S01E02.mkv"}),
            "base_json": base_json,
        }

        self.assertEqual(intro_detection.episode(first), (1, 1))
        self.assertEqual(intro_detection.episode(second), (1, 2))
        self.assertTrue(intro_detection.compatible(first, second))

    def series_files(self, count=2):
        first = self.add_card()
        mappings = [first]
        for index in range(1, count):
            path = self.root / f"Episode.S01E{index + 1:02}.mkv"
            path.write_bytes(b"media bytes")
            mapping = self.mapping(index=index, relative=f"Series/Season 1/Series - S01E{index + 1:02}.mkv")
            mapping["current_source_path"] = str(path)
            mapping["source_relative_path"] = path.name
            mappings.append(mapping)
        self.store.replace_file_mappings("qb-main", "show", mappings, media_id="show")
        for mapping in mappings:
            path = Path(mapping["current_source_path"])
            data = self.analysis_data(path)
            data["fingerprint"] = b"\x01\x00\x00\x00" * 128
            self.store.save_analysis("show", self.store.analysis_token("show"), mapping,
                                     database.file_identity(path)[2], data)
        return mappings

    def test_intro_pairing_ignores_all_language_labels(self):
        self.series_files()
        first, second = self.store.list_analysis("show")
        for language in (None, "", "und", "cmn", "eng", "jpn"):
            with self.subTest(language=language):
                base = json.loads(second["base_json"])
                base[0]["MediaSourceInfo"]["MediaStreams"][1]["Language"] = language
                other = {**second, "base_json": json.dumps(base)}
                self.assertTrue(intro_detection.compatible(first, other))
        same_episode = {**second, "mapping_json": first["mapping_json"]}
        self.assertFalse(intro_detection.compatible(first, same_episode))
        same_file = {**second, "identity_key": first["identity_key"]}
        self.assertFalse(intro_detection.compatible(first, same_file))

    def test_different_language_labels_still_require_waveform_verification(self):
        mappings = self.series_files()
        peer = self.store.list_analysis("show")[1]
        data = self.store.get_analysis_file(peer["identity_key"])
        base = json.loads(data["base_json"])
        base[0]["MediaSourceInfo"]["MediaStreams"][1]["Language"] = "cmn"
        data["base_json"] = json.dumps(base)
        self.store.save_analysis("show", self.store.analysis_token("show"), mappings[1],
                                 peer["identity_key"], data)
        match = ({"start": 9, "end": 54}, {"start": 9, "end": 54})
        with patch.object(intro_detection, "candidates", return_value=[{}]), \
                patch.object(intro_detection, "refine", return_value=match) as verifier:
            self.service().match_card("show")
        self.assertTrue(verifier.called)
        self.assertEqual(self.summary()["intro"]["completed"], 2)
        self.assertEqual(self.summary()["intro"]["matched"], 2)

    def test_compatible_peers_are_selected_before_limit_across_query_batches(self):
        self.series_files(36)
        rows = self.store.list_analysis("show")
        with self.store.write_connection() as connection:
            for index, row in enumerate(rows):
                base = json.loads(row["base_json"])
                if index >= 2:
                    base[0]["MediaSourceInfo"]["MediaStreams"][1]["Channels"] = 6
                connection.execute("UPDATE media_analysis_files SET base_json=? WHERE identity_key=?",
                                   (json.dumps(base), row["identity_key"]))
                connection.execute("UPDATE media_analysis_links SET updated_at=? WHERE media_id=? AND file_index=?",
                                   (f"2026-01-01T00:{index:02d}:00", "show", index))
        left = self.store.list_analysis("show")[0]
        peers = self.store.analysis_peers(
            left["group_key"], left["identity_key"], limit=1,
            candidate_filter=lambda peer: intro_detection.compatible(left, peer),
        )
        self.assertEqual([peer["file_index"] for peer in peers], [1])
        with patch.object(intro_detection, "candidates", return_value=[]):
            self.service().match_card("show")
        self.assertEqual(self.store.list_analysis("show")[0]["state"], "no_intro")

    def output_service(self, *, intro_enabled=True):
        strm_root, json_root = self.root / "strm", self.root / "json"
        strm_root.mkdir(exist_ok=True)
        json_root.mkdir(exist_ok=True)
        return media_analysis.MediaAnalysisService(
            self.store, {
                "media_analysis_enabled": True, "intro_detection_enabled": intro_enabled,
                "mediainfo_path_mappings": [{"strm_root": str(strm_root), "json_root": str(json_root)}],
            }, threading.Event(), Mock(),
        )

    def test_completed_no_match_is_persisted_reused_and_written_at_import(self):
        mappings = self.series_files()
        service = self.output_service()
        with patch.object(intro_detection, "candidates", return_value=[]):
            service.match_card("show")
            for mapping in mappings:
                service.ensure("show", mapping)
            service.prepare_import("show", mappings, "op")
        rows = self.store.list_analysis("show")
        for row in rows:
            self.assertEqual(row["state"], "no_intro")
            self.assertIs(json.loads(row["payload_json"])[0]["ZeroFingerprintConfidence"], True)
        self.assertEqual(self.summary()["intro"]["state"], "no_intro")
        for output in self.store.analysis_output_rows("show"):
            self.assertIs(json.loads(Path(output["path"]).read_bytes())[0]["ZeroFingerprintConfidence"], True)
        self.assertEqual(len(self.store.analysis_output_rows("show")), 2)

    def test_single_episode_or_incompatible_peers_do_not_claim_completed_detection(self):
        mappings = self.series_files()
        peer = self.store.list_analysis("show")[1]
        data = self.store.get_analysis_file(peer["identity_key"])
        base = json.loads(data["base_json"])
        base[0]["MediaSourceInfo"]["MediaStreams"][1]["Channels"] = 6
        data["base_json"] = json.dumps(base)
        self.store.save_analysis("show", self.store.analysis_token("show"), mappings[1], peer["identity_key"], data)
        with patch.object(intro_detection, "candidates", side_effect=AssertionError("incompatible")):
            self.service().match_card("show")
        for row in self.store.list_analysis("show"):
            self.assertNotIn("ZeroFingerprintConfidence", json.loads(row["payload_json"])[0])
        self.store.replace_file_mappings("qb-main", "show", mappings[:1], media_id="show")
        self.service().match_card("show")
        self.assertNotIn("ZeroFingerprintConfidence",
                         json.loads(self.store.list_analysis("show")[0]["payload_json"])[0])

    def test_any_comparison_error_prevents_negative_flag_even_if_another_pair_succeeds(self):
        self.series_files(3)
        calls = 0
        def candidates(*_args):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise TimeoutError("comparison timed out")
            return []
        with patch.object(intro_detection, "candidates", side_effect=candidates):
            self.service().match_card("show")
        first = self.store.list_analysis("show")[0]
        self.assertIn("comparison timed out", first["error"])
        self.assertNotEqual(first["state"], "no_intro")
        self.assertNotIn("ZeroFingerprintConfidence", json.loads(first["payload_json"])[0])

    def test_missing_source_or_invalid_fingerprint_cannot_emit_negative_flag(self):
        for failure in ("missing_source", "invalid_fingerprint", "fingerprint_error", "metadata_error"):
            with self.subTest(failure=failure):
                mappings = self.series_files()
                peer = self.store.list_analysis("show")[1]
                data = self.store.get_analysis_file(peer["identity_key"])
                if failure == "missing_source":
                    Path(mappings[1]["current_source_path"]).unlink()
                elif failure == "invalid_fingerprint":
                    data["fingerprint"] = b"bad"
                elif failure == "fingerprint_error":
                    data["error"] = "片头指纹提取失败：timeout"
                else:
                    self.service()._summary("show", "probe failed", file_index=1)
                if failure in {"invalid_fingerprint", "fingerprint_error"}:
                    self.store.save_analysis("show", self.store.analysis_token("show"), mappings[1],
                                             peer["identity_key"], data)
                with patch.object(intro_detection, "candidates", return_value=[]):
                    self.service().match_card("show")
                for row in self.store.list_analysis("show"):
                    self.assertNotEqual(row["state"], "no_intro")
                    self.assertNotIn("ZeroFingerprintConfidence", json.loads(row["payload_json"])[0])
                self.store.delete_media_item("show")

    def test_stop_after_comparison_does_not_publish_negative_result(self):
        self.series_files()
        service = self.service()
        def stop(*_args):
            service.stop.set()
            return []
        with patch.object(intro_detection, "candidates", side_effect=stop):
            with self.assertRaises(media_analysis.AnalysisStopped):
                service.match_card("show")
        for row in self.store.list_analysis("show"):
            self.assertNotIn("ZeroFingerprintConfidence", json.loads(row["payload_json"])[0])

    def test_reidentification_clears_negative_flag_but_keeps_fingerprints(self):
        self.series_files()
        with patch.object(intro_detection, "candidates", return_value=[]):
            self.service().match_card("show")
        before = self.store.list_analysis("show")
        item = self.store.get_media_item("show")
        item["season"] = 2
        self.store.upsert_media_item(item)
        for old, new in zip(before, self.store.list_analysis("show")):
            self.assertEqual(old["fingerprint"], new["fingerprint"])
            self.assertEqual(new["state"], "waiting_peers")
            self.assertNotIn("ZeroFingerprintConfidence", json.loads(new["payload_json"])[0])

    def test_negative_result_cannot_overwrite_a_successful_match(self):
        self.series_files()
        row = self.store.list_analysis("show")[0]
        intro = {"start": 20, "end": 80}
        payload = media_info.render(json.loads(row["base_json"]), json.loads(row["mapping_json"]), intro)
        self.assertTrue(self.store.save_analysis_intro(row, intro, payload))
        negative = media_info.render(json.loads(row["base_json"]), {}, no_intro=True)
        self.assertFalse(self.store.save_analysis_intro(row, {}, negative))
        self.assertIs(json.loads(self.store.list_analysis("show")[0]["payload_json"])[0]["ZeroFingerprintConfidence"], False)

    def test_later_success_replaces_negative_result_with_real_intro_markers(self):
        self.series_files()
        with patch.object(intro_detection, "candidates", return_value=[]):
            self.service().match_card("show")
        match = ({"start": 20, "end": 80}, {"start": 22, "end": 82})
        with patch.object(intro_detection, "candidates", return_value=[{}]):
            with patch.object(intro_detection, "refine", return_value=match):
                self.service().match_card("show")
        for row in self.store.list_analysis("show"):
            self.assertEqual(row["state"], "ready")
            payload = json.loads(row["payload_json"])[0]
            self.assertIs(payload["ZeroFingerprintConfidence"], False)
            self.assertEqual([c["MarkerType"] for c in payload["Chapters"]], ["IntroStart", "IntroEnd"])

    def test_waveform_error_or_source_change_during_comparison_omits_negative_result(self):
        self.series_files()
        with patch.object(intro_detection, "candidates", return_value=[{}]):
            with patch.object(intro_detection, "refine", side_effect=TimeoutError("audio timed out")):
                self.service().match_card("show")
        for row in self.store.list_analysis("show"):
            self.assertNotIn("ZeroFingerprintConfidence", json.loads(row["payload_json"])[0])
            self.assertIn("audio timed out", row["error"])
        def replace_source(*_args):
            self.source.write_bytes(b"changed media content")
            return []
        with patch.object(intro_detection, "candidates", side_effect=replace_source):
            self.service().match_card("show")
        for row in self.store.list_analysis("show"):
            self.assertNotIn("ZeroFingerprintConfidence", json.loads(row["payload_json"])[0])

    def test_disabled_or_failed_metadata_import_omits_saved_negative_flag(self):
        mappings = self.series_files()
        with patch.object(intro_detection, "candidates", return_value=[]):
            self.service().match_card("show")
        service = self.output_service(intro_enabled=False)
        service.prepare_import("show", mappings[:1], "disabled")
        output = self.store.analysis_output_rows("show")[0]
        self.assertNotIn("ZeroFingerprintConfidence", json.loads(Path(output["path"]).read_bytes())[0])
        service = self.output_service()
        with patch.object(service, "ensure", side_effect=TimeoutError("probe timed out")):
            with patch.object(service, "match_card"):
                service.prepare_import("show", mappings[1:], "failed")
        output = next(row for row in self.store.analysis_output_rows("show") if row["file_index"] == 1)
        self.assertNotIn("ZeroFingerprintConfidence", json.loads(Path(output["path"]).read_bytes())[0])

    def test_invalid_decoded_audio_does_not_publish_negative_result(self):
        self.series_files()
        service = self.service()
        service.ffmpeg = "ffmpeg"
        def refine(_candidate, read_audio):
            read_audio("a", 0, 30)
            return None
        for pcm in (b"", b"bad", b"\x00\x00" * 100):
            with self.subTest(size=len(pcm)):
                with patch.object(intro_detection, "candidates", return_value=[{}]):
                    with patch.object(intro_detection, "refine", side_effect=refine):
                        with patch.object(service, "_run", return_value=pcm):
                            service.match_card("show")
                for row in self.store.list_analysis("show"):
                    self.assertNotIn("ZeroFingerprintConfidence", json.loads(row["payload_json"])[0])
                    self.assertIn("片头比较音频", row["error"])


class HashAnalysisOrderingTest(unittest.TestCase):
    def test_analysis_starts_only_after_sha1_is_persisted(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "episode.mkv"
            source.write_bytes(b"episode")
            events = []

            class Analysis:
                enabled = True

                def precompute_file(self, _media_id, _path):
                    events.append("analysis")

                def finish_precompute(self, _media_id):
                    events.append("match")

            class Store:
                media_analysis = Analysis()

                def get_media_item(self, _media_id):
                    return {"state": "identified", "downloader_id": "qb"}

                def initial_hash_paths(self, _media_id):
                    return [str(source)]

                def get_file_sha1(self, _identity):
                    return ""

                def save_file_sha1(self, *_args):
                    events.append("sha1_saved")

                def finish_hash_preparation(self, _media_id):
                    events.append("finished")

            cache = file_hashes.FileHashCache(Store(), threading.Event(), Mock())
            cache.prepare_media("media")
            self.assertLess(events.index("sha1_saved"), events.index("analysis"))
            self.assertLess(events.index("analysis"), events.index("match"))


if __name__ == "__main__":
    unittest.main()
