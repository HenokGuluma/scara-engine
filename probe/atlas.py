"""Atlas: Global Non-US System Scout & Selector.

Discovers non-US markets, auctions, exchanges, grants, and rule-based pools
using free search/crawl APIs (Tavily + Firecrawl within strict credit caps) plus
seeded global systems, scores Potential vs. Ethiopian-resident Accessibility,
and locks onto the highest-leverage target for Siege's deep code sandbox.
"""
import datetime as dt
import hashlib
import json
import os
import re
import time

from core import net


class AtlasScout:
    def __init__(self, con, cfg, llm):
        self.con = con
        self.cfg = cfg
        self.llm = llm
        self.problems = []
        self.discovered = 0

    def seed(self):
        now = time.time()
        for s in self.cfg.get("seed_systems") or []:
            pot = float(s.get("potential_score", 5.0))
            acc = float(s.get("access_score", 5.0))
            comb = round(pot * 0.65 + acc * 0.35, 3)
            self.con.execute(
                """INSERT OR IGNORE INTO atlas_systems
                (id, name, region, category, pool_size_usd, rule_summary, data_urls,
                 access_from_ethiopia, access_score, potential_score, combined_score, created, raw_json)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    s["id"], s["name"], s.get("region", "Non-US"), s.get("category", "General"),
                    float(s.get("pool_size_usd", 0)), s.get("rule_summary", ""),
                    json.dumps(s.get("data_urls") or []), s.get("access_from_ethiopia", ""),
                    acc, pot, comb, now, json.dumps(s),
                ),
            )

    def _credit_ok(self, service, cap_key):
        month = dt.date.today().strftime("%Y-%m")
        day_cap = int(self.cfg.get(cap_key, 15))
        # Keep monthly usage under 850/1000 free credits so free tier never breaks
        r = self.con.execute("SELECT used FROM api_credits WHERE month=? AND service=?", (month, service)).fetchone()
        used = r["used"] if r else 0
        if used >= 850:
            return False
        today_key = f"{service}_day_{dt.date.today().isoformat()}"
        dr = self.con.execute("SELECT used FROM api_credits WHERE month=? AND service=?", (month, today_key)).fetchone()
        if (dr["used"] if dr else 0) >= day_cap:
            return False
        return True

    def _bump_credit(self, service, n=1):
        month = dt.date.today().strftime("%Y-%m")
        today_key = f"{service}_day_{dt.date.today().isoformat()}"
        for svc in (service, today_key):
            self.con.execute(
                "INSERT INTO api_credits VALUES (?,?,?) ON CONFLICT(month,service) DO UPDATE SET used=used+?",
                (month, svc, n, n),
            )

    def _tavily_search(self, query):
        key = os.environ.get("TAVILY_API_KEY", "")
        if not key or not self._credit_ok("tavily", "tavily_daily_credit_cap"):
            return []
        try:
            out = net.post_json(
                "https://api.tavily.com/search",
                {"api_key": key, "query": query, "search_depth": "basic", "max_results": 5},
                timeout=25, tries=2,
            )
            self._bump_credit("tavily", 1)
            return out.get("results") or []
        except Exception as e:  # noqa: BLE001
            self.problems.append(f"tavily: {net.why(e)}")
            return []

    def _firecrawl_scrape(self, url):
        key = os.environ.get("FIRECRAWL_API_KEY", "")
        if not key or not self._credit_ok("firecrawl", "firecrawl_daily_credit_cap"):
            return ""
        try:
            out = net.post_json(
                "https://api.firecrawl.dev/v1/scrape",
                {"url": url, "formats": ["markdown"], "onlyMainContent": True},
                headers={"Authorization": f"Bearer {key}"},
                timeout=30, tries=2,
            )
            self._bump_credit("firecrawl", 1)
            return ((out.get("data") or {}).get("markdown") or "")[:4000]
        except Exception as e:  # noqa: BLE001
            self.problems.append(f"firecrawl: {net.why(e)}")
            return ""

    def discover(self, deadline):
        self.seed()
        if not self.llm.available:
            return
        cats = self.cfg.get("target_categories") or []
        if not cats:
            return
        # Rotate category by day of year so scouting spans non-US regions systematically
        idx = dt.date.today().toordinal() % len(cats)
        cat = cats[idx]

        # Ask LLM for targeted non-US search queries on this category
        q_out = self.llm.ask_json(
            f"Generate 3 concise web search queries to find non-US financial exchanges, auctions, "
            f"odds books, grant/prize pools, or rule-governed market mechanisms in category '{cat['name']}' "
            f"({cat['region']}). Focus on public rulebooks, fee schedules, APIs, and settlement/auction mechanics. "
            'Return JSON: {"queries": ["..."]}',
            max_tokens=600, tier="fast",
        ) or {}
        queries = (q_out.get("queries") or [])[:3]

        snippets = []
        for q in queries:
            if time.time() > deadline - 20:
                break
            for r in self._tavily_search(q):
                snippets.append({
                    "title": r.get("title", ""),
                    "url": r.get("url", ""),
                    "content": (r.get("content") or "")[:700],
                })

        # Optionally scrape the top 1 URL with Firecrawl for deeper rule details
        if snippets and time.time() < deadline - 25:
            top_url = snippets[0].get("url", "")
            if top_url.startswith("http"):
                md = self._firecrawl_scrape(top_url)
                if md:
                    snippets[0]["full_excerpt"] = md[:2000]

        if not snippets:
            # Synthesize structured candidate mechanisms from category specification if web keys aren't set
            snippets = [{"category": cat["name"], "region": cat["region"], "examples": cat["examples"], "focus": cat["focus"]}]

        cand_out = self.llm.ask_json(
            "You are Atlas, a global non-US system scout. From the material below, extract up to 3 concrete "
            "non-US systems or rule-governed pools worth deep mathematical probing. Evaluate against a $500 "
            "starting capital and multi-million scale yardstick, and note access realities for an Ethiopian resident.\n"
            'Return JSON: {"systems": [{"name": str, "region": str, "pool_size_usd": number, '
            '"rule_summary": "≤60 words on exact pricing/auction/settlement mechanics", '
            '"data_urls": [str], "access_from_ethiopia": "≤40 words", '
            '"access_score": number 1-10, "potential_score": number 1-10}]}\n\n'
            f"CATEGORY: {json.dumps(cat)}\nMATERIAL: {json.dumps(snippets)[:6500]}",
            max_tokens=1800, tier="smart",
        ) or {}

        now = time.time()
        for s in (cand_out.get("systems") or [])[:3]:
            if not isinstance(s, dict) or not s.get("name"):
                continue
            sid = hashlib.sha256(s["name"].strip().lower().encode()).hexdigest()[:14]
            pot = max(1.0, min(10.0, float(s.get("potential_score") or 5.0)))
            acc = max(1.0, min(10.0, float(s.get("access_score") or 5.0)))
            comb = round(pot * 0.65 + acc * 0.35, 3)
            cur = self.con.execute("SELECT id FROM atlas_systems WHERE id=?", (sid,)).fetchone()
            if not cur:
                self.discovered += 1
            self.con.execute(
                """INSERT OR REPLACE INTO atlas_systems
                (id, name, region, category, pool_size_usd, rule_summary, data_urls,
                 access_from_ethiopia, access_score, potential_score, combined_score,
                 probes_done, last_probed, created, raw_json)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,
                  COALESCE((SELECT probes_done FROM atlas_systems WHERE id=?), 0),
                  COALESCE((SELECT last_probed FROM atlas_systems WHERE id=?), 0),
                  COALESCE((SELECT created FROM atlas_systems WHERE id=?), ?), ?)""",
                (
                    sid, s["name"], s.get("region", cat["region"]), cat["name"],
                    float(s.get("pool_size_usd") or 0), s.get("rule_summary", ""),
                    json.dumps(s.get("data_urls") or []), s.get("access_from_ethiopia", ""),
                    acc, pot, comb, sid, sid, sid, now, json.dumps(s),
                ),
            )

    def select_target(self):
        """Pick the highest-scoring non-US system that hasn't been over-probed recently."""
        row = self.con.execute(
            """SELECT * FROM atlas_systems
               ORDER BY (combined_score - probes_done * 0.35) DESC, last_probed ASC
               LIMIT 1"""
        ).fetchone()
        return dict(row) if row else None
