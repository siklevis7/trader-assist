## TraderAssist 0.2.1: a calmer look, and no more freezing

Same app, same strategies and results. What changed:

### It no longer freezes when you click quickly

- **Markets** used to freeze for up to a minute. It now opens in a fraction of a second, and clicking a star is instant.
- **What to do today**, **Which strategies work?** and the **calculator** no longer lock the window. The heavy work happens in the background, so you can keep clicking and switching pages while it runs.
- The app shows a small "Opening TraderAssist..." box straight away, so you know it is starting.

### Easier to find your way around

- The menu on the left is grouped: **Every day**, **Learn** and **Optional**.
- A **Back** link at the top of every page takes you to where you were. The Back button on your mouse and **Alt + Left arrow** work too.
- Keyboard shortcuts: **Ctrl + 1** to **Ctrl + 8** open each page.
- The market you choose is remembered and shared between **What to do today** and the calculator.
- **What to do today** is sorted into **Do something today**, **Keep holding** and **Nothing to do**, so what needs doing is at the top.
- **Help & glossary** has a list of topics you can click to jump straight to one.

### A cleaner, easier-to-read look

- Each instruction is laid out like an order slip: a clear **BUY**, **SELL**, **CLOSE** or **KEEP** stamp, one short sentence, and the exact figures to type into the HFM app (name, price and stop loss). The step-by-step explanation is one click away.
- A calm light design with an easy-to-read font (IBM Plex, included with the app), green and red only for profit and loss, and a clearer money chart in the calculator.

### Install (about 2 minutes)

1. Under **Assets** below, click **`TraderAssist-Setup-0.2.1.exe`** to download it.
2. Open the downloaded file. Windows may show a blue box saying **"Windows protected your PC"**. This happens because the installer isn't signed with a paid certificate. Click **More info**, then **Run anyway**.
3. Click **Next** until it finishes, then **Finish** to start TraderAssist.
4. Read the welcome screen, tick the box and click **Start using TraderAssist**.
5. The first time, the app downloads prices for all markets. This takes about 2-4 minutes, and you can watch the progress on the Home page. You need an internet connection.

If you already have TraderAssist, just install this one over it. Your settings, starred markets and journal are kept. (If you still have the old version 0.1.0 with two programs, installing this one replaces both.)

### Important

TraderAssist is a free tool, **not financial advice**. Past results do not guarantee future results. Most people who trade with leverage lose money. Practise on a free **demo account** first, and only ever use money you can afford to lose.

### Check the download is genuine (optional, for technical users)

- Compare the file's SHA256 with `SHA256SUMS.txt`:
  `Get-FileHash .\TraderAssist-Setup-0.2.1.exe -Algorithm SHA256`
- Or verify GitHub's build attestation, which proves GitHub Actions built this file from this repository:
  `gh attestation verify .\TraderAssist-Setup-0.2.1.exe --repo siklevis7/trader-assist`
