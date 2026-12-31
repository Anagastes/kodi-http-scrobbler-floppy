from __future__ import annotations

import os
import sys
import uuid

import xbmc
import xbmcaddon
import xbmcgui

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from resources.lib.floppy_client import FloppyClient, normalize_base_url, normalize_ids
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
        coordinate_source = None
        if ids.get("tvdb") and series_ids.get("tvdb"):
            coordinate_source = "tvdb"
        elif ids.get("tmdb") and series_ids.get("tmdb") or series_ids.get("tmdb"):
            coordinate_source = "tmdb"
        elif series_ids.get("tvdb"):
            coordinate_source = "tvdb"
        return {
            "media_type": "episode",
            "ids": ids,
            "series_ids": series_ids,
            "coordinate_source": coordinate_source,
            "provider_hints": [
                key for key in ("tmdb", "tvdb", "manual") if ids.get(key)
            ],
            "title": title,
            "series_title": tag.getTVShowTitle(),
            "season_number": season if season >= 0 else None,
            "episode_number": episode if episode >= 0 else None,
        }
    return None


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
    client = FloppyClient(base_url=base_url, api_key=api_key)
    try:
        response = client.execute(operation)
        if response.status_code >= 400:
            text = (response.text or "")[:500]
            log_message(
                f"Floppy rating failed with HTTP {response.status_code}: {text}",
                level=xbmc.LOGERROR,
            )
            xbmcgui.Dialog().notification(
                addon.getAddonInfo("name"),
                addon.getLocalizedString(32043),
                xbmcgui.NOTIFICATION_ERROR,
            )
        else:
            xbmcgui.Dialog().notification(
                addon.getAddonInfo("name"),
                addon.getLocalizedString(32042),
                xbmcgui.NOTIFICATION_INFO,
            )
    except Exception as exception:  # noqa: BLE001
        log_message(f"Floppy rating failed: {exception}", level=xbmc.LOGERROR)
        xbmcgui.Dialog().notification(
            addon.getAddonInfo("name"),
            addon.getLocalizedString(32043),
            xbmcgui.NOTIFICATION_ERROR,
        )
    finally:
        client.session.close()


if __name__ == "__main__":
    main()
