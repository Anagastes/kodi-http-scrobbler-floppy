# HTTP Scrobbler for Floppy

A Kodi 21 service addon for Floppy `v26.12.10`.

This project is a fork and further development of the original
[Programie HTTP Scrobbler](https://github.com/Programie/KodiAddon-HttpScrobbler),
with additional reference to
[sboddy/KodiAddon-HttpScrobbler](https://github.com/sboddy/KodiAddon-HttpScrobbler).

It sends Kodi playback events, resume positions and optional ratings to Floppy
through the public Floppy HTTP API. No changes to Floppy are required.

## Features

- Playback start, pause, resume, stop and finished-play events
- Resume-position updates after seeking and at configurable intervals
- Movies and TV episodes
- Optional 0–10 rating dialog after playback
- Persistent offline request queue
- Idempotency keys for safe retries
- English and German add-on strings
- Kodi 21 / Python 3.11-compatible source

## Installation

1. Download `http-scrobbler-floppy-1.1.0-kodi21.zip`.
2. In Kodi, open **Settings → Add-ons → Install from ZIP file**.
3. Select the ZIP archive and enable unknown sources if Kodi requests it.
4. Open the add-on settings for **HTTP Scrobbler for Floppy**.

Do not extract the ZIP before installation. The archive intentionally contains
one top-level directory named `service.http-scrobbler-floppy/`, as expected by
the Kodi add-on installer.

## Configuration

### Floppy URL

Enter either the Floppy server origin:

```text
https://floppy.example.org
```

or the API base URL:

```text
https://floppy.example.org/api/v1
```

Do **not** enter an old webhook URL such as
`https://floppy.example.org/webhook/kodi/...`, and do not enter the API
documentation URL such as `/api/docs/`. Those addresses are not the Floppy
REST API base URL and can result in HTTP 404 responses.

### API token

Create a token in Floppy under **Settings → Access & Tokens** or
**Settings → Integrations → App tokens**, then paste it into the add-on's
**API token** field.

The tracking integration uses these scopes:

- `scrobble:write`
- `progress:write`
- `watchlist:write`
- `catalog:read` for movie-rating lookup

A legacy full-access user token can also be used.

## Floppy API mapping

| Kodi event      | Floppy request                                                   |
| --------------- | ---------------------------------------------------------------- |
| Start / resume  | `POST /api/v1/scrobble/` with `action: start`                    |
| Pause           | `POST /api/v1/scrobble/` with `action: pause`                    |
| Stop            | `POST /api/v1/scrobble/` with `action: stop`, `completed: false` |
| End             | `POST /api/v1/scrobble/` with `action: stop`, `completed: true`  |
| Seek / interval | `PUT /api/v1/playback/progress/`                                 |
| Episode rating  | `score` in the final episode scrobble                            |
| Movie rating    | `PATCH /api/v1/media/movie/tmdb/{id}/`                           |

If a movie is not tracked yet, the add-on falls back to
`POST /api/v1/media/movie/`.

Kodi provider IDs are used when available. For episodes, series IDs are
preferred and season/episode numbers are included. If a movie has no TMDB ID,
the add-on attempts to resolve one through Floppy's movie search. If the title
cannot be resolved unambiguously, the movie rating is skipped and the error is
written to the Kodi log.

## Ratings

Ratings are optional and can be enabled separately for:

- playback stopped
- playback finished
- movies
- episodes

A minimum watched-percentage threshold can be configured. The rating dialog
offers scores from 0 to 10.

## Offline queue and retries

Requests are stored in `queue.db` in the add-on profile directory.

- Unfinished requests are retried at startup by default.
- Failed requests can optionally be retried at startup.
- The skip-after-stop/end option prevents older queued events from being sent
  after a final stop or end event.
- Each operation has a stable `client_event_id` and, where supported, an
  `Idempotency-Key`, so retries do not intentionally create duplicate plays.

## Troubleshooting

### HTTP 404

Check the configured Floppy URL. It must identify the Floppy server or its
`/api/v1` base, not a webhook or documentation page.

The public connectivity endpoint can be checked in a browser or with curl:

```text
https://floppy.example.org/api/v1/info/
```

### HTTP 401 or 403

Check that the API token is valid and has the required scopes.

### Movie rating is skipped

If the movie has no TMDB ID, the add-on tries to resolve one through Floppy's
movie search. If the title cannot be resolved unambiguously, the rating is
skipped and the error is written to the Kodi log.

### `Non-Existent Control 3`

This Kodi message can be related to the active skin or dialog handling. It is
separate from the Floppy HTTP request handling.

## Sources and license

The original add-on is MIT licensed. The original copyright and license
notice are retained in `LICENSE`.

This project is a fork/derivative work, not a clean-room reimplementation.
No Floppy source code is included; the integration uses only Floppy's public
HTTP API and API documentation.

See `CHANGELOG.md` for the list of changes.