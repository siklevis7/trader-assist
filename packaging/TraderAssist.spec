# PyInstaller build spec:  pyinstaller packaging/TraderAssist.spec --noconfirm
# Builds one program, TraderAssist.exe: daily strategy guide (free public prices) plus the optional MT5 tools.
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

excludes = ["tkinter", "matplotlib", "IPython", "pytest", "lightgbm"]

hidden = (collect_submodules("sklearn") + collect_submodules("traderassist") + collect_submodules("yfinance")
          + collect_submodules("curl_cffi") + ["tzdata", "PySide6.QtCharts"])
datas = (collect_data_files("tzdata") + collect_data_files("sklearn") + collect_data_files("yfinance")
         + collect_data_files("curl_cffi"))
datas += [("../src/traderassist/ui/fonts", "traderassist/ui/fonts")]

a = Analysis(["launch.py"], pathex=["../src"], hiddenimports=hidden, datas=datas,
             excludes=excludes, noarchive=False)

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="TraderAssist", console=False,
          icon="icon.ico", version="version_info.txt")

coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="TraderAssist")
