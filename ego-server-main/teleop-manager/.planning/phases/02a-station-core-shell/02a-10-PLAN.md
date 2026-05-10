---
phase: 02a-station-core-shell
plan: 10
type: execute
wave: 1
depends_on: []
files_modified:
  - station/src/stores/doraStore.ts
  - station/src/components/lease-banner.tsx
  - station/src/hooks/useDoraConnection.ts
autonomous: false
gap_closure: true

must_haves:
  truths:
    - "After connecting to Dora, the lease is automatically acquired and leaseHeld becomes true within 2 seconds"
    - "If lease is denied (another client holds it), a banner shows who holds it and offers a Retry button"
    - "User can manually release and re-acquire the lease via UI buttons"
    - "During lease acquisition, a visual pending state (spinner or pulse) is shown"
    - "When lease is held, teleop and recording controls become enabled"
  artifacts:
    - path: "station/src/stores/doraStore.ts"
      provides: "leaseAcquiring state field and updated acquireLease/releaseLease actions"
      contains: "leaseAcquiring"
    - path: "station/src/components/lease-banner.tsx"
      provides: "Lease control UI with acquire/release buttons, pending state, denied state"
      min_lines: 50
    - path: "station/src/hooks/useDoraConnection.ts"
      provides: "Auto-acquire lease after connection status changes to connected"
      contains: "acquireLease"
  key_links:
    - from: "station/src/hooks/useDoraConnection.ts"
      to: "station/src/stores/doraStore.ts"
      via: "calls acquireLease() when connectionStatus transitions to connected"
      pattern: "acquireLease"
    - from: "station/src/components/lease-banner.tsx"
      to: "station/src/stores/doraStore.ts"
      via: "reads leaseHeld, leaseAcquiring, leaseHolder; calls acquireLease/releaseLease"
      pattern: "useDoraStore"
---

<objective>
Make lease acquisition work robustly: auto-acquire on connect, manual acquire/release via UI, visual feedback for pending/denied states, and polished error handling.

Purpose: Without a working lease, all controls (teleop, recording) are permanently disabled. The Rust IPC client already sends acquire_lease on connect, but the frontend has no feedback, no retry mechanism, and no manual control. This plan closes the gap so the operator always knows their lease status and can take action.

Output: Updated Zustand store with lease acquisition state, an upgraded LeaseBanner component that serves as the lease control center, and auto-acquire wiring in the connection hook.
</objective>

<execution_context>
@/home/mateoclean/.claude/get-shit-done/workflows/execute-plan.md
@/home/mateoclean/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@.planning/PROJECT.md
@.planning/ROADMAP.md
@.planning/STATE.md
@station/src/stores/doraStore.ts
@station/src/components/lease-banner.tsx
@station/src/hooks/useDoraConnection.ts
@station/src/lib/tauri.ts
@station/src/App.tsx
@station/src/components/teleop-toggle.tsx
@station/src/components/recording-controls.tsx
@station/src-tauri/src/ipc_client.rs
@station/src-tauri/src/state.rs
</context>

<tasks>

<task type="auto">
  <name>Task 1: Add lease acquisition state to store and wire auto-acquire in connection hook</name>
  <files>
    station/src/stores/doraStore.ts
    station/src/hooks/useDoraConnection.ts
  </files>
  <action>
**doraStore.ts changes:**

1. Add a `leaseAcquiring` boolean field to `DoraState` interface, default `false`.

2. Update the `acquireLease` action to:
   - Set `leaseAcquiring: true` before calling `commands.acquireLease(clientName)`
   - Wrap in try/catch; on error, set `leaseAcquiring: false`
   - Do NOT set `leaseAcquiring: false` on success -- that happens when the LeaseGrantedResponse or LeaseDeniedResponse arrives via `updateFromStatus`

3. Update `updateFromStatus` to set `leaseAcquiring: false` whenever lease state is updated (because a lease response has arrived -- either granted or denied). Specifically: after setting `leaseHeld`, `leaseId`, `leaseHolder` from the payload, also set `leaseAcquiring: false`.

4. Add a `releaseLease` action update: set `leaseAcquiring: false` and `leaseHeld: false` optimistically when release is called (the Rust side will confirm via status event).

**useDoraConnection.ts changes:**

The Rust IPC client already sends acquire_lease on initial connect (line 479 of ipc_client.rs) and on reconnect (line 395). However, the frontend Zustand store doesn't know this is happening, so `leaseAcquiring` is never set to true for the initial auto-acquire.

Add a subscription to the dora:status event that detects when `connectionStatus` transitions to `"connected"` and sets `leaseAcquiring: true` in the store. This way the UI shows the pending state while the Rust-side auto-acquire completes.

Implementation:
- In the existing `listen<DoraStatusPayload>` callback, after calling `updateFromStatus(event.payload)`, check if the connection status just became "connected" AND lease is not yet held. If so, call `useDoraStore.getState().setLeaseAcquiring(true)` (add this simple setter to the store).
- Actually, simpler approach: Add a small `useEffect` that watches `connectionStatus` from the store. When it transitions to `"connected"`, set `leaseAcquiring: true`. The Rust side is already sending the acquire_lease message, so this just provides the frontend pending state. The `leaseAcquiring` will be set back to `false` when the lease response arrives via `updateFromStatus`.

Wait -- even simpler. Since `updateFromStatus` runs on every status event and we set `leaseAcquiring: false` there, we need to make sure it only clears when we actually get a lease response, not on every status broadcast. The StatusBroadcast from the server includes lease info, so when `payload.lease.held` changes from false to true (or when `payload.lease.holder` changes from null to a value), that's the signal.

Best approach:
- In `updateFromStatus`, check if lease state is changing: if `payload.lease.held !== get().leaseHeld` or `payload.lease.holder !== get().leaseHolder`, then also set `leaseAcquiring: false`. This way regular status broadcasts that don't change lease state won't clear the acquiring flag.
- Add a `setLeaseAcquiring` action: `(acquiring: boolean) => set({ leaseAcquiring: acquiring })`
- In `useDoraConnection.ts`, add a second `useEffect` with a ref tracking previous connectionStatus. When connectionStatus transitions to "connected", set `leaseAcquiring: true`. Use `useDoraStore.subscribe` with a selector for `connectionStatus` to detect the transition.

Simpler implementation for useDoraConnection.ts:
```typescript
// After the existing useEffect, add:
useEffect(() => {
  // Track connection transitions to set lease acquiring state
  const unsub = useDoraStore.subscribe(
    (state) => state.connectionStatus,
    (curr, prev) => {
      if (curr === "connected" && prev !== "connected") {
        // Rust IPC client auto-acquires lease on connect
        // Set acquiring state so UI shows pending feedback
        useDoraStore.getState().setLeaseAcquiring(true);
      }
    }
  );
  return unsub;
}, []);
```

IMPORTANT: This uses Zustand's `subscribe` with a selector, which requires the `subscribeWithSelector` middleware. Check if doraStore already uses it. If not, add it. Looking at the existing code, the store uses plain `create<DoraState>()` without middleware. The `subscribe` method on a plain store does NOT support selectors.

Alternative without middleware: Use `useDoraStore.subscribe((state) => { ... })` which fires on every state change, and track previous connectionStatus via a ref:

In useDoraConnection.ts:
```typescript
useEffect(() => {
  let prevConnection = useDoraStore.getState().connectionStatus;
  const unsub = useDoraStore.subscribe((state) => {
    if (state.connectionStatus === "connected" && prevConnection !== "connected") {
      // Rust auto-acquires lease on connect; set pending state for UI
      if (!state.leaseHeld) {
        useDoraStore.setState({ leaseAcquiring: true });
      }
    }
    prevConnection = state.connectionStatus;
  });
  return unsub;
}, []);
```

This approach avoids adding middleware. Use `useDoraStore.setState` directly since `setLeaseAcquiring` is just a simple setter.

For the `updateFromStatus` change in doraStore.ts, detect lease state changes:
```typescript
updateFromStatus: (payload: DoraStatusPayload) => {
  const prev = get();
  const leaseChanged = payload.lease.held !== prev.leaseHeld
    || payload.lease.holder !== prev.leaseHolder;

  set({
    // ... existing fields ...
    // Clear acquiring flag only when lease state actually changes
    ...(leaseChanged ? { leaseAcquiring: false } : {}),
  });
},
```
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station && npx tsc --noEmit` to confirm no type errors.
    Verify doraStore.ts has `leaseAcquiring` field in DoraState interface and initial state.
    Verify useDoraConnection.ts has the subscribe effect for connection transitions.
  </verify>
  <done>
    - doraStore has `leaseAcquiring: boolean` state field, defaulting to false
    - `acquireLease` action sets `leaseAcquiring: true` before calling command
    - `updateFromStatus` clears `leaseAcquiring` when lease state changes
    - useDoraConnection detects "connected" transition and sets `leaseAcquiring: true`
    - TypeScript compiles without errors
  </done>
</task>

<task type="auto">
  <name>Task 2: Upgrade LeaseBanner to full lease control component with acquire/release buttons and states</name>
  <files>
    station/src/components/lease-banner.tsx
  </files>
  <action>
Rewrite LeaseBanner from a simple read-only banner into a compact lease status/control component. It should handle ALL lease states:

**State 1: Connected, lease acquiring (leaseAcquiring=true, leaseHeld=false)**
Show a subtle info banner with an animated pulse dot and text "Acquiring control lease..." in a muted style. No buttons needed -- just feedback that it's in progress.

**State 2: Connected, lease held (leaseHeld=true)**
Show a compact success indicator -- a small green banner or inline badge showing "Control lease active" with a "Release" button (ghost variant, small). This gives the user confidence they have control AND a way to release it. Keep it minimal -- this is the happy path.

**State 3: Connected, lease denied (leaseAcquiring=false, leaseHeld=false, leaseHolder !== null)**
Show a warning banner (existing style) with "Control lease held by {leaseHolder}" and a prominent "Request Lease" button. This is the retry path.

**State 4: Connected, no lease and not acquiring (leaseAcquiring=false, leaseHeld=false, leaseHolder === null)**
Show a neutral banner with "No control lease" and an "Acquire Lease" button. This handles edge cases where lease was released or never acquired.

**State 5: Disconnected**
Show nothing (return null). Lease management is irrelevant when disconnected.

Implementation details:
- Import `useDoraStore` selectors: `leaseHeld`, `leaseAcquiring`, `leaseHolder`, `connectionStatus`
- Import `acquireLease` and `releaseLease` actions from the store
- Use primitive selectors (one per field) to prevent cross-slice re-renders (matching existing pattern)
- Use existing UI components: `Alert`, `AlertTitle`, `AlertDescription`, `Button`, `Badge` from the project's shadcn components
- Import icons from lucide-react: `ShieldCheck` (lease held), `ShieldAlert` (denied), `Shield` (no lease), `Loader2` (acquiring)
- The banner sits between the header and main content (already positioned in App.tsx)
- Keep the `rounded-none border-x-0 border-t-0` classes for full-width banner style
- For the "lease held" state, use a more subtle variant -- maybe a thin green top-border bar rather than a full alert, or just use the success variant of Alert with compact padding

Button handlers:
- "Acquire Lease" / "Request Lease": call `useDoraStore.getState().acquireLease("station")`
- "Release": call `useDoraStore.getState().releaseLease()`

Design considerations matching existing Verlet/frosted-glass aesthetic:
- Use `text-[12px]` for descriptions (matching other components)
- Use `text-[14px]` for titles
- Keep the banner compact (not too tall) since it sits above the camera grid
- The acquiring state should use `animate-pulse` on the dot/icon (matching ConnectionStatus pattern)

The component should feel polished. The user specifically asked for lease acquisition to work "extremely well." This means:
- Instant visual feedback when acquiring
- Clear indication of who holds the lease when denied
- One-click retry
- Smooth transitions between states (CSS transition-all)
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station && npx tsc --noEmit` to confirm no type errors.
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station && bun run build` to confirm full build succeeds.
    Verify lease-banner.tsx handles all 5 states described above.
    Verify it imports and uses acquireLease/releaseLease from the store.
  </verify>
  <done>
    - LeaseBanner handles all 5 lease states with appropriate UI
    - Acquiring state shows animated spinner/pulse
    - Denied state shows holder name and "Request Lease" button
    - Held state shows success indicator and "Release" button
    - No-lease state shows "Acquire Lease" button
    - Disconnected state renders nothing
    - Full build passes without errors
  </done>
</task>

<task type="checkpoint:human-verify" gate="blocking">
  <what-built>
    Complete lease acquisition flow:
    1. Auto-acquire on connect (Rust side already did this, now frontend shows pending state)
    2. Visual feedback during acquisition (pulsing banner)
    3. Success indicator when lease is held (green banner with release option)
    4. Denied state with retry button (warning banner with holder name)
    5. Manual acquire/release via buttons
  </what-built>
  <how-to-verify>
    1. Start the Dora dataflow: `cd /home/mateoclean/Documents/GitHub/teleop-manager && dora start dora/dataflows/test_full_stack.yaml`
    2. Launch the station app: `cd station && bun run tauri dev`
    3. Watch the lease banner area (between header and camera grid):
       - On connect, you should briefly see "Acquiring control lease..." with a pulse animation
       - Within 1-2 seconds, it should transition to "Control lease active" (green/success state)
    4. Verify teleop toggle and recording controls are now ENABLED (not grayed out)
    5. Click "Release" on the lease banner -- controls should become disabled, banner should show "Acquire Lease" button
    6. Click "Acquire Lease" -- should return to the held state
    7. (Optional) If you can run a second client, verify the denied state shows the other holder's name
  </how-to-verify>
  <resume-signal>Type "approved" or describe issues</resume-signal>
</task>

</tasks>

<verification>
1. `cd /home/mateoclean/Documents/GitHub/teleop-manager/station && npx tsc --noEmit` -- no type errors
2. `cd /home/mateoclean/Documents/GitHub/teleop-manager/station && bun run build` -- full build succeeds
3. doraStore.ts contains `leaseAcquiring` field and updated `updateFromStatus` logic
4. lease-banner.tsx handles 5 distinct lease states with buttons and visual feedback
5. useDoraConnection.ts detects connection and sets leaseAcquiring state
</verification>

<success_criteria>
- Operator connects to Dora and lease is visually acquired within seconds
- All 5 lease states render appropriate UI (acquiring, held, denied, no-lease, disconnected)
- Manual acquire/release works via UI buttons
- Teleop and recording controls enable when lease is held, disable when released
- Build passes cleanly
</success_criteria>

<output>
After completion, create `.planning/phases/02a-station-core-shell/02a-10-SUMMARY.md`
</output>
