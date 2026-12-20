"""Stage 2 and 3: an AI judge estimates, then code decides.

The judge only fills in a fixed form (payoff ceiling, capital, access from
Ethiopia, legality, automation, confidence, opinion). Code then:
  1. caps its payoff estimate with any hard number an engine measured,
  2. applies every "worthy" rule from digest_config.yaml (all must hold),
  3. asks an adversarial second opinion for anything that still looks worthy,
  4. ranks everything on one unified score.
The AI can make an item look worse, but it can never push it past a hard rule.
"""
import json
import math

JUDGE_SYSTEM = ("You are a blunt, numerate investment-and-feasibility reviewer. You estimate conservatively, "
                "you never invent data you were not given, and you say 'drop' whenever the payoff is small, "
                "the path is unrealistic, or the person cannot legally or practically do it. "
                "Answer ONLY with valid JSON.")

FORM = ('{"ceiling_usd": number (realistic total profit ONE operator like this could extract within ~2 years if '
        'everything goes right; NOT the pool size), '
        '"ceiling_reasoning": "≤25 words: the arithmetic behind ceiling_usd", '
        '"start_capital_usd": number, "time_to_first_dollar": "≤8 words", '
        '"needs_selling": bool, "human_contact": "none|low|high", "automatable": 0-10, '
        '"ethiopia_access": "feasible|with_effort|blocked", "access_note": "≤25 words", '
        '"legal_risk": "low|medium|high", "crowding": 0-10, "confidence": 0-1, '
        '"verdict": "pursue|test_first|watch|drop", '
        '"opinion": "≤70 words: your honest advisor opinion on whether THIS person should pursue it and why", '
        '"first_step": "≤30 words: cheapest concrete test", "kill_if": "≤20 words"}')

ENGINE_NOTE = {
    "scara": "Found by an automated scanner of claimable on-chain/regulatory value.",
    "forge": "An AI-generated income idea that already survived a multi-stage AI panel.",
    "winlab": "A hypothesis drawn from statistically tested patterns in other people's real big wins.",
    "probe": "A rule-inversion idea stress-tested in a Monte Carlo code sandbox (numbers below are code-verified).",
}

LEGAL_M = {"low": 1.0, "medium": 0.6, "high": 0.0}
ACCESS_M = {"feasible": 1.0, "with_effort": 0.7, "blocked": 0.0}
VERDICT_M = {"pursue": 1.0, "test_first": 0.75, "watch": 0.35, "drop": 0.1}
CONTACT_ORDER = ["none", "low", "high"]


def _f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def ask_judge(llm, profile, item):
    prompt = (f"PERSON:\n{profile}\n\nSOURCE: {ENGINE_NOTE[item['engine']]}\n"
              f"OPPORTUNITY: {item['title']}\nDETAILS: {item['summary'][:1800]}\n"
              f"HARD NUMBERS (measured, trust these over your intuition): {json.dumps(item['hard'], default=str)}\n"
              f"ENGINE'S OWN VERDICT: {item['native']}"
              + (" (it did NOT clear the engine's own bar — be extra sceptical)" if item.get("below_bar") else "")
              + f"\n\nFill in this form. Return JSON: {FORM}")
    return llm.ask_json(prompt, max_tokens=1400, tier="smart", system=JUDGE_SYSTEM) or {}


def ask_second_opinion(llm, profile, item, j):
    prompt = (f"PERSON:\n{profile}\n\nAnother reviewer rated this opportunity as worth pursuing with a payoff "
              f"ceiling of ${j['ceiling_usd']:,.0f}. Your job is to find the fatal flaw if there is one: "
              f"payoff overstated, already arbitraged away, blocked from Ethiopia, illegal, needs capital or "
              f"credentials the person lacks, or not automatable.\n\nOPPORTUNITY: {item['title']}\n"
              f"DETAILS: {item['summary'][:1500]}\nHARD NUMBERS: {json.dumps(item['hard'], default=str)}\n"
              f"FIRST REVIEW: {json.dumps({k: j.get(k) for k in ('ceiling_reasoning', 'opinion', 'access_note')})}\n\n"
              'Return JSON: {"agree": bool, "fatal_flaw": "≤40 words or null", "realistic_ceiling_usd": number}')
    return llm.ask_json(prompt, max_tokens=900, tier="smart", system=JUDGE_SYSTEM) or {}


def hard_cap(item):
    """The largest payoff the engine's own measurements allow (None = no hard limit known)."""
    h, caps = item["hard"], []
    if h.get("pool_usd_cap"):
        caps.append(_f(h["pool_usd_cap"]))
    if item["engine"] == "scara" and h.get("plugin") == "p3":
        caps.append(_f(h.get("value_usd")))  # your own claimable rewards: exactly what's there
    if item["engine"] == "probe":
        # 18-month median from $500, plus two years of full-capacity profit at the measured edge
        cap = _f(h.get("capacity_usd"))
        caps.append(max(_f(h.get("compounded_500_to_usd_18mo")), cap * 2))
    return min(caps) if caps else None


def rank(j):
    """Unified 0–10ish score: payoff (log scale) × odds × legality × access × verdict × capital fit."""
    payoff = math.log10(max(_f(j.get("ceiling_usd")), 1.0))           # $1M → 6
    cap = _f(j.get("start_capital_usd"), 500)
    cap_m = 1.0 if cap <= 500 else 0.5 if cap <= 5000 else 0.2
    contact_m = {"none": 1.0, "low": 0.9, "high": 0.3}.get(str(j.get("human_contact")).lower(), 0.7)
    sell_m = 0.2 if j.get("needs_selling") else 1.0
    return round(payoff * max(0.05, _f(j.get("confidence"), 0.3))
                 * LEGAL_M.get(str(j.get("legal_risk")).lower(), 0.5)
                 * ACCESS_M.get(str(j.get("ethiopia_access")).lower(), 0.5)
                 * VERDICT_M.get(str(j.get("verdict")).lower(), 0.3)
                 * cap_m * contact_m * sell_m * 10 / 6, 2)


def worthy_failures(item, j, w):
    """Every rule the item breaks for the millions tier (empty list = worthy)."""
    fails = []
    if item.get("below_bar"):
        fails.append("below its engine's own bar")
    if _f(j.get("ceiling_usd")) < w["min_ceiling_usd"]:
        fails.append(f"payoff ceiling ${_f(j.get('ceiling_usd')):,.0f} < ${w['min_ceiling_usd']:,.0f}")
    if _f(j.get("start_capital_usd"), 1e9) > w["max_start_capital_usd"]:
        fails.append("needs more than the starting capital")
    if _f(j.get("confidence")) < w["min_confidence"]:
        fails.append("low confidence")
    if str(j.get("verdict")).lower() not in w["allowed_verdicts"]:
        fails.append(f"judge verdict '{j.get('verdict')}'")
    if str(j.get("legal_risk")).lower() not in w["allowed_legal_risk"]:
        fails.append("legal risk")
    if str(j.get("ethiopia_access")).lower() not in w["allowed_access"]:
        fails.append("not accessible from Ethiopia")
    hc = str(j.get("human_contact")).lower()
    if hc not in CONTACT_ORDER or CONTACT_ORDER.index(hc) > CONTACT_ORDER.index(w["max_human_contact"]):
        fails.append("needs human contact")
    if j.get("needs_selling"):
        fails.append("needs selling")
    if _f(j.get("automatable")) < w["min_automatable"]:
        fails.append("not automatable enough")
    cap = _f(item["hard"].get("capacity_usd"), None)
    if cap is not None and 0 < cap < w["min_hard_capacity_usd"]:
        fails.append(f"measured capacity only ${cap:,.0f}")
    if item["engine"] == "probe" and not item["hard"].get("code_gate_passed"):
        fails.append("failed the code sandbox gate")
    if item["engine"] == "winlab" and item.get("native") != "Worth exploring":
        fails.append("Win Lab evidence not yet strong (p ≥ 0.01)")
    return fails


def judge_all(shortlist, llm, critic_llm, cfg):
    w = cfg["worthy"]
    judged = []
    for item in shortlist:
        j = ask_judge(llm, cfg["profile"], item) if llm.available else {}
        if not j:
            j = {"verdict": "watch", "confidence": 0.2, "ceiling_usd": 0,
                 "opinion": "No AI judge was available this week, so this could not be assessed."}
        j["ceiling_usd"] = _f(j.get("ceiling_usd"))
        cap = hard_cap(item)
        if cap is not None and j["ceiling_usd"] > cap:
            j["ceiling_capped_from"] = j["ceiling_usd"]
            j["ceiling_usd"] = cap
        fails = worthy_failures(item, j, w)
        if not fails and w.get("second_opinion", True) and critic_llm.available:
            s = ask_second_opinion(critic_llm, cfg["profile"], item, j)
            j["second_opinion"] = s
            if s and not s.get("agree", False):
                fails.append(f"second opinion: {s.get('fatal_flaw') or 'disagreed'}")
            if s and _f(s.get("realistic_ceiling_usd"), j["ceiling_usd"]) < w["min_ceiling_usd"]:
                fails.append(f"second opinion puts ceiling at ${_f(s.get('realistic_ceiling_usd')):,.0f}")
        judged.append({**item, "judge": j, "fails": fails, "worthy": not fails, "score": rank(j)})
    judged.sort(key=lambda x: (-int(x["worthy"]), -x["score"]))
    return judged


def tiers(judged, cfg):
    worthy = [x for x in judged if x["worthy"]]
    strong = [x for x in judged if not x["worthy"] and x["score"] >= cfg["strong"]["min_rank"]
              and str(x["judge"].get("verdict")).lower() != "drop"][: cfg["strong"]["max_items"]]
    best = judged[0] if judged else None
    return worthy, strong, best
