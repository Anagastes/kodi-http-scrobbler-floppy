# tests/test_floppy_fallback.py  (neue Datei, vollständig, ohne Kodi lauffähig)
import os
import sys
import unittest

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "service.http-scrobbler-floppy")
)
from resources.lib.floppy_fallback import build_variants, run_with_fallback


class FakeResponse:
    def __init__(self, status_code, code=None):
        self.status_code = status_code
        self._code = code

    def json(self):
        if self._code is None:
            raise ValueError("no json")
        return {"code": self._code}


def payload(**over):
    p = {
        "action": "start",
        "media_type": "episode",
        "ids": {"tmdb": "57706"},
        "coordinate_source": "tmdb",
        "season_number": 1,
        "episode_number": 1,
        "_fallback_ids": {"tmdb": "57706", "tvdb": "76932", "imdb": "tt0096686"},
        "_episode_ids": {"tvdb": "220543", "imdb": "tt0869794"},
    }
    p.update(over)
    return p


class FallbackTests(unittest.TestCase):
    def test_first_request_unchanged_and_private_keys_stripped(self):
        sent = []

        def send(p):
            sent.append(p)
            return FakeResponse(200)

        run_with_fallback(send, payload())
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["ids"], {"tmdb": "57706"})
        self.assertNotIn("_fallback_ids", sent[0])
        self.assertNotIn("_episode_ids", sent[0])

    def test_chain_order_on_ambiguous(self):
        sent = []

        def send(p):
            sent.append(p)
            return FakeResponse(409, "ambiguous_episode")

        run_with_fallback(send, payload())
        self.assertEqual(sent[1]["ids"], {"tvdb": "220543"})
        self.assertNotIn("coordinate_source", sent[1])
        self.assertEqual(
            sent[2]["ids"], {"tmdb": "57706", "tvdb": "76932", "imdb": "tt0096686"}
        )
        self.assertNotIn("coordinate_source", sent[2])
        self.assertEqual(sent[3]["ids"], {"tvdb": "76932"})
        self.assertEqual(sent[3]["coordinate_source"], "tvdb")
        self.assertEqual(sent[4]["ids"], {"imdb": "tt0096686"})

    def test_stops_on_success_and_non_retryable(self):
        for resp in (FakeResponse(200), FakeResponse(401), FakeResponse(409, "other")):
            sent = []

            def send(p, r=resp):
                sent.append(p)
                return r

            run_with_fallback(send, payload())
            self.assertEqual(len(sent), 1)

    def test_movie_and_empty_ids_untouched(self):
        self.assertEqual(list(build_variants({"media_type": "movie"}, {}, {})), [])
        sent = []

        def send(p):
            sent.append(p)
            return FakeResponse(409, "ambiguous_episode")

        run_with_fallback(send, payload(ids={}, _fallback_ids={}, _episode_ids={}))
        self.assertEqual(len(sent), 1)


if __name__ == "__main__":
    unittest.main()
