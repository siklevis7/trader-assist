"""PyInstaller entry point for StrategyTracker.exe (console window shows progress)."""
import multiprocessing
import sys


def _square(x):
    return x * x


def selftest() -> int:
    """Checks the bundled data libraries load and worker processes start in the frozen build."""
    from concurrent.futures import ProcessPoolExecutor

    import yfinance  # noqa: F401

    from traderassist.tracker import public_data, report, scenarios  # noqa: F401

    with ProcessPoolExecutor(max_workers=2) as ex:
        assert list(ex.map(_square, [2, 3])) == [4, 9]
    print("selftest ok")
    return 0


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    from traderassist.tracker.run import main as tracker_main

    code = tracker_main([a for a in sys.argv[1:] if a != "--no-pause"])
    if getattr(sys, "frozen", False) and "--no-pause" not in sys.argv and sys.stdin and sys.stdin.isatty():
        try:
            input("\nPress Enter to close this window...")
        except EOFError:
            pass
    return code


if __name__ == "__main__":
    multiprocessing.freeze_support()   # required for worker processes in a frozen .exe
    sys.exit(main())
