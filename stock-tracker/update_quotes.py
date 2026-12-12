import json, math, time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
import yfinance as yf

path = Path("stock-tracker/quotes.json")
data = json.loads(path.read_text(encoding="utf-8"))
codes = ["6503", "8267", "4816", "7867"]
now = datetime.now(ZoneInfo("Asia/Tokyo"))
last = max(r["date"] for r in data["history"])
start = (datetime.fromisoformat(last).date() - timedelta(days=7)).isoformat()
end = (now.date() + timedelta(days=1)).isoformat()
all_prices = []
for code in codes:
    prices = {}
    for attempt in range(3):
        try:
            hist = yf.Ticker(code + ".T").history(start=start, end=end, interval="1d", auto_adjust=False, actions=False, timeout=20)
            prices = {d.date().isoformat(): round(float(p), 2) for d, p in hist["Close"].items() if math.isfinite(float(p)) and float(p)>0 and d.weekday()<5 and (d.date()<now.date() or (d.date()==now.date() and now.hour>=16))}
            if prices:
                break
        except Exception as exc:
            print(code, type(exc).__name__, str(exc)[:200])
        time.sleep(5*(attempt+1))
    if not prices:
        raise RuntimeError(f"No valid data for {code}")
    all_prices.append(prices)
common = set.intersection(*(set(p) for p in all_prices))
if not common:
    raise RuntimeError("No common trading dates")
merged = {r["date"]: r for r in data["history"]}
for date in sorted(common):
    if date > last:
        merged[date] = {"date":date,"p":[p[date] for p in all_prices]}
new = [merged[d] for d in sorted(merged)]
if new != data["history"]:
    data.update(history=new, source="Yahoo Finance via yfinance (daily close)", updated_at=now.isoformat())
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n",encoding="utf-8")
print("Latest common date:", max(common), "Stored:", new[-1]["date"])
