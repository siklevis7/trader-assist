## TraderAssist 0.2.2: dark mode, and it fits a laptop screen

Same app, same strategies and results. What changed:

### Dark mode

- If Windows is set to dark mode, TraderAssist opens dark too.
- To change it, click **Switch to the dark look** (or **Switch to the light look**) near the bottom of the menu on the left. The app restarts in a second with the new colours.

### Everything fits on a laptop screen

- No more sideways scrolling, and nothing is cut off on the right. Rows of boxes and figures move onto the next line when the window is narrow.
- The step-by-step explanation on each order slip now shows in full when you open it.
- The window opens at a size that fits your screen.
- The scroll bar on the right is always shown and easier to see, so you can tell when there is more below.

### Install (about 2 minutes)

1. Under **Assets** below, click **`TraderAssist-Setup-0.2.2.exe`** to download it.
2. Open the downloaded file. Windows may show a blue box saying **"Windows protected your PC"**. This happens because the installer isn't signed with a paid certificate. Click **More info**, then **Run anyway**.
3. Click **Next** until it finishes, then **Finish** to start TraderAssist.
4. Read the welcome screen, tick the box and click **Start using TraderAssist**.
5. The first time, the app downloads prices for all markets. This takes about 2-4 minutes, and you can watch the progress on the Home page. You need an internet connection.

If you already have TraderAssist, just install this one over it. Your settings, starred markets and journal are kept. (If you still have the old version 0.1.0 with two programs, installing this one replaces both.)

### Important

TraderAssist is a free tool, **not financial advice**. Past results do not guarantee future results. Most people who trade with leverage lose money. Practise on a free **demo account** first, and only ever use money you can afford to lose.

### Check the download is genuine (optional, for technical users)

- Compare the file's SHA256 with `SHA256SUMS.txt`:
  `Get-FileHash .\TraderAssist-Setup-0.2.2.exe -Algorithm SHA256`
- Or verify GitHub's build attestation, which proves GitHub Actions built this file from this repository:
  `gh attestation verify .\TraderAssist-Setup-0.2.2.exe --repo siklevis7/trader-assist`
