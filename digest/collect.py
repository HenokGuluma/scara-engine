"""Stage 1: read every engine's memory (read-only) and keep only what clears its own bar.

Each engine's encrypted state file is decrypted into a throwaway temp copy, so the
digest can never change or corrupt another engine's memory. Everything is turned
into one common shape:

  {"id", "engine", "title", "summary", "url", "hard": {...numbers the engine measured...},
   "native": "the engine's own verdict", "rank": float, "passed": bool}
"""
import json
import sqlite3
import tempfile
import time
from pathlib import Path

from core import store

ROOT = Path(__file__).resolve().parent.parent
ROOT_PLAIN = ROOT / "work"   # unencrypted copies (local runs); the demo points this elsewhere
_TEMPS = []
ENGINES = {"scara": "state", "forge": "forge", "winlab": "winlab", "probe": "probe"}
LABEL = {"scara": "SCARA scanner", "forge": "Idea Forge", "winlab": "Win Lab", "probe": "Atlas & Siege"}


def open_ro(engine):
    """Read-only private copy of an engine's database, or None if unavailable."""
    name = ENGINES[engine]
    enc, plain = ROOT / "state" / f"{name}.db.enc", ROOT_PLAIN / f"{name}.db"
    f = store._fernet()
    try:
        if f and enc.exists():
            data = f.decrypt(enc.read_bytes())
        elif plain.exists():          # local runs / demo without a passphrase
            data = plain.read_bytes()
        else:
            return None
        tmp = tempfile.NamedTemporaryFile(suffix=f"_{name}.db", delete=False)
        tmp.write(data)
        tmp.close()
        _TEMPS.append(tmp.name)
        con = sqlite3.connect(tmp.name)
        con.row_factory = sqlite3.Row
        return con
    except Exception as e:  # noqa: BLE001 — wrong passphrase, corrupt file…
        print(f"[digest] could not open {engine} memory: {type(e).__name__}")
        return None


def cleanup():
    """Delete the decrypted temp copies."""
    while _TEMPS:
        Path(_TEMPS.pop()).unlink(missing_ok=True)


def _j(s, default=None):
    try:
        return json.loads(s) if s else default
    except (TypeError, ValueError):
        return default


def _f(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _pick(items, cfg_e):
    """Engine's own bar: passed items ranked; if none passed, keep its single best (flagged)."""
    items.sort(key=lambda x: -x["rank"])
    passed = [i for i in items if i["passed"]][: cfg_e.get("max_to_judge", 3)]
    if passed:
        return passed
    return [dict(items[0], below_bar=True)] if items else []


# ── SCARA scanner ──────────────────────────────────────────────────────
def scara(con, since, c):
    rows = con.execute("SELECT * FROM candidates WHERE last_seen>=?", (since,)).fetchall()
    out = []
    for r in rows:
        r = dict(r)
        v = _f(r["value_usd"])
        hard = {"plugin": r["plugin"], "value_usd": v, "cost_usd": _f(r["cost_usd"]),
                "claimability": r["claimability"], "awareness": r["awareness"], "status": r["status"],
                "deadline": r["deadline"], "private": bool(r["private"])}
        # Grounds #4 and #5 store 0.1% of the pool/prize as "value"; the whole pool caps any payoff.
        if r["plugin"] in ("p4", "p5"):
            hard["pool_usd_cap"] = v * 1000
        out.append({"id": r["id"], "engine": "scara", "title": r["title"], "summary": r["summary"],
                    "url": r["url"], "hard": hard, "native": f"score {r['score']:,.1f}",
                    "rank": _f(r["score"]), "passed": _f(r["score"]) >= c.get("min_score", 10)})
    return out


def scara_quick_wins(con, since):
    """Small but verified money you can claim now (ground #3) — one line in the report."""
    rows = con.execute("SELECT title, value_usd FROM candidates WHERE plugin='p3' AND status='verified' "
                       "AND last_seen>=? ORDER BY value_usd DESC", (since,)).fetchall()
    return [dict(r) for r in rows]


# ── Idea Forge ─────────────────────────────────────────────────────────
def forge(con, since, c):
    day = time.strftime("%Y-%m-%d", time.gmtime(since))
    rows = con.execute("SELECT id, day, name, one_liner, final, winner, data FROM ideas "
                       "WHERE day>=? AND final IS NOT NULL", (day,)).fetchall()
    seen, out = set(), []
    for r in sorted(rows, key=lambda x: -_f(x["final"])):
        key = r["name"].strip().lower()
        if key in seen:
            continue
        seen.add(key)
        d = _j(r["data"], {})
        p = d.get("panel") or {}
        eco = p.get("economics") or {}
        verdict = str(p.get("verdict") or "").lower()
        hard = {"start_capital_usd": eco.get("start_capital_usd", d.get("start_capital_usd")),
                "monthly_at_small_scale_usd": eco.get("monthly_at_small_scale_usd"),
                "capacity_usd": eco.get("capacity_usd"), "already_exploited_0_10": p.get("already_exploited"),
                "legal_risk": p.get("legal_risk") or d.get("legal_risk"),
                "public_attention": (d.get("attention") or {}).get("level"),
                "was_daily_winner": bool(r["winner"])}
        summary = " ".join(x for x in [d.get("one_liner"), f"Mechanism: {d.get('mechanism')}" if d.get("mechanism") else "",
                                        f"Skeptic: {p.get('skeptic')}" if p.get("skeptic") else "",
                                        f"Cheapest test: {p.get('cheapest_test')}" if p.get("cheapest_test") else ""] if x)
        ok = (verdict in c.get("verdicts", ["pursue", "test_first"]) and str(hard["legal_risk"]).lower() != "high")
        out.append({"id": f"forge:{r['id']}", "engine": "forge", "title": r["name"], "summary": summary,
                    "url": "", "hard": hard, "native": f"panel verdict: {verdict or 'n/a'}",
                    "rank": _f(r["final"]), "passed": ok})
    return out


# ── Win Lab ────────────────────────────────────────────────────────────
def winlab(con, since, c):
    seen, out = set(), []
    for r in con.execute("SELECT ts, data FROM hypotheses WHERE ts>=? ORDER BY ts DESC", (since,)):
        for h in _j(r["data"], []) or []:
            if not isinstance(h, dict) or not h.get("title"):
                continue
            key = h["title"].strip().lower()
            if key in seen:
                continue
            seen.add(key)
            conf = _f(h.get("confidence"))
            ok = (h.get("verdict") in c.get("verdicts", ["Worth exploring", "Watch"])
                  and h.get("replicable_legally") is True and conf >= c.get("min_confidence", 0.5)
                  and str(h.get("luck_or_edge", "")).lower() != "likely luck")
            summary = " ".join(str(x) for x in [h.get("pattern_plain"), f"Evidence: {h.get('evidence')}",
                                                 f"How to use: {h.get('how_to_use')}"] if x)
            out.append({"id": f"winlab:{key[:60]}", "engine": "winlab", "title": h["title"], "summary": summary,
                        "url": "", "hard": {"evidence": h.get("evidence"), "luck_or_edge": h.get("luck_or_edge"),
                                            "confidence": conf, "replicable_legally": h.get("replicable_legally")},
                        "native": h.get("verdict") or "n/a",
                        "rank": conf + (1.0 if h.get("verdict") == "Worth exploring" else 0), "passed": ok})
    return out


# ── Atlas & Siege probe ────────────────────────────────────────────────
def probe(con, since, c):
    rows = con.execute(
        "SELECT t.*, s.name AS sys_name, s.region, s.pool_size_usd, s.access_from_ethiopia, s.access_score "
        "FROM siege_trials t LEFT JOIN atlas_systems s ON s.id=t.system_id WHERE t.ts>=?", (since,)).fetchall()
    out = []
    for r in rows:
        r = dict(r)
        comp, surv = _f(r["compounded_500_to_usd"]), _f(r["survival_rate"])
        gate = bool(r["passed_code_gate"])
        hard = {"system": r.get("sys_name"), "region": r.get("region"), "pool_size_usd": r.get("pool_size_usd"),
                "code_gate_passed": gate, "compounded_500_to_usd_18mo": comp, "survival_rate": surv,
                "sharpe_deflated": r["sharpe_deflated"], "capacity_usd": r["capacity_ceiling_usd"],
                "net_edge_after_friction_pct": r["net_edge_after_friction_pct"],
                "access_from_ethiopia": r.get("access_from_ethiopia"), "critic": r["critic_verdict"]}
        ok = gate or (comp >= c.get("min_compounded_usd", 5000) and surv >= c.get("min_survival", 0.6))
        out.append({"id": f"probe:{r['id']}", "engine": "probe",
                    "title": f"{r['hypothesis_title']} — {r.get('sys_name') or 'unknown system'}",
                    "summary": f"{r['inverted_assumption']} Mechanism: {r['mechanism_code_spec']} "
                               f"Critic: {r['critic_notes']}",
                    "url": "", "hard": hard, "native": r["critic_verdict"] or ("gate passed" if gate else "gate failed"),
                    "rank": (10 if gate else 0) + min(comp, 1e7) / 1e6 + surv, "passed": ok})
    return out


# ── Health: is every engine actually running? ──────────────────────────
def health(cons, since):
    h = {}
    days = lambda xs: len({time.strftime("%Y-%m-%d", time.gmtime(t)) for t in xs})  # noqa: E731
    c = cons.get("scara")
    if c:
        runs = c.execute("SELECT ts, error FROM runs WHERE ts>=?", (since,)).fetchall()
        errs = sum(1 for r in runs if r["error"])
        h["scara"] = f"{days([r['ts'] for r in runs])}/7 days ran · {len(runs)} ground-runs · {errs} with problems"
    c = cons.get("forge")
    if c:
        r = c.execute("SELECT COUNT(DISTINCT day) d, COUNT(*) n FROM ideas WHERE day>=?",
                      (time.strftime("%Y-%m-%d", time.gmtime(since)),)).fetchone()
        h["forge"] = f"{r['d']}/7 days ran · {r['n']:,} ideas generated"
    c = cons.get("winlab")
    if c:
        rows = c.execute("SELECT ts, problems FROM health WHERE ts>=?", (since,)).fetchall()
        probs = sum(1 for r in rows if r["problems"])
        nh = c.execute("SELECT COUNT(*) n FROM hypotheses WHERE ts>=?", (since,)).fetchone()["n"]
        h["winlab"] = f"{days([r['ts'] for r in rows])}/7 days ran · {nh} analysis runs · {probs} parts with problems"
    c = cons.get("probe")
    if c:
        rows = c.execute("SELECT ts, trials_run FROM siege_trials WHERE ts>=?", (since,)).fetchall()
        h["probe"] = (f"{days([r['ts'] for r in rows])}/7 days ran · {len(rows)} hypotheses · "
                      f"{sum(int(r['trials_run'] or 0) for r in rows):,} simulated steps")
    for e in ENGINES:
        h.setdefault(e, "NO DATA — memory missing or unreadable (check STATE_PASSPHRASE / the workflow)")
    return h


def collect(cfg):
    since = time.time() - cfg.get("days", 7) * 86400
    cons = {e: open_ro(e) for e in ENGINES}
    cons = {e: c for e, c in cons.items() if c is not None}
    readers = {"scara": scara, "forge": forge, "winlab": winlab, "probe": probe}
    total, shortlist, funnel = {}, [], {}
    for e, fn in readers.items():
        items = []
        if e in cons:
            try:
                items = fn(cons[e], since, cfg["engines"].get(e, {}))
            except sqlite3.Error as ex:
                print(f"[digest] {e}: {type(ex).__name__}")
        total[e] = items
        picked = _pick(items, cfg["engines"].get(e, {}))
        funnel[e] = {"seen": len(items), "passed": sum(1 for i in items if i["passed"]), "judged": len(picked)}
        shortlist += picked
    quick = scara_quick_wins(cons["scara"], since) if "scara" in cons else []
    hl = health(cons, since)
    for c in cons.values():
        c.close()
    cleanup()
    return {"shortlist": shortlist, "funnel": funnel, "health": hl, "quick_wins": quick, "since": since}
