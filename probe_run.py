"""SCARA Atlas & Siege — Non-US Global Target Scout & Deep Code-Verified Rule Inverter.

  python probe_run.py run      scout non-US systems, lock onto 1 target, run deep sandbox, send PDF
  python probe_run.py check    verify keys, state encryption, and Telegram delivery
  python probe_run.py demo     offline dry-run with mock LLM -> sample PDF
"""
import datetime as dt
import os
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import notify, store  # noqa: E402
from core.llm import LLM  # noqa: E402
from probe import pdf  # noqa: E402
from probe.atlas import AtlasScout  # noqa: E402
from probe.db import SCHEMA  # noqa: E402
from probe.sandbox import SiegeSandbox  # noqa: E402

ROOT = Path(__file__).resolve().parent


def cfg():
    return yaml.safe_load((ROOT / "probe_config.yaml").read_text(encoding="utf-8"))


def open_db():
    store.configure("probe")
    con = store.load()
    con.executescript(SCHEMA)
    return con


class FakeLLM:
    available = True
    providers = ["fake"]

    def __init__(self):
        self.calls = 0

    def ask_json(self, prompt, **kw):
        self.calls += 1
        if "Generate 3 concise web search" in prompt:
            return {"queries": ["JSE closing auction rules circuit breaker", "NGX dual listed arbitrage settlement"]}
        if "extract up to 3 concrete" in prompt:
            return {"systems": []}
        if "Identify 6 fundamental assumptions" in prompt:
            return {
                "hypotheses": [
                    {
                        "title": "Closing-auction price-band boundary split sequencing",
                        "inverted_assumption": "Auction clearing impact scales linearly right up to +/-10% daily bands",
                        "sequence_mechanism": "Submit staggered sub-band limit tranches in the final 4 minutes of pre-close auction to capture discrete clearing jumps.",
                        "params": {
                            "base_edge_bps": 48, "win_prob": 0.61, "adverse_loss_bps": 58,
                            "roundtrip_cost_bps": 32, "slippage_impact_per_10k": 18,
                            "hard_liquidity_cap_usd": 85000, "cycles_per_month": 20,
                        },
                    },
                    {
                        "title": "Cross-border ADR FX-window delayed repricing loop",
                        "inverted_assumption": "Local exchange close and offshore ADR quotes incorporate FX moves simultaneously",
                        "sequence_mechanism": "Track late-session central-bank FX fixings against offshore depository quotes before local open.",
                        "params": {
                            "base_edge_bps": 35, "win_prob": 0.54, "adverse_loss_bps": 70,
                            "roundtrip_cost_bps": 45, "slippage_impact_per_10k": 25,
                            "hard_liquidity_cap_usd": 40000, "cycles_per_month": 12,
                        },
                    },
                ]
            }
        return {
            "verdict": "Worth Pursuing: No",
            "plain_summary": "Under 2x friction and out-of-sample regime hair-cuts, net edge decays below survival thresholds and liquidity caps around $85k prevent multi-million compounding.",
            "failure_or_edge_detail": "Additionally, direct foreign-equity execution from Ethiopia requires National Bank FX authorization under FXD/01/2024.",
            "scores": {"edge_after_cost": 4, "capacity_scale": 3, "automation": 7, "ethiopia_access": 4, "novelty": 7},
        }


def run(sample=False):
    c = cfg()
    con = open_db()
    gen_llm = FakeLLM() if sample else LLM(con, c["generator_providers"])
    critic_llm = FakeLLM() if sample else LLM(con, c["critic_providers"])

    if not gen_llm.available:
        notify.ping("⚠️ SCARA Atlas & Siege: no LLM key found. Add GROQ_API_KEY, GEMINI_API_KEY, or MISTRAL_API_KEY.")
        raise SystemExit("No LLM providers configured.")

    total_s = 25 if sample else float(c.get("run_minutes", 55)) * 60.0
    t0 = time.time()
    scout_deadline = t0 + total_s * float(c.get("scout_share", 0.22))
    siege_deadline = t0 + total_s

    atlas = AtlasScout(con, c, gen_llm)
    if sample:
        atlas.seed()
    else:
        atlas.discover(scout_deadline)
    store.save(con)

    target = atlas.select_target()
    trials = []
    total_steps = 0
    if target:
        siege = SiegeSandbox(con, c, gen_llm, critic_llm, offline=sample)
        trials = siege.run_siege(target, siege_deadline)
        total_steps = siege.trials_completed
        store.save(con)

    total_sys = con.execute("SELECT COUNT(*) c FROM atlas_systems").fetchone()["c"]
    atlas_stats = {
        "total_systems": total_sys,
        "new_today": atlas.discovered,
        "total_trials": total_steps,
    }

    out = ROOT / "work" / f"AtlasSiege_{dt.date.today():%Y-%m-%d}{'_SAMPLE' if sample else ''}.pdf"
    out.parent.mkdir(exist_ok=True)
    pdf.build(str(out), target, trials, atlas_stats, sample=sample)

    if not sample:
        top = trials[0] if trials else {}
        notify.send(
            str(out),
            f"🧭 SCARA Atlas & Siege — {dt.date.today():%d %b}\n"
            f"Target: {(target or {}).get('name', 'None')}\n"
            f"{top.get('critic_verdict', 'Worth Pursuing: No')} ({total_steps:,} sandbox steps)",
        )
    print(f"[probe] done: target={(target or {}).get('id')}, trials={len(trials)}, steps={total_steps:,}, pdf={out.name}")
    return out


def check():
    c = cfg()
    gen = [p["key_env"] for p in c["generator_providers"] if os.environ.get(p["key_env"])]
    print("Generator LLM keys:", ", ".join(gen) or "NONE")
    print("Tavily key:", "set" if os.environ.get("TAVILY_API_KEY") else "not set (will use public/seed sources)")
    print("Firecrawl key:", "set" if os.environ.get("FIRECRAWL_API_KEY") else "not set (will use public/seed sources)")
    print("State passphrase:", "set" if os.environ.get("STATE_PASSPHRASE") else "MISSING")
    ok = notify.ping("✅ SCARA Atlas & Siege is connected. Its results go into your Sunday weekly digest.", force=True)
    print("Telegram test:", "sent" if ok else "not sent (check TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID)")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "check":
        check()
    elif cmd == "demo":
        run(sample=True)
    else:
        run(sample=False)
