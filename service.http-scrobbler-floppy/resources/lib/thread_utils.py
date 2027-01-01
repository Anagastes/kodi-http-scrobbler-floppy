from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from collections.abc import Callable


class ThreadLoop(threading.Thread, ABC):
    def __init__(self, wait_timeout: float = 0.5) -> None:
        super().__init__()
        self.daemon = True
        self.wait_timeout = wait_timeout
        self.stop_event = threading.Event()

    def stop(self) -> None:
        self.stop_event.set()

    def run(self) -> None:
        self.on_start()
        while not self.stop_event.is_set():
            if not self.loop():
                self.stop_event.wait(self.wait_timeout)
        self.on_stop()

    @abstractmethod
    def loop(self) -> bool:
        pass

    def on_start(self) -> None:
        pass

    def on_stop(self) -> None:
        pass


class IntervalTimer(threading.Thread):
    def __init__(self, interval: int, callback: Callable) -> None:
        super().__init__()
        self.daemon = True
        self.interval = interval
        self.callback = callback
        self.stop_event = threading.Event()

    def stop(self) -> None:
        self.stop_event.set()
        if threading.current_thread() is not self and self.is_alive():
            self.join(timeout=5)

    def run(self) -> None:
        while not self.stop_event.is_set():
            if self.stop_event.wait(self.interval):
                break
            self.callback()
