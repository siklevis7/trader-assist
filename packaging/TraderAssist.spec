# PyInstaller build spec:  pyinstaller packaging/TraderAssist.spec --noconfirm
# Builds two programs that share one folder of libraries:
#   TraderAssist.exe     - the trading assistant (window app)
#   StrategyTracker.exe  - the strategy tracker (console window shows progress, opens a dashboard)
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

excludes = ["tkinter", "matplotlib", "IPython", "pytest", "lightgbm"]

hidden = collect_submodules("sklearn") + collect_submodules("traderassist") + ["tzdata"]
datas = collect_data_files("tzdata") + collect_data_files("sklearn")
a = Analysis(["launch.py"], pathex=["../src"], hiddenimports=hidden, datas=datas,
             excludes=excludes, noarchive=False)

t_hidden = (collect_submodules("traderassist.tracker") + collect_submodules("yfinance")
            + collect_submodules("curl_cffi") + ["tzdata"])
t_datas = collect_data_files("tzdata") + collect_data_files("yfinance") + collect_data_files("curl_cffi")
t = Analysis(["tracker_launch.py"], pathex=["../src"], hiddenimports=t_hidden, datas=t_datas,
             excludes=excludes + ["PySide6", "sklearn"], noarchive=False)

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="TraderAssist", console=False,
          icon="icon.ico", version="version_info.txt")

t_pyz = PYZ(t.pure)
t_exe = EXE(t_pyz, t.scripts, [], exclude_binaries=True, name="StrategyTracker", console=True,
            icon="icon.ico", version="version_info.txt")

coll = COLLECT(exe, a.binaries, a.datas, t_exe, t.binaries, t.datas,
               strip=False, upx=False, name="TraderAssist")
