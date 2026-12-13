"""Table arithmetic, replay ordering, failures and durable delivery."""

import copy
import importlib
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch


PACKAGE = "zx_holdings_tests"
package = types.ModuleType(PACKAGE)
package.__path__ = [str(Path(__file__).resolve().parents[1] / "plugins.v2/zxforummonitor")]
sys.modules[PACKAGE] = package
H = importlib.import_module(f"{PACKAGE}.holdings")


def token(text, x, y, score=.999):
    return [[[x-10, y-8], [x+10, y-8], [x+10, y+8], [x-10, y+8]], text, score]


def screenshot(rows=None, total="2100.00"):
    result = [token("股票市值", 100, 10), token(total, 230, 10)]
    labels = ["证券代码", "证券名称", "股票余额", "成本价", "市价", "市值"]
    result += [token(label, index*100, 100) for index, label in enumerate(labels)]
    values = rows if rows is not None else [
        ["000636", "风华高科", "100", "10", "10", "1000"],
        ["002428", "云南锗业", "50", "20", "22", "1100"],
    ]
    for i, row in enumerate(values):
        result += [token(text, index*100, 140+i*40) for index, text in enumerate(row)]
    return result


def trade(code="000636", quantity=30, action="卖出", stamp="09:30:14", price=10):
    labels = ["成交时间", "证券代码", "证券名称", "操作", "成交数量", "成交均价", "成交金额"]
    values = [stamp, code, "风华高科", action, str(quantity), str(price), str(quantity*price)]
    return (
        [token(label, index*100, 100) for index, label in enumerate(labels)]
        + [token(value, index*100, 140) for index, value in enumerate(values)]
    )


def record(parsed, stamp="2026-11-09 15:00:00", identity="base"):
    return {
        "status": "processed", "time": stamp, "post_id": identity,
        "index": 0, "content_hash": identity, "parsed": parsed,
        "link": "https://pc.zx017.net/forum/publishDiscuss",
    }


def item(identity, url, stamp="2026-11-10 09:30"):
    return {
        "id": identity, "time": stamp, "images": [url],
        "link": f"https://pc.zx017.net/forum/publishDiscuss?_msg_id={identity}",
    }


class HoldingsTest(unittest.TestCase):
    def test_snapshot_reconciles_and_does_not_add_daily_trades(self):
        parsed = H.parse_screenshot(screenshot())
        self.assertEqual(parsed["kind"], "snapshot")
        self.assertTrue(parsed["complete"])
        self.assertEqual(parsed["rows"][0]["quantity"], 100)

    def test_trade_quantity_is_not_transaction_amount(self):
        parsed = H.parse_screenshot(trade())
        self.assertEqual(parsed["rows"][0]["quantity"], 30)
        self.assertEqual(parsed["rows"][0]["amount"], "300")

    def test_trade_amount_must_match_quantity_times_price(self):
        values = trade()
        values[-1][1] = "999"
        with self.assertRaises(H.HoldingsError):
            H.parse_screenshot(values)

    def test_uncertain_quantity_and_partial_headers_are_rejected(self):
        for position in (2, 4):
            values = screenshot()
            values[8+position][2] = .7
            with self.subTest(position=position), self.assertRaises(H.HoldingsError):
                H.parse_screenshot(values)
        missing_header = screenshot()
        del missing_header[2]
        with self.assertRaises(H.HoldingsError):
            H.parse_screenshot(missing_header)

    def test_summary_mismatch_is_partial_and_does_not_clear_names(self):
        base = record(H.parse_screenshot(screenshot()))
        partial = H.parse_screenshot(screenshot([
            ["000636", "风华高科", "80", "10", "10", "800"],
        ]))
        self.assertFalse(partial["complete"])
        portfolio = H.replay([base, record(partial, "2026-11-10 10:00:00", "partial")])
        self.assertEqual(portfolio["positions"]["002428"]["quantity"], 50)
        self.assertFalse(portfolio["complete"])

    def test_replay_sorts_images_and_full_sale_closes_only_one_position(self):
        base = record(H.parse_screenshot(screenshot()))
        sale = record(H.parse_screenshot(trade(quantity=100)), "2026-11-10 09:30:00", "sell")
        portfolio = H.replay([sale, base])
        self.assertEqual(set(portfolio["positions"]), {"002428"})
        self.assertTrue(portfolio["complete"])
        self.assertEqual(portfolio["as_of"], "2026-11-10 09:30:14")

    def test_same_trade_in_different_images_is_applied_once(self):
        parsed = H.parse_screenshot(trade())
        portfolio = H.replay([
            record(H.parse_screenshot(screenshot())),
            record(parsed, "2026-11-10 10:00:00", "a"),
            record(parsed, "2026-11-10 11:00:00", "b"),
        ])
        self.assertEqual(portfolio["positions"]["000636"]["quantity"], 70)

    def test_rows_and_late_posts_follow_execution_time(self):
        earlier = H.parse_screenshot(trade(quantity=20, action="买入", stamp="09:30:00"))["rows"][0]
        later = H.parse_screenshot(trade(quantity=110, stamp="09:40:00"))["rows"][0]
        portfolio = H.replay([
            record(H.parse_screenshot(screenshot())),
            record({"kind": "trade", "rows": [later, earlier]}, "2026-11-10 10:00:00", "trades"),
        ])
        self.assertEqual(portfolio["positions"]["000636"]["quantity"], 10)
        self.assertTrue(portfolio["complete"])

    def test_pre_snapshot_trade_is_not_deducted_again(self):
        portfolio = H.replay([
            record(H.parse_screenshot(screenshot()), "2026-11-10 10:00:00"),
            record(H.parse_screenshot(trade()), "2026-11-10 11:00:00", "old-trade"),
        ])
        self.assertEqual(portfolio["positions"]["000636"]["quantity"], 100)

    def test_buy_and_partial_sale_invalidate_cost_estimates(self):
        records = [
            record(H.parse_screenshot(screenshot())),
            record(H.parse_screenshot(trade(quantity=20, action="买入")), "2026-11-10 09:30:00", "buy"),
        ]
        portfolio = H.replay(records)
        self.assertEqual(portfolio["positions"]["000636"]["quantity"], 120)
        self.assertNotIn("cost", portfolio["positions"]["000636"])

    def test_sale_cannot_go_negative_or_create_a_baseline(self):
        portfolio = H.replay([
            record(H.parse_screenshot(trade(quantity=1000)), "2026-11-10 09:30:00", "sell"),
        ])
        self.assertFalse(portfolio["complete"])
        self.assertFalse(portfolio["initialized"])
        self.assertNotIn("空仓", H.format_positions(portfolio))

    def test_later_complete_snapshot_recovers_from_failed_image(self):
        failed = {"status": "review", "time": "2026-11-09 10:00:00", "post_id": "bad", "index": 0}
        portfolio = H.replay([failed, record(H.parse_screenshot(screenshot()))])
        self.assertTrue(portfolio["complete"])
        self.assertFalse(portfolio["notes"])

    def test_today_and_image_date_are_absolute_and_invalid_time_rejected(self):
        self.assertEqual(
            H.post_time("09:30", ["https://cdncos.aigupiao.com/live_msg/2026-11-9/a.png"]),
            "2026-11-09 09:30:00",
        )
        self.assertEqual(H.post_time("2026/11/09 15:03"), "2026-11-09 15:03:00")
        self.assertEqual(H.post_time("99:99"), "")

    def test_non_position_image_does_not_clear_or_claim_empty(self):
        other = H.parse_screenshot([token("大盘走势", 10, 10)])
        self.assertEqual(other["kind"], "other")
        portfolio = H.replay([
            record(H.parse_screenshot(screenshot())),
            record(other, "2026-11-10 10:00:00", "chart"),
        ])
        self.assertEqual(len(portfolio["positions"]), 2)

    def test_cache_persistence_replay_and_new_image_on_old_post(self):
        state = {}
        pictures = {
            "https://cdncos.aigupiao.com/base.png": screenshot(),
            "https://cdncos.aigupiao.com/trade.png": trade(),
        }
        def recognize(content):
            return pictures[content.decode()]
        first = item("a", next(iter(pictures)), "2026-11-09 15:00")
        fetch = lambda url: url.encode()
        H.replay_images(state, [first], fetch, recognize)
        self.assertEqual(len(state["holdings_pending"]), 1)
        H.replay_images(state, [first], lambda _: self.fail("cache missed"), recognize)
        self.assertEqual(len(state["holdings_pending"]), 1)
        changed_post = item("a", "https://cdncos.aigupiao.com/trade.png")
        H.replay_images(state, [first, changed_post], fetch, recognize)
        self.assertEqual(state["holdings_portfolio"]["positions"]["000636"]["quantity"], 70)

    def test_failed_fetch_retries_and_exception_does_not_leak_credentials(self):
        state = {}
        row = item("a", "https://cdncos.aigupiao.com/a.png")
        def fail(_):
            raise RuntimeError("secret-cookie-and-token")
        H.replay_images(state, [row], fail, lambda _: [])
        self.assertNotIn("secret-cookie", repr(state))
        self.assertEqual(next(iter(state["holdings_images"].values()))["status"], "retry")
        before = copy.deepcopy(state)
        H.replay_images(state, [row], lambda _: self.fail("backoff missed"), lambda _: [])
        self.assertEqual(state["holdings_images"], before["holdings_images"])

    def test_saved_observation_before_crash_is_rebuilt_without_rerunning_ocr(self):
        key = H.image_key("https://cdncos.aigupiao.com/a.png")
        state = {"holdings_images": {
            key: record(H.parse_screenshot(screenshot())),
        }}
        H.replay_images(
            state, [item("a", "https://cdncos.aigupiao.com/a.png")],
            lambda _: self.fail("should use cache"), lambda _: [],
        )
        self.assertTrue(state["holdings_portfolio"]["complete"])
        self.assertEqual(len(state["holdings_pending"]), 1)

    def test_stop_does_not_process_or_queue_images(self):
        stop = threading.Event()
        stop.set()
        state = {}
        H.replay_images(state, [item("a", "https://cdncos.aigupiao.com/a.png")],
                        lambda _: self.fail("stopped"), lambda _: [], stop)
        self.assertFalse(state.get("holdings_pending"))


if __name__ == "__main__":
    unittest.main()
