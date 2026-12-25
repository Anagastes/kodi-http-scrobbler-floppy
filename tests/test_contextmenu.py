import importlib.util
import sys
import types
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch


ADDON_DIR = Path(__file__).parents[1] / "service.http-scrobbler-floppy"
if str(ADDON_DIR) not in sys.path:
    sys.path.insert(0, str(ADDON_DIR))


def load_contextmenu():
    xbmc = types.ModuleType("xbmc")
    xbmc.LOGDEBUG = 0
    xbmc.LOGERROR = 3
    xbmc.log = Mock()
    xbmc.executeJSONRPC = Mock(return_value="{}")
    xbmcaddon = types.ModuleType("xbmcaddon")
    xbmcgui = types.ModuleType("xbmcgui")
    stubs = {
        "xbmc": xbmc,
        "xbmcaddon": xbmcaddon,
        "xbmcgui": xbmcgui,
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

    def test_episode_rating_uses_library_series_ids_directly(self):
        response = SimpleNamespace(
            status_code=200, text="", json=lambda: {"results": []}
        )
        session = SimpleNamespace(request=Mock(return_value=response))
        client = self.module.FloppyClient(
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
        self.assertEqual(media["coordinate_source"], "tvdb")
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
                "http://floppy/api/v1/media/tv/tvdb/81189/1/episodes/2/score/",
            ),
        )
        self.assertEqual(kwargs["json"], {"score": 8})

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


if __name__ == "__main__":
    unittest.main()
