"""Application entry point."""
from __future__ import annotations

import logging
import sys


def selftest() -> int:
    """Checks the bundled app works without opening a window (used by the release pipeline)."""
    try:
        import MetaTrader5  # noqa: F401
        import sklearn.ensemble  # noqa: F401
        from PySide6.QtWidgets import QApplication  # noqa: F401

        from .data import resample, synthetic_ohlc
        from .strategies import prepare, scan_frame
        m15 = synthetic_ohlc(n=3000, seed=1)
        frame = prepare(m15, resample(m15, "H1"), "EURUSD")
        scan_frame(frame, "EURUSD", 0.00001)
        return 0
    except Exception:
        import traceback
        traceback.print_exc()
        return 1


def main() -> int:
    if "--version" in sys.argv:
        from . import __version__
        print(__version__)
        return 0
    if "--selftest" in sys.argv:
        return selftest()

    from PySide6.QtWidgets import QApplication, QMessageBox

    from . import APP_NAME
    from .config import load_settings, save_settings
    from .logging_setup import setup_logging
    from .ui.dialogs import DisclaimerDialog
    from .ui.main_window import MainWindow

    setup_logging()
    log = logging.getLogger("traderassist")

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)

    def excepthook(exc_type, exc, tb):
        log.critical("Unhandled error", exc_info=(exc_type, exc, tb))
        QMessageBox.critical(None, APP_NAME, f"Unexpected error: {exc}\n\nDetails were written to the log file.")

    sys.excepthook = excepthook

    settings = load_settings()
    if not settings.disclaimer_accepted:
        if DisclaimerDialog().exec() != DisclaimerDialog.Accepted:
            return 0
        settings.disclaimer_accepted = True
        save_settings(settings)

    win = MainWindow(settings)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
