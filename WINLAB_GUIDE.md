# SCARA Win Lab — Guide

**What it does:** it studies other people's big wins in public data, tests whether the patterns behind them are real or just luck, and reports the ones a small, legal, system-paid player could use. Its findings go into the **Sunday weekly digest** (see README). To get a Win Lab-only PDF at any time, run the workflow by hand with `report`.

It runs **separately** from SCARA's scanner and the Idea Forge: its own schedule (04:37 Addis Ababa time, when nothing else runs), its own memory file and its own LLM order. Nothing existing is changed or slowed down.

---

## How it searches, identifies and analyses

### 1. Searching — four collectors, plus a scout that keeps finding new sources

| Collector | Where the wins come from (all free, public, no keys) | What makes it clever |
|---|---|---|
| **On-chain launch forensics** | GeckoTerminal (new trading pools) + Blockscout explorers (earliest buyers, the contracts they used) | Every new token is recorded **at birth** and revisited 7 days later. Winners (≥5×) *and* losers (≤0.3×) are both kept, so there is a control group and no survivorship bias. |
| **Prediction-market forensics** | Polymarket's public market and trade APIs | Every trade in every resolved market becomes a position with entry price, timing and profit, so each bettor can be tested for luck versus skill. |
| **Story miner** | Exploit post-mortems (rekt.news), SEC enforcement releases, Reddit communities, Hacker News search | Illegal wins are studied too, for one reason: to learn *which system weakness paid* and look for legal neighbours of it. Every story is tagged with a fixed list of mechanisms, so trends can be counted. |
| **Source Scout** | Anywhere. It discovers new sources by itself. | Each run it picks a domain (auctions, airdrops, betting exchanges, settlements…), has the LLM brainstorm where wins in that domain leave public traces, **probes every proposed URL itself**, writes an extraction recipe and tests it on live data. Only sources that actually work are kept. They're polled from then on and retire themselves if they break. Dead ends are remembered, so they're never tried twice. |

### 2. Identifying — wins against a control group, not wins alone
- **Repeat early wallets:** wallets that bought early in winning tokens far more often than in losers (hypergeometric test).
- **Early-buy behaviour:** buying speed after launch and the contract used (for example a sniper bot), compared between winners and losers.
- **Launch features:** network, starting liquidity and launch hour of tokens that went on to win.
- **Bettors with real edge:** wins compared with the odds they paid. A z-score of 3 or more means it's very unlikely to be luck.
- **Mispriced bet types:** price-and-timing combinations that win more (or less) often than the price implies.
- **Rising mechanisms:** win stories of one type becoming more frequent.
- **Repeat big winners** in any source the scout verified.

### 3. Analysing — luck filters, then plain-language hypotheses
Every pattern is corrected for testing many things at once (Benjamini–Hochberg). Only patterns that survive go to the LLM, which turns them into at most 4 hypotheses, each with:
- the mechanism behind it
- luck or edge
- whether it's legal for you to replicate
- how a small player could use it
- the cheapest test
- the related SCARA ground

Code enforces two rules: a hypothesis can't be marked "Worth exploring" unless it's legally replicable **and** its evidence is strong (p < 0.01).

**Bonus:** the Idea Forge reads the Win Lab's findings (read-only) and gets a new thinking method, *evidence*, that builds ideas on mechanisms seen in real big wins.

### Safety rules (enforced in code)
- The scout only makes plain GET requests to public pages. No logins, no keys, no getting around blocks; a refused request is simply recorded as a failure.
- People-search, social media and leak sites are blocked.
- Wallets are treated as anonymous IDs. The system never tries to work out who is behind them.

---

## Setup (about 5 minutes)

1. **Upload** the contents of the new `scara-engine.zip` over your repository, as before. Check that `.github/workflows/winlab.yml` exists.
2. **Recommended:** add a free **Mistral** key so the Win Lab doesn't share quota with the other two engines.
   - Go to **console.mistral.ai**, sign up (it asks for a phone number, not a card), open **API Keys** and create a key.
   - In GitHub, add a secret named `MISTRAL_API_KEY`.
   - Without it, the Win Lab falls back to Gemini and then Groq.
3. **Test:** go to **Actions → SCARA Win Lab → Run workflow** and choose `check`. You should get a Telegram "connected" message.
4. **Start collecting:** run it once with `run`, or just wait for tonight's automatic run.

### What to expect
- **Week 1:** reports mostly say "still collecting". New tokens need 7 days before they can be labelled winner or loser.
- **Weeks 2–3:** the first statistically tested patterns appear, mainly from prediction markets, which have lots of data straight away.
- **Ongoing:** the list of verified sources grows by itself. See "Sources verified by the scout" in each report.

## Customising
`winlab_config.yaml` controls:
- time split between the parts
- winner and loser thresholds
- prediction-market filters
- the scout's domains to explore (add your own)
- story feeds and Hacker News searches
