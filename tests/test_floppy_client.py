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

    def test_rate_episode_deadline_stops_after_timeout(self):
        call_count = 0

        def slow_request(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            import time
            time.sleep(0.1)
            return SimpleNamespace(status_code=404, text="", json=dict)

        session = SimpleNamespace(request=Mock(side_effect=slow_request))
        client = floppy_client.FloppyClient(
            base_url="http://floppy", api_key="token", session=session
        )
        client.timeout = 0
        operation = {
            "id": "rating-id",
            "kind": "episode_rating",
            "score": 8,
            "media": {
                "media_type": "episode",
                "series_title": "Example Show",
                "series_ids": {},
                "provider_hints": [],
                "season_number": 1,
                "episode_number": 1,
            },
        }

        original_deadline = floppy_client.RATING_DEADLINE_SECONDS
        floppy_client.RATING_DEADLINE_SECONDS = 0.05
        try:
            with self.assertRaises(floppy_client.FloppyApiError) as ctx:
                client.rate_episode(operation)
            self.assertIn("timed out", str(ctx.exception))
        finally:
            floppy_client.RATING_DEADLINE_SECONDS = original_deadline

        self.assertLess(call_count, 10)


class ProgressCoordinateSourceTests(unittest.TestCase):
    def _make_client(self, preferred_provider="tvdb"):
        response = SimpleNamespace(status_code=200)
        pref_response = SimpleNamespace(
            status_code=200, json=lambda: {"preferred_provider": preferred_provider}
        )
        session = SimpleNamespace(
            request=Mock(side_effect=[pref_response, response])
        )
        client = floppy_client.FloppyClient(
            base_url="http://floppy", api_key="token", session=session
        )
        return client, session

    def test_progress_query_sets_coordinate_source_when_both_ids_present(self):
        client, session = self._make_client(preferred_provider="tvdb")
        operation = {
            "id": "seek-1",
            "kind": "progress",
            "payload": {
                "media_type": "episode",
                "ids": {"tmdb": "48866", "tvdb": "268592"},
                "season_number": 4,
                "episode_number": 10,
                "position_seconds": 1200,
            },
        }

        client.execute(operation)

        # First call: provider-preference query, second call: progress PUT
        self.assertEqual(session.request.call_count, 2)
        pref_args, pref_kwargs = session.request.call_args_list[0]
        self.assertEqual(pref_args[0], "GET")
        self.assertIn("provider-preference", pref_args[1])
        self.assertEqual(pref_kwargs["params"], {"tmdb": "48866"})

        progress_args, progress_kwargs = session.request.call_args_list[1]
        self.assertEqual(progress_args[0], "PUT")
        self.assertIn("playback/progress", progress_args[1])
        self.assertEqual(progress_kwargs["json"]["coordinate_source"], "tvdb")

    def test_progress_skips_query_when_coordinate_source_already_set(self):
        response = SimpleNamespace(status_code=200)
        session = SimpleNamespace(request=Mock(return_value=response))
        client = floppy_client.FloppyClient(
            base_url="http://floppy", api_key="token", session=session
        )
        operation = {
            "id": "seek-2",
            "kind": "progress",
            "payload": {
                "media_type": "episode",
                "ids": {"tmdb": "48866", "tvdb": "268592"},
                "coordinate_source": "tmdb",
                "season_number": 4,
                "episode_number": 10,
                "position_seconds": 1200,
            },
        }

        client.execute(operation)

        # Only one call: progress PUT, no provider-preference query
        self.assertEqual(session.request.call_count, 1)
        args, kwargs = session.request.call_args
        self.assertEqual(args[0], "PUT")
        self.assertEqual(kwargs["json"]["coordinate_source"], "tmdb")

    def test_progress_queries_when_only_tmdb_id_present_no_coordinate_source(self):
        response = SimpleNamespace(status_code=200)
        pref_response = SimpleNamespace(
            status_code=200, json=lambda: {"preferred_provider": "tmdb"}
        )
        session = SimpleNamespace(
            request=Mock(side_effect=[pref_response, response])
        )
        client = floppy_client.FloppyClient(
            base_url="http://floppy", api_key="token", session=session
        )
        operation = {
            "id": "seek-3",
            "kind": "progress",
            "payload": {
                "media_type": "episode",
                "ids": {"tmdb": "48866"},
                "season_number": 4,
                "episode_number": 10,
                "position_seconds": 1200,
            },
        }

        client.execute(operation)

        # tmdb_id is present, so provider-preference is queried even though
        # only TMDB is in ids. In practice build_media() would have already
        # set coordinate_source="tmdb" in this case, so this is a fallback.
        self.assertEqual(session.request.call_count, 2)

    def test_progress_skips_query_for_movie(self):
        response = SimpleNamespace(status_code=200)
        session = SimpleNamespace(request=Mock(return_value=response))
        client = floppy_client.FloppyClient(
            base_url="http://floppy", api_key="token", session=session
        )
        operation = {
            "id": "seek-4",
            "kind": "progress",
            "payload": {
                "media_type": "movie",
                "ids": {"tmdb": "603"},
                "position_seconds": 1200,
            },
        }

        client.execute(operation)

        # Only one call: progress PUT, no provider-preference query for movies
        self.assertEqual(session.request.call_count, 1)


class RequestTimeoutTests(unittest.TestCase):
    def _client(self, responses=None):
        response = SimpleNamespace(status_code=200)
        request = (
            Mock(side_effect=responses) if responses else Mock(return_value=response)
        )
        session = SimpleNamespace(request=request)
        client = floppy_client.FloppyClient(
            base_url="http://floppy", api_key="token", session=session
        )
        return client, session

    def test_episode_scrobble_uses_default_timeout(self):
        client, session = self._client()

        client.execute(
            {
                "id": "op-1",
                "kind": "scrobble",
                "payload": {
                    "action": "start",
                    "media_type": "episode",
                    "ids": {"tmdb": "1095"},
                    "coordinate_source": "tmdb",
                },
            }
        )

        args, kwargs = session.request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(kwargs["timeout"], 10)

    def test_episode_progress_uses_default_timeout(self):
        client, session = self._client()

        client.execute(
            {
                "id": "op-2",
                "kind": "progress",
                "payload": {
                    "media_type": "episode",
                    "ids": {"tmdb": "1095"},
                    "coordinate_source": "tmdb",
                    "position_seconds": 10,
                },
            }
        )

        args, kwargs = session.request.call_args
        self.assertEqual(args[0], "PUT")
        self.assertEqual(kwargs["timeout"], 10)

    def test_failed_provider_preference_is_cached(self):
        not_found = SimpleNamespace(status_code=404, text="")
        ok = SimpleNamespace(status_code=200)
        client, session = self._client(responses=[not_found, ok, ok])
        operation = {
            "id": "op-3",
            "kind": "progress",
            "payload": {
                "media_type": "episode",
                "ids": {"tmdb": "48866"},
                "position_seconds": 10,
            },
        }

        client.execute(operation)
        client.execute({**operation, "id": "op-4"})

        pref_calls = [
            call
            for call in session.request.call_args_list
            if "provider-preference" in call.args[1]
        ]
        self.assertEqual(len(pref_calls), 1)
        self.assertEqual(session.request.call_count, 3)


class CoordinateSourceHelperTests(unittest.TestCase):
    def test_both_series_providers_leave_source_undecided(self):
        self.assertIsNone(
            floppy_client.resolve_coordinate_source(
                {"tmdb": "1396", "tvdb": "81189"}, {"tvdb": "303821"}
            )
        )

    def test_episode_tvdb_preferred_with_tvdb_series(self):
        self.assertEqual(
            floppy_client.resolve_coordinate_source({"tvdb": "81189"}, {"tvdb": "303821"}),
            "tvdb",
        )

    def test_tmdb_series_used_without_tvdb_series(self):
        self.assertEqual(
            floppy_client.resolve_coordinate_source({"tmdb": "1396"}, {}), "tmdb"
        )
        self.assertEqual(
            floppy_client.resolve_coordinate_source(
                {"tmdb": "1396"}, {"tvdb": "303821"}
            ),
            "tmdb",
        )

    def test_tvdb_series_fallback_without_tmdb(self):
        self.assertEqual(
            floppy_client.resolve_coordinate_source({"tvdb": "81189"}, {}), "tvdb"
        )

    def test_no_series_ids_means_no_coordinate_source(self):
        self.assertIsNone(
            floppy_client.resolve_coordinate_source({}, {"tvdb": "303821"})
        )

    def test_provider_hints_follow_normalized_episode_ids(self):
        self.assertEqual(
            floppy_client.episode_provider_hints({"tmdb": "1", "imdb": "tt1"}),
            ["tmdb", "imdb"],
        )
        self.assertEqual(floppy_client.episode_provider_hints({}), [])


if __name__ == "__main__":
    unittest.main()
