import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ADDON_DIR = Path(__file__).parents[1] / "service.http-scrobbler-floppy"
MODULE_PATH = ADDON_DIR / "resources" / "lib" / "player_monitor.py"
if str(ADDON_DIR) not in sys.path:
    sys.path.insert(0, str(ADDON_DIR))


def load_player_monitor():
    xbmc = types.ModuleType("xbmc")
    xbmc.Player = type("Player", (), {"__init__": lambda self: None})
    xbmc.LOGDEBUG = 0
    xbmc.LOGINFO = 1
    xbmc.LOGWARNING = 2
    xbmc.LOGERROR = 3
    xbmcaddon = types.ModuleType("xbmcaddon")
    xbmcaddon.Addon = object
    xbmcgui = types.ModuleType("xbmcgui")
    xbmcgui.Dialog = object
    xbmcvfs = types.ModuleType("xbmcvfs")
    xbmcvfs.translatePath = lambda path: path
    stubs = {
        "xbmc": xbmc,
        "xbmcaddon": xbmcaddon,
        "xbmcgui": xbmcgui,
        "xbmcvfs": xbmcvfs,
    }
    spec = importlib.util.spec_from_file_location("player_monitor_seek_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(module)
    return module


def make_monitor(module):
    monitor = module.PlayerMonitor.__new__(module.PlayerMonitor)
    monitor.video_info = {
        "type": "movie",
        "label": "Movie",
        "uniqueid": {"tmdb": "603"},
    }
    monitor.total_time = 1200
    monitor.current_time = 488
    monitor.session_id = "session"
    monitor.configuration_notice_shown = False
    monitor.settings = SimpleNamespace(
        getBool=lambda key: not key.startswith("rating.")
    )
    add_event = Mock()
    monitor.queue_processor = SimpleNamespace(
        http_worker=SimpleNamespace(
            client=SimpleNamespace(base_url="http://floppy", api_key="token")
        ),
        queue_handler=SimpleNamespace(add_event=add_event),
    )
    monitor.update_time = Mock()
    monitor._interval_active = False
    monitor._last_interval_at = 0.0
    monitor._interval_seconds = 60
    monitor._seek_started_at = None
    monitor._seek_target = None
    return monitor, add_event


class PlayerMonitorSeekTests(unittest.TestCase):
    def test_seek_payload_converts_kodi_milliseconds_when_player_time_is_stale(self):
        module = load_player_monitor()
        monitor, add_event = make_monitor(module)

        monitor.onPlayBackSeek(10000, -478000)

        monitor.update_time.assert_called_once_with()
        self.assertEqual(add_event.call_count, 1)
        operation = add_event.call_args.args[0]
        self.assertEqual(operation["kind"], "progress")
        self.assertEqual(operation["event"], "seek")
        self.assertEqual(operation["payload"]["position_seconds"], 10)
        self.assertEqual(operation["payload"]["duration_seconds"], 1200)

        add_event.reset_mock()
        monitor.send_request(module.EventType.INTERVAL)
        self.assertEqual(add_event.call_count, 1)
        self.assertEqual(add_event.call_args.args[0]["kind"], "progress")

        add_event.reset_mock()
        monitor.send_request(module.EventType.STOP)
        self.assertEqual(add_event.call_count, 1)
        stop = add_event.call_args.args[0]
        self.assertEqual(stop["payload"]["position_seconds"], 10)
        self.assertIs(stop["payload"]["completed"], False)

    def test_end_immediately_after_rewind_is_not_completed(self):
        module = load_player_monitor()
        monitor, add_event = make_monitor(module)
        monitor.onPlayBackSeek(10000, -478000)
        add_event.reset_mock()

        with patch.object(
            module, "monotonic", return_value=monitor._seek_started_at + 1
        ):
            monitor.onPlayBackEnded()

        operation = add_event.call_args.args[0]
        self.assertEqual(operation["event"], "stop")
        self.assertEqual(operation["payload"]["position_seconds"], 10)
        self.assertIs(operation["payload"]["completed"], False)

    def test_natural_end_after_rewind_remains_completed(self):
        module = load_player_monitor()
        monitor, add_event = make_monitor(module)
        monitor.onPlayBackSeek(10000, -478000)
        add_event.reset_mock()

        with patch.object(
            module, "monotonic", return_value=monitor._seek_started_at + 1200
        ):
            monitor.onPlayBackEnded()

        operation = add_event.call_args.args[0]
        self.assertEqual(operation["event"], "end")
        self.assertEqual(operation["payload"]["position_seconds"], 1200)
        self.assertIs(operation["payload"]["completed"], True)

    def test_episode_rating_uses_dedicated_rating_operation(self):
        module = load_player_monitor()
        monitor, add_event = make_monitor(module)
        monitor.video_info = {
            "type": "episode",
            "label": "Pilot",
            "showtitle": "Example Show",
            "season": 1,
            "episode": 1,
            "uniqueid": {"tvdb": "303821"},
            "tvshow": {"uniqueid": {"tvdb": "81189"}},
        }
        monitor.current_time = 1200
        monitor.addon = SimpleNamespace(getLocalizedString=lambda _key: "Rating")
        monitor.settings = SimpleNamespace(
            getBool=lambda key: {
                "event.end": True,
                "mediatype.episode": True,
                "rating.event.end": True,
                "rating.mediatype.episode": True,
            }.get(key, False),
            getInt=lambda _key: 70,
        )
        dialog = SimpleNamespace(select=Mock(return_value=8))

        with patch.object(module.xbmcgui, "Dialog", return_value=dialog):
            monitor.send_request(module.EventType.END)

        self.assertEqual(add_event.call_count, 2)
        scrobble, rating = [call.args[0] for call in add_event.call_args_list]
        self.assertEqual(scrobble["kind"], "scrobble")
        self.assertNotIn("score", scrobble["payload"])
        self.assertEqual(rating["kind"], "episode_rating")
        self.assertEqual(rating["score"], 8)
        self.assertEqual(rating["media"]["series_ids"], {"tvdb": "81189"})


class PlayerMonitorRatingTests(unittest.TestCase):
    def make_rating_monitor(self, module, video_info, event_enabled):
        monitor, add_event = make_monitor(module)
        monitor.video_info = video_info
        monitor.addon = SimpleNamespace(getLocalizedString=lambda _key: "Rating")
        monitor.settings = SimpleNamespace(
            getBool=lambda key: {
                "mediatype.movie": True,
                "mediatype.episode": True,
                "rating.event.stop": True,
                "rating.event.end": True,
                "rating.mediatype.movie": True,
                "rating.mediatype.episode": True,
                f"event.{event_enabled}": event_enabled in ("stop", "end"),
            }.get(key, False),
            getInt=lambda _key: 0,
        )
        dialog = SimpleNamespace(select=Mock(return_value=8))
        return monitor, add_event, dialog

    def test_rating_prompt_works_when_stop_scrobble_disabled(self):
        module = load_player_monitor()
        monitor, add_event, dialog = self.make_rating_monitor(
            module,
            {"type": "movie", "label": "Movie", "uniqueid": {"tmdb": "603"}},
            event_enabled="end",
        )

        with patch.object(module.xbmcgui, "Dialog", return_value=dialog):
            monitor.send_request(module.EventType.STOP)

        self.assertEqual(add_event.call_count, 1)
        operation = add_event.call_args.args[0]
        self.assertEqual(operation["kind"], "movie_rating")
        self.assertEqual(operation["score"], 8)

    def test_rating_prompt_works_without_provider_ids(self):
        module = load_player_monitor()
        monitor, add_event, dialog = self.make_rating_monitor(
            module,
            {"type": "movie", "label": "Movie", "uniqueid": {}},
            event_enabled="stop",
        )

        with patch.object(module.xbmcgui, "Dialog", return_value=dialog):
            monitor.send_request(module.EventType.STOP)

        self.assertEqual(add_event.call_count, 1)
        operation = add_event.call_args.args[0]
        self.assertEqual(operation["kind"], "movie_rating")
        self.assertEqual(operation["score"], 8)

    def test_stop_scrobble_is_queued_before_rating_dialog(self):
        module = load_player_monitor()
        monitor, add_event, dialog = self.make_rating_monitor(
            module,
            {"type": "movie", "label": "Movie", "uniqueid": {"tmdb": "603"}},
            event_enabled="stop",
        )

        with patch.object(module.xbmcgui, "Dialog", return_value=dialog):
            monitor.send_request(module.EventType.STOP)

        self.assertEqual(add_event.call_count, 2)
        scrobble, rating = [call.args[0] for call in add_event.call_args_list]
        self.assertEqual(scrobble["kind"], "scrobble")
        self.assertEqual(rating["kind"], "movie_rating")


    def test_rating_prompt_ignores_scrobbling_mediatype_toggle(self):
        module = load_player_monitor()
        monitor, add_event, dialog = self.make_rating_monitor(
            module,
            {"type": "movie", "label": "Movie", "uniqueid": {"tmdb": "603"}},
            event_enabled="stop",
        )
        monitor.settings = SimpleNamespace(
            getBool=lambda key: {
                "event.stop": True,
                "mediatype.movie": False,
                "rating.event.stop": True,
                "rating.mediatype.movie": True,
            }.get(key, False),
            getInt=lambda _key: 0,
        )

        with patch.object(module.xbmcgui, "Dialog", return_value=dialog):
            monitor.send_request(module.EventType.STOP)

        dialog.select.assert_called_once()
        self.assertEqual(add_event.call_count, 1)
        operation = add_event.call_args.args[0]
        self.assertEqual(operation["kind"], "movie_rating")
        self.assertEqual(operation["score"], 8)

    def test_rating_prompt_works_with_all_scrobbling_toggles_disabled(self):
        module = load_player_monitor()
        monitor, add_event, dialog = self.make_rating_monitor(
            module,
            {"type": "movie", "label": "Movie", "uniqueid": {"tmdb": "603"}},
            event_enabled="stop",
        )
        monitor.settings = SimpleNamespace(
            getBool=lambda key: {
                "rating.event.stop": True,
                "rating.mediatype.movie": True,
            }.get(key, False),
            getInt=lambda _key: 0,
        )

        with patch.object(module.xbmcgui, "Dialog", return_value=dialog):
            monitor.send_request(module.EventType.STOP)

        dialog.select.assert_called_once()
        self.assertEqual(add_event.call_count, 1)
        self.assertEqual(add_event.call_args.args[0]["kind"], "movie_rating")


class FetchVideoInfoTests(unittest.TestCase):
    def test_falls_back_to_player_1_when_active_player_lookup_fails(self):
        module = load_player_monitor()
        monitor = module.PlayerMonitor.__new__(module.PlayerMonitor)

        with (
            patch.object(module, "get_active_player_id", return_value=None),
            patch.object(
                module,
                "jsonrpc_request",
                return_value={"item": {"type": "movie", "label": "Movie"}},
            ) as rpc,
        ):
            result = monitor.fetch_video_info()

        self.assertEqual(result, {"type": "movie", "label": "Movie"})
        rpc.assert_called_once()
        self.assertEqual(rpc.call_args.args[0], "Player.GetItem")
        self.assertEqual(rpc.call_args.args[1]["playerid"], 1)

    def test_uses_dynamic_player_id_when_available(self):
        module = load_player_monitor()
        monitor = module.PlayerMonitor.__new__(module.PlayerMonitor)

        with (
            patch.object(module, "get_active_player_id", return_value=2),
            patch.object(
                module,
                "jsonrpc_request",
                return_value={"item": {"type": "movie", "label": "Movie"}},
            ) as rpc,
        ):
            monitor.fetch_video_info()

        self.assertEqual(rpc.call_args.args[1]["playerid"], 2)

    def test_returns_none_when_item_request_fails(self):
        module = load_player_monitor()
        monitor = module.PlayerMonitor.__new__(module.PlayerMonitor)

        with (
            patch.object(module, "get_active_player_id", return_value=1),
            patch.object(module, "jsonrpc_request", return_value=None),
        ):
            self.assertIsNone(monitor.fetch_video_info())


class UpdateTimeTests(unittest.TestCase):
    def make_monitor(self, module):
        monitor = module.PlayerMonitor.__new__(module.PlayerMonitor)
        monitor.total_time = 1200
        monitor.current_time = 100
        return monitor

    def test_ignores_zero_total_time_and_keeps_previous_values(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module)
        monitor.isPlaying = Mock(return_value=True)
        monitor.getTotalTime = Mock(return_value=0)
        monitor.getTime = Mock(return_value=0)

        monitor.update_time()

        self.assertEqual(monitor.total_time, 1200)
        self.assertEqual(monitor.current_time, 100)

    def test_force_refreshes_when_not_playing(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module)
        monitor.isPlaying = Mock(return_value=False)
        monitor.getTotalTime = Mock(return_value=1200)
        monitor.getTime = Mock(return_value=600)

        monitor.update_time(force=True)

        self.assertEqual(monitor.total_time, 1200)
        self.assertEqual(monitor.current_time, 600)

    def test_skips_refresh_when_not_playing_without_force(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module)
        monitor.isPlaying = Mock(return_value=False)
        monitor.getTotalTime = Mock()

        monitor.update_time()

        monitor.getTotalTime.assert_not_called()
        self.assertEqual(monitor.total_time, 1200)

    def test_keeps_values_on_runtime_error(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module)
        monitor.isPlaying = Mock(return_value=True)
        monitor.getTotalTime = Mock(side_effect=RuntimeError())

        monitor.update_time()

        self.assertEqual(monitor.total_time, 1200)
        self.assertEqual(monitor.current_time, 100)


class RatingSkipTests(unittest.TestCase):
    def test_logs_skip_reason_when_progress_below_minimum(self):
        module = load_player_monitor()
        monitor, add_event = make_monitor(module)
        monitor.video_info = {
            "type": "movie",
            "label": "Movie",
            "uniqueid": {"tmdb": "603"},
        }
        monitor.addon = SimpleNamespace(getLocalizedString=lambda _key: "Rating")
        monitor.settings = SimpleNamespace(
            getBool=lambda key: {
                "event.stop": True,
                "mediatype.movie": True,
                "rating.event.stop": True,
                "rating.mediatype.movie": True,
            }.get(key, False),
            getInt=lambda _key: 70,
        )
        dialog = SimpleNamespace(select=Mock(return_value=8))

        with (
            patch.object(module.xbmcgui, "Dialog", return_value=dialog),
            patch.object(module, "log_message") as log,
        ):
            monitor.send_request(module.EventType.STOP)

        dialog.select.assert_not_called()
        add_event.assert_called_once()
        self.assertTrue(
            any("Rating skipped" in str(call.args[0]) for call in log.call_args_list)
        )


class AVChangeTests(unittest.TestCase):
    def make_monitor(self, module, video_info):
        monitor = module.PlayerMonitor.__new__(module.PlayerMonitor)
        monitor.video_info = video_info
        monitor.fetch_video_info = Mock()
        monitor.send_request = Mock()
        monitor.stop_interval_timer = Mock()
        monitor.generate_session_id = Mock()
        monitor.reset_time = Mock()
        monitor.update_time = Mock()
        return monitor

    def test_avchange_without_item_sends_stop_like_1_3_9(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module, {"type": "movie", "label": "A"})
        monitor.fetch_video_info.return_value = None

        monitor.onAVChange()

        monitor.send_request.assert_called_once_with(module.EventType.STOP)
        self.assertIsNone(monitor.video_info)

    def test_avchange_with_same_item_sends_no_stop(self):
        module = load_player_monitor()
        info = {"type": "movie", "label": "A"}
        monitor = self.make_monitor(module, dict(info))
        monitor.fetch_video_info.return_value = dict(info)

        monitor.onAVChange()

        monitor.send_request.assert_not_called()

    def test_avchange_with_new_item_sends_stop(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module, {"type": "movie", "label": "A"})
        monitor.fetch_video_info.return_value = {"type": "movie", "label": "B"}

        monitor.onAVChange()

        monitor.send_request.assert_called_once_with(module.EventType.STOP)
        self.assertEqual(monitor.video_info, {"type": "movie", "label": "B"})


class IntervalTests(unittest.TestCase):
    def make_monitor(self, module, interval_enabled):
        monitor = module.PlayerMonitor.__new__(module.PlayerMonitor)
        monitor.video_info = {"type": "movie", "label": "A"}
        monitor.isPlaying = Mock(return_value=True)
        monitor.update_time = Mock()
        monitor.send_request = Mock()
        monitor.settings = SimpleNamespace(
            getBool=lambda key: key == "event.interval" and interval_enabled
        )
        return monitor

    def test_interval_updates_time_but_sends_no_event_when_disabled(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module, interval_enabled=False)

        monitor.onInterval()

        monitor.update_time.assert_called_once_with()
        monitor.send_request.assert_not_called()

    def test_interval_sends_event_when_enabled(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module, interval_enabled=True)

        monitor.onInterval()

        monitor.update_time.assert_called_once_with()
        monitor.send_request.assert_called_once_with(module.EventType.INTERVAL)


class CheckIntervalTests(unittest.TestCase):
    def make_monitor(self, module):
        monitor = module.PlayerMonitor.__new__(module.PlayerMonitor)
        monitor.video_info = {"type": "movie", "label": "A"}
        monitor.isPlaying = Mock(return_value=True)
        monitor.onInterval = Mock()
        monitor._interval_active = False
        monitor._last_interval_at = 0.0
        monitor._interval_seconds = 60
        return monitor

    def test_check_interval_does_nothing_when_inactive(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module)
        monitor._interval_active = False

        monitor.check_interval()

        monitor.onInterval.assert_not_called()

    def test_check_interval_does_nothing_when_not_playing(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module)
        monitor._interval_active = True
        monitor.isPlaying = Mock(return_value=False)

        monitor.check_interval()

        monitor.onInterval.assert_not_called()

    def test_check_interval_does_nothing_before_interval_elapses(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module)
        monitor._interval_active = True
        monitor._last_interval_at = module.monotonic()

        monitor.check_interval()

        monitor.onInterval.assert_not_called()

    def test_check_interval_fires_after_interval_elapses(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module)
        monitor._interval_active = True
        monitor._last_interval_at = module.monotonic() - 61

        monitor.check_interval()

        monitor.onInterval.assert_called_once()

    def test_check_interval_updates_last_interval_at(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module)
        monitor._interval_active = True
        monitor._last_interval_at = module.monotonic() - 61
        before = monitor._last_interval_at

        monitor.check_interval()

        self.assertGreater(monitor._last_interval_at, before)


class InsecureUrlWarningTests(unittest.TestCase):
    def make_monitor(self, module, base_url, api_key):
        monitor = module.PlayerMonitor.__new__(module.PlayerMonitor)
        monitor._insecure_url_notice_shown = False
        monitor.addon = SimpleNamespace(getLocalizedString=lambda _key: "Warning")
        client = SimpleNamespace(base_url=base_url, api_key=api_key)
        monitor.queue_processor = SimpleNamespace(
            http_worker=SimpleNamespace(client=client)
        )
        return monitor

    def test_no_warning_for_https_url(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module, "https://floppy.example.org", "token")

        with patch.object(module, "show_message") as show:
            monitor._check_insecure_url_warning()

        show.assert_not_called()
        self.assertFalse(monitor._insecure_url_notice_shown)

    def test_no_warning_without_api_key(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module, "http://floppy.local", "")

        with patch.object(module, "show_message") as show:
            monitor._check_insecure_url_warning()

        show.assert_not_called()
        self.assertFalse(monitor._insecure_url_notice_shown)

    def test_warning_shown_for_http_url_with_api_key(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module, "http://floppy.local", "token")

        with patch.object(module, "show_message") as show:
            monitor._check_insecure_url_warning()

        show.assert_called_once()
        self.assertTrue(monitor._insecure_url_notice_shown)

    def test_warning_shown_only_once(self):
        module = load_player_monitor()
        monitor = self.make_monitor(module, "http://floppy.local", "token")

        with patch.object(module, "show_message") as show:
            monitor._check_insecure_url_warning()
            monitor._check_insecure_url_warning()

        show.assert_called_once()


if __name__ == "__main__":
    unittest.main()
