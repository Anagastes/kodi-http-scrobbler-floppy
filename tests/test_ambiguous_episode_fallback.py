from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

LIB_DIR = (
    Path(__file__).resolve().parents[1]
    / "service.http-scrobbler-floppy"
    / "resources"
    / "lib"
)
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from floppy_client import FloppyClient  # noqa: E402


class DummyResponse:
    def __init__(self, status_code: int, body: dict):
        self.status_code = status_code
        self._body = body
        self.text = json.dumps(body)

    def json(self) -> dict:
        return self._body


class DummySession:
    def __init__(self, responses: list[DummyResponse]):
        self._responses = list(responses)
        self.calls: list[dict] = []

    def request(self, method, url, params=None, json=None, headers=None, timeout=None):
        self.calls.append(
            {
                "method": method,
                "url": url,
                "params": params,
                "json": json,
                "headers": headers,
                "timeout": timeout,
            }
        )
        return self._responses.pop(0)


class TestAmbiguousEpisodeFallback(unittest.TestCase):
    def _base_episode_payload(self) -> dict:
        return {
            "action": "start",
            "media_type": "episode",
            "ids": {
                "imdb": "tt0346314",
                "tmdb": "1095",
                "tvdb": "73749",
            },
            "title": "Sektion 9",
            "position_seconds": 0,
            "duration_seconds": 1572,
            "progress_percent": 0.0,
            "series_title": "Ghost in the Shell: Stand Alone Complex",
            "season_number": 1,
            "episode_number": 1,
        }

    def test_provider_preference_prunes_ids_before_first_scrobble(self):
        """Präventiver Filter: Verhindert stilles Schlucken von 'start'/'pause' bei Anime/Multi-ID."""
        session = DummySession(
            [
                DummyResponse(200, {"preferred_provider": "tmdb"}),
                DummyResponse(200, {"detail": "accepted"}),
            ]
        )
        client = FloppyClient(
            base_url="http://floppy.local:8000",
            api_key="test-token",
            session=session,
        )

        response = client.execute(
            {
                "id": "e66cc859-4eab-420f-b346-d2cb1b55ffba",
                "kind": "scrobble",
                "payload": self._base_episode_payload(),
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(session.calls), 2)

        sent_scrobble = session.calls[1]["json"]
        self.assertEqual(sent_scrobble["coordinate_source"], "tmdb")
        self.assertEqual(sent_scrobble["ids"], {"tmdb": "1095"})

    def test_scrobble_retries_with_coordinate_source_id_on_409_ambiguous_episode(self):
        """Reaktiver Fallback: Fängt Race Conditions / Queued-Payloads mit Multi-ID ab."""
        payload = self._base_episode_payload()
        payload["action"] = "stop"
        payload["completed"] = False
        payload["coordinate_source"] = "tvdb"

        session = DummySession(
            [
                DummyResponse(
                    409,
                    {
                        "code": "ambiguous_episode",
                        "detail": "The episode could not be uniquely identified in the requested provider order.",
                    },
                ),
                DummyResponse(200, {"detail": "accepted"}),
            ]
        )
        client = FloppyClient(
            base_url="http://floppy.local:8000",
            api_key="test-token",
            session=session,
        )

        response = client.execute(
            {
                "id": "4ce116f9-cd03-4e01-affc-bba2ff868a66",
                "kind": "scrobble",
                "payload": payload,
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(session.calls), 2)

        first_scrobble = session.calls[0]["json"]
        self.assertEqual(
            first_scrobble["ids"],
            {"imdb": "tt0346314", "tmdb": "1095", "tvdb": "73749"},
        )

        retry_scrobble = session.calls[1]["json"]
        self.assertEqual(retry_scrobble["coordinate_source"], "tvdb")
        self.assertEqual(retry_scrobble["ids"], {"tvdb": "73749"})
        self.assertEqual(
            retry_scrobble["client_event_id"],
            "4ce116f9-cd03-4e01-affc-bba2ff868a66",
        )

    def test_progress_retries_with_coordinate_source_id_on_409_ambiguous_episode(self):
        progress_payload = {
            "media_type": "episode",
            "ids": {"imdb": "tt0346314", "tmdb": "1095", "tvdb": "73749"},
            "position_seconds": 120,
            "duration_seconds": 1572,
            "completed": False,
            "series_title": "Ghost in the Shell: Stand Alone Complex",
            "season_number": 1,
            "episode_number": 1,
            "coordinate_source": "tmdb",
        }
        session = DummySession(
            [
                DummyResponse(
                    409,
                    {
                        "code": "ambiguous_episode",
                        "detail": "The episode could not be uniquely identified in the requested provider order.",
                    },
                ),
                DummyResponse(200, {"detail": "updated"}),
            ]
        )
        client = FloppyClient(
            base_url="http://floppy.local:8000",
            api_key="test-token",
            session=session,
        )

        response = client.execute(
            {
                "id": "event-progress-1",
                "kind": "progress",
                "payload": progress_payload,
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(session.calls[1]["json"]["ids"], {"tmdb": "1095"})

    def test_no_retry_when_only_single_id_sent(self):
        payload = self._base_episode_payload()
        payload["ids"] = {"tvdb": "73749"}
        payload["coordinate_source"] = "tvdb"

        session = DummySession(
            [
                DummyResponse(
                    409,
                    {
                        "code": "ambiguous_episode",
                        "detail": "The episode could not be uniquely identified.",
                    },
                )
            ]
        )
        client = FloppyClient(
            base_url="http://floppy.local:8000",
            api_key="test-token",
            session=session,
        )

        response = client.execute(
            {
                "id": "event-single-id",
                "kind": "scrobble",
                "payload": payload,
            }
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(len(session.calls), 1)


if __name__ == "__main__":
    unittest.main()
