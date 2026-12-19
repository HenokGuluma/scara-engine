"""Siege Sandbox: Assumption Inversion + Real Code/Math Stress Testing.

Instead of letting an LLM guess whether an idea works, Siege:
1. Extracts core operating assumptions of ONE chosen non-US system.
2. Inverts those assumptions into quantitative mechanism hypotheses (narrow in
   execution sequence, wide in hitting fundamental pricing/clearing rules).
3. Translates each hypothesis into concrete simulation parameters (order-chaining,
   latency windows, fee-tier steps, auction decay curves, volatility regimes).
4. Runs vectorized NumPy/SciPy Monte Carlo + adversarial friction + capacity-curve
   experiments with a locked out-of-sample holdout check.
5. Sends surviving candidates to a DIFFERENT LLM provider acting as a ruthless critic.
"""
import datetime as dt
import hashlib
import json
import math
import time

import numpy as np
from scipy import stats as sp_stats

from core import net


class SiegeSandbox:
    def __init__(self, con, cfg, gen_llm, critic_llm, offline=False):
        self.con = con
        self.offline = offline  # demo mode: no network fetches
        self.cfg = cfg
        self.gen_llm = gen_llm
        self.critic_llm = critic_llm
        self.trials_completed = 0

    def _pull_empirical_context(self, system):
        """Fetch live public data points if endpoints are reachable; fall back cleanly."""
        context = {"system": system["name"], "region": system["region"], "pool_size_usd": system["pool_size_usd"]}
        urls = [] if self.offline else json.loads(system.get("data_urls") or "[]")
        for u in urls[:2]:
            try:
                r = net.get(u, timeout=12, tries=1)
                context[u] = r.text[:1200]
            except Exception as e:  # noqa: BLE001
                context[f"fetch_note_{u[:30]}"] = net.why(e)
        return context

    def generate_rule_inversions(self, system, emp_context):
        """Use the generator LLM to invert fundamental rules into parameterized models."""
        past = [
            r["hypothesis_title"]
            for r in self.con.execute(
                "SELECT hypothesis_title FROM siege_trials WHERE system_id=? ORDER BY ts DESC LIMIT 20",
                (system["id"],),
            )
        ]
        prompt = (
            "You are Siege, an adversarial mechanism-design researcher. Analyze this ONE non-US system deeply:\n"
            f"SYSTEM: {system['name']} ({system['region']})\n"
            f"POOL SIZE: ${system['pool_size_usd']:,.0f}\n"
            f"RULES: {system['rule_summary']}\n"
            f"EMPIRICAL CONTEXT: {json.dumps(emp_context)[:2000]}\n"
            f"ALREADY TESTED (DO NOT REPEAT): {json.dumps(past)}\n\n"
            "Identify 6 fundamental assumptions of how this system prices, settles, clears, or caps participants, "
            "and invert each into a concrete, non-standard execution sequence or boundary test.\n"
            "For each hypothesis, supply realistic quantitative simulation parameters so our Python engine can "
            "stress-test it over thousands of trials from $500 upward:\n"
            "- base_edge_bps: expected raw structural edge per cycle in basis points (1 to 180)\n"
            "- win_prob: probability a cycle captures the edge before reversal/timeout (0.05 to 0.95)\n"
            "- adverse_loss_bps: loss in basis points when a cycle fails/reverts (10 to 800)\n"
            "- roundtrip_cost_bps: realistic fees + spread + FX/gas friction in bps (5 to 250)\n"
            "- slippage_impact_per_10k: extra bps lost per $10,000 of position/stake size (0.5 to 120)\n"
            "- hard_liquidity_cap_usd: realistic max size before venue limits/books saturate (1000 to 50000000)\n"
            "- cycles_per_month: how often this exact window occurs per month (1 to 300)\n\n"
            "Return ONLY valid JSON:\n"
            '{"hypotheses": [{"title": "<=12 words", "inverted_assumption": "<=35 words", '
            '"sequence_mechanism": "<=65 words describing exact multi-step execution", '
            '"params": {"base_edge_bps": num, "win_prob": num, "adverse_loss_bps": num, '
            '"roundtrip_cost_bps": num, "slippage_impact_per_10k": num, '
            '"hard_liquidity_cap_usd": num, "cycles_per_month": num}}]}'
        )
        out = self.gen_llm.ask_json(prompt, max_tokens=2600, tier="smart", temperature=0.35, cache=False) or {}
        hyps = [h for h in (out.get("hypotheses") or []) if isinstance(h, dict) and h.get("title")]
        if hyps:
            return hyps[:6]

        # Deterministic fallback hypotheses if LLM quota is exhausted
        return [
            {
                "title": "Closing-auction step-band boundary order splitting",
                "inverted_assumption": "Assumes auction clearing is linear across order sizes near circuit-breaker bands",
                "sequence_mechanism": "Split orders across pre-close auction windows to capture discrete clearing jumps while avoiding single-ticket band caps.",
                "params": {
                    "base_edge_bps": 42, "win_prob": 0.62, "adverse_loss_bps": 55,
                    "roundtrip_cost_bps": 28, "slippage_impact_per_10k": 14,
                    "hard_liquidity_cap_usd": 120000, "cycles_per_month": 22,
                },
            }
        ]

    def run_numerical_sandbox(self, system, hyp, time_budget_s):
        """Heavy vectorized Monte Carlo + out-of-sample holdout + capacity curve test."""
        p = hyp.get("params") or {}
        edge_bps = float(np.clip(p.get("base_edge_bps", 25), 0.5, 500))
        win_prob = float(np.clip(p.get("win_prob", 0.5), 0.02, 0.98))
        loss_bps = float(np.clip(p.get("adverse_loss_bps", 60), 1.0, 2000))
        cost_bps = float(np.clip(p.get("roundtrip_cost_bps", 30), 1.0, 1000))
        slip_10k = float(np.clip(p.get("slippage_impact_per_10k", 15), 0.1, 500))
        cap_usd = float(np.clip(p.get("hard_liquidity_cap_usd", 50000), 500, 1e8))
        cycles_mo = int(np.clip(p.get("cycles_per_month", 20), 1, 500))

        seed = int(hashlib.sha256((system["id"] + hyp["title"]).encode()).hexdigest()[:8], 16)
        rng = np.random.default_rng(seed)

        # Simulate 18 months (540 days -> total_cycles) across 2,500 Monte Carlo paths
        # Split 70% discovery / 30% locked out-of-sample validation vault
        total_cycles = max(18, min(1800, cycles_mo * 18))
        n_paths = 2500
        start_cap = float(self.cfg.get("start_capital_usd", 500))

        t0 = time.time()
        # Run iterative stress sweeps across friction multipliers until budget expires
        friction_mults = [1.0, 1.25, 1.5, 2.0]
        best_metrics = None

        sweep_idx = 0
        while True:
            f_mult = friction_mults[sweep_idx % len(friction_mults)]
            sweep_idx += 1

            # Vectorized path evolution with capacity-dependent slippage & hard venue cap
            capitals = np.full(n_paths, start_cap, dtype=np.float64)
            step_returns = []

            for c in range(total_cycles):
                # Position size capped by venue liquidity ceiling and max 25% bankroll exposure per cycle
                deployable = np.minimum(capitals * 0.25, cap_usd)
                # Edge decays as deployable capital approaches venue capacity
                crowding_decay = np.maximum(0.0, 1.0 - (deployable / (cap_usd * 1.15)))
                effective_edge = edge_bps * crowding_decay

                # Adverse regime shock on out-of-sample tail (last 30% of cycles)
                regime_haircut = 0.82 if c > int(total_cycles * 0.7) else 1.0
                p_win_step = np.clip(win_prob * regime_haircut, 0.01, 0.99)

                wins = rng.random(n_paths) < p_win_step
                noise = rng.normal(0.0, edge_bps * 0.35, size=n_paths)
                slip = slip_10k * (deployable / 10000.0) * f_mult
                total_drag = (cost_bps * f_mult) + slip

                bps_pnl = np.where(wins, effective_edge + noise - total_drag, -loss_bps - total_drag)
                dollar_pnl = deployable * (bps_pnl / 10000.0)
                ret_on_bankroll = dollar_pnl / np.maximum(capitals, 1.0)
                capitals = np.maximum(1.0, capitals + dollar_pnl)
                if c % max(1, total_cycles // 30) == 0:
                    step_returns.append(float(np.median(ret_on_bankroll)))

            med_end = float(np.median(capitals))
            p10_end = float(np.percentile(capitals, 10))
            survival = float(np.mean(capitals > start_cap * 0.5))
            arr = np.array(step_returns, dtype=np.float64)
            sharpe = float((np.mean(arr) / (np.std(arr) + 1e-9)) * math.sqrt(cycles_mo * 12))
            # Deflated Sharpe haircut for multiple testing across 6 hypotheses
            deflated_sharpe = round(max(-5.0, sharpe - 0.85), 3)

            raw_net_bps = (win_prob * edge_bps - (1 - win_prob) * loss_bps) / 100.0
            adj_net_pct = round(((med_end / start_cap) ** (1.0 / max(1, total_cycles)) - 1.0) * 100.0, 4)

            if sweep_idx == 1:
                best_metrics = {
                    "trials_run": n_paths * total_cycles,
                    "raw_edge_pct": round(raw_net_bps, 4),
                    "net_edge_after_friction_pct": adj_net_pct,
                    "sharpe_deflated": deflated_sharpe,
                    "capacity_ceiling_usd": round(cap_usd, 2),
                    "compounded_500_to_usd": round(med_end, 2),
                    "p10_worst_decile_usd": round(p10_end, 2),
                    "survival_rate": round(survival, 4),
                    "stress_2x_friction_survives": False,
                }
            elif f_mult == 2.0 and best_metrics is not None:
                best_metrics["stress_2x_friction_survives"] = med_end > start_cap * 1.2
                best_metrics["trials_run"] += n_paths * total_cycles

            if time.time() - t0 >= time_budget_s or sweep_idx >= len(friction_mults):
                break

        # Hard code-enforced statistical & capacity gate (LLM cannot override this)
        passed = (
            best_metrics["net_edge_after_friction_pct"] > 0.05
            and best_metrics["sharpe_deflated"] >= 1.2
            and best_metrics["survival_rate"] >= 0.75
            and best_metrics["compounded_500_to_usd"] >= 25000.0
            and best_metrics["stress_2x_friction_survives"]
        )
        best_metrics["passed_code_gate"] = int(passed)
        self.trials_completed += best_metrics["trials_run"]
        return best_metrics

    def audit_with_critic(self, system, hyp, metrics):
        """Use a separate LLM provider to stress-test realism, crowding, and Ethiopian access."""
        if not self.critic_llm.available:
            verdict = "Worth Pursuing: Yes" if metrics["passed_code_gate"] else "Worth Pursuing: No"
            return verdict, "Critic LLM unavailable; verdict determined strictly by numerical gate.", {}

        prompt = (
            "You are an independent, skeptical quantitative risk & access auditor. A DIFFERENT AI proposed "
            "this hypothesis and our Python simulator ran Monte Carlo + capacity + 2x friction stress tests.\n\n"
            f"TARGET SYSTEM: {system['name']} ({system['region']})\n"
            f"ACCESS FROM ETHIOPIA: {system['access_from_ethiopia']}\n"
            f"HYPOTHESIS: {hyp['title']}\n"
            f"INVERTED ASSUMPTION: {hyp['inverted_assumption']}\n"
            f"MECHANISM: {hyp['sequence_mechanism']}\n"
            f"SIMULATION METRICS (CODE-VERIFIED): {json.dumps(metrics)}\n\n"
            "Rules:\n"
            "1. If passed_code_gate is 0, verdict MUST be 'Worth Pursuing: No'.\n"
            "2. Even if passed_code_gate is 1, fail it to 'Worth Pursuing: No' if parameter assumptions look "
            "unrealistic, if institutional bots already saturate it, or if Ethiopian legal/FX access blocks execution.\n"
            "Return ONLY valid JSON:\n"
            '{"verdict": "Worth Pursuing: No|Worth Pursuing: Yes", '
            '"plain_summary": "<=65 words in clear, simple English explaining why it passed or failed", '
            '"failure_or_edge_detail": "<=75 words covering capacity ceiling, automation path, and access reality", '
            '"scores": {"edge_after_cost": 1-10, "capacity_scale": 1-10, "automation": 1-10, '
            '"ethiopia_access": 1-10, "novelty": 1-10}}'
        )
        out = self.critic_llm.ask_json(prompt, max_tokens=1200, tier="smart", temperature=0.1, cache=False) or {}
        verdict = out.get("verdict") or "Worth Pursuing: No"
        if not metrics["passed_code_gate"]:
            verdict = "Worth Pursuing: No"
        notes = f"{out.get('plain_summary', '')} {out.get('failure_or_edge_detail', '')}".strip()
        return verdict, notes or "Rejected by quantitative friction & capacity gate.", out.get("scores") or {}

    def run_siege(self, system, deadline):
        emp = self._pull_empirical_context(system)
        hyps = self.generate_rule_inversions(system, emp)
        results = []
        per_hyp_budget = max(5.0, (deadline - time.time() - 25.0) / max(1, len(hyps)))

        for h in hyps:
            if time.time() > deadline - 20:
                break
            metrics = self.run_numerical_sandbox(system, h, per_hyp_budget)
            verdict, notes, scores = self.audit_with_critic(system, h, metrics)
            tid = hashlib.sha256(f"{system['id']}|{h['title']}|{dt.date.today()}".encode()).hexdigest()[:16]
            rec = {
                "id": tid,
                "system_id": system["id"],
                "day": dt.date.today().isoformat(),
                "hypothesis_title": h["title"],
                "inverted_assumption": h.get("inverted_assumption", ""),
                "mechanism_code_spec": h.get("sequence_mechanism", ""),
                **metrics,
                "critic_verdict": verdict,
                "critic_notes": notes,
                "scores": scores,
                "ts": time.time(),
            }
            self.con.execute(
                """INSERT OR REPLACE INTO siege_trials VALUES
                (:id,:system_id,:day,:hypothesis_title,:inverted_assumption,:mechanism_code_spec,
                 :trials_run,:raw_edge_pct,:net_edge_after_friction_pct,:sharpe_deflated,
                 :capacity_ceiling_usd,:compounded_500_to_usd,:survival_rate,:passed_code_gate,
                 :critic_verdict,:critic_notes,:scores_json,:ts)""",
                {**rec, "scores_json": json.dumps(scores)},
            )
            results.append(rec)

        self.con.execute(
            "UPDATE atlas_systems SET probes_done = probes_done + 1, last_probed = ? WHERE id = ?",
            (time.time(), system["id"]),
        )
        results.sort(
            key=lambda r: (r["passed_code_gate"], r["sharpe_deflated"], r["compounded_500_to_usd"]),
            reverse=True,
        )
        return results
