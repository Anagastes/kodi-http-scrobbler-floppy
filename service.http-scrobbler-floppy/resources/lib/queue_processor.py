from __future__ import annotations

import contextlib
import datetime
import json
import queue
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

import xbmc

from resources.lib.enums import EventType, Status
from resources.lib.floppy_client import FloppyClient
from resources.lib.thread_utils import ThreadLoop
from resources.lib.utils import log_message


@dataclass
class QueueItem:
    event_id: int
    status: Status
    operation: dict


class Settings:
    retry_unfinished_on_startup = True
    retry_failed_on_startup = False
    mark_events_as_skipped_on_stop = False


class Database:
    def __init__(self, file_path: Path) -> None:
        self.lock = threading.Lock()
        self.connection = sqlite3.connect(file_path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL;")
        self.connection.execute("PRAGMA synchronous=NORMAL;")
        self.connection.execute("PRAGMA temp_store=MEMORY;")
        self.connection.execute("PRAGMA busy_timeout=5000;")

    def init_db(self) -> None:
        query = """
            CREATE TABLE IF NOT EXISTS event_queue
            (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                type       TEXT NOT NULL,
                payload    TEXT NOT NULL,
                created_at TEXT NOT NULL,
                status     INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS event_queue_session ON event_queue (session_id);
            CREATE INDEX IF NOT EXISTS event_queue_status ON event_queue (status);
        """
        self.connection.executescript(query)

    def close(self) -> None:
        with self.lock:
            self.connection.close()

    def execute_write_query(self, query: str, params: dict | None = None) -> None:
        with self.lock:
            self.connection.execute(query, params or {})
            self.connection.commit()

    def execute_read_query(
        self, query: str, params: dict | None = None
    ) -> list[sqlite3.Row]:
        with self.lock:
            return self.connection.execute(query, params or {}).fetchall()

    def clear_session(self, session_id: str) -> None:
        self.execute_write_query(
            "DELETE FROM event_queue WHERE session_id = :session_id",
            {"session_id": session_id},
        )

    def prune_old_events(self, days: int = 7) -> None:
        cutoff = (
            datetime.datetime.now().astimezone() - datetime.timedelta(days=days)
        ).isoformat()
        self.execute_write_query(
            "DELETE FROM event_queue WHERE status IN (:failed, :skipped) AND created_at < :cutoff",
            {
                "failed": Status.FAILED.value,
                "skipped": Status.SKIPPED.value,
                "cutoff": cutoff,
            },
        )

    def add_event(self, operation: dict) -> None:
        created_at = datetime.datetime.now().astimezone().isoformat()
        self.execute_write_query(
            "INSERT INTO event_queue (session_id, type, payload, created_at, status) VALUES (:session_id, :type, :payload, :created_at, :status)",
            {
                "session_id": operation.get("session_id"),
                "type": operation.get("kind"),
                "payload": json.dumps(operation),
                "created_at": created_at,
                "status": Status.PENDING.value,
            },
        )

    def add_events_batch(self, operations: list[dict]) -> None:
        if not operations:
            return
        created_at = datetime.datetime.now().astimezone().isoformat()
        rows = [
            {
                "session_id": op.get("session_id"),
                "type": op.get("kind"),
                "payload": json.dumps(op),
                "created_at": created_at,
                "status": Status.PENDING.value,
            }
            for op in operations
        ]
        with self.lock:
            self.connection.executemany(
                "INSERT INTO event_queue (session_id, type, payload, created_at, status) VALUES (:session_id, :type, :payload, :created_at, :status)",
                rows,
            )
            self.connection.commit()

    def claim_next_event(self) -> QueueItem | None:
        with self.lock:
            cursor = self.connection.execute(
                "UPDATE event_queue SET status = :processing "
                "WHERE id = (SELECT id FROM event_queue WHERE status = :pending ORDER BY id ASC LIMIT 1) "
                "RETURNING id, payload",
                {
                    "processing": Status.PROCESSING.value,
                    "pending": Status.PENDING.value,
                },
            )
            row = cursor.fetchone()
            if not row:
                return None
            return QueueItem(
                event_id=row["id"],
                status=Status.PROCESSING,
                operation=json.loads(row["payload"]),
            )

    def mark_as_done(self, event_id: int) -> None:
        self.execute_write_query(
            "DELETE FROM event_queue WHERE id = :id", {"id": event_id}
        )

    def mark_as_failed(self, event_id: int) -> None:
        self.execute_write_query(
            "UPDATE event_queue SET status = :status WHERE id = :id",
            {"status": Status.FAILED.value, "id": event_id},
        )

    def mark_as_skipped(self, session_id: str, before_id: int) -> None:
        self.execute_write_query(
            "UPDATE event_queue SET status = :status WHERE session_id = :session_id AND id < :before_id",
            {
                "status": Status.SKIPPED.value,
                "session_id": session_id,
                "before_id": before_id,
            },
        )

    def mark_processing_as_pending(self) -> None:
        self.execute_write_query(
            "UPDATE event_queue SET status = :pending_status WHERE status = :processing_status",
            {
                "pending_status": Status.PENDING.value,
                "processing_status": Status.PROCESSING.value,
            },
        )

    def mark_failed_as_pending(self) -> None:
        self.execute_write_query(
            "UPDATE event_queue SET status = :pending_status WHERE status = :failed_status",
            {
                "pending_status": Status.PENDING.value,
                "failed_status": Status.FAILED.value,
            },
        )


class QueueHandler(ThreadLoop):
    def __init__(self, database_filepath: Path) -> None:
        super().__init__()
        self.database = Database(database_filepath)
        self.database.init_db()
        self.spool_dir = database_filepath.parent / "rating_spool"
        self.input_queue: queue.Queue[dict] = queue.Queue()
        self.request_queue: queue.Queue[QueueItem] = queue.Queue()
        self.response_queue: queue.Queue[QueueItem] = queue.Queue()
        self.settings = Settings()

    def loop(self) -> bool:
        processed = False
        if self.process_input_queue():
            processed = True
        if self.process_spool_queue():
            processed = True
        if self.process_request_queue_batch():
            processed = True
        if self.process_response_queue():
            processed = True
        return processed

    def on_start(self) -> None:
        if self.settings.retry_unfinished_on_startup:
            self.database.mark_processing_as_pending()
        if self.settings.retry_failed_on_startup:
            self.database.mark_failed_as_pending()
        self.database.prune_old_events()

    def on_stop(self) -> None:
        self.database.close()

    def add_event(self, operation: dict) -> None:
        self.input_queue.put(operation)

    def process_input_queue(self) -> bool:
        operations = []
        try:
            operations.append(self.input_queue.get(timeout=0.1))
        except queue.Empty:
            return False
        while True:
            try:
                operations.append(self.input_queue.get_nowait())
            except queue.Empty:
                break
        self.database.add_events_batch(operations)
        return True

    def process_spool_queue(self) -> bool:
        if not self.spool_dir.is_dir():
            return False
        operations = []
        spool_files = []
        for spool_file in sorted(self.spool_dir.glob("*.json")):
            try:
                operation = json.loads(spool_file.read_text(encoding="utf-8"))
                if not isinstance(operation, dict):
                    raise TypeError("spool entry is not a JSON object")
            except (OSError, ValueError, TypeError) as exception:
                log_message(
                    f"Could not read queued rating {spool_file.name}: {exception}",
                    level=xbmc.LOGERROR,
                )
                with contextlib.suppress(OSError):
                    spool_file.rename(spool_file.with_suffix(".corrupt"))
                continue
            operations.append(operation)
            spool_files.append(spool_file)
        if not operations:
            return False
        try:
            self.database.add_events_batch(operations)
        except sqlite3.Error as exception:
            log_message(
                f"Could not import queued ratings: {exception}", level=xbmc.LOGERROR
            )
            return False
        for spool_file in spool_files:
            with contextlib.suppress(OSError):
                spool_file.unlink()
        return True

    def process_request_queue_batch(self, batch_size: int = 10) -> int:
        capacity = max(0, batch_size - self.request_queue.qsize())
        claimed = 0
        for _ in range(capacity):
            queue_item = self.database.claim_next_event()
            if not queue_item:
                break
            self.request_queue.put(queue_item)
            claimed += 1
        return claimed

    def process_response_queue(self) -> bool:
        items = []
        while True:
            try:
                items.append(self.response_queue.get(timeout=0.1))
            except queue.Empty:
                break
        if not items:
            return False
        with self.database.lock:
            for queue_item in items:
                if queue_item.status == Status.DONE:
                    self.database.connection.execute(
                        "DELETE FROM event_queue WHERE id = :id",
                        {"id": queue_item.event_id},
                    )
                    if self.settings.mark_events_as_skipped_on_stop:
                        operation = queue_item.operation
                        session_id = operation.get("session_id")
                        if (
                            operation.get("event")
                            in (EventType.STOP.value, EventType.END.value)
                            and session_id
                        ):
                            self.database.connection.execute(
                                "UPDATE event_queue SET status = :status WHERE session_id = :session_id AND id < :before_id",
                                {
                                    "status": Status.SKIPPED.value,
                                    "session_id": session_id,
                                    "before_id": queue_item.event_id,
                                },
                            )
                else:
                    self.database.connection.execute(
                        "UPDATE event_queue SET status = :status WHERE id = :id",
                        {"status": Status.FAILED.value, "id": queue_item.event_id},
                    )
            self.database.connection.commit()
        return True


class HTTPWorker(ThreadLoop):
    def __init__(
        self,
        request_queue: queue.Queue[QueueItem],
        response_queue: queue.Queue[QueueItem],
    ) -> None:
        super().__init__()
        self.request_queue = request_queue
        self.response_queue = response_queue
        self.client = FloppyClient()

    def loop(self) -> bool:
        if not self.client.base_url or not self.client.api_key:
            return False
        processed = False
        while True:
            try:
                queue_item = self.request_queue.get(timeout=0.5)
            except queue.Empty:
                break
            if self.process_request(queue_item.operation):
                queue_item.status = Status.DONE
            else:
                queue_item.status = Status.FAILED
            self.response_queue.put(queue_item)
            processed = True
        return processed

    def process_request(self, operation: dict) -> bool:
        kind = operation.get("kind")
        operation_id = operation.get("id")
        log_message(
            f"Sending Floppy {kind} operation {operation_id}", level=xbmc.LOGDEBUG
        )
        try:
            response = self.client.execute(operation)
            if response.status_code >= 400:
                text = (response.text or "")[:500]
                log_message(
                    f"Floppy request failed with HTTP {response.status_code}: {text}",
                    level=xbmc.LOGERROR,
                )
                return False
            return True
        except Exception as exception:  # noqa: BLE001
            log_message(f"Floppy request failed: {exception}", level=xbmc.LOGERROR)
            return False


class QueueProcessor:
    def __init__(self, database_filepath: Path) -> None:
        self.queue_handler = QueueHandler(database_filepath)
        self.http_worker = HTTPWorker(
            request_queue=self.queue_handler.request_queue,
            response_queue=self.queue_handler.response_queue,
        )

    def start(self) -> None:
        self.queue_handler.start()
        self.http_worker.start()

    def stop(self) -> None:
        self.http_worker.stop()
        self.queue_handler.stop()

    def join(self, timeout: float | None = None) -> None:
        self.http_worker.join(timeout)
        self.queue_handler.join(timeout)
