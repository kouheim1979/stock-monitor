"""Update public daily closing prices; never upload personal holdings."""
import json
import math
import re
from urllib.request import Request, urlopen
from html.parser import HTMLParser
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import yfinance as yf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from stock_monitor.jina_history import _jina_json_candidates, YAHOO_CHART_URLS

path = ROOT / "stock-tracker" / "quotes.json"
data = json.loads(path.read_text(encoding="utf-8"))
codes = ["6503", "8267", "4816", "7867"]
if data["codes"] != codes:
    raise ValueError("Unexpected stock order")
tz = ZoneInfo("Asia/Tokyo")
now = datetime.now(tz)
first = min(r["date"] for r in data["history"])
last = max(r["date"] for r in data["history"])
start = datetime.fromisoformat(first).date()
end = now.date() + timedelta(days=1)
target = now.date() if now.hour >= 16 else now.date() - timedelta(days=1)
while target.weekday() >= 5:
    target -= timedelta(days=1)

def valid(day, price):
    return (
        price is not None and math.isfinite(float(price)) and float(price) > 0
        and start <= day <= now.date() and day.weekday() < 5
        and (day < now.date() or now.hour >= 16)
    )

def direct(code):
    hist = yf.Ticker(code + ".T").history(
        start=start.isoformat(), end=end.isoformat(), interval="1d",
        auto_adjust=False, actions=False, timeout=20, raise_errors=True,
    )
    return {d.date().isoformat(): round(float(p), 2)
            for d, p in hist["Close"].items() if valid(d.date(), p)}

def fallback(code):
    params = urlencode({
        "period1": int(datetime.combine(start, datetime.min.time(), tz).timestamp()),
        "period2": int(datetime.combine(end, datetime.min.time(), tz).timestamp()),
        "interval": "1d", "includeAdjustedClose": "false",
    })
    payload = _jina_json_candidates([
        base.format(symbol=code + ".T") + "?" + params
        for base in YAHOO_CHART_URLS
    ])
    result = payload["chart"]["result"][0]
    if result["meta"]["symbol"] != code + ".T":
        raise ValueError("Unexpected symbol")
    prices = result["indicators"]["quote"][0]["close"]
    rows = {}
    for stamp, price in zip(result["timestamp"], prices):
        day = datetime.fromtimestamp(stamp, tz).date()
        if valid(day, price):
            rows[day.isoformat()] = round(float(price), 2)
    return rows

class HistoryTable(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self.depth = 0
        self.table = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.table = []
        elif self.depth == 1 and tag == "tr":
            self.row = []
        elif self.depth == 1 and tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.depth == 1 and self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if self.depth == 1 and tag in ("td", "th") and self.cell is not None:
            self.row.append("".join(self.cell).strip())
            self.cell = None
        elif self.depth == 1 and tag == "tr" and self.row is not None:
            self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.depth:
            if self.depth == 1:
                self.tables.append(self.table)
            self.depth -= 1


def japan_history(code):
    # Japanese Yahoo Finance daily history, independent of the chart API.
    url = "https://finance.yahoo.co.jp/quote/" + code + ".T/history"
    req = Request(url, headers={"User-Agent": "stock-tracker/1.0", "Accept": "text/html"})
    with urlopen(req, timeout=20) as response:
        html = response.read().decode("utf-8")
    parser = HistoryTable()
    parser.feed(html)
    for table in parser.tables:
        indices = None
        rows = {}
        for row in table:
            if "日付" in row and "終値" in row:
                indices = row.index("日付"), row.index("終値")
                continue
            if indices is None or len(row) <= max(indices):
                continue
            try:
                match = re.search(r"(\d{4})[年/.-](\d{1,2})[月/.-](\d{1,2})", row[indices[0]])
                if not match:
                    continue
                day = datetime(*map(int, match.groups())).date()
                price = float(row[indices[1]].replace(",", "").strip())
                if valid(day, price):
                    rows[day.isoformat()] = round(price, 2)
            except (ValueError, TypeError):
                continue
        if rows:
            return rows
    raise RuntimeError("No Japanese daily-history table")

all_prices = []
for code in codes:
    prices = {}
    for attempt in range(2):
        try:
            prices.update(direct(code))
            if prices and max(prices) >= target.isoformat():
                break
        except Exception as exc:
            print(code, "direct", type(exc).__name__, str(exc)[:200])
        if attempt == 0:
            time.sleep(3)
    if not prices or max(prices) < target.isoformat():
        try:
            other = fallback(code)
            prices = {**other, **prices}
        except Exception as exc:
            print(code, "fallback", type(exc).__name__, str(exc)[:200])
    if not prices or max(prices) < target.isoformat():
        try:
            other = japan_history(code)
            prices = {**other, **prices}
        except Exception as exc:
            print(code, "Japan history", type(exc).__name__, str(exc)[:200])
    if not prices:
        raise RuntimeError(f"No valid daily closes for {code}")
    print(code, "latest:", max(prices))
    all_prices.append(prices)

common = set.intersection(*(set(p) for p in all_prices))
if not common:
    raise RuntimeError("No common trading dates")
merged = {r["date"]: r for r in data["history"]}
for day in sorted(common):
    if day not in merged:
        merged[day] = {"date": day, "p": [p[day] for p in all_prices]}
new = [merged[d] for d in sorted(merged)]
if new != data["history"]:
    data.update(history=new, source="Yahoo Finance daily close (yfinance / Chart fallback)", updated_at=now.isoformat())
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)
print("Latest common date:", max(common), "Stored:", new[-1]["date"])
if new[-1]["date"] < target.isoformat():
    raise RuntimeError("Latest weekday close missing (possibly exchange holiday); retained stored data. Not counted as successful update.")
