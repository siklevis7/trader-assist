# TraderAssist

A Windows app that finds day-trading setups on **MetaTrader 5** (built for HFM, works with any MT5
broker), sizes every trade to a fixed risk, and places it **only when you click Place trade**.
Every trade is recorded in an Excel journal.

> **Risk warning.** Trading leveraged forex, gold, index and crypto CFDs is high-risk and most retail
> traders lose money. TraderAssist is not financial advice and cannot guarantee profits. Practise in
> Paper mode and on a demo account first.

## For users (friends)

1. Download the latest `TraderAssist-Setup-x.y.z.exe` from the **Releases** page.
2. Run it. If Windows says *"Windows protected your PC"*, click **More info → Run anyway** (the
   installer is not signed with a paid certificate; see "Verify the download" below).
3. Install **MetaTrader 5** from your broker (HFM: *Platforms → MT5*) and log in to a **demo** account.
   In MT5 click **Algo Trading** so it turns green.
4. Start TraderAssist, accept the risk warning, click **Connect to MT5**. It starts in **Paper** mode
   (simulated orders on real prices; nothing is sent to the broker).
5. **Backtest** tab → Run backtest (12 months). Then **Pattern model** → Train model.
   Click *Enable only markets that passed*.
6. Press **Start scanning**. When a signal card appears, read *Why*, then **Place trade** or **Skip**.
7. **Journal** tab → *Open spreadsheet* to see every trade, the outcome and running profit.

### Modes
| Badge | Meaning |
|---|---|
| PAPER | Simulated orders on real MT5 prices. Default. |
| DEMO | Orders sent to your MT5 demo account (untick Paper in Settings). |
| LIVE | Real money. Requires typing `LIVE` after seeing your practice results; every order asks again. Lower risk per trade (0.5% default). |

### Verify the download (optional)
```powershell
Get-FileHash .\TraderAssist-Setup-0.1.0.exe -Algorithm SHA256   # compare with SHA256SUMS.txt
gh attestation verify .\TraderAssist-Setup-0.1.0.exe --repo OWNER/REPO
```

### Where things are stored
- Excel journal: `Documents\TraderAssist\TraderAssist_Journal.xlsx`
- Settings, trade database, model, logs: `%APPDATA%\TraderAssist`
Uninstalling keeps these so no trading records are lost.

## Research results - read this first

Tested on 4 years of HFM prices (Dec 2022 - Nov 2026, real spreads plus extra slippage):
**480 combinations** of 6 strategy types × 2 timeframes × several exit styles × 8 markets.
**None passed** the pre-set bar (clearly positive on 2022-2025 data, then confirmed on the
following year). The M15 session strategies lost clearly after costs. The H1 trend breakout,
now the default, was about break-even (around -0.02R per trade). **There is no proven edge.**
Use Paper or demo mode only, and treat any signal as an experiment, not a recommendation.

**Swing trading (daily bars, held days to months)** was tested the same way on 17 HFM markets
(7 forex pairs, gold, silver, oil, 6 indices, Bitcoin), development 2010-2019 with real spreads
and HFM overnight fees (scaled to each day's price). Four classic rules - 55/20 and 20/10 breakouts,
50/200 moving-average crossover, 12-month momentum - **all failed**: averages of -0.15R to +0.16R per
trade, none statistically meaningful, positive in only 3-4 of 10 years. Overnight fees turned
roughly break-even results into losses. Nothing went on to the holdout years (2020-2026).

**Three published short-term effects** on US30 / NAS100 / SPX500 (costs and overnight fees included):
- *Intraday momentum* (Gao et al. 2018; trade the last hour in the direction of the morning move):
  **failed**, -5.6 basis points per trade after costs, negative even before costs (2017-2021).
- *Turn of the month* (Lakonishok & Smidt 1988): **failed**, about zero before costs, negative after
  overnight fees (2011-2019; also negative on UK100 and JPN225).
- *Pre-FOMC drift* (Lucca & Moench 2015; buy 14:00 New York the day before a scheduled Fed decision,
  sell 13:00 on decision day): **weak positive evidence**. Per Fed meeting, averaged over the three
  indices: +0.15% net on 2017-2021 (t = 1.35, not significant) and +0.22% on the untouched 2022-2026
  holdout (t = 2.03, 72% winners). Negative in 2021 and 2026. About 7 trades a year, roughly +1.3% a
  year at 1x position size. Interesting, but not proven, and small.

## Strategy Tracker (no input needed)

Double-click **`Strategy Tracker.bat`** in this folder. No broker or account is needed: it downloads
**free public market data** (Yahoo Finance) for about 200 markets - 35 forex pairs, 23 world stock
indices, 32 futures (metals, energy, grains, softs, livestock, bonds, currencies), 14 cryptocurrencies,
37 ETFs and 60 large US stocks - runs **all 68 strategy scenarios** on each (6 intraday strategy types
× their exits × 2 timeframes, 4 swing rules, 4 published effects), and opens a dashboard:

- **Forward record**: trades signalled since 28 Nov 2026, when the rules were frozen - genuine new
  evidence that grows with every run. **Baseline**: the same rules on earlier history.
- Verdicts per strategy (pooled over all markets), per asset class and per market: *Too few trades*,
  *Losing*, *Not proven*, *Promising*, *Holding up*, plus a **luck check** comparing how many
  combinations look good with how many would by chance.
- Output: `Documents\TraderAssist\Tracker\dashboard.html` and `tracker_results.csv`.

**Data depth**: 15-minute bars for the last ~60 days, hourly for ~2 years, daily for decades. The
cache (`%APPDATA%\TraderAssist\public_cache`) keeps everything, so intraday history grows as long as
the tracker runs at least every few weeks.

**Costs**: public data has no broker spreads or overnight fees, so a typical retail CFD cost is charged
per asset class (shown on the dashboard's "How to read this" tab): e.g. 0.01% spread for forex, 0.02%
for indices, 0.10% for crypto, plus overnight financing for multi-day trades.

The first run takes longer (downloading and building baselines); later runs are quicker.
Options: `Strategy Tracker.bat --budget 15` (minutes), `--no-open`, `--source mt5` (use a MetaTrader 5
broker account instead of public data).

## How it works

**Default strategy**: H1 breakout of the 20-bar high/low in the direction of the H4 trend, 2×ATR
stop, 3R target, closed at day end (NAS100, XAUUSD, US30). Experimental, about break-even in testing.

**Other strategies** (off by default; lost money in testing; London / New York sessions, M15):
trend pullback · opening-range breakout · liquidity-sweep reversal · volatility-squeeze breakout.

**Score (0-100)**: higher-timeframe trend agreement, right strategy for the market regime
(trending / ranging / chaotic), key level (previous-day high/low, Asian range, swings, round numbers),
session timing, momentum candle, above-average activity, reward:risk, room to target. If the pattern
model passed its out-of-sample test, the score blends in its probability of reaching +1R.

**Risk rules**: fixed % risk per trade with lot size rounded down · daily loss limit (realised +
floating) · max trades per day · max open trades and total open risk · correlation check · half size
after 3 losses in a row · spread filter · margin check · price-drift expiry · high-impact news block.

**Trade management**: stop-loss and target placed at the broker · everything closed at 16:45 New
York. Optional in Settings: partial close at 1R, stop to break-even, ATR trailing stop.

## For the developer

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\pip install -e .
.\.venv\Scripts\python -m pytest -q          # 42 tests
.\.venv\Scripts\python -m traderassist.app   # run the app
```

Build locally: `cd packaging; ..\.venv\Scripts\pyinstaller TraderAssist.spec --noconfirm --distpath ..\dist --workpath ..\build`

### Publishing a release
1. Bump `__version__` in `src/traderassist/__init__.py` and set `GITHUB_REPO = "owner/repo"`.
2. Commit, then tag and push: `git tag v0.1.0` and `git push origin main --tags`.
3. GitHub Actions runs the tests, builds the app, self-tests it, builds the installer, writes
   `SHA256SUMS.txt`, attests build provenance, and publishes the Release.

### Layout
```
src/traderassist/
  broker/      MT5 connection, paper broker
  analysis/    indicators, sessions, levels, regime, news
  strategies/  setups + confluence scoring
  risk.py      sizing and pre-trade checks
  engine.py    live scanning, orders, trade management
  backtest.py  event-driven backtester (same code as live)
  learner.py   pattern model with walk-forward validation
  journal.py   SQLite record + Excel workbook
  ui/          PySide6 desktop app
packaging/     PyInstaller spec, Inno Setup script, icon
```
