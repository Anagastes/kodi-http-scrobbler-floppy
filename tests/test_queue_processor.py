import sys
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ADDON_DIR = Path(__file__).parents[1] / "service.http-scrobbler-floppy"
if str(ADDON_DIR) not in sys.path:
    sys.path.insert(0, str(ADDON_DIR))

if "xbmc" not in sys.modules:
    xbmc = types.ModuleType("xbmc")
    xbmc.LOGDEBUG = 0
    xbmc.LOGERROR = 3
    xbmc.log = lambda *args, **kwargs: None
    sys.modules["xbmc"] = xbmc

from resources.lib.enums import Status
from resources.lib.queue_processor import QueueHandler, QueueItem


class QueueProcessorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.handler = QueueHandler(Path(self.tmp.name) / "queue.db")
        self.addCleanup(self.handler.database.close)

    def _operation(self, n, event="start"):
        return {
            "id": f"op-{n}",
            "session_id": "session-1",
            "kind": "scrobble",
            "event": event,
            "payload": {},
        }

    def _rows(self, query="SELECT id, status FROM event_queue ORDER BY id ASC"):
        return self.handler.database.execute_read_query(query)

    def test_claim_batch_respects_outstanding_watermark(self):
        self.handler.database.add_events_batch(
            [self._operation(n) for n in range(25)]
        )

        for _ in range(3):
            self.handler.process_request_queue_batch(batch_size=10)
            self.assertLessEqual(self.handler.request_queue.qsize(), 10)
        self.assertEqual(self.handler.request_queue.qsize(), 10)

        self.handler.request_queue.get()
        self.handler.process_request_queue_batch(batch_size=10)
        self.assertEqual(self.handler.request_queue.qsize(), 10)

    def test_input_drain_persists_all_operations_and_terminates(self):
        for n in range(25):
            self.handler.input_queue.put(self._operation(n))

        self.assertTrue(self.handler.process_input_queue())
        rows = self._rows("SELECT COUNT(*) AS c FROM event_queue")
        self.assertEqual(rows[0]["c"], 25)
        self.assertFalse(self.handler.process_input_queue())

    def test_skip_on_stop_marks_older_pending_events(self):
        self.handler.settings.mark_events_as_skipped_on_stop = True
        self.handler.database.add_events_batch(
            [
                self._operation(0),
                self._operation(1),
                self._operation(2, event="stop"),
            ]
        )
        first, second, stop = [row["id"] for row in self._rows()]

        self.handler.response_queue.put(
            QueueItem(
                event_id=stop,
                status=Status.DONE,
                operation={"session_id": "session-1", "event": "stop"},
            )
        )

        self.assertTrue(self.handler.process_response_queue())
        statuses = {row["id"]: row["status"] for row in self._rows()}
        self.assertNotIn(stop, statuses)
        self.assertEqual(statuses[first], Status.SKIPPED.value)
        self.assertEqual(statuses[second], Status.SKIPPED.value)

    def test_failed_response_marks_event_failed(self):
        self.handler.database.add_events_batch([self._operation(0)])
        event_id = self._rows()[0]["id"]

        self.handler.response_queue.put(
            QueueItem(
                event_id=event_id,
                status=Status.FAILED,
                operation=self._operation(0),
            )
        )

        self.assertTrue(self.handler.process_response_queue())
        statuses = {row["id"]: row["status"] for row in self._rows()}
        self.assertEqual(statuses[event_id], Status.FAILED.value)


if __name__ == "__main__":
    unittest.main()
