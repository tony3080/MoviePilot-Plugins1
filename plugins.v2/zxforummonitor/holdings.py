"""Local OCR, validated table parsing, and chronological portfolio replay."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import io
import re
import threading
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from .core import BEIJING_TZ, MonitorError, beijing_now


class HoldingsError(MonitorError):
    """Recognition failed; keep the last confirmed portfolio."""


_engine = None
_engine_lock = threading.Lock()


def digest(value: str | bytes) -> str:
    return hashlib.sha256(value.encode("utf-8") if isinstance(value, str) else value).hexdigest()


def image_key(url: str) -> str:
    parsed = urlsplit(url)
    return digest(f"{parsed.hostname}{parsed.path}")


def post_time(value: str, images: list[str] | None = None) -> str:
    """Turn today's HH:MM into an absolute Beijing time before persisting it."""
    value = str(value or "").strip().replace("/", "-").replace("T", " ")
    match = re.search(r"(?:(\d{4})-(\d{1,2})-(\d{1,2})\s+)?(\d{1,2}):(\d{2})(?::(\d{2}))?", value)
    if not match:
        return ""
    year, month, day, hour, minute, second = match.groups()
    if not year:
        image_date = next((
            found.groups() for image in images or []
            if (found := re.search(r"/(\d{4})-(\d{1,2})-(\d{1,2})/", urlsplit(image).path))
        ), None)
        year, month, day = image_date or datetime.now(BEIJING_TZ).strftime("%Y %m %d").split()
    try:
        return datetime(
            int(year), int(month), int(day), int(hour), int(minute), int(second or 0),
        ).isoformat(sep=" ")
    except ValueError:
        return ""


def recognize_image(content: bytes) -> list:
    """Run the bundled CPU models locally inside the MP process."""
    global _engine
    if not runtime_status()["rapidocr"]:
        raise HoldingsError("持仓 OCR 依赖未安装，请重新安装本地插件")
    try:
        import cv2
        import numpy as np
        from PIL import Image
        from rapidocr_onnxruntime import RapidOCR

        with Image.open(io.BytesIO(content)) as image:
            if image.width * image.height > 30_000_000:
                raise HoldingsError("图片尺寸过大，持仓待核对")
            pixels = cv2.cvtColor(np.array(image.convert("RGB")), cv2.COLOR_RGB2BGR)
        # These screenshots use small 12px text. Upscaling separates table cells
        # that the detector otherwise merges, including the trade direction.
        pixels = cv2.resize(pixels, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        with _engine_lock:
            if _engine is None:
                _engine = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
            result, _ = _engine(pixels, use_cls=False, det_limit_side_len=2000)
        return result or []
    except HoldingsError:
        raise
    except Exception:
        raise HoldingsError("持仓图片识别失败，将保留已有持仓并重试") from None


def runtime_status() -> dict:
    return {"rapidocr": importlib.util.find_spec("rapidocr_onnxruntime") is not None}


def number(text: str) -> Decimal:
    text = str(text).strip().replace(",", "").replace("，", "")
    # Do not repair ambiguous characters in codes, prices, or quantities.
    if not re.fullmatch(r"\d+(?:\.\d+)?", text):
        raise HoldingsError("图片中的数字不完整，持仓待核对")
    try:
        return Decimal(text)
    except InvalidOperation:
        raise HoldingsError("图片中的数字无效，持仓待核对") from None


def integer(text: str) -> int:
    value = number(text)
    if value != value.to_integral_value() or value > 100_000_000:
        raise HoldingsError("图片中的股数无效，持仓待核对")
    return int(value)


def tokens(result: list) -> list[dict]:
    output = []
    try:
        for box, text, score in result:
            xs, ys = [point[0] for point in box], [point[1] for point in box]
            output.append({
                "text": re.sub(r"\s+", "", str(text)),
                "x": (min(xs) + max(xs)) / 2,
                "y": (min(ys) + max(ys)) / 2,
                "height": max(ys) - min(ys), "score": float(score),
            })
    except (TypeError, ValueError, IndexError):
        raise HoldingsError("OCR 返回格式无效，持仓待核对") from None
    return output


def _rows(items: list[dict]) -> list[list[dict]]:
    output = []
    for token in sorted(items, key=lambda item: (item["y"], item["x"])):
        row = next((
            row for row in output
            if abs(token["y"] - row[0]["y"]) < max(8, min(token["height"], row[0]["height"]) * .55)
        ), None)
        if row is None:
            output.append([token])
        else:
            row.append(token)
    return [sorted(row, key=lambda item: item["x"]) for row in output]


def _cell(row: list[dict], columns: list[dict], name: str, required=True) -> dict:
    selected = [
        token for token in row
        if min(columns, key=lambda header: abs(header["x"] - token["x"]))["text"] == name
    ]
    if len(selected) != 1 or selected[0]["score"] < .9:
        if not required:
            return {}
        raise HoldingsError(f"无法可靠识别「{name}」，持仓待核对")
    return selected[0]


def _summary(items: list[dict], label: str) -> str:
    target = next((item for item in items if item["text"] == label), None)
    if target:
        candidates = sorted((
            item for item in items if item["x"] > target["x"]
            and abs(item["y"] - target["y"]) < max(10, target["height"] * .6)
        ), key=lambda item: item["x"])
        if candidates and candidates[0]["score"] >= .95:
            try:
                return str(number(candidates[0]["text"]))
            except HoldingsError:
                pass
    return ""


def parse_screenshot(result: list) -> dict:
    items = tokens(result)
    text = "".join(item["text"] for item in items)
    if not re.search(r"股票余额|成交数量|成交时间", text):
        return {"kind": "other", "rows": []}
    trade = "成交数量" in text and "股票余额" not in text
    required = (
        {"证券代码", "操作", "成交数量", "成交均价", "成交金额", "成交时间"}
        if trade else {"证券代码", "股票余额", "成本价", "市价", "市值"}
    )
    header_rows = [
        row for row in _rows(items)
        if required <= {token["text"] for token in row}
    ]
    if len(header_rows) != 1:
        raise HoldingsError("持仓或成交表头不完整，持仓待核对")
    columns = header_rows[0]
    header_y = max(item["y"] for item in columns)
    body = _rows([item for item in items if item["y"] > header_y + 15])
    rows = []
    for row in body:
        # An apparent security row must parse entirely; never silently discard
        # a row and then treat a partial table as a complete portfolio.
        code_cell = _cell(row, columns, "证券代码", required=False)
        if not code_cell:
            if any(re.fullmatch(r"\d{6}", token["text"]) for token in row):
                raise HoldingsError("部分股票行未能识别，持仓待核对")
            continue
        code = code_cell["text"]
        if not re.fullmatch(r"\d{6}", code):
            raise HoldingsError("证券代码不完整，持仓待核对")
        name = _cell(row, columns, "证券名称", required=False).get("text", "")
        entry = {"code": code, "name": name}
        if trade:
            action = _cell(row, columns, "操作")["text"]
            if action not in {"买入", "卖出"}:
                raise HoldingsError("成交方向不明确，持仓待核对")
            quantity = integer(_cell(row, columns, "成交数量")["text"])
            price = number(_cell(row, columns, "成交均价")["text"])
            amount = number(_cell(row, columns, "成交金额")["text"])
            stamp = _cell(row, columns, "成交时间")["text"]
            if not re.fullmatch(r"\d{2}:\d{2}:\d{2}", stamp) or quantity <= 0 or price <= 0:
                raise HoldingsError("成交时间或数量无效，持仓待核对")
            if abs(quantity * price - amount) > Decimal(".02"):
                raise HoldingsError("成交数量、均价与金额不一致，持仓待核对")
            entry.update(
                action=action, quantity=quantity, price=str(price),
                amount=str(amount), trade_time=stamp,
            )
            for label, key in (("成交编号", "execution_id"), ("合同编号", "order_id")):
                value = _cell(row, columns, label, required=False).get("text", "")
                if re.fullmatch(r"\d+", value):
                    entry[key] = value
        else:
            quantity = integer(_cell(row, columns, "股票余额")["text"])
            price = number(_cell(row, columns, "市价")["text"])
            cost = number(_cell(row, columns, "成本价")["text"])
            # Screenshots may visibly truncate the market-value column. Compute
            # that cell only from two independently recognized exact fields.
            market = price * quantity
            market_text = _cell(row, columns, "市值", required=False).get("text", "")
            if market_text and re.fullmatch(r"\d+(?:\.\d+)?", market_text):
                if abs(number(market_text) - market) > Decimal(".02"):
                    raise HoldingsError("持仓股数与市值不一致，持仓待核对")
            entry.update(quantity=quantity, cost=str(cost), price=str(price), market=str(market))
        rows.append(entry)
    if not rows:
        raise HoldingsError("未识别到完整股票行，保留已有持仓")
    if len({row["code"] for row in rows}) != len(rows) and not trade:
        raise HoldingsError("持仓表有重复证券代码，持仓待核对")
    parsed = {"kind": "trade" if trade else "snapshot", "rows": rows}
    if not trade:
        market_total = _summary([item for item in items if item["y"] < header_y], "股票市值")
        total = sum((Decimal(row["market"]) for row in rows), Decimal(0))
        # A reconciled total is required before missing names can be cleared.
        parsed["complete"] = bool(market_total and abs(Decimal(market_total) - total) <= Decimal(".05"))
        parsed["total_assets"] = _summary(items, "总资产")
        parsed["cash"] = _summary(items, "可用金额")
        parsed["market_total"] = str(total)
    return parsed


def new_portfolio() -> dict:
    return {
        "positions": {}, "initialized": False, "as_of": "", "baseline_time": "",
        "notes": [], "trades": [], "complete": False,
    }


def replay(records: list[dict]) -> dict:
    """Rebuild from cached observations so late older images cannot roll back state."""
    result = new_portfolio()
    expanded = []
    for record in records:
        parsed = record.get("parsed", {})
        if record.get("status") == "processed" and parsed.get("kind") == "trade":
            for index, row in enumerate(parsed["rows"]):
                expanded.append({
                    **record, "time": f"{record['time'][:10]} {row['trade_time']}",
                    "content_hash": f"{record['content_hash']}:{index}",
                    "parsed": {**parsed, "rows": [row]},
                })
        else:
            expanded.append(record)
    ordered = sorted(expanded, key=lambda item: (item["time"], item["post_id"], item["index"]))
    trade_ids = set()
    content_ids = set()
    uncertain_since = ""
    for observation in ordered:
        if observation.get("status") != "processed":
            if observation.get("status") in {"retry", "review"}:
                uncertain_since = observation["time"]
            continue
        parsed = observation["parsed"]
        if observation["content_hash"] in content_ids:
            continue
        content_ids.add(observation["content_hash"])
        if parsed["kind"] == "other":
            continue
        if parsed["kind"] == "snapshot":
            previous_names = {
                code: row.get("name", "") for code, row in result["positions"].items()
            }
            if parsed.get("complete"):
                result["positions"] = {}
                result["initialized"] = True
                result["complete"] = True
                result["baseline_time"] = observation["time"]
                uncertain_since = ""
            else:
                uncertain_since = observation["time"]
            for row in parsed["rows"]:
                code = row["code"]
                if row["quantity"] > 0:
                    result["positions"][code] = {
                        **copy.deepcopy(row), "name": row["name"] or previous_names.get(code, ""),
                        "quote_time": observation["time"],
                    }
                else:
                    result["positions"].pop(code, None)
            result["as_of"] = observation["time"]
        elif parsed["kind"] == "trade":
            for row in parsed["rows"]:
                day = observation["time"][:10]
                execution = row.get("execution_id")
                identity = (
                    f"{day}:execution:{execution}" if execution
                    else ":".join((
                        day, row["trade_time"], row["code"], row["action"],
                        str(row["quantity"]), row["price"], row["amount"],
                    ))
                )
                if identity in trade_ids:
                    continue
                trade_ids.add(identity)
                stamp = f"{day} {row['trade_time']}"
                if result["baseline_time"] and stamp <= result["baseline_time"]:
                    continue
                previous = result["positions"].get(row["code"])
                if row["action"] == "卖出" and (
                    previous is None or previous["quantity"] < row["quantity"]
                ):
                    uncertain_since = observation["time"]
                    continue
                if not result["initialized"]:
                    uncertain_since = observation["time"]
                    continue
                previous = previous or {"code": row["code"], "name": row["name"], "quantity": 0}
                quantity = previous["quantity"] + row["quantity"] * (1 if row["action"] == "买入" else -1)
                if quantity:
                    updated = {**previous, "quantity": quantity}
                    # A trade alone does not reveal commissions or the broker's
                    # post-sale cost basis. Keep quantity, invalidate valuation.
                    for field in ("cost", "market", "price", "quote_time"):
                        updated.pop(field, None)
                    result["positions"][row["code"]] = updated
                else:
                    result["positions"].pop(row["code"], None)
                result["trades"].append({**row, "time": stamp})
                result["as_of"] = max(result["as_of"], stamp)
    result["complete"] = bool(result["initialized"] and not uncertain_since)
    if uncertain_since:
        result["notes"].append(f"{uncertain_since} 的图片未完整核验，以下为已确认信息，持仓可能不完整")
    if not result["initialized"]:
        result["notes"].append("尚无市值合计核验通过的完整持仓基线")
    return result


def format_positions(portfolio: dict) -> str:
    output = [f"截至：{portfolio.get('as_of') or '尚未确认'}（北京时间）"]
    positions = portfolio.get("positions") or {}
    if not positions:
        output.append("当前持仓：空仓" if portfolio.get("complete") else "当前持仓尚不能完整确认")
    else:
        output.append("当前模拟持仓：" if portfolio.get("complete") else "已确认的模拟持仓：")
        for code, row in sorted(positions.items()):
            output.append(f"{code} {row.get('name') or '名称待核对'}：{row['quantity']:,} 股")
    if portfolio.get("trades"):
        trade = portfolio["trades"][-1]
        output.extend([
            "",
            f"最近成交：{trade['time']} {trade['code']} {trade['action']} {trade['quantity']:,} 股",
            f"成交均价 {trade['price']}，金额 {trade['amount']} 元（不含未显示费用）",
        ])
    output.extend(portfolio.get("notes") or [])
    output.append("数量根据已发布截图计算；市价、仓位比例以原截图时点为准。")
    return "\n".join(output)


def replay_images(state, items, fetch_image, recognize, stop=None, persist=None) -> int:
    """Cache successful OCR and retry transient failures without blocking forwarding."""
    observations = state.setdefault("holdings_images", {})
    discovered = 0
    for item in sorted(items, key=lambda value: (post_time(value["time"], value["images"]), value["id"])):
        for index, url in enumerate(item.get("images") or []):
            if stop is not None and stop.is_set():
                return discovered
            key = image_key(url)
            old = observations.get(key, {})
            if old.get("status") in {"processed", "review"} or old.get("retry_at", 0) > time.time():
                continue
            stamp = post_time(item["time"], [url])
            observation = {
                "time": stamp, "post_id": item["id"], "index": index,
                "link": item["link"], "url": url, "attempts": old.get("attempts", 0) + 1,
            }
            try:
                if not stamp:
                    raise HoldingsError("图片没有可核验的发布时间，持仓待核对")
                content = fetch_image(url)
                if not isinstance(content, bytes) or not content:
                    raise HoldingsError("持仓原图读取失败，下次重试")
                observation["content_hash"] = digest(content)
                cached = next((
                    record for record in observations.values()
                    if record.get("content_hash") == observation["content_hash"]
                    and record.get("status") == "processed"
                ), None)
                parsed = copy.deepcopy(cached["parsed"]) if cached else parse_screenshot(recognize(content))
                observation.update(status="processed", parsed=parsed)
            except Exception as error:
                observation.update(
                    status="review" if observation["attempts"] >= 3 else "retry",
                    error=str(error) if isinstance(error, HoldingsError) else "图片处理失败，将保留已有持仓并重试",
                    retry_at=time.time() + 300,
                )
            observations[key] = observation
            discovered += 1
            if persist:
                persist()
    if observations:
        state["holdings_portfolio"] = replay(list(observations.values()))
        state["holdings_last_error"] = next((
            record["error"] for record in sorted(observations.values(), key=lambda value: value["time"], reverse=True)
            if record.get("status") in {"retry", "review"}
        ), "")
        # Persist the report alongside its derived portfolio before sending.
        portfolio = state["holdings_portfolio"]
        signature = digest(format_positions(portfolio))
        if signature != state.get("holdings_signature") and (
            any(record.get("parsed", {}).get("kind") != "other" for record in observations.values())
        ):
            state.setdefault("holdings_pending", []).append({
                "title": "【实战教学持仓更新】",
                "text": format_positions(portfolio),
                "link": max(observations.values(), key=lambda value: value["time"])["link"],
                "signature": signature, "date": beijing_now(),
            })
            state["holdings_signature"] = signature
        if persist:
            persist()
    return discovered
