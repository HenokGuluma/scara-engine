"""Stories of big wins: first-hand posts, exploit post-mortems, enforcement actions.

Enforcement actions and exploit post-mortems are deliberately included: they
describe gaps that really paid out (often illegally). The point is to learn
which SYSTEM WEAKNESS existed, and look for legal, system-paid neighbours of it.
Every story is tagged with a fixed mechanism vocabulary so trends can be counted.
"""
import json
import re
import time
import xml.etree.ElementTree as ET

from core import net

TAGS = ["airdrop", "retroactive_reward", "launch_incentive", "arbitrage", "mispricing", "information_latency",
        "early_entry", "mev_keeper", "liquidation", "bug_bounty", "whitehat_rescue", "exploit_illegal",
        "insider_illegal", "market_manipulation_illegal", "refund_rebate", "promo_bonus", "prediction_market",
        "sports_betting", "domain_names", "auction_surplus", "settlement_claim", "regulatory_window",
        "unclaimed_funds", "yield_farming", "nft", "other"]


def _rss(xml_text, limit=30):
    out = []
    root = ET.fromstring(xml_text.encode() if isinstance(xml_text, str) else xml_text)
    for it in root.iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        get = {c.tag.split("}")[-1]: c for c in it}
        title = (get.get("title").text if get.get("title") is not None else "") or ""
        link_el = get.get("link")
        link = ((link_el.text or link_el.attrib.get("href", "")) if link_el is not None else "").strip()
        body_el = get.get("description") or get.get("summary") or get.get("content")
        body = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", (body_el.text or "") if body_el is not None else ""))
        if link:
            out.append({"title": title.strip(), "url": link, "body": body[:1500]})
        if len(out) >= limit:
            break
    return out


class StoryMiner:
    def __init__(self, con, cfg, llm, deadline, extra_feeds=()):
        self.con, self.cfg, self.llm = con, cfg, llm
        self.deadline = deadline
        self.extra_feeds = list(extra_feeds)
        self.records = 0
        self.problems = []

    def left(self):
        return self.deadline - time.time()

    def run(self):
        fresh = []
        known = {r["url"] for r in self.con.execute("SELECT url FROM stories")}
        for f in list(self.cfg.get("story_feeds") or []) + self.extra_feeds:
            if self.left() < 30:
                break
            try:
                for it in _rss(net.get(f["url"], timeout=20, tries=2).text):
                    if it["url"] not in known:
                        fresh.append({**it, "source": f["name"]})
                        known.add(it["url"])
            except Exception as e:  # noqa: BLE001
                self.problems.append(f"{f['name']}: {net.why(e)}")
        week = int(time.time()) - 7 * 86400
        for q in self.cfg.get("story_searches") or []:
            if self.left() < 30:
                break
            try:
                res = net.get_json("https://hn.algolia.com/api/v1/search_by_date", timeout=15, tries=2, params={
                    "query": q, "tags": "story", "numericFilters": f"created_at_i>{week},points>20"})
                for h in res.get("hits") or []:
                    url = h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}"
                    if url not in known:
                        fresh.append({"title": h.get("title") or "", "url": url, "body": (h.get("story_text") or "")[:1500],
                                      "source": f"Hacker News: {q}"})
                        known.add(url)
            except Exception as e:  # noqa: BLE001
                self.problems.append(f"HN '{q}': {net.why(e)}")
        if not self.llm.available:
            for s in fresh:
                self._save(s, {})
            return
        for i in range(0, len(fresh), 10):
            if self.left() < 25:
                break
            batch = fresh[i:i + 10]
            listing = "\n\n".join(f"[{j}] ({b['source']}) {b['title']}\n{b['body'][:700]}" for j, b in enumerate(batch))
            out = self.llm.ask_json(
                "For each item decide whether it describes someone making an unusually large gain (or a gap that "
                "paid out big, even if illegal). Return JSON: {\"items\": [{\"i\": int, \"is_big_win\": bool, "
                "\"amount_usd\": number|null, \"mechanism\": \"≤30 words: the system weakness that paid\", "
                f"\"tags\": [from {TAGS}], \"replicable_by_small_player_legally\": bool, "
                "\"window_still_open\": \"yes|no|unknown\", \"lesson\": \"≤25 words\"}]}\n\n" + listing,
                max_tokens=2500) or {}
            got = {int(x["i"]): x for x in out.get("items") or [] if str(x.get("i", "")).isdigit()}
            for j, s in enumerate(batch):
                self._save(s, got.get(j) or {})

    def _save(self, s, d):
        tags = [t for t in (d.get("tags") or []) if t in TAGS]
        try:
            amount = float(d.get("amount_usd") or 0)
        except (TypeError, ValueError):
            amount = 0.0
        self.con.execute("INSERT OR IGNORE INTO stories VALUES (?,?,?,?,?,?,?,?)",
                         (s["url"], s["source"], s["title"][:300], time.time(), json.dumps(d)[:4000],
                          ",".join(tags), amount, 1 if d.get("replicable_by_small_player_legally") else 0))
        self.records += 1
