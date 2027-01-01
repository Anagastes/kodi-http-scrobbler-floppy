import importlib.util
import json
import sqlite3
import sys
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

ADDON_DIR = Path(__file__).parents[1] / "service.http-scrobbler-floppy"
if str(ADDON_DIR) not in sys.path:
    sys.path.insert(0, str(ADDON_DIR))

from resources.lib import floppy_client


def load_contextmenu():
    xbmc = types.ModuleType("xbmc")
    xbmc.LOGDEBUG = 0
    xbmc.LOGERROR = 3
    xbmc.log = Mock()
    xbmc.executeJSONRPC = Mock(return_value="{}")
    xbmcaddon = types.ModuleType("xbmcaddon")
    xbmcgui = types.ModuleType("xbmcgui")
    xbmcvfs = types.ModuleType("xbmcvfs")
    xbmcvfs.translatePath = lambda path: path
    stubs = {
        "xbmc": xbmc,
        "xbmcaddon": xbmcaddon,
        "xbmcgui": xbmcgui,
        "xbmcvfs": xbmcvfs,
    }
    spec = importlib.util.spec_from_file_location(
        "contextmenu_rating_test", ADDON_DIR / "contextmenu.py"
    )
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(module)
    return module


class EpisodeTag:
    def __init__(self, episode_id=7):
        self.episode_id = episode_id

    def getMediaType(self):
        return "episode"

    def getTitle(self):
        return "Pilot"

    def getSeason(self):
        return 1

    def getEpisode(self):
        return 2

    def getTVShowTitle(self):
        return "Example Show"

    def getDbId(self):
        return self.episode_id

    def getUniqueID(self, key):
        return {"tvdb": "303821"}.get(key, "")


class ContextMenuRatingTests(unittest.TestCase):
    def setUp(self):
        self.module = load_contextmenu()
        sys.listitem = SimpleNamespace(
            getVideoInfoTag=lambda: EpisodeTag(), getLabel=lambda: "Pilot"
        )

    def test_episode_rating_resolves_like_playback_with_both_series_providers(self):
        response = SimpleNamespace(
            status_code=200, text="", json=lambda: {"results": []}
        )
        session = SimpleNamespace(request=Mock(return_value=response))
        client = floppy_client.FloppyClient(
            base_url="http://floppy", api_key="token", session=session
        )
        with patch.object(
            self.module,
            "jsonrpc_request",
            side_effect=[
                {"episodedetails": {"tvshowid": 42}},
                {
                    "tvshowdetails": {
                        "uniqueid": {"tmdb": "1396", "tvdb": "81189"}
                    }
                },
            ],
        ) as rpc:
            media = self.module.media_from_listitem()
            result = client.execute({
                "id": "rating-id",
                "kind": "episode_rating",
                "score": 8,
                "media": media,
            })

        self.assertIs(result, response)
        # Both series providers present -> no forced coordinate source, the
        # shared resolver picks the first series provider like playback does.
        self.assertIsNone(media["coordinate_source"])
        self.assertEqual(
            rpc.call_args_list,
            [
                call(
                    "VideoLibrary.GetEpisodeDetails",
                    {"episodeid": 7, "properties": ["tvshowid"]},
                ),
                call(
                    "VideoLibrary.GetTVShowDetails",
                    {"tvshowid": 42, "properties": ["uniqueid"]},
                ),
            ],
        )
        session.request.assert_called_once()
        args, kwargs = session.request.call_args
        self.assertEqual(
            args,
            (
                "PATCH",
                "http://floppy/api/v1/media/tv/tmdb/1396/1/episodes/2/score/",
            ),
        )
        self.assertEqual(kwargs["json"], {"score": 8})

    def test_episode_rating_uses_tvdb_directly_when_only_tvdb_series(self):
        response = SimpleNamespace(status_code=200, text="")
        session = SimpleNamespace(request=Mock(return_value=response))
        client = floppy_client.FloppyClient(
            base_url="http://floppy", api_key="token", session=session
        )
        with patch.object(
            self.module,
            "jsonrpc_request",
            side_effect=[
                {"episodedetails": {"tvshowid": 42}},
                {"tvshowdetails": {"uniqueid": {"tvdb": "81189"}}},
            ],
        ):
            media = self.module.media_from_listitem()
            client.execute({
                "id": "rating-id",
                "kind": "episode_rating",
                "score": 8,
                "media": media,
            })

        self.assertEqual(media["coordinate_source"], "tvdb")
        args, _kwargs = session.request.call_args
        self.assertEqual(
            args,
            (
                "PATCH",
                "http://floppy/api/v1/media/tv/tvdb/81189/1/episodes/2/score/",
            ),
        )

    def test_coordinate_source_and_hints_match_playback_build_media(self):
        series_cases = [
            {"tmdb": "1396", "tvdb": "81189"},
            {"tvdb": "81189"},
            {"tmdb": "1396"},
            {},
        ]
        for series_uniqueid in series_cases:
            with self.subTest(series_uniqueid=series_uniqueid):
                with patch.object(
                    self.module,
                    "jsonrpc_request",
                    side_effect=[
                        {"episodedetails": {"tvshowid": 42}},
                        {"tvshowdetails": {"uniqueid": series_uniqueid}},
                    ],
                ):
                    media = self.module.media_from_listitem()
                playback = floppy_client.build_media(
                    {
                        "type": "episode",
                        "label": "Pilot",
                        "showtitle": "Example Show",
                        "season": 1,
                        "episode": 2,
                        "uniqueid": {"tvdb": "303821"},
                        "tvshow": {"uniqueid": series_uniqueid},
                    },
                    total_time=1200,
                    current_time=1200,
                )
                self.assertEqual(
                    media.get("coordinate_source"),
                    playback.get("coordinate_source"),
                )
                self.assertEqual(
                    media["provider_hints"], playback["provider_hints"]
                )

    def test_episode_rating_keeps_fallback_without_library_show_id(self):
        sys.listitem = SimpleNamespace(
            getVideoInfoTag=lambda: EpisodeTag(episode_id=-1),
            getLabel=lambda: "Pilot",
        )
        with patch.object(self.module, "jsonrpc_request") as rpc:
            media = self.module.media_from_listitem()

        self.assertEqual(media["series_ids"], {})
        rpc.assert_not_called()

    def test_episode_rating_keeps_fallback_without_tvshow_id(self):
        with patch.object(
            self.module,
            "jsonrpc_request",
            return_value={"episodedetails": {}},
        ) as rpc:
            media = self.module.media_from_listitem()

        self.assertEqual(media["series_ids"], {})
        self.assertIsNone(media["coordinate_source"])
        rpc.assert_called_once_with(
            "VideoLibrary.GetEpisodeDetails",
            {"episodeid": 7, "properties": ["tvshowid"]},
        )


class MovieTag:
    def getMediaType(self):
        return "movie"

    def getTitle(self):
        return "Movie"

    def getYear(self):
        return 2020

    def getUniqueID(self, key):
        return {"tmdb": "603"}.get(key, "")


class ContextMenuQueueTests(unittest.TestCase):
    def setUp(self):
        self.module = load_contextmenu()
        self.module.xbmcgui.NOTIFICATION_INFO = 1
        self.module.xbmcgui.NOTIFICATION_ERROR = 2

    def test_main_queues_rating_into_shared_database_without_http(self):
        with TemporaryDirectory() as tmp:
            sys.listitem = SimpleNamespace(
                getVideoInfoTag=lambda: MovieTag(), getLabel=lambda: "Movie"
            )
            addon = SimpleNamespace(
                getAddonInfo=lambda key: {
                    "name": "HTTP Scrobbler for Floppy",
                    "profile": tmp,
                }.get(key, ""),
                getLocalizedString=lambda key: str(key),
                getSettings=lambda: SimpleNamespace(
                    getString=lambda key: {
                        "url": "http://floppy",
                        "api_key": "token",
                    }.get(key, "")
                ),
            )
            dialog = SimpleNamespace(select=Mock(return_value=8), notification=Mock())
            with (
                patch.object(
                    self.module.xbmcaddon, "Addon", return_value=addon, create=True
                ),
                patch.object(
                    self.module.xbmcgui, "Dialog", return_value=dialog, create=True
                ),
            ):
                self.module.main()

            connection = sqlite3.connect(Path(tmp) / "queue.db")
            rows = connection.execute(
                "SELECT type, payload, status FROM event_queue"
            ).fetchall()
            connection.close()

        self.assertEqual(len(rows), 1)
        kind, payload, status = rows[0]
        self.assertEqual(kind, "movie_rating")
        self.assertEqual(json.loads(payload)["score"], 8)
        self.assertEqual(json.loads(payload)["media"]["ids"], {"tmdb": "603"})
        self.assertEqual(status, 1)
        dialog.notification.assert_called_once_with(
            "HTTP Scrobbler for Floppy", "32045", 1
        )


if __name__ == "__main__":
    unittest.main()
