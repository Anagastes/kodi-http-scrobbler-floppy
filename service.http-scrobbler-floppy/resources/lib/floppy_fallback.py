# resources/lib/floppy_fallback.py  (vollständig ersetzen)
from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any

try:
    import xbmc
except ImportError:  # Tests laufen ohne Kodi
    xbmc = None

RETRY_STATUS = (404, 409)


def _log(message: str) -> None:
    if xbmc is not None:
        xbmc.log("HTTP Scrobbler for Floppy: " + message, xbmc.LOGDEBUG)


def _retryable(response: Any) -> bool:
    if response is None or response.status_code not in RETRY_STATUS:
        return False
    if response.status_code == 404:
        return True
    try:
        body = response.json()
    except (TypeError, ValueError):
        return False
    return isinstance(body, dict) and body.get("code") == "ambiguous_episode"


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)


def build_variants(
    payload: dict[str, Any],
    series_ids: dict[str, Any],
    episode_ids: dict[str, Any],
) -> Iterator[dict[str, Any]]:
    if payload.get("media_type") != "episode":
        return
    base = {
        key: value
        for key, value in payload.items()
        if key not in ("ids", "coordinate_source") and not key.startswith("_")
    }
    seen = {_canonical(payload)}

    def emit(ids: dict[str, Any], coord: str | None = None) -> Iterator[dict[str, Any]]:
        clean = {key: str(value) for key, value in ids.items() if value}
        if not clean:
            return
        variant = {**base, "ids": clean}
        if coord:
            variant["coordinate_source"] = coord
        key = _canonical(variant)
        if key not in seen:
            seen.add(key)
            yield variant

    episode_tvdb = (episode_ids or {}).get("tvdb")
    if episode_tvdb:
        yield from emit({"tvdb": episode_tvdb})
    if not series_ids:
        return
    # Bei einer ID ist "alle IDs ohne coordinate_source" dieselbe Auflösung wie
    # das Original; die 1.3.8-Guardrail (Single-ID = kein Retry) bleibt erhalten.
    if len(series_ids) > 1:
        yield from emit(series_ids)
    current = payload.get("coordinate_source")
    for provider in ("tvdb", "tmdb"):
        if provider != current and series_ids.get(provider):
            yield from emit({provider: series_ids[provider]}, provider)
    if series_ids.get("imdb"):
        yield from emit({"imdb": series_ids["imdb"]})


def run_with_fallback(
    send: Callable[[dict[str, Any]], Any], payload: dict[str, Any]
) -> Any:
    series_ids = payload.pop("_fallback_ids", None) or dict(payload.get("ids") or {})
    episode_ids = payload.pop("_episode_ids", None) or {}
    response = send(payload)
    if not _retryable(response):
        return response
    for variant in build_variants(payload, series_ids, episode_ids):
        _log(
            f"Floppy fallback attempt: ids={variant.get('ids')} "
            f"coordinate_source={variant.get('coordinate_source')}"
        )
        response = send(variant)
        if not _retryable(response):
            return response
    return response
