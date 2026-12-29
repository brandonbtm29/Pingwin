"""Keeps a Mac laptop from idling to sleep while it's the one answering, if it's plugged in.

macOS's own `caffeinate -s` does it: it only counts on power, so on battery (or with the lid closed) the Mac
sleeps as usual. It ends with Pingwin. On other systems this does nothing."""

from __future__ import annotations

import logging
import os
import subprocess
import sys

log = logging.getLogger("pingwin.keepawake")

_running: subprocess.Popen | None = None


def update(on: bool) -> None:
    """Start or stop keeping the Mac awake. Safe to call often."""
    global _running
    if _running is not None and _running.poll() is not None:
        _running = None
    if on and _running is None and sys.platform == "darwin":
        try:
            _running = subprocess.Popen(["/usr/bin/caffeinate", "-s", "-w", str(os.getpid())])
        except OSError as e:
            log.warning("Couldn't keep this Mac awake: %s", e)
    elif not on and _running is not None:
        _running.terminate()
        _running.wait()
        _running = None
