"""WeCom protocol and durable multi-channel delivery regressions."""

import copy
import sys
import types
import unittest
from unittest.mock import Mock, patch

from test_zxforummonitor import CORE, MODULE, row


WECOM = types.SimpleNamespace(**MODULE.DirectWeCom.send.__globals__)
CONFIG = {
    "wecom_enabled": True, "wecom_mode": "app", "wecom_corp_id": "fake-corp",
    "wecom_secret": "fake-secret", "wecom_agent_id": "1000002", "wecom_to_user": "tester",
}
PNG = b"\x89PNG\r\n\x1a\nfake-image"


class WeComProtocolTests(unittest.TestCase):
    def client(self, responses, config=None):
        client = WECOM.DirectWeCom({**CONFIG, **(config or {})})
        client._http = Mock(side_effect=responses)
        return client

    @staticmethod
    def token(value="fake-token"):
        return {"errcode": 0, "access_token": value, "expires_in": 7200}

    def test_application_token_cache_recipient_and_receipt(self):
        client = self.client([self.token(), {"errcode": 0, "msgid": "1"}, {"errcode": 0, "msgid": "2"}])
        receipt = client.send("实战教学", "正文", CORE.DEFAULT_URL)
        self.assertEqual(receipt["message_id"], "1")
        self.assertTrue(receipt["accepted"])
        client.send("title", "next", "")
        self.assertEqual(client._http.call_count, 3)
        call = client._http.call_args
        self.assertEqual(call.kwargs["params"]["access_token"], "fake-token")
        self.assertEqual(call.kwargs["json"]["touser"], "tester")
        self.assertEqual(call.kwargs["json"]["agentid"], 1000002)

    def test_http_relay_keeps_port_and_path_for_token_message_and_upload(self):
        config = {**CONFIG, "wecom_api_url": "http://relay.test:6363/wecom/"}
        client = WECOM.DirectWeCom(config)
        session = Mock()
        session.__enter__ = Mock(return_value=session)
        session.__exit__ = Mock(return_value=False)
        responses = [
            self.token(), {"errcode": 0, "msgid": "text"},
            {"errcode": 0, "media_id": "pdf"}, {"errcode": 0, "msgid": "file"},
        ]
        session.request.side_effect = [
            Mock(**{"json.return_value": payload}) for payload in responses
        ]
        module = types.ModuleType("requests")
        module.Session = lambda: session
        with patch.dict(sys.modules, {"requests": module}):
            client.send("", "body", "")
            client.send("", "", "", document=("test.pdf", b"%PDF-1.7\nbody"))
        self.assertEqual(
            [call.args[1] for call in session.request.call_args_list],
            [
                "http://relay.test:6363/wecom/cgi-bin/gettoken",
                "http://relay.test:6363/wecom/cgi-bin/message/send",
                "http://relay.test:6363/wecom/cgi-bin/media/upload",
                "http://relay.test:6363/wecom/cgi-bin/message/send",
            ],
        )

    def test_robot_ignores_unused_application_relay(self):
        client = self.client(
            [{"errcode": 0}],
            {
                "wecom_mode": "robot", "wecom_api_url": "unused invalid address",
                "wecom_webhook": WECOM.API_URL + "/cgi-bin/webhook/send?key=fake-key",
            },
        )
        self.assertTrue(client.send("", "body", "")["accepted"])
        self.assertEqual(client.base, WECOM.API_URL)

    def test_expired_token_is_refreshed_once(self):
        client = self.client([
            self.token(), {"errcode": 42001}, self.token("renewed"), {"errcode": 0, "msgid": "1"},
        ])
        self.assertTrue(client.send("", "body", "")["confirmed"])
        self.assertEqual(client._http.call_count, 4)
        self.assertEqual(client._http.call_args.kwargs["params"]["access_token"], "renewed")

    def test_rejections_partial_recipients_and_missing_receipts_are_failures(self):
        for response in (
            {"errcode": 60020, "errmsg": "fake-secret"},
            {"errcode": 0, "invaliduser": "private-user", "msgid": "1"},
            {"errcode": 0, "unlicenseduser": "private-user", "msgid": "1"},
            {"errcode": 0}, {"errcode": 0, "msgid": ""},
        ):
            with self.subTest(response=response):
                client = self.client([self.token(), response])
                with self.assertRaises(CORE.MonitorError) as caught:
                    client.send("", "body", "")
                self.assertNotIn("fake-secret", str(caught.exception))
                self.assertNotIn("private-user", str(caught.exception))

    def test_application_uploads_original_image_and_pdf(self):
        client = self.client([
            self.token(), {"errcode": 0, "media_id": "image"},
            {"errcode": 0, "msgid": "1"}, {"errcode": 0, "media_id": "pdf"},
            {"errcode": 0, "msgid": "2"},
        ])
        client.send("", "", "", image=PNG)
        client.send("", "", "", document=("教学.pdf", b"%PDF-1.7\nbody"))
        uploads = [call for call in client._http.call_args_list if call.args[1] == "/cgi-bin/media/upload"]
        self.assertEqual(uploads[0].kwargs["params"]["type"], "image")
        self.assertEqual(uploads[0].kwargs["files"]["media"][1], PNG)
        self.assertEqual(uploads[1].kwargs["params"]["type"], "file")
        self.assertEqual(uploads[1].kwargs["files"]["media"][1], b"%PDF-1.7\nbody")

    def test_image_card_uses_signed_original_url_without_uploading(self):
        client = self.client([self.token(), {"errcode": 0, "msgid": "card-1"}])
        image = "https://img1-cdn-picsh.stock-ring.com/forum/original.png?sign=sample"
        receipt = client.send_image_card("【测试】【实战教学】", "图片 1/1", CORE.DEFAULT_URL, image)
        self.assertEqual(client._http.call_count, 2)
        call = client._http.call_args
        self.assertEqual(call.args[1], "/cgi-bin/message/send")
        self.assertEqual(call.kwargs["json"]["msgtype"], "news")
        article = call.kwargs["json"]["news"]["articles"][0]
        self.assertEqual(article["picurl"], image)
        self.assertEqual(article["url"], image)
        self.assertIn("点击查看原图", article["description"])
        self.assertEqual(receipt["image_delivery"], "news")
        self.assertFalse(receipt["display_confirmed"])
        self.assertNotIn("fake-secret", repr(call.kwargs["json"]))

    def test_card_rejects_untrusted_urls_and_limits_heading_in_bytes(self):
        client = self.client([self.token(), {"errcode": 0, "msgid": "card"}])
        for image in ("https://attacker.test/image.jpg", "file:///private/image.jpg"):
            with self.assertRaises(CORE.MonitorError):
                client.send_image_card("title", "body", "", image)
        client._http.assert_not_called()
        client.send_image_card("实战教学" * 100, "图片" * 500, "", "https://cdncos.aigupiao.com/image.jpg")
        article = client._http.call_args.kwargs["json"]["news"]["articles"][0]
        self.assertLessEqual(len(article["title"].encode("utf-8")), 128)
        self.assertLessEqual(len(article["description"].encode("utf-8")), 512)

    def test_robot_uses_webhook_without_application_credentials(self):
        client = self.client(
            [{"errcode": 0}, {"errcode": 0}, {"errcode": 0, "media_id": "file"}, {"errcode": 0}],
            {"wecom_mode": "robot", "wecom_webhook": WECOM.API_URL + "/cgi-bin/webhook/send?key=fake-key"},
        )
        receipt = client.send("title", "body", "")
        self.assertTrue(receipt["confirmed"])
        self.assertIsNone(receipt["message_id"])
        client.send("", "", "", image=PNG)
        picture = client._http.call_args.kwargs["json"]
        self.assertEqual(picture["msgtype"], "image")
        self.assertIn("base64", picture["image"])
        client.send("", "", "", document=("test.pdf", b"%PDF-1.7\nbody"))
        self.assertEqual(client._http.call_args_list[2].args[1], "/cgi-bin/webhook/upload_media")
        self.assertEqual(client._http.call_args.kwargs["json"]["msgtype"], "file")
        self.assertTrue(all(call.kwargs["params"]["key"] == "fake-key" for call in client._http.call_args_list))

    def test_large_robot_image_uses_original_file(self):
        client = self.client(
            [{"errcode": 0, "media_id": "image"}, {"errcode": 0}],
            {"wecom_mode": "robot", "wecom_webhook": WECOM.API_URL + "/cgi-bin/webhook/send?key=fake-key"},
        )
        image = PNG + b"x" * (2 * 1024 * 1024)
        client.send("", "", "", image=image)
        upload = client._http.call_args_list[0]
        self.assertEqual(upload.kwargs["files"]["media"][1], image)
        self.assertEqual(client._http.call_args.kwargs["json"]["msgtype"], "file")

    def test_media_limit_and_missing_upload_receipt_do_not_send(self):
        client = self.client([])
        with self.assertRaisesRegex(CORE.MonitorError, "20 MB"):
            client.send("", "", "", document=("test.pdf", b"x" * (20 * 1024 * 1024 + 1)))
        client._http.assert_not_called()
        client = self.client([self.token(), {"errcode": 0}])
        with self.assertRaisesRegex(CORE.MonitorError, "素材编号"):
            client.send("", "", "", image=PNG)
        self.assertEqual(client._http.call_count, 2)

    def test_utf8_splitting_preserves_long_content(self):
        text = "正文\U0001f600" * 2400
        parts = WECOM.text_parts("【实时监听】【实战教学】", text, "")
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(part.encode("utf-8")) <= 2048 for part in parts))
        self.assertEqual("".join(part.split("\n\n", 1)[1] for part in parts), text)

    def test_credentials_are_never_in_transport_exceptions(self):
        client = WECOM.DirectWeCom(CONFIG)
        session = Mock()
        session.__enter__ = Mock(return_value=session)
        session.__exit__ = Mock(return_value=False)
        session.request.side_effect = RuntimeError("fake-secret fake-token")
        module = types.ModuleType("requests")
        module.Session = lambda: session
        with patch.dict(sys.modules, {"requests": module}):
            with self.assertRaises(CORE.MonitorError) as caught:
                client.send("", "text", "")
        self.assertNotIn("fake-secret", str(caught.exception))
        self.assertNotIn("fake-token", str(caught.exception))
        self.assertFalse(session.trust_env)
        self.assertFalse(session.request.call_args.kwargs["allow_redirects"])

    def test_missing_upload_route_reports_proxy_limitation_without_secrets(self):
        client = WECOM.DirectWeCom(CONFIG)
        session = Mock()
        session.__enter__ = Mock(return_value=session)
        session.__exit__ = Mock(return_value=False)
        session.request.return_value = Mock(status_code=404)
        module = types.ModuleType("requests")
        module.Session = lambda: session
        with patch.dict(sys.modules, {"requests": module}):
            with self.assertRaisesRegex(CORE.MonitorError, "HTTP 404") as caught:
                client._http("POST", "/cgi-bin/media/upload", params={"access_token": "private-token"})
        self.assertIn("原图和 PDF 尚未发送", str(caught.exception))
        self.assertNotIn("private-token", str(caught.exception))
        session.request.return_value.json.assert_not_called()

    def test_transport_errors_identify_stage_without_exposing_response_or_credentials(self):
        for status, body, expected in (
            (502, {"private": "fake-secret"}, "发送消息失败（HTTP 502）"),
            (413, {"private": "fake-secret"}, "调整中转的上传大小限制"),
            (200, ValueError("fake-secret"), "获取访问令牌返回的内容不是 JSON"),
            (200, {"private": "fake-secret"}, "缺少有效 errcode"),
        ):
            with self.subTest(expected=expected):
                client = WECOM.DirectWeCom(CONFIG)
                session = Mock()
                session.__enter__ = Mock(return_value=session)
                session.__exit__ = Mock(return_value=False)
                response = session.request.return_value
                response.status_code = status
                if isinstance(body, Exception):
                    response.json.side_effect = body
                else:
                    response.json.return_value = body
                module = types.ModuleType("requests")
                module.Session = lambda: session
                path = "/cgi-bin/message/send" if status == 502 else "/cgi-bin/gettoken"
                with patch.dict(sys.modules, {"requests": module}):
                    with self.assertRaisesRegex(CORE.MonitorError, expected) as caught:
                        client._http("POST", path, params={"access_token": "fake-token"})
                self.assertNotIn("fake-secret", str(caught.exception))
                self.assertNotIn("fake-token", str(caught.exception))

    def test_timeout_identifies_stage_without_private_exception_text(self):
        client = WECOM.DirectWeCom(CONFIG)
        session = Mock()
        session.__enter__ = Mock(return_value=session)
        session.__exit__ = Mock(return_value=False)
        session.request.side_effect = type("ReadTimeout", (Exception,), {})("fake-secret")
        module = types.ModuleType("requests")
        module.Session = lambda: session
        with patch.dict(sys.modules, {"requests": module}):
            with self.assertRaisesRegex(CORE.MonitorError, "上传附件失败：连接或读取超时") as caught:
                client._http("POST", "/cgi-bin/media/upload")
        self.assertNotIn("fake-secret", str(caught.exception))

    def test_settings_validation(self):
        for config in (
            {"wecom_secret": ""}, {"wecom_agent_id": "invalid"}, {"wecom_to_user": ""},
            {"wecom_api_url": "https://name:password@private.test"},
            {"wecom_api_url": "https://private.test?token=secret"},
            {"wecom_api_url": "ftp://private.test"},
            {"wecom_api_url": "http://private.test:invalid"},
            {"wecom_api_url": "http://private.test#secret"},
            {"wecom_mode": "robot", "wecom_webhook": "https://attacker.test/cgi-bin/webhook/send?key=key"},
        ):
            with self.subTest(config=config), self.assertRaises(CORE.MonitorError):
                WECOM.DirectWeCom({**CONFIG, **config})


class WeComDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.plugin = MODULE.ZxForumMonitor()
        self.plugin.init_plugin({
            **CONFIG, "telegram_bot_token": "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ_fake_token",
            "telegram_userid": "123", "cookie": "session=fake", "notify_errors": False,
        })
        self.saved = []
        self.plugin._fetch_document = Mock(return_value=b"%PDF-1.7\nbody")
        self.item = CORE.normalize_snapshot({"items": [{
            **row("1"), "text": "正文\U0001f600" * 1000,
            "images": ["https://cdncos.aigupiao.com/image.png"],
            "documents": [{"name": "test.pdf", "url": "https://cdncos.aigupiao.com/test.pdf"}],
        }]}, CORE.DEFAULT_URL, True)[0]
        self.item.update(delivery_method="realtime", detected_at="2026-11-10T13:00:00+08:00")

    def persist(self):
        self.saved.append(copy.deepcopy(self.item))

    def test_wecom_failure_resumes_without_repeating_telegram_or_captions(self):
        fail = [True]
        calls = []

        def send(config, title, text, link, image=None, document=None):
            channel = config.get("_delivery_channel", "telegram")
            calls.append((channel, title, text, image, document))
            if channel == "wecom" and image and fail[0]:
                raise CORE.MonitorError("temporary")
            return {"transport": channel, "message_id": str(len(calls)), "confirmed": True}

        self.plugin._post_telegram = Mock(side_effect=send)
        with self.assertRaises(CORE.MonitorError):
            self.plugin._deliver(self.item, self.plugin._config, self.plugin._stop, self.persist)
        telegram_count = len([call for call in calls if call[0] == "telegram"])
        text_count = len([call for call in calls if call[0] == "wecom" and not call[3] and not call[4]])
        fail[0] = False
        # Reconstruct from a persisted checkpoint, as after a process restart.
        self.item = copy.deepcopy(self.saved[-1])
        self.assertTrue(self.plugin._deliver(self.item, self.plugin._config, self.plugin._stop, self.persist))
        self.assertEqual(len([call for call in calls if call[0] == "telegram"]), telegram_count)
        self.assertEqual(len([call for call in calls if call[0] == "wecom" and not call[3] and not call[4]]), text_count)
        self.assertEqual(self.item["next_document"], 1)
        self.assertFalse(any(call[0] == "wecom" and call[4] for call in calls))
        for channel, title, text, image, document in calls:
            if channel == "wecom" and not image and not document:
                self.assertIn("【实时监听】【实战教学】", text)
                self.assertLessEqual(len(text.encode("utf-8")), 2048)

    def test_wecom_runs_even_when_telegram_fails(self):
        calls = []

        def send(config, *args, **kwargs):
            channel = config["_delivery_channel"]
            calls.append(channel)
            if channel == "telegram":
                raise CORE.MonitorError("telegram failed")
            return {"message_id": "1", "confirmed": True}

        self.plugin._post_telegram = Mock(side_effect=send)
        with self.assertRaises(CORE.MonitorError):
            self.plugin._deliver(self.item, self.plugin._config, self.plugin._stop, self.persist)
        self.assertIn("wecom", calls)
        self.assertEqual(self.item["channel_progress"]["wecom"]["next_document"], 1)

    def test_wecom_only_ignores_invalid_telegram_and_confirms_test(self):
        self.plugin.init_plugin({
            **CONFIG, "telegram_enabled": False, "telegram_bot_token": "invalid",
            "cookie": "session=fake", "notify_errors": False,
        })
        self.plugin._fetch_snapshot = Mock(return_value={"items": [row("1")]})
        client = Mock()
        client.send.return_value = {"transport": "wecom", "message_id": "wecom-1", "confirmed": True}
        with patch.object(self.plugin, "_wecom_client", return_value=client):
            result = self.plugin._run_test()
        self.assertTrue(result["success"])
        self.assertTrue(result["confirmed"])
        self.assertIn("企业微信已接受", result["message"])
        self.assertNotIn("Telegram 已确认", result["message"])
        self.assertFalse(self.plugin.messages)

    def test_old_telegram_progress_is_migrated_before_enabling_wecom(self):
        self.item.update(next_part=99, next_image=1, next_document=1, receipts=[{"message_id": 123}])
        self.plugin._post_telegram = Mock(return_value={"message_id": "wecom-1"})
        self.plugin._deliver(self.item, self.plugin._config, self.plugin._stop, self.persist)
        self.assertTrue(all(call.args[0]["_delivery_channel"] == "wecom" for call in self.plugin._post_telegram.call_args_list))

    def test_missing_pdf_backfill_does_not_repeat_body_or_images_on_wecom(self):
        self.item["attachment_only"] = True
        self.plugin._post_telegram = Mock(return_value={"message_id": "file"})
        self.plugin._deliver(self.item, self.plugin._config, self.plugin._stop, self.persist)
        calls = self.plugin._post_telegram.call_args_list
        self.assertEqual(len(calls), 1)  # Telegram file; WeCom deliberately skips PDFs.
        self.assertEqual(calls[0].args[0]["_delivery_channel"], "telegram")
        self.assertEqual(self.item["channel_progress"]["wecom"]["skipped_document_ids"], self.item["document_ids"])
        self.assertFalse(any(call.kwargs.get("image") for call in calls))
        self.assertTrue(all("正文" not in call.args[2] for call in calls))

    def test_image_backfill_routes_only_new_images_to_both_channels(self):
        self.item.update(attachment_only=True, attachment_images=True, documents=[])
        self.plugin._post_telegram = Mock(return_value={"message_id": "image"})
        self.plugin._deliver(self.item, self.plugin._config, self.plugin._stop, self.persist)
        calls = self.plugin._post_telegram.call_args_list
        self.assertEqual(len(calls), 3)  # Telegram image; WeCom caption and image.
        self.assertEqual(sum(bool(call.kwargs.get("image")) for call in calls), 2)
        self.assertFalse(any(call.kwargs.get("document") for call in calls))
        self.assertTrue(all("正文" not in call.args[2] for call in calls))

    def test_latest_wecom_only_captures_configuration_without_changing_settings(self):
        captured = []
        self.plugin._background_test = lambda config, stop: (
            captured.append(config), self.plugin._test_lock.release()
        )
        before = copy.deepcopy(self.plugin._config)
        self.plugin.api_test_latest(wecom_only=True)
        self.plugin._test_worker.join(timeout=3)
        self.assertFalse(captured[0]["telegram_enabled"])
        self.assertTrue(captured[0]["wecom_enabled"])
        self.assertEqual(self.plugin._config, before)

    def test_selected_circle_test_does_not_change_monitor_configuration(self):
        self.plugin._config["circle_names"] = "实战教学,V专栏"
        captured = []
        self.plugin._background_test = lambda config, stop: (
            captured.append(config), self.plugin._test_lock.release()
        )
        before = copy.deepcopy(self.plugin._config)
        self.plugin.api_test_latest(circle_name="V专栏")
        self.plugin._test_worker.join(timeout=3)
        self.assertEqual(captured[0]["circle_names"], "V专栏")
        self.assertEqual(captured[0]["circle_name"], "V专栏")
        self.assertEqual(self.plugin._config, before)
        self.assertFalse(self.plugin.api_test_latest(circle_name="其他")["success"])

    def test_specific_post_test_reads_exact_id_only_and_keeps_state(self):
        client = Mock()
        client.discover_circles.return_value = {"实战教学": "283"}
        client.snapshot.return_value = [copy.deepcopy(self.item)]
        self.plugin._post_telegram = Mock(return_value={"message_id": "specific"})
        self.plugin._fetch_snapshot = Mock(side_effect=AssertionError("must not read browser"))
        config = {**self.plugin._config, "_test_post_id": "100581", "telegram_enabled": False}
        with patch.object(MODULE, "ForumClient", return_value=client):
            result = self.plugin._run_test(config)
        self.assertTrue(result["success"])
        client.snapshot.assert_called_once_with("283", "实战教学", required_id="100581")
        client.close.assert_called_once()
        self.assertFalse(any(key.startswith("state_") for key in self.plugin.data))

    def test_trial_latest_test_reads_current_api_instead_of_browser(self):
        client = Mock()
        client.discover_circles.return_value = {"实战教学": "283"}
        client.snapshot.return_value = [copy.deepcopy(self.item)]
        self.plugin._comparison = object()
        self.plugin._post_telegram = Mock(return_value={"message_id": "latest"})
        self.plugin._fetch_snapshot = Mock(side_effect=AssertionError("stale browser must not be read"))
        with patch.object(MODULE, "ForumClient", return_value=client):
            result = self.plugin._run_test({**self.plugin._config, "telegram_enabled": False})
        self.assertTrue(result["success"])
        client.snapshot.assert_called_once_with("283", "实战教学", required_id=None)

    def test_wecom_media_route_uploads_fetched_bytes_without_telegram(self):
        client = Mock()
        client.send.return_value = {"transport": "wecom", "confirmed": True, "message_id": "1"}
        images = types.ModuleType("app.helper.image")
        images.ImageHelper = lambda: types.SimpleNamespace(fetch_image=lambda _url: PNG)
        with patch.dict(sys.modules, {"app.helper.image": images}):
            with patch.object(self.plugin, "_wecom_client", return_value=client):
                self.plugin._post_telegram(
                    {**self.plugin._config, "_delivery_channel": "wecom"},
                    "title", "image", "", image="https://cdncos.aigupiao.com/image.png",
                )
        self.assertEqual(client.send.call_args.kwargs["image"], PNG)
        self.assertFalse(self.plugin.messages)

    def test_card_route_preserves_url_and_does_not_use_upload_sender(self):
        client = Mock()
        client.send_image_card.return_value = {
            "transport": "wecom", "message_id": "card", "confirmed": True,
            "image_delivery": "news", "display_confirmed": False,
        }
        images = types.ModuleType("app.helper.image")
        images.ImageHelper = lambda: types.SimpleNamespace(fetch_image=lambda _url: PNG)
        image = "https://cdncos.aigupiao.com/image.png?sign=example"
        with patch.dict(sys.modules, {"app.helper.image": images}):
            with patch.object(self.plugin, "_wecom_client", return_value=client):
                receipt = self.plugin._post_telegram(
                    {**self.plugin._config, "_delivery_channel": "wecom", "wecom_image_mode": "news"},
                    "【实战教学】", "图片 1/1", CORE.DEFAULT_URL, image=image,
                )
        client.send_image_card.assert_called_once_with("【实战教学】", "图片 1/1", CORE.DEFAULT_URL, image)
        client.send.assert_not_called()
        self.assertFalse(receipt["display_confirmed"])

    def test_disabled_channels_and_cached_client(self):
        config = {**self.plugin._config, "telegram_enabled": False, "wecom_enabled": False}
        with self.assertRaisesRegex(CORE.MonitorError, "至少启用"):
            self.plugin._deliver(self.item, config, self.plugin._stop, self.persist)
        first = self.plugin._wecom_client(self.plugin._config)
        self.assertIs(first, self.plugin._wecom_client(dict(self.plugin._config)))
        changed = self.plugin._wecom_client({**self.plugin._config, "wecom_secret": "another"})
        self.assertIsNot(first, changed)

    def test_wecom_test_uses_no_site_and_no_telegram(self):
        self.plugin._fetch_snapshot = Mock(side_effect=AssertionError("must not read site"))
        client = Mock()
        client.send.return_value = {"transport": "wecom", "message_id": None, "confirmed": True}
        with patch.object(self.plugin, "_wecom_client", return_value=client):
            result = self.plugin.api_test_wecom()
            self.plugin._test_worker.join(timeout=3)
        self.assertEqual(result["status"], "queued")
        self.assertTrue(self.plugin.api_test_status()["success"])
        self.assertFalse(self.plugin.messages)
        self.plugin._fetch_snapshot.assert_not_called()
        self.assertFalse(self.plugin._test_lock.locked())

    def test_media_test_sends_real_samples_only_to_wecom_without_changing_config(self):
        client = Mock()
        client.discover_circles.side_effect = lambda names: {names[0]: "283"}
        image = copy.deepcopy(self.item)
        image["documents"] = []
        pdf = copy.deepcopy(self.item)
        pdf.update(circle="V专栏", images=[])
        client.snapshot.side_effect = [[image], [pdf]]
        self.plugin._post_telegram = Mock(return_value={"transport": "wecom", "message_id": "1", "confirmed": True})
        before = copy.deepcopy(self.plugin._config)
        with patch.object(MODULE, "ForumClient", return_value=client):
            result = self.plugin.api_test_wecom_media()
            self.plugin._test_worker.join(timeout=3)
        self.assertEqual(result["status"], "queued")
        final = self.plugin.api_test_status()
        self.assertTrue(final["success"])
        self.assertEqual([sample["kind"] for sample in final["samples"]], ["image"])
        calls = self.plugin._post_telegram.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(call.args[0]["_delivery_channel"] == "wecom" for call in calls))
        self.assertEqual(sum(bool(call.kwargs.get("image")) for call in calls), 1)
        self.assertEqual(sum(bool(call.kwargs.get("document")) for call in calls), 0)
        self.assertEqual(self.plugin._config, before)
        self.assertFalse(self.plugin._test_lock.locked())
        client.close.assert_called_once()

    def test_failed_image_test_does_not_attempt_pdf(self):
        client = Mock()
        client.discover_circles.return_value = {"实战教学": "283"}
        client.snapshot.return_value = [copy.deepcopy(self.item)]

        def send(config, *args, **kwargs):
            if kwargs.get("image"):
                raise CORE.MonitorError("image upload failed")
            return {"message_id": "pdf-ok"}

        self.plugin._post_telegram = Mock(side_effect=send)
        with patch.object(MODULE, "ForumClient", return_value=client):
            self.plugin.api_test_wecom_media()
            self.plugin._test_worker.join(timeout=3)
        final = self.plugin.api_test_status()
        self.assertFalse(final["success"])
        self.assertEqual([row["status"] for row in final["samples"]], ["error"])
        self.assertFalse(any(call.kwargs.get("document") for call in self.plugin._post_telegram.call_args_list))

    def test_wecom_pdf_only_skips_without_downloading_caption_or_upload(self):
        self.item.update(attachment_only=True, images=[])
        self.plugin._post_telegram = Mock()
        config = {**self.plugin._config, "telegram_enabled": False}
        self.assertTrue(self.plugin._deliver(self.item, config, self.plugin._stop, self.persist))
        self.plugin._post_telegram.assert_not_called()
        self.plugin._fetch_document.assert_not_called()
        self.assertEqual(self.item["channel_progress"]["wecom"]["skipped_document_ids"], self.item["document_ids"])

    def test_image_card_test_uses_only_monitored_circle_and_no_pdf(self):
        client = Mock()
        client.discover_circles.return_value = {"实战教学": "283"}
        client.snapshot.return_value = [copy.deepcopy(self.item)]
        self.plugin._post_telegram = Mock(return_value={
            "message_id": "card", "image_delivery": "news", "display_confirmed": False,
        })
        before = copy.deepcopy(self.plugin._config)
        with patch.object(MODULE, "ForumClient", return_value=client):
            self.plugin.api_test_wecom_image()
            self.plugin._test_worker.join(timeout=3)
        final = self.plugin.api_test_status()
        self.assertTrue(final["success"])
        self.assertEqual(len(final["samples"]), 1)
        self.assertEqual(final["samples"][0]["kind"], "image")
        self.assertIn("显示效果待接收端确认", final["message"])
        client.discover_circles.assert_called_once_with(["实战教学"])
        self.assertFalse(any(call.kwargs.get("document") for call in self.plugin._post_telegram.call_args_list))
        self.assertTrue(all(
            call.args[0]["wecom_image_mode"] == "news" and not call.args[0]["telegram_enabled"]
            for call in self.plugin._post_telegram.call_args_list
        ))
        self.assertEqual(before, self.plugin._config)

    def test_settings_include_secrets_and_channel_switches(self):
        form, defaults = self.plugin.get_form()
        encoded = str(form)
        for field in ("telegram_enabled", "wecom_enabled", "wecom_mode", "wecom_secret", "wecom_webhook"):
            self.assertIn(field, encoded)
        self.assertFalse(defaults["wecom_enabled"])
        self.assertTrue(defaults["telegram_enabled"])
        self.assertEqual(defaults["wecom_api_url"], WECOM.API_URL)


if __name__ == "__main__":
    unittest.main()
