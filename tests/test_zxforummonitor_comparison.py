"""Protocol, source isolation, delivery progress and measurement regressions."""
import copy
import json
import sys
import threading
import time
import types
import unittest
from unittest.mock import Mock, patch

from test_zxforummonitor import MODULE, CORE


LIVE = types.SimpleNamespace(**MODULE.ForumClient.snapshot.__globals__)
COMPARE = types.SimpleNamespace(**MODULE.Comparison.run.__globals__)


def payload(identity="101", circle="283", image=False, pdf=False):
    return {"status": "success", "data": {
        "forum_info": {"id": int(circle), "name": "实战教学"},
        "list": [{
            "id": int(identity), "forum_id": int(circle), "can_read": 1,
            "title": "", "content": "<p>Message<br>body</p><script>hidden()</script>",
            "nick_name": "Author", "create_at_time_stamp": "2026-11-10 12:00:01",
            "is_top": 0,
            "image": ["https://img1-cdn-picsh.stock-ring.com/picture.png"] if image else [],
            "file": [{
                "name": "test.pdf", "type": "pdf",
                "link": "https://img1-cdn-picsh.stock-ring.com/test.pdf",
            }] if pdf else [],
        }], "next_start_position": 0,
    }}


class ProtocolTests(unittest.TestCase):
    def test_api_rows_preserve_page_identity_images_pdf_and_absolute_time(self):
        item = LIVE.api_items(payload(image=True, pdf=True), "283", "实战教学", CORE.DEFAULT_URL)[0]
        self.assertEqual(item["id"], "zxpost:283:101")
        self.assertEqual(item["time"], "2026-11-10 12:00:01")
        self.assertEqual(item["text"], "Message\nbody")
        self.assertEqual(len(item["images"]), 1)
        self.assertEqual(len(item["documents"]), 1)
        self.assertEqual(item["author"], "Author")
        self.assertEqual(item["circle"], "实战教学")

    def test_reject_wrong_circle_unreadable_malformed_and_unsafe_media(self):
        examples = [
            {"status": "fail"},
            payload(circle="171"), payload(), payload(), payload(), payload(image=True),
        ]
        examples[2]["data"]["list"][0]["can_read"] = 0
        examples[3]["data"]["list"][0]["forum_id"] = 171
        examples[4]["data"]["list"][0]["image"] = "not-a-list"
        examples[5]["data"]["list"][0]["image"] = ["https://invalid.test/secret.jpg"]
        for example in examples:
            with self.subTest(example=example), self.assertRaises(CORE.MonitorError):
                LIVE.api_items(example, "283", "实战教学", CORE.DEFAULT_URL)

    def test_events_only_accept_target_posts_and_ignore_heartbeat_or_private_chat(self):
        circles = {"实战教学": "283"}
        event = {"kind": "forum_article_publish", "data": {"forum_id": 283, "msg_id": 101}}
        parsed = LIVE.parse_event(json.dumps(event).encode(), circles)
        self.assertEqual(parsed["post_id"], "101")
        for frame in ("pong", b"success", "garbage", "[]", json.dumps({"kind": "ping"}),
                      json.dumps({**event, "data": {"forum_id": 171, "msg_id": 101}}),
                      json.dumps({**event, "kind": "send_private_letter"}),
                      json.dumps({**event, "data": {"forum_id": 283}})):
            self.assertIsNone(LIVE.parse_event(frame, circles))

    def test_credentials_and_server_errors_are_not_exposed(self):
        client = LIVE.ForumClient({"url": CORE.DEFAULT_URL, "cookie": "session=fake-secret"})
        client.session = Mock()
        client.session.get.side_effect = RuntimeError("fake-secret token=private")
        with self.assertRaises(CORE.MonitorError) as caught:
            client.refresh()
        self.assertNotIn("fake-secret", str(caught.exception))
        self.assertNotIn("private", str(caught.exception))

    def test_login_refresh_uses_cookie_only_on_pc_host(self):
        client = LIVE.ForumClient({"url": CORE.DEFAULT_URL, "cookie": "session=fake"})
        client.session = Mock()
        client.session.get.return_value.json.return_value = {
            "status": "success", "data": {"access_token": "fake", "token_type": "Bearer"},
        }
        client.refresh()
        client.session.post.return_value.json.return_value = payload()
        items = client.snapshot("283", "实战教学")
        self.assertEqual(len(items), 1)
        self.assertNotIn("headers", client.session.post.call_args.kwargs)
        self.assertEqual(client.session.post.call_args.kwargs["data"]["Authorization"], "Bearer fake")
        self.assertFalse(client.session.post.call_args.kwargs["allow_redirects"])

    def test_pagination_reads_until_known_non_pinned_post(self):
        client = LIVE.ForumClient({"url": CORE.DEFAULT_URL, "cookie": "session=fake"})
        client.authorization, client.refreshed_at = "Bearer fake", time.monotonic()
        first = payload("103")
        first["data"]["next_start_position"] = 2
        second = payload("102")
        second["data"]["next_start_position"] = 3
        third = payload("101")
        known = {LIVE.api_items(third, "283", "实战教学", CORE.DEFAULT_URL)[0]["key"]}
        client._page = Mock(side_effect=[first, second, third])
        items = client.snapshot("283", "实战教学", known=known)
        self.assertEqual([row["id"] for row in items], ["zxpost:283:101", "zxpost:283:102", "zxpost:283:103"])
        self.assertEqual(client._page.call_count, 3)

    def test_real_time_event_requires_its_specific_post(self):
        client = LIVE.ForumClient({"url": CORE.DEFAULT_URL, "cookie": "session=fake"})
        client.authorization, client.refreshed_at = "Bearer fake", time.monotonic()
        client._page = Mock(return_value=payload("102"))
        with self.assertRaises(CORE.MonitorError):
            client.snapshot("283", "实战教学", required_id="101")


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.plugin = MODULE.ZxForumMonitor()
        self.plugin.init_plugin({
            "cookie": "session=fake", "comparison_run_id": "trial",
            "notify_errors": False, "delivery_mode": "comparison",
        })
        self.controller = COMPARE.Comparison(
            self.plugin, self.plugin._config, self.plugin._stop, self.plugin._comparison_lock,
        )
        state = COMPARE.new_trial("trial", ["实战教学"], 10)
        state.update(phase="running", circles={"实战教学": "283"})
        state["sources"] = {"实战教学": {
            method: {**CORE.new_state(), "initialized": True}
            for method in LIVE.METHODS
        }}
        self.plugin.save_data(COMPARE.DATA_KEY, state)

    def items(self, identity="101", **kwargs):
        return LIVE.api_items(payload(identity, **kwargs), "283", "实战教学", CORE.DEFAULT_URL)

    def test_each_source_independently_stages_same_post_without_hiding_loser(self):
        now = time.time()
        self.controller.observe("fast", "实战教学", self.items(), now + 0.1)
        self.controller.observe("realtime", "实战教学", self.items(), now)
        self.controller.observe("fast", "实战教学", self.items(), now + 2)
        state = self.controller.read()
        for method in LIVE.METHODS:
            self.assertEqual(len(state["sources"]["实战教学"][method]["pending"]), 1)
        self.assertEqual(len(state["records"]), 1)
        record = next(iter(state["records"].values()))
        self.assertEqual(record["observed"], {"fast": now + 0.1, "realtime": now})

    def test_added_circle_baselines_without_resetting_existing_trial(self):
        self.controller.observe("fast", "实战教学", self.items(image=True), time.time())
        before = self.controller.read()
        self.plugin._config["circle_names"] = "实战教学,V专栏"
        client = Mock()
        client.discover_circles.return_value = {"实战教学": "283", "V专栏": "171"}
        added = {**self.items(pdf=True)[0], "circle": "V专栏"}
        client.snapshot.return_value = [added]
        self.controller.sync_circles(client)
        after = self.controller.read()
        self.assertEqual(after["sources"]["实战教学"], before["sources"]["实战教学"])
        for key in ("run_id", "started_at", "ends_at", "records", "stats"):
            self.assertEqual(after[key], before[key])
        self.assertEqual(after["names"], ["实战教学", "V专栏"])
        for source in after["sources"]["V专栏"].values():
            self.assertTrue(source["initialized"])
            self.assertEqual(source["seen"], [added["key"]])
            self.assertFalse(source["pending"])
            self.assertEqual(source["document_sent"][added["key"]], added["document_ids"])
        client.snapshot.assert_called_once_with("171", "V专栏")
        self.controller.sync_circles(client)
        self.assertEqual(client.snapshot.call_count, 1)

    def test_failed_added_circle_keeps_old_state_unchanged(self):
        before = self.controller.read()
        self.plugin._config["circle_names"] = "实战教学,V专栏"
        client = Mock()
        client.discover_circles.return_value = {"实战教学": "283", "V专栏": "171"}
        client.snapshot.side_effect = CORE.MonitorError("temporary")
        with self.assertRaises(CORE.MonitorError):
            self.controller.sync_circles(client)
        self.assertEqual(self.controller.read(), before)

    def test_event_does_not_create_fake_detection_until_correct_api_content_arrives(self):
        frame = json.dumps({"kind": "forum_article_publish", "data": {"forum_id": 283, "msg_id": 101}})
        self.controller.enqueue_event(frame, time.time())
        self.controller.enqueue_event(frame, time.time())
        state = self.controller.read()
        self.assertEqual(len(state["events"]), 1)
        self.assertFalse(state["records"])
        self.assertFalse(state["sources"]["实战教学"]["realtime"]["pending"])

    def test_baseline_is_shared_and_older_pdf_is_not_resent(self):
        items = self.items(pdf=True)
        def baseline(state):
            for source in state["sources"]["实战教学"].values():
                source["initialized"] = False
                CORE.stage_snapshot(source, items, False)
                source["document_sent"] = {
                    item["key"]: [CORE.document_key(file) for file in item["documents"]] for item in items
                }
        self.controller.update(baseline)
        for method in LIVE.METHODS:
            self.controller.observe(method, "实战教学", items, time.time())
        self.assertFalse(self.controller.read()["records"])
        for source in self.controller.read()["sources"]["实战教学"].values():
            self.assertFalse(source["pending"])

    def test_sender_keeps_receipts_progress_and_does_not_block_acquisition(self):
        self.controller.observe("fast", "实战教学", self.items(image=True, pdf=True), time.time())
        self.plugin._post_telegram = Mock(side_effect=[
            {"message_id": 1}, CORE.MonitorError("temporary"),
        ])
        self.plugin._direct_client = Mock(return_value=object())
        stop = self.plugin._stop
        original_wait = stop.wait
        stop.wait = lambda seconds: stop.set() or True
        self.controller.send_loop("fast")
        item = self.controller.read()["sources"]["实战教学"]["fast"]["pending"][0]
        self.assertEqual(item["next_part"], 1)
        self.assertEqual(item["receipts"], [{"message_id": 1}])
        self.assertEqual(item.get("next_image", 0), 0)
        self.assertEqual(self.controller.read()["stats"]["fast"]["delivery_failures"], 1)
        stop.clear()
        stop.wait = original_wait
        self.controller.observe("realtime", "实战教学", self.items(), time.time())
        self.assertEqual(len(self.controller.read()["sources"]["实战教学"]["realtime"]["pending"]), 1)

    def test_deliver_labels_text_images_pdf_and_discovery_time(self):
        item = self.items(image=True, pdf=True)[0]
        item.update(delivery_method="realtime", detected_at="2026-11-10T12:00:00+08:00")
        self.plugin._post_telegram = Mock(return_value={"message_id": 123})
        self.plugin._fetch_document = Mock(return_value=b"%PDF-example")
        self.plugin._deliver(item, self.plugin._config, self.plugin._stop, lambda: None)
        self.assertEqual(self.plugin._post_telegram.call_count, 3)
        for call in self.plugin._post_telegram.call_args_list:
            self.assertIn("【实时监听】【实战教学】", call.args[1])
        self.assertIn("发现时间", self.plugin._post_telegram.call_args_list[0].args[2])

    def test_failed_post_keeps_progress_and_allows_later_posts_in_same_circle(self):
        self.controller.observe("realtime", "实战教学", self.items("101") + self.items("102"), time.time())
        calls = []
        def deliver(item, config, stop, persist):
            calls.append(item["id"])
            if item["id"].endswith(":101"):
                item.update(receipts=[{"message_id": 1}], next_part=1)
                persist()
                raise CORE.MonitorError("企业微信上传附件失败（HTTP 404）")
            return True
        self.plugin._deliver_channel = Mock(side_effect=deliver)
        waits = []
        def wait(seconds):
            waits.append(seconds)
            if len(waits) == 2:
                self.plugin._stop.set()
            return self.plugin._stop.is_set()
        self.plugin._stop.wait = wait
        self.controller.send_loop("realtime")
        self.assertEqual(calls, ["zxpost:283:101", "zxpost:283:102"])
        pending = self.controller.read()["sources"]["实战教学"]["realtime"]["pending"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["channel_progress"]["telegram"]["next_part"], 1)
        self.assertGreater(pending[0]["channel_progress"]["telegram"]["retry_at"], time.time())
        self.assertEqual(pending[0]["channel_progress"]["telegram"]["delivery_attempts"], 1)
        details = self.plugin.api_comparison_status()["pending_details"][0]
        self.assertEqual(details["channels"]["telegram"]["receipts"], 1)
        self.assertIn("HTTP 404", details["delivery_error"])
        self.assertNotIn("message_id", str(details))

    def test_retry_deadline_survives_restart_and_success_clears_delivery_error(self):
        self.controller.observe("realtime", "实战教学", self.items(), time.time())
        def fail_state(state):
            state["sources"]["实战教学"]["realtime"]["pending"][0]["channel_progress"] = {
                "telegram": {"retry_at": time.time() + 60},
            }
            state["stats"]["realtime"].update(last_error="temporary", last_delivery_error="temporary")
        self.controller.update(fail_state)
        self.controller._cached = None
        self.plugin._deliver_channel = Mock(return_value=True)
        self.plugin._stop.wait = lambda seconds: self.plugin._stop.set() or True
        self.controller.send_loop("realtime")
        self.plugin._deliver_channel.assert_not_called()
        self.plugin._stop.clear()
        self.controller.update(lambda state: state["sources"]["实战教学"]["realtime"]["pending"][0]["channel_progress"]["telegram"].update(retry_at=0))
        self.controller.send_loop("realtime")
        self.plugin._deliver_channel.assert_called_once()
        self.assertEqual(self.controller.read()["stats"]["realtime"]["last_delivery_error"], "")
        self.assertEqual(self.controller.read()["stats"]["realtime"]["last_error"], "")

    def test_blocked_wecom_does_not_delay_telegram_posts_or_later_attachments(self):
        self.plugin._config["wecom_enabled"] = True
        self.plugin._config["telegram_bot_token"] = "fake-configured-token"
        self.controller.observe("realtime", "实战教学", self.items("101") + self.items("102"), time.time())
        entered, release, tg_posts, tg_image, completed = [threading.Event() for _ in range(5)]
        calls = []
        def send(config, title, text, link, image=None, document=None):
            channel = config["_delivery_channel"]
            calls.append((channel, bool(image)))
            if channel == "wecom" and not entered.is_set():
                entered.set()
                release.wait(5)
            if channel == "telegram":
                if image:
                    tg_image.set()
                elif len([call for call in calls if call == ("telegram", False)]) == 2:
                    tg_posts.set()
            return {"message_id": str(len(calls)), "confirmed": True}
        self.plugin._post_telegram = Mock(side_effect=send)
        mirrored = []
        def mirror(item, *args):
            mirrored.append(item["id"])
            if len(mirrored) == 2:
                completed.set()
        self.plugin._mirror_comparison_item = mirror
        workers = [
            threading.Thread(target=self.controller.send_loop, args=("realtime", channel))
            for channel in ("wecom", "telegram")
        ]
        try:
            workers[0].start()
            self.assertTrue(entered.wait(2))
            workers[1].start()
            self.assertTrue(tg_posts.wait(2), "Telegram is waiting for the blocked WeCom request")
            self.controller.observe("realtime", "实战教学", self.items("101", image=True), time.time())
            self.assertTrue(tg_image.wait(2), "A blocked WeCom post is delaying Telegram attachment delivery")
            state = self.controller.read()
            self.assertEqual(len(state["sources"]["实战教学"]["realtime"]["pending"]), 2)
            release.set()
            self.assertTrue(completed.wait(3))
        finally:
            release.set()
            self.plugin._stop.set()
            for worker in workers:
                if worker.ident is not None:
                    worker.join(3)
        self.assertTrue(all(not worker.is_alive() for worker in workers))
        state = self.controller.read()
        self.assertFalse(state["sources"]["实战教学"]["realtime"]["pending"])
        self.assertEqual(sorted(mirrored), ["zxpost:283:101", "zxpost:283:102"])
        self.assertEqual(calls.count(("telegram", False)), 2)
        self.assertEqual(calls.count(("wecom", False)), 3)  # Two posts plus one image caption.
        self.assertEqual(calls.count(("telegram", True)), 1)
        self.assertEqual(calls.count(("wecom", True)), 1)
        self.assertEqual(len(state["records"][self.items()[0]["key"]]["confirmed"]["realtime"]["receipts"]), 5)

    def test_old_pdf_retry_finishes_without_resending_telegram_or_sending_wecom_pdf(self):
        self.plugin._config["wecom_enabled"] = True
        self.controller.observe("realtime", "实战教学", self.items(pdf=True), time.time())
        def legacy(state):
            item = state["sources"]["实战教学"]["realtime"]["pending"][0]
            item.update(
                retry_at=time.time() + 120, delivery_error="HTTP 413",
                channel_progress={
                    "telegram": {"next_part": 1, "next_document": 1, "receipts": [{"message_id": 100}]},
                    "wecom": {"next_part": 1, "next_document_caption": 1, "receipts": [{"message_id": 200}]},
                },
            )
        self.controller.update(legacy)
        self.controller.spawn = Mock()
        self.controller.start()
        self.plugin._post_telegram = Mock()
        self.plugin._fetch_document = Mock()
        self.plugin._stop.wait = lambda seconds: self.plugin._stop.set() or True
        self.controller.send_loop("realtime", "telegram")
        self.plugin._stop.clear()
        self.controller.send_loop("realtime", "wecom")
        self.plugin._post_telegram.assert_not_called()
        self.plugin._fetch_document.assert_not_called()
        state = self.controller.read()
        self.assertFalse(state["sources"]["实战教学"]["realtime"]["pending"])
        history = state["sources"]["实战教学"]["realtime"]["history"][-1]
        self.assertEqual(history["message_ids"], [100, 200])
        self.assertEqual(history["skipped_documents"]["wecom"], self.items(pdf=True)[0]["document_ids"])

    def test_channel_retry_deadline_cannot_delay_other_channel(self):
        self.plugin._config["wecom_enabled"] = True
        self.controller.observe("realtime", "实战教学", self.items(), time.time())
        def deferred(state):
            item = state["sources"]["实战教学"]["realtime"]["pending"][0]
            item["channel_progress"] = {"wecom": {"retry_at": time.time() + 3600, "delivery_error": "offline"}}
        self.controller.update(deferred)
        self.plugin._post_telegram = Mock(return_value={"message_id": 1})
        self.plugin._stop.wait = lambda seconds: self.plugin._stop.set() or True
        self.controller.send_loop("realtime", "telegram")
        self.assertEqual(self.plugin._post_telegram.call_count, 1)
        self.assertEqual(self.plugin._post_telegram.call_args.args[0]["_delivery_channel"], "telegram")
        progress = self.controller.read()["sources"]["实战教学"]["realtime"]["pending"][0]["channel_progress"]
        self.assertTrue(progress["telegram"]["done"])
        self.assertGreater(progress["wecom"]["retry_at"], time.time())

    def test_expired_trial_cannot_observe_new_messages(self):
        self.controller.update(lambda state: state.update(ends_at=time.time() - 1))
        self.assertFalse(self.controller.collecting())
        self.controller.observe("fast", "实战教学", self.items(), time.time())
        self.assertFalse(self.controller.read()["records"])

    def test_realtime_mode_ignores_trial_deadline_and_accepts_real_events(self):
        self.plugin._config["delivery_mode"] = "realtime"
        self.controller.update(lambda state: state.update(ends_at=time.time() - 1))
        self.assertTrue(self.controller.collecting())
        self.controller.enqueue_event(json.dumps({
            "kind": "forum_article_publish", "data": {"forum_id": 283, "msg_id": 101},
        }), time.time())
        self.controller.observe("realtime", "实战教学", self.items(image=True, pdf=True), time.time())
        state = self.controller.read()
        self.assertEqual(len(state["events"]), 1)
        self.assertEqual(len(state["sources"]["实战教学"]["realtime"]["pending"]), 1)

    def test_standby_checks_never_queue_posts_or_attachments_or_hide_real_events(self):
        self.plugin._config["delivery_mode"] = "realtime"
        self.controller.observe("fast", "实战教学", self.items(), time.time())
        self.controller.observe("fast", "实战教学", self.items(image=True, pdf=True), time.time())
        state = self.controller.read()
        self.assertFalse(state["sources"]["实战教学"]["fast"]["pending"])
        self.assertEqual(state["stats"]["fast"]["successes"], 2)
        self.assertFalse(state["sources"]["实战教学"]["realtime"]["seen"])
        self.controller.observe("realtime", "实战教学", self.items(image=True, pdf=True), time.time())
        item = self.controller.read()["sources"]["实战教学"]["realtime"]["pending"][0]
        self.assertEqual(item["delivery_method"], "realtime")
        self.assertEqual(len(item["images"]), 1)
        self.assertEqual(len(item["documents"]), 1)
        self.assertFalse(item.get("attachment_only"))

    def test_mode_switch_preserves_receipts_and_pauses_old_fast_queue(self):
        self.controller.observe("fast", "实战教学", self.items(image=True), time.time())
        self.controller.observe("realtime", "实战教学", self.items(), time.time())
        self.controller.update(lambda state: state["sources"]["实战教学"]["fast"]["pending"][0].update(
            receipts=[{"message_id": 99}], next_part=1,
        ))
        before = self.controller.read()
        self.plugin._config["delivery_mode"] = "realtime"
        self.controller.spawn = Mock()
        self.controller.start()
        after = self.controller.read()
        for field in ("run_id", "started_at", "ends_at", "records", "stats"):
            self.assertEqual(before[field], after[field])
        before_rt = before["sources"]["实战教学"]["realtime"]
        after_rt = after["sources"]["实战教学"]["realtime"]
        self.assertEqual(before_rt["seen"], after_rt["seen"])
        self.assertEqual([item["key"] for item in before_rt["pending"]], [item["key"] for item in after_rt["pending"]])
        fast = after["sources"]["实战教学"]["fast"]
        self.assertFalse(fast["pending"])
        self.assertEqual(fast["paused_pending"], before["sources"]["实战教学"]["fast"]["pending"])
        self.assertFalse(any(self.controller.image_reservations("实战教学").values()))
        self.controller.start()
        self.assertEqual(len(self.controller.read()["sources"]["实战教学"]["fast"]["paused_pending"]), 1)

    def test_standby_sender_refuses_even_existing_pending_notifications(self):
        self.controller.observe("fast", "实战教学", self.items(), time.time())
        self.plugin._config["delivery_mode"] = "realtime"
        self.plugin._deliver_channel = Mock()
        self.controller.send_loop("fast")
        self.plugin._deliver_channel.assert_not_called()

    def test_continuous_manager_spawns_only_realtime_sender_and_no_report(self):
        self.plugin._config["delivery_mode"] = "realtime"
        self.controller.update(lambda state: state.update(ends_at=time.time() - 1))
        self.controller.spawn = Mock()
        self.plugin._post_telegram = Mock()
        client = Mock()
        client.snapshot.return_value = self.items()
        self.plugin._stop.wait = lambda seconds: self.plugin._stop.set() or True
        with patch.dict(COMPARE.Comparison.run.__globals__, {"ForumClient": Mock(return_value=client)}):
            self.controller.run()
        send_calls = [call for call in self.controller.spawn.call_args_list if call.args[0] == self.controller.send_loop]
        self.assertEqual([call.args[2] for call in send_calls], ["realtime"])
        self.plugin._post_telegram.assert_not_called()
        self.assertEqual(self.controller.read()["phase"], "running")
        client.snapshot.assert_called_once()

    def test_manager_starts_separate_channel_workers(self):
        self.plugin._config.update(delivery_mode="realtime", wecom_enabled=True)
        self.controller.spawn = Mock()
        client = Mock()
        client.snapshot.return_value = []
        self.plugin._stop.wait = lambda seconds: self.plugin._stop.set() or True
        with patch.dict(COMPARE.Comparison.run.__globals__, {"ForumClient": Mock(return_value=client)}):
            self.controller.run()
        send_calls = [call for call in self.controller.spawn.call_args_list if call.args[0] == self.controller.send_loop]
        self.assertEqual([call.args[2:] for call in send_calls], [
            ("realtime", "telegram"), ("realtime", "wecom"),
        ])

    def test_failed_realtime_manager_does_not_restore_page_forwarding(self):
        self.plugin._config["delivery_mode"] = "realtime"
        self.controller.update(lambda state: state.update(phase="failed"))
        self.plugin._comparison = self.controller
        self.assertEqual(self.plugin.check()["status"], "comparison_running")

    def test_old_dual_test_button_sends_only_one_explicit_latest_test(self):
        self.plugin._config["delivery_mode"] = "realtime"
        self.plugin.api_test_latest = Mock(return_value={"status": "queued"})
        self.assertEqual(self.plugin.api_test_comparison(), {"status": "queued"})
        self.plugin.api_test_latest.assert_called_once_with()

    def test_continuous_socket_uptime_is_not_capped_at_old_deadline(self):
        self.plugin._config["delivery_mode"] = "realtime"
        self.controller.update(lambda state: state.update(ends_at=time.time() - 3600))
        self.controller.socket_state(connected=True)
        self.controller.socket_tick = time.time() - 10
        self.controller.socket_state()
        self.assertGreaterEqual(self.controller.read()["stats"]["realtime"]["connected_seconds"], 10)

    def test_stop_prevents_old_worker_from_writing_after_reconfiguration(self):
        before = self.controller.read()
        self.plugin.stop_service()
        self.controller.observe("fast", "实战教学", self.items(), time.time())
        self.assertEqual(self.controller.read(), before)

    def test_restart_preserves_deadline_and_existing_receipts(self):
        original = self.controller.read()
        self.controller.spawn = Mock()
        self.controller.start()
        self.assertEqual(self.controller.read()["started_at"], original["started_at"])
        self.assertEqual(self.controller.read()["ends_at"], original["ends_at"])
        self.controller.spawn.assert_called_once()

    def test_no_actual_samples_never_claims_real_time_delivery_success_or_winner(self):
        summary = COMPARE.trial_summary(self.controller.read())
        self.assertIn("不能判断", summary)
        self.assertIn("实际新帖样本：0", summary)

    def test_summary_uses_observed_time_not_delayed_telegram_confirmation(self):
        now = time.time()
        self.controller.observe("realtime", "实战教学", self.items(), now)
        self.controller.observe("fast", "实战教学", self.items(), now + 6)
        state = self.controller.read()
        record = next(iter(state["records"].values()))
        record["confirmed"]["realtime"] = {"at": now + 30, "message_ids": [1]}
        record["confirmed"]["fast"] = {"at": now + 10, "message_ids": [2]}
        summary = COMPARE.trial_summary(state)
        self.assertIn("实时先到 1 条", summary)
        self.assertIn("平均提前 6.000 秒", summary)

    def test_pending_trial_pdf_is_reserved_until_its_real_receipt(self):
        items = self.items(pdf=True)
        self.controller.observe("fast", "实战教学", items, time.time())
        state = CORE.new_state()
        CORE.stage_snapshot(state, items, False)
        state["document_reserved"] = self.controller.document_reservations("实战教学")
        self.assertEqual(CORE.stage_snapshot(state, items, False), 0)
        state["document_reserved"] = {}
        self.assertEqual(CORE.stage_snapshot(state, items, False), 1)

    def test_later_images_do_not_replace_original_post_detection_or_confirmation(self):
        original = self.items()[0]
        self.controller.observe("fast", "实战教学", [original], time.time())
        state = self.controller.read()
        source = state["sources"]["实战教学"]["fast"]
        source["pending"].clear()
        source["history"] = [{"link": original["link"], "images": 0}]
        record = state["records"][original["key"]]
        record["confirmed"]["fast"] = {"at": 1, "message_ids": [101]}
        initial = copy.deepcopy(record)
        self.plugin.save_data(COMPARE.DATA_KEY, state)
        self.controller._cached = None
        enriched = {**original, "images": ["https://cdncos.aigupiao.com/later.png"]}
        self.controller.observe("fast", "实战教学", [enriched], time.time())
        pending = self.controller.read()["sources"]["实战教学"]["fast"]["pending"]
        self.assertEqual(len(pending), 1)
        self.assertTrue(pending[0]["attachment_images"])
        self.assertEqual(self.controller.read()["records"][original["key"]], initial)
        reserved = self.controller.image_reservations("实战教学")
        self.assertEqual(reserved[original["key"]], [CORE.image_key(enriched["images"][0])])
        regular = CORE.new_state()
        CORE.stage_snapshot(regular, [original], False)
        regular["image_reserved"] = reserved
        self.assertEqual(CORE.stage_snapshot(regular, [enriched], False), 0)

    def test_finish_merges_seen_and_documents_without_replaying_trial_posts(self):
        self.controller.observe("fast", "实战教学", self.items(), time.time())
        self.plugin._merge_comparison(self.controller.read(), self.plugin._stop)
        key = CORE.source_key(CORE.DEFAULT_URL, CORE.DEFAULT_ITEM_SELECTOR, "", "实战教学")
        state = self.plugin._load_state(key)
        self.assertTrue(state["initialized"])
        self.assertEqual(CORE.stage_snapshot(state, self.items(), False), 0)

    def test_expiry_sends_one_report_and_restores_original_scheduler(self):
        self.controller.update(lambda state: state.update(
            phase="running", started_at=time.time() - 86401, ends_at=time.time() - 1,
        ))
        self.controller.spawn = Mock()
        self.plugin._comparison = self.controller
        self.plugin._post_telegram = Mock(return_value={"message_id": 901})
        client = Mock()
        with patch.dict(COMPARE.Comparison.run.__globals__, {"ForumClient": Mock(return_value=client)}):
            self.controller.run()
            self.controller.run()
        self.assertEqual(self.plugin._post_telegram.call_count, 1)
        self.assertTrue(self.controller.read()["report_sent"])
        self.assertEqual(self.controller.read()["phase"], "completed")
        self.assertFalse(self.controller.collecting())
        client.snapshot.assert_not_called()
        client.close.assert_called()
        self.assertNotEqual(self.plugin.check().get("status"), "comparison_running")

    def test_native_websocket_subscribes_filters_heartbeat_and_queues_post(self):
        socket = Mock()
        socket.recv.side_effect = [
            b"success", b"pong",
            json.dumps({"kind": "forum_article_publish", "data": {"forum_id": 283, "msg_id": 101}}),
            "",
        ]
        websocket = types.ModuleType("websocket")
        websocket.create_connection = Mock(return_value=socket)
        websocket.WebSocketTimeoutException = type("SocketTimeout", (Exception,), {})
        with patch.dict(sys.modules, {"websocket": websocket}):
            self.controller.native_socket("wss://zfdesk.stock-ring.com/ws/desktop_push")
        socket.send.assert_any_call('{"kind":"subscribe"}')
        socket.close.assert_called_once()
        state = self.controller.read()
        self.assertTrue(state["stats"]["realtime"]["subscribed"])
        self.assertEqual(len(state["events"]), 1)
        self.assertEqual(state["stats"]["realtime"]["frames"], 3)


if __name__ == "__main__":
    unittest.main()
