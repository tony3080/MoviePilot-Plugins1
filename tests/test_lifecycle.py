"""Host-isolated tests for the managed subscription lifecycle."""

import importlib.util
import datetime
import json
import sys
import types
import unittest
from enum import Enum
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = ROOT / "plugins.v2" / "doubansubscribe"


def _module(name: str) -> types.ModuleType:
    value = types.ModuleType(name)
    sys.modules[name] = value
    return value


apscheduler = _module("apscheduler")
apscheduler_triggers = _module("apscheduler.triggers")
apscheduler_cron = _module("apscheduler.triggers.cron")


class CronTrigger:
    @classmethod
    def from_crontab(cls, value):
        return value


apscheduler_cron.CronTrigger = CronTrigger

app = _module("app")
app_core = _module("app.core")
app_core_event = _module("app.core.event")
app_core_config = _module("app.core.config")
app_core_metainfo = _module("app.core.metainfo")
app_db = _module("app.db")
app_db_models = _module("app.db.models")
app_db_models_subscribe = _module("app.db.models.subscribe")
app_db_subscribe_oper = _module("app.db.subscribe_oper")
app_log = _module("app.log")
app_plugins = _module("app.plugins")
app_schemas = _module("app.schemas")
app_schemas_types = _module("app.schemas.types")
app_chain = _module("app.chain")
app_chain_subscribe = _module("app.chain.subscribe")
app_chain_tmdb = _module("app.chain.tmdb")
app_utils = _module("app.utils")
app_utils_http = _module("app.utils.http")


class Event:
    def __init__(self, event_data=None):
        self.event_data = event_data


class EventManager:
    @staticmethod
    def register(*_args, **_kwargs):
        return lambda function: function


app_core_event.Event = Event
app_core_event.eventmanager = EventManager()
app_core_config.settings = types.SimpleNamespace(PROXY=None)


class MetaInfo:
    def __init__(self, title):
        self.title = title


app_core_metainfo.MetaInfo = MetaInfo


class Subscribe:
    manual_total_episode = 1


app_db_models_subscribe.Subscribe = Subscribe


class PlaceholderSubscribeOper:
    pass


app_db_subscribe_oper.SubscribeOper = PlaceholderSubscribeOper


class Logger:
    @staticmethod
    def info(*_args, **_kwargs):
        return None

    @staticmethod
    def error(*_args, **_kwargs):
        return None

    @staticmethod
    def warning(*_args, **_kwargs):
        return None


app_log.logger = Logger()


class PluginBase:
    def __init__(self, *_args, **_kwargs):
        self._plugin_data = {}
        self.chain = types.SimpleNamespace()

    def get_data(self, key):
        return self._plugin_data.get(key)

    def save_data(self, key, value):
        self._plugin_data[key] = value

    def update_config(self, value):
        self._config = value


app_plugins._PluginBase = PluginBase


class SubscribeCompletionCheckEventData:
    def __init__(self, subscribe=None, mediainfo=None, meta=None):
        self.subscribe = subscribe
        self.mediainfo = mediainfo
        self.meta = meta
        self.cancel = False
        self.source = ""
        self.reason = ""


app_schemas.SubscribeCompletionCheckEventData = SubscribeCompletionCheckEventData


class LimitException(Exception):
    pass


app_schemas.LimitException = LimitException


class ChainEventType(Enum):
    SubscribeCompletionCheck = "subscribe.completion.check"


class MediaType(Enum):
    TV = "电视剧"


app_schemas_types.ChainEventType = ChainEventType
app_schemas_types.MediaType = MediaType


class PlaceholderSubscribeChain:
    pass


app_chain_subscribe.SubscribeChain = PlaceholderSubscribeChain


class PlaceholderTmdbChain:
    pass


app_chain_tmdb.TmdbChain = PlaceholderTmdbChain


class RequestUtils:
    pass


app_utils_http.RequestUtils = RequestUtils

SPEC = importlib.util.spec_from_file_location(
    "doubansubscribe",
    PLUGIN_DIR / "__init__.py",
    submodule_search_locations=[str(PLUGIN_DIR)],
)
plugin_module = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = plugin_module
SPEC.loader.exec_module(plugin_module)


class FakeSubscribe:
    def __init__(self, subscribe_id: int, username: str = "豆瓣订阅助手"):
        self.id = subscribe_id
        self.name = "测试剧"
        self.tmdbid = 123
        self.doubanid = "456"
        self.season = 1
        self.episode_group = None
        self.type = MediaType.TV.value
        self.total_episode = 40
        self.lack_episode = 0
        self.manual_total_episode = 1
        self.state = "R"
        self.username = username
        self.last_update = "2026-07-01 08:00:00"
        self.date = "2026-06-01 08:00:00"


class FakeSubscribeOper:
    records = {}
    history = set()

    def list(self, state=None):
        records = list(self.records.values())
        if not state:
            return records
        states = set(str(state).split(","))
        return [record for record in records if record.state in states]

    def get(self, subscribe_id):
        return self.records.get(int(subscribe_id))

    def get_by(self, type=None, season=None, tmdbid=None):
        return next(
            (
                record for record in self.records.values()
                if record.type == type
                and record.season == season
                and record.tmdbid == tmdbid
            ),
            None,
        )

    def exist_history(self, tmdbid=None, season=None):
        return (tmdbid, season) in self.history

    def update(self, subscribe_id, payload):
        subscribe = self.get(subscribe_id)
        if subscribe:
            for key, value in payload.items():
                setattr(subscribe, key, value)
        return subscribe

    def delete(self, subscribe_id):
        return self.records.pop(int(subscribe_id), None)


class FakeSubscribeChain:
    search_calls = []
    finish_calls = []
    add_calls = []
    finish_error = None

    def search(self, **kwargs):
        self.search_calls.append(kwargs)

    def finish_subscribe_or_not(self, **kwargs):
        self.finish_calls.append(kwargs)
        if self.finish_error:
            raise self.finish_error
        FakeSubscribeOper().delete(kwargs["subscribe"].id)

    def add(self, **kwargs):
        self.add_calls.append(kwargs)
        return None, "unexpected add"


class FakeTmdbChain:
    episodes = {}
    seasons = {}
    calls = []

    def tmdb_episodes(self, **kwargs):
        self.calls.append(kwargs)
        key = (
            kwargs.get("tmdbid"),
            kwargs.get("season"),
            kwargs.get("episode_group"),
        )
        return self.episodes.get(key, [])

    def tmdb_seasons(self, tmdbid):
        self.calls.append({"tmdbid": tmdbid, "method": "tmdb_seasons"})
        return self.seasons.get(tmdbid, [])


class ManagedSubscriptionLifecycleTest(unittest.TestCase):
    def setUp(self) -> None:
        FakeSubscribeOper.records = {}
        FakeSubscribeOper.history = set()
        FakeSubscribeChain.search_calls = []
        FakeSubscribeChain.finish_calls = []
        FakeSubscribeChain.add_calls = []
        FakeSubscribeChain.finish_error = None
        FakeTmdbChain.episodes = {}
        FakeTmdbChain.seasons = {}
        FakeTmdbChain.calls = []
        plugin_module.SubscribeOper = FakeSubscribeOper
        plugin_module.SubscribeChain = FakeSubscribeChain
        plugin_module.TmdbChain = FakeTmdbChain
        self.plugin = plugin_module.DoubanSubscribe()
        self.plugin.init_plugin({
            "enabled": True,
            "confirmation_days": 7,
            "rss_urls": "https://example.test/feed",
        })
        self.plugin._tmdb_raw_tv_search = lambda _title, _year: []

    def _complete(self, subscribe: FakeSubscribe):
        FakeSubscribeOper.records[subscribe.id] = subscribe
        event_data = SubscribeCompletionCheckEventData(subscribe=subscribe)
        self.plugin.on_subscribe_completion_check(Event(event_data))
        return event_data

    def _make_due(self, subscribe_id: int) -> None:
        self.plugin._upsert_managed({
            "subscribe_id": subscribe_id,
            "check_after": "2000-01-01T00:00:00+08:00",
            "confirmation_deadline": "2000-01-01T00:00:00+08:00",
        })

    def test_completion_pauses_card_and_increased_douban_total_resumes(self) -> None:
        subscribe = FakeSubscribe(1)
        event_data = self._complete(subscribe)

        self.assertTrue(event_data.cancel)
        self.assertEqual(subscribe.state, "S")
        self.assertEqual(
            self.plugin._managed_record(1)["status"],
            "waiting_confirmation",
        )

        self._make_due(1)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 44},
        )
        summary = self.plugin._process_due_confirmations()

        self.assertEqual(summary["resumed"], 1)
        self.assertEqual(subscribe.total_episode, 44)
        self.assertEqual(subscribe.lack_episode, 4)
        self.assertEqual(subscribe.state, "R")
        self.assertEqual(FakeSubscribeChain.search_calls[0]["sid"], 1)
        self.assertFalse(FakeSubscribeChain.search_calls[0]["manual"])

    def test_completion_checks_douban_on_pause_day_and_schedules_next_day(self) -> None:
        subscribe = FakeSubscribe(101)
        completed_at = datetime.datetime(
            2026, 8, 1, 8, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
        )
        self._complete(subscribe)
        managed = self.plugin._managed_record(101)
        managed["check_after"] = completed_at.isoformat()
        self.plugin._upsert_managed(managed)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 40},
        )

        with patch.object(self.plugin, "_now_datetime", return_value=completed_at):
            summary = self.plugin._process_due_confirmations()

        self.assertEqual(summary["confirmations"], 1)
        self.assertEqual(summary["completed"], 0)
        managed = self.plugin._managed_record(101)
        self.assertEqual(managed["status"], "waiting_confirmation")
        self.assertEqual(managed["last_douban_check_date"], "2026-08-01")
        self.assertEqual(
            self.plugin._parse_datetime(managed["check_after"]).date().isoformat(),
            "2026-08-02",
        )
        self.assertEqual(subscribe.state, "S")

    def test_same_day_confirmation_does_not_query_douban_twice(self) -> None:
        subscribe = FakeSubscribe(102)
        self._complete(subscribe)
        managed = self.plugin._managed_record(102)
        managed["check_after"] = "2026-08-01T08:00:00+08:00"
        self.plugin._upsert_managed(managed)
        calls = []
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: (
                calls.append(True) or {"episodes_count": 40}
            ),
        )
        now = datetime.datetime(
            2026, 8, 1, 23, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
        )
        with patch.object(self.plugin, "_now_datetime", return_value=now):
            self.plugin._process_due_confirmations()
            self.plugin._process_due_confirmations()

        self.assertEqual(len(calls), 1)

    def test_daily_confirmation_resumes_when_douban_total_increases(self) -> None:
        subscribe = FakeSubscribe(103)
        self._complete(subscribe)
        managed = self.plugin._managed_record(103)
        managed["check_after"] = "2026-08-02T08:00:00+08:00"
        self.plugin._upsert_managed(managed)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 44},
        )
        now = datetime.datetime(
            2026, 8, 2, 8, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
        )
        with patch.object(self.plugin, "_now_datetime", return_value=now):
            summary = self.plugin._process_due_confirmations()

        self.assertEqual(summary["resumed"], 1)
        self.assertEqual(subscribe.total_episode, 44)
        self.assertEqual(subscribe.state, "R")
        self.assertEqual(self.plugin._managed_record(103)["status"], "active")

    def test_confirmation_deadline_completes_and_removes_card(self) -> None:
        subscribe = FakeSubscribe(104)
        self._complete(subscribe)
        managed = self.plugin._managed_record(104)
        managed["confirmation_deadline"] = "2026-08-07T08:00:00+08:00"
        managed["check_after"] = "2026-08-07T08:00:00+08:00"
        self.plugin._upsert_managed(managed)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 40},
            recognize_media=lambda **_kwargs: types.SimpleNamespace(
                type=MediaType.TV,
                title_year="测试剧 (2026)",
            ),
        )
        now = datetime.datetime(
            2026, 8, 7, 8, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
        )
        with patch.object(self.plugin, "_now_datetime", return_value=now):
            summary = self.plugin._process_due_confirmations()

        self.assertEqual(summary["completed"], 1)
        self.assertIsNone(FakeSubscribeOper().get(104))
        self.assertEqual(self.plugin._managed_record(104)["status"], "completed")

    def test_started_item_without_total_uses_provisional_100_subscription(self) -> None:
        item = plugin_module.FeedItem(
            title="测试新剧",
            source_url="https://example.test/feed",
            douban_id="654321",
        )
        candidate = plugin_module.TmdbCandidate(
            tmdb_id=321,
            title="测试新剧",
            season=1,
        )
        winner = plugin_module.ScoredCandidate(
            candidate=candidate,
            identity_score=60,
            structure_score=30,
            score=90,
        )
        decision = plugin_module.MatchDecision(
            accepted=True,
            status="matched",
            reason="matched",
            winner=winner,
        )
        mediainfo = types.SimpleNamespace(tmdb_id=321, title="测试新剧")
        captured = {}
        self.plugin._resolve_douban = lambda _item: {
            "id": "654321",
            "title": "测试新剧",
            "year": "2026",
            "countries": ["中国大陆"],
            "is_released": True,
        }
        self.plugin._match_tmdb = lambda *_args: (
            decision,
            {(321, 1): mediainfo},
            [],
        )
        self.plugin._create_subscription = lambda **kwargs: (
            captured.update(kwargs)
            or {
                "status": "subscribed",
                "subscribe_id": 88,
                "reason": "created",
                "locked": True,
                "managed": True,
            }
        )

        record = self.plugin._process_item(item)

        self.assertEqual(record["status"], "subscribed")
        self.assertTrue(record["airing_started"])
        self.assertTrue(record["total_pending"])
        self.assertEqual(captured["total_episode"], 100)
        self.assertTrue(captured["total_pending"])

    def test_disabled_category_is_cached_before_imdb_and_tmdb(self) -> None:
        item = plugin_module.FeedItem(
            title="碧蓝之海 第三季",
            guid="maoyan:tv:37425956",
            source_url="https://piaofang.maoyan.com/test",
        )
        self.plugin._media_categories = ["domestic"]
        self.plugin._resolve_douban = lambda _item: {
            "id": "37425956",
            "title": "碧蓝之海 第三季",
            "year": "2026",
            "episodes_count": 12,
            "countries": ["日本"],
        }
        self.plugin._resolve_douban_imdb_id = lambda _info: self.fail(
            "地区跳过前不应读取 IMDb 信息页"
        )
        self.plugin._match_tmdb = lambda *_args: self.fail(
            "地区跳过后不应查询 TMDB"
        )

        record = self.plugin._process_item(item)

        self.assertEqual(record["status"], "category_skipped")
        self.assertEqual(record["category"], "japan_korea")
        cached = self.plugin.get_data(plugin_module.CATEGORY_SKIP_DATA_KEY)
        self.assertEqual(cached[item.key]["douban_id"], "37425956")
        self.assertEqual(cached["douban:37425956"]["category"], "japan_korea")

    def test_minimum_year_skips_old_show_before_imdb_and_tmdb(self) -> None:
        item = plugin_module.FeedItem(
            title="旧剧",
            guid="maoyan:tv:old-2025",
        )
        self.plugin._minimum_year = 2026
        self.plugin._resolve_douban = lambda _item: {
            "id": "20250001",
            "title": "旧剧",
            "year": "2025",
            "episodes_count": 20,
            "countries": ["中国大陆"],
        }
        self.plugin._resolve_douban_imdb_id = lambda _info: self.fail(
            "年份跳过前不应读取 IMDb 信息页"
        )
        self.plugin._match_tmdb = lambda *_args: self.fail(
            "年份跳过后不应查询 TMDB"
        )

        record = self.plugin._process_item(item)

        self.assertEqual(record["status"], "year_skipped")
        self.assertEqual(record["douban_year"], 2025)
        self.assertIn("早于设定下限 2026", record["reason"])
        cached = self.plugin.get_data(plugin_module.YEAR_SKIP_DATA_KEY)
        self.assertEqual(cached[item.key]["douban_year"], 2025)
        self.assertEqual(cached["douban:20250001"]["douban_id"], "20250001")

    def test_minimum_year_is_inclusive(self) -> None:
        item = plugin_module.FeedItem(title="当年新剧", douban_id="20260001")
        self.plugin._minimum_year = 2026
        self.plugin._resolve_douban = lambda _item: {
            "id": "20260001",
            "title": "当年新剧",
            "year": "2026",
            "episodes_count": 12,
            "countries": ["中国大陆"],
        }
        self.plugin._resolve_douban_imdb_id = lambda _info: None
        tmdb_calls = []

        def match_tmdb(*_args):
            tmdb_calls.append(True)
            return (
                plugin_module.MatchDecision(False, "no_candidate", "test"),
                {},
                [],
            )

        self.plugin._match_tmdb = match_tmdb

        record = self.plugin._process_item(item)

        self.assertEqual(record["status"], "no_candidate")
        self.assertEqual(tmdb_calls, [True])

    def test_release_year_falls_back_to_douban_pubdate(self) -> None:
        self.assertEqual(
            self.plugin._douban_release_year({
                "pubdate": ["2026-08-01(中国大陆)"],
            }),
            2026,
        )
        self.assertIsNone(self.plugin._douban_release_year({"year": "未知"}))

    def test_year_cache_skips_until_minimum_is_lowered(self) -> None:
        item = plugin_module.FeedItem(
            title="缓存旧剧",
            douban_id="20250002",
        )
        self.plugin._minimum_year = 2026
        self.plugin.save_data(plugin_module.YEAR_SKIP_DATA_KEY, {
            item.key: {
                "douban_id": "20250002",
                "douban_title": item.title,
                "douban_year": 2025,
                "category": "domestic",
            },
        })
        self.plugin._process_item = lambda _item: self.fail(
            "年份缓存命中时不应重新处理"
        )
        first_summary = {
            "items": 0,
            "subscribed": 0,
            "existing": 0,
            "skipped": 0,
            "failed": 0,
        }
        history = []

        self.plugin._process_source_items(
            items=[item],
            history=history,
            processed_items={},
            completed_keys=set(),
            summary=first_summary,
        )

        self.assertEqual(first_summary["skipped"], 1)
        self.assertEqual(history[0]["status"], "year_skipped")
        self.assertIn("年份缓存命中，未请求豆瓣", history[0]["reason"])

        calls = []
        self.plugin._minimum_year = 2025
        self.plugin._process_item = lambda value: (
            calls.append(value.key)
            or {**value.to_dict(), "status": "no_candidate", "reason": "test"}
        )
        second_summary = {
            "items": 0,
            "subscribed": 0,
            "existing": 0,
            "skipped": 0,
            "failed": 0,
        }
        self.plugin._process_source_items(
            items=[item],
            history=[],
            processed_items={},
            completed_keys=set(),
            summary=second_summary,
        )

        self.assertEqual(calls, [item.key])
        self.assertEqual(second_summary["failed"], 1)

    def test_category_cache_skips_next_source_run_without_processing(self) -> None:
        item = plugin_module.FeedItem(
            title="X战警97 第二季",
            guid="maoyan:tv:36010991",
            source_url="https://piaofang.maoyan.com/test",
        )
        self.plugin._media_categories = ["domestic"]
        previous_history = [{
            **item.to_dict(),
            "status": "category_skipped",
            "reason": "欧美剧未在订阅类型中启用",
            "time": "2026-07-29T09:01:49+08:00",
            "douban_id": "36010991",
            "douban_title": item.title,
            "douban_total": 9,
            "category": "western",
            "countries": ["美国"],
        }]
        self.plugin.save_data("history", previous_history)
        self.assertIsNone(self.plugin.get_data(plugin_module.CATEGORY_SKIP_DATA_KEY))
        self.plugin._process_item = lambda _item: self.fail(
            "历史迁移后的地区缓存不应进入豆瓣处理流程"
        )
        summary = {
            "items": 0,
            "subscribed": 0,
            "existing": 0,
            "skipped": 0,
            "failed": 0,
        }

        stopped = self.plugin._process_source_items(
            items=[item],
            history=previous_history,
            processed_items={},
            completed_keys=set(),
            summary=summary,
        )

        self.assertFalse(stopped)
        self.assertEqual(summary["skipped"], 1)
        self.assertEqual(previous_history[0]["status"], "category_skipped")
        self.assertIn("地区缓存命中，未请求豆瓣", previous_history[0]["reason"])
        migrated = self.plugin.get_data(plugin_module.CATEGORY_SKIP_DATA_KEY)
        self.assertEqual(migrated[item.key]["douban_id"], "36010991")
        self.assertEqual(migrated["douban:36010991"]["category"], "western")

    def test_enabling_cached_category_reenters_processing(self) -> None:
        item = plugin_module.FeedItem(
            title="穹庐下的魔女",
            douban_id="37315819",
        )
        self.plugin.save_data(plugin_module.CATEGORY_SKIP_DATA_KEY, {
            item.key: {
                "douban_id": "37315819",
                "category": "japan_korea",
            },
        })
        self.plugin._media_categories = ["domestic", "japan_korea"]
        calls = []

        def process_item(value):
            calls.append(value.key)
            return {
                **value.to_dict(),
                "status": "no_candidate",
                "reason": "test",
            }

        self.plugin._process_item = process_item
        summary = {
            "items": 0,
            "subscribed": 0,
            "existing": 0,
            "skipped": 0,
            "failed": 0,
        }

        self.plugin._process_source_items(
            items=[item],
            history=[],
            processed_items={},
            completed_keys=set(),
            summary=summary,
        )

        self.assertEqual(calls, [item.key])
        self.assertEqual(summary["failed"], 1)

    def test_douban_alias_reuses_category_skip_across_sources(self) -> None:
        maoyan_item = plugin_module.FeedItem(
            title="斯图尔特未能拯救宇宙",
            guid="maoyan:web:36358245",
        )
        self.plugin._media_categories = ["domestic"]
        self.plugin._remember_category_skip(maoyan_item, {
            "title": maoyan_item.title,
            "douban_id": "36358245",
            "douban_title": maoyan_item.title,
            "douban_total": 10,
            "category": "western",
            "countries": ["美国"],
            "status": "category_skipped",
            "time": "2026-07-29T09:01:43+08:00",
        })
        rss_item = plugin_module.FeedItem(
            title="Stuart Fails to Save the Universe",
            douban_id="36358245",
            source_url="https://example.test/feed",
        )

        cached = self.plugin._cached_category_skip(rss_item)

        self.assertIsNotNone(cached)
        self.assertEqual(cached["douban_id"], "36358245")
        self.assertEqual(cached["category"], "western")

    def test_pending_total_is_replaced_and_progress_is_preserved(self) -> None:
        subscribe = FakeSubscribe(8)
        subscribe.total_episode = 100
        subscribe.lack_episode = 90
        FakeSubscribeOper.records[8] = subscribe
        self.plugin._upsert_managed({
            "subscribe_id": 8,
            "title": subscribe.name,
            "douban_id": subscribe.doubanid,
            "tmdb_id": subscribe.tmdbid,
            "season": 1,
            "expected_total": 100,
            "status": "awaiting_douban_total",
            "total_pending": True,
        })
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 40},
        )

        summary = self.plugin._process_pending_totals()

        self.assertEqual(summary["pending_total_checks"], 1)
        self.assertEqual(summary["totals_resolved"], 1)
        self.assertEqual(subscribe.total_episode, 40)
        self.assertEqual(subscribe.lack_episode, 30)
        self.assertEqual(subscribe.state, "R")
        managed = self.plugin._managed_record(8)
        self.assertFalse(managed["total_pending"])
        self.assertEqual(managed["expected_total"], 40)
        self.assertEqual(managed["status"], "active")
        self.assertEqual(FakeSubscribeChain.search_calls[0]["sid"], 8)

    def test_pending_total_stays_at_100_until_douban_resolves(self) -> None:
        subscribe = FakeSubscribe(9)
        subscribe.total_episode = 100
        subscribe.lack_episode = 87
        FakeSubscribeOper.records[9] = subscribe
        self.plugin._upsert_managed({
            "subscribe_id": 9,
            "title": subscribe.name,
            "douban_id": subscribe.doubanid,
            "tmdb_id": subscribe.tmdbid,
            "season": 1,
            "expected_total": 100,
            "status": "awaiting_douban_total",
            "total_pending": True,
        })
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {},
        )

        summary = self.plugin._process_pending_totals()

        self.assertEqual(summary["pending_total_checks"], 1)
        self.assertEqual(summary["totals_resolved"], 0)
        self.assertEqual(subscribe.total_episode, 100)
        self.assertEqual(subscribe.lack_episode, 87)
        self.assertTrue(self.plugin._managed_record(9)["total_pending"])
        self.assertFalse(FakeSubscribeChain.search_calls)

    def test_pending_total_completion_keeps_card_for_periodic_recheck(self) -> None:
        subscribe = FakeSubscribe(10)
        subscribe.total_episode = 100
        subscribe.lack_episode = 0
        self.plugin._upsert_managed({
            "subscribe_id": 10,
            "title": subscribe.name,
            "douban_id": subscribe.doubanid,
            "tmdb_id": subscribe.tmdbid,
            "season": 1,
            "expected_total": 100,
            "status": "awaiting_douban_total",
            "total_pending": True,
        })

        event_data = self._complete(subscribe)

        self.assertTrue(event_data.cancel)
        self.assertEqual(subscribe.state, "S")
        managed = self.plugin._managed_record(10)
        self.assertEqual(managed["status"], "awaiting_douban_total")
        self.assertTrue(managed["total_pending"])
        self.assertTrue(managed["pending_completed"])

    def test_manually_paused_pending_total_is_not_resumed(self) -> None:
        subscribe = FakeSubscribe(11)
        subscribe.total_episode = 100
        subscribe.lack_episode = 75
        subscribe.state = "S"
        FakeSubscribeOper.records[11] = subscribe
        self.plugin._upsert_managed({
            "subscribe_id": 11,
            "title": subscribe.name,
            "douban_id": subscribe.doubanid,
            "tmdb_id": subscribe.tmdbid,
            "season": 1,
            "expected_total": 100,
            "status": "awaiting_douban_total",
            "total_pending": True,
        })
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: self.fail("手动暂停后不应再查询豆瓣"),
        )

        summary = self.plugin._process_pending_totals()

        self.assertEqual(summary["pending_total_checks"], 1)
        self.assertEqual(summary["totals_resolved"], 0)
        self.assertEqual(subscribe.total_episode, 100)
        self.assertEqual(subscribe.lack_episode, 75)
        self.assertEqual(subscribe.state, "S")
        managed = self.plugin._managed_record(11)
        self.assertEqual(managed["status"], "manual_review")
        self.assertTrue(managed["total_pending"])
        self.assertFalse(FakeSubscribeChain.search_calls)

    def test_unchanged_douban_total_normally_completes_and_removes_card(self) -> None:
        subscribe = FakeSubscribe(2)
        self._complete(subscribe)
        self._make_due(2)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 40},
            recognize_media=lambda **_kwargs: types.SimpleNamespace(
                type=MediaType.TV,
                title_year="测试剧 (2026)",
            ),
        )

        summary = self.plugin._process_due_confirmations()

        self.assertEqual(summary["completed"], 1)
        self.assertIsNone(FakeSubscribeOper().get(2))
        self.assertEqual(self.plugin._managed_record(2)["status"], "completed")
        self.assertFalse(FakeSubscribeChain.search_calls)
        self.assertEqual(len(FakeSubscribeChain.finish_calls), 1)

    def test_decreased_douban_total_is_also_treated_as_not_increased(self) -> None:
        subscribe = FakeSubscribe(7)
        self._complete(subscribe)
        self._make_due(7)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 36},
            recognize_media=lambda **_kwargs: types.SimpleNamespace(
                type=MediaType.TV,
                title_year="测试剧 (2026)",
            ),
        )

        summary = self.plugin._process_due_confirmations()

        self.assertEqual(summary["completed"], 1)
        self.assertIsNone(FakeSubscribeOper().get(7))
        self.assertFalse(FakeSubscribeChain.search_calls)

    def test_stale_subscription_shrinks_and_completes_when_all_totals_agree(self) -> None:
        subscribe = FakeSubscribe(70)
        subscribe.total_episode = 26
        subscribe.lack_episode = 2
        FakeSubscribeOper.records[70] = subscribe
        self.plugin._register_managed_subscription(
            subscribe_id=70,
            title=subscribe.name,
            tmdb_id=subscribe.tmdbid,
            douban_id=subscribe.doubanid,
            season=subscribe.season,
            expected_total=26,
            category="domestic",
            status="active",
            reason="订阅中",
        )
        FakeTmdbChain.seasons[123] = [types.SimpleNamespace(
            season_number=1,
            episode_count=24,
        )]
        FakeTmdbChain.episodes[(123, 1, None)] = []
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 24},
            recognize_media=lambda **_kwargs: types.SimpleNamespace(
                type=MediaType.TV,
                title_year="测试剧 (2026)",
                status="Ended",
            ),
        )
        now = datetime.datetime(
            2026, 7, 31, 9, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
        )

        with patch.object(self.plugin, "_now_datetime", return_value=now):
            summary = self.plugin._process_stale_subscriptions()

        self.assertEqual(summary["stale_completed"], 1)
        self.assertIsNone(FakeSubscribeOper().get(70))
        record = self.plugin._managed_record(70)
        self.assertEqual(record["expected_total"], 24)
        self.assertEqual(record["douban_rechecked_total"], 24)
        self.assertEqual(record["tmdb_season_finished"], "")
        self.assertEqual(record["tmdb_status"], "")
        self.assertEqual(record["status"], "completed")

    def test_stale_subscription_completes_when_totals_agree_even_if_series_is_returning(self) -> None:
        subscribe = FakeSubscribe(71)
        subscribe.total_episode = 26
        subscribe.lack_episode = 2
        FakeSubscribeOper.records[71] = subscribe
        self.plugin._register_managed_subscription(
            subscribe_id=71,
            title=subscribe.name,
            tmdb_id=subscribe.tmdbid,
            douban_id=subscribe.doubanid,
            season=subscribe.season,
            expected_total=26,
            category="domestic",
            status="active",
            reason="订阅中",
        )
        FakeTmdbChain.seasons[123] = [types.SimpleNamespace(
            season_number=1,
            episode_count=24,
        )]
        FakeTmdbChain.episodes[(123, 1, None)] = [
            types.SimpleNamespace(
                episode_number=number,
                air_date=f"2026-07-{number:02d}",
            )
            for number in range(1, 24)
        ]
        douban_calls = []
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **kwargs: (douban_calls.append(kwargs) or {"episodes_count": 24}),
            recognize_media=lambda **_kwargs: types.SimpleNamespace(
                status="Returning Series",
            ),
        )
        now = datetime.datetime(
            2026, 7, 31, 9, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
        )

        with patch.object(self.plugin, "_now_datetime", return_value=now):
            summary = self.plugin._process_stale_subscriptions()

        self.assertEqual(summary["stale_completed"], 1)
        self.assertIsNone(FakeSubscribeOper().get(71))
        self.assertTrue(douban_calls)
        self.assertEqual(self.plugin._managed_record(71)["tmdb_season_finished"], "")

    def test_stale_subscription_allows_two_episode_tmdb_surplus_to_converge(self) -> None:
        subscribe = FakeSubscribe(75)
        subscribe.total_episode = 31
        subscribe.lack_episode = 1
        FakeSubscribeOper.records[75] = subscribe
        self.plugin._register_managed_subscription(
            subscribe_id=75,
            title=subscribe.name,
            tmdb_id=subscribe.tmdbid,
            douban_id=subscribe.doubanid,
            season=subscribe.season,
            expected_total=31,
            category="domestic",
            status="active",
            reason="订阅中",
        )
        FakeTmdbChain.seasons[123] = [types.SimpleNamespace(
            season_number=1,
            episode_count=31,
        )]
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 30},
            recognize_media=lambda **_kwargs: types.SimpleNamespace(
                type=MediaType.TV,
                title_year="测试剧 (2026)",
            ),
        )
        now = datetime.datetime(
            2026, 7, 31, 9, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
        )

        with patch.object(self.plugin, "_now_datetime", return_value=now):
            summary = self.plugin._process_stale_subscriptions()

        self.assertEqual(summary["stale_completed"], 1)
        self.assertIsNone(FakeSubscribeOper().get(75))
        record = self.plugin._managed_record(75)
        self.assertEqual(record["expected_total"], 30)
        self.assertEqual(record["tmdb_season_total"], 31)
        self.assertEqual(record["douban_rechecked_total"], 30)

    def test_stale_subscription_can_converge_before_raising_legacy_target(self) -> None:
        subscribe = FakeSubscribe(78)
        subscribe.total_episode = 30
        subscribe.lack_episode = 0
        FakeSubscribeOper.records[78] = subscribe
        self.plugin._register_managed_subscription(
            subscribe_id=78,
            title=subscribe.name,
            tmdb_id=subscribe.tmdbid,
            douban_id=subscribe.doubanid,
            season=subscribe.season,
            expected_total=30,
            category="domestic",
            status="active",
            reason="订阅中",
        )
        FakeTmdbChain.seasons[123] = [types.SimpleNamespace(
            season_number=1,
            episode_count=31,
        )]
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 30},
            recognize_media=lambda **_kwargs: types.SimpleNamespace(
                type=MediaType.TV,
                title_year="测试剧 (2026)",
            ),
        )
        now = datetime.datetime(
            2026, 7, 31, 9, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
        )

        with patch.object(self.plugin, "_now_datetime", return_value=now):
            summary = self.plugin._process_stale_subscriptions()

        self.assertEqual(summary["stale_completed"], 1)
        self.assertIsNone(FakeSubscribeOper().get(78))
        self.assertEqual(self.plugin._managed_record(78)["expected_total"], 30)

    def test_stale_subscription_expands_to_larger_source_total_and_searches(self) -> None:
        subscribe = FakeSubscribe(76)
        subscribe.total_episode = 10
        subscribe.lack_episode = 10
        FakeSubscribeOper.records[76] = subscribe
        self.plugin._register_managed_subscription(
            subscribe_id=76,
            title=subscribe.name,
            tmdb_id=subscribe.tmdbid,
            douban_id=subscribe.doubanid,
            season=subscribe.season,
            expected_total=10,
            category="domestic",
            status="active",
            reason="订阅中",
        )
        FakeTmdbChain.seasons[123] = [types.SimpleNamespace(
            season_number=1,
            episode_count=30,
        )]
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 10},
        )
        now = datetime.datetime(
            2026, 7, 31, 9, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
        )

        with patch.object(self.plugin, "_now_datetime", return_value=now):
            summary = self.plugin._process_stale_subscriptions()

        self.assertEqual(summary["stale_pending"], 1)
        self.assertEqual(subscribe.total_episode, 30)
        self.assertEqual(subscribe.lack_episode, 30)
        self.assertEqual(subscribe.state, "R")
        self.assertEqual(FakeSubscribeChain.search_calls[0]["sid"], 76)
        record = self.plugin._managed_record(76)
        self.assertEqual(record["expected_total"], 30)
        self.assertIn("按较大值 30 集继续订阅", record["reason"])

    def test_stale_subscription_rejects_source_gap_over_two_episodes(self) -> None:
        subscribe = FakeSubscribe(77)
        subscribe.total_episode = 33
        subscribe.lack_episode = 3
        FakeSubscribeOper.records[77] = subscribe
        self.plugin._register_managed_subscription(
            subscribe_id=77,
            title=subscribe.name,
            tmdb_id=subscribe.tmdbid,
            douban_id=subscribe.doubanid,
            season=subscribe.season,
            expected_total=33,
            category="domestic",
            status="active",
            reason="订阅中",
        )
        FakeTmdbChain.seasons[123] = [types.SimpleNamespace(
            season_number=1,
            episode_count=33,
        )]
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 30},
        )
        now = datetime.datetime(
            2026, 7, 31, 9, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
        )

        with patch.object(self.plugin, "_now_datetime", return_value=now):
            summary = self.plugin._process_stale_subscriptions()

        self.assertEqual(summary["stale_pending"], 1)
        self.assertIsNotNone(FakeSubscribeOper().get(77))
        self.assertEqual(subscribe.total_episode, 33)
        self.assertFalse(FakeSubscribeChain.search_calls)
        self.assertIn("超过允许的 2 集", self.plugin._managed_record(77)["reason"])

    def test_stale_subscription_over_200_total_is_exempt(self) -> None:
        subscribe = FakeSubscribe(72)
        subscribe.total_episode = 201
        subscribe.lack_episode = 177
        FakeSubscribeOper.records[72] = subscribe
        self.plugin._register_managed_subscription(
            subscribe_id=72,
            title=subscribe.name,
            tmdb_id=subscribe.tmdbid,
            douban_id=subscribe.doubanid,
            season=subscribe.season,
            expected_total=201,
            category="domestic",
            status="active",
            reason="订阅中",
        )
        now = datetime.datetime(
            2026, 7, 31, 9, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
        )

        with patch.object(self.plugin, "_now_datetime", return_value=now):
            summary = self.plugin._process_stale_subscriptions()

        self.assertEqual(summary["stale_checks"], 0)
        self.assertFalse(FakeTmdbChain.calls)
        self.assertIsNotNone(FakeSubscribeOper().get(72))

    def test_stale_subscription_waits_until_more_than_ten_days(self) -> None:
        subscribe = FakeSubscribe(74)
        subscribe.last_update = "2026-07-21T09:00:00+08:00"
        FakeSubscribeOper.records[74] = subscribe
        self.plugin._register_managed_subscription(
            subscribe_id=74,
            title=subscribe.name,
            tmdb_id=subscribe.tmdbid,
            douban_id=subscribe.doubanid,
            season=subscribe.season,
            expected_total=subscribe.total_episode,
            category="domestic",
            status="active",
            reason="订阅中",
        )
        now = datetime.datetime(
            2026, 7, 31, 9, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
        )

        with patch.object(self.plugin, "_now_datetime", return_value=now):
            summary = self.plugin._process_stale_subscriptions()

        self.assertEqual(summary["stale_checks"], 0)
        self.assertFalse(FakeTmdbChain.calls)

    def test_stale_completion_failure_is_paused_and_retryable(self) -> None:
        subscribe = FakeSubscribe(73)
        subscribe.total_episode = 26
        subscribe.lack_episode = 2
        FakeSubscribeOper.records[73] = subscribe
        self.plugin._register_managed_subscription(
            subscribe_id=73,
            title=subscribe.name,
            tmdb_id=subscribe.tmdbid,
            douban_id=subscribe.doubanid,
            season=subscribe.season,
            expected_total=26,
            category="domestic",
            status="active",
            reason="订阅中",
        )
        FakeTmdbChain.seasons[123] = [types.SimpleNamespace(
            season_number=1,
            episode_count=24,
        )]
        FakeTmdbChain.episodes[(123, 1, None)] = [
            types.SimpleNamespace(
                episode_number=number,
                air_date=f"2026-07-{number:02d}",
            )
            for number in range(1, 25)
        ]
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 24},
            recognize_media=lambda **_kwargs: types.SimpleNamespace(
                type=MediaType.TV,
                title_year="测试剧 (2026)",
            ),
        )
        FakeSubscribeChain.finish_error = RuntimeError("模拟完成失败")
        now = datetime.datetime(
            2026, 7, 31, 9, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=8)),
        )

        with patch.object(self.plugin, "_now_datetime", return_value=now):
            summary = self.plugin._process_stale_subscriptions()

        self.assertEqual(summary["stale_check_failed"], 1)
        remaining = FakeSubscribeOper().get(73)
        self.assertIsNotNone(remaining)
        self.assertEqual(remaining.total_episode, 24)
        self.assertEqual(remaining.lack_episode, 0)
        self.assertEqual(remaining.state, "S")
        record = self.plugin._managed_record(73)
        self.assertEqual(record["expected_total"], 24)
        self.assertEqual(record["status"], "verification_error")
        self.assertTrue(record["check_after"])

    def test_missing_douban_total_keeps_card_and_retries_later(self) -> None:
        subscribe = FakeSubscribe(6)
        self._complete(subscribe)
        self._make_due(6)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {},
        )

        summary = self.plugin._process_due_confirmations()

        self.assertEqual(summary["verification_failed"], 1)
        self.assertEqual(subscribe.total_episode, 40)
        self.assertEqual(subscribe.lack_episode, 0)
        self.assertEqual(subscribe.state, "S")
        self.assertEqual(self.plugin._managed_record(6)["status"], "verification_error")
        self.assertFalse(FakeSubscribeChain.search_calls)

    def test_manual_recheck_bypasses_schedule_and_same_day_limit(self) -> None:
        subscribe = FakeSubscribe(201)
        subscribe.name = "人生赢家"
        subscribe.doubanid = "35749978"
        subscribe.total_episode = 24
        self._complete(subscribe)
        today = self.plugin._now_datetime().date().isoformat()
        self.plugin._upsert_managed({
            "subscribe_id": 201,
            "check_after": "2099-01-01T00:00:00+08:00",
            "confirmation_deadline": "2099-01-01T00:00:00+08:00",
            "last_douban_check_date": today,
        })
        calls = []
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **kwargs: (
                calls.append(kwargs)
                or {"id": "35749978", "title": "人生赢家", "episodes_count": 24}
            ),
            recognize_media=lambda **_kwargs: types.SimpleNamespace(type=MediaType.TV),
        )

        with patch.object(plugin_module.time, "sleep"):
            response = self.plugin.api_recheck_managed({"subscribe_id": 201})
            self.assertTrue(response["success"])
            self.assertEqual(response["outcome"], "completed")

        self.assertEqual(len(calls), 1)
        self.assertTrue(all(call["doubanid"] == "35749978" for call in calls))
        self.assertTrue(all(call["raise_exception"] for call in calls))
        record = response["item"]
        self.assertEqual(record["douban_rechecked_total"], 24)
        self.assertEqual(record["douban_check_id"], "35749978")
        self.assertEqual(record["douban_response_type"], "dict")
        self.assertIn("episodes_count", record["douban_response_fields"])
        self.assertEqual(record["status"], "completed")
        self.assertIsNone(FakeSubscribeOper().get(201))
        self.assertEqual(len(FakeSubscribeChain.finish_calls), 1)
        self.assertFalse(self.plugin._sync_lock.locked())

    def test_manual_recheck_increased_total_resumes_paused_subscription(self) -> None:
        subscribe = FakeSubscribe(202)
        self._complete(subscribe)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 44},
        )

        response = self.plugin.api_recheck_managed({"subscribe_id": "202"})

        self.assertTrue(response["success"])
        self.assertEqual(response["outcome"], "resumed")
        self.assertEqual(response["item"]["douban_rechecked_total"], 44)
        self.assertEqual(subscribe.total_episode, 44)
        self.assertEqual(subscribe.lack_episode, 4)
        self.assertEqual(subscribe.state, "R")
        self.assertEqual(FakeSubscribeChain.search_calls[0]["sid"], 202)

    def test_manual_recheck_after_deadline_uses_normal_completion(self) -> None:
        subscribe = FakeSubscribe(203)
        self._complete(subscribe)
        self._make_due(203)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 40},
            recognize_media=lambda **_kwargs: types.SimpleNamespace(type=MediaType.TV),
        )

        response = self.plugin.api_recheck_managed({"subscribe_id": 203})

        self.assertTrue(response["success"])
        self.assertEqual(response["outcome"], "completed")
        self.assertIsNone(FakeSubscribeOper().get(203))
        self.assertEqual(response["item"]["status"], "completed")
        self.assertEqual(len(FakeSubscribeChain.finish_calls), 1)

    def test_manual_recheck_active_subscription_only_records_douban_total(self) -> None:
        subscribe = FakeSubscribe(204)
        subscribe.lack_episode = 10
        FakeSubscribeOper.records[204] = subscribe
        self.plugin._upsert_managed({
            "subscribe_id": 204,
            "douban_id": subscribe.doubanid,
            "expected_total": 40,
            "status": "active",
        })
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 44},
        )

        response = self.plugin.api_recheck_managed({"subscribe_id": 204})

        self.assertTrue(response["success"])
        self.assertEqual(response["outcome"], "checked")
        self.assertEqual(response["item"]["douban_rechecked_total"], 44)
        self.assertEqual(subscribe.total_episode, 40)
        self.assertEqual(subscribe.lack_episode, 10)
        self.assertEqual(subscribe.state, "R")
        self.assertFalse(FakeSubscribeChain.search_calls)
        self.assertFalse(FakeSubscribeChain.finish_calls)

    def test_manual_recheck_resolves_provisional_total(self) -> None:
        subscribe = FakeSubscribe(205)
        subscribe.total_episode = 100
        subscribe.lack_episode = 95
        FakeSubscribeOper.records[205] = subscribe
        self.plugin._upsert_managed({
            "subscribe_id": 205,
            "douban_id": subscribe.doubanid,
            "expected_total": 100,
            "status": "awaiting_douban_total",
            "total_pending": True,
        })
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 24},
        )

        response = self.plugin.api_recheck_managed({"subscribe_id": 205})

        self.assertTrue(response["success"])
        self.assertEqual(response["outcome"], "resolved")
        self.assertEqual(response["item"]["douban_rechecked_total"], 24)
        self.assertEqual(subscribe.total_episode, 24)
        self.assertEqual(subscribe.lack_episode, 19)

    def test_manual_recheck_missing_total_reports_safe_diagnostics(self) -> None:
        subscribe = FakeSubscribe(206)
        self._complete(subscribe)
        self.plugin._upsert_managed({
            "subscribe_id": 206, "douban_rechecked_total": 40,
        })
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {
                "title": "测试剧", "last_episode_number": 40, "token": "private-value",
            },
        )

        response = self.plugin.api_recheck_managed({"subscribe_id": 206})

        self.assertFalse(response["success"])
        self.assertIn("豆瓣 456", response["message"])
        self.assertIn("未返回明确总集数", response["message"])
        self.assertIn("last_episode_number", response["message"])
        self.assertNotIn("private-value", json.dumps(response))
        self.assertEqual(response["item"]["douban_rechecked_total"], 0)
        self.assertEqual(response["item"]["status"], "verification_error")
        self.assertTrue(response["item"]["check_after"])
        self.assertEqual(subscribe.state, "S")
        self.assertIsNotNone(FakeSubscribeOper().get(206))
        self.assertFalse(self.plugin._sync_lock.locked())

    def test_manual_recheck_empty_response_and_missing_id_are_distinct(self) -> None:
        subscribe = FakeSubscribe(207)
        self._complete(subscribe)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: None,
        )

        response = self.plugin.api_recheck_managed({"subscribe_id": 207})
        self.assertFalse(response["success"])
        self.assertIn("详情为空", response["message"])
        self.assertEqual(response["item"]["douban_response_type"], "NoneType")

        subscribe.doubanid = ""
        record = self.plugin._managed_record(207)
        record["douban_id"] = ""
        record["douban_check_id"] = ""
        self.plugin.save_data("managed_subscriptions", {"207": record})
        with patch.object(self.plugin, "_call_douban") as call:
            response = self.plugin.api_recheck_managed({"subscribe_id": 207})
        self.assertFalse(response["success"])
        self.assertIn("缺少豆瓣 ID", response["message"])
        call.assert_not_called()

    def test_completion_does_not_overwrite_plugin_douban_id_with_mp_value(self) -> None:
        for mp_id in (None, "", " ", "999999"):
            with self.subTest(mp_id=mp_id):
                subscribe = FakeSubscribe(212)
                self.plugin._upsert_managed({
                    "subscribe_id": 212,
                    "douban_id": "35749978",
                    "status": "active",
                    "expected_total": 40,
                })
                subscribe.doubanid = mp_id

                self._complete(subscribe)

                record = self.plugin._managed_record(212)
                self.assertEqual(record["douban_id"], "35749978")
                self.assertEqual(record["status"], "waiting_confirmation")

    def test_managed_upsert_does_not_erase_douban_id_with_empty_value(self) -> None:
        self.plugin._upsert_managed({
            "subscribe_id": 213, "douban_id": "35749978",
        })
        for empty in (None, "", " "):
            with self.subTest(empty=empty):
                self.plugin._upsert_managed({
                    "subscribe_id": 213, "douban_id": empty, "reason": "更新状态",
                })
                self.assertEqual(
                    self.plugin._managed_record(213)["douban_id"], "35749978",
                )
                self.assertEqual(
                    self.plugin._managed_record(213)["reason"], "更新状态",
                )

    def test_registration_keeps_previous_douban_id_if_incoming_id_is_empty(self) -> None:
        self.plugin._upsert_managed({
            "subscribe_id": 214, "douban_id": "35749978", "status": "active",
        })
        self.plugin._register_managed_subscription(
            subscribe_id=214, title="人生赢家", tmdb_id=123, douban_id="",
            season=1, expected_total=24, category="domestic",
            status="active", reason="订阅中",
        )
        self.assertEqual(self.plugin._managed_record(214)["douban_id"], "35749978")

    def test_initialization_recovers_legacy_ids_from_history_and_processed_index(self) -> None:
        self.plugin.save_data("managed_subscriptions", {
            "215": {
                "subscribe_id": 215, "douban_id": "", "status": "verification_error",
                "expected_total": 24, "source_key": "maoyan:215",
            },
            "216": {
                "subscribe_id": 216, "douban_id": "", "status": "waiting_confirmation",
                "expected_total": 30,
            },
        })
        self.plugin.save_data("history", [{
            "key": "maoyan:215", "subscribe_id": 215,
            "douban_id": "35749978", "status": "subscribed",
        }])
        self.plugin.save_data("processed_items", {
            "legacy": {
                "subscribe_id": "216", "douban_id": "37462725",
                "status": "subscribed",
            },
        })

        with patch.object(self.plugin, "_call_douban") as call:
            self.plugin.init_plugin({"enabled": True})
            self.assertEqual(self.plugin._migrate_managed_douban_ids(), 0)

        self.assertEqual(self.plugin._managed_record(215)["douban_id"], "35749978")
        self.assertEqual(self.plugin._managed_record(216)["douban_id"], "37462725")
        self.assertEqual(self.plugin._managed_record(215)["status"], "verification_error")
        self.assertEqual(self.plugin._managed_record(216)["expected_total"], 30)
        call.assert_not_called()

    def test_id_migration_recovers_source_alias_and_prior_check_id(self) -> None:
        self.plugin.save_data("managed_subscriptions", [
            {"subscribe_id": 217, "source_key": "douban:35749978", "douban_id": ""},
            {"subscribe_id": 218, "douban_check_id": "37462725", "douban_id": ""},
            {"subscribe_id": 219, "source_key": "maoyan:tv:99", "douban_id": ""},
        ])
        self.plugin.save_data("processed_items", {
            "maoyan:tv:99": {
                "douban_id": "37042229",
                "status": "subscribed",
            },
        })

        self.assertEqual(self.plugin._migrate_managed_douban_ids(), 3)
        self.assertEqual(self.plugin._managed_record(217)["douban_id"], "35749978")
        self.assertEqual(self.plugin._managed_record(218)["douban_id"], "37462725")
        self.assertEqual(self.plugin._managed_record(219)["douban_id"], "37042229")

    def test_id_migration_only_accepts_unique_successful_tmdb_season_pair(self) -> None:
        self.plugin.save_data("managed_subscriptions", {
            "220": {
                "subscribe_id": 220, "tmdb_id": 123, "season": 2, "douban_id": "",
            },
            "221": {
                "subscribe_id": 221, "tmdb_id": 123, "season": 3, "douban_id": "",
            },
        })
        self.plugin.save_data("history", [
            {
                "tmdb_id": "123", "season": "2", "douban_id": "35749978",
                "status": "subscribed",
            },
            {
                "tmdb_id": 123, "season": 1, "douban_id": "999",
                "status": "subscribed",
            },
            {
                "tmdb_id": 123, "season": 2, "douban_id": "998",
                "status": "low_score",
            },
            {
                "tmdb_id": 123, "season": 3, "douban_id": "997",
                "status": "existing",
            },
            {
                "tmdb_id": 123, "season": 3, "douban_id": "996",
                "status": "subscribed",
            },
        ])

        self.assertEqual(self.plugin._migrate_managed_douban_ids(), 1)
        self.assertEqual(self.plugin._managed_record(220)["douban_id"], "35749978")
        self.assertEqual(self.plugin._managed_record(221)["douban_id"], "")

    def test_id_migration_never_guesses_by_title_or_overwrites_existing_id(self) -> None:
        self.plugin.save_data("managed_subscriptions", {
            "222": {"subscribe_id": 222, "title": "同名剧", "douban_id": ""},
            "223": {
                "subscribe_id": 223, "title": "同名剧", "douban_id": "12345",
            },
        })
        self.plugin.save_data("history", [
            {"title": "同名剧", "douban_id": "35749978", "status": "subscribed"},
            {"subscribe_id": 223, "douban_id": "999", "status": "subscribed"},
        ])
        self.assertEqual(self.plugin._migrate_managed_douban_ids(), 0)
        self.assertEqual(self.plugin._managed_record(222)["douban_id"], "")
        self.assertEqual(self.plugin._managed_record(223)["douban_id"], "12345")

    def test_id_migration_does_not_fall_back_from_conflicting_subscription_ids(self) -> None:
        self.plugin._upsert_managed({
            "subscribe_id": 224, "source_key": "unique-source", "douban_id": "",
        })
        self.plugin.save_data("history", [
            {"subscribe_id": 224, "douban_id": "100", "status": "subscribed"},
            {"subscribe_id": 224, "douban_id": "200", "status": "subscribed"},
            {"key": "unique-source", "douban_id": "300", "status": "subscribed"},
        ])
        self.assertEqual(self.plugin._migrate_managed_douban_ids(), 0)
        self.assertEqual(self.plugin._managed_record(224)["douban_id"], "")

    def test_manual_recheck_uses_saved_id_even_when_mp_id_differs(self) -> None:
        subscribe = FakeSubscribe(225)
        subscribe.doubanid = ""
        self.plugin._upsert_managed({
            "subscribe_id": 225, "douban_id": "35749978",
            "expected_total": 40, "status": "active",
        })
        self._complete(subscribe)
        subscribe.doubanid = "999999"
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 40},
            recognize_media=lambda **_kwargs: types.SimpleNamespace(type=MediaType.TV),
        )
        with patch.object(self.plugin, "_call_douban", return_value={"episodes_count": 40}) as call:
            response = self.plugin.api_recheck_managed({"subscribe_id": 225})
        self.assertTrue(response["success"])
        self.assertEqual(call.call_args.kwargs["doubanid"], "35749978")
        self.assertEqual(response["outcome"], "completed")

    def test_manual_unchanged_completion_failure_keeps_card_paused(self) -> None:
        subscribe = FakeSubscribe(226)
        self._complete(subscribe)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 40},
            recognize_media=lambda **_kwargs: types.SimpleNamespace(type=MediaType.TV),
        )
        FakeSubscribeChain.finish_error = RuntimeError("模拟完成失败")

        response = self.plugin.api_recheck_managed({"subscribe_id": 226})

        self.assertFalse(response["success"])
        self.assertEqual(subscribe.state, "S")
        self.assertIsNotNone(FakeSubscribeOper().get(226))
        self.assertEqual(response["item"]["status"], "verification_error")
        self.assertTrue(response["item"]["check_after"])

    def test_manual_unchanged_active_subscription_with_missing_episodes_does_not_finish(self) -> None:
        subscribe = FakeSubscribe(227)
        subscribe.lack_episode = 5
        FakeSubscribeOper.records[227] = subscribe
        self.plugin._upsert_managed({
            "subscribe_id": 227, "douban_id": "35749978",
            "status": "active", "expected_total": 40,
        })
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 40},
        )

        response = self.plugin.api_recheck_managed({"subscribe_id": 227})

        self.assertTrue(response["success"])
        self.assertEqual(response["outcome"], "checked")
        self.assertEqual(subscribe.lack_episode, 5)
        self.assertEqual(subscribe.state, "R")
        self.assertFalse(FakeSubscribeChain.finish_calls)

    def test_recovered_legacy_subscription_can_be_manually_completed_without_mp_id(self) -> None:
        subscribe = FakeSubscribe(228)
        subscribe.state = "S"
        subscribe.total_episode = 24
        subscribe.doubanid = None
        FakeSubscribeOper.records[228] = subscribe
        self.plugin.save_data("managed_subscriptions", {
            "228": {
                "subscribe_id": 228, "douban_id": "",
                "expected_total": 24, "status": "verification_error",
                "confirmation_deadline": "2099-01-01T00:00:00+08:00",
            },
        })
        self.plugin.save_data("history", [{
            "subscribe_id": 228, "douban_id": "35749978", "status": "subscribed",
        }])
        calls = []
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **kwargs: (
                calls.append(kwargs) or {"episodes_count": 24}
            ),
            recognize_media=lambda **_kwargs: types.SimpleNamespace(type=MediaType.TV),
        )
        self.plugin.init_plugin({"enabled": True})

        response = self.plugin.api_recheck_managed({"subscribe_id": 228})

        self.assertTrue(response["success"])
        self.assertEqual(response["outcome"], "completed")
        self.assertEqual(calls[0]["doubanid"], "35749978")
        self.assertIsNone(FakeSubscribeOper().get(228))

    def test_manual_finish_recognition_failure_returns_subscription_to_paused(self) -> None:
        subscribe = FakeSubscribe(229)
        self._complete(subscribe)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 40},
            recognize_media=lambda **_kwargs: (_ for _ in ()).throw(
                RuntimeError("识别媒体失败"),
            ),
        )

        response = self.plugin.api_recheck_managed({"subscribe_id": 229})

        self.assertFalse(response["success"])
        self.assertEqual(subscribe.state, "S")
        self.assertEqual(response["item"]["status"], "verification_error")
        self.assertIsNotNone(FakeSubscribeOper().get(229))
        self.assertFalse(FakeSubscribeChain.finish_calls)

    def test_manual_recheck_does_not_force_complete_paused_card_with_missing_episodes(self) -> None:
        subscribe = FakeSubscribe(230)
        self._complete(subscribe)
        subscribe.lack_episode = 2
        with patch.object(self.plugin, "_call_douban") as call:
            response = self.plugin.api_recheck_managed({"subscribe_id": 230})

        self.assertFalse(response["success"])
        self.assertEqual(response["outcome"], "manual_review")
        self.assertEqual(subscribe.lack_episode, 2)
        self.assertIsNotNone(FakeSubscribeOper().get(230))
        self.assertFalse(FakeSubscribeChain.finish_calls)
        call.assert_not_called()

    def test_manual_recheck_rejects_unexpected_response_type(self) -> None:
        subscribe = FakeSubscribe(208)
        self._complete(subscribe)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: types.SimpleNamespace(episodes_count=40),
        )

        response = self.plugin.api_recheck_managed({"subscribe_id": 208})

        self.assertFalse(response["success"])
        self.assertIn("返回类型异常", response["message"])
        self.assertEqual(response["item"]["douban_response_type"], "SimpleNamespace")
        self.assertEqual(subscribe.state, "S")

    def test_manual_recheck_limit_failure_keeps_paused_subscription_retryable(self) -> None:
        subscribe = FakeSubscribe(209)
        self._complete(subscribe)
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: (_ for _ in ()).throw(LimitException("限流")),
        )

        response = self.plugin.api_recheck_managed({"subscribe_id": 209})

        self.assertFalse(response["success"])
        self.assertIn("限流", response["message"])
        self.assertEqual(response["item"]["status"], "verification_error")
        self.assertTrue(response["item"]["check_after"])
        self.assertEqual(subscribe.state, "S")
        self.assertFalse(self.plugin._sync_lock.locked())

    def test_manual_recheck_does_not_take_over_changed_subscription(self) -> None:
        subscribe = FakeSubscribe(210)
        self._complete(subscribe)
        subscribe.total_episode = 50

        with patch.object(self.plugin, "_call_douban") as call:
            response = self.plugin.api_recheck_managed({"subscribe_id": 210})

        self.assertFalse(response["success"])
        self.assertEqual(response["outcome"], "manual_review")
        call.assert_not_called()
        self.assertEqual(subscribe.total_episode, 50)
        self.assertEqual(subscribe.state, "S")

    def test_manual_recheck_rejects_invalid_unknown_terminal_and_foreign_records(self) -> None:
        with patch.object(self.plugin, "_call_douban") as call:
            for payload in (None, {}, {"subscribe_id": "bad"}, {"subscribe_id": -1}):
                self.assertFalse(self.plugin.api_recheck_managed(payload)["success"])
            self.assertFalse(self.plugin.api_recheck_managed({"subscribe_id": 999})["success"])
            subscribe = FakeSubscribe(211)
            FakeSubscribeOper.records[211] = subscribe
            for status in ("completed", "missing_subscription", "manual_review", "confirming"):
                self.plugin._upsert_managed({"subscribe_id": 211, "status": status})
                self.assertFalse(self.plugin.api_recheck_managed({"subscribe_id": 211})["success"])
            self.plugin._upsert_managed({"subscribe_id": 211, "status": "active"})
            subscribe.username = "admin"
            self.assertFalse(self.plugin.api_recheck_managed({"subscribe_id": 211})["success"])
            FakeSubscribeOper.records.clear()
            self.assertFalse(self.plugin.api_recheck_managed({"subscribe_id": 211})["success"])
        call.assert_not_called()
        self.assertFalse(self.plugin._sync_lock.locked())

    def test_manual_recheck_does_not_run_concurrently_with_sync(self) -> None:
        self.plugin._sync_lock.acquire()
        try:
            with patch.object(self.plugin, "_call_douban") as call:
                response = self.plugin.api_recheck_managed({"subscribe_id": 1})
            self.assertFalse(response["success"])
            self.assertIn("正在运行", response["message"])
            call.assert_not_called()
            self.assertTrue(self.plugin._sync_lock.locked())
        finally:
            self.plugin._sync_lock.release()

    def test_user_owned_subscription_is_not_intercepted(self) -> None:
        subscribe = FakeSubscribe(3, username="admin")
        event_data = self._complete(subscribe)

        self.assertFalse(event_data.cancel)
        self.assertEqual(subscribe.state, "R")
        self.assertFalse(self.plugin._managed_record(3))

    def test_manual_change_during_wait_stops_takeover(self) -> None:
        subscribe = FakeSubscribe(4)
        self._complete(subscribe)
        self._make_due(4)
        subscribe.total_episode = 50
        self.plugin.chain = types.SimpleNamespace(
            douban_info=lambda **_kwargs: {"episodes_count": 40},
        )

        self.plugin._process_due_confirmations()

        self.assertEqual(subscribe.total_episode, 50)
        self.assertEqual(self.plugin._managed_record(4)["status"], "manual_review")

    def test_form_and_detail_page_are_json_serializable(self) -> None:
        subscribe = FakeSubscribe(5)
        self._complete(subscribe)

        json.dumps(self.plugin.get_form(), ensure_ascii=False)
        json.dumps(self.plugin.get_page(), ensure_ascii=False)

    def test_daily_snapshot_records_all_active_tv_subscriptions_airing_today(self) -> None:
        today = datetime.datetime(
            2026, 7, 27, 8, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=8))
        )
        active = FakeSubscribe(20, username="admin")
        active.lack_episode = 35
        inactive = FakeSubscribe(21, username="admin")
        inactive.state = "S"
        FakeSubscribeOper.records = {20: active, 21: inactive}
        FakeTmdbChain.episodes[(123, 1, None)] = [
            types.SimpleNamespace(air_date="2026-07-27", episode_number=6),
            types.SimpleNamespace(air_date="2026-07-28", episode_number=7),
        ]

        with patch.object(
            plugin_module.DoubanSubscribe, "_now_datetime", return_value=today
        ):
            summary = self.plugin.capture_daily_supplement_snapshot()

        snapshot = self.plugin.get_data(plugin_module.SUPPLEMENT_DATA_KEY)
        self.assertTrue(summary["success"])
        self.assertEqual(summary["checked"], 1)
        self.assertEqual(summary["today_updates"], 1)
        self.assertEqual(snapshot["date"], "2026-07-27")
        self.assertEqual(snapshot["items"]["20"]["baseline_completed"], 5)
        self.assertEqual(snapshot["items"]["20"]["scheduled_episodes"], [6])
        self.assertEqual(snapshot["items"]["20"]["status"], "pending")

    def test_daily_supplement_searches_only_unchanged_progress(self) -> None:
        today = datetime.datetime(
            2026, 7, 27, 23, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=8))
        )
        updated = FakeSubscribe(30, username="admin")
        updated.lack_episode = 35
        unchanged = FakeSubscribe(31, username="admin")
        unchanged.lack_episode = 35
        unchanged.tmdbid = 456
        FakeSubscribeOper.records = {30: updated, 31: unchanged}
        FakeTmdbChain.episodes[(123, 1, None)] = [
            {"air_date": "2026-07-27", "episode_number": 6},
        ]
        FakeTmdbChain.episodes[(456, 1, None)] = [
            {"air_date": "2026-07-27", "episode_number": 9},
        ]

        morning = today.replace(hour=8)
        with patch.object(
            plugin_module.DoubanSubscribe, "_now_datetime", return_value=morning
        ):
            self.plugin.capture_daily_supplement_snapshot()
        updated.lack_episode = 34

        with patch.object(
            plugin_module.DoubanSubscribe, "_now_datetime", return_value=today
        ):
            summary = self.plugin.run_daily_supplement()

        snapshot = self.plugin.get_data(plugin_module.SUPPLEMENT_DATA_KEY)
        self.assertEqual(summary["updated"], 1)
        self.assertEqual(summary["searched"], 1)
        self.assertEqual(
            FakeSubscribeChain.search_calls,
            [{"sid": 31, "manual": True}],
        )
        self.assertEqual(snapshot["items"]["30"]["status"], "updated")
        self.assertEqual(snapshot["items"]["31"]["status"], "search_triggered")

    def test_daily_supplement_waits_between_searches_and_runs_only_once(self) -> None:
        today = datetime.datetime(
            2026, 7, 27, 23, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=8))
        )
        first = FakeSubscribe(40, username="admin")
        first.lack_episode = 35
        second = FakeSubscribe(41, username="admin")
        second.tmdbid = 456
        second.lack_episode = 35
        FakeSubscribeOper.records = {40: first, 41: second}
        FakeTmdbChain.episodes[(123, 1, None)] = [
            {"air_date": "2026-07-27", "episode_number": 6},
        ]
        FakeTmdbChain.episodes[(456, 1, None)] = [
            {"air_date": "2026-07-27", "episode_number": 8},
        ]

        with patch.object(
            plugin_module.DoubanSubscribe,
            "_now_datetime",
            return_value=today.replace(hour=8),
        ):
            self.plugin.capture_daily_supplement_snapshot()
        with (
            patch.object(
                plugin_module.DoubanSubscribe, "_now_datetime", return_value=today
            ),
            patch.object(plugin_module.time, "sleep") as sleep,
        ):
            first_run = self.plugin.run_daily_supplement()
            second_run = self.plugin.run_daily_supplement()

        self.assertEqual(first_run["searched"], 2)
        self.assertTrue(second_run["already_finished"])
        self.assertEqual(len(FakeSubscribeChain.search_calls), 2)
        sleep.assert_called_once_with(120)

    def test_daily_supplement_never_uses_previous_day_snapshot(self) -> None:
        today = datetime.datetime(
            2026, 7, 28, 23, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=8))
        )
        subscribe = FakeSubscribe(50, username="admin")
        subscribe.lack_episode = 35
        FakeSubscribeOper.records = {50: subscribe}
        self.plugin.save_data(plugin_module.SUPPLEMENT_DATA_KEY, {
            "date": "2026-07-27",
            "captured_at": "2026-07-27T08:00:00+08:00",
            "finished_at": "",
            "items": {
                "50": {
                    "subscribe_id": 50,
                    "tmdb_id": 123,
                    "season": 1,
                    "baseline_completed": 5,
                    "status": "pending",
                },
            },
        })

        with patch.object(
            plugin_module.DoubanSubscribe, "_now_datetime", return_value=today
        ):
            summary = self.plugin.run_daily_supplement()

        self.assertFalse(summary["success"])
        self.assertIn("不是今天", summary["message"])
        self.assertFalse(FakeSubscribeChain.search_calls)

    def test_recent_history_is_50_and_search_uses_complete_history(self) -> None:
        history = [
            {
                "key": f"item:{index}",
                "title": f"剧集 {index}",
                "status": "subscribed" if index % 2 else "existing",
                "category": "domestic",
                "reason": "测试记录",
                "time": f"2026-07-26T12:{index:02d}:00+08:00",
            }
            for index in range(75)
        ]
        history[3]["title"] = "唯一可搜索标题"
        self.plugin.save_data("history", history)

        recent = self.plugin.api_history()
        searched = self.plugin.api_search_history(keyword="唯一可搜索", limit=10)

        self.assertEqual(recent["total"], 75)
        self.assertEqual(len(recent["items"]), 50)
        self.assertEqual(self.plugin.get_page(), [])
        self.assertEqual(searched["total"], 1)
        self.assertEqual(searched["items"][0]["key"], "item:3")

    def test_history_group_filter_and_single_record_retry(self) -> None:
        failed = {
            "key": "douban:100",
            "title": "失败剧集",
            "douban_id": "100",
            "status": "tmdb_search_empty",
            "reason": "empty",
            "time": "2026-07-27T12:00:00+08:00",
        }
        self.plugin.save_data("history", [
            failed,
            {
                "key": "douban:101",
                "title": "成功剧集",
                "status": "subscribed",
            },
        ])
        filtered = self.plugin.api_search_history(group="failure")
        self.assertEqual(filtered["total"], 1)
        self.assertTrue(filtered["items"][0]["retryable"])
        self.plugin._process_item = lambda item: {
            **item.to_dict(),
            "status": "history_existing",
            "reason": "history",
            "time": "2026-07-27T13:00:00+08:00",
        }

        retried = self.plugin.api_retry_history({"key": "douban:100"})

        self.assertTrue(retried["success"])
        stored = self.plugin.get_data("history")
        self.assertEqual(len(stored), 2)
        self.assertEqual(
            next(item for item in stored if item["key"] == "douban:100")["status"],
            "history_existing",
        )
        self.assertIn("douban:100", self.plugin.get_data("processed_items"))

    def test_subscription_history_same_tmdb_and_season_is_skipped(self) -> None:
        FakeSubscribeOper.history = {(123, 2)}
        mediainfo = types.SimpleNamespace(
            tmdb_id=123,
            title="测试剧",
            year="2026",
        )

        result = self.plugin._create_subscription(
            mediainfo=mediainfo,
            douban_id="456",
            season=2,
            total_episode=12,
            category="domestic",
            source_key="douban:456",
        )

        self.assertEqual(result["status"], "history_existing")
        self.assertEqual(FakeSubscribeChain.add_calls, [])

    def test_plugin_created_history_blocks_recreation_after_card_deleted(self) -> None:
        self.plugin._upsert_managed({
            "subscribe_id": 456,
            "title": "已删除的插件订阅",
            "tmdb_id": 123,
            "douban_id": "456789",
            "season": 2,
            "status": "active",
        })
        self.plugin._migrate_created_subscription_history()

        result = self.plugin._create_subscription(
            mediainfo=types.SimpleNamespace(
                tmdb_id=123,
                title="已删除的插件订阅",
                year="2026",
            ),
            douban_id="456789",
            season=2,
            total_episode=12,
            category="domestic",
            source_key="rss:changed-source-key",
        )

        self.assertEqual(result["status"], "plugin_history_existing")
        self.assertEqual(result["previous_subscribe_id"], 456)
        self.assertEqual(FakeSubscribeChain.add_calls, [])

    def test_arc_title_uses_tmdb_season_name_to_select_real_season(self) -> None:
        media = types.SimpleNamespace(
            tmdb_id=85937,
            title="鬼灭之刃",
            original_title="鬼滅の刃",
            names=[],
            year="2019",
            seasons={},
            season_years={},
            actors=[],
            directors=[],
        )
        self.plugin.chain = types.SimpleNamespace(
            search_medias=lambda **_kwargs: [types.SimpleNamespace(tmdb_id=85937)],
            recognize_media=lambda **_kwargs: media,
        )
        FakeTmdbChain.seasons[85937] = [
            types.SimpleNamespace(
                season_number=1,
                name="竈門炭治郎 立志篇",
                episode_count=26,
                air_date="2019-04-06",
            ),
            types.SimpleNamespace(
                season_number=2,
                name="无限列车篇",
                episode_count=7,
                air_date="2021-10-10",
            ),
        ]

        decision, _media, attempts = self.plugin._match_tmdb({
            "title": "鬼灭之刃 无限列车篇",
            "year": "2021",
            "episodes_count": 7,
        }, 7)

        self.assertTrue(decision.accepted)
        self.assertEqual(decision.winner.candidate.season, 2)
        self.assertTrue(any(item["mode"] == "arc_title" for item in attempts))

    def _setup_rebirth_password_candidate(self) -> dict:
        """A synthetic S01 candidate, without live Douban or TMDB requests."""
        media = types.SimpleNamespace(
            tmdb_id=999001,
            title="重生密码",
            original_title="重生密碼",
            names=[],
            year="2026",
            seasons={1: [object()] * 12},
            season_years={1: "2026"},
            actors=["演员甲", "演员乙"],
            directors=[],
        )
        self.plugin.chain = types.SimpleNamespace(
            search_medias=lambda meta, **_kwargs: (
                [types.SimpleNamespace(tmdb_id=999001)]
                if meta.name == "重生密码" else []
            ),
            recognize_media=lambda **_kwargs: media,
        )
        return {
            "title": "重生密码",
            "original_title": "重生密碼",
            "year": "2026",
            "actors": ["演员甲", "演员乙"],
            "aka": [
                "197°C", "零下一九七", "永生密码一九七", "The Awakened",
            ],
        }

    def test_rebirth_password_numeric_aliases_keep_s01_candidate(self) -> None:
        source = self._setup_rebirth_password_candidate()
        decision, media_by_key, attempts = self.plugin._match_tmdb(source, 12)

        self.assertTrue(decision.accepted)
        self.assertEqual(decision.winner.candidate.season, 1)
        self.assertIn((999001, 1), media_by_key)
        self.assertFalse(any(item["mode"] == "base_and_season" for item in attempts))
        self.assertEqual(attempts[0]["parent_season_rejections"], 0)

    def test_weak_alias_season_does_not_override_primary_title_candidate(self) -> None:
        source = self._setup_rebirth_password_candidate()
        source["aka"] = ["备用别名七"]

        decision, media_by_key, attempts = self.plugin._match_tmdb(source, 12)

        self.assertTrue(decision.accepted)
        self.assertEqual(decision.winner.candidate.season, 1)
        self.assertIn((999001, 1), media_by_key)
        self.assertTrue(any(item["season"] == 7 for item in attempts))
        self.assertEqual(attempts[0]["parent_season_rejections"], 0)

    def test_weak_alias_season_does_not_override_imdb_candidate(self) -> None:
        source = self._setup_rebirth_password_candidate()
        source.update({"aka": ["备用别名七"], "imdb_id": "tt9999001"})
        self.plugin._tmdb_find_by_imdb_id = lambda _imdb_id: {
            "tv_results": [{"id": 999001}],
        }

        decision, media_by_key, attempts = self.plugin._match_tmdb(source, 12)

        self.assertTrue(decision.accepted)
        self.assertEqual(decision.winner.candidate.season, 1)
        self.assertTrue(decision.winner.candidate.imdb_exact)
        self.assertIn((999001, 1), media_by_key)
        self.assertEqual(attempts[0]["parent_season_rejections"], 0)
        self.assertEqual(len(attempts), 1)

    def test_explicit_alias_season_still_requires_parent_season(self) -> None:
        source = self._setup_rebirth_password_candidate()
        source["aka"] = ["重生密码 第七季"]

        decision, media_by_key, attempts = self.plugin._match_tmdb(source, 12)

        self.assertFalse(decision.accepted)
        self.assertIn("S07", decision.reason)
        self.assertEqual(media_by_key, {})
        self.assertGreater(attempts[0]["parent_season_rejections"], 0)

    def test_numeric_suffix_finds_parent_through_explicit_season_query(self) -> None:
        parent = types.SimpleNamespace(
            tmdb_id=374627,
            title="二龙湖·村暖花开",
            original_title="",
            names=["二龙湖·村暖花开3"],
            year="2024",
            seasons={1: [object()], 2: [object()], 3: [object()] * 24},
            season_years={3: "2026"},
            actors=["张浩", "朱丽岚"],
            directors=["张浩"],
        )
        queries = []

        def search_medias(meta, **_kwargs):
            queries.append(meta.name)
            if meta.name == "二龙湖·村暖花开 第三季":
                return [types.SimpleNamespace(tmdb_id=374627)]
            return []

        self.plugin.chain = types.SimpleNamespace(
            search_medias=search_medias,
            recognize_media=lambda **_kwargs: parent,
        )

        decision, media_by_key, _attempts = self.plugin._match_tmdb({
            "title": "二龙湖·村暖花开3",
            "year": "2026",
            "episodes_count": 24,
            "actors": [{"name": "张浩"}, {"name": "朱丽岚"}],
            "directors": [{"name": "张浩"}],
        }, 24)

        self.assertTrue(decision.accepted)
        self.assertEqual(decision.winner.candidate.tmdb_id, 374627)
        self.assertEqual(decision.winner.candidate.season, 3)
        self.assertIn((374627, 3), media_by_key)
        self.assertIn("二龙湖·村暖花开", queries)
        self.assertIn("二龙湖·村暖花开 第3季", queries)
        self.assertIn("二龙湖·村暖花开 第三季", queries)

    def test_raw_tmdb_fallback_recovers_moviepilot_filtered_parent(self) -> None:
        parent = types.SimpleNamespace(
            tmdb_id=270845,
            title="二龙湖·“村”暖花开",
            original_title="",
            names=[],
            year="2024",
            seasons={1: [object()] * 24, 2: [object()] * 28, 3: [object()] * 24},
            season_years={1: "2024", 2: "2025", 3: "2026"},
            actors=["张浩", "朱丽岚"],
            directors=["张浩"],
        )
        raw_calls = []

        def raw_search(title, year):
            raw_calls.append((title, year))
            if title == "二龙湖·村暖花开":
                return [{"tmdb_id": 270845}]
            return []

        self.plugin._tmdb_raw_tv_search = raw_search
        self.plugin.chain = types.SimpleNamespace(
            search_medias=lambda **_kwargs: [],
            recognize_media=lambda **_kwargs: parent,
        )

        decision, media_by_key, attempts = self.plugin._match_tmdb({
            "title": "二龙湖·村暖花开3",
            "year": "2026",
            "episodes_count": 24,
            "actors": [{"name": "张浩"}, {"name": "朱丽岚"}],
            "directors": [{"name": "张浩"}],
        }, 24)

        self.assertTrue(decision.accepted)
        self.assertEqual(decision.winner.candidate.tmdb_id, 270845)
        self.assertEqual(decision.winner.candidate.season, 3)
        self.assertIn((270845, 3), media_by_key)
        self.assertEqual(raw_calls, [("二龙湖·村暖花开", None)])
        fallback_attempt = next(
            item for item in attempts if item["raw_fallback"]
        )
        self.assertEqual(fallback_attempt["query"], "二龙湖·村暖花开")
        self.assertEqual(fallback_attempt["result_count"], 1)
        self.assertEqual(fallback_attempt["error"], "")

    def test_raw_search_restores_punctuation_and_keeps_other_candidates(self) -> None:
        for title, query, target, count, initial in (
            ("nova：新星", "nova:新星", 344519, 71, [325910]),
            ("你好，我是警察", "你好,我是警察", 335739, 24, []),
        ):
            with self.subTest(title=title):
                raw_calls, detail_calls = [], []

                def raw_search(name, year):
                    raw_calls.append((name, year))
                    return [{"tmdb_id": tmdb_id} for tmdb_id in initial + [target]]

                def recognize(tmdbid, cache, **_kwargs):
                    self.assertFalse(cache)
                    detail_calls.append(tmdbid)
                    return types.SimpleNamespace(
                        tmdb_id=tmdbid, year="2026",
                        title=title if tmdbid == target else "Novas Narrativas de Caça",
                        seasons={1: range(count if tmdbid == target else 7)},
                    )

                self.plugin._tmdb_raw_tv_search = raw_search
                self.plugin.chain = types.SimpleNamespace(
                    search_medias=lambda **kwargs: [{"tmdb_id": value} for value in initial],
                    recognize_media=recognize,
                )
                decision, _, attempts = self.plugin._match_tmdb({"title": title, "year": "2026"}, count)
                self.assertTrue(decision.accepted)
                self.assertEqual(decision.winner.candidate.tmdb_id, target)
                self.assertEqual(raw_calls, [(query, "2026")])
                self.assertEqual(detail_calls, initial + [target])
                self.assertEqual([a["stage"] for a in attempts], ["mp", "raw"])
                if initial:
                    self.assertEqual(decision.alternatives[0].score, 25)

    def test_imdb_miss_and_yearless_search_preserve_douban_total_and_diagnostics(self) -> None:
        actors = ["钟楚曦", "尹昉", "敖子逸"]
        self.plugin._resolve_douban = lambda _item: {
            "id": "36449422", "title": "明日乐园", "year": "2026",
            "countries": ["中国大陆"], "episodes_count": 18, "actors": actors,
        }
        self.plugin._resolve_douban_imdb_id = lambda _info: "tt37626996"
        self.plugin._tmdb_find_by_imdb_id = lambda _id: {"tv_results": []}
        self.plugin._tmdb_raw_tv_search = lambda name, year: [] if year else [{"id": 294484}]
        self.plugin.chain = types.SimpleNamespace(
            search_medias=lambda **kwargs: [],
            recognize_media=lambda **kwargs: types.SimpleNamespace(
                tmdb_id=294484, title="明日乐园", year=None, actors=actors, seasons={1: [1]},
            ),
        )
        created = {}
        self.plugin._create_subscription = lambda **kwargs: created.update(kwargs) or {"status": "subscribed"}
        record = self.plugin._process_item(plugin_module.FeedItem("明日乐园", "", douban_id="36449422"))
        self.assertEqual(record["status"], "subscribed", record)
        self.assertEqual(created["total_episode"], 18)
        self.assertEqual(record["candidate"]["title"], "明日乐园")
        self.assertEqual(record["score"], 80)
        self.assertEqual(sum(points for _, points in record["score_details"]), 80)
        self.assertEqual([row.get("stage") for row in record["search_attempts"]],
                         [None, "mp", "raw", "without_year"])
        self.assertIsNone(record["search_attempts"][-1]["query_year"])

    def test_raw_no_year_reuses_detail_budget_and_does_not_resolve_ties(self) -> None:
        self.plugin._candidate_limit = 2
        self.plugin.chain = types.SimpleNamespace(
            search_medias=lambda **kwargs: [],
            recognize_media=lambda tmdbid, **kwargs: types.SimpleNamespace(
                tmdb_id=tmdbid, title="同名测试", year=None, actors=["甲", "乙", "丙"],
            ),
        )
        self.plugin._tmdb_raw_tv_search = lambda name, year: [] if year else [
            {"id": tmdb_id} for tmdb_id in (1, 2, 3)
        ]
        decision, media, attempts = self.plugin._match_tmdb({
            "title": "同名测试", "year": "2026", "actors": ["甲", "乙", "丙"],
        }, 12)
        self.assertEqual(decision.status, "ambiguous")
        self.assertEqual(len(media), 2)
        self.assertTrue(attempts[-1]["limit_reached"])

    def test_raw_search_must_match_parent_not_merely_season_number(self) -> None:
        self.plugin.chain = types.SimpleNamespace(
            search_medias=lambda **kwargs: [],
            recognize_media=lambda **kwargs: types.SimpleNamespace(
                tmdb_id=1, title="无关作品", seasons={2: range(24)}, season_years={2: "2026"},
            ),
        )
        self.plugin._tmdb_raw_tv_search = lambda name, year: [{"id": 1}]
        decision, media, _ = self.plugin._match_tmdb({"title": "目标剧 第二季", "year": "2026"}, 24)
        self.assertFalse(decision.accepted)
        self.assertFalse(media)

    def test_match_on_initial_search_skips_extra_requests(self) -> None:
        self.plugin.chain = types.SimpleNamespace(
            search_medias=lambda **kwargs: [{"id": 343898}],
            recognize_media=lambda **kwargs: types.SimpleNamespace(
                tmdb_id=343898, title="一昭成名", year="2026", seasons={1: range(78)},
            ),
        )
        self.plugin._tmdb_raw_tv_search = lambda *_: self.fail("已匹配时不应再查询")
        decision, _, attempts = self.plugin._match_tmdb({"title": "一昭成名", "year": "2026"}, 78)
        self.assertTrue(decision.accepted)
        self.assertEqual(decision.winner.score, 80)
        self.assertEqual(len(attempts), 1)

    def test_raw_tmdb_search_uses_moviepilot_client_and_closes_it(self) -> None:
        calls = []

        class Search:
            def __init__(self, language=None):
                calls.append(("init", language))

            def tv_shows(self, term, release_year=None):
                calls.append(("search", term, release_year))
                return [{"id": 270845}, {"name": "missing id"}]

            def close(self):
                calls.append(("close",))

        tmdb_module = types.ModuleType("app.modules.themoviedb.tmdbv3api")
        tmdb_module.Search = Search
        with patch.dict(sys.modules, {
            "app.modules.themoviedb.tmdbv3api": tmdb_module,
        }):
            results = plugin_module.DoubanSubscribe._tmdb_raw_tv_search(
                "二龙湖·村暖花开",
                None,
            )

        self.assertEqual(results, [{"tmdb_id": 270845}])
        self.assertEqual(calls, [
            ("init", None),
            ("search", "二龙湖·村暖花开", None),
            ("close",),
        ])

    def test_numeric_suffix_rejects_standalone_sequel_s01(self) -> None:
        standalone = types.SimpleNamespace(
            tmdb_id=999003,
            title="二龙湖·村暖花开 第三季",
            original_title="",
            names=["二龙湖·村暖花开3"],
            year="2026",
            seasons={1: [object()] * 24},
            season_years={1: "2026"},
            actors=["张浩", "朱丽岚"],
            directors=["张浩"],
        )

        def search_medias(meta, **_kwargs):
            if meta.name == "二龙湖·村暖花开 第三季":
                return [types.SimpleNamespace(tmdb_id=999003)]
            return []

        self.plugin.chain = types.SimpleNamespace(
            search_medias=search_medias,
            recognize_media=lambda **_kwargs: standalone,
        )

        decision, media_by_key, attempts = self.plugin._match_tmdb({
            "title": "二龙湖·村暖花开3",
            "year": "2026",
            "episodes_count": 24,
            "actors": [{"name": "张浩"}, {"name": "朱丽岚"}],
            "directors": [{"name": "张浩"}],
        }, 24)

        self.assertFalse(decision.accepted)
        self.assertEqual(decision.status, "no_candidate")
        self.assertIn("父剧不存在目标季度 S03", decision.reason)
        self.assertIn("独立续季条目的 S01", decision.reason)
        self.assertEqual(media_by_key, {})
        self.assertTrue(any(
            item["parent_season_rejections"] for item in attempts
        ))

    def test_standalone_imdb_match_falls_back_to_parent_season(self) -> None:
        standalone = types.SimpleNamespace(
            tmdb_id=999003,
            title="二龙湖·村暖花开 第三季",
            original_title="",
            names=["二龙湖·村暖花开3"],
            year="2026",
            seasons={1: [object()] * 24},
            season_years={1: "2026"},
            actors=["张浩", "朱丽岚"],
            directors=["张浩"],
        )
        parent = types.SimpleNamespace(
            tmdb_id=374627,
            title="二龙湖·村暖花开",
            original_title="",
            names=["二龙湖·村暖花开3"],
            year="2024",
            seasons={1: [object()], 2: [object()], 3: [object()] * 24},
            season_years={3: "2026"},
            actors=["张浩", "朱丽岚"],
            directors=["张浩"],
        )
        self.plugin._tmdb_find_by_imdb_id = lambda _imdb_id: {
            "tv_results": [{"id": 999003}],
        }

        def search_medias(meta, **_kwargs):
            if meta.name == "二龙湖·村暖花开 第三季":
                return [types.SimpleNamespace(tmdb_id=374627)]
            return []

        self.plugin.chain = types.SimpleNamespace(
            search_medias=search_medias,
            recognize_media=lambda tmdbid, **_kwargs: (
                standalone if tmdbid == 999003 else parent
            ),
        )

        decision, media_by_key, attempts = self.plugin._match_tmdb({
            "title": "二龙湖·村暖花开3",
            "year": "2026",
            "episodes_count": 24,
            "actors": [{"name": "张浩"}, {"name": "朱丽岚"}],
            "directors": [{"name": "张浩"}],
            "imdb_id": "tt9999003",
        }, 24)

        self.assertTrue(decision.accepted)
        self.assertEqual(decision.winner.candidate.tmdb_id, 374627)
        self.assertEqual(decision.winner.candidate.season, 3)
        self.assertNotIn((999003, 1), media_by_key)
        self.assertEqual(attempts[0]["mode"], "imdb_exact")
        self.assertEqual(attempts[0]["rejected_parent_seasons"], [3])

    def test_first_season_can_still_match_a_new_tmdb_show(self) -> None:
        media = types.SimpleNamespace(
            tmdb_id=100001,
            title="测试新剧 第一季",
            original_title="",
            names=[],
            year="2026",
            seasons={1: [object()] * 12},
            season_years={1: "2026"},
            actors=["演员甲", "演员乙"],
            directors=[],
        )
        self.plugin.chain = types.SimpleNamespace(
            search_medias=lambda **_kwargs: [types.SimpleNamespace(tmdb_id=100001)],
            recognize_media=lambda **_kwargs: media,
        )

        decision, media_by_key, _attempts = self.plugin._match_tmdb({
            "title": "测试新剧 第一季",
            "year": "2026",
            "episodes_count": 12,
            "actors": [{"name": "演员甲"}, {"name": "演员乙"}],
        }, 12)

        self.assertTrue(decision.accepted)
        self.assertEqual(decision.winner.candidate.season, 1)
        self.assertIn((100001, 1), media_by_key)

    def test_tmdb_search_error_retries_and_records_diagnostics(self) -> None:
        calls = []

        def fail_search(**_kwargs):
            calls.append(True)
            raise RuntimeError("timeout")

        self.plugin.chain = types.SimpleNamespace(search_medias=fail_search)
        with patch.object(plugin_module.time, "sleep") as sleep:
            decision, _media, attempts = self.plugin._match_tmdb({
                "title": "测试剧",
                "year": "2026",
            }, 12)

        self.assertEqual(decision.status, "tmdb_search_error")
        self.assertEqual(len(calls), 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 5])
        self.assertEqual(attempts[0]["request_count"], 3)
        self.assertEqual(attempts[0]["error"], "timeout")

    def test_douban_full_info_page_supplies_imdb_id(self) -> None:
        self.plugin._run_douban_request = lambda _callable: types.SimpleNamespace(
            status_code=200,
            text="<tr><td>IMDb</td><td>tt35288698</td></tr>",
        )

        imdb_id = self.plugin._resolve_douban_imdb_id({
            "id": "37042229",
            "info_url": "https://www.douban.com/doubanapp/h5/movie/37042229/desc",
        })

        self.assertEqual(imdb_id, "tt35288698")
        self.assertEqual(
            self.plugin._douban_imdb_cache["37042229"],
            "tt35288698",
        )

    def test_imdb_exact_match_precedes_title_search(self) -> None:
        media = types.SimpleNamespace(
            tmdb_id=9988,
            title="改名后的电视剧",
            original_title="",
            names=[],
            year="2026",
            seasons={1: [object()]},
            season_years={1: "2026"},
            actors=[],
            directors=[],
        )
        self.plugin._tmdb_find_by_imdb_id = lambda _imdb_id: {
            "tv_results": [{"id": 9988}],
        }
        self.plugin.chain = types.SimpleNamespace(
            recognize_media=lambda **_kwargs: media,
            search_medias=lambda **_kwargs: self.fail("IMDb 命中后不应执行标题搜索"),
        )

        decision, media_by_key, attempts = self.plugin._match_tmdb({
            "title": "醉梦",
            "year": "2026",
            "imdb_id": "tt35288698",
        }, 16)

        self.assertTrue(decision.accepted)
        self.assertEqual(decision.winner.candidate.tmdb_id, 9988)
        self.assertIn("IMDb ID 精确关联", decision.winner.evidence)
        self.assertIn((9988, 1), media_by_key)
        self.assertEqual([item["mode"] for item in attempts], ["imdb_exact"])

    def test_imdb_empty_result_falls_back_and_rejects_wrong_title(self) -> None:
        wrong_media = types.SimpleNamespace(
            tmdb_id=312575,
            title="醉梦春夜",
            original_title="醉梦春夜",
            names=["坠梦春夜"],
            year="2026",
            seasons={1: [object(), object()]},
            season_years={1: "2026"},
            actors=["刘兰博", "时童", "李思颖"],
            directors=[],
        )
        self.plugin._tmdb_find_by_imdb_id = lambda _imdb_id: {"tv_results": []}
        self.plugin.chain = types.SimpleNamespace(
            search_medias=lambda **_kwargs: [types.SimpleNamespace(tmdb_id=312575)],
            recognize_media=lambda **_kwargs: wrong_media,
        )

        decision, _media_by_key, attempts = self.plugin._match_tmdb({
            "title": "醉梦",
            "year": "2026",
            "episodes_count": 16,
            "actors": [{"name": "刘诗诗"}, {"name": "胡先煦"}],
            "imdb_id": "tt35288698",
        }, 16)

        self.assertFalse(decision.accepted)
        self.assertEqual(decision.status, "low_score")
        self.assertEqual(decision.winner.score, 25)
        self.assertIn("TMDB 未收录 IMDb tt35288698", decision.reason)
        self.assertEqual(attempts[0]["mode"], "imdb_exact")

    def test_subscription_notification_setting_is_forwarded(self) -> None:
        mediainfo = types.SimpleNamespace(
            tmdb_id=654,
            title="通知测试剧",
            year="2026",
        )

        self.plugin._notify_subscription = True
        self.plugin._create_subscription(
            mediainfo=mediainfo,
            douban_id="987",
            season=1,
            total_episode=12,
            category="domestic",
            source_key="douban:987",
        )
        self.assertTrue(FakeSubscribeChain.add_calls[-1]["message"])

        self.plugin._notify_subscription = False
        self.plugin._create_subscription(
            mediainfo=mediainfo,
            douban_id="988",
            season=2,
            total_episode=12,
            category="domestic",
            source_key="douban:988",
        )
        self.assertFalse(FakeSubscribeChain.add_calls[-1]["message"])

    def test_maoyan_rank_payload_becomes_deduplicated_feed_items(self) -> None:
        payload = {
            "dataList": {
                "list": [
                    {
                        "seriesInfo": {
                            "name": "猫眼测试剧",
                            "releaseInfo": "上线10天",
                            "platformDesc": "全网",
                            "seriesId": 12345,
                            "imgUrl": "https://img.test/poster.jpg",
                        },
                    },
                    {
                        "seriesInfo": {
                            "name": "猫眼测试剧",
                            "releaseInfo": "上线10天",
                        },
                    },
                ],
            },
        }
        now = datetime.datetime(2026, 1, 5, 9, 0)

        items = self.plugin._parse_maoyan_items(
            payload=payload,
            list_type="tv",
            source_url="https://piaofang.maoyan.com/test",
            limit=10,
            now=now,
        )

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "猫眼测试剧")
        self.assertEqual(items[0].year, "2025")
        self.assertEqual(items[0].guid, "maoyan:tv:12345")
        self.assertIn("movieId=12345", items[0].link)

    def test_sync_can_process_maoyan_without_rss_source(self) -> None:
        self.plugin._rss_urls = ""
        self.plugin._maoyan_enabled = True
        self.plugin._maoyan_types = ["tv"]
        item = plugin_module.FeedItem(
            title="猫眼测试剧",
            guid="maoyan:tv:12345",
            source_url="https://piaofang.maoyan.com/test",
        )
        self.plugin._fetch_maoyan_lists = lambda _types: {"tv": {"items": [item]}}
        self.plugin._process_item = lambda value: {
            **value.to_dict(),
            "status": "subscribed",
            "subscribe_id": 77,
            "time": "2026-07-27T12:00:00+08:00",
        }

        summary = self.plugin.sync()

        self.assertTrue(summary["success"])
        self.assertEqual(summary["maoyan_lists"], 1)
        self.assertEqual(summary["subscribed"], 1)
        self.assertIn(item.key, self.plugin.get_data("processed_items"))

    def _maoyan_browser_module(self, action):
        module = types.ModuleType("app.helper.browser")
        module.PlaywrightHelper = lambda: types.SimpleNamespace(action=action)
        return {"app.helper.browser": module}

    def test_maoyan_uses_new_endpoint_and_shanghai_date_at_utc_day_boundary(self) -> None:
        now = datetime.datetime(2026, 10, 23, 17, tzinfo=datetime.timezone.utc)
        payload = {"dataList": {"list": [{"seriesInfo": {"name": "测试剧"}}]}}
        page = types.SimpleNamespace(evaluate=lambda *_args: payload)
        with patch.object(self.plugin, "_now_datetime", return_value=now):
            with patch.object(
                self.plugin, "_request_maoyan_browser_json", return_value=payload,
            ) as request:
                items = self.plugin._fetch_maoyan_list("web", page=page)
        url = request.call_args.args[1]
        self.assertEqual(
            url,
            "https://piaofang.maoyan.com/i/api/encrypt/dashboard/webHeatData"
            "?seriesType=1&showDate=20261024",
        )
        self.assertNotIn("platformType", url)
        self.assertEqual(items[0].source_url, url)

    def test_maoyan_both_ranks_share_one_browser_and_proxy(self) -> None:
        calls = []
        page = object()
        def action(**kwargs):
            calls.append(kwargs)
            kwargs["callback"](page)
        self.plugin._proxy = True
        with patch.dict(sys.modules, self._maoyan_browser_module(action)):
            with patch.object(plugin_module.settings, "PROXY", {"https": "test-proxy"}):
                with patch.object(self.plugin, "_fetch_maoyan_list", return_value=[]) as fetch:
                    results = self.plugin._fetch_maoyan_lists(["tv", "web", "tv"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["url"], plugin_module.MAOYAN_PAGE_URL)
        self.assertEqual(calls[0]["proxies"], {"https": "test-proxy"})
        self.assertTrue(calls[0]["headless"])
        self.assertEqual(calls[0]["timeout"], 30)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], ["tv", "web"])
        self.assertTrue(all(call.args[1] is page for call in fetch.call_args_list))
        self.assertEqual(fetch.call_args_list[0].args[2], fetch.call_args_list[1].args[2])
        self.assertEqual(results, {"tv": {"items": []}, "web": {"items": []}})

    def test_maoyan_browser_request_carries_page_headers_and_cleans_timer(self) -> None:
        with patch.object(types.SimpleNamespace(), "evaluate", create=True) as evaluate:
            evaluate.return_value = {"dataList": {"list": []}}
            page = types.SimpleNamespace(evaluate=evaluate)
            result = self.plugin._request_maoyan_browser_json(page, "https://test.invalid")
        script, url = evaluate.call_args.args
        self.assertEqual(url, "https://test.invalid")
        self.assertEqual(result, {"dataList": {"list": []}})
        for snippet in (
            "['csrf', 'uid']", "['deviceId', 'uuid']", "['channelId', 'channelId']",
            "credentials: 'same-origin'", "AbortController", "15000",
            "finally", "clearTimeout(timer)", "response.status",
        ):
            self.assertIn(snippet, script)

    def test_maoyan_one_browser_rank_failure_does_not_discard_other_rank(self) -> None:
        page = object()
        def action(**kwargs):
            kwargs["callback"](page)
        def fetch(list_type, *_args, **_kwargs):
            if list_type == "tv":
                raise RuntimeError("猫眼 HTTP 状态码 403")
            return ["web-result"]
        with patch.dict(sys.modules, self._maoyan_browser_module(action)):
            with patch.object(self.plugin, "_fetch_maoyan_list", side_effect=fetch) as request:
                results = self.plugin._fetch_maoyan_lists(["tv", "web"])
        self.assertIn("403", results["tv"]["error"])
        self.assertEqual(results["web"]["items"], ["web-result"])
        self.assertEqual(request.call_count, 2)

    def test_maoyan_browser_unavailable_falls_back_once_and_preserves_errors(self) -> None:
        def action(**_kwargs):
            raise RuntimeError("浏览器服务不可用")
        with patch.dict(sys.modules, self._maoyan_browser_module(action)):
            with patch.object(
                self.plugin, "_fetch_maoyan_list",
                side_effect=RuntimeError("猫眼 HTTP 状态码 403"),
            ) as fetch:
                results = self.plugin._fetch_maoyan_lists(["tv", "web"])
        self.assertEqual(fetch.call_count, 2)
        for result in results.values():
            self.assertIn("浏览器服务不可用", result["error"])
            self.assertIn("403", result["error"])
        self.assertTrue(all(len(call.args) == 1 for call in fetch.call_args_list))

    def test_maoyan_browser_silently_skipping_callback_is_detected(self) -> None:
        with patch.dict(
            sys.modules, self._maoyan_browser_module(lambda **_kwargs: None),
        ):
            with patch.object(
                self.plugin, "_fetch_maoyan_list", side_effect=RuntimeError("HTTP 403"),
            ) as fetch:
                results = self.plugin._fetch_maoyan_lists(["tv"])
        fetch.assert_called_once()
        self.assertIn("未执行榜单回调", results["tv"]["error"])
        self.assertIn("403", results["tv"]["error"])

    def test_maoyan_http_fallback_can_succeed_without_browser(self) -> None:
        response = types.SimpleNamespace(
            status_code=200,
            json=lambda: {"dataList": {"list": [
                {"seriesInfo": {"name": "直接请求成功", "seriesId": 42}},
            ]}},
        )
        request = types.SimpleNamespace(get_res=lambda *_args, **_kwargs: response)
        with patch.dict(
            sys.modules, self._maoyan_browser_module(lambda **_kwargs: None),
        ):
            with patch.object(plugin_module, "RequestUtils", return_value=request) as factory:
                results = self.plugin._fetch_maoyan_lists(["tv"])
        factory.assert_called_once_with(timeout=20)
        self.assertEqual(results["tv"]["items"][0].title, "直接请求成功")
        self.assertNotIn("error", results["tv"])

    def test_maoyan_missing_browser_page_does_not_issue_untracked_http_request(self) -> None:
        def action(**kwargs):
            kwargs["callback"](None)
        with patch.dict(sys.modules, self._maoyan_browser_module(action)):
            with patch.object(self.plugin, "_request_maoyan_http_json") as request:
                results = self.plugin._fetch_maoyan_lists(["tv"])
        self.assertIn("未提供有效", results["tv"]["error"])
        request.assert_not_called()

    def test_maoyan_browser_cleanup_error_does_not_repeat_completed_requests(self) -> None:
        def action(**kwargs):
            kwargs["callback"](object())
            raise RuntimeError("关闭浏览器失败")
        with patch.dict(sys.modules, self._maoyan_browser_module(action)):
            with patch.object(self.plugin, "_fetch_maoyan_list", return_value=[]) as fetch:
                results = self.plugin._fetch_maoyan_lists(["tv", "web"])
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(results, {"tv": {"items": []}, "web": {"items": []}})

    def test_maoyan_http_falsey_error_response_keeps_status_code(self) -> None:
        class ForbiddenResponse:
            status_code = 403
            def __bool__(self):
                return False
        request = types.SimpleNamespace(get_res=lambda *_args, **_kwargs: ForbiddenResponse())
        with patch.object(plugin_module, "RequestUtils", return_value=request):
            with self.assertRaisesRegex(RuntimeError, "HTTP 状态码 403"):
                self.plugin._request_maoyan_http_json("https://test.invalid")

    def test_maoyan_http_distinguishes_no_response_and_non_json(self) -> None:
        request = types.SimpleNamespace(get_res=lambda *_args, **_kwargs: None)
        with patch.object(plugin_module, "RequestUtils", return_value=request):
            with self.assertRaisesRegex(RuntimeError, "无响应"):
                self.plugin._request_maoyan_http_json("https://test.invalid")
        response = types.SimpleNamespace(
            status_code=200,
            json=lambda: (_ for _ in ()).throw(ValueError("invalid JSON")),
        )
        request.get_res = lambda *_args, **_kwargs: response
        with patch.object(plugin_module, "RequestUtils", return_value=request):
            with self.assertRaisesRegex(RuntimeError, "不是有效 JSON"):
                self.plugin._request_maoyan_http_json("https://test.invalid")

    def test_maoyan_invalid_payload_is_not_silently_an_empty_success(self) -> None:
        for payload in (
            None, [], "verification page", {}, {"status": False},
            {"dataList": []}, {"dataList": {"list": {}}},
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(RuntimeError):
                    self.plugin._parse_maoyan_items(payload, "tv", "test", 10)
        self.assertEqual(
            self.plugin._parse_maoyan_items({"dataList": {"list": []}}, "tv", "test", 10),
            [],
        )

    def test_maoyan_malformed_rows_do_not_discard_valid_items(self) -> None:
        payload = {"dataList": {"list": [
            None, "bad", {}, {"seriesInfo": []}, {"seriesInfo": {"name": 123}},
            {"seriesInfo": {"name": "有效条目", "seriesId": 789}},
        ]}}
        items = self.plugin._parse_maoyan_items(payload, "tv", "test", 10)
        self.assertEqual([item.title for item in items], ["有效条目"])
        self.assertEqual(items[0].guid, "maoyan:tv:789")

    def test_maoyan_sync_records_rank_error_and_processes_other_rank(self) -> None:
        self.plugin._rss_urls = ""
        self.plugin._maoyan_enabled = True
        self.plugin._maoyan_types = ["tv", "web"]
        item = plugin_module.FeedItem(title="测试剧", guid="maoyan:web:7")
        self.plugin._fetch_maoyan_lists = lambda _types: {
            "tv": {"error": "猫眼浏览器请求失败：HTTP 403"},
            "web": {"items": [item]},
        }
        self.plugin._process_item = lambda value: {
            **value.to_dict(), "status": "subscribed", "subscribe_id": 77,
        }

        summary = self.plugin.sync()

        self.assertEqual(summary["maoyan_lists"], 1)
        self.assertEqual(summary["subscribed"], 1)
        self.assertEqual(summary["failed"], 1)
        failure = next(
            row for row in self.plugin.get_data("history")
            if row["status"] == "maoyan_error"
        )
        self.assertIn("403", failure["reason"])
        self.assertEqual(failure["key"], "maoyan:tv:fetch")
        self.assertIn(item.key, self.plugin.get_data("processed_items"))

    def test_douban_rate_limit_has_distinct_status(self) -> None:
        item = plugin_module.FeedItem(
            title="南部档案",
            guid="maoyan:tv:1",
            source_url="https://piaofang.maoyan.com/test",
            year="2026",
        )
        self.plugin.chain = types.SimpleNamespace(
            match_doubaninfo=lambda **_kwargs: (_ for _ in ()).throw(
                LimitException("限流期间，跳过调用")
            ),
        )

        record = self.plugin._process_item(item)

        self.assertEqual(record["status"], "douban_rate_limited")
        self.assertIn("下次执行", record["reason"])

    def test_source_batch_stops_after_douban_rate_limit(self) -> None:
        items = [
            plugin_module.FeedItem(title="条目一", guid="maoyan:tv:1"),
            plugin_module.FeedItem(title="条目二", guid="maoyan:tv:2"),
        ]
        calls = []

        def process_item(item):
            calls.append(item.title)
            return {
                **item.to_dict(),
                "status": "douban_rate_limited",
                "reason": "rate limited",
            }

        self.plugin._process_item = process_item
        summary = {
            "items": 0,
            "subscribed": 0,
            "existing": 0,
            "skipped": 0,
            "failed": 0,
        }

        stopped = self.plugin._process_source_items(
            items=items,
            history=[],
            processed_items={},
            completed_keys=set(),
            summary=summary,
        )

        self.assertTrue(stopped)
        self.assertEqual(calls, ["条目一"])
        self.assertEqual(summary["items"], 1)
        self.assertEqual(summary["failed"], 1)

    def test_douban_search_removes_quotes_and_retries_without_year(self) -> None:
        item = plugin_module.FeedItem(
            title="二龙湖·“村”暖花开3",
            guid="maoyan:tv:3",
            year="2026",
        )
        search_calls = []

        def match_doubaninfo(**kwargs):
            search_calls.append(kwargs)
            if kwargs["name"] == "二龙湖·村暖花开3" and kwargs["year"] is None:
                return {"id": "123456"}
            return None

        self.plugin.chain = types.SimpleNamespace(
            match_doubaninfo=match_doubaninfo,
            douban_info=lambda **_kwargs: {
                "id": "123456",
                "title": "二龙湖·村暖花开3",
            },
        )

        with patch.object(plugin_module.time, "sleep"):
            result = self.plugin._resolve_douban(item)

        self.assertEqual(result["id"], "123456")
        self.assertEqual(
            [
                (call["name"], call["year"], call["season"])
                for call in search_calls
            ],
            [
                ("二龙湖·“村”暖花开3", "2026", None),
                ("二龙湖·村暖花开3", "2026", None),
                ("二龙湖·“村”暖花开3", None, None),
                ("二龙湖·村暖花开3", None, None),
            ],
        )
        self.assertTrue(all(call["raise_exception"] for call in search_calls))

    def test_douban_search_uses_base_title_and_explicit_season(self) -> None:
        cases = (
            ("中餐厅 第十季", "中餐厅", 10, "37814458"),
            ("半熟恋人 第五季", "半熟恋人", 5, "37815127"),
        )

        for source_title, base_title, season, douban_id in cases:
            with self.subTest(title=source_title):
                item = plugin_module.FeedItem(
                    title=source_title,
                    guid=f"maoyan:tv:{douban_id}",
                    year="2026",
                )
                search_calls = []

                def match_doubaninfo(**kwargs):
                    search_calls.append(kwargs)
                    if (
                        kwargs["name"] == base_title
                        and kwargs["year"] == "2026"
                        and kwargs["season"] == season
                    ):
                        return {"id": douban_id}
                    return None

                self.plugin.chain = types.SimpleNamespace(
                    match_doubaninfo=match_doubaninfo,
                    douban_info=lambda **_kwargs: {
                        "id": douban_id,
                        "title": source_title,
                    },
                )

                with patch.object(plugin_module.time, "sleep"):
                    result = self.plugin._resolve_douban(item)

                self.assertEqual(result["id"], douban_id)
                self.assertEqual(
                    (
                        search_calls[0]["name"],
                        search_calls[0]["year"],
                        search_calls[0]["season"],
                    ),
                    (base_title, "2026", season),
                )

    def test_durable_processed_index_survives_history_removal(self) -> None:
        record = {
            "key": "rss:old-item",
            "title": "已经完成的旧条目",
            "status": "subscribed",
            "subscribe_id": 99,
            "time": "2026-07-01T00:00:00+08:00",
        }
        self.plugin.save_data("history", [record])

        migrated = self.plugin._processed_index()
        self.plugin.save_data("history", [])
        persisted = self.plugin._processed_index([])

        self.assertIn("rss:old-item", migrated)
        self.assertIn("rss:old-item", persisted)

    def test_sync_skips_processed_item_when_history_is_empty(self) -> None:
        item = plugin_module.FeedItem(
            title="已经处理过的剧",
            source_url="https://example.test/feed",
            douban_id="987654",
        )
        self.plugin.save_data("history", [])
        self.plugin.save_data("processed_items", {
            item.key: {"key": item.key, "status": "subscribed"},
        })
        self.plugin._fetch_feed = lambda _url: [item]
        self.plugin._process_item = lambda _item: self.fail(
            "永久索引中的条目不应再次进入订阅处理",
        )

        summary = self.plugin.sync()

        self.assertEqual(summary["items"], 1)
        self.assertEqual(summary["skipped"], 1)
        self.assertEqual(summary["subscribed"], 0)


if __name__ == "__main__":
    unittest.main()
