---
status: diagnosed
trigger: "Task card progress not updating + nav display appears contradictory"
created: 2026-02-09T00:00:00Z
updated: 2026-02-10T00:00:00Z
---

## Current Focus

hypothesis: PARTIALLY FIXED — Sub-issue 1 (nav label) fixed, Bug B (backend) fixed via computed COUNT, but Bug A (frontend optimistic update) is STILL PRESENT
test: Re-read all code paths on 2026-02-10
expecting: N/A - confirmed remaining bug
next_action: Fix Bug A — add optimistic increment to collections[] in completeEpisode()

## What's Been Fixed (as of 2026-02-10)

- **Sub-issue 1 (nav label):** FIXED. Changed to "Up next: Episode X" in task-recording-view.tsx.
- **Bug B (backend):** FIXED via `_annotate_completed_episodes()` in collections.py — computes COUNT dynamically, excludes discarded. Static column is overwritten on every API response.

## What's Still Live

- **Bug A (frontend optimistic update):** `completeEpisode()` in taskStore.ts does NOT optimistically increment `completed_episodes` on `collections[]`. TaskCard reads from `collections[]`, so progress only updates after `refreshCollections()` network round-trip completes. Not instant.

## Symptoms

expected: After recording an episode, homepage task cards should show updated progress (e.g., "9 of 50 episodes") and the nav counter should be clear
actual: (1) Homepage task progress bars and counts never update after recording. (2) Nav shows "Recording episode 9 of 50, 8 completed, 16%" which seems contradictory
errors: None (no console errors, just stale data)
reproduction: Record an episode, go back to homepage, observe task card still shows old count
started: Since task card system was implemented

## Eliminated

(none - root causes identified on first investigation pass)

## Evidence

- timestamp: 2026-02-09
  checked: task-card.tsx reads `collection.completed_episodes` from its prop (line 27)
  found: TaskCard receives collection objects from the `collections` array in the store, NOT from `selectedCollection`
  implication: Any optimistic update must target the `collections[]` array entries, not just `selectedCollection`

- timestamp: 2026-02-09
  checked: task-list.tsx passes collections to TaskCard via `useTaskStore((s) => s.collections)` (line 78)
  found: TaskList maps over `collections` from the store and passes each entry as a prop to TaskCard
  implication: Confirms TaskCard is bound to the `collections` array, not selectedCollection

- timestamp: 2026-02-09
  checked: taskStore.ts `completeEpisode()` (lines 220-256) - the optimistic update path
  found: The optimistic `set()` call on line 247-256 updates `selectedCollection.completed_episodes` but DOES NOT update the matching entry in `collections[]`
  implication: ROOT CAUSE for homepage stale progress - `collections[i]` never gets the +1 increment

- timestamp: 2026-02-09
  checked: taskStore.ts `completeEpisode()` calls `refreshCollections()` in `.then()` (line 240)
  found: `refreshCollections` calls `commands.fetchCollections()` which calls the remote API `GET /api/v1/my/collections`
  implication: Even if re-fetch succeeds, it depends on the API returning updated completed_episodes

- timestamp: 2026-02-09
  checked: API `create_episode` endpoint in `api/routers/episodes.py` (lines 30-39)
  found: `create_episode` just does `Episode(**body.model_dump())` + commit. It NEVER increments `TaskCollection.completed_episodes`
  implication: ROOT CAUSE (backend) - the API never updates the collection's completed_episodes counter when an episode is created

- timestamp: 2026-02-09
  checked: API `my_collections` endpoint in `api/routers/collections.py` (lines 80-88)
  found: Returns `TaskCollection` rows directly from DB. `completed_episodes` is a static column, not a computed value
  implication: Since nobody writes to `completed_episodes`, `refreshCollections()` always returns the original value (likely 0)

- timestamp: 2026-02-09
  checked: Sync route `_handle_create_episode` in `api/routers/sync.py` (lines 59-91)
  found: Also does not increment `completed_episodes` on the collection
  implication: Neither the direct API path nor the offline-sync path updates the counter

- timestamp: 2026-02-09
  checked: task-recording-view.tsx nav counter (lines 148-166)
  found: Display is "Recording episode {currentEpisodeIndex+1} of {target}" + "{currentEpisodeIndex} completed" + "{currentEpisodeIndex/target * 100}%". With index=8: shows "Recording episode 9 of 50, 8 completed, 16%"
  implication: Not a bug per se - the percentage (16%) and completed count (8) are consistent. The confusion is UX: "Recording episode 9" reads like "I've recorded 9" but actually means "next to record is #9"

## Resolution

root_cause: |
  **Sub-issue 1 (nav appears contradictory):**
  UX/labeling issue only. The nav displays:
    "Recording episode {currentEpisodeIndex + 1} of {target}"
    "{currentEpisodeIndex} completed"
    "{Math.round((currentEpisodeIndex / target) * 100)}%"
  With currentEpisodeIndex=8: "Recording episode 9 of 50, 8 completed, 16%"
  The percentage (16% = 8/50) matches completed (8), not "episode 9".
  Users read "Recording episode 9" as "I've done 9" but it means "about to record #9".
  The word "Recording" is ambiguous -- it could mean "currently recording #9" or "the recording labeled 9".

  **Sub-issue 2 (homepage task progress never updates):**
  Two compounding bugs:

  BUG A (Frontend - taskStore.ts): The `completeEpisode()` optimistic update (lines 247-256)
  updates `selectedCollection.completed_episodes` but NOT the matching entry in the
  `collections[]` array. `TaskCard` reads from `collections[]`, so it never sees the increment.

  BUG B (Backend - episodes.py + sync.py): Neither `create_episode` nor `_handle_create_episode`
  increments `TaskCollection.completed_episodes` in the database. The column stays at its
  initial value (0). So even when `refreshCollections()` re-fetches from the API, the
  response still has completed_episodes=0 (or whatever the initial seed value was).

  The bugs compound: the frontend optimistic update misses the collections array (Bug A),
  AND the backend fallback (re-fetch) returns stale data because it never updates the
  counter (Bug B).

fix: (not applied - diagnosis only)
verification: (not applied)
files_changed: []

## Fix Direction

**Sub-issue 1 (nav wording):**
- Change "Recording episode 9" to "Next: Episode 9" or "Episode 9 of 50"
- Or change percentage to use (currentEpisodeIndex+1)/target so "episode 9 of 50 = 18%"
- File: `station/src/components/task-recording-view.tsx` lines 148-166

**Sub-issue 2, Bug A (frontend optimistic update):**
- In `taskStore.ts` `completeEpisode()`, also update the matching entry in `collections[]`:
  ```
  collections: s.collections.map(c =>
    c.id === s.selectedCollection?.id
      ? { ...c, completed_episodes: c.completed_episodes + 1 }
      : c
  )
  ```
- File: `station/src/stores/taskStore.ts` line 247-256

**Sub-issue 2, Bug B (backend counter never incremented):**
- In `api/routers/episodes.py` `create_episode()`, after creating the episode, increment
  the collection's completed_episodes:
  ```python
  collection = await db.get(TaskCollection, body.collection_id)
  if collection:
      collection.completed_episodes += 1
  ```
- Same fix needed in `api/routers/sync.py` `_handle_create_episode()`
- Consider: should this only increment when status="completed"? Currently episodes can be
  created with status="recording" and later transitioned to "completed". May need to
  increment on status transition instead.
- Alternative: make completed_episodes a computed/virtual column (COUNT of episodes
  with status='completed' for that collection). More correct but requires a join or
  subquery on every collection fetch.
