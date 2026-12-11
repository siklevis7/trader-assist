"""PyInstaller entry point."""
import multiprocessing
import sys

from traderassist.app import main

if __name__ == "__main__":
    multiprocessing.freeze_support()   # lets the packaged app start its helper processes
    sys.exit(main())
