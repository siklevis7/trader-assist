"""Application entry point."""
from __future__ import annotations

import logging
import sys


def _square(x):
    return x * x


def selftest() -> int:
    """Checks the bundled app works without opening a window (used by the release pipeline)."""
    try:
        import MetaTrader5  # noqa: F401
        import curl_cffi  # noqa: F401
        import openpyxl  # noqa: F401
        import sklearn.ensemble  # noqa: F401
        import yfinance  # noqa: F401
        from PySide6.QtCharts import QChart  # noqa: F401
        from PySide6.QtWidgets import QApplication  # noqa: F401

        # the daily engine, instructions and calculator on made-up prices
        from .daily.instructions import make_card
        from .daily.markets import BY_TICKER
        from .daily.strategies import prepare as dprepare, run_all
        from .daily.whatif import follow
        from .ui import app_window  # noqa: F401  (all pages import)
        d1 = synthetic_daily()
        A = dprepare(d1)
        res = run_all(d1, BY_TICKER["GC=F"])
        for r in res.values():
            make_card(r)
            follow(r, A, d1.index[len(d1) // 2], 1000)
        # helper processes (used to work out all markets faster) must start in the packaged app
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=2) as ex:
            assert list(ex.map(_square, [2, 3])) == [4, 9]

        from .data import resample, synthetic_ohlc
        from .strategies import prepare, scan_frame
        m15 = synthetic_ohlc(n=3000, seed=1)
        frame = prepare(m15, resample(m15, "H1"), "EURUSD")
        scan_frame(frame, "EURUSD", 0.00001)
        print("self-test OK")
        return 0
    except Exception:
        import traceback
        traceback.print_exc()
        return 1


def synthetic_daily(n: int = 1500):
    import numpy as np
    import pandas as pd
    rng = np.random.default_rng(3)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, n)))
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * 1.004, "low": np.minimum(o, c) * 0.996, "close": c},
                        index=pd.bdate_range("2019-01-01", periods=n))


def main() -> int:
    if "--version" in sys.argv:
        from . import __version__
        print(__version__)
        return 0
    if "--selftest" in sys.argv:
        return selftest()

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

    from . import APP_NAME
    from .config import load_settings
    from .logging_setup import setup_logging

    setup_logging()
    log = logging.getLogger("traderassist")

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    from .ui.common import PAGE, RULE2, STYLE, apply_theme
    apply_theme(app)

    # something on screen at once: loading the rest takes a few seconds on a slow computer
    splash = QLabel(f"Opening {APP_NAME}...")
    splash.setWindowFlags(Qt.SplashScreen | Qt.FramelessWindowHint)
    splash.setAlignment(Qt.AlignCenter)
    splash.setStyleSheet(STYLE + f"QLabel {{ background: {PAGE}; border: 1px solid {RULE2}; font-size: 16px; }}")
    splash.resize(360, 120)
    splash.show()
    app.processEvents()

    from .ui.app_window import AppWindow, ensure_welcome

    def excepthook(exc_type, exc, tb):
        log.critical("Unhandled error", exc_info=(exc_type, exc, tb))
        QMessageBox.critical(None, APP_NAME, f"Unexpected error: {exc}\n\nDetails were written to the log file.")

    sys.excepthook = excepthook

    settings = load_settings()
    splash.close()
    if not ensure_welcome(settings):
        return 0

    win = AppWindow(settings)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
