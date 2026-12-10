TraderAssist contains two programs:

- **Strategy Tracker**: tests 68 trading strategies (intraday, swing and published calendar effects) on 201 markets using free public market data. No broker account is needed. Each run updates a dashboard of what is working and what isn't. It has three views: forward (new data since the rules were frozen), the last 10 years, and full history.
- **TraderAssist**: a trading assistant for MetaTrader 5 (built and tested with HFM). It finds setups, calculates risk-based position sizes and places an order only when you click. Every trade goes to an Excel journal. It starts in Paper mode and warns before you use a real-money account.

**Honest status:** the strategies were tested in depth before release, and none showed a reliable edge after costs. The tracker exists to keep testing them on new data, not to promise profits.

## Install

1. Download `TraderAssist-Setup-<version>.exe` below.
2. Run it. Windows may show **"Windows protected your PC"** because the installer isn't signed with a paid certificate. Click **More info → Run anyway**.
3. **Strategy Tracker**: open it from the Start menu. A window shows progress. The first run downloads about 10 minutes of data, and later runs take a few minutes. The dashboard then opens in your browser.
4. **TraderAssist** (optional): install MetaTrader 5 from your broker (HFM: Platforms → MT5). Log in to a **demo** account and click **Algo Trading** so it turns green. Then open TraderAssist and click **Connect to MT5**.

## Check the download is genuine (optional)

- Compare the file's SHA256 with `SHA256SUMS.txt`:
  `Get-FileHash .\TraderAssist-Setup-<version>.exe -Algorithm SHA256`
- Or verify GitHub's build attestation, which proves GitHub Actions built the file from this repository:
  `gh attestation verify .\TraderAssist-Setup-<version>.exe --repo siklevis7/trader-assist`

## Risk warning

Trading leveraged products carries a high risk of loss. TraderAssist is not financial advice and does not guarantee profits. Practise on paper or demo first.
