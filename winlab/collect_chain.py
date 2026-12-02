"""On-chain early-winner forensics (prospective, with a control group).

Why prospective: looking only at tokens that already pumped gives a biased
picture (survivorship). Instead every new pool is recorded at birth, revisited
after 7 days, and labelled winner (≥5×, still liquid) or loser (≤0.3×). The
early buyers of BOTH groups are collected, so the analysis can ask "does this
wallet / behaviour show up in winners more than chance allows?".

Sources (free, no key): GeckoTerminal public API (new pools, prices) and
Blockscout explorers (earliest token transfers, transaction details).
"""
import datetime as dt
import time
from collections import Counter

from core import net

GT = "https://api.geckoterminal.com/api/v2"
ZERO = "0x0000000000000000000000000000000000000000"


def _iso(s):
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:  # noqa: BLE001
        return None


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


class ChainForensics:
    def __init__(self, con, cfg, chains_cfg, deadline):
        self.con, self.cfg = con, cfg["chain"]
        self.chains = {c["name"]: c for c in chains_cfg}
        self.deadline = deadline
        self.records = 0
        self.problems = []

    def left(self):
        return self.deadline - time.time()

    def _gt(self, path, params=None):
        time.sleep(2.2)  # GeckoTerminal free limit ≈ 30 calls/min
        return net.get_json(GT + path, params=params, timeout=25, tries=2)

    def run(self):
        for step in (self.discover_pools, self.revisit_pools, self.collect_early_buyers):
            if self.left() < 20:
                break
            try:
                step()
            except Exception as e:  # noqa: BLE001
                self.problems.append(f"{step.__name__}: {net.why(e)}")

    # 1. Record new pools at birth
    def discover_pools(self):
        now = time.time()
        for gt_net in self.cfg["networks"]:
            for page in range(1, self.cfg.get("new_pool_pages", 3) + 1):
                if self.left() < 30:
                    return
                try:
                    data = self._gt(f"/networks/{gt_net}/new_pools", {"page": page})
                except Exception as e:  # noqa: BLE001
                    self.problems.append(f"new pools {gt_net}: {net.why(e)}")
                    break
                for p in data.get("data") or []:
                    a = p.get("attributes") or {}
                    liq = _f(a.get("reserve_in_usd")) or 0
                    price = _f(a.get("base_token_price_usd"))
                    if liq < self.cfg.get("min_start_liquidity_usd", 3000) or not price:
                        continue
                    tok = (((p.get("relationships") or {}).get("base_token") or {}).get("data") or {}).get("id", "")
                    token = tok.split("_", 1)[-1] if "_" in tok else tok
                    self.con.execute(
                        "INSERT OR IGNORE INTO pools (pool, network, address, token, name, created_ts, first_seen, "
                        "price0, liq0) VALUES (?,?,?,?,?,?,?,?,?)",
                        (f"{gt_net}:{a.get('address')}", gt_net, (a.get("address") or "").lower(), token.lower(),
                         a.get("name"), _iso(a.get("pool_created_at") or "") or now, now, price, liq))
                    self.records += 1

    # 2. Revisit pools aged 7–14 days and label them
    def revisit_pools(self):
        now = time.time()
        rows = self.con.execute(
            "SELECT pool, network, address, price0 FROM pools WHERE label IS NULL AND first_seen < ? AND first_seen > ?",
            (now - 7 * 86400, now - 14 * 86400)).fetchall()
        by_net = {}
        for r in rows:
            by_net.setdefault(r["network"], []).append(r)
        for gt_net, items in by_net.items():
            for i in range(0, len(items), 30):
                if self.left() < 30:
                    return
                chunk = items[i:i + 30]
                try:
                    data = self._gt(f"/networks/{gt_net}/pools/multi/{','.join(r['address'] for r in chunk)}")
                except Exception as e:  # noqa: BLE001
                    self.problems.append(f"revisit {gt_net}: {net.why(e)}")
                    continue
                seen = {}
                for p in data.get("data") or []:
                    a = p.get("attributes") or {}
                    seen[(a.get("address") or "").lower()] = (_f(a.get("base_token_price_usd")), _f(a.get("reserve_in_usd")) or 0)
                for r in chunk:
                    price, liq = seen.get(r["address"], (None, 0))
                    mult = (price / r["price0"]) if price and r["price0"] else 0.0  # vanished pool = total loss
                    label = None
                    if mult >= self.cfg.get("winner_multiple", 5) and liq >= self.cfg.get("winner_min_liquidity_usd", 20000):
                        label = "winner"
                    elif mult <= self.cfg.get("loser_multiple", 0.3):
                        label = "loser"
                    else:
                        label = "middle"
                    self.con.execute("UPDATE pools SET price_last=?, liq_last=?, multiple=?, label=?, labeled_ts=? "
                                     "WHERE pool=?", (price, liq, mult, label, now, r["pool"]))
                    self.records += 1
        # Pools older than 14 days that were never revisited: mark unknown so they don't pile up
        self.con.execute("UPDATE pools SET label='unknown' WHERE label IS NULL AND first_seen <= ?", (now - 14 * 86400,))

    # 3. Early buyers for every winner and a matched sample of losers
    def collect_early_buyers(self):
        winners = self.con.execute("SELECT * FROM pools WHERE label='winner' AND early_done=0").fetchall()
        n_los = max(6, 3 * len(winners))
        losers = self.con.execute("SELECT * FROM pools WHERE label='loser' AND early_done=0 ORDER BY RANDOM() LIMIT ?",
                                  (n_los,)).fetchall()
        for pool in list(winners) + list(losers):
            if self.left() < 40:
                return
            chain = self.chains.get(self.cfg["networks"].get(pool["network"], ""))
            if not chain:
                continue
            try:
                n = self._early(pool, chain)
                self.records += n
            except Exception as e:  # noqa: BLE001
                self.problems.append(f"early buyers {pool['network']}: {net.why(e)}")
            self.con.execute("UPDATE pools SET early_done=1 WHERE pool=?", (pool["pool"],))

    def _early(self, pool, chain):
        res = net.get_json(chain["explorer"].rstrip("/") + "/api", timeout=30, tries=2, params={
            "module": "account", "action": "tokentx", "contractaddress": pool["token"],
            "sort": "asc", "page": 1, "offset": 300})
        txs = res.get("result") if isinstance(res, dict) else None
        if not isinstance(txs, list) or not txs:
            return 0
        src = pool["address"]
        if not any((t.get("from") or "").lower() == src for t in txs):
            # Singleton-style AMMs (e.g. Uniswap v4): the most frequent sender is the AMM.
            c = Counter((t.get("from") or "").lower() for t in txs if (t.get("from") or "").lower() not in (ZERO, pool["token"]))
            src = c.most_common(1)[0][0] if c else src
        buyers, seen = [], set()
        for t in txs:
            frm, to = (t.get("from") or "").lower(), (t.get("to") or "").lower()
            if frm != src or to in seen or to in (ZERO, src, pool["token"]):
                continue
            seen.add(to)
            buyers.append((to, float(t.get("timeStamp") or 0), t.get("hash")))
            if len(buyers) >= self.cfg.get("early_buyers_per_pool", 40):
                break
        for rank, (buyer, ts, h) in enumerate(buyers, 1):
            router = None
            if rank <= 10 and self.left() > 40:
                try:
                    tx = net.get_json(chain["explorer"].rstrip("/") + f"/api/v2/transactions/{h}", timeout=20, tries=1)
                    router = ((tx.get("to") or {}).get("hash") or "").lower() or None
                except Exception:  # noqa: BLE001
                    pass
            self.con.execute("INSERT OR IGNORE INTO early_buys VALUES (?,?,?,?,?,?,?,?,?)",
                             (pool["pool"], pool["network"], pool["token"], buyer, rank, ts,
                              ts - (pool["created_ts"] or ts), router, pool["label"]))
        return len(buyers)
