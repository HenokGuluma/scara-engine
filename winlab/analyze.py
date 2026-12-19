"""Turns collected wins into tested patterns, then into plain-language hypotheses.

Every pattern carries its sample size and a p-value, corrected for testing many
things at once (Benjamini–Hochberg), and every comparison is against a control
group (losers, all bettors, older periods) — so "this wallet won a lot" only
becomes a pattern when it is unlikely to be luck or survivorship.
"""
import json
import math
import time
from collections import defaultdict

from winlab import stats


def short(a):
    a = str(a or "")
    return a[:6] + "…" + a[-4:] if len(a) > 14 else a


class Analyzer:
    def __init__(self, con, cfg, llm):
        self.con, self.cfg, self.llm = con, cfg, llm
        self.found = []  # (kind, title, detail, strength, p, n)

    def add(self, kind, title, detail, p, n):
        strength = round(-math.log10(max(p, 1e-12)), 2)
        self.found.append((kind, title, detail, strength, p, n))

    # ── A. on-chain ────────────────────────────────────────────────
    def chain(self):
        pools = {r["pool"]: r["label"] for r in self.con.execute(
            "SELECT pool, label FROM pools WHERE early_done=1 AND label IN ('winner','loser')")}
        W = sum(1 for v in pools.values() if v == "winner")
        L = len(pools) - W
        self.chain_summary = {"labelled": self.con.execute(
            "SELECT COUNT(*) c FROM pools WHERE label IN ('winner','loser','middle')").fetchone()["c"],
            "tracked": self.con.execute("SELECT COUNT(*) c FROM pools").fetchone()["c"],
            "winners_with_buyers": W, "losers_with_buyers": L}
        if W < 3 or L < 3:
            return
        appear = defaultdict(lambda: [0, 0])
        for r in self.con.execute("SELECT pool, buyer FROM early_buys"):
            lab = pools.get(r["pool"])
            if lab:
                appear[r["buyer"]][0 if lab == "winner" else 1] += 1
        N = W + L
        infra = {b for b, (k, j) in appear.items() if N >= 8 and (k + j) / N > 0.25}
        tests = []
        for b, (k, j) in appear.items():
            if b in infra or k < 4:   # need at least 4 winning appearances
                continue
            tests.append((b, k, j, stats.fisher_greater(k, k + j, W, N)))
        adj = stats.bh_adjust([t[3] for t in tests]) if tests else []
        for (b, k, j, p), q in zip(tests, adj):
            if q < 0.01:
                self.add("repeat_early_wallet", f"Wallet {short(b)} bought early in {k} winning tokens vs {j} losers",
                         {"wallet": b, "winners": k, "losers": j, "base_rate": round(W / N, 3), "q": q}, q, k + j)
        # Behaviour: how fast after launch, and through which contract
        buys = self.con.execute("SELECT e.delay_s, e.router, p.label FROM early_buys e JOIN pools p ON p.pool=e.pool "
                                "WHERE p.label IN ('winner','loser')").fetchall()
        n_w = sum(1 for b in buys if b["label"] == "winner")
        n_l = len(buys) - n_w
        feats = []
        for b in buys:
            d = b["delay_s"] if b["delay_s"] is not None else 1e9
            feats.append((b["label"], "speed", stats.bucket(d, [60, 600, 3600, 86400],
                                                                  ["<1 min", "1–10 min", "10–60 min", "1–24 h", ">24 h"])))
            if b["router"] and b["router"] not in infra:
                feats.append((b["label"], "contract", b["router"]))
        self._lift_tests(feats, n_w, n_l, "early-buy behaviour")
        # Pool-level: which launches become winners?
        prow = self.con.execute("SELECT network, liq0, created_ts, label FROM pools WHERE label IN ('winner','loser','middle')").fetchall()
        groups = defaultdict(lambda: [0, 0])
        for r in prow:
            for f in (("network", r["network"]),
                      ("start liquidity", stats.bucket(r["liq0"] or 0, [10000, 50000, 250000], ["<$10k", "$10–50k", "$50–250k", ">$250k"])),
                      ("launch hour UTC", stats.bucket(time.gmtime(r["created_ts"] or 0).tm_hour, [6, 12, 18, 24], ["00–06", "06–12", "12–18", "18–24"]))):
                groups[f][0] += r["label"] == "winner"
                groups[f][1] += 1
        tot_w, tot = sum(r["label"] == "winner" for r in prow), len(prow)
        tests = []
        for (fname, val), (x, n) in groups.items():
            if n >= 20 and tot - n > 0:
                lift, p = stats.two_prop_z(x, n, tot_w - x, tot - n)
                tests.append((fname, val, x, n, lift, p))
        adj = stats.bh_adjust([t[5] for t in tests]) if tests else []
        for (fname, val, x, n, lift, p), q in zip(tests, adj):
            if q < 0.05 and lift > 1.3:
                self.add("launch_feature", f"New tokens with {fname} = {val} became winners {lift:.1f}× more often",
                         {"feature": fname, "value": val, "winners": x, "pools": n, "lift": round(lift, 2)}, q, n)

    def _lift_tests(self, feats, n_w, n_l, label):
        counts = defaultdict(lambda: [0, 0])
        for lab, f, v in feats:
            counts[(f, v)][0 if lab == "winner" else 1] += 1
        tests = []
        for (f, v), (x1, x2) in counts.items():
            if x1 + x2 >= 15:
                lift, p = stats.two_prop_z(x1, n_w, x2, n_l)
                tests.append((f, v, x1, x2, lift, p))
        adj = stats.bh_adjust([t[5] for t in tests]) if tests else []
        for (f, v, x1, x2, lift, p), q in zip(tests, adj):
            if q < 0.05 and lift > 1.3:
                name = f"contract {short(v)}" if f == "contract" else f"buying {v} after launch"
                self.add("early_behaviour", f"Early buyers {name} are {lift:.1f}× more common in winners",
                         {"feature": f, "value": v, "in_winners": x1, "in_losers": x2, "lift": round(lift, 2)}, q, x1 + x2)

    # ── B. prediction markets ──────────────────────────────────────
    def polymarket(self):
        rows = self.con.execute("SELECT * FROM pm_pos").fetchall()
        self.pm_summary = {"positions": len(rows), "markets": self.con.execute(
            "SELECT COUNT(*) c FROM pm_markets WHERE done=1").fetchone()["c"],
            "big_wins": sum(1 for r in rows if (r["profit"] or 0) >= self.cfg["polymarket"]["big_win_usd"])}
        if len(rows) < 50:
            return
        # Edge wallets
        byw = defaultdict(list)
        for r in rows:
            byw[r["wallet"]].append(r)
        tests = []
        for w, ps in byw.items():
            if len(ps) >= self.cfg["polymarket"].get("min_positions_for_edge_test", 8):
                z = stats.poisson_binomial_z(sum(p["won"] for p in ps), [p["avg_price"] for p in ps])
                tests.append((w, ps, z, stats.normal_sf(z)))
        adj = stats.bh_adjust([t[3] for t in tests]) if tests else []
        for (w, ps, z, p), q in zip(tests, adj):
            if q < 0.05 and z > 0:
                wins, mu = sum(x["won"] for x in ps), sum(x["avg_price"] for x in ps)
                cats = defaultdict(int)
                for x in ps:
                    cats[x["category"]] += 1
                self.add("edge_wallet", f"Bettor {short(w)} won {wins} of {len(ps)} markets; the odds implied {mu:.1f}",
                         {"wallet": w, "wins": wins, "bets": len(ps), "expected": round(mu, 2), "z": round(z, 2),
                          "profit": round(sum(x["profit"] for x in ps)), "main_category": max(cats, key=cats.get),
                          "median_hours_before_close": sorted(x["hours_before_close"] for x in ps)[len(ps) // 2]}, q, len(ps))
        # Calibration: do some price × timing cells win more (or less) than prices imply?
        cells = defaultdict(list)
        for r in rows:
            pb = stats.bucket(r["avg_price"], [0.1, 0.3, 0.5, 0.7, 0.9], ["<10¢", "10–30¢", "30–50¢", "50–70¢", "70–90¢", ">90¢"])
            tb = stats.bucket(r["hours_before_close"] or 0, [1, 24, 168], ["<1 h", "1–24 h", "1–7 days", ">7 days"])
            cells[(pb, tb)].append(r)
        tests = []
        for (pb, tb), ps in cells.items():
            if len(ps) >= 30:
                z = stats.poisson_binomial_z(sum(p["won"] for p in ps), [p["avg_price"] for p in ps])
                tests.append((pb, tb, ps, z, stats.normal_sf(abs(z))))
        adj = stats.bh_adjust([t[4] for t in tests]) if tests else []
        for (pb, tb, ps, z, p), q in zip(tests, adj):
            if q < 0.05:
                rate = sum(x["won"] for x in ps) / len(ps)
                implied = sum(x["avg_price"] for x in ps) / len(ps)
                side = "MORE" if z > 0 else "LESS"
                self.add("mispricing", f"Bets at {pb} placed {tb} before close win {side} often than priced "
                         f"({rate:.0%} vs {implied:.0%})", {"price": pb, "timing": tb, "bets": len(ps),
                                                           "win_rate": round(rate, 3), "implied": round(implied, 3)}, q, len(ps))

    # ── C. stories ─────────────────────────────────────────────────
    def stories(self):
        now = time.time()
        recent, base = defaultdict(int), defaultdict(int)
        for r in self.con.execute("SELECT tags, ts FROM stories WHERE ts > ?", (now - 74 * 86400,)):
            for t in filter(None, (r["tags"] or "").split(",")):
                (recent if r["ts"] > now - 14 * 86400 else base)[t] += 1
        for t in set(recent) | set(base):
            if recent[t] >= 3:
                ratio, p = stats.poisson_rate_ratio_p(recent[t], base[t], 14, 60)
                if p < 0.05 and ratio > 1.5:
                    self.add("rising_mechanism", f"Stories about '{t.replace('_', ' ')}' are rising ({recent[t]} in 2 weeks)",
                             {"tag": t, "recent": recent[t], "before": base[t], "ratio": round(ratio, 2) if ratio != float('inf') else None}, p, recent[t] + base[t])
        self.top_stories = [dict(r) for r in self.con.execute(
            "SELECT title, url, source, data, amount FROM stories WHERE ts > ? AND replicable=1 ORDER BY amount DESC LIMIT 6",
            (now - 7 * 86400,))]

    # ── D. scout-registered sources ────────────────────────────────
    def registry(self):
        for s in self.con.execute("SELECT DISTINCT source FROM wins"):
            amts = sorted(r["amount"] for r in self.con.execute("SELECT amount FROM wins WHERE source=?", (s["source"],)))
            if len(amts) < 40:
                continue
            cut = amts[int(0.95 * len(amts))]
            reps = self.con.execute("SELECT actor, COUNT(*) c FROM wins WHERE source=? AND amount>=? AND actor!='' "
                                    "GROUP BY actor HAVING c>=3 ORDER BY c DESC LIMIT 5", (s["source"], cut)).fetchall()
            for r in reps:
                n_actor = self.con.execute("SELECT COUNT(*) c FROM wins WHERE source=? AND actor=?",
                                           (s["source"], r["actor"])).fetchone()["c"]
                p = stats.fisher_greater(r["c"], n_actor, len(amts) - int(0.95 * len(amts)), len(amts))
                if p < 0.01:
                    self.add("repeat_big_winner", f"{short(r['actor'])} has {r['c']} top-5% wins in one source",
                             {"actor": r["actor"], "source": s["source"], "top_wins": r["c"], "all_records": n_actor}, p, n_actor)

    # ── Synthesis ──────────────────────────────────────────────────
    def run(self):
        self.chain_summary, self.pm_summary, self.top_stories = {}, {}, []
        for part in (self.chain, self.polymarket, self.stories, self.registry):
            try:
                part()
            except Exception as e:  # noqa: BLE001
                print(f"[winlab] analysis {part.__name__} failed: {type(e).__name__}")
        now = time.time()
        for kind, title, detail, strength, p, n in self.found:
            self.con.execute("INSERT INTO patterns (ts, kind, title, detail, strength, p_value, n) VALUES (?,?,?,?,?,?,?)",
                             (now, kind, title, json.dumps(detail, default=str), strength, p, n))
        hyps = self.synthesise()
        if hyps:
            self.con.execute("INSERT INTO hypotheses (ts, data) VALUES (?,?)", (now, json.dumps(hyps)))
        return hyps

    def synthesise(self):
        top = sorted(self.found, key=lambda x: -x[3])[:15]
        if not self.llm.available or (not top and not self.top_stories):
            return []
        lines = [f"- [{k}] {t} | n={n} | adjusted p={p:.2g} | {json.dumps(d, default=str)[:300]}" for k, t, d, s, p, n in top]
        stories = [f"- {s['title']} | {(json.loads(s['data'] or '{}') or {}).get('mechanism', '')}" for s in self.top_stories]
        out = self.llm.ask_json(
            "You analyse statistically tested patterns found in other people's big wins. Turn them into at most 4 "
            "hypotheses a small, legal, system-paid player could act on. Be sceptical: consider luck, survivorship, "
            "bots and insiders. Never suggest identifying the people behind wallets, and never suggest illegal "
            "copying of insider or manipulative behaviour. Return JSON: {\"hypotheses\": [{\"title\": \"≤10 words\", "
            "\"pattern_plain\": \"≤40 words\", \"evidence\": \"≤30 words, cite the numbers\", "
            "\"luck_or_edge\": \"likely edge|unclear|likely luck\", \"mechanism\": \"≤40 words\", "
            "\"replicable_legally\": bool, \"how_to_use\": \"≤50 words\", \"related_scara_ground\": \"#1-#7 or new\", "
            "\"cheapest_test\": \"≤40 words\", \"confidence\": number 0-1, "
            "\"verdict\": \"Worth exploring|Watch|Likely noise\"}]}\n\nPATTERNS:\n" + ("\n".join(lines) or "none") +
            "\n\nREPLICABLE STORIES THIS WEEK:\n" + ("\n".join(stories) or "none"),
            max_tokens=2500, tier="smart") or {}
        fraud_terms = ("distinct personal information", "fake identity", "multiple accounts", "kyc", "impersonat", "ssn")
        hyps = []
        for h in (out.get("hypotheses") or [])[:4]:
            if not isinstance(h, dict):
                continue
            blob = f"{h.get('title', '')} {h.get('how_to_use', '')} {h.get('mechanism', '')}".lower()
            if any(ft in blob for ft in fraud_terms):
                h["replicable_legally"] = False
                h["verdict"] = "Likely noise"
            if not h.get("replicable_legally") and h.get("verdict") == "Worth exploring":
                h["verdict"] = "Watch"
            # Match hypothesis text to its own supporting pattern p-value rather than global best_p
            ev_txt = f"{h.get('title', '')} {h.get('evidence', '')}".lower()
            matched_ps = [x[4] for x in top if any(w in ev_txt for w in x[1].lower().split() if len(w) > 4)]
            hyp_p = min(matched_ps) if matched_ps else 1.0
            if hyp_p > 0.01 and h.get("verdict") == "Worth exploring":
                h["verdict"] = "Watch"
            hyps.append(h)
        return hyps
