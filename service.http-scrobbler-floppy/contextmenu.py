from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from resources.lib.floppy_client import (
    episode_provider_hints,
    normalize_base_url,
    normalize_ids,
    resolve_coordinate_source,
)
from resources.lib.utils import jsonrpc_request, log_message


def unique_ids(tag) -> dict:
    ids = {}
    for key in ("tmdb", "tvdb", "imdb", "anidb", "trakt", "manual"):
        try:
            value = tag.getUniqueID(key)
        except Exception:  # noqa: BLE001
            value = ""
        if value:
            ids[key] = value
    return ids


def series_ids_from_tag(tag) -> dict:
    try:
        episode_id = tag.getDbId()
        if not episode_id or int(episode_id) < 1:
            return {}
        episode_result = (
            jsonrpc_request(
                "VideoLibrary.GetEpisodeDetails",
                {"episodeid": episode_id, "properties": ["tvshowid"]},
            )
            or {}
        )
        episode = episode_result.get("episodedetails") or {}
        tvshow_id = episode.get("tvshowid")
        if not tvshow_id or int(tvshow_id) < 1:
            return {}
        result = (
            jsonrpc_request(
                "VideoLibrary.GetTVShowDetails",
                {"tvshowid": tvshow_id, "properties": ["uniqueid"]},
            )
            or {}
        )
        show = result.get("tvshowdetails") or {}
        return normalize_ids(show.get("uniqueid"), "episode")
    except Exception as exception:  # noqa: BLE001
        log_message(f"Could not read TV show IDs: {exception}", level=xbmc.LOGDEBUG)
        return {}


def media_from_listitem() -> dict | None:
    listitem = getattr(sys, "listitem", None)
    if listitem is None:
        return None
    tag = listitem.getVideoInfoTag()
    if tag is None:
        return None
    media_type = tag.getMediaType()
    title = tag.getTitle() or listitem.getLabel()
    if media_type == "movie":
        year = tag.getYear()
        return {
            "media_type": "movie",
            "ids": unique_ids(tag),
            "title": title,
            "year": year if year > 0 else None,
        }
    if media_type == "episode":
        season = tag.getSeason()
        episode = tag.getEpisode()
        ids = unique_ids(tag)
        series_ids = series_ids_from_tag(tag)
        episode_ids = normalize_ids(ids, "episode")
        media = {
            "media_type": "episode",
            "ids": ids,
            "series_ids": series_ids,
            "provider_hints": episode_provider_hints(episode_ids),
            "title": title,
            "series_title": tag.getTVShowTitle(),
            "season_number": season if season >= 0 else None,
            "episode_number": episode if episode >= 0 else None,
        }
        coordinate_source = resolve_coordinate_source(series_ids, episode_ids)
        if coordinate_source:
            media["coordinate_source"] = coordinate_source
        return media
    return None


def queue_rating(operation: dict, addon) -> None:
    profile_dir = Path(xbmcvfs.translatePath(addon.getAddonInfo("profile")))
    spool_dir = profile_dir / "rating_spool"
    spool_dir.mkdir(parents=True, exist_ok=True)
    temporary = spool_dir / f".{operation['id']}.tmp"
    temporary.write_text(json.dumps(operation), encoding="utf-8")
    temporary.replace(spool_dir / f"{operation['id']}.json")


def main() -> None:
    addon = xbmcaddon.Addon()
    try:
        media = media_from_listitem()
    except Exception as exception:  # noqa: BLE001
        log_message(
            f"Could not read context menu item: {exception}", level=xbmc.LOGERROR
        )
        media = None
    if not media:
        xbmcgui.Dialog().notification(
            addon.getAddonInfo("name"),
            addon.getLocalizedString(32043),
            xbmcgui.NOTIFICATION_ERROR,
        )
        return
    media_type = media["media_type"]
    settings = addon.getSettings()
    base_url = normalize_base_url(settings.getString("url"))
    api_key = (settings.getString("api_key") or "").strip()
    if not base_url:
        xbmcgui.Dialog().notification(
            addon.getAddonInfo("name"),
            addon.getLocalizedString(32022),
            xbmcgui.NOTIFICATION_ERROR,
        )
        return
    if not api_key:
        xbmcgui.Dialog().notification(
            addon.getAddonInfo("name"),
            addon.getLocalizedString(32023),
            xbmcgui.NOTIFICATION_ERROR,
        )
        return
    rating = xbmcgui.Dialog().select(
        heading=addon.getLocalizedString(32029),
        list=[
            f"{value} – {addon.getLocalizedString(32030 + value)}"
            for value in range(11)
        ],
    )
    if rating < 0:
        return
    operation = {
        "id": str(uuid.uuid4()),
        "kind": "movie_rating" if media_type == "movie" else "episode_rating",
        "media": media,
        "score": rating,
    }
    try:
        queue_rating(operation, addon)
    except Exception as exception:  # noqa: BLE001
        log_message(
            f"Could not queue Floppy rating: {exception}", level=xbmc.LOGERROR
        )
        xbmcgui.Dialog().notification(
            addon.getAddonInfo("name"),
            addon.getLocalizedString(32043),
            xbmcgui.NOTIFICATION_ERROR,
        )
        return
    xbmcgui.Dialog().notification(
        addon.getAddonInfo("name"),
        addon.getLocalizedString(32045),
        xbmcgui.NOTIFICATION_INFO,
    )


if __name__ == "__main__":
    main()
