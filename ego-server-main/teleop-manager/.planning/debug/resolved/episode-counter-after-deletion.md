---
status: diagnosed
trigger: "Episode counter doesn't account for deletions on task re-selection"
created: 2026-02-09T00:00:00Z
updated: 2026-02-09T00:01:00Z
---

## Current Focus

hypothesis: CONFIRMED - selectCollection uses max(episode_index) from SQLite, and deleteEpisode never recalculates currentEpisodeIndex
test: read all relevant code paths
expecting: max-based logic + missing recalculation in delete
next_action: report root cause

## Symptoms

expected: After deleting episodes and re-selecting a task, episode counter reflects actual remaining episodes
actual: Counter still acts like deleted episodes exist -- stays inflated
errors: none (logic bug, not crash)
reproduction: select task -> record episodes -> delete some -> go home -> re-select same task -> counter is wrong
started: since counter logic was implemented

## Eliminated

(none -- first hypothesis was correct)

## Evidence

- timestamp: 2026-02-09T00:00:30Z
  checked: station/src/stores/taskStore.ts lines 145-156 (selectCollection)
  found: |
    Counter initialization logic:
    1. Start with `nextEpisodeIndex = collection.completed_episodes` (API count)
    2. Query SQLite via `commands.listLocalEpisodes(collection.id)`
    3. Compute `maxIdx = Math.max(...localEpisodes.map(e => e.episode_index))`
    4. Use `Math.max(nextEpisodeIndex, maxIdx + 1)` as the next episode index
    This means if episodes 0,1,2,3,4 existed and 3,4 were deleted leaving 0,1,2,
    the counter correctly computes max(apiCount, 2+1) = 3. BUT if episodes 0,1,2
    were deleted leaving only 3,4, counter computes max(apiCount, 4+1) = 5 even
    though only 2 episodes remain.
  implication: max(episode_index) is fundamentally wrong for computing "next index" after deletions because it assumes no gaps in the index sequence

- timestamp: 2026-02-09T00:00:35Z
  checked: station/src/stores/taskStore.ts lines 275-301 (deleteEpisode)
  found: |
    deleteEpisode does:
    1. Calls Rust to delete from SQLite + files + mark discarded on API
    2. Refreshes the `episodes` list from SQLite
    3. Decrements `selectedCollection.completed_episodes` by 1
    BUT it does NOT recalculate `currentEpisodeIndex`.
    So during the same session, after deleting, the counter stays at its
    old inflated value.
  implication: Two bugs -- (A) delete doesn't fix counter in current session, (B) re-select uses max(index) which stays inflated

- timestamp: 2026-02-09T00:00:40Z
  checked: station/src-tauri/src/offline_queue.rs lines 598-606 (delete_episode_record)
  found: |
    SQLite delete is a simple `DELETE FROM episodes WHERE id = ?1`.
    The row is fully removed -- no soft delete. This is correct behavior.
  implication: SQLite side is fine -- the row is gone. The problem is purely in the TypeScript counter logic.

- timestamp: 2026-02-09T00:00:45Z
  checked: station/src-tauri/src/offline_queue.rs lines 540-595 (get_episodes)
  found: |
    get_episodes returns ALL columns including episode_index for each row.
    When selectCollection calls listLocalEpisodes, it gets back only the
    episodes that still exist (deleted ones are gone). But it then takes
    max(episode_index) from the remaining rows.
  implication: If high-index episodes are deleted, max drops correctly. If LOW-index episodes are deleted, max stays the same. The real problem is the CONCEPT -- using max(index)+1 as next counter assumes indices are contiguous.

- timestamp: 2026-02-09T00:00:50Z
  checked: station/src/stores/taskStore.ts line 147 + API models
  found: |
    `collection.completed_episodes` comes from the API. The API-side column
    tracks how many episodes are completed. When episodes are deleted/discarded
    via the API, this count should be decremented server-side.
    But the station's local `completed_episodes` is only decremented in-memory
    during deleteEpisode -- the API may or may not reflect this depending on
    connectivity. On re-select, the stale API value is used as the baseline.
  implication: Third contributing factor -- API's completed_episodes may not reflect deletions, adding another inflation source

- timestamp: 2026-02-09T00:00:55Z
  checked: api/routers/episodes.py (update_episode PATCH endpoint)
  found: |
    The PATCH endpoint updates the episode status (e.g., to "discarded") but
    has NO side effect on the parent collection's completed_episodes counter.
    No API router touches completed_episodes at all -- it's only set via
    direct PATCH on /collections or defaults to 0 on creation.
    The Rust command `select_task` also hardcodes `completed_episodes: 0` in
    the TaskContext (commands.rs:837), relying entirely on the TypeScript
    side to compute the correct counter.
  implication: API never decrements completed_episodes when episodes are discarded, confirming Bug 3

## Resolution

root_cause: |
  TWO bugs in the episode counter logic, both in `station/src/stores/taskStore.ts`:

  **Bug 1 (Primary): selectCollection uses max(episode_index) instead of counting actual episodes**
  Lines 145-156: When re-selecting a task, the counter is computed as:
    `nextEpisodeIndex = Math.max(collection.completed_episodes, maxLocalIndex + 1)`
  This uses `Math.max(...localEpisodes.map(e => e.episode_index))` -- the highest
  episode_index among remaining rows. If episode indices 0-4 existed and episode 2
  is deleted, episodes 0,1,3,4 remain, and max is still 4, so counter = 5.
  This is correct behavior ONLY if indices are never reused (which is the design intent).
  But the user perceives the counter as "number of episodes" not "next index slot."

  **Bug 2 (Secondary): deleteEpisode doesn't recalculate currentEpisodeIndex**
  Lines 275-301: After deletion, `currentEpisodeIndex` is NOT updated. It only
  decrements `completed_episodes` cosmetically. If the user deletes episode 4
  (the highest), the counter should drop from 5 to 4, but it stays at 5.

  **Bug 3 (Tertiary): API never decrements completed_episodes on discard**
  Line 147: `collection.completed_episodes` comes from the API response when
  `fetchCollections` is called. The API's PATCH /episodes endpoint (api/routers/episodes.py)
  transitions status to "discarded" but has NO side effect on the parent collection's
  completed_episodes. No API router touches completed_episodes at all. So even when
  online, the API count stays inflated after deletions. On re-select,
  `Math.max(staleApiCount, maxLocalIndex+1)` takes the higher of two inflated values.

fix: |
  Three changes needed (in priority order):

  1. **station/src/stores/taskStore.ts - selectCollection (lines 145-156):**
     Replace `max(episode_index) + 1` with `localEpisodes.length` as the local
     count source. The formula becomes:
       `nextEpisodeIndex = Math.max(collection.completed_episodes, localEpisodes.length)`
     This correctly reflects actual episode count after deletions.
     NOTE: This changes semantics -- episode indices may be reused. If index
     uniqueness is required (e.g., for dataset directory naming), keep max()
     but accept the counter "gap" as intentional, and instead fix the DISPLAY
     to show `episodes.length` rather than `currentEpisodeIndex`.

  2. **station/src/stores/taskStore.ts - deleteEpisode (lines 275-301):**
     After refreshing the episodes list, recalculate `currentEpisodeIndex`
     using the same logic as selectCollection:
       `currentEpisodeIndex: episodes.length` (or max+1 if keeping index uniqueness)

  3. **api/routers/episodes.py - update_episode (lines 55-80):**
     When status transitions to "discarded", look up the parent collection and
     decrement its `completed_episodes` counter (with floor at 0). This keeps
     the API's count accurate for all clients.

verification:
files_changed: []
