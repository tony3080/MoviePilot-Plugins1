"""The manual analysis probe never starts an import or publishes sidecars."""

from __future__ import annotations

import ast
import json
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import Mock


PLUGIN = Path(__file__).resolve().parents[1] / "plugins.v2/rssallinone/__init__.py"
tree = ast.parse(PLUGIN.read_text(encoding="utf-8"))
plugin_class = next(node for node in tree.body if isinstance(node, ast.ClassDef))
method = next(node for node in plugin_class.body
              if isinstance(node, ast.FunctionDef) and node.name == "api_media_analysis_test")
namespace = {"json": json, "logger": Mock()}
exec(compile(ast.Module(body=[method], type_ignores=[]), str(PLUGIN), "exec"), namespace)


class AnalysisProbeTest(unittest.TestCase):
    def setUp(self):
        self.analysis = Mock(enabled=True, intro_enabled=False)
        self.analysis.ensure.return_value = {"error": ""}
        self.analysis.destination.return_value = (Path("/json"), Path("/json/example.json"))
        self.store = Mock(media_analysis=self.analysis)
        self.store.latest_active_import_batch.return_value = None
        self.store.get_media_item.return_value = {
            "id": "show", "title": "Show", "state": "identified",
            "downloader_id": "qb", "info_hash": "abc",
        }
        self.store.list_file_mappings.return_value = [
            {"file_index": index, "inventory_path": f"/strm/{index}.strm"}
            for index in range(3)
        ]
        self.store.list_analysis.return_value = []
        self.plugin = types.SimpleNamespace(
            _require_store=lambda: self.store,
            _pending_import_lock=threading.Lock(),
            _media_action_lock=threading.Lock(),
        )

    def run_probe(self):
        return namespace["api_media_analysis_test"](self.plugin, {"media_id": "show"})

    def test_only_two_files_are_analyzed_without_upload_or_sidecar_publication(self):
        self.assertTrue(self.run_probe()["success"])
        self.assertEqual(self.analysis.ensure.call_count, 2)
        self.analysis.match_card.assert_called_once_with("show")
        self.analysis.prepare_import.assert_not_called()
        self.assertFalse(self.plugin._pending_import_lock.locked())
        self.assertFalse(self.plugin._media_action_lock.locked())

    def test_active_batch_is_not_disturbed(self):
        self.store.latest_active_import_batch.return_value = {"id": "active"}
        self.assertFalse(self.run_probe()["success"])
        self.analysis.ensure.assert_not_called()
        self.assertFalse(self.plugin._pending_import_lock.locked())

    def test_invalid_mapping_fails_before_reading_media_and_releases_locks(self):
        self.analysis.destination.side_effect = ValueError("Missing JSON mapping")
        self.assertFalse(self.run_probe()["success"])
        self.analysis.ensure.assert_not_called()
        self.assertFalse(self.plugin._pending_import_lock.locked())
        self.assertFalse(self.plugin._media_action_lock.locked())


if __name__ == "__main__":
    unittest.main()
