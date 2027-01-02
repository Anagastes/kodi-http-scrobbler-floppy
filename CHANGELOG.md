# Changelog

## 1.3.13

### Fixed

- **Thread-safety: interval timer no longer calls Kodi API from a background thread:** the `IntervalTimer` thread previously invoked `isPlaying()`, `getTotalTime()`, `getTime()`, and `settings.getBool()` from a non-Kodi thread, violating Kodi's thread-safety requirements and risking crashes. Replaced with a main-thread `check_interval()` loop driven by `service.py`'s `waitForAbort(1)`, so all Kodi API calls happen on Kodi's thread.
- **Episode rating resolution capped at 50 seconds:** `rate_episode()` could sequentially search up to three TV sources (TMDB, TVDB, manual), each with a 45-second timeout, blocking for 135+ seconds. Added `RATING_DEADLINE_SECONDS = 50` — the source loop breaks when the deadline is exceeded and raises a timeout error instead.

### Added

- **Plaintext http:// warning:** new notification string 32046 (EN/DE) shown once when the Floppy URL uses `http://` instead of `https://` with an API token configured, warning that the token is transmitted in plaintext. Implemented via `_check_insecure_url_warning()` in `player_monitor.py`.
- **Coordinate-source consistency:** `contextmenu.py` now only sets the `coordinate_source` key when the resolved value is truthy, matching `floppy_client.py`'s `build_media()` behavior (previously it always set the key, even to `None`).

### Security

- **GitHub Actions pinned to commit SHAs:** all workflow actions (`actions/checkout`, `actions/setup-python`, `softprops/action-gh-release`) now reference full commit SHAs instead of version tags, preventing supply-chain attacks via compromised action releases.

### Testing

- Added 10 new tests (86 total) covering `check_interval()`, `_check_insecure_url_warning()`, and the `rate_episode()` deadline. All tests pass; `ruff check .` is clean.

## 1.3.12

### Fixed

- **Rating popup after playback restored:** the post-playback rating dialog is no longer suppressed by the `mediatype.*` scrobbling toggles – ratings depend only on the `rating.*` settings (`rating.event.*`, `rating.mediatype.*`, `rating.min_percentage`).
- **Rating popup on automatic episode advance restored:** `onAVChange()` again sends `STOP` when the item lookup yields no item or a different item (1.3.9 behavior). The previous guard suppressed it, so with auto-advance no stop event – and therefore no rating popup – was triggered (`onPlayBackStopped` does not fire in this flow).
- **Playback tracking robustness:** `fetch_video_info()` falls back to `playerid 1` when the JSON-RPC active-player lookup yields no player (1.3.9 behavior) instead of silently dropping all tracking.
- **Progress values at stop/end:** `update_time()` only accepts positive total times, keeps previous values on invalid readings or `RuntimeError`, and stop/end force a refresh even when `isPlaying()` is already `False`; `onInterval()` refreshes times even when periodic interval updates are disabled.
- **Diagnostics:** `rating_for_event()` logs the skip reason (`progress` vs. `min_percentage`) at debug level.
- **Episode rating fallback chain:** `rate_episode()` now continues to the next provider source on HTTP 409 `ambiguous_episode` (previously only HTTP 404), using the shared `is_retryable_response()` also used by the scrobble/progress fallback chain; non-ambiguous 409 responses still stop the chain.
- **Coordinate-source unification:** `contextmenu.py` and playback now share `resolve_coordinate_source()` and `episode_provider_hints()` from `floppy_client.py`, removing divergent rating targets and fallback order.
- **Context-menu rating delivery:** ratings are handed off via atomic spool files (`profile/rating_spool`) and imported by the service into the regular queue – no more blocking multi-source TVDB searches and no cross-process `queue.db` writes (`database is locked` on network shares). Failed imports are retried, corrupt entries quarantined; the rating `id` remains the `Idempotency-Key`, so no duplicates.

### Added

- Notification string 32045 (EN/DE) confirming queued context-menu ratings.
- Extended test coverage (76 tests) for queue/spool handling, fallback chains, coordinate-source parity, popup behavior, and timing robustness.

## 1.3.11

### Stability & Thread Safety

- Protect `FloppyClient` settings properties (`base_url`, `api_key`, `debug`) with locks for race-free live settings updates.
- Claim queue events atomically with `UPDATE ... RETURNING`.
- Catch JSON-RPC errors (e.g., malformed responses during Kodi boot) and log them instead of crashing the service.
- Handle a missing `sys.listitem` safely in the context menu.
- Set SQLite `busy_timeout=5000` to avoid startup failures on network shares (SMB/NFS).
- Join interval timers on stop and run worker threads as daemons, preventing duplicate interval events after timer restarts and unblocking Kodi shutdown.

### Tracking Accuracy

- Resolve the active player via `Player.GetActivePlayers` instead of a hardcoded player ID.
- Refresh playback position in `onPlayBackStopped` and `onPlayBackEnded` so final scrobbles send actual progress.
- Correct the internal fallback key to `_fallback_series_ids`, keeping series and episode IDs separate.

### Queue & Performance

- Prune failed and skipped events older than 7 days from `queue.db` on startup.
- Cache provider-preference lookups for 1 hour, including failed lookups that previously stalled every episode event.
- Use blocking queue gets in worker threads to reduce idle CPU wakeups.
- Bound queue claim-ahead by request-queue capacity so skip-on-stop works and memory stays bounded.
- Guarantee input queue draining terminates so database writes and request processing are not starved by continuous producers.
- Use the 10-second timeout for playback, progress, and rating requests; reserve 45 seconds for TV metadata searches only.

### Ratings

- Allow the rating prompt independently of the scrobble event toggles and without provider IDs via the title-search fallback.
- Queue the stop/end scrobble before showing the blocking rating dialog.

### Defaults & Code Quality

- Default `retry_unfinished_on_startup` to `True`, matching the README.
- Rename shadowing built-ins (`QueueItem.id` → `event_id`, `Timer` → `IntervalTimer`), replace `try-except-pass` with proper logging, and fix test loop variable binding.

### CI & Releases

- Restart-friendly CI with independent `test`, `package`, and `release` jobs plus a `workflow_dispatch` trigger.
- Run tests and Ruff on every pull request commit before merge instead of only after merge against the base branch.
- Limit `contents: write` to the package and release jobs and pin the Ruff version in CI.

## pre-release 1.3.10 (Published as 1.3.11)

## 1.3.9

### Added

- Add `resources/lib/floppy_fallback.py` with an ordered retry chain for episode scrobbles and progress updates rejected with HTTP 409 (`ambiguous_episode`) or HTTP 404: episode-level TVDB ID as a direct identity, all series IDs without `coordinate_source`, the opposite provider with its matching `coordinate_source`, then the series IMDb ID.
- Carry the episode provider IDs (`_episode_ids`) and the untrimmed series IDs (`_fallback_ids`) internally through scrobble and progress payloads so the fallback chain survives queue persistence and startup retries; both keys are stripped before any request is sent.
- Add unit tests in `tests/test_floppy_fallback.py` covering the untouched first request, private-key stripping, variant order and de-duplication, early exit on success or non-retryable statuses, and movie/empty-ID payloads.

### Fixed

- Forward `idempotency_key` and the episode resolution timeout through the fallback wrapper; the previous wrapper dropped both arguments and raised `TypeError` on every scrobble and progress request.
- Make the 1.3.8 single-provider retry reachable: `_ensure_coordinate_source` prunes `ids` to one provider before sending, so the old `len(ids) > 1` guard could never match. The untrimmed IDs are now preserved for the fallback chain instead.
- Reuse the same `client_event_id` and `Idempotency-Key` across all fallback attempts so a resolved retry cannot create a duplicate playback entry.
- Stop the chain on every non-retryable response (for example 401 or 5xx) instead of masking authentication and server errors with further attempts.
- Ruff cleanups: import ordering in `floppy_client.py`, duplicate `_log` definition and invalid module header in `floppy_fallback.py`, explicit type hints and `from __future__ import annotations`.

## 1.3.8

### Fixed

- Prune `payload["ids"]` to the resolved `coordinate_source` provider after querying `GET /api/v1/provider-preference/`, preventing start and pause scrobbles from being silently dropped on multi-ID shows (such as anime) when Floppy's episode cross-mapping diverges.
- Add an automatic single-retry fallback on HTTP 409 (`ambiguous_episode`) for `POST /scrobble/` and `PUT /playback/progress/` requests containing multiple provider IDs, retrying with only `{coordinate_source: ids[coordinate_source]}` while preserving `client_event_id` and `Idempotency-Key`.

### Added

- Add unit tests in `tests/test_ambiguous_episode_fallback.py` covering preventive ID pruning, HTTP 409 retry fallbacks, and single-ID guardrails.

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

- Add a Rate on Floppy context-menu entry for movies and episodes.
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
