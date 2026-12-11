"""Heavy calculations run in helper processes, so the window stays responsive while they work.

(Python threads share one interpreter lock: a long calculation in a thread still makes the window stutter.
Separate processes do not.) If Windows does not allow helper processes, the work runs in a background
thread instead - slower, but it still works.
"""
from __future__ import annotations

import logging
import os
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

from PySide6.QtCore import QObject, QTimer, Signal

from .common import Job

log = logging.getLogger(__name__)

_POOL: ProcessPoolExecutor | None = None
_BROKEN = False


def workers() -> int:
    return max(1, min(6, (os.cpu_count() or 2) - 1))


def get_pool() -> ProcessPoolExecutor | None:
    global _POOL
    if _POOL is None and not _BROKEN:
        _POOL = ProcessPoolExecutor(max_workers=workers())
    return _POOL


def warm_up() -> None:
    """Start the helper processes early (each needs a couple of seconds to load), so the first click is fast."""
    try:
        from ..daily.engine import noop
        pool = get_pool()
        if pool is not None:
            for _ in range(workers()):
                pool.submit(noop)
    except Exception as e:
        _mark_broken(e)


def _mark_broken(e) -> None:
    global _POOL, _BROKEN
    log.warning("helper processes unavailable (%s); using a background thread instead", e)
    _BROKEN = True
    try:
        if _POOL is not None:
            _POOL.shutdown(wait=False, cancel_futures=True)
    except Exception:
        pass
    _POOL = None


def shutdown() -> None:
    global _POOL
    if _POOL is not None:
        try:
            _POOL.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
        _POOL = None


def _serial(fn, arg_list, message, progress):
    out = []
    for i, args in enumerate(arg_list, 1):
        try:
            out.append(fn(*args))
        except Exception:
            log.warning("calculation failed for %s", args[:1], exc_info=True)
            out.append(None)
        progress(message.format(done=i, total=len(arg_list)), i, len(arg_list))
    return out


class ProcJob(QObject):
    """Runs fn(*args) for every args tuple in arg_list; emits done(list of results, None where one failed).

    message is shown while it works, e.g. "Working out {done} of {total} markets...".
    """
    progress = Signal(str, int, int)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, arg_list: list[tuple], message: str = "Working... {done} of {total}", parent=None):
        super().__init__(parent)
        self.fn, self.arg_list, self.message = fn, list(arg_list), message
        self.futs = []
        self.cancelled = False
        self.thread_job: Job | None = None
        self.timer = QTimer(self)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self._poll)

    def start(self) -> "ProcJob":
        try:
            pool = get_pool()
            if pool is None:
                raise RuntimeError("no helper processes")
            self.futs = [pool.submit(self.fn, *a) for a in self.arg_list]
        except Exception as e:
            if not isinstance(e, RuntimeError):
                _mark_broken(e)
            self._run_in_thread()
            return self
        self.timer.start()
        return self

    def cancel(self) -> None:
        """Stop caring about the result (e.g. the user picked something else meanwhile)."""
        self.cancelled = True
        self.timer.stop()
        for f in self.futs:
            f.cancel()

    def _run_in_thread(self) -> None:
        self.thread_job = Job(_serial, self.fn, self.arg_list, self.message, with_progress=True)
        self.thread_job.progress.connect(lambda m, d, t: None if self.cancelled else self.progress.emit(m, d, t))
        self.thread_job.done.connect(lambda r: None if self.cancelled else self.done.emit(r))
        self.thread_job.failed.connect(lambda m: None if self.cancelled else self.failed.emit(m))
        self.thread_job.start()

    def _poll(self) -> None:
        total = len(self.futs)
        n = sum(f.done() for f in self.futs)
        self.progress.emit(self.message.format(done=n, total=total), n, total)
        if n < total:
            return
        self.timer.stop()
        out = []
        for f in self.futs:
            try:
                out.append(f.result())
            except BrokenProcessPool as e:          # a helper process died: redo everything in a thread
                _mark_broken(e)
                self._run_in_thread()
                return
            except Exception:
                log.warning("calculation failed in a helper process", exc_info=True)
                out.append(None)
        if not self.cancelled:
            self.done.emit(out)
