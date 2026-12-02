"""Prediction-market winner forensics (Polymarket, fully public data).

For every resolved market with real volume, all trades are pulled and turned
into per-wallet positions with entry price, timing and profit. That allows:
- big-win detection (who made the most, at what odds, how close to the end),
- edge testing per wallet (wins vs the odds they paid — luck or skill?),
- calibration by bucket (do cheap late entries win more than prices imply?).

Sources (free, no key): Gamma API (markets) and Data API (trades).
"""
import json
import re
import time

from core import net

GAMMA = "https://gamma-api.polymarket.com"
DATA = "https://data-api.polymarket.com"

CATS = [("sports", r"\b(nba|nfl|mlb|nhl|ufc|fifa|premier league|match|game|vs\.?|win the|cup|open|grand prix|tennis)\b"),
        ("politics", r"\b(election|president|senate|congress|vote|minister|governor|trump|party|poll|primary)\b"),
        ("crypto", r"\b(bitcoin|btc|eth|ethereum|solana|crypto|token|coin|etf|airdrop)\b"),
        ("economy", r"\b(fed|rate|inflation|cpi|gdp|recession|jobs|unemployment|stock|s&p|nasdaq)\b"),
        ("weather", r"\b(temperature|rain|snow|hurricane|weather|°|degrees)\b"),
        ("culture", r"\b(movie|album|oscar|grammy|box office|song|spotify|youtube|tweet|elon)\b")]


def category(q):
    q = (q or "").lower()
    for name, rx in CATS:
        if re.search(rx, q):
            return name
    return "other"


def _ts(s):
    import datetime as dt
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except Exception:  # noqa: BLE001
        return None


def _list(x):
    if isinstance(x, list):
        return x
    try:
        return json.loads(x)
    except Exception:  # noqa: BLE001
        return []


class PolymarketForensics:
    def __init__(self, con, cfg, deadline):
        self.con, self.cfg = con, cfg["polymarket"]
        self.deadline = deadline
        self.records = 0
        self.problems = []

    def left(self):
        return self.deadline - time.time()

    def run(self):
        try:
            self.fetch_markets()
        except Exception as e:  # noqa: BLE001
            self.problems.append(f"markets: {net.why(e)}")
        todo = self.con.execute("SELECT * FROM pm_markets WHERE done=0 AND winner_idx IS NOT NULL "
                                "ORDER BY volume DESC LIMIT ?", (self.cfg.get("markets_per_run", 25),)).fetchall()
        for m in todo:
            if self.left() < 30:
                break
            try:
                self.records += self.positions(m)
            except Exception as e:  # noqa: BLE001
                self.problems.append(f"trades: {net.why(e)}")
            self.con.execute("UPDATE pm_markets SET done=1 WHERE cid=?", (m["cid"],))

    def fetch_markets(self):
        for offset in (0, 100):
            data = net.get_json(GAMMA + "/markets", timeout=25, tries=2, params={
                "closed": "true", "limit": 100, "offset": offset, "order": "endDate", "ascending": "false"})
            for m in data if isinstance(data, list) else []:
                vol = float(m.get("volumeNum") or m.get("volume") or 0)
                cid = m.get("conditionId")
                if not cid or vol < self.cfg.get("min_market_volume_usd", 50000):
                    continue
                prices = [float(p) for p in _list(m.get("outcomePrices"))] if m.get("outcomePrices") else []
                win = next((i for i, p in enumerate(prices) if p >= 0.99), None)
                self.con.execute("INSERT OR IGNORE INTO pm_markets (cid, question, end_ts, volume, winner_idx, category) "
                                 "VALUES (?,?,?,?,?,?)", (cid, m.get("question"), _ts(m.get("closedTime") or m.get("endDate")),
                                                          vol, win, category(m.get("question"))))

    def positions(self, m):
        trades = []
        for offset in range(0, 1500, 500):
            if self.left() < 25:
                break
            page = net.get_json(DATA + "/trades", timeout=30, tries=2,
                                params={"market": m["cid"], "limit": 500, "offset": offset})
            if not isinstance(page, list) or not page:
                break
            trades.extend(page)
            if len(page) < 500:
                break
        pos = {}
        for t in trades:
            if str(t.get("side", "")).upper() != "BUY":
                continue
            w = (t.get("proxyWallet") or "").lower()
            idx = t.get("outcomeIndex")
            if not w or idx is None:
                continue
            size, price = float(t.get("size") or 0), float(t.get("price") or 0)
            if size <= 0 or not 0 < price < 1:
                continue
            k = (w, int(idx))
            p = pos.setdefault(k, {"shares": 0.0, "cost": 0.0, "first": float(t.get("timestamp") or 0)})
            p["shares"] += size
            p["cost"] += size * price
            p["first"] = min(p["first"], float(t.get("timestamp") or p["first"]))
        n = 0
        for (w, idx), p in pos.items():
            won = int(idx == m["winner_idx"])
            profit = (p["shares"] - p["cost"]) if won else -p["cost"]
            hrs = ((m["end_ts"] or p["first"]) - p["first"]) / 3600
            self.con.execute("INSERT OR REPLACE INTO pm_pos VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                             (w, m["cid"], idx, p["shares"], p["cost"], p["cost"] / p["shares"], profit, won,
                              p["first"], hrs, m["category"]))
            n += 1
        return n
