"""Source Scout — finds NEW places where big wins can be observed, and proves they work.

The hard part of this whole idea is data access, so it is not left to a fixed
list. Every run the scout:
 1. Picks a domain (prediction markets, airdrops, auctions, …) it has explored least.
 2. Asks the LLM to think laterally about where wins in that domain leave public
    traces: leaderboards, ledgers, explorer APIs, regulatory disclosures, court
    and auction records, RSS feeds, open datasets, archived pages, GitHub-hosted
    CSVs. It is shown a catalogue of free public APIs for inspiration, plus every
    URL that already failed, so it doesn't repeat dead ends.
 3. PROBES each proposed URL itself (plain GET, size-limited): does it answer,
    is it JSON/CSV/RSS/table, how many records, are there big numbers,
    timestamps and actor IDs? Hallucinated or locked endpoints die here.
 4. For sources that pass, the LLM writes an extraction recipe (which field is
    the actor, amount, time…). The recipe is TESTED on the live data; only if it
    yields real numeric records is the source registered.
 5. Registered sources are polled every run by a generic collector; sources that
    break 3 times in a row retire themselves. RSS sources feed the story miner.

Safety (code-enforced): GET only, public pages only, no logins or keys, no
bypassing blocks (401/403/429 are respected and recorded), blocked list of
people-search/social/leak sites, and no attempt to link wallets or accounts to
real identities.
"""
import csv
import hashlib
import io
import json
import random
import re
import time
from urllib.parse import urlparse

from core import net
from winlab.collect_stories import _rss

CATALOGUE = "https://raw.githubusercontent.com/public-apis/public-apis/master/README.md"
CAT_SECTIONS = ("Blockchain", "Cryptocurrency", "Finance", "Government", "Open Data", "Sports", "Shopping",
                "Business", "Currency Exchange", "Games & Comics")


def flatten(d, prefix="", depth=0):
    out = {}
    if isinstance(d, dict) and depth < 3:
        for k, v in d.items():
            key = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict):
                out.update(flatten(v, key, depth + 1))
            else:
                out[key] = v
    return out


def _num(v):
    try:
        if isinstance(v, str):
            v = v.replace(",", "").replace("$", "").strip()
        return float(v)
    except (TypeError, ValueError):
        return None


def _time(v):
    import datetime as dt
    n = _num(v)
    if n:
        if n > 1e12:
            return n / 1000
        if 1e9 < n < 5e9:
            return n
    try:
        return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except Exception:  # noqa: BLE001
        return None


def find_records(obj, path="", depth=0):
    """Largest list of dicts anywhere in a JSON document → (path, list)."""
    best = ("", [])
    if isinstance(obj, list) and len([x for x in obj if isinstance(x, dict)]) >= 3:
        best = (path, [x for x in obj if isinstance(x, dict)])
    if depth < 4:
        items = obj.items() if isinstance(obj, dict) else []
        for k, v in items:
            cand = find_records(v, f"{path}.{k}" if path else str(k), depth + 1)
            if len(cand[1]) > len(best[1]):
                best = cand
    return best


def get_path(obj, path):
    for part in [p for p in (path or "").split(".") if p]:
        obj = obj.get(part) if isinstance(obj, dict) else None
    return obj


def html_table(text):
    m = re.search(r"<table.*?</table>", text, flags=re.S | re.I)
    if not m:
        return []
    rows = re.findall(r"<tr.*?</tr>", m.group(0), flags=re.S | re.I)
    cells = [[re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[hd].*?</t[hd]>", r, flags=re.S | re.I)]
             for r in rows]
    cells = [c for c in cells if c]
    if len(cells) < 4:
        return []
    head = cells[0]
    return [dict(zip(head, r)) for r in cells[1:] if len(r) == len(head)]


class Scout:
    def __init__(self, con, cfg, llm, deadline):
        self.con, self.cfg, self.llm = con, cfg, llm
        self.sc = cfg.get("scout") or {}
        self.deadline = deadline
        self.records = 0
        self.problems = []
        self.found = 0
        self.tried = 0

    def left(self):
        return self.deadline - time.time()

    # ── safety ─────────────────────────────────────────────────────
    def allowed(self, url):
        try:
            u = urlparse(url)
        except Exception:  # noqa: BLE001
            return False
        if u.scheme != "https" or not u.netloc or "@" in u.netloc:
            return False
        low = url.lower()
        if any(w in low for w in self.sc.get("blocked_words", [])):
            return False
        if re.search(r"(api[_-]?key|apikey|token|secret|password)=", low):
            return False
        return True

    def fetch(self, url):
        r = net.get(url, timeout=20, tries=1)
        body = r.content[: self.sc.get("max_bytes", 2_000_000)]
        return r.headers.get("content-type", ""), body.decode(r.encoding or "utf-8", errors="replace")

    def parse(self, ctype, text):
        """Return (fmt, records list[dict], json_path)."""
        t = text.lstrip()
        if "json" in ctype or t[:1] in "[{":
            try:
                path, recs = find_records(json.loads(t))
                return "json", [flatten(x) for x in recs[:500]], path
            except json.JSONDecodeError:
                pass
        if "xml" in ctype or t.startswith("<?xml") or "<rss" in t[:500] or "<feed" in t[:500]:
            try:
                items = _rss(t, limit=50)
                if items:
                    return "rss", items, ""
            except ET_ERRORS:
                pass
        if "csv" in ctype or (t.count(",") > 10 and "\n" in t[:2000] and "<" not in t[:200]):
            rows = list(csv.DictReader(io.StringIO(t)))[:500]
            if len(rows) >= 3:
                return "csv", rows, ""
        if "<table" in t.lower():
            rows = html_table(t)
            if rows:
                return "html", rows, ""
        return "unknown", [], ""

    def richness(self, recs):
        if not recs:
            return 0.0
        sample = recs[:50]
        keys = set().union(*[set(r.keys()) for r in sample])
        big = any(any((_num(v) or 0) >= 1000 for v in r.values()) for r in sample)
        has_time = any(any(_time(v) for k, v in r.items() if re.search(r"time|date|ts|created|block", str(k), re.I))
                       for r in sample)
        has_actor = any(re.search(r"wallet|address|user|trader|winner|account|owner|bidder|buyer|from|to|maker|taker",
                                  str(k), re.I) for k in keys)
        return round(min(len(recs), 200) / 200 * 0.4 + 0.3 * big + 0.15 * has_time + 0.15 * has_actor, 3)

    # ── discovery ──────────────────────────────────────────────────
    def catalogue_hints(self):
        cached = self.con.execute("SELECT note FROM sources WHERE url='__catalogue__'").fetchone()
        if cached and cached["note"]:
            lines = json.loads(cached["note"])
        else:
            lines = []
            try:
                md = net.get(CATALOGUE, timeout=20, tries=1).text
                section = ""
                for line in md.splitlines():
                    if line.startswith("### "):
                        section = line[4:].strip()
                    elif line.startswith("| [") and any(section.startswith(s) for s in CAT_SECTIONS):
                        cols = [c.strip() for c in line.strip("|").split("|")]
                        if len(cols) >= 3 and cols[2].strip("` ").lower() == "no":
                            m = re.match(r"\[(.*?)\]\((.*?)\)", cols[0])
                            if m:
                                lines.append(f"{m.group(1)} — {cols[1]} — {m.group(2)}")
                self.con.execute("INSERT OR REPLACE INTO sources (url, status, note, created) VALUES (?,?,?,?)",
                                 ("__catalogue__", "meta", json.dumps(lines), time.time()))
            except Exception as e:  # noqa: BLE001
                self.problems.append(f"catalogue: {net.why(e)}")
        return random.sample(lines, min(35, len(lines)))

    def pick_domain(self):
        counts = {d: 0 for d in self.sc.get("domains", [])}
        for r in self.con.execute("SELECT domain, COUNT(*) c FROM sources WHERE status!='meta' GROUP BY domain"):
            if r["domain"] in counts:
                counts[r["domain"]] = r["c"]
        least = min(counts.values()) if counts else 0
        return random.choice([d for d, c in counts.items() if c == least]) if counts else "prediction markets"

    def run(self):
        if not self.llm.available:
            self.problems.append("no LLM key — scout idle")
            return
        domain = self.pick_domain()
        failed = [r["url"] for r in self.con.execute(
            "SELECT url FROM sources WHERE status='failed' ORDER BY last_checked DESC LIMIT 60")]
        active = [r["url"] for r in self.con.execute("SELECT url FROM sources WHERE status='active' LIMIT 60")]
        hints = self.catalogue_hints()
        out = self.llm.ask_json(
            f"Domain: {domain}.\nGoal: observe REAL large individual wins / profits / payouts in this domain "
            "using FREE, PUBLIC, UNAUTHENTICATED data that a script can fetch with a plain HTTPS GET.\n"
            "Think laterally and deeply — wins leave traces in: public leaderboards and their JSON backends, "
            "blockchain explorer APIs (Blockscout/Etherscan-compatible endpoints that need no key), public "
            "ledgers, regulatory disclosures and filings, court/settlement administrators' distribution "
            "reports, government auction result pages and open-data CSVs, sports/odds archives, award and "
            "prize registries, RSS feeds of announcements, GitHub-hosted CSV/JSON datasets "
            "(raw.githubusercontent.com), and archived copies (web.archive.org/web/2026/…). Prefer endpoints "
            "that return JSON, CSV or RSS. Give exact, complete URLs you are confident exist.\n"
            f"Do NOT propose: anything needing login or an API key, people-search or social profiles, leaked data.\n"
            f"Already working (don't repeat): {active[:30]}\nAlready failed (avoid): {failed[:40]}\n"
            f"Inspiration — free public APIs catalogue (name — description — docs):\n" + "\n".join(hints) +
            f"\n\nReturn JSON: {{\"candidates\": [{{\"name\": str, \"url\": str, \"format\": \"json|csv|rss|html\", "
            "\"record_is\": str, \"win_field\": str, \"why_big_wins_show\": str}}]}} with "
            f"{self.sc.get('candidates_per_run', 8)} candidates.",
            max_tokens=3000, temperature=0.7, tier="smart") or {}
        for c in (out.get("candidates") or [])[: self.sc.get("candidates_per_run", 8)]:
            if self.left() < 30:
                break
            url = str(c.get("url") or "").strip()
            if not url:
                continue
            row = self.con.execute("SELECT status, attempts, last_checked FROM sources WHERE url=?", (url,)).fetchone()
            if row and (row["status"] == "active" or (row["attempts"] or 0) >= 2
                        or time.time() - (row["last_checked"] or 0) < 30 * 86400):
                continue
            self.tried += 1
            self.probe(url, domain, c)

    def probe(self, url, domain, meta):
        now = time.time()

        def fail(reason):
            self.con.execute(
                "INSERT INTO sources (url, domain, name, status, attempts, last_checked, created, note) "
                "VALUES (?,?,?,?,1,?,?,?) ON CONFLICT(url) DO UPDATE SET status='failed', "
                "attempts=attempts+1, last_checked=excluded.last_checked, note=excluded.note",
                (url, domain, meta.get("name"), "failed", now, now, reason))

        if not self.allowed(url):
            return fail("blocked by safety rules")
        try:
            ctype, text = self.fetch(url)
        except Exception as e:  # noqa: BLE001
            return fail(net.why(e))
        fmt, recs, path = self.parse(ctype, text)
        if not recs:
            return fail(f"no records ({fmt})")
        if fmt == "rss":
            self._register(url, domain, meta, "rss", {"records_path": ""}, 0.5, len(recs))
            return
        score = self.richness(recs)
        if score < 0.45:
            return fail(f"too thin (score {score})")
        sample = [{k: (str(v)[:80] if v is not None else None) for k, v in r.items()} for r in recs[:3]]
        mapping = self.llm.ask_json(
            "Write an extraction recipe for these records so each becomes a 'win event'. Use the exact key "
            "names shown. Return JSON: {\"actor\": key|null, \"amount\": key, \"amount_is_usd\": bool, "
            "\"asset\": key|null, \"time\": key|null, \"action\": key|null, \"url\": key|null, "
            "\"what_amount_means\": \"≤15 words\"}\n\nRecords:\n" + json.dumps(sample, default=str)[:5000],
            max_tokens=800) or {}
        mapping["records_path"] = path
        events = self.extract(recs, mapping)
        if len(events) < 3:
            return fail("recipe produced no numeric records")
        self._register(url, domain, meta, fmt, mapping, score, len(recs))
        self.store_events(url, domain, events)

    def _register(self, url, domain, meta, fmt, mapping, score, n):
        now = time.time()
        self.con.execute(
            "INSERT INTO sources (url, domain, name, status, fmt, mapping, score, records_last, attempts, "
            "last_checked, created, note) VALUES (?,?,?,?,?,?,?,?,1,?,?,?) ON CONFLICT(url) DO UPDATE SET "
            "status='active', fmt=excluded.fmt, mapping=excluded.mapping, score=excluded.score, "
            "records_last=excluded.records_last, fails=0, last_checked=excluded.last_checked",
            (url, domain, meta.get("name"), "active", fmt, json.dumps(mapping), score, n, now, now,
             meta.get("why_big_wins_show")))
        self.found += 1

    # ── extraction + polling ───────────────────────────────────────
    @staticmethod
    def extract(recs, m):
        out = []
        for r in recs:
            amt = _num(r.get(m.get("amount"))) if m.get("amount") else None
            if amt is None or amt <= 0:
                continue
            out.append({"actor": str(r.get(m.get("actor")) or "")[:120] if m.get("actor") else "",
                        "asset": str(r.get(m.get("asset")) or "")[:120] if m.get("asset") else "",
                        "action": str(r.get(m.get("action")) or "")[:60] if m.get("action") else "",
                        "amount": amt, "is_usd": 1 if m.get("amount_is_usd") else 0,
                        "ts": _time(r.get(m.get("time"))) if m.get("time") else None,
                        "url": str(r.get(m.get("url")) or "")[:300] if m.get("url") else "",
                        "raw": json.dumps(r, default=str)[:1500]})
        return out

    def store_events(self, url, domain, events):
        for e in events:
            eid = hashlib.sha1(f"{url}|{e['actor']}|{e['asset']}|{e['amount']}|{e['ts']}".encode()).hexdigest()
            self.con.execute("INSERT OR IGNORE INTO wins VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                             (eid, url, domain, e["actor"], e["asset"], e["action"], e["amount"], e["is_usd"],
                              e["ts"] or time.time(), e["url"], e["raw"]))
            self.records += 1

    def poll_registry(self):
        rows = self.con.execute("SELECT * FROM sources WHERE status='active' AND fmt IN ('json','csv','html') "
                                "ORDER BY last_checked ASC").fetchall()
        for s in rows:
            if self.left() < 20:
                break
            try:
                ctype, text = self.fetch(s["url"])
                fmt, recs, _ = self.parse(ctype, text)
                m = json.loads(s["mapping"] or "{}")
                if fmt == "json" and m.get("records_path") is not None:
                    try:
                        raw = get_path(json.loads(text.lstrip()), m["records_path"]) if m["records_path"] else json.loads(text.lstrip())
                        if isinstance(raw, list):
                            recs = [flatten(x) for x in raw if isinstance(x, dict)][:500]
                    except Exception:  # noqa: BLE001
                        pass
                events = self.extract(recs, m)
                if not events:
                    raise ValueError("no records")
                self.store_events(s["url"], s["domain"], events)
                self.con.execute("UPDATE sources SET fails=0, last_checked=?, records_last=? WHERE url=?",
                                 (time.time(), len(events), s["url"]))
            except Exception as e:  # noqa: BLE001
                self.con.execute("UPDATE sources SET fails=fails+1, last_checked=?, note=?, "
                                 "status=CASE WHEN fails+1>=3 THEN 'retired' ELSE status END WHERE url=?",
                                 (time.time(), net.why(e), s["url"]))

    def rss_feeds(self):
        return [{"name": r["name"] or r["url"], "url": r["url"]} for r in
                self.con.execute("SELECT name, url FROM sources WHERE status='active' AND fmt='rss'")]


try:
    from xml.etree.ElementTree import ParseError as ET_ERRORS
except ImportError:  # pragma: no cover
    ET_ERRORS = Exception
