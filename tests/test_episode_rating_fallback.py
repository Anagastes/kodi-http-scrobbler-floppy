import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

ADDON_DIR = Path(__file__).parents[1] / "service.http-scrobbler-floppy"
if str(ADDON_DIR) not in sys.path:
    sys.path.insert(0, str(ADDON_DIR))

from resources.lib import floppy_client


class EpisodeRatingFallbackTests(unittest.TestCase):
    def _operation(self, series_ids=None):
        return {
            "id": "rating-1",
            "kind": "episode_rating",
            "score": 8,
            "media": {
                "media_type": "episode",
                "ids": series_ids or {"tmdb": "30984", "tvdb": "81189"},
                "series_ids": series_ids or {"tmdb": "30984", "tvdb": "81189"},
                "provider_hints": [],
                "series_title": "Some Show",
                "season_number": 8,
                "episode_number": 7,
            },
        }

    def _client(self, responses):
        session = SimpleNamespace(request=Mock(side_effect=responses))
        return floppy_client.FloppyClient(
            base_url="http://floppy", api_key="token", session=session
        ), session

    @staticmethod
    def _response(status_code, body=None):
        return SimpleNamespace(
            status_code=status_code,
            text="",
            json=lambda: body if body is not None else {},
        )

    def test_ambiguous_episode_409_falls_back_to_next_source(self):
        client, session = self._client(
            [
                self._response(409, {"code": "ambiguous_episode"}),
                self._response(200),
            ]
        )

        result = client.execute(self._operation())

        self.assertEqual(result.status_code, 200)
        self.assertEqual(session.request.call_count, 2)
        first_url = session.request.call_args_list[0].args[1]
        second_url = session.request.call_args_list[1].args[1]
        self.assertIn("/media/tv/tmdb/30984/8/episodes/7/score/", first_url)
        self.assertIn("/media/tv/tvdb/81189/8/episodes/7/score/", second_url)

    def test_404_still_falls_back_to_next_source(self):
        client, session = self._client([self._response(404), self._response(200)])

        result = client.execute(self._operation())

        self.assertEqual(result.status_code, 200)
        self.assertEqual(session.request.call_count, 2)

    def test_non_ambiguous_409_stops_the_chain(self):
        client, session = self._client([self._response(409, {"code": "other"})])

        result = client.execute(self._operation())

        self.assertEqual(result.status_code, 409)
        self.assertEqual(session.request.call_count, 1)

    def test_chain_returns_last_retryable_response_when_exhausted(self):
        client, session = self._client(
            [
                self._response(409, {"code": "ambiguous_episode"}),
                self._response(200, {"results": []}),
                self._response(200, {"results": []}),
            ]
        )

        result = client.execute(self._operation(series_ids={"tmdb": "30984"}))

        self.assertEqual(result.status_code, 409)
        self.assertEqual(session.request.call_count, 3)
        for search_call in session.request.call_args_list[1:]:
            self.assertEqual(search_call.args[0], "GET")
            self.assertIn("/search/tv/", search_call.args[1])


if __name__ == "__main__":
    unittest.main()
