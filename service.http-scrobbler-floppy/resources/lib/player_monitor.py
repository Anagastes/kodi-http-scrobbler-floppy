from __future__ import annotations

import datetime
import uuid
from pathlib import Path
from time import monotonic

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from resources.lib.enums import EventType
from resources.lib.floppy_client import (
    build_media,
    build_progress_payload,
    build_scrobble_payload,
)
from resources.lib.queue_processor import QueueProcessor
from resources.lib.utils import (
    get_active_player_id,
    jsonrpc_request,
    log_message,
    show_message,
)

SEEK_END_GRACE_SECONDS = 5


class PlayerMonitor(xbmc.Player):
    def __init__(self) -> None:
        super().__init__()
        self.addon = xbmcaddon.Addon()
        profile_dir = Path(xbmcvfs.translatePath(self.addon.getAddonInfo("profile")))
        profile_dir.mkdir(parents=True, exist_ok=True)
        self.settings = None
        self.queue_processor = QueueProcessor(profile_dir.joinpath("queue.db"))
        self.total_time = None
        self.current_time = None
        self.session_id = None
        self.video_info = {}
        self.configuration_notice_shown = False
        self._insecure_url_notice_shown = False
        self._seek_started_at: float | None = None
        self._seek_target: float | None = None
        self._interval_active = False
        self._last_interval_at = 0.0
        self._interval_seconds = 60
        self.load_settings()
        self.queue_processor.start()

    def load_settings(self) -> None:
        self.settings = self.addon.getSettings()
        client = self.queue_processor.http_worker.client
        client.base_url = self.settings.getString("url")
        client.api_key = (self.settings.getString("api_key") or "").strip()
        client.debug = self.settings.getBool("debug.payload_logging")
        self.queue_processor.queue_handler.settings.retry_unfinished_on_startup = (
            self.settings.getBool("errorhandling.retry_unfinished_on_startup")
        )
        self.queue_processor.queue_handler.settings.retry_failed_on_startup = (
            self.settings.getBool("errorhandling.retry_failed_on_startup")
        )
        self.queue_processor.queue_handler.settings.mark_events_as_skipped_on_stop = (
            self.settings.getBool("errorhandling.mark_events_as_skipped_on_stop")
        )
        self.configuration_notice_shown = False
        self._interval_seconds = max(1, self.settings.getInt("interval"))
        self._check_insecure_url_warning()

    def generate_session_id(self) -> None:
        self.session_id = str(uuid.uuid4())

    def configuration_error(self) -> bool:
        if self.configuration_notice_shown:
            return True
        if not self.queue_processor.http_worker.client.base_url:
            log_message("Floppy URL not configured", level=xbmc.LOGERROR)
            show_message(self.addon.getLocalizedString(32022))
            self.configuration_notice_shown = True
            return True
        if not self.queue_processor.http_worker.client.api_key:
            log_message("Floppy API token not configured", level=xbmc.LOGERROR)
            show_message(self.addon.getLocalizedString(32023))
            self.configuration_notice_shown = True
            return True
        return False

    def _check_insecure_url_warning(self) -> None:
        if self._insecure_url_notice_shown:
            return
        base_url = self.queue_processor.http_worker.client.base_url
        api_key = self.queue_processor.http_worker.client.api_key
        if not base_url or not api_key:
            return
        if not base_url.startswith("http://"):
            return
        log_message(
            "Floppy URL uses unencrypted http:// - API token will be transmitted in plaintext",
            level=xbmc.LOGWARNING,
        )
        show_message(self.addon.getLocalizedString(32046))
        self._insecure_url_notice_shown = True

    def current_media(self) -> dict | None:
        return build_media(self.video_info, self.total_time, self.current_time)

    def rating_for_event(self, event_type: EventType, media: dict) -> int | None:
        if event_type not in (EventType.STOP, EventType.END):
            return None
        if not self.settings.getBool(f"rating.event.{event_type.value}"):
            return None
        media_type = media.get("media_type")
        if not self.settings.getBool(f"rating.mediatype.{media_type}"):
            return None
        progress = media.get("progress_percent")
        if progress is None or progress < self.settings.getInt("rating.min_percentage"):
            log_message(
                f"Rating skipped for {event_type.value}: progress={progress}, "
                f"min_percentage={self.settings.getInt('rating.min_percentage')}",
                level=xbmc.LOGDEBUG,
            )
            return None
        rating = xbmcgui.Dialog().select(
            heading=self.addon.getLocalizedString(32029),
            list=[
                f"{value} – {self.addon.getLocalizedString(32030 + value)}"
                for value in range(11)
            ],
        )
        if rating < 0:
            log_message("Rating dialog aborted", level=xbmc.LOGDEBUG)
            return None
        return rating

    def operation(
        self,
        kind: str,
        event_type: EventType,
        media: dict,
        payload: dict | None = None,
        score: int | None = None,
    ) -> dict:
        return {
            "id": str(uuid.uuid4()),
            "session_id": self.session_id,
            "kind": kind,
            "event": event_type.value,
            "media": media,
            "payload": payload,
            "score": score,
        }

    def send_request(self, event_type: EventType) -> None:
        send_event = self.settings.getBool(f"event.{event_type.value}")
        wants_rating = event_type in (EventType.STOP, EventType.END) and (
            self.settings.getBool(f"rating.event.{event_type.value}")
        )
        if not send_event and not wants_rating:
            return
        if self.configuration_error():
            return
        media = self.current_media()
        if not media:
            return
        media_type = media.get("media_type")
        mediatype_enabled = self.settings.getBool(f"mediatype.{media_type}")
        if event_type in (EventType.SEEK, EventType.INTERVAL):
            if not send_event or not mediatype_enabled:
                return
            if not media.get("ids"):
                log_message(
                    "No Floppy-compatible provider ID found", level=xbmc.LOGERROR
                )
                return
            payload = build_progress_payload(media)
            if not payload:
                return
            self.queue_processor.queue_handler.add_event(
                self.operation("progress", event_type, media, payload)
            )
            return
        if send_event and not mediatype_enabled:
            send_event = False
        if send_event and not media.get("ids"):
            log_message("No Floppy-compatible provider ID found", level=xbmc.LOGERROR)
            send_event = False
        if send_event:
            played_at = None
            if event_type in (EventType.STOP, EventType.END):
                played_at = datetime.datetime.now().astimezone().isoformat()
            payload = build_scrobble_payload(
                media, event_type.value, played_at=played_at
            )
            self.queue_processor.queue_handler.add_event(
                self.operation("scrobble", event_type, media, payload)
            )
        if wants_rating:
            rating = self.rating_for_event(event_type, media)
            if rating is not None:
                rating_kind = (
                    "movie_rating" if media_type == "movie" else "episode_rating"
                )
                self.queue_processor.queue_handler.add_event(
                    self.operation(rating_kind, event_type, media, score=rating)
                )

    def fetch_video_info(self) -> dict | None:
        player_id = get_active_player_id()
        if player_id is None:
            player_id = 1
            log_message(
                "No active player via JSON-RPC, falling back to playerid 1",
                level=xbmc.LOGDEBUG,
            )
        try:
            video_info = (
                jsonrpc_request(
                    "Player.GetItem",
                    {
                        "playerid": player_id,
                        "properties": [
                            "tvshowid",
                            "showtitle",
                            "season",
                            "episode",
                            "firstaired",
                            "premiered",
                            "year",
                            "uniqueid",
                        ],
                    },
                )
                or {}
            ).get("item")
        except Exception:  # noqa: BLE001
            video_info = None
        if not video_info or not isinstance(video_info, dict):
            return None
        if video_info.get("type") == "episode":
            try:
                video_info["tvshow"] = (
                    jsonrpc_request(
                        "VideoLibrary.GetTVShowDetails",
                        {
                            "tvshowid": video_info.get("tvshowid"),
                            "properties": ["uniqueid"],
                        },
                    )
                    or {}
                ).get("tvshowdetails")
            except Exception:  # noqa: BLE001
                video_info["tvshow"] = None
        return video_info

    def start_interval_timer(self) -> None:
        self._interval_active = True
        self._last_interval_at = monotonic()

    def stop_interval_timer(self) -> None:
        self._interval_active = False

    def check_interval(self) -> None:
        if not self._interval_active:
            return
        if not self.video_info or not self.isPlaying():
            return
        now = monotonic()
        if now - self._last_interval_at < self._interval_seconds:
            return
        self._last_interval_at = now
        self.onInterval()

    def reset_time(self) -> None:
        self.total_time = None
        self.current_time = None
        self._seek_started_at = None
        self._seek_target = None

    def update_time(self, force: bool = False) -> None:
        if not force and not self.isPlaying():
            return
        try:
            total_time = self.getTotalTime()
            current_time = self.getTime()
        except RuntimeError:
            return
        if total_time and total_time > 0:
            self.total_time = total_time
            self.current_time = current_time

    def onAVStarted(self) -> None:
        self.video_info = self.fetch_video_info()
        self.generate_session_id()
        self.reset_time()
        self.update_time()
        self.send_request(EventType.START)
        self.start_interval_timer()

    def onAVChange(self) -> None:
        current_video_info = self.fetch_video_info()
        if self.video_info and current_video_info != self.video_info:
            self.send_request(EventType.STOP)
            self.stop_interval_timer()
            self.video_info = current_video_info
            self.generate_session_id()
            self.reset_time()
        self.update_time()

    def onPlayBackPaused(self) -> None:
        if not self.video_info:
            return
        self.update_time()
        self.send_request(EventType.PAUSE)
        self.stop_interval_timer()

    def onPlayBackResumed(self) -> None:
        if not self.video_info:
            return
        self.update_time()
        self.send_request(EventType.RESUME)
        self.start_interval_timer()

    def onPlayBackStopped(self) -> None:
        if not self.video_info:
            return
        self.update_time(force=True)
        self.send_request(EventType.STOP)
        self.video_info = None
        self.stop_interval_timer()
        self._seek_started_at = None
        self._seek_target = None

    def onPlayBackEnded(self) -> None:
        if not self.video_info:
            return
        self.update_time(force=True)
        if self._seek_ended_early():
            self.send_request(EventType.STOP)
        else:
            self.current_time = self.total_time
            self.send_request(EventType.END)
        self.video_info = None
        self.stop_interval_timer()
        self._seek_started_at = None
        self._seek_target = None

    def _seek_ended_early(self) -> bool:
        if (
            self._seek_started_at is None
            or self._seek_target is None
            or not self.total_time
        ):
            return False
        remaining = max(0, self.total_time - self._seek_target)
        if remaining <= 1:
            return False
        elapsed = max(0, monotonic() - self._seek_started_at)
        return elapsed < min(SEEK_END_GRACE_SECONDS, remaining - 1)

    def onPlayBackSeek(self, time: int, seekOffset: int) -> None:
        if not self.video_info:
            return
        self.update_time()
        self.current_time = time / 1000
        self._seek_target = self.current_time
        self._seek_started_at = monotonic()
        self.send_request(EventType.SEEK)

    def onPlayBackSeekChapter(self, chapter: int) -> None:
        if not self.video_info:
            return
        self.update_time()
        self.send_request(EventType.SEEK)

    def onInterval(self) -> None:
        if not self.video_info or not self.isPlaying():
            return
        self.update_time()
        if not self.settings.getBool("event.interval"):
            return
        self.send_request(EventType.INTERVAL)

    def onAbortRequested(self) -> None:
        self.stop_interval_timer()
        self.queue_processor.stop()
        self.queue_processor.join(timeout=5.0)
