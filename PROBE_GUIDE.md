# SCARA Atlas & Siege (the probe) — Guide

Atlas & Siege runs every morning at **05:53 Addis Ababa time**. It works on **one** non-US system per day, such as an exchange auction, an odds book or a prize/grant pool. Results go into the **Sunday weekly digest** (see README). A probe-only PDF is sent only when you start a run by hand.

It runs separately from SCARA, the Idea Forge and the Win Lab, with its own schedule, its own memory file (`state/probe.db.enc`) and its own place in the queue. It uses the same Telegram bot and secrets.

## How it works

| Part | Share of the run | What it does |
|---|---|---|
| **Atlas** (scout) | ~22% | Picks a category of non-US systems by day of the year, searches for rulebooks and fee schedules, and scores each system on potential and on access from Ethiopia. |
| **Siege** (sandbox) | ~78% | Takes the top system, asks the AI for 6 assumptions about how it prices, settles or caps people, and turns each one around into a concrete test. |
| **Code gate** | — | Each test runs through millions of simulated Monte Carlo steps, including a capacity check and a 2× friction stress test. It passes only with a real edge after costs, Sharpe ≥ 1.2, survival ≥ 75%, and $500 growing to ≥ $25,000 even with doubled friction. The AI cannot override this. |
| **Critic** | — | A *different* AI provider looks for realism, crowding and Ethiopian legal or FX access problems. It can reject a test, but cannot pass one the code gate failed. |

The PDF starts with a plain-English summary of the one target and its best test, followed by the details.

## Setup (about 5 minutes)

1. Check that `.github/workflows/probe.yml` is in the repository.
2. **Secrets.** The secrets already in place are enough: `STATE_PASSPHRASE`, Telegram/email, and at least one of `GROQ_API_KEY`, `GEMINI_API_KEY`, `MISTRAL_API_KEY` or `OPENROUTER_API_KEY`. The critic works best with a provider different from the generator, so a Mistral key helps.
3. **Optional, for better scouting:** add `TAVILY_API_KEY` (web search) and/or `FIRECRAWL_API_KEY` (page reading). Both have free tiers. Without them, Atlas uses the seed systems in `probe_config.yaml`.
4. **Test:** go to **Actions → SCARA Atlas & Siege (probe) → Run workflow**, choose `check`, and click **Run workflow**. You should get a Telegram "connected" message.
5. **Optional:** choose `demo` to build a sample PDF with a mock AI. It makes no network calls and saves no memory, and the PDF is left in the run, not sent. Choose `run` for a real run now instead of waiting for the morning.

## Customising

`probe_config.yaml` controls:
- run length (`run_minutes`) and the scout/siege split
- starting capital and target scale
- the categories Atlas scouts, and the seed systems
- which AI providers generate and which critique

To change the delivery time, edit `cron: "53 2 * * *"` in `.github/workflows/probe.yml` (times are UTC; Addis Ababa is UTC+3).

## Troubleshooting

| Problem | Fix |
|---|---|
| "No LLM providers configured" | Add at least one of the AI key secrets listed above. |
| No Telegram message after `check` | Check the `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` secrets, which are shared with SCARA. |
| Every verdict is "Worth Pursuing: No" | That's the gate doing its job. Most rule inversions don't survive real friction. |
| Run failed | Open **Actions → SCARA Atlas & Siege (probe)**, click the failed run and read the red step. |
