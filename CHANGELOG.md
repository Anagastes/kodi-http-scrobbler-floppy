# Changelog

## 1.3.17

### Fixed

- Rating popup was still missing on automatic advance to the next episode: `onAVChange()` returned early when the item lookup yielded `None`, suppressing the `STOP` event. Since `onPlayBackStopped` does not fire in the auto-advance flow, `send_request(STOP)` – and therefore `rating_for_event()` – was never called at all (no popup and no skip log). `onAVChange()` again sends `STOP` on item change or missing item (1.3.9 behavior); duplicate stops are impossible because `video_info` is cleared.
- `onInterval()` now refreshes playback times even when periodic interval updates are disabled, so stop/end progress values are current; interval events are still only sent when enabled.
- Tests: AVChange without item / same item / new item, and interval time refresh with events enabled or disabled.

## 1.3.16

### Fixed

- Rating popup could stay missing even with active rating settings: the 1.3.10 `update_time()` calls in `onPlayBackStopped`/`onPlayBackEnded` could overwrite valid playback times with `0` when the player already reported no duration, making `progress_percent` `None` so `rating_for_event()` skipped the dialog. `update_time()` now only accepts positive total times, keeps previous values on invalid readings or `RuntimeError`, and stop/end force a refresh even when `isPlaying()` is already `False`.
- `rating_for_event()` now logs the skip reason (`progress` vs. `min_percentage`) at debug level, so `kodi.log` shows exactly why the dialog was not shown.
- Tests: zero-total-time protection, forced refresh while not playing, no refresh without force, `RuntimeError` handling, and skip-reason logging.

## 1.3.15

### Fixed

- Post-playback rating popup and playback tracking could silently stop working after the 1.3.10 "dynamic player ID" change: when the JSON-RPC `Player.GetActivePlayers` lookup yielded no player (and JSON-RPC errors were swallowed by the crash fix), `fetch_video_info()` returned `None`, leaving `video_info` empty – so stop/end callbacks returned early with no rating popup and no scrobbles. `fetch_video_info()` now falls back to `playerid 1` (the reliable 1.3.9 behavior) when no active player is reported, and logs the fallback at debug level. Adds tests for the fallback, the dynamic player ID, and failed item requests.

## 1.3.14

### Fixed

- Hotfix for `database is locked` (`SQLITE_BUSY`) when queueing context-menu ratings: `contextmenu.py` no longer opens `queue.db` from a second process. Ratings are now handed off via atomic spool files (`profile/rating_spool/<id>.json`, written as tmp file + atomic rename), and the service imports them into the regular queue through `QueueHandler.process_spool_queue()` – using the same request/fallback chain as playback ratings. Failed database imports keep the spool file for the next retry; corrupt or invalid entries are quarantined as `.corrupt`. Because the rating `id` is reused as `Idempotency-Key`, a crash between database insert and spool-file removal cannot create duplicate ratings.

## 1.3.13

### Fixed

- Episode ratings now fall back to the next provider source on HTTP 409 (`ambiguous_episode`): `rate_episode()` previously continued its source chain only on HTTP 404, so a score PATCH rejected with 409 `ambiguous_episode` failed immediately instead of trying the next source (for example TVDB after TMDB, then manual). The retryable-response check is shared with the scrobble/progress fallback chain through the newly public `is_retryable_response()` in `floppy_fallback.py`; non-ambiguous 409 responses still stop the chain.
- Add `tests/test_episode_rating_fallback.py` covering the 409 fallback to the next source, the unchanged 404 fallback, non-ambiguous 409 short-circuiting, and chain exhaustion.

## 1.3.12

### Fixed

- The post-playback rating prompt is no longer suppressed by the `mediatype.*` scrobbling toggles: ratings now depend only on the `rating.*` settings (`rating.event.*`, `rating.mediatype.*`, `rating.min_percentage`).
- Removed the divergent coordinate-source and provider-hint logic in `contextmenu.py`: both entry points now use the shared `resolve_coordinate_source()` and `episode_provider_hints()` helpers from `floppy_client.py`. Previously the context menu forced `coordinate_source="tvdb"` when both TMDB and TVDB series IDs were present, while playback left the source undecided, leading to inconsistent rating targets and fallback order.
- Context-menu ratings no longer block the context-menu script for minutes during multi-source TVDB searches: ratings are queued into the shared `queue.db` and delivered in the background by the service through the existing request/fallback chain. A notification (string 32045) confirms queuing.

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