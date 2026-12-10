# TraderAssist — Build Plan

A Windows desktop app that finds day-trading setups on HFM MetaTrader 5, sizes and protects
every trade, and places it only after the user clicks to confirm. Shared free with friends via
GitHub Releases.

> No software can guarantee profit. The app's job is to apply proven rules consistently, enforce
> risk limits, and prove (or disprove) a strategy on a demo account before real money is used.

## Decisions made

| Topic | Decision |
|---|---|
| Automation | One-click semi-auto: app prepares order with SL/TP + lot size, user confirms |
| Platform | HFM MetaTrader 5 (Windows), connected via the MetaTrader5 Python library |
| Markets | Candidates: EURUSD, GBPUSD, USDJPY, XAUUSD, US30, NAS100, GER40, BTCUSD (optional). Only markets whose backtest + demo results pass are enabled |
| Distribution | Windows installer (`TraderAssist-Setup.exe`) on GitHub Releases |
| Signing | Free: SHA256 checksums + GitHub build attestation (SmartScreen warning on first run; certificate can be added later) |
| Audience | Friends, free; risk disclaimer must be accepted |
| Demo vs live | Demo is the default; switching to live shows strong warnings + demo results summary, but is allowed |
| Trade log | Excel `.xlsx` on each user's PC, updated after every trade |

## 1. Demo-first workflow
- On first launch the app detects whether the connected MT5 account is **Demo** or **Live**
  (from the account's trade mode) and shows a permanent DEMO / LIVE badge.
- Default operating mode is Demo. Switching to Live requires: a warning screen, the user's demo
  stats (trades, win rate, profit factor, max drawdown), and typing `LIVE` to confirm.
- Live mode adds a confirmation dialog on every order and uses the stricter risk limits below.
- A "Paper" mode (no MT5 orders at all, simulated fills on live prices) for users without MT5 yet.

## 2. Trade journal spreadsheet (`TraderAssist_Journal.xlsx`)
Written after every order event (open, partial close, SL moved, close). File is written safely
(temp file + atomic replace, with backup) so a crash or open-in-Excel never corrupts it; if Excel
has it locked, updates queue and retry.

Sheets:
- **Trades** — one row per trade: ID, MT5 ticket, account type (Demo/Live), open/close time,
  market, direction, strategy, setup score, lot size, entry, SL, TP(s), exit price, exit reason
  (TP / SL / break-even / trailing / manual / time), pips, profit (account currency), commission
  + swap, R-multiple, % of account risked, balance after, running total P&L, notes.
- **Daily / Monthly** — trades, wins, losses, win rate, net P&L, running balance, max drawdown.
- **By Market** and **By Strategy** — win rate, avg win/loss, profit factor, expectancy (R).
- **Equity Curve** — chart of balance over time.
- **Signals Skipped** — setups the app found that the user declined or that were filtered out
  (shows whether filters are helping).
Demo and live trades are kept separate (column + filterable), never mixed in stats.

## 3. "Top 1% trader" logic — what it means concretely
Elite day traders win through selectivity and risk discipline, not prediction. Encoded as rules:
1. **Market regime first** — classify each market as trending / ranging / volatile-chaotic
   (ADX, ATR percentile, structure). Only run strategies suited to the current regime; stand
   aside in chaos.
2. **Multi-timeframe confluence** — higher timeframe (H1/H4) sets bias; entry timeframe
   (M5/M15) gives the trigger. No trade against the higher-timeframe trend unless at a major level.
3. **Key levels** — prior day high/low, session highs/lows, round numbers, swing structure,
   liquidity sweeps.
4. **Session timing** — trade London open, NY open, and the overlap; avoid dead hours.
5. **News filter** — no new trades X minutes before/after high-impact events; warn on open trades.
6. **A+ setups only** — each setup gets a 0–100 score (confluence count + pattern-learner
   probability). Below threshold = no signal. Fewer, better trades.
7. **Asymmetric risk** — minimum 1:2 risk-to-reward to the first target; ATR-based stops placed
   where the idea is invalidated, not at arbitrary distances.
8. **Trade management** — partial profit at 1R, stop to break-even, trail the rest by structure/ATR.
9. **Capital protection** — fixed % risk per trade (default 1% demo / 0.5% live), max open risk
   cap, daily loss limit (default 3%) and max trades/day; after hitting the limit, no new signals
   until tomorrow. Reduce size after a losing streak.
10. **Correlation control** — don't stack the same bet (e.g. long EURUSD + long GBPUSD + short USDJPY).
11. **Self-review** — weekly report from the journal: which setups/markets/sessions make or lose
    money; underperformers are flagged and can be auto-disabled.

### Strategies (each a separate, testable module)
- Trend pullback (EMA structure + pullback to value area)
- Session opening-range breakout (London / NY)
- Support/resistance rejection and liquidity sweep reversal
- Volatility contraction → expansion breakout

### Pattern learner
- Gradient-boosted model (LightGBM) scoring each candidate setup's probability of reaching 1R
  before the stop, using features like regime, session, distance to levels, ATR, candle structure,
  and higher-timeframe trend.
- Anti-overfitting: walk-forward validation, out-of-sample test period, costs (spread,
  commission, slippage) included, minimum sample sizes; model ships pre-trained and can be
  retrained in-app on the user's own data.

## 4. Backtester
- Event-driven, uses MT5 historical data, realistic spread/commission/slippage.
- Reports per market and strategy: trades, win rate, avg R, profit factor, expectancy,
  max drawdown, longest losing streak, monthly returns. Results also exported to Excel.

## 5. App interface
- Dashboard: account badge (DEMO/LIVE), balance/equity, today's P&L vs daily limit, open trades.
- Signal cards: market, direction, strategy, score, entry, SL, TPs, lot size, risk $ / %, reasons
  — with **Place trade** / **Skip** buttons.
- Tabs: Signals, Open Trades, Journal, Backtest, Settings, Updates.
- Settings: markets, risk %, daily limit, sessions, news filter, score threshold.

## 6. Safety & quality ("make no mistakes")
- Every order is validated before sending: symbol tradable, lot within broker min/max/step,
  SL/TP on correct side and beyond broker stop level, margin sufficient, risk within limits.
- Never sends an order without the user's click; never stores HFM passwords (uses the logged-in
  MT5 terminal).
- Automated tests for risk math, lot sizing, order validation, journal writing, and strategy
  rules; backtests run in CI on every build.
- Logs every action to a local log file for troubleshooting.

## 7. Packaging & release
- Python app → standalone build → Windows installer.
- GitHub Actions: on version tag → run tests → build installer → SHA256 checksums → build
  attestation → publish GitHub Release.
- In-app update check against GitHub Releases. Install guide covers the SmartScreen step.

## Build order
1. Project skeleton, config, logging, tests
2. MT5 connector + Paper mode (works without MT5)
3. Risk manager + order validation
4. Excel trade journal
5. Market regime, levels, sessions, news filter
6. Strategy modules
7. Backtester
8. Pattern learner (train + validate)
9. Desktop dashboard with one-click trading and Demo/Live handling
10. Installer + GitHub Actions release pipeline
11. Full test pass, backtest report, install guide

## What the user must do
- Install MT5 from HFM and log into a free HFM demo account.
- Create a GitHub account/repository for releases (guided later).
