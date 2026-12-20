# Changelog

## 1.3.0

- Allow up to 45 seconds for TV metadata searches so slow TVDB provider responses do not cause Kodi read timeouts.
- Keep playback, progress, and rating requests at the existing 10-second timeout.
- Resolve episode rating targets across TMDB, TVDB, and manual Floppy sources.
- Use Kodi provider IDs only as hints and fall back to other sources after failed lookups or HTTP 404 responses.
- Preserve clear errors for ambiguous series matches.

## 1.2.0

- Add a **Rate on Floppy** context-menu entry for movies and episodes.
- Send manual 0–10 ratings directly to Floppy without polling or reading the Kodi database.
- Resolve episode series through Floppy TV search when no series ID is available.
- Fix Kodi Python imports by adding the add-on directory to `sys.path` in both entry points.

## 1.1.1

- Make event-driven updates the default by disabling periodic interval updates unless explicitly enabled.
- Keep periodic progress updates optional and configurable, with a 60-second default interval.
- Apply interval setting changes to an active playback timer.

## 1.1.0

- Target Kodi 21 and Floppy v26.12.10.
- Send playback events and resume progress through the Floppy API.
- Add optional 0–10 ratings for movies and episodes.
- Add persistent offline retry queue with idempotency keys.
- Add English and German add-on strings.
