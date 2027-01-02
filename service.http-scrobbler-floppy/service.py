from __future__ import annotations

import os
import sys

import xbmc

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from resources.lib.main_monitor import MainMonitor
from resources.lib.utils import log_message


def main() -> None:
    monitor = MainMonitor()
    log_message("Starting HTTP Scrobbler", level=xbmc.LOGINFO)
    while not monitor.waitForAbort(1):
        monitor.player_monitor.check_interval()
    log_message("Stopping HTTP Scrobbler", level=xbmc.LOGINFO)
    monitor.player_monitor.onAbortRequested()


if __name__ == "__main__":
    main()
