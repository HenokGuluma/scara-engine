"""SCARA Win Lab — studies other people's big wins for hidden, repeatable patterns.

  python winlab_run.py run      collect data, discover sources, analyse (daily)
  python winlab_run.py report   build + send the PDF (Mon & Thu)
  python winlab_run.py check    check setup, send a Telegram test
  python winlab_run.py demo     offline test with planted patterns → sample PDF
"""
import datetime as dt
import json
import os
import random
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import net, notify, store  # noqa: E402
from core.llm import LLM  # noqa: E402
from winlab import pdf  # noqa: E402
from winlab.analyze import Analyzer  # noqa: E402
from winlab.collect_chain import ChainForensics  # noqa: E402
from winlab.collect_polymarket import PolymarketForensics  # noqa: E402
from winlab.collect_stories import StoryMiner  # noqa: E402
from winlab.db import SCHEMA  # noqa: E402
from winlab.scout import Scout  # noqa: E402

ROOT = Path(__file__).resolve().parent


def cfg():
    c = yaml.safe_load((ROOT / "winlab_config.yaml").read_text())
    scara = yaml.safe_load((ROOT / "config.yaml").read_text())
    c["_chains"] = scara.get("chains", [])
    c["_contact"] = scara.get("contact_email", "")
    return c


def open_db(name="winlab"):
    store.configure(name)
    con = store.load()
    con.executescript(SCHEMA)
    return con


def run():
    c = cfg()
    net.set_contact(c["_contact"])
    con = open_db()
    llm = LLM(con, c["llm_providers"])
    total = c.get("run_minutes", 50) * 60
    split = c.get("time_split", {})
    t_end = lambda part: time.time() + total * split.get(part, 0.2)  # noqa: E731

    def log(part, obj, t0):
        con.execute("INSERT INTO health VALUES (?,?,?,?,?)", (time.time(), part, time.time() - t0, obj.records,
                                                              "; ".join(obj.problems)[:500]))
        print(f"[winlab] {part}: {obj.records} records, {len(obj.problems)} problems, {time.time() - t0:.0f}s")

    scout = Scout(con, c, llm, t_end("scout"))
    for part, make in (
        ("chain", lambda: ChainForensics(con, c, c["_chains"], t_end("chain"))),
        ("polymarket", lambda: PolymarketForensics(con, c, t_end("polymarket"))),
        ("scout", lambda: scout),
        ("registry", None),
        ("stories", lambda: StoryMiner(con, c, llm, t_end("stories"), extra_feeds=scout.rss_feeds())),
    ):
        t0 = time.time()
        try:
            if part == "registry":
                scout.deadline, scout.records, scout.problems = t_end("registry"), 0, []
                scout.poll_registry()
                log(part, scout, t0)
                continue
            obj = make()
            obj.run()
            log(part, obj, t0)
        except Exception as e:  # noqa: BLE001
            con.execute("INSERT INTO health VALUES (?,?,?,?,?)", (time.time(), part, time.time() - t0, 0, net.why(e)))
            print(f"[winlab] {part} failed: {net.why(e)}")
        store.save(con)  # save after each part so a timeout never loses everything
    hyps = Analyzer(con, c, llm).run()
    store.save(con)
    strong = [h for h in hyps if h.get("verdict") == "Worth exploring" and float(h.get("confidence") or 0) >= 0.7]
    if strong:
        notify.ping("🧪 SCARA Win Lab: strong pattern found\n\n" + "\n".join(f"• {h.get('title')}" for h in strong) +
                    "\n\nDetails in the next Win Lab PDF.")
    print(f"[winlab] done: {len(hyps)} hypotheses, LLM calls {llm.calls}")


def report(sample=False, con=None):
    con = con or open_db()
    out = ROOT / "work" / f"WinLab_{dt.date.today():%Y-%m-%d}{'_SAMPLE' if sample else ''}.pdf"
    out.parent.mkdir(exist_ok=True)
    hyps = pdf.build(con, str(out), sample=sample)
    if not sample:
        head = hyps[0] if hyps else {}
        notify.send(str(out), f"🧪 SCARA Win Lab — {dt.date.today():%d %b}\n"
                              f"{head.get('title', 'No strong pattern yet (still collecting)')}"
                              + (f"\nVerdict: {head.get('verdict')}" if head else ""))
    print("[winlab] report:", out.name)
    return out


def check():
    c = cfg()
    print("LLM keys:", ", ".join(p["key_env"] for p in c["llm_providers"] if os.environ.get(p["key_env"])) or "NONE")
    print("Contact email for SEC:", c["_contact"] or "not set (optional)")
    ok = notify.ping("✅ SCARA Win Lab is connected. Its findings go into your Sunday weekly digest.", force=True)
    print("Telegram test:", "sent" if ok else "not sent")


# ── Offline demo: synthetic data with PLANTED patterns, to prove the analysis finds them ──
class FakeLLM:
    available, providers, calls, empty = True, ["fake"], 0, 0

    def ask_json(self, prompt, **kw):
        self.calls += 1
        if "hypotheses" in prompt:
            return {"hypotheses": [
                {"title": "Cheap late bets on scheduled data win too often",
                 "pattern_plain": "On prediction markets, bets priced 10–30¢ placed in the final hour before close "
                                  "won far more often than their price implied. The answer was often already public.",
                 "evidence": "312 bets; won 41% vs 19% implied; adjusted p < 0.001",
                 "luck_or_edge": "likely edge", "mechanism": "Markets that resolve on published data (weather, "
                 "economic releases) lag the official source by minutes.", "replicable_legally": True,
                 "how_to_use": "Watch official sources for markets about to resolve and compare with market prices; "
                               "this is the 'already-resolved market spotter' idea, now with evidence.",
                 "related_scara_ground": "new (prediction-market latency)",
                 "cheapest_test": "Paper-trade 20 markets: log price vs official answer in the last hour.",
                 "confidence": 0.74, "verdict": "Worth exploring"},
                {"title": "One sniper contract precedes winning launches", "pattern_plain": "Early buyers routing "
                 "through one contract appear 3× more often in tokens that later 5×.", "evidence": "lift 3.1, q=0.004",
                 "luck_or_edge": "unclear", "mechanism": "Likely a paid sniper bot whose operators filter launches well.",
                 "replicable_legally": True, "how_to_use": "Use its activity as a free launch-quality signal.",
                 "related_scara_ground": "#4", "cheapest_test": "Track its next 30 buys without trading.",
                 "confidence": 0.5, "verdict": "Watch"},
                {"title": "Airdrop stories rising", "pattern_plain": "Stories about retroactive airdrops doubled in "
                 "two weeks.", "evidence": "9 vs 4 per fortnight", "luck_or_edge": "unclear", "mechanism": "Season of "
                 "token launches.", "replicable_legally": True, "how_to_use": "Raise ground #3/#4 priority.",
                 "related_scara_ground": "#3", "cheapest_test": "Check eligibility rules of 3 upcoming programs.",
                 "confidence": 0.35, "verdict": "Watch"}]}
        return {"items": []}


def demo():
    os.environ.pop("STATE_PASSPHRASE", None)
    store.configure("winlab_demo")
    if store.DB_PATH.exists():
        store.DB_PATH.unlink()
    con = store.load()
    con.executescript(SCHEMA)
    c = cfg()
    now = time.time()
    rnd = random.Random(7)
    smart, router = "0x5ma47000000000000000000000000000000beef1", "0xsn1per0000000000000000000000000000000001"
    # 40 winners, 120 losers; the 'smart' wallet is early in 9 winners and 2 losers
    for i in range(160):
        lab = "winner" if i < 40 else "loser"
        pool = f"eth:0xpool{i:04d}"
        con.execute("INSERT INTO pools (pool, network, address, token, name, created_ts, first_seen, price0, liq0, "
                    "label, early_done, multiple) VALUES (?,?,?,?,?,?,?,?,?,?,1,?)",
                    (pool, "eth", f"0xpool{i:04d}", f"0xtok{i:04d}", f"T{i}", now - 9 * 86400, now - 9 * 86400, 1.0,
                     rnd.choice([5e3, 2e4, 8e4]), lab, 8 if lab == "winner" else 0.1))
        buyers = [f"0xrand{rnd.randint(0, 3000):05d}" for _ in range(25)]
        if (lab == "winner" and i < 9) or (lab == "loser" and i in (50, 51)):
            buyers.append(smart)
        for r, b in enumerate(buyers, 1):
            rt = router if (lab == "winner" and rnd.random() < 0.3) or (lab == "loser" and rnd.random() < 0.08) else None
            con.execute("INSERT OR IGNORE INTO early_buys VALUES (?,?,?,?,?,?,?,?,?)",
                        (pool, "eth", f"0xtok{i:04d}", b, r, now, rnd.choice([30, 300, 2000, 9000]), rt, lab))
    # Prediction markets: cheap late bets are under-priced (planted)
    for m in range(60):
        cid = f"0xm{m}"
        con.execute("INSERT INTO pm_markets VALUES (?,?,?,?,?,?,1)", (cid, f"Q{m}", now, 1e5, 0, "weather"))
        for k in range(40):
            late = rnd.random() < 0.3
            price = rnd.uniform(0.1, 0.3) if late else rnd.uniform(0.05, 0.95)
            win_p = min(0.95, price * 2.2) if late else price
            won = int(rnd.random() < win_p)
            shares = rnd.uniform(50, 3000)
            con.execute("INSERT OR IGNORE INTO pm_pos VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (f"0xw{rnd.randint(0, 400)}", cid, 0 if won else 1, shares, shares * price, price,
                         shares * (1 - price) if won else -shares * price, won, now, 0.5 if late else rnd.uniform(2, 300), "weather"))
    for i in range(14):
        con.execute("INSERT INTO stories VALUES (?,?,?,?,?,?,?,?)",
                    (f"https://example.org/s{i}", "sample", f"Sample story {i}", now - (i % 3) * 86400,
                     json.dumps({"mechanism": "Retroactive airdrop to early testnet users", "window_still_open": "yes"}),
                     "airdrop,retroactive_reward", 5000 + i, 1))
    con.execute("INSERT INTO sources (url, domain, name, status, fmt, score, created, last_checked) VALUES "
                "(?,?,?,?,?,?,?,?)", ("https://example.org/leaderboard.json", "prediction markets",
                                      "Example leaderboard", "active", "json", 0.8, now, now))
    for part, sec, rec in (("chain", 900, 412), ("polymarket", 700, 2400), ("scout", 400, 37), ("stories", 300, 44)):
        con.execute("INSERT INTO health VALUES (?,?,?,?,?)", (now, part, sec, rec, ""))
    an = Analyzer(con, c, FakeLLM())
    an.run()
    print("[demo] patterns found:")
    for k, t, d, s, p, n in sorted(an.found, key=lambda x: -x[3])[:8]:
        print(f"   {k:20s} p={p:.1g}  {t}")
    con.commit()
    return report(sample=True, con=con)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    {"run": run, "report": report, "check": check, "demo": demo}.get(cmd, lambda: print(__doc__))()
