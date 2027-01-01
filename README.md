# HTTP Scrobbler for Floppy

Kodi 21 service addon for Floppy.

> [!IMPORTANT]  
> This version requires the provider-aware Floppy API from [dannyvfilms/Floppy PR #2716](https://github.com/dannyvfilms/Floppy/pull/2716). It uses the new `GET /api/v1/provider-preference/` endpoint to determine the correct `coordinate_source` when both TMDB and TVDB IDs are available. And its merged in latest branch now. Release is planned from dannyfilms

It sends playback starts, pauses, resumes, stops, finished plays and seeks to Floppy. Periodic interval progress is optional and disabled by default. It can also ask for a 0–10 rating after playback and send that rating to Floppy.

A separate **Rate on Floppy** context-menu entry for movies and episodes hands a manually selected 0–10 rating off to the service via an atomic spool file (`profile/rating_spool`); the service imports it into the same persistent queue as playback events for background delivery to Floppy. It reads the selected Kodi list item and, for episodes, the linked TV-show IDs from the Kodi library; it does not poll for rating changes.

## Installation

Install the ZIP archive in Kodi through **Settings → Add-ons → Install from ZIP file**, then enable unknown sources if Kodi asks for it.

## Configuration

1. Open the add-on settings for **HTTP Scrobbler for Floppy**.
2. Enter the Floppy origin or API base URL, for example `http://floppy.local:8000` or `https://floppy.example.org/api/v1`.
3. Create a token in Floppy under **Settings → Access & Tokens** or **Settings → Integrations → App tokens**, and paste it as the API token.
4. Enable the events and media types you want to send. Ratings are optional and are asked after stop/end when enabled.

Event-driven updates are enabled by default. To also send periodic progress updates, enable **Periodic progress updates (optional)** and set the interval in seconds. You can use event-driven updates alone, periodic updates alone by disabling the individual event toggles, or both together.

The API token needs the tracking scopes used by the integration: `scrobble:write`, `progress:write`, `watchlist:write`, and `catalog:read` for movie-rating lookup. The provider-preference endpoint accepts any valid scope. A legacy full-access user token also works.

## How it works

### Provider-aware coordinate source

When a TV show has both TMDB and TVDB IDs in the Kodi library, the add-on queries Floppy to determine which provider is primary:

```
GET /api/v1/provider-preference/?tmdb=<tmdb_series_id>
→ {"preferred_provider": "tmdb" | "tvdb"}
```

The response is used as the `coordinate_source` field in both scrobble (`POST /api/v1/scrobble/`) and progress (`PUT /api/v1/playback/progress/`) requests. This ensures Floppy can uniquely resolve the episode without ambiguity (HTTP 409).

If only one provider ID is available (pure TVDB or pure TMDB payload), no preference query is made — the add-on sends the ID directly.

### Debug payload logging

Enable **Debug payload logging** in the add-on settings to log the full JSON payload sent to Floppy in the Kodi log. Useful for troubleshooting provider resolution issues.

## Floppy API mapping

| Kodi event | Floppy request |
| --- | --- |
| Start / resume | `POST /api/v1/scrobble/` with `action: start` |
| Pause | `POST /api/v1/scrobble/` with `action: pause` |
| Stop | `POST /api/v1/scrobble/` with `action: stop`, `completed: false` |
| End | `POST /api/v1/scrobble/` with `action: stop`, `completed: true` |
| Seek / interval | `PUT /api/v1/playback/progress/` |
| Provider preference lookup | `GET /api/v1/provider-preference/?tmdb=<id>` |
| Episode rating after playback | `PATCH /api/v1/media/tv/{source}/{id}/{season}/episodes/{episode}/score/`, like the context menu |
| Movie rating after playback | `PATCH /api/v1/media/movie/tmdb/{id}/`, with a create fallback when the movie is not tracked yet |
| Manual movie rating | `PATCH /api/v1/media/movie/tmdb/{id}/`, with a create fallback when the movie is not tracked yet |
| Manual episode rating | `PATCH /api/v1/media/tv/{source}/{id}/{season}/episodes/{episode}/score/` |

Queued operations and manual ratings have stable `client_event_id`/`Idempotency-Key` values, so offline retries and repeated requests do not intentionally create duplicate plays.

Kodi provider IDs are used when available. For episode requests, series IDs are preferred and season/episode numbers are included. The context-menu entry reads the selected list item and resolves episode series IDs through Kodi's library when available. Episode provider IDs are treated as hints, never as series IDs. If an episode has no series ID, the add-on searches Floppy across TMDB, TVDB, and manual sources in provider-hint order, honors the source returned by Floppy, and tries another source after a failed lookup or HTTP 404 response. Other Kodi provider IDs are handled through this title-based fallback. Ambiguous matches are rejected and written to the Kodi log. Automatic episode ratings use the same resolver and try the selected coordinate provider first; direct score writes are limited to TMDB, TVDB, and manual sources. Floppy v26.12.10 supports TV episode metadata for TMDB, TVDB, and manual sources; other provider IDs cannot be used directly as episode-score sources.

If a movie has no TMDB ID, the add-on tries to resolve one through Floppy's movie search. If a title cannot be resolved unambiguously, the rating is skipped and the error is written to the Kodi log.

## Error handling

Playback requests are stored in the add-on profile's `queue.db`. Unfinished requests are retried at startup by default. Failed requests can optionally be retried as well. The skip-after-stop/end option prevents older queued events from being sent after a final stop or end event. Context-menu ratings are handed off via atomic spool files and imported into the same persistent queue by the service, which sends them in the background; a notification confirms queuing. The context-menu script never writes to `queue.db` itself and returns immediately even when provider resolution requires slow TVDB lookups. TV metadata searches use a minimum timeout of 45 seconds because TVDB provider lookups can be slow; playback, progress, and rating requests retain the 10-second timeout. Provider-preference lookups use a 5-second timeout and fail silently (the request proceeds without `coordinate_source`).

If Floppy returns HTTP 409 `ambiguous_episode`, the ID chain could not be uniquely resolved. Check that the series has consistent TMDB and TVDB IDs in both Kodi and Floppy.

## Sources

Based on the publicly available [Programie HTTP Scrobbler](https://github.com/Programie/KodiAddon-HttpScrobbler) and [sboddy HTTP Scrobbler](https://github.com/sboddy/KodiAddon-HttpScrobbler), using the public [Floppy v26.12.10 source](https://github.com/dannyvfilms/Floppy/tree/v26.12.10) and [Floppy API documentation](https://yamtrack.dannyvfilms.com/api/docs/) as the API contract.

The original add-on is MIT licensed; see `LICENSE`.
