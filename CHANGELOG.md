# Changelog

## 1.3.8

### Fixed

• Prune payload["ids"] to the resolved coordinate_source provider after querying GET /api/v1/provider-preference/, preventing start and pause scrobbles from being silently dropped on multi-ID shows (such as anime) when Floppy's episode cross-mapping diverges.
• Add an automatic single-retry fallback on HTTP 409 (ambiguous_episode) for POST /scrobble/ and PUT /playback/progress/ requests containing multiple provider IDs, retrying with only {coordinate_source: ids[coordinate_source]} while preserving client_event_id and Idempotency-Key.

### Added

• Add unit tests in tests/test_ambiguous_episode_fallback.py covering preventive ID pruning, HTTP 409 retry fallbacks, and single-ID guardrails.

## 1.3.3

- Resolve context-menu episode series through Kodi's episode database ID and JSON-RPC library API.
- Prefer the episode's coordinate provider when both TMDB and TVDB series IDs are available.
- Keep the title-based rating fallback when library IDs are unavailable.

## 1.3.2

- Load episode series IDs from the Kodi library for context-menu ratings.
- Keep the title-based rating fallback when library IDs are unavailable.

## 1.3.1

- Send automatic episode ratings through the dedicated episode-score endpoint used by the context menu.
- Prefer the episode's coordinate provider for rating and skip unsupported provider IDs.
- Keep the final playback scrobble independent from the rating operation.
- Convert Kodi seek callback milliseconds to seconds before sending progress.
- Treat an immediate end callback after a seek as an unfinished stop instead of a completed play.
- Preserve completed scrobbles for natural playback endings after a seek.
- Use the seek target supplied by Kodi instead of a potentially stale player position.
- Use the TVDB series ID and TVDB coordinates for Kodi TVDB v4 episodes instead of relying on TMDB episode-ID lookup.
- Prefer series IDs for episode scrobbles; use direct episode IDs only when no series ID is available.
- Separate series and episode provider IDs in playback payloads.
- Use direct TVDB or IMDb episode IDs for scrobbles without an ambiguous coordinate source.
- Use only the series ID matching the selected coordinate provider when Kodi contains both TMDB and TVDB IDs.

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
