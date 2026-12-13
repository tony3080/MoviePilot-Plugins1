"""Static checks for the MoviePilot plugin repository contract."""

import ast
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACKAGE_PATH = ROOT / "package.v2.json"
PLUGIN_ID = "DoubanSubscribe"
PLUGIN_DIR = ROOT / "plugins.v2" / PLUGIN_ID.lower()
INIT_PATH = PLUGIN_DIR / "__init__.py"
CONFIG_PATH = PLUGIN_DIR / "src" / "components" / "Config.vue"


def class_attributes(path: Path, class_name: str) -> dict:
    """Read literal class attributes without importing MoviePilot."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            result = {}
            for item in node.body:
                if not isinstance(item, ast.Assign) or len(item.targets) != 1:
                    continue
                target = item.targets[0]
                if isinstance(target, ast.Name):
                    try:
                        result[target.id] = ast.literal_eval(item.value)
                    except (ValueError, TypeError):
                        continue
            return result
    raise AssertionError(f"Missing plugin class: {class_name}")


class RepositoryContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.package = json.loads(PACKAGE_PATH.read_text(encoding="utf-8"))
        self.metadata = self.package[PLUGIN_ID]
        self.attributes = class_attributes(INIT_PATH, PLUGIN_ID)

    def test_official_v2_layout(self) -> None:
        self.assertTrue(INIT_PATH.is_file())
        self.assertEqual(PLUGIN_DIR.name, PLUGIN_ID.lower())

    def test_required_market_metadata(self) -> None:
        required = {
            "name",
            "description",
            "version",
            "icon",
            "author",
            "level",
            "history",
        }
        self.assertFalse(required - self.metadata.keys())
        self.assertIn(self.metadata["level"], {1, 2, 3})
        self.assertIs(self.metadata.get("v2"), True)
        self.assertEqual(self.metadata.get("system_version"), ">=2.15.0")

    def test_runtime_metadata_matches_market(self) -> None:
        mappings = {
            "plugin_name": "name",
            "plugin_desc": "description",
            "plugin_icon": "icon",
            "plugin_version": "version",
            "plugin_author": "author",
            "auth_level": "level",
        }
        for runtime_key, market_key in mappings.items():
            self.assertEqual(
                self.attributes[runtime_key],
                self.metadata[market_key],
                f"{runtime_key} must match {market_key}",
            )

    def test_release_history_contains_current_version(self) -> None:
        version_key = f"v{self.metadata['version']}"
        self.assertIn(version_key, self.metadata["history"])

    def test_locked_douban_episode_contract(self) -> None:
        tree = ast.parse(INIT_PATH.read_text(encoding="utf-8"), filename=str(INIT_PATH))
        add_calls = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add"
            and any(keyword.arg == "manual_total_episode" for keyword in node.keywords)
        ]
        self.assertEqual(len(add_calls), 1, "expected one locked subscription creation call")
        keywords = {keyword.arg: keyword.value for keyword in add_calls[0].keywords}
        required = {
            "tmdbid",
            "doubanid",
            "season",
            "total_episode",
            "lack_episode",
            "manual_total_episode",
        }
        self.assertFalse(required - keywords.keys())
        self.assertEqual(ast.literal_eval(keywords["manual_total_episode"]), 1)
        self.assertIsInstance(keywords["total_episode"], ast.Name)
        self.assertEqual(keywords["total_episode"].id, "total_episode")
        self.assertIsInstance(keywords["lack_episode"], ast.Name)
        self.assertEqual(keywords["lack_episode"].id, "total_episode")

    def test_completion_takeover_and_settings_contract(self) -> None:
        source = INIT_PATH.read_text(encoding="utf-8")
        self.assertIn("ChainEventType.SubscribeCompletionCheck", source)
        self.assertIn('== PLUGIN_USERNAME', source)
        self.assertIn('"state": "S"', source)
        config = CONFIG_PATH.read_text(encoding="utf-8")
        self.assertIn('v-model.number="config.confirmation_days"', config)
        self.assertIn('v-model.number="config.minimum_year"', config)
        self.assertIn('v-model="config.media_categories"', config)
        self.assertIn('v-model="config.notify_subscription"', config)
        self.assertNotIn("minimum_score", config)
        self.assertNotIn("minimum_margin", config)
        for key in ("confirmation_days", "minimum_year", "media_categories", "notify_subscription"):
            self.assertIn(f'config.get("{key}"', source)

    def test_diagnostics_show_scores_and_legacy_evidence(self) -> None:
        page = (CONFIG_PATH.parent / "Page.vue").read_text(encoding="utf-8")
        self.assertIn('aria-label="TMDB 查询诊断"', page)
        for field in ("row.score_details", "row.evidence", "row.candidate.title",
                      "record.alternatives", "attempt.query_year", "attempt.stage"):
            self.assertIn(field, page)

    def test_detail_page_uses_official_vue_render_mode(self) -> None:
        source = INIT_PATH.read_text(encoding="utf-8")
        page_source = (PLUGIN_DIR / "src" / "components" / "Page.vue").read_text(
            encoding="utf-8",
        )
        self.assertIn('return "vue", "dist/assets"', source)
        self.assertIn("<VDataTableServer", page_source)
        self.assertIn("history/retry", page_source)
        self.assertIn("搜索处理记录", page_source)
        self.assertIn("emit('switch')", page_source)
        self.assertIn("mdi-cog-outline", page_source)
        self.assertIn("已创建订阅", page_source)
        self.assertTrue((PLUGIN_DIR / "dist" / "assets" / "remoteEntry.js").is_file())

    def test_maoyan_rank_source_is_all_network_only(self) -> None:
        source = INIT_PATH.read_text(encoding="utf-8")
        config_source = (
            PLUGIN_DIR / "src" / "components" / "Config.vue"
        ).read_text(encoding="utf-8")
        self.assertIn("MAOYAN_HEAT_URL", source)
        self.assertIn("/i/api/encrypt/dashboard/webHeatData", source)
        self.assertNotIn("&platformType=&showDate=2", source)
        self.assertIn("credentials: 'same-origin'", source)
        self.assertIn("电视剧热度榜", config_source)
        self.assertIn("网剧热度榜", config_source)
        for platform in ("腾讯", "爱奇艺", "芒果", "优酷"):
            self.assertNotIn(platform, config_source)

    def test_managed_recheck_ui_and_authenticated_api_contract(self) -> None:
        source = INIT_PATH.read_text(encoding="utf-8")
        page_source = (PLUGIN_DIR / "src" / "components" / "Page.vue").read_text(
            encoding="utf-8",
        )
        self.assertIn('"path": "/managed/recheck"', source)
        self.assertIn('"endpoint": self.api_recheck_managed', source)
        self.assertIn("managed/recheck", page_source)
        self.assertIn('aria-label="重新复核豆瓣总集数"', page_source)
        self.assertIn(":loading=\"rechecking.has(item.subscribe_id)\"", page_source)
        self.assertIn("@click=\"recheck(item)\"", page_source)
        self.assertIn("await loadOverview()", page_source)

    def test_history_search_and_durable_dedup_contract(self) -> None:
        source = INIT_PATH.read_text(encoding="utf-8")
        self.assertIn('"path": "/history/search"', source)
        self.assertIn('"path": "/history/retry"', source)
        self.assertIn("RECENT_HISTORY_LIMIT = 50", source)
        self.assertIn('self.save_data("processed_items"', source)
        self.assertIn("exist_history(", source)
        self.assertNotIn("history[-500:]", source)

    def test_managed_recheck_icon_is_in_fixed_title_column(self) -> None:
        page_source = (PLUGIN_DIR / "src" / "components" / "Page.vue").read_text(
            encoding="utf-8",
        )
        headers = page_source.split("const managedHeaders = [", 1)[1].split("]", 1)[0]
        self.assertIn("key: 'title', width: 240, minWidth: 240, fixed: true", headers)
        self.assertNotIn("key: 'actions'", headers)
        managed_view = page_source.split('<VWindowItem value="managed">', 1)[1].split(
            "</VWindowItem>", 1,
        )[0]
        self.assertIn('class="managed-title-row"', managed_view)
        self.assertIn('class="managed-recheck"', managed_view)
        self.assertIn('icon="mdi-refresh"', managed_view)
        self.assertNotIn("#item.actions", managed_view)
        self.assertIn(':mobile="false"', managed_view)

    def test_unknown_total_periodic_resolution_contract(self) -> None:
        source = INIT_PATH.read_text(encoding="utf-8")
        self.assertIn("UNKNOWN_TOTAL_EPISODE = 100", source)
        self.assertIn('"status": "awaiting_douban_total"', source)
        self.assertIn("def _process_pending_totals", source)
        self.assertIn('"total_pending": False', source)

    def test_managed_numeric_columns_use_compact_widths(self) -> None:
        page_source = (PLUGIN_DIR / "src" / "components" / "Page.vue").read_text(
            encoding="utf-8",
        )
        expected_widths = {
            "season": 64,
            "expected_total": 104,
            "observed_progress": 96,
            "tmdb_check": 128,
            "douban_rechecked_total": 100,
        }
        for key, width in expected_widths.items():
            self.assertIn(
                f"key: '{key}', width: {width}, minWidth: {width}",
                page_source,
            )
        self.assertIn("min-width: 1328px", page_source)

    def test_daily_supplement_contract(self) -> None:
        source = INIT_PATH.read_text(encoding="utf-8")
        self.assertIn('DAILY_SUPPLEMENT_SNAPSHOT_CRON = "0 8 * * *"', source)
        self.assertIn("SUPPLEMENT_SEARCH_INTERVAL_SECONDS = 120", source)
        self.assertIn('v-model="config.supplement_cron"', CONFIG_PATH.read_text(encoding="utf-8"))
        self.assertIn('config.get("supplement_cron"', source)
        self.assertIn('"id": "DoubanSubscribe.SupplementSnapshot"', source)
        self.assertIn('"id": "DoubanSubscribe.SupplementSearch"', source)
        self.assertIn('SubscribeOper().list(state="N,R,P")', source)
        self.assertIn("TmdbChain().tmdb_episodes(", source)
        self.assertIn("SubscribeChain().search(sid=subscribe_id, manual=True)", source)
        self.assertIn("time.sleep(SUPPLEMENT_SEARCH_INTERVAL_SECONDS)", source)


if __name__ == "__main__":
    unittest.main()
