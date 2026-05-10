---
phase: quick
plan: 002
type: execute
wave: 1
depends_on: []
files_modified:
  - dora/operators/python/recorder_node.py
  - station/src/stores/taskStore.ts
autonomous: true

must_haves:
  truths:
    - "User can stop a recording and immediately start a new one without waiting for previous finalization"
    - "Homepage task cards show updated episode counts immediately after completing or deleting an episode"
    - "Rust binary is rebuilt with parallel encoding support"
  artifacts:
    - path: "dora/operators/python/recorder_node.py"
      provides: "Concurrent finalization support via thread list and queue"
      contains: "finalize_threads"
    - path: "station/src/stores/taskStore.ts"
      provides: "Optimistic collection count updates"
      contains: "completed_episodes"
    - path: "dora/operators/rust/teleop_recorder/python/teleop_recorder/teleop_recorder.cpython-312-x86_64-linux-gnu.so"
      provides: "Rebuilt Rust recorder binary with parallel encoding"
  key_links:
    - from: "dora/operators/python/recorder_node.py"
      to: "queue.Queue"
      via: "finalize_queue for thread-safe result passing"
      pattern: "finalize_queue"
    - from: "station/src/stores/taskStore.ts"
      to: "collections[]"
      via: "optimistic update in completeEpisode and deleteEpisode"
      pattern: "completed_episodes.*[+-].*1"
---

<objective>
Fix two live bugs: (1) episode finalization blocks new recordings because recorder_node.py rejects STOP commands while a previous finalization thread is alive, and (2) homepage task cards show stale episode counts because completeEpisode/deleteEpisode don't optimistically update the collections[] array. Also rebuild the stale Rust binary.

Purpose: Eliminate friction in rapid-fire recording workflows and ensure task card counts are always visually consistent.
Output: Patched recorder_node.py with concurrent finalization, patched taskStore.ts with optimistic updates, rebuilt .so binary.
</objective>

<execution_context>
@/home/mateoclean/.claude/get-shit-done/workflows/execute-plan.md
@/home/mateoclean/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@dora/operators/python/recorder_node.py
@station/src/stores/taskStore.ts
</context>

<tasks>

<task type="auto">
  <name>Task 1: Allow concurrent finalizations in recorder_node.py</name>
  <files>dora/operators/python/recorder_node.py</files>
  <action>
Modify `dora/operators/python/recorder_node.py` to support multiple concurrent finalization threads:

a) Add `import queue` after `import json` (line 18 area).

b) Replace the single-thread finalization state variables (lines ~214-215):
   ```python
   # OLD:
   finalize_thread: Optional[threading.Thread] = None
   finalize_result: Optional[dict] = None

   # NEW:
   finalize_threads: list[threading.Thread] = []
   finalize_queue: queue.Queue = queue.Queue()
   ```

c) Replace the main-loop completion check (lines ~232-246) that polls `finalize_thread.is_alive()` with a non-blocking queue drain:
   ```python
   # Drain completed finalization results (non-blocking)
   while True:
       try:
           result = finalize_queue.get_nowait()
       except queue.Empty:
           break
       if result["error"]:
           print(f"[recorder_node] Background finalization failed: {result['error']}")
       send_status(
           node, state,
           result["final_status"],
           result["episode_index"],
           result["dataset_path"],
           error_counts,
       )
   # Prune dead threads
   finalize_threads = [t for t in finalize_threads if t.is_alive()]
   ```

d) REMOVE the stop guard (lines ~331-333) that rejects STOP commands while previous finalization is alive:
   ```python
   # DELETE THESE LINES:
   if finalize_thread is not None and finalize_thread.is_alive():
       print(f"[recorder_node] Cannot stop: still finalizing previous episode")
       continue
   ```

e) Update the background finalization function to push results to the queue instead of assigning to `finalize_result`:
   - Remove `nonlocal finalize_result` from `_finalize_in_background`
   - Replace all `finalize_result = {...}` assignments with `finalize_queue.put({...})`

f) Update thread creation to append to the list:
   ```python
   # OLD:
   finalize_thread = threading.Thread(target=_finalize_in_background, daemon=True)
   finalize_thread.start()

   # NEW:
   t = threading.Thread(target=_finalize_in_background, daemon=True)
   t.start()
   finalize_threads.append(t)
   ```

g) Update shutdown cleanup (finally block, lines ~481-485) to wait for ALL threads:
   ```python
   # Wait for all background finalizations to complete
   for t in finalize_threads:
       if t.is_alive():
           print("[recorder_node] Waiting for background finalization to complete...")
           t.join(timeout=60)
           if t.is_alive():
               print("[recorder_node] WARNING: Background finalization did not complete in time")
   ```

Safety notes: Each finalization thread owns its own RecordingSession (captured at spawn time via default params). RecordingSession.finalize() consumes state via .take() -- no shared mutable state. File paths are unique per episode_index. queue.Queue is thread-safe. finalize_threads list is only modified by the main thread.
  </action>
  <verify>
    Run `python -c "import ast; ast.parse(open('dora/operators/python/recorder_node.py').read()); print('OK')"` to verify syntax.
    Grep for "finalize_threads" and "finalize_queue" to confirm new variables exist.
    Grep for "Cannot stop: still finalizing" to confirm the blocking guard is REMOVED.
    Grep for "nonlocal finalize_result" to confirm it is REMOVED.
  </verify>
  <done>
    recorder_node.py uses finalize_threads list + finalize_queue instead of single finalize_thread + finalize_result.
    The stop guard that rejected STOP commands during active finalization is removed.
    Background threads push results to queue. Main loop drains queue non-blocking.
    Shutdown waits for all threads.
  </done>
</task>

<task type="auto">
  <name>Task 2: Optimistic updates for task card counts in taskStore.ts</name>
  <files>station/src/stores/taskStore.ts</files>
  <action>
Modify `station/src/stores/taskStore.ts` to optimistically update the `collections[]` array in both `completeEpisode` and `deleteEpisode`:

a) In `completeEpisode` (line ~281), change the final `set(() => ({...}))` to `set((s) => ({...}))` and add an optimistic increment of completed_episodes in the collections array:
   ```typescript
   set((s) => ({
     currentEpisodeIndex: findNextAvailableIndex(withNew),
     lastEpisodeSummary: null,
     collections: s.collections.map((c) =>
       c.id === selectedCollection.id
         ? { ...c, completed_episodes: c.completed_episodes + 1 }
         : c,
     ),
   }));
   ```

b) In `deleteEpisode` (line ~316 area), right before the `get().refreshCollections()` call, add an optimistic decrement. Change the existing `set(() => ({...}))` block to also update collections:
   ```typescript
   set((s) => ({
     episodes,
     currentEpisodeIndex: findNextAvailableIndex(episodes),
     collections: s.collections.map((c) =>
       c.id === selectedCollection.id
         ? { ...c, completed_episodes: Math.max(0, c.completed_episodes - 1) }
         : c,
     ),
   }));
   ```

Both paths still call `refreshCollections()` which overwrites with the authoritative API-computed COUNT, correcting any optimistic drift.

Do NOT modify selectedCollection in these updates -- it gets refreshed via refreshCollections -> `collections.find()` sync (line ~211).
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station && npx tsc --noEmit --pretty 2>&1 | head -30` to verify TypeScript compiles.
    Grep taskStore.ts for "completed_episodes" to confirm optimistic updates exist in both completeEpisode and deleteEpisode.
    Grep for "Math.max(0" to confirm the decrement uses a floor of 0.
  </verify>
  <done>
    completeEpisode optimistically increments completed_episodes in collections[] for the active collection.
    deleteEpisode optimistically decrements completed_episodes (floored at 0) in collections[] for the active collection.
    Both still fire refreshCollections() for authoritative correction.
    TypeScript compiles without errors.
  </done>
</task>

<task type="auto">
  <name>Task 3: Rebuild stale Rust recorder binary</name>
  <files>dora/operators/rust/teleop_recorder/python/teleop_recorder/teleop_recorder.cpython-312-x86_64-linux-gnu.so</files>
  <action>
Rebuild the Rust teleop_recorder .so binary which predates the parallel encoding commit:

```bash
cd /home/mateoclean/Documents/GitHub/teleop-manager/dora/operators/rust/teleop_recorder
VIRTUAL_ENV=/home/mateoclean/Documents/GitHub/teleop-manager/dora/.venv maturin develop --release
```

After rebuild, verify the .so timestamp is fresh:
```bash
ls -la /home/mateoclean/Documents/GitHub/teleop-manager/dora/operators/rust/teleop_recorder/python/teleop_recorder/teleop_recorder.cpython-312-x86_64-linux-gnu.so
```

The binary should now include parallel camera encoding via std::thread::scope (from the 03.1-05 phase work).
  </action>
  <verify>
    ls -la on the .so file shows today's date (2026-02-10).
    `python -c "from teleop_recorder import RecordingSession; print('OK')"` succeeds (run from dora/.venv).
  </verify>
  <done>
    The .so binary is rebuilt with the latest Rust source including parallel encoding.
    Timestamp on the binary is from today's build.
  </done>
</task>

</tasks>

<verification>
1. Syntax check on recorder_node.py: `python -c "import ast; ast.parse(open('dora/operators/python/recorder_node.py').read())"` passes.
2. TypeScript check on station: `cd station && npx tsc --noEmit` passes.
3. No "Cannot stop: still finalizing" guard in recorder_node.py.
4. "finalize_queue" and "finalize_threads" present in recorder_node.py.
5. "completed_episodes" optimistic updates in both completeEpisode and deleteEpisode in taskStore.ts.
6. Rust .so binary has today's date.
</verification>

<success_criteria>
- recorder_node.py supports concurrent finalization threads without blocking new STOP commands
- taskStore.ts optimistically updates collections[] counts on complete and delete
- Rust binary is rebuilt with parallel encoding support
- All code compiles/parses without errors
</success_criteria>

<output>
After completion, create `.planning/quick/002-finalization-blocking-and-task-card-counts/002-SUMMARY.md`
</output>
