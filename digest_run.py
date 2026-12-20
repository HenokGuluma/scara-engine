"""SCARA Weekly Digest — one 2-page PDF per week across all engines.

  python digest_run.py run      collect the week, filter, judge, send the PDF (Sundays)
  python digest_run.py check    check keys, read every engine's memory, send a Telegram test
  python digest_run.py demo     offline run on planted sample data with a fake AI → sample PDF

Pipeline (most findings die early — that is the point):
  1. each engine's own bar             (digest/collect.py)
  2. AI judge fills a fixed form       (digest/judge.py)
  3. code caps it with measured data and applies every millions-tier rule
  4. adversarial second opinion for anything still standing
"""
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import notify, store  # noqa: E402
from core.llm import LLM  # noqa: E402
from digest import collect as C  # noqa: E402
from digest import judge as J  # noqa: E402
from digest import pdf  # noqa: E402

ROOT = Path(__file__).resolve().parent
SCHEMA = "CREATE TABLE IF NOT EXISTS reported (id TEXT PRIMARY KEY, week TEXT, title TEXT, tier TEXT, ts REAL);"


def cfg():
    return yaml.safe_load((ROOT / "digest_config.yaml").read_text(encoding="utf-8"))


def open_db(name="digest"):
    store.configure(name)
    con = store.load()
    con.executescript(SCHEMA)
    return con


def overview(llm, d):
    """One plain paragraph on the week; falls back to a code-written one."""
    f = d["funnel_total"]
    base = (f"{f['seen']:,} findings came in from the four engines; {f['passed']:,} cleared their own bar and "
            f"{f['judged']} were judged in depth. {len(d['strong'])} {'is' if len(d['strong']) == 1 else 'are'} worth "
            f"keeping an eye on and {len(d['worthy'])} met every rule for the millions tier.")
    if not llm.available or not d["judged"]:
        return base
    facts = [{"title": x["title"], "engine": x["engine"], "ceiling_usd": x["judge"].get("ceiling_usd"),
              "verdict": x["judge"].get("verdict"), "worthy": x["worthy"], "fails": x["fails"][:3]} for x in d["judged"]]
    out = llm.ask_json(
        f"PERSON:\n{d['profile']}\n\nThis week's judged opportunities (already filtered from {f['seen']:,} raw "
        f"findings): {json.dumps(facts, default=str)}\n\nWrite the overall assessment of the week for this person: "
        "what themes showed up, whether anything is genuinely worth their time, and what (if anything) they should "
        'do this week. Be candid and specific; no hype. Return JSON: {"overview": "≤90 words"}',
        max_tokens=700, tier="smart", system=J.JUDGE_SYSTEM) or {}
    return f"{base} {out['overview']}" if out.get("overview") else base


def run(sample=False, llm=None, critic=None):
    c = cfg()
    con = open_db("digest_demo" if sample else "digest")
    llm = llm or LLM(con, c["llm_providers"])
    critic = critic or LLM(con, list(reversed(c["llm_providers"])))
    t0 = time.time()
    got = C.collect(c)
    print("[digest] funnel:", got["funnel"])                    # public logs: counts only
    judged = J.judge_all(got["shortlist"], llm, critic, c)
    worthy, strong, best = J.tiers(judged, c)

    week = dt.date.today().isocalendar()
    wk = f"{week[0]}-W{week[1]:02d}"
    before = {r["id"] for r in con.execute("SELECT id FROM reported WHERE tier='worthy' AND week!=?", (wk,))}
    repeat = [x["title"] for x in worthy if x["id"] in before]
    worthy = [x for x in worthy if x["id"] not in before]
    if best and best["id"] in before:
        best = next((x for x in judged if x["id"] not in before), best)

    ft = {k: sum(f[k] for f in got["funnel"].values()) for k in ("seen", "passed", "judged")}
    d = {"since": dt.date.fromtimestamp(got["since"]), "until": dt.date.today(), "funnel": got["funnel"],
         "funnel_total": ft, "health": got["health"], "quick_wins": got["quick_wins"], "judged": judged,
         "worthy": worthy, "strong": strong, "best": best, "repeat": repeat, "profile": c["profile"],
         "rules": c["worthy"]}
    d["overview"] = overview(llm, d)

    out = ROOT / "work" / f"WeeklyDigest_{dt.date.today():%Y-%m-%d}{'_SAMPLE' if sample else ''}.pdf"
    out.parent.mkdir(exist_ok=True)
    pages = pdf.build(str(out), d, sample=sample)
    for x in worthy + strong:
        con.execute("INSERT OR IGNORE INTO reported VALUES (?,?,?,?,?)",
                    (x["id"], wk, x["title"][:200], "worthy" if x["worthy"] else "strong", time.time()))
    if not sample:
        store.save(con)
        head = (f"🏆 {len(worthy)} worth pursuing: {worthy[0]['title'][:90]}" if worthy else
                f"Best this week: {best['title'][:90]}" if best else "Nothing came in this week — see engine health")
        notify.send(str(out), f"📊 SCARA weekly digest — {d['since']:%d %b}–{d['until']:%d %b}\n{head}\n"
                              f"{ft['seen']:,} findings → {len(strong)} strong → {len(worthy)} millions-tier",
                    force=True)
    print(f"[digest] {ft['seen']} findings → {len(judged)} judged → {len(strong)} strong → {len(worthy)} worthy; "
          f"{pages} pages; LLM calls {llm.calls + critic.calls}; {time.time() - t0:.0f}s")
    return out, d


def check():
    c = cfg()
    print("LLM keys:", ", ".join(p["key_env"] for p in c["llm_providers"] if os.environ.get(p["key_env"])) or "NONE")
    print("State passphrase:", "set" if os.environ.get("STATE_PASSPHRASE") else "MISSING")
    print("Engine messages:", c.get("engine_messages"))
    for e in C.ENGINES:
        con = C.open_ro(e)
        print(f"Memory {C.LABEL[e]}:", "readable" if con else "NOT readable")
        if con:
            con.close()
    C.cleanup()
    ok = notify.ping("✅ SCARA weekly digest is connected. Your 2-page summary arrives every Sunday evening.", force=True)
    print("Telegram test:", "sent" if ok else "not sent (check TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID)")


# ── Offline demo: planted data in every engine + a fake AI ─────────────
class FakeLLM:
    available, providers = True, ["fake"]

    def __init__(self):
        self.calls = 0

    def ask_json(self, prompt, **kw):
        self.calls += 1
        import re
        m = re.search(r"^OPPORTUNITY: (.*)$", prompt, flags=re.M)
        title = m.group(1) if m else ""
        if '"overview"' in prompt:
            return {"overview": "One probe result stands out: a code-verified edge with room to scale, though it "
                                "needs a broker that accepts Ethiopian residents. Everything else is either small "
                                "or unproven. This week: open the brokerage account inquiry and paper-trade it."}
        if '"agree"' in prompt:
            return {"agree": True, "fatal_flaw": "Execution depends on one broker; if onboarding fails, it's dead.",
                    "realistic_ceiling_usd": 1_400_000}
        if title.startswith("Closing-auction"):
            return {"ceiling_usd": 2_500_000, "ceiling_reasoning": "~$1.2M deployable × ~1% net per cycle × ~8 cycles/mo, "
                    "after ramp-up from $500", "start_capital_usd": 500, "time_to_first_dollar": "4–8 weeks",
                    "needs_selling": False, "human_contact": "low", "automatable": 8, "ethiopia_access": "with_effort",
                    "access_note": "Needs an offshore broker with JSE access that onboards Ethiopian residents.",
                    "legal_risk": "low", "crowding": 4, "confidence": 0.62, "verdict": "test_first",
                    "opinion": "This is the only result this week with code-verified edge AND room to reach seven figures. "
                               "The weak link is access, not the maths. Worth a careful, paper-traded test.",
                    "first_step": "Paper-trade 20 closing auctions with recorded order-book snapshots.",
                    "kill_if": "Paper edge below 0.5% per cycle after fees."}
        if title.startswith("Testnet"):
            return {"ceiling_usd": 60_000, "ceiling_reasoning": "~10 programs/yr × ~$3–6k for one genuine wallet",
                    "start_capital_usd": 30, "time_to_first_dollar": "2–6 months", "needs_selling": False,
                    "human_contact": "none", "automatable": 7, "ethiopia_access": "feasible", "legal_risk": "low",
                    "crowding": 8, "confidence": 0.6, "verdict": "test_first",
                    "opinion": "Real money but capped well below the target and increasingly crowded. Fine as a side bot."}
        if title.startswith("Late bets"):
            return {"ceiling_usd": 180_000, "start_capital_usd": 300, "time_to_first_dollar": "1 week",
                    "needs_selling": False, "human_contact": "none", "automatable": 9, "ethiopia_access": "with_effort",
                    "legal_risk": "medium", "crowding": 6, "confidence": 0.5, "verdict": "watch",
                    "opinion": "Statistically interesting, but market access from Ethiopia is grey and the edge "
                               "per bet is thin. Keep collecting evidence."}
        return {"ceiling_usd": 4_000, "start_capital_usd": 0, "needs_selling": False, "human_contact": "none",
                "automatable": 6, "ethiopia_access": "feasible", "legal_risk": "low", "confidence": 0.5,
                "verdict": "drop", "opinion": "Too small to matter."}


def _plant(work):
    """Write small engine databases with known contents into work/digest_demo/."""
    import sqlite3
    from probe.db import SCHEMA as PROBE
    from winlab.db import SCHEMA as WINLAB
    from forge_run import SCHEMA as FORGE
    now, day = time.time(), dt.date.today().isoformat()
    work.mkdir(parents=True, exist_ok=True)
    for f in work.glob("*.db"):
        f.unlink()
    s = sqlite3.connect(work / "state.db")
    s.executescript(store.SCHEMA)
    for i, (pl, t, v, sc) in enumerate([("p4", "Liquidity incentives for new stable pool", 400, 384.0),
                                        ("p1", "FeeVault harvest() callable by anyone", 38, 25.1),
                                        ("p6", "Rule change: odd-lot tender priority", 40, 3.2),
                                        ("p3", "Unclaimed ARB rewards ≈ $212", 212, 300.0)]):
        s.execute("INSERT INTO candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (f"{pl}:d{i}", pl, t, "sample", "https://example.org", v, 0, 0.5, 0.2, 0, None,
                   "verified" if pl == "p3" else "needs_review", 0, sc, now, now, "{}"))
    for k in range(20):
        s.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)", (now - k * 21600, f"p{k % 7 + 1}", 300, 40, 1, ""))
    s.commit()
    f = sqlite3.connect(work / "forge.db")
    f.executescript(FORGE)
    for i, (n, verdict, fin) in enumerate([("Testnet early-entry radar", "test_first", 7.9),
                                           ("Odd-lot rebate sweeper", "no", 6.1)]):
        f.execute("INSERT INTO ideas (day, name, one_liner, op, quick, final, winner, data) VALUES (?,?,?,?,?,?,?,?)",
                  (day, n, "sample", "combinator", 6, fin, int(i == 0), json.dumps(
                      {"one_liner": n, "panel": {"verdict": verdict, "legal_risk": "low",
                                                 "economics": {"start_capital_usd": 30, "capacity_usd": 5000}}})))
    f.commit()
    w = sqlite3.connect(work / "winlab.db")
    w.executescript(WINLAB)
    w.execute("INSERT INTO hypotheses (ts, data) VALUES (?,?)", (now, json.dumps([
        {"title": "Late bets on scheduled data win too often", "pattern_plain": "sample", "evidence": "z=3.4, n=212",
         "luck_or_edge": "likely edge", "replicable_legally": True, "confidence": 0.7, "verdict": "Watch"}])))
    w.execute("INSERT INTO health VALUES (?,?,?,?,?)", (now, "chain", 600, 120, ""))
    w.commit()
    p = sqlite3.connect(work / "probe.db")
    p.executescript(PROBE)
    p.execute("INSERT INTO atlas_systems (id, name, region, pool_size_usd, access_from_ethiopia, access_score) "
              "VALUES ('jse','JSE closing auction','Africa',4e9,'offshore broker',5)")
    p.execute("INSERT INTO siege_trials VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              ("t1", "jse", day, "Closing-auction band split", "Clearing is linear to the band", "Stagger tranches",
               1_800_000, 1.4, 0.9, 1.6, 1_200_000, 41_000, 0.81, 1, "Worth Pursuing: Yes", "sample", "{}", now))
    p.commit()
    for con in (s, f, w, p):
        con.close()


def demo():
    os.environ.pop("STATE_PASSPHRASE", None)
    demo_dir = ROOT / "work" / "digest_demo"
    _plant(demo_dir)
    C.ROOT_PLAIN = demo_dir
    (ROOT / "work" / "digest_demo.db").unlink(missing_ok=True)
    out, d = run(sample=True, llm=FakeLLM(), critic=FakeLLM())
    print("Sample digest:", out)
    return out, d


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    {"run": run, "check": check, "demo": demo}.get(cmd, lambda: print(__doc__))()
