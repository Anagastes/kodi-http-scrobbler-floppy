from __future__ import annotations

import contextlib
import re
import threading
import time
from typing import Any
from urllib.parse import quote

import requests

try:
    from resources.lib.floppy_fallback import is_retryable_response, run_with_fallback
except ImportError:
    from floppy_fallback import is_retryable_response, run_with_fallback

TV_SEARCH_TIMEOUT = 45
RATING_DEADLINE_SECONDS = 50


class FloppyApiError(Exception):
    def __init__(self, message: str, response: Any = None) -> None:
        super().__init__(message)
        self.response = response


def normalize_base_url(url: str) -> str:
    value = (url or "").strip().rstrip("/")
    if not value:
        return ""
    if value.endswith("/api/v1"):
        return value
    if value.endswith("/api"):
        return value + "/v1"
    return value + "/api/v1"


def normalize_ids(raw: Any, media_type: str) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    result: dict[str, str] = {}
    for key, value in raw.items():
        normalized_key = str(key).lower()
        if normalized_key in ("tmdb", "imdb", "tvdb") and value is not None:
            normalized_value = str(value).strip()
            if normalized_value:
                result[normalized_key] = normalized_value
    if result:
        return result
    unknown = raw.get("unknown")
    if unknown is None:
        return result
    value = str(unknown).strip()
    if not value:
        return result
    if value.startswith("tt"):
        result["imdb"] = value
    elif value.isdigit() and media_type == "movie":
        result["tmdb"] = value
    elif value.isdigit() and media_type == "episode":
        result["unknown"] = value
    return result


def _seconds(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    with contextlib.suppress(TypeError, ValueError, OverflowError):
        return max(0, int(float(value)))
    return None


def _compact(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if value is not None}


def resolve_coordinate_source(
    series_ids: dict[str, Any], episode_ids: dict[str, Any]
) -> str | None:
    if series_ids.get("tvdb") and series_ids.get("tmdb"):
        return None
    if episode_ids.get("tvdb") and series_ids.get("tvdb"):
        return "tvdb"
    if series_ids.get("tmdb"):
        return "tmdb"
    if series_ids.get("tvdb"):
        return "tvdb"
    return None


def episode_provider_hints(episode_ids: dict[str, Any]) -> list[str]:
    return [key for key in ("tmdb", "tvdb", "imdb") if episode_ids.get(key)]


def build_media(
    video_info: dict[str, Any], total_time: Any = None, current_time: Any = None
) -> dict[str, Any] | None:
    if not isinstance(video_info, dict):
        return None
    media_type = video_info.get("type")
    if media_type not in ("movie", "episode"):
        return None
    duration = _seconds(total_time)
    position = _seconds(current_time)
    progress = None
    if duration and position is not None:
        progress = min(100.0, round((position / duration) * 100, 2))
    media: dict[str, Any] = {
        "media_type": media_type,
        "ids": normalize_ids(video_info.get("uniqueid"), media_type),
        "title": video_info.get("label") or video_info.get("title"),
        "year": video_info.get("year"),
        "premiered": video_info.get("premiered"),
        "duration_seconds": duration,
        "position_seconds": position,
        "progress_percent": progress,
    }
    if media_type == "episode":
        show = video_info.get("tvshow") or {}
        series_ids = normalize_ids(show.get("uniqueid"), media_type)
        episode_ids = normalize_ids(video_info.get("uniqueid"), media_type)
        direct_episode_ids = {
            key: episode_ids[key] for key in ("tvdb", "imdb") if episode_ids.get(key)
        }
        media.update(
            {
                "ids": series_ids or direct_episode_ids,
                "series_ids": series_ids,
                "episode_ids": episode_ids,
                "provider_hints": episode_provider_hints(episode_ids),
                "series_title": video_info.get("showtitle"),
                "season_number": video_info.get("season"),
                "episode_number": video_info.get("episode"),
            }
        )
        coordinate_source = resolve_coordinate_source(series_ids, episode_ids)
        if coordinate_source:
            media["coordinate_source"] = coordinate_source
    return media


def _episode_fields(
    media: dict[str, Any], *, direct_episode: bool = False
) -> dict[str, Any]:
    if media.get("media_type") != "episode":
        return {}
    return _compact(
        {
            "series_title": media.get("series_title"),
            "season_number": media.get("season_number"),
            "episode_number": media.get("episode_number"),
            "coordinate_source": (
                None if direct_episode else media.get("coordinate_source")
            ),
            "_episode_ids": dict(media.get("episode_ids") or {}),
        }
    )


def _coordinate_series_ids(media: dict[str, Any]) -> dict[str, str]:
    series_ids = dict(media.get("series_ids") or {})
    source = media.get("coordinate_source")
    if source in ("tmdb", "tvdb") and series_ids.get(source):
        return {source: series_ids[source]}
    return series_ids


def _scrobble_episode_ids(media: dict[str, Any]) -> tuple[dict[str, str], bool]:
    series_ids = _coordinate_series_ids(media)
    if series_ids:
        return series_ids, False
    episode_ids = media.get("episode_ids") or {}
    direct_ids = {
        key: episode_ids[key] for key in ("tvdb", "imdb") if episode_ids.get(key)
    }
    if direct_ids:
        return direct_ids, True
    return {}, False


def build_scrobble_payload(
    media: dict[str, Any],
    event: str,
    played_at: str | None = None,
    score: int | None = None,
) -> dict[str, Any]:
    event = getattr(event, "value", event)
    actions = {
        "start": "start",
        "resume": "start",
        "pause": "pause",
        "stop": "stop",
        "end": "stop",
    }
    if event not in actions:
        raise ValueError(f"Unsupported scrobble event: {event}")
    ids = dict(media.get("ids") or {})
    direct_episode = False
    if media.get("media_type") == "episode":
        ids, direct_episode = _scrobble_episode_ids(media)
    payload: dict[str, Any] = {
        "action": actions[event],
        "media_type": media.get("media_type"),
        "ids": ids,
        "title": media.get("title"),
        "position_seconds": media.get("position_seconds"),
        "duration_seconds": media.get("duration_seconds"),
        "progress_percent": media.get("progress_percent"),
    }
    payload.update(_episode_fields(media, direct_episode=direct_episode))
    if event in ("stop", "end"):
        payload["completed"] = event == "end"
        payload["played_at"] = played_at
    if score is not None and media.get("media_type") == "episode":
        payload["score"] = score
    return _compact(payload)


def build_progress_payload(media: dict[str, Any]) -> dict[str, Any] | None:
    ids = dict(media.get("ids") or {})
    if media.get("media_type") == "episode":
        ids = _coordinate_series_ids(media)
    if media.get("position_seconds") is None or not ids:
        return None
    payload: dict[str, Any] = {
        "media_type": media.get("media_type"),
        "ids": ids,
        "position_seconds": media.get("position_seconds"),
        "duration_seconds": media.get("duration_seconds"),
        "completed": False,
    }
    payload.update(_episode_fields(media))
    return _compact(payload)


def _response_json(response: Any) -> dict[str, Any]:
    try:
        value = response.json()
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def ensure_success(response: Any) -> Any:
    if response.status_code >= 400:
        text = (response.text or "")[:500]
        raise FloppyApiError(
            f"Floppy returned HTTP {response.status_code}: {text}", response
        )
    return response


def _normalized_title(value: Any) -> str:
    title = re.sub(r"\s*\(\d{4}\)\s*$", "", str(value or ""))
    return " ".join(title.casefold().split())


class FloppyClient:
    def __init__(
        self,
        base_url: str = "",
        api_key: str = "",
        timeout: int = 10,
        session: Any = None,
        debug: bool = False,
    ) -> None:
        self._lock = threading.Lock()
        self._base_url = normalize_base_url(base_url)
        self._api_key = api_key
        self.timeout = timeout
        self.session = session or requests.Session()
        self._debug = debug
        self._provider_cache: dict[str, tuple[str | None, float]] = {}

    @property
    def base_url(self) -> str:
        with self._lock:
            return self._base_url

    @base_url.setter
    def base_url(self, value: str) -> None:
        with self._lock:
            self._base_url = normalize_base_url(value)

    @property
    def api_key(self) -> str:
        with self._lock:
            return self._api_key

    @api_key.setter
    def api_key(self, value: str) -> None:
        with self._lock:
            self._api_key = value

    @property
    def debug(self) -> bool:
        with self._lock:
            return self._debug

    @debug.setter
    def debug(self, value: bool) -> None:
        with self._lock:
            self._debug = value

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        timeout: int | None = None,
    ) -> Any:
        with self._lock:
            base_url = self._base_url
            api_key = self._api_key
            debug = self._debug

        if not base_url:
            raise FloppyApiError("Floppy URL is not configured")
        if debug and payload:
            try:
                import xbmc

                xbmc.log(
                    msg=f"HTTP Scrobbler for Floppy: DEBUG Payload {method} {path}: {payload}",
                    level=xbmc.LOGDEBUG,
                )
            except ImportError:
                pass
        headers = {"Accept": "application/json"}
        if api_key:
            headers["X-API-Key"] = api_key
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return self.session.request(
            method,
            base_url + "/" + path.lstrip("/"),
            params=params,
            json=payload,
            headers=headers,
            timeout=self.timeout if timeout is None else timeout,
        )

    def get_preferred_provider(self, tmdb_id: str) -> str | None:
        now = time.monotonic()
        with self._lock:
            cached = self._provider_cache.get(tmdb_id)
            if cached is not None and now - cached[1] < 3600:
                return cached[0]
        provider = None
        try:
            response = self.request(
                "GET",
                "/provider-preference/",
                params={"tmdb": tmdb_id},
                timeout=5,
            )
            if response.status_code == 200:
                provider = _response_json(response).get("preferred_provider")
        except Exception as exc:  # noqa: BLE001
            try:
                import xbmc

                xbmc.log(
                    f"HTTP Scrobbler for Floppy: Provider preference lookup failed: {exc}",
                    xbmc.LOGDEBUG,
                )
            except ImportError:
                pass
        with self._lock:
            self._provider_cache[tmdb_id] = (provider, now)
        return provider

    def _ensure_coordinate_source(self, payload: dict[str, Any]) -> None:
        if payload.get("media_type") != "episode" or payload.get("coordinate_source"):
            return
        ids = payload.get("ids") or {}
        tmdb_id = ids.get("tmdb")
        if not tmdb_id:
            return
        preferred = self.get_preferred_provider(str(tmdb_id))
        if preferred not in ("tmdb", "tvdb") or not ids.get(preferred):
            return
        payload["_fallback_series_ids"] = dict(ids)
        payload["coordinate_source"] = preferred
        payload["ids"] = {preferred: str(ids[preferred])}

    def _send_scrobble_once(
        self,
        method: str,
        path: str,
        payload: dict[str, Any],
        idempotency_key: str,
        timeout: int | None = None,
    ) -> Any:
        response = self.request(
            method,
            path,
            payload,
            idempotency_key=idempotency_key,
            timeout=timeout,
        )
        if response.status_code == 409 and payload.get("media_type") == "episode":
            coord_source = payload.get("coordinate_source")
            ids = payload.get("ids") or {}
            if (
                coord_source in ("tmdb", "tvdb")
                and ids.get(coord_source)
                and len(ids) > 1
                and _response_json(response).get("code") == "ambiguous_episode"
            ):
                fallback_payload = dict(payload)
                fallback_payload["ids"] = {coord_source: ids[coord_source]}
                response = self.request(
                    method,
                    path,
                    fallback_payload,
                    idempotency_key=idempotency_key,
                    timeout=timeout,
                )
        return response

    def _request_with_ambiguous_fallback(
        self,
        method: str,
        path: str,
        payload: dict[str, Any],
        idempotency_key: str,
        timeout: int | None = None,
    ) -> Any:
        return run_with_fallback(
            lambda body: self._send_scrobble_once(
                method, path, body, idempotency_key=idempotency_key, timeout=timeout
            ),
            payload,
        )

    def execute(self, operation: dict[str, Any]) -> Any:
        kind = operation.get("kind")
        operation_id = str(operation.get("id"))
        if kind == "scrobble":
            payload = dict(operation.get("payload") or {})
            payload["client_event_id"] = operation_id
            self._ensure_coordinate_source(payload)
            return self._request_with_ambiguous_fallback(
                "POST",
                "/scrobble/",
                payload,
                idempotency_key=operation_id,
            )
        if kind == "progress":
            payload = dict(operation.get("payload") or {})
            payload["client_event_id"] = operation_id
            self._ensure_coordinate_source(payload)
            return self._request_with_ambiguous_fallback(
                "PUT",
                "/playback/progress/",
                payload,
                idempotency_key=operation_id,
            )
        if kind == "movie_rating":
            return self.rate_movie(operation)
        if kind == "episode_rating":
            return self.rate_episode(operation)
        raise FloppyApiError(f"Unsupported operation: {kind}")

    def _find_tmdb_movie(self, media: dict[str, Any]) -> str:
        title = media.get("title")
        if not title:
            raise FloppyApiError(
                "Movie title is missing; cannot resolve a TMDB rating target"
            )
        response = ensure_success(
            self.request(
                "GET", "/search/movie/", params={"search": title, "source": "tmdb"}
            )
        )
        results = _response_json(response).get("results") or []
        candidates = [row for row in results if row.get("media_id") is not None]
        year = media.get("year")
        if not year and media.get("premiered"):
            year = str(media.get("premiered"))[:4]
        exact = []
        for row in candidates:
            if _normalized_title(row.get("title")) != _normalized_title(title):
                continue
            row_year = row.get("year")
            if year and row_year is not None and str(row_year) != str(year):
                continue
            exact.append(row)
        if exact:
            ids = {str(row.get("media_id")) for row in exact}
            if len(ids) == 1:
                return ids.pop()
            raise FloppyApiError(f"Ambiguous TMDB movie result for {title}")
        if len(candidates) == 1:
            candidate = candidates[0]
            candidate_ids = candidate.get("ids") or {}
            candidate_imdb = candidate_ids.get("imdb") or candidate.get("imdb_id")
            imdb = (media.get("ids") or {}).get("imdb")
            if candidate_imdb and imdb and str(candidate_imdb) == str(imdb):
                return str(candidate.get("media_id"))
        raise FloppyApiError(f"Could not uniquely resolve TMDB movie for {title}")

    def rate_movie(self, operation: dict[str, Any]) -> Any:
        media = operation.get("media") or {}
        score = operation.get("score")
        tmdb_id = (media.get("ids") or {}).get("tmdb")
        if not tmdb_id:
            tmdb_id = self._find_tmdb_movie(media)
        tmdb_id = str(tmdb_id)
        path = "/media/movie/tmdb/" + quote(tmdb_id, safe="") + "/"
        response = self.request(
            "PATCH", path, {"score": score}, idempotency_key=str(operation.get("id"))
        )
        if response.status_code == 404:
            payload = {"source": "tmdb", "media_id": tmdb_id, "score": score}
            response = self.request(
                "POST",
                "/media/movie/",
                payload,
                idempotency_key=str(operation.get("id")),
            )
        return response

    def _find_show(self, media: dict[str, Any], source: str) -> tuple[str, str] | None:
        title = media.get("series_title")
        if not title:
            raise FloppyApiError(
                "Episode series title is missing; cannot resolve a TV rating target"
            )
        response = ensure_success(
            self.request(
                "GET",
                "/search/tv/",
                params={"search": title, "source": source},
                timeout=max(self.timeout, TV_SEARCH_TIMEOUT),
            )
        )
        results = _response_json(response).get("results") or []
        normalized_title = _normalized_title(title)
        candidates: dict[tuple[str, str], dict[str, Any]] = {}
        for row in results:
            media_id = str(row.get("media_id") or "").strip()
            if not media_id:
                continue
            titles = [
                row.get(key) for key in ("title", "original_title", "localized_title")
            ]
            if not any(
                _normalized_title(value) == normalized_title for value in titles
            ):
                continue
            row_source = str(row.get("source") or source).strip().lower()
            candidates[(row_source, media_id)] = row
        if len(candidates) == 1:
            return next(iter(candidates))
        if len(candidates) > 1:
            raise FloppyApiError(f"Ambiguous {source} series result for {title}")
        return None

    def _find_tmdb_show(self, media: dict[str, Any]) -> str:
        target = self._find_show(media, "tmdb")
        if target is None:
            raise FloppyApiError(
                f"Could not uniquely resolve TMDB series for {media.get('series_title')}"
            )
        return target[1]

    def _episode_source_order(self, media: dict[str, Any]) -> list[str]:
        sources: list[str] = []

        def add(source: Any) -> None:
            value = str(source or "").strip().lower()
            if value and value not in sources:
                sources.append(value)

        add(media.get("coordinate_source"))
        series_ids = media.get("series_ids") or {}
        for source in series_ids:
            add(source)
        for source in media.get("provider_hints") or []:
            add(source)
        ids = media.get("ids") or {}
        for source in ("tmdb", "tvdb", "manual"):
            if ids.get(source):
                add(source)
        for source in ("tmdb", "tvdb", "manual"):
            add(source)
        return sources

    def rate_episode(self, operation: dict[str, Any]) -> Any:
        media = operation.get("media") or {}
        score = operation.get("score")
        season_number = media.get("season_number")
        episode_number = media.get("episode_number")
        if season_number is None or episode_number is None:
            raise FloppyApiError(
                "Episode season and episode numbers are required for a Floppy rating"
            )
        try:
            s_num = int(season_number)
            e_num = int(episode_number)
            if s_num < 0 or e_num < 0:
                raise ValueError
        except (ValueError, TypeError):
            raise FloppyApiError("Invalid season or episode number format")

        deadline = time.monotonic() + RATING_DEADLINE_SECONDS
        series_ids = {
            str(key).lower(): value
            for key, value in (media.get("series_ids") or {}).items()
        }
        attempted: set[str] = set()
        last_response = None
        last_error = None
        for source in self._episode_source_order(media):
            if time.monotonic() >= deadline:
                break
            if source in attempted or source not in ("tmdb", "tvdb", "manual"):
                continue
            attempted.add(source)
            media_id = series_ids.get(source)
            if media_id:
                target_source = source
                target_id = str(media_id)
            else:
                try:
                    target = self._find_show(media, source)
                except FloppyApiError as exc:
                    if exc.response is None:
                        raise
                    last_error = exc
                    continue
                if target is None:
                    continue
                target_source, target_id = target
                attempted.add(target_source)
            path = "/media/tv/{}/{}/{}/episodes/{}/score/".format(
                quote(target_source, safe=""),
                quote(str(target_id), safe=""),
                quote(str(s_num), safe=""),
                quote(str(e_num), safe=""),
            )
            response = self.request(
                "PATCH",
                path,
                {"score": score},
                idempotency_key=str(operation.get("id")),
            )
            if is_retryable_response(response) or (
                target_source not in ("tmdb", "tvdb", "manual")
                and response.status_code >= 400
            ):
                last_response = response
                continue
            return response
        if last_response is not None:
            return last_response
        if time.monotonic() >= deadline:
            raise FloppyApiError(
                f"Rating resolution timed out after {RATING_DEADLINE_SECONDS}s "
                f"for {media.get('series_title')}"
            )
        if last_error is not None:
            raise last_error
        raise FloppyApiError(
            f"Could not resolve a Floppy TV series for {media.get('series_title')}"
        )
