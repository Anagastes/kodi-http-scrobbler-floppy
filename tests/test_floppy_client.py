import importlib.util
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


MODULE_PATH = Path(__file__).parents[1] / "service.http-scrobbler-floppy" / "resources" / "lib" / "floppy_client.py"
SPEC = importlib.util.spec_from_file_location("floppy_client", MODULE_PATH)
floppy_client = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(floppy_client)


class EpisodePayloadTests(unittest.TestCase):
    def media(self, *, show_ids=None, episode_ids=None):
        return floppy_client.build_media(
            {
                "type": "episode",
                "label": "Pilot",
                "showtitle": "Example Show",
                "season": 1,
                "episode": 1,
                "uniqueid": episode_ids or {},
                "tvshow": {"uniqueid": show_ids or {}},
            },
            total_time=1200,
            current_time=300,
        )

    def test_tvdb_episode_id_is_direct_scrobble_identity_without_coordinate_source(self):
        media = self.media(episode_ids={"tvdb": "303821"})

        payload = floppy_client.build_scrobble_payload(media, "stop")

        self.assertEqual(payload["ids"], {"tvdb": "303821"})
        self.assertNotIn("coordinate_source", payload)
        self.assertEqual(payload["season_number"], 1)
        self.assertEqual(payload["episode_number"], 1)

    def test_tvdb_series_id_is_preferred_for_tvdb_episode(self):
        media = self.media(
            show_ids={"tvdb": "81189"},
            episode_ids={"tvdb": "303821"},
        )

        payload = floppy_client.build_scrobble_payload(media, "stop")

        self.assertEqual(payload["ids"], {"tvdb": "81189"})
        self.assertEqual(payload["coordinate_source"], "tvdb")

    def test_series_ids_are_used_for_progress(self):
        media = self.media(
            show_ids={"tvdb": "81189"},
            episode_ids={"tvdb": "303821"},
        )

        payload = floppy_client.build_progress_payload(media)

        self.assertEqual(payload["ids"], {"tvdb": "81189"})
        self.assertEqual(payload["coordinate_source"], "tvdb")

    def test_scrobble_does_not_mix_series_and_episode_ids(self):
        media = self.media(
            show_ids={"tvdb": "81189", "tmdb": "1396"},
            episode_ids={"tvdb": "303821"},
        )

        payload = floppy_client.build_scrobble_payload(media, "end")

        # Both providers present → no coordinate_source, all series IDs sent
        self.assertEqual(payload["ids"], {"tvdb": "81189", "tmdb": "1396"})
        self.assertNotIn("coordinate_source", payload)
        self.assertTrue(payload["completed"])

    def test_tvdb_v4_uses_series_id_not_episode_id(self):
        media = self.media(
            show_ids={"imdb": "tt32766897", "tmdb": "259140", "tvdb": "451479"},
            episode_ids={"imdb": "tt33689483", "tvdb": "10625697"},
        )

        payload = floppy_client.build_scrobble_payload(media, "end")

        # Multiple providers present → no coordinate_source, all series IDs sent
        self.assertEqual(
            payload["ids"],
            {"imdb": "tt32766897", "tmdb": "259140", "tvdb": "451479"},
        )
        self.assertNotIn("coordinate_source", payload)
        self.assertNotIn("10625697", str(payload["ids"]))

    def test_series_fallback_uses_only_the_coordinate_provider(self):
        media = self.media(
            show_ids={"tmdb": "1396", "tvdb": "81189"},
            episode_ids={"tmdb": "12345"},
        )

        scrobble = floppy_client.build_scrobble_payload(media, "stop")
        progress = floppy_client.build_progress_payload(media)

        # Both providers present → no coordinate_source, all series IDs sent
        self.assertEqual(scrobble["ids"], {"tmdb": "1396", "tvdb": "81189"})
        self.assertNotIn("coordinate_source", scrobble)
        self.assertEqual(progress["ids"], {"tmdb": "1396", "tvdb": "81189"})
        self.assertNotIn("coordinate_source", progress)

    def test_tmdb_episode_id_is_not_used_as_a_series_id(self):
        media = self.media(episode_ids={"tmdb": "12345"})

        payload = floppy_client.build_scrobble_payload(media, "stop")

        self.assertEqual(media["ids"], {})
        self.assertEqual(payload["ids"], {})
        self.assertNotIn("coordinate_source", payload)

    def test_progress_without_series_id_is_not_sent_with_episode_id(self):
        media = self.media(episode_ids={"tvdb": "303821"})

        self.assertIsNone(floppy_client.build_progress_payload(media))

    def test_movie_payload_is_unchanged(self):
        media = floppy_client.build_media(
            {"type": "movie", "label": "Movie", "uniqueid": {"tmdb": "603"}},
            total_time=100,
            current_time=25,
        )

        payload = floppy_client.build_scrobble_payload(media, "start")

        self.assertEqual(payload["ids"], {"tmdb": "603"})
        self.assertNotIn("series_title", payload)
        self.assertNotIn("coordinate_source", payload)

    def test_unknown_episode_id_is_sent_as_generic_unknown(self):
        media = self.media(show_ids={"unknown": "48866"})

        payload = floppy_client.build_scrobble_payload(media, "start")

        self.assertEqual(payload["ids"], {"unknown": "48866"})
        self.assertNotIn("coordinate_source", payload)

    def test_both_providers_present_sends_no_coordinate_source(self):
        media = self.media(
            show_ids={"tmdb": "48866", "tvdb": "268592"},
            episode_ids={"tmdb": "1269687", "tvdb": "5947380"},
        )

        payload = floppy_client.build_scrobble_payload(media, "start")

        self.assertNotIn("coordinate_source", payload)
        self.assertIn("tmdb", payload["ids"])
        self.assertIn("tvdb", payload["ids"])


class EpisodeRatingTests(unittest.TestCase):
    def test_execute_uses_dedicated_episode_score_endpoint(self):
        response = SimpleNamespace(status_code=200)
        session = SimpleNamespace(request=Mock(return_value=response))
        client = floppy_client.FloppyClient(
            base_url="http://floppy", api_key="token", session=session
        )
        operation = {
            "id": "rating-id",
            "kind": "episode_rating",
            "score": 8,
            "media": {
                "media_type": "episode",
                "ids": {"imdb": "tt32766897", "tmdb": "259140", "tvdb": "81189"},
                "series_ids": {"imdb": "tt32766897", "tmdb": "259140", "tvdb": "81189"},
                "provider_hints": ["imdb", "tmdb", "tvdb"],
                "coordinate_source": "tvdb",
                "season_number": 1,
                "episode_number": 1,
            },
        }

        self.assertIs(client.execute(operation), response)

        args, kwargs = session.request.call_args
        self.assertEqual(
            args,
            (
                "PATCH",
                "http://floppy/api/v1/media/tv/tvdb/81189/1/episodes/1/score/",
            ),
        )
        self.assertEqual(kwargs["json"], {"score": 8})
        self.assertEqual(kwargs["headers"]["Idempotency-Key"], "rating-id")
        self.assertEqual(session.request.call_count, 1)


if __name__ == "__main__":
    unittest.main()
