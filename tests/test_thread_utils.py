import sys
import time
import unittest
from pathlib import Path

ADDON_DIR = Path(__file__).parents[1] / "service.http-scrobbler-floppy"
if str(ADDON_DIR) not in sys.path:
    sys.path.insert(0, str(ADDON_DIR))

from resources.lib.thread_utils import IntervalTimer, ThreadLoop


class IntervalTimerTests(unittest.TestCase):
    def test_stop_joins_thread_and_callbacks_cease(self):
        calls = []
        timer = IntervalTimer(0.05, lambda: calls.append(time.monotonic()))
        self.assertTrue(timer.daemon)
        timer.start()
        time.sleep(0.18)
        timer.stop()

        self.assertFalse(timer.is_alive())
        count = len(calls)
        self.assertGreaterEqual(count, 1)
        time.sleep(0.12)
        self.assertEqual(len(calls), count)

    def test_stop_without_start_does_not_block(self):
        timer = IntervalTimer(60, lambda: None)
        timer.stop()
        self.assertFalse(timer.is_alive())


class ThreadLoopTests(unittest.TestCase):
    def test_worker_threads_are_daemons(self):
        class Loop(ThreadLoop):
            def loop(self):
                return False

        self.assertTrue(Loop().daemon)


if __name__ == "__main__":
    unittest.main()
