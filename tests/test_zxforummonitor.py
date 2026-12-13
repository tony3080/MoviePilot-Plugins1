"""Host-isolated monitoring, durable queue and Telegram routing regressions."""

import ast
import copy
import importlib.util
import json
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch


with patch.dict(sys.modules):
    for module_name in list(sys.modules):
        if module_name == "apscheduler" or module_name.startswith("apscheduler."):
            del sys.modules[module_name]
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.combining import OrTrigger

    SCHEDULER_MODULES = {
        name: module for name, module in sys.modules.items()
        if name == "apscheduler" or name.startswith("apscheduler.")
    }


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins.v2" / "zxforummonitor"


class PluginBase:
    def __init__(self):
        self.data = {}
        self.messages = []
        self.config = {}
        self.fail = False

    def get_data(self, key):
        return copy.deepcopy(self.data.get(key))

    def save_data(self, key, value):
        self.data[key] = copy.deepcopy(value)

    def update_config(self, config):
        self.config = dict(config)

    def post_message(self, **kwargs):
        if self.fail:
            raise RuntimeError("fake transport failed")
        self.messages.append(kwargs)


def load_plugin():
    replacements = dict(SCHEDULER_MODULES)
    for name in (
        "app", "app.log", "app.plugins", "app.schemas", "app.schemas.types",
    ):
        replacements[name] = types.ModuleType(name)
    replacements["app.log"].logger = types.SimpleNamespace(
        warning=lambda *args: None, error=lambda *args: None, info=lambda *args: None,
    )
    replacements["app.plugins"]._PluginBase = PluginBase
    replacements["app.schemas.types"].NotificationType = types.SimpleNamespace(
        Plugin="plugin",
    )
    replacements["app.schemas.types"].MessageChannel = types.SimpleNamespace(
        Telegram="telegram",
    )
    name = "zxforummonitor_test_plugin"
    spec = importlib.util.spec_from_file_location(
        name, PLUGIN / "__init__.py", submodule_search_locations=[str(PLUGIN)],
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    with patch.dict(sys.modules, replacements):
        spec.loader.exec_module(module)
        module.test_core = sys.modules[f"{name}.core"]
        module.test_telegram = sys.modules[f"{name}.telegram"]
    return module


MODULE = load_plugin()
CORE = MODULE.test_core
TELEGRAM = MODULE.test_telegram


def row(identity, text=None):
    return {
        "id": f"data-discuss-id:{identity}",
        "text": text or f"message {identity}",
        "author": "tester",
        "time": "2026-11-09 12:00",
        "link": f"/forum/discussDetail?id={identity}",
    }


class CoreTest(unittest.TestCase):
    def test_cookie_header_normalization(self):
        self.assertEqual(
            CORE.normalize_cookie("Cookie: session=fake; other=1\nflag=yes"),
            "session=fake; other=1; flag=yes",
        )

    def test_url_only_accepts_target_site_without_credentials(self):
        self.assertEqual(CORE.validate_url(CORE.DEFAULT_URL), CORE.DEFAULT_URL)
        for url in (
            "https://attacker.test/forum/list",
            "https://pc.zx017.net.attacker.test/forum/list",
            "http://pc.zx017.net/forum/list",
            "https://name:password@pc.zx017.net/forum/list",
            "https://pc.zx017.net/forum/list?token=fake",
        ):
            with self.subTest(url=url), self.assertRaises(CORE.MonitorError):
                CORE.validate_url(url)

    def test_errors_and_unverified_empty_do_not_become_snapshots(self):
        for payload in (
            None, {}, {"items": []}, {"error": "login"},
            {"items": [{"text": "no identity"}]},
            {"items": [{"id": "1", "text": ""}]},
            {"items": [{"id": "1", "text": ""}, row("2")]},
        ):
            with self.subTest(payload=payload), self.assertRaises(CORE.MonitorError):
                CORE.normalize_snapshot(payload, CORE.DEFAULT_URL, True)
        self.assertEqual(
            CORE.normalize_snapshot({"items": [], "empty": True}, CORE.DEFAULT_URL, True),
            [],
        )

    def test_id_survives_reordering_and_text_edits(self):
        first = CORE.normalize_snapshot({"items": [row("1")]}, CORE.DEFAULT_URL, True)
        edited = CORE.normalize_snapshot(
            {"items": [row("1", "edited"), row("1")]}, CORE.DEFAULT_URL, True,
        )
        self.assertEqual(first[0]["key"], edited[0]["key"])
        self.assertEqual(len(edited), 1)

    def test_baseline_and_new_items_in_old_to_new_order(self):
        state = CORE.new_state()
        before = CORE.normalize_snapshot(
            {"items": [row("2"), row("1")]}, CORE.DEFAULT_URL, True,
        )
        self.assertEqual(CORE.stage_snapshot(state, before, False), 0)
        self.assertTrue(state["initialized"])
        after = CORE.normalize_snapshot(
            {"items": [row("4"), row("3"), row("2")]}, CORE.DEFAULT_URL, True,
        )
        self.assertEqual(CORE.stage_snapshot(state, after, False), 2)
        self.assertEqual([item["text"] for item in state["pending"]], ["message 3", "message 4"])

    def test_identical_body_with_different_ids_is_two_messages(self):
        items = CORE.normalize_snapshot(
            {"items": [row("1", "same"), row("2", "same")]}, CORE.DEFAULT_URL, False,
        )
        self.assertNotEqual(items[0]["key"], items[1]["key"])

    def test_safe_links_strip_tokens_and_external_destinations(self):
        self.assertEqual(
            CORE.safe_link("/forum/discussDetail?id=12&token=fake&utm_source=x", CORE.DEFAULT_URL),
            "https://pc.zx017.net/forum/discussDetail?id=12",
        )
        self.assertEqual(CORE.safe_link("https://elsewhere.test/path", CORE.DEFAULT_URL), "")
        self.assertEqual(CORE.safe_link("javascript:alert(1)", CORE.DEFAULT_URL), "")
        self.assertEqual(CORE.safe_link("https://user:fake@pc.zx017.net/forum/list", CORE.DEFAULT_URL), "")

    def test_long_message_preserves_unicode_and_all_text(self):
        item = {
            "text": "x" * 5000 + "\U0001f600" * 3000,
            "author": "", "time": "", "images": [],
            "link": CORE.DEFAULT_URL,
        }
        parts = CORE.notification_parts(item)
        self.assertGreater(len(parts), 2)
        self.assertTrue(all(len(part.encode("utf-16-le")) // 2 <= 3000 for part in parts))
        self.assertEqual("".join(parts), item["text"] + "\n\n" + item["link"])

    def test_snapshot_body_is_not_silently_truncated(self):
        text = "x" * 40000
        items = CORE.normalize_snapshot(
            {"items": [row("1", text)]}, CORE.DEFAULT_URL, True,
        )
        self.assertEqual(items[0]["text"], text)

    def test_image_hosts_and_signed_urls(self):
        image = "http://sr-img-upload-1251605428.cos.ap-shanghai.myqcloud.com/forum/photo.jpg?sign=example"
        self.assertEqual(CORE.safe_image(image, CORE.DEFAULT_URL), image.replace("http:", "https:"))
        self.assertEqual(
            CORE.safe_image("https://img1-cdn-picsh.stock-ring.com/forum/original.png", CORE.DEFAULT_URL),
            "https://img1-cdn-picsh.stock-ring.com/forum/original.png",
        )
        for value in ("https://attacker.test/a.jpg", "file:///tmp/a", "https://x:y@cdncos.aigupiao.com/a"):
            self.assertEqual(CORE.safe_image(value, CORE.DEFAULT_URL), "")
        items = CORE.normalize_snapshot({"items": [{**row("1"), "images": [image, image]}]}, CORE.DEFAULT_URL, True)
        self.assertEqual(len(items[0]["images"]), 1)
        self.assertNotIn("photo.jpg", "".join(CORE.notification_parts(items[0])))
        with self.assertRaises(CORE.MonitorError):
            CORE.normalize_snapshot({"items": [{**row("1"), "images": ["https://unknown.test/a.jpg"]}]}, CORE.DEFAULT_URL, True)

    def test_pdf_attachments_are_normalized_and_backfill_is_filtered(self):
        items = CORE.normalize_snapshot({
            "items": [{**row("1"), "documents": [{
                "url": "https://cdncos.aigupiao.com/files/a.pdf", "name": "a.pdf",
            }]}],
        }, CORE.DEFAULT_URL, True, "V专栏")
        self.assertEqual(items[0]["circle"], "V专栏")
        self.assertEqual(items[0]["documents"][0]["name"], "a.pdf")
        state = CORE.new_state()
        self.assertEqual(
            CORE.stage_snapshot(state, items, True, "2026-11-09 00:00"), 1,
        )
        with self.assertRaises(CORE.MonitorError):
            CORE.normalize_snapshot({"items": [{**row("2"), "documents": [
                "https://attacker.test/a.pdf",
            ]}]}, CORE.DEFAULT_URL, True)

    def test_new_pdf_on_seen_post_queues_attachment_only(self):
        item = CORE.normalize_snapshot({"items": [row("1")]}, CORE.DEFAULT_URL, True)[0]
        state = CORE.new_state()
        self.assertEqual(CORE.stage_snapshot(state, [item], False), 0)
        state["history"].append({**item, "documents": 0})
        enriched = {
            **item,
            "documents": [{
                "url": "https://cdncos.aigupiao.com/files/a.pdf", "name": "a.pdf",
            }],
        }
        self.assertEqual(CORE.stage_snapshot(state, [enriched], False), 1)
        self.assertTrue(state["pending"][0]["attachment_only"])
        self.assertEqual(state["pending"][0]["next_part"], len(CORE.notification_parts(enriched)))
        self.assertEqual(state["pending"][0]["next_document"], 0)
        self.assertEqual(CORE.stage_snapshot(state, [enriched], False), 0)
        state["pending"].clear()
        state["history"].clear()
        state["document_sent"][item["key"]] = [CORE.document_key(enriched["documents"][0])]
        self.assertEqual(CORE.stage_snapshot(state, [enriched], False), 0)

    def test_additional_pdf_only_queues_the_unsent_file(self):
        item = CORE.normalize_snapshot({"items": [row("1")]}, CORE.DEFAULT_URL, True)[0]
        first = {"url": "https://cdncos.aigupiao.com/a.pdf", "name": "a.pdf"}
        second = {"url": "https://cdncos.aigupiao.com/b.pdf", "name": "b.pdf"}
        state = CORE.new_state()
        CORE.stage_snapshot(state, [item], False)
        state["document_sent"][item["key"]] = [CORE.document_key(first)]
        self.assertEqual(CORE.stage_snapshot(state, [{
            **item, "documents": [first, second],
        }], False), 1)
        self.assertEqual(state["pending"][0]["documents"], [second])

    def test_later_image_on_delivered_text_is_queued_once_without_body(self):
        item = CORE.normalize_snapshot({"items": [row("1")]}, CORE.DEFAULT_URL, True)[0]
        state = CORE.new_state()
        CORE.stage_snapshot(state, [item], False)
        enriched = {**item, "images": ["https://cdncos.aigupiao.com/later.png?sign=first"]}
        self.assertEqual(CORE.stage_snapshot(state, [enriched], False), 1)
        queued = state["pending"][0]
        self.assertTrue(queued["attachment_only"])
        self.assertTrue(queued["attachment_images"])
        self.assertEqual(queued["images"], enriched["images"])
        self.assertEqual(queued["documents"], [])
        self.assertEqual(CORE.stage_snapshot(state, [enriched], False), 0)
        state["pending"].clear()
        state["image_sent"][item["key"]] = [CORE.image_key(enriched["images"][0])]
        enriched["images"][0] = "https://cdncos.aigupiao.com/later.png?sign=renewed"
        self.assertEqual(CORE.stage_snapshot(state, [enriched], False), 0)

    def test_old_image_counts_migrate_without_replaying_baseline_images(self):
        item = CORE.normalize_snapshot({"items": [row("1")]}, CORE.DEFAULT_URL, True)[0]
        first = "https://cdncos.aigupiao.com/first.png"
        second = "https://cdncos.aigupiao.com/second.png"
        for count, expected in ((0, [first, second]), (1, [second]), (2, [])):
            with self.subTest(count=count):
                state = CORE.new_state()
                state.update(initialized=True, seen=[item["key"]])
                state["history"] = [{"link": item["link"], "images": count}]
                CORE.stage_snapshot(state, [{**item, "images": [first, second]}], False)
                self.assertEqual(state["pending"][0]["images"] if state["pending"] else [], expected)
        state = CORE.new_state()
        state.update(initialized=True, seen=[item["key"]])
        self.assertEqual(CORE.stage_snapshot(state, [{**item, "images": [first]}], False), 0)
        self.assertEqual(state["image_sent"][item["key"]], [CORE.image_key(first)])

    def test_circle_has_separate_baseline(self):
        self.assertNotEqual(
            CORE.source_key(CORE.DEFAULT_URL, "li", "", "实战教学"),
            CORE.source_key(CORE.DEFAULT_URL, "li", "", "其他"),
        )

    def test_latest_ignores_pinned_dom_order(self):
        items = CORE.normalize_snapshot({"items": [
            {**row("100"), "time": "2026-11-08 12:00:00"},
            {**row("200"), "time": "2026-11-09 12:00:00"},
            {**row("150"), "time": "2026-11-09 11:00:00"},
        ]}, CORE.DEFAULT_URL, True)
        self.assertEqual(CORE.latest_item(items)["text"], "message 200")

    def test_beijing_timestamps_and_legacy_display(self):
        before = datetime.now(timezone.utc)
        stamp = datetime.fromisoformat(CORE.beijing_now())
        after = datetime.now(timezone.utc)
        self.assertEqual(stamp.utcoffset(), timedelta(hours=8))
        self.assertLessEqual(before.replace(microsecond=0), stamp)
        self.assertLessEqual(stamp, after)
        for old in ("2026-11-09T07:55:39+00:00", "2026-11-09T07:55:39Z",
                    "2026-11-09T07:55:39", "2026-11-09T15:55:39+08:00"):
            with self.subTest(old=old):
                self.assertEqual(CORE.beijing_time(old), "2026-11-09T15:55:39+08:00")
        self.assertEqual(CORE.beijing_time(""), "")


class ScheduleTest(unittest.TestCase):
    def setUp(self):
        scheduler_patch = patch.dict(sys.modules, SCHEDULER_MODULES)
        scheduler_patch.start()
        self.addCleanup(scheduler_patch.stop)

    def trigger(self):
        plugin = MODULE.ZxForumMonitor()
        plugin.init_plugin({"enabled": True})
        services = plugin.get_service()
        self.assertEqual(len(services), 1)
        self.assertEqual(services[0]["kwargs"], {"max_instances": 1, "coalesce": True})
        trigger = services[0]["trigger"]
        self.assertIsInstance(trigger, OrTrigger)
        self.assertTrue(all(str(part.timezone) == "Asia/Shanghai" for part in trigger.triggers))
        return trigger

    def test_boundary_next_runs_use_beijing_even_from_utc(self):
        trigger = self.trigger()
        cases = [
            ("2026-11-09T07:30:01+08:00", "2026-11-09T08:00:00+08:00"),
            ("2026-11-09T08:00:01+08:00", "2026-11-09T08:01:00+08:00"),
            ("2026-11-09T15:59:01+08:00", "2026-11-09T16:00:00+08:00"),
            ("2026-11-09T16:00:01+08:00", "2026-11-09T16:30:00+08:00"),
            ("2026-11-13T23:30:01+08:00", "2026-11-14T00:00:00+08:00"),
            ("2026-11-14T00:00:01+08:00", "2026-11-14T01:00:00+08:00"),
            ("2026-11-15T08:00:01+08:00", "2026-11-15T09:00:00+08:00"),
            ("2026-11-15T23:00:01+08:00", "2026-11-16T00:00:00+08:00"),
        ]
        for current, expected in cases:
            with self.subTest(current=current):
                now = datetime.fromisoformat(current).astimezone(timezone.utc)
                self.assertEqual(trigger.get_next_fire_time(None, now), datetime.fromisoformat(expected))

    def test_complete_week_has_exact_slots_and_no_duplicates(self):
        trigger = self.trigger()
        start = datetime(2026, 11, 9, tzinfo=CORE.BEIJING_TZ)
        end = start + timedelta(days=7)
        expected = []
        current = start
        while current < end:
            if current.weekday() < 5:
                due = 8 <= current.hour < 16 or current.minute in (0, 30)
            else:
                due = current.minute == 0
            if due:
                expected.append(current)
            current += timedelta(minutes=1)
        actual = []
        previous = None
        now = start.astimezone(timezone.utc)
        for _ in range(len(expected) + 1):
            next_run = trigger.get_next_fire_time(previous, now)
            if next_run >= end:
                break
            actual.append(next_run)
            previous = next_run
            now = next_run + timedelta(microseconds=1)
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual), 2608)


class RuntimeTest(unittest.TestCase):
    def setUp(self):
        scheduler_patch = patch.dict(sys.modules, SCHEDULER_MODULES)
        scheduler_patch.start()
        self.addCleanup(scheduler_patch.stop)
        image_module = types.ModuleType("app.helper.image")
        image_module.ImageHelper = lambda: types.SimpleNamespace(fetch_image=lambda _url: b"image")
        config_module = types.ModuleType("app.core.config")
        config_module.settings = types.SimpleNamespace(PROXY={"https": "http://proxy"})
        image_patch = patch.dict(sys.modules, {
            "app.helper.image": image_module, "app.core.config": config_module,
        })
        image_patch.start()
        self.addCleanup(image_patch.stop)
        self.plugin = MODULE.ZxForumMonitor()
        self.config = {
            "cookie": "session=fake-cookie",
            "authorization": "Bearer fake-token",
            "telegram_userid": "-100123",
            "notify_errors": False,
        }
        self.plugin.init_plugin(self.config)
        self.rows = [row("1")]
        self.plugin._fetch_snapshot = lambda _config: {"items": self.rows}

    def state(self):
        return next(iter(self.plugin.data.values()))

    def test_first_poll_only_baselines_and_restart_deduplicates(self):
        self.assertEqual(self.plugin.check()["submitted"], 0)
        self.rows = [row("2"), row("1")]
        self.assertEqual(self.plugin.check()["submitted"], 1)
        message = self.plugin.messages[0]
        self.assertEqual(message["channel"], "telegram")
        self.assertEqual(message["userid"], "-100123")
        self.assertEqual(message["mtype"], "plugin")
        self.assertIn("message 2", message["text"])
        restarted = MODULE.ZxForumMonitor()
        restarted.data = self.plugin.data
        restarted.init_plugin(self.config)
        restarted._fetch_snapshot = self.plugin._fetch_snapshot
        self.assertEqual(restarted.check()["submitted"], 0)
        self.assertFalse(restarted.messages)
        self.assertNotIn("fake-cookie", repr(self.state()))
        self.assertNotIn("fake-token", repr(self.state()))

    def test_send_existing_is_explicit_and_batched(self):
        self.plugin.init_plugin({**self.config, "send_existing": True, "max_send": 1})
        self.rows = [row("3"), row("2"), row("1")]
        result = self.plugin.check()
        self.assertEqual(result["submitted"], 1)
        self.assertEqual(len(self.state()["pending"]), 2)
        self.assertIn("message 1", self.plugin.messages[0]["text"])
        self.plugin.check()
        self.plugin.check()
        self.assertEqual(len(self.plugin.messages), 3)
        self.assertFalse(self.state()["pending"])

    def test_failed_submission_is_retained_across_restart(self):
        self.plugin.check()
        self.rows = [row("2"), row("1")]
        self.plugin.fail = True
        self.assertEqual(self.plugin.check()["status"], "error")
        self.assertEqual(len(self.state()["pending"]), 1)
        restarted = MODULE.ZxForumMonitor()
        restarted.data = self.plugin.data
        restarted.init_plugin(self.config)
        restarted._fetch_snapshot = self.plugin._fetch_snapshot
        self.assertEqual(restarted.check()["submitted"], 1)
        self.assertEqual(len(restarted.messages), 1)
        self.assertFalse(next(iter(restarted.data.values()))["pending"])

    def test_long_post_resumes_after_successful_segment(self):
        self.plugin.check()
        self.rows = [row("2", "x" * 9000)]
        original = self.plugin.post_message
        count = 0

        def fail_second_part(**kwargs):
            nonlocal count
            count += 1
            if count == 2:
                raise RuntimeError("submission failed")
            original(**kwargs)

        self.plugin.post_message = fail_second_part
        self.assertEqual(self.plugin.check()["status"], "error")
        self.assertEqual(self.state()["pending"][0]["next_part"], 1)
        self.plugin.post_message = original
        self.plugin.check()
        self.assertEqual(len(self.plugin.messages), 4)
        self.assertFalse(self.state()["pending"])

    def test_login_failure_keeps_baseline_and_drains_pending(self):
        self.plugin.check()
        self.rows = [row("2"), row("1")]
        self.plugin.fail = True
        self.plugin.check()
        seen = self.state()["seen"]
        self.plugin.fail = False
        self.plugin._fetch_snapshot = lambda _config: {"error": "login"}
        self.assertEqual(self.plugin.check()["status"], "error")
        self.assertEqual(self.state()["seen"], seen)
        self.assertFalse(self.state()["pending"])
        self.assertEqual(len(self.plugin.messages), 1)
        self.assertIn("登录", self.state()["last_error"])

    def test_empty_or_unrecognized_page_never_initializes(self):
        self.plugin._fetch_snapshot = lambda _config: {"items": []}
        self.assertEqual(self.plugin.check()["status"], "error")
        self.assertFalse(self.state()["initialized"])
        self.assertFalse(self.state()["seen"])
        self.assertFalse(self.plugin.messages)

    def test_missing_cookie_does_not_request_site(self):
        self.plugin.init_plugin({"notify_errors": False})
        self.plugin._fetch_snapshot = lambda _config: self.fail("must not fetch")
        self.assertEqual(self.plugin.check()["status"], "error")
        self.assertIn("Cookie", self.state()["last_error"])

    def test_overlap_is_skipped_and_shutdown_cancels(self):
        self.plugin._run_lock.acquire()
        try:
            self.assertEqual(self.plugin.check()["status"], "busy")
        finally:
            self.plugin._run_lock.release()
        self.plugin.stop_service()
        self.assertEqual(self.plugin.check()["status"], "stopped")
        self.assertFalse(self.plugin.data)

    def test_configuration_change_during_fetch_cancels_old_dispatch(self):
        def reconfigure(_config):
            self.plugin.init_plugin({**self.config, "telegram_userid": "new-user"})
            return {"items": [row("2")]}

        self.plugin.check()
        self.plugin._fetch_snapshot = reconfigure
        self.assertEqual(self.plugin.check()["status"], "stopped")
        self.assertFalse(self.plugin.messages)
        self.assertEqual(len(self.state()["seen"]), 1)

    def test_errors_are_safe_and_notifications_are_throttled(self):
        self.plugin.init_plugin({**self.config, "notify_errors": True})

        def fail_browser(_config):
            raise RuntimeError("fake-cookie fake-token https://site/?token=secret")

        self.plugin._fetch_snapshot = fail_browser
        self.plugin.check()
        self.plugin.check()
        self.assertEqual(len(self.plugin.messages), 1)
        self.assertNotIn("secret", repr(self.plugin.messages))
        self.assertNotIn("fake-cookie", repr(self.state()))

    def test_corrupt_state_is_not_reset_into_replay(self):
        self.plugin.check()
        key = next(iter(self.plugin.data))
        self.plugin.data[key] = {"initialized": True, "seen": "broken"}
        before = copy.deepcopy(self.plugin.data)
        self.assertEqual(self.plugin.check()["status"], "error")
        self.assertEqual(self.plugin.data, before)
        self.assertFalse(self.plugin.messages)

    def test_native_settings_page_and_scheduler(self):
        self.assertEqual(self.plugin.get_service(), [])
        self.plugin.init_plugin({**self.config, "enabled": True})
        self.assertIsInstance(self.plugin.get_service()[0]["trigger"], OrTrigger)
        form, defaults = self.plugin.get_form()
        self.assertTrue(form)
        self.assertEqual(defaults["url"], CORE.DEFAULT_URL)
        self.assertEqual(defaults["timezone"], "Asia/Shanghai")
        self.assertNotIn("cron", defaults)
        api = self.plugin.get_api()[0]
        self.assertEqual(api["methods"], ["POST"])
        self.assertEqual(api["auth"], "bear")
        self.assertTrue(self.plugin.get_page())

    def test_schedule_upgrade_preserves_credentials_and_deduplication(self):
        self.plugin.check()
        baseline = copy.deepcopy(self.plugin.data)
        self.plugin.init_plugin({
            **self.config, "enabled": True, "cron": "* * * * *", "timezone": "UTC",
        })
        self.assertEqual(self.plugin.config["timezone"], "Asia/Shanghai")
        self.assertNotIn("cron", self.plugin.config)
        for name, value in self.config.items():
            self.assertEqual(self.plugin.config[name], value)
        self.assertEqual(self.plugin.data, baseline)
        self.assertIsInstance(self.plugin.get_service()[0]["trigger"], OrTrigger)
        self.assertFalse(self.plugin.messages)

    def test_page_converts_utc_history_without_modifying_saved_state(self):
        self.plugin.check()
        key = next(iter(self.plugin.data))
        state = self.plugin.data[key]
        state["last_check"] = "2026-11-09T07:55:00+00:00"
        state["history"] = [{"date": "2026-11-09T07:55:00+00:00", "title": "example"}]
        self.plugin.save_data("last_test", {
            "date": "2026-11-09T07:55:39+00:00", "status": "success",
            "success": True, "message": "example",
        })
        before = copy.deepcopy(self.plugin.data)
        page = self.plugin.get_page()[0]["content"]
        self.assertIn("2026-11-09T15:55:00+08:00", page[0]["text"])
        table = next(item for item in page if item["component"] == "VDataTableVirtual")
        self.assertEqual(table["props"]["items"][0]["date"], "2026-11-09T15:55:00+08:00")
        self.assertEqual(table["props"]["headers"][0]["title"], "时间（北京时间）")
        alert = next(item for item in page if item["component"] == "VAlert")
        self.assertIn("2026-11-09T15:55:39+08:00", alert["text"])
        self.assertEqual(self.plugin.data, before)

    def test_legacy_default_selector_is_migrated(self):
        self.plugin.init_plugin({**self.config, "item_selector": CORE.LEGACY_ITEM_SELECTOR})
        self.assertEqual(self.plugin._config["item_selector"], CORE.DEFAULT_ITEM_SELECTOR)
        self.plugin.init_plugin({**self.config, "item_selector": ".custom-messages"})
        self.assertEqual(self.plugin._config["item_selector"], ".custom-messages")

    def test_browser_runs_on_mp_with_credentials_not_on_local_computer(self):
        calls = []

        class Page:
            url = CORE.DEFAULT_URL

            def evaluate(self, script, argument):
                calls.append(("evaluate", script, argument))
                if "circleName" in argument and "itemSelector" not in argument:
                    return {"circleId": "283", "reload": True}
                return {"items": [row("1")]}

            def goto(self, url, **kwargs):
                calls.append(("goto", url, kwargs))

        class Browser:
            def action(self, **kwargs):
                calls.append(("action", {key: value for key, value in kwargs.items() if key != "callback"}))
                return kwargs["callback"](Page())

        browser_module = types.ModuleType("app.helper.browser")
        browser_module.PlaywrightHelper = Browser
        with patch.dict(sys.modules, {"app.helper.browser": browser_module}):
            payload = MODULE.ZxForumMonitor._fetch_snapshot(self.plugin, self.plugin._config)
        self.assertEqual(len(payload["items"]), 1)
        self.assertTrue(calls[0][1]["headless"])
        self.assertEqual(calls[0][1]["cookies"], "session=fake-cookie")
        self.assertEqual(calls[1][2], "Bearer fake-token")
        self.assertIn("itemSelector", calls[-1][2])
        self.assertEqual(calls[-1][2]["circleId"], "283")
        self.assertEqual(len([call for call in calls if call[0] == "goto"]), 2)

    def browser_results(self, values):
        calls = []
        results = iter(values)

        class Browser:
            def action(self, **kwargs):
                calls.append(kwargs)
                value = next(results)
                if isinstance(value, Exception):
                    raise value
                return value

        browser_module = types.ModuleType("app.helper.browser")
        browser_module.PlaywrightHelper = Browser
        self.plugin._fetch_snapshot = types.MethodType(
            MODULE.ZxForumMonitor._fetch_snapshot, self.plugin,
        )
        return patch.dict(sys.modules, {"app.helper.browser": browser_module}), calls

    def test_test_recovers_browser_crash_before_submitting_once(self):
        for failure in (None, {"error": "browser"}, RuntimeError("fake-token")):
            with self.subTest(failure=failure):
                self.plugin.messages.clear()
                browser_patch, calls = self.browser_results([
                    failure, {"items": [{**row("2"), "images": ["https://cdncos.aigupiao.com/a.jpg"]}]},
                ])
                with browser_patch, patch.object(self.plugin._stop, "wait", return_value=False) as wait:
                    result = self.plugin._run_test()
                self.assertTrue(result["success"])
                self.assertEqual(len(calls), 2)
                wait.assert_called_once_with(2)
                self.assertEqual(len(self.plugin.messages), 2)
                self.assertTrue(self.plugin.messages[-1]["image"])
                self.assertNotIn("fake-token", repr(self.plugin.data))

    def test_browser_retry_is_bounded_and_does_not_advance_baseline(self):
        self.plugin.check()
        baseline = copy.deepcopy(self.plugin.data)
        browser_patch, calls = self.browser_results([None, None])
        with browser_patch, patch.object(self.plugin._stop, "wait", return_value=False):
            result = self.plugin._run_test()
        self.assertFalse(result["success"])
        self.assertIn("自动重试", result["message"])
        self.assertEqual(len(calls), 2)
        self.assertFalse(self.plugin.messages)
        for key, value in baseline.items():
            self.assertEqual(self.plugin.data[key], value)

    def test_login_and_circle_failures_do_not_retry(self):
        for error in ("login", "circle", "incomplete"):
            with self.subTest(error=error):
                browser_patch, calls = self.browser_results([{"error": error}])
                with browser_patch, patch.object(self.plugin._stop, "wait") as wait:
                    result = self.plugin._run_test()
                self.assertFalse(result["success"])
                self.assertEqual(len(calls), 1)
                wait.assert_not_called()
                self.assertFalse(self.plugin.messages)

    def test_reconfigure_during_retry_cancels_test(self):
        browser_patch, calls = self.browser_results([None])
        def stop_during_wait(_seconds):
            self.plugin.stop_service()
            return True
        with browser_patch, patch.object(self.plugin._stop, "wait", side_effect=stop_during_wait):
            result = self.plugin._run_test()
        self.assertFalse(result["success"])
        self.assertIn("停止", result["message"])
        self.assertEqual(len(calls), 1)
        self.assertFalse(self.plugin.messages)

    def test_image_retry_resumes_and_latest_test_preserves_monitor_state(self):
        self.plugin.check()
        baseline = copy.deepcopy(self.plugin.data)
        self.rows = [{**row("2"), "images": [
            "https://cdncos.aigupiao.com/a.jpg", "https://cdncos.aigupiao.com/b.jpg",
        ]}]
        result = self.plugin._run_test()
        self.assertTrue(result["success"])
        self.assertEqual(result["images"], 2)
        self.assertEqual([m["image"] for m in self.plugin.messages[1:]], self.rows[0]["images"])
        for key, value in baseline.items():
            self.assertEqual(self.plugin.data[key], value)
        self.plugin.messages.clear()
        original = self.plugin.post_message
        def fail_second_image(**kwargs):
            if (kwargs.get("image") or "").endswith("b.jpg"):
                raise RuntimeError("image failed")
            original(**kwargs)
        self.plugin.post_message = fail_second_image
        self.assertEqual(self.plugin.check()["status"], "error")
        state = next(value for key, value in self.plugin.data.items() if key.startswith("state_"))
        self.assertEqual(state["pending"][0]["next_image"], 1)
        self.plugin.post_message = original
        self.plugin.check()
        self.assertEqual(len(self.plugin.messages), 3)
        self.assertEqual(self.plugin.messages[-1]["image"], self.rows[0]["images"][1])

    def test_test_button_queues_and_deduplicates_when_poll_is_running(self):
        self.plugin._run_lock.acquire()
        try:
            result = self.plugin.api_test_latest()
            self.assertTrue(result["success"])
            self.assertEqual(result["status"], "queued")
            self.assertEqual(self.plugin.api_test_latest()["status"], "queued")
            self.assertEqual(self.plugin.check()["status"], "test_pending")
            self.assertFalse(self.plugin.messages)
        finally:
            self.plugin._run_lock.release()
        self.plugin._test_worker.join(timeout=3)
        self.assertFalse(self.plugin._test_worker.is_alive())
        self.assertEqual(len(self.plugin.messages), 1)
        self.assertEqual(self.plugin.api_test_status()["status"], "success")
        self.assertFalse(self.plugin._test_lock.locked())
        page = self.plugin.get_page()[0]["content"]
        button = next(item for item in page if item["component"] == "VBtn")
        self.assertEqual(button["events"]["click"]["api"], "plugin/ZxForumMonitor/test_latest")

    def test_queued_test_is_cancelled_on_reconfiguration(self):
        self.plugin._run_lock.acquire()
        try:
            self.plugin.api_test_latest()
            self.plugin.init_plugin(self.config)
            self.plugin._test_worker.join(timeout=3)
            self.assertFalse(self.plugin._test_worker.is_alive())
            self.assertEqual(self.plugin.api_test_status()["status"], "error")
            self.assertFalse(self.plugin.messages)
        finally:
            self.plugin._run_lock.release()

    def test_bot_token_in_chat_id_is_migrated_without_sending(self):
        token = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ_fake_token"
        self.plugin.init_plugin({**self.config, "telegram_userid": token})
        self.assertEqual(self.plugin._config["telegram_bot_token"], token)
        self.assertEqual(self.plugin._config["telegram_userid"], "")
        self.assertEqual(self.plugin.config["telegram_bot_token"], token)
        result = self.plugin._run_test()
        self.assertFalse(result["success"])
        self.assertIn("Chat ID", result["message"])
        self.assertNotIn(token, repr(self.plugin.data))
        self.assertFalse(self.plugin.messages)

    def test_independent_bot_reports_receipts_and_bypasses_mp_notifications(self):
        self.plugin.init_plugin({
            **self.config, "telegram_bot_token": "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ_fake_token",
        })
        self.rows = [{**row("2"), "images": ["https://cdncos.aigupiao.com/a.jpg"]}]
        client = Mock()
        client.send.side_effect = [
            {"confirmed": True, "message_id": 41},
            {"confirmed": True, "message_id": 42},
        ]
        with patch.object(self.plugin, "_direct_client", return_value=client):
            result = self.plugin._run_test()
        self.assertTrue(result["confirmed"])
        self.assertEqual(result["message_ids"], [41, 42])
        self.assertIn("Telegram 已确认", result["message"])
        self.assertFalse(self.plugin.messages)
        self.assertEqual(client.send.call_count, 2)
        self.assertEqual(client.send.call_args.kwargs["image"], b"image")

    def test_image_download_failure_keeps_image_queued(self):
        self.plugin.check()
        self.rows = [{**row("2"), "images": ["https://img1-cdn-picsh.stock-ring.com/a.png"]}]
        image_module = types.ModuleType("app.helper.image")
        image_module.ImageHelper = lambda: types.SimpleNamespace(fetch_image=lambda _url: None)
        with patch.dict(sys.modules, {"app.helper.image": image_module}):
            result = self.plugin.check()
            self.assertEqual(result["status"], "error")
            self.assertIn("原图读取失败", result["message"])
        self.assertEqual(len(self.plugin.messages), 1)
        self.assertNotIn("next_image", self.state()["pending"][0])
        self.assertEqual(self.plugin.check()["submitted"], 1)
        self.assertEqual(len(self.plugin.messages), 2)
        self.assertTrue(self.plugin.messages[-1]["image"])

    def test_pdf_download_validates_bytes_and_keeps_credentials_off_cdn(self):
        response = Mock(status_code=200)
        response.iter_content.return_value = iter([b"%PDF-1.7\n", b"example"])
        session = Mock()
        session.get.return_value = response
        session.__enter__ = Mock(return_value=session)
        session.__exit__ = Mock(return_value=False)
        requests_module = types.ModuleType("requests")
        requests_module.Session = lambda: session
        with patch.dict(sys.modules, {"requests": requests_module}):
            content = self.plugin._fetch_document(
                "https://img1-cdn-picsh.stock-ring.com/report.pdf", self.plugin._config,
            )
        self.assertEqual(content, b"%PDF-1.7\nexample")
        self.assertEqual(session.get.call_args.kwargs["headers"], {})
        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])
        self.assertTrue(session.get.call_args.kwargs["stream"])
        response.close.assert_called_once()
        response.iter_content.return_value = iter([b"<html>login</html>"])
        with patch.dict(sys.modules, {"requests": requests_module}):
            with self.assertRaisesRegex(CORE.MonitorError, "PDF"):
                self.plugin._fetch_document(
                    "https://img1-cdn-picsh.stock-ring.com/report.pdf", self.plugin._config,
                )

    def test_missing_pdfs_resume_and_remain_deduplicated_after_history_cleanup(self):
        self.plugin.init_plugin({
            **self.config, "telegram_bot_token": DirectTelegramTest.token,
        })
        self.plugin.check()
        documents = [
            {"url": "https://cdncos.aigupiao.com/a.pdf", "name": "a.pdf"},
            {"url": "https://cdncos.aigupiao.com/b.pdf", "name": "b.pdf"},
        ]
        self.rows = [{**row("1"), "documents": documents}]
        client = Mock()
        client.send.side_effect = [
            {"confirmed": True, "message_id": 101},
            CORE.MonitorError("network unavailable"),
        ]
        with patch.object(self.plugin, "_direct_client", return_value=client):
            with patch.object(self.plugin, "_fetch_document", return_value=b"%PDF-example"):
                result = self.plugin.check()
        self.assertEqual(result["status"], "error")
        state = self.state()
        self.assertEqual(state["pending"][0]["next_document"], 1)
        self.assertEqual(state["document_sent"][state["pending"][0]["key"]], [
            CORE.document_key(documents[0]),
        ])
        self.assertTrue(all(call.kwargs.get("document") for call in client.send.call_args_list))
        client.reset_mock()
        client.send.side_effect = [{"confirmed": True, "message_id": 102}]
        with patch.object(self.plugin, "_direct_client", return_value=client):
            with patch.object(self.plugin, "_fetch_document", return_value=b"%PDF-example"):
                self.assertEqual(self.plugin.check()["submitted"], 1)
                client.send.assert_called_once()
                self.assertEqual(client.send.call_args.kwargs["document"][0], "b.pdf")
                state_key = next(key for key in self.plugin.data if key.startswith("state_"))
                self.plugin.data[state_key]["history"].clear()
                self.assertEqual(self.plugin.check()["submitted"], 0)
                client.send.assert_called_once()

    def test_worker_stops_between_notification_segments(self):
        self.plugin.check()
        self.rows = [row("2", "x" * 9000)]
        original = self.plugin.post_message

        def send_and_stop(**kwargs):
            original(**kwargs)
            self.plugin.stop_service()

        self.plugin.post_message = send_and_stop
        self.plugin.check()
        self.assertEqual(len(self.plugin.messages), 1)
        self.assertEqual(self.state()["pending"][0]["next_part"], 1)

    def test_holdings_delivery_keeps_failed_report_and_records_receipt(self):
        state = CORE.new_state()
        state["holdings_pending"] = [{
            "title": "持仓更新", "text": "000636 2500股", "link": CORE.DEFAULT_URL,
        }]
        config = {**self.plugin._config, "telegram_bot_token": DirectTelegramTest.token}
        client = Mock()
        client.send.side_effect = CORE.MonitorError("temporary failure")
        with patch.object(self.plugin, "_direct_client", return_value=client):
            self.assertEqual(self.plugin._flush_holding_pending(
                "holdings", state, config, self.plugin._stop,
            ), 0)
        self.assertEqual(len(self.plugin.get_data("state_holdings")["holdings_pending"]), 1)
        client.send.side_effect = None
        client.send.return_value = {"message_id": 1200, "confirmed": True}
        with patch.object(self.plugin, "_direct_client", return_value=client):
            self.assertEqual(self.plugin._flush_holding_pending(
                "holdings", state, config, self.plugin._stop,
            ), 1)
        saved = self.plugin.get_data("state_holdings")
        self.assertFalse(saved["holdings_pending"])
        self.assertEqual(saved["holdings_message_ids"], [1200])

    def test_holdings_runs_on_existing_posts_only_in_target_circle(self):
        self.plugin.init_plugin({
            **self.config, "holdings_enabled": True,
            "circle_names": "实战教学,V专栏",
        })
        self.plugin._fetch_snapshot = lambda _config, _circle=None: {"items": self.rows}
        processor = Mock()
        with patch.object(self.plugin, "_process_holdings", processor):
            self.assertEqual(self.plugin.check()["status"], "ok")
            self.assertEqual(self.plugin.check()["status"], "ok")
        self.assertEqual(processor.call_count, 2)
        self.assertTrue(all(
            call.args[2][0]["circle"] == "实战教学" for call in processor.call_args_list
        ))

    def test_reconfigure_during_holdings_does_not_write_or_send_stale_results(self):
        self.plugin.init_plugin({**self.config, "holdings_enabled": True})
        self.rows = [{**row("1"), "images": ["https://cdncos.aigupiao.com/a.png"]}]
        original_stop = self.plugin._stop

        def reconfigure(state, *_args):
            self.plugin.init_plugin({**self.config, "holdings_enabled": True})
            self.assertTrue(original_stop.is_set())
            state["holdings_signature"] = "stale"
            _args[-1]()
            return 1

        with patch.object(MODULE, "replay_images", side_effect=reconfigure):
            self.assertEqual(self.plugin.check()["status"], "stopped")
        self.assertFalse(self.plugin.messages)
        self.assertFalse(any(
            value.get("holdings_signature") == "stale" for value in self.plugin.data.values()
            if isinstance(value, dict)
        ))


class ContractTest(unittest.TestCase):
    def test_metadata_matches_market_and_script_is_bundled(self):
        metadata = json.loads((ROOT / "package.v2.json").read_text(encoding="utf-8"))["ZxForumMonitor"]
        tree = ast.parse((PLUGIN / "__init__.py").read_text(encoding="utf-8"))
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef))
        values = {}
        for item in cls.body:
            if isinstance(item, ast.Assign) and isinstance(item.targets[0], ast.Name):
                try:
                    values[item.targets[0].id] = ast.literal_eval(item.value)
                except (TypeError, ValueError):
                    pass
        for runtime, market in (
            ("plugin_name", "name"), ("plugin_desc", "description"),
            ("plugin_version", "version"), ("plugin_icon", "icon"),
        ):
            self.assertEqual(values[runtime], metadata[market])
        self.assertIn(f"v{values['plugin_version']}", metadata["history"])
        self.assertTrue((PLUGIN / "extract.js").is_file())


class DirectTelegramTest(unittest.TestCase):
    token = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ_fake_token"

    def request_patch(self, payload=None, error=None):
        response = Mock(status_code=200)
        response.json.return_value = payload
        session = Mock()
        session.post.return_value = response
        if error:
            session.post.side_effect = error
        context = Mock()
        context.__enter__ = Mock(return_value=session)
        context.__exit__ = Mock(return_value=False)
        requests_module = types.ModuleType("requests")
        requests_module.Session = lambda: context
        return patch.dict(sys.modules, {"requests": requests_module}), session

    def test_direct_send_confirms_recipient_and_preserves_plain_text(self):
        client = TELEGRAM.DirectTelegram(self.token, "12345", proxies={"https": "http://proxy"})
        request_patch, session = self.request_patch({
            "ok": True, "result": {"message_id": 81, "chat": {"id": 12345}},
        })
        with request_patch:
            receipt = client.send("【测试】", "a_b [stock] 中文", CORE.DEFAULT_URL)
        self.assertEqual(receipt["message_id"], 81)
        call = session.post.call_args
        self.assertTrue(call.args[0].endswith("/sendMessage"))
        self.assertEqual(call.kwargs["data"]["chat_id"], "12345")
        self.assertIn("a_b [stock] 中文", call.kwargs["data"]["text"])
        self.assertNotIn("parse_mode", call.kwargs["data"])
        self.assertFalse(call.kwargs["allow_redirects"])
        self.assertEqual(call.kwargs["proxies"], {"https": "http://proxy"})

    def test_photo_is_uploaded_as_bytes(self):
        client = TELEGRAM.DirectTelegram(self.token, "12345")
        request_patch, session = self.request_patch({
            "ok": True, "result": {"message_id": 82, "chat": {"id": 12345}},
        })
        with request_patch:
            client.send("标题", "图片 1/1", CORE.DEFAULT_URL, image=b"image-bytes")
        self.assertTrue(session.post.call_args.args[0].endswith("/sendPhoto"))
        self.assertEqual(session.post.call_args.kwargs["files"]["photo"][1], b"image-bytes")

    def test_pdf_is_uploaded_as_document(self):
        client = TELEGRAM.DirectTelegram(self.token, "12345")
        request_patch, session = self.request_patch({
            "ok": True, "result": {"message_id": 83, "chat": {"id": 12345}},
        })
        with request_patch:
            client.send("标题", "PDF 1/1", CORE.DEFAULT_URL,
                        document=("lesson.pdf", b"%PDF-fake"))
        self.assertTrue(session.post.call_args.args[0].endswith("/sendDocument"))
        self.assertEqual(session.post.call_args.kwargs["files"]["document"][0], "lesson.pdf")
        self.assertEqual(session.post.call_args.kwargs["files"]["document"][1], b"%PDF-fake")

    def test_rejections_missing_receipt_and_wrong_chat_are_errors(self):
        client = TELEGRAM.DirectTelegram(self.token, "12345")
        for payload in (
            {"ok": False, "error_code": 403, "description": self.token},
            {"ok": False, "error_code": 400}, {"ok": False, "error_code": 401},
            {"ok": False, "error_code": 429}, {"ok": True, "result": {}},
            {"ok": True, "result": {"message_id": 9, "chat": {"id": 999}}},
            None,
        ):
            with self.subTest(payload=payload):
                request_patch, session = self.request_patch(payload)
                with request_patch, self.assertRaises(CORE.MonitorError) as raised:
                    client.send("test", "text", CORE.DEFAULT_URL)
                self.assertNotIn(self.token, str(raised.exception))
                self.assertEqual(session.post.call_count, 1)

    def test_network_failure_never_exposes_token_or_retries_send(self):
        client = TELEGRAM.DirectTelegram(self.token, "12345")
        request_patch, session = self.request_patch(error=RuntimeError("https://api.telegram.org/bot" + self.token))
        with request_patch, self.assertRaises(CORE.MonitorError) as raised:
            client.send("test", "text", CORE.DEFAULT_URL)
        self.assertNotIn(self.token, str(raised.exception))
        self.assertEqual(session.post.call_count, 1)

    def test_chat_not_found_has_actionable_start_message(self):
        client = TELEGRAM.DirectTelegram(self.token, "12345")
        request_patch, session = self.request_patch({
            "ok": False, "error_code": 400, "description": "Bad Request: chat not found",
        })
        with request_patch, self.assertRaises(CORE.MonitorError) as raised:
            client.send("test", "text", CORE.DEFAULT_URL)
        self.assertIn("/start", str(raised.exception))
        self.assertIn("chat not found", str(raised.exception))

    def test_missing_recipient_is_not_confused_with_bot_token(self):
        for value in ("", self.token, "some-user"):
            with self.subTest(value=value), self.assertRaises(CORE.MonitorError):
                TELEGRAM.DirectTelegram(self.token, value)


if __name__ == "__main__":
    unittest.main()
