"""Transparent file log: one timestamped line per event, every USB packet on its own ``debug`` line.

``info`` lines go to the file and to the optional sink (console / GUI queue); ``debug`` lines go to the file
only. Every line is flushed, so the log is complete even if the process is killed mid-flash. If the log
directory cannot be created or written (read-only profile, weird permissions), the flasher keeps working
without a file instead of failing.
"""

import datetime
import os
import tempfile
import threading

from . import paths


class Logbook:
    def __init__(self, prefix="flash", log_dir=None, sink=None):
        self.sink = sink
        self._lock = threading.Lock()
        self._f = None
        self.dir = log_dir or paths.logs_dir()
        self.path = ""
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        name = f"{prefix}_{stamp}.log"
        for d in (self.dir, os.path.join(tempfile.gettempdir(), paths.APP_DIR_NAME, "logs")):
            try:
                os.makedirs(d, exist_ok=True)
                p = os.path.join(d, name)
                self._f = open(p, "a", encoding="utf-8", buffering=1)
                self.dir = d
                self.path = p
                break
            except OSError:
                continue

    def _write(self, tag, msg):
        if self._f is None:
            return
        now = datetime.datetime.now()
        line = f"{now.strftime('%H:%M:%S')}.{now.microsecond // 1000:03d} {msg}"
        with self._lock:
            try:
                self._f.write(line + "\n")
                self._f.flush()
            except (OSError, ValueError):
                pass

    def info(self, msg):
        """Human-relevant event: write to the file and pass to the sink."""
        self._write("I", msg)
        if self.sink is not None:
            self.sink(msg)

    def note(self, msg):
        """Write a line to the file without sending it to the sink (used for error summaries)."""
        self._write("E", msg)

    def debug(self, msg):
        """Low-level detail (USB packets, timings, tracebacks): file only."""
        self._write("D", msg)

    def close(self):
        with self._lock:
            if self._f is not None:
                try:
                    self._f.close()
                except OSError:
                    pass
                self._f = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False
