---
phase: 02b-station-identity-auth
plan: 06
type: execute
wave: 5
depends_on: ["02b-05"]
files_modified:
  - station/src/components/auth-gate.tsx
  - station/src/components/operator-badge.tsx
  - station/src/components/token-expiry-banner.tsx
  - station/src/components/recording-controls.tsx
  - station/src/App.tsx
autonomous: false

must_haves:
  truths:
    - "Operator name is displayed in the top header bar when logged in"
    - "Switch operator button shows login form without clearing station state"
    - "Token expiry banner appears when re-login is needed"
    - "Recording button is disabled when auth state is not OperatorLoggedIn"
    - "Login screen displays station identity (name + truncated fingerprint)"
  artifacts:
    - path: "station/src/components/operator-badge.tsx"
      provides: "Operator name display in header with logout/switch button"
      min_lines: 20
    - path: "station/src/components/token-expiry-banner.tsx"
      provides: "Re-login needed banner for token expiry"
      min_lines: 15
    - path: "station/src/components/recording-controls.tsx"
      provides: "Recording button disabled when not logged in"
      contains: "authStore|can_record|disabled"
  key_links:
    - from: "station/src/components/operator-badge.tsx"
      to: "station/src/stores/authStore.ts"
      via: "Reads operator name and provides logout/switch actions"
      pattern: "useAuthStore|operator_name|logout|switchOperator"
    - from: "station/src/components/token-expiry-banner.tsx"
      to: "station/src/stores/authStore.ts"
      via: "Reads tokenExpired flag"
      pattern: "useAuthStore|tokenExpired"
    - from: "station/src/components/recording-controls.tsx"
      to: "station/src/stores/authStore.ts"
      via: "Checks auth status to disable recording"
      pattern: "useAuthStore|auth\\.status|disabled"
---

<objective>
Complete the auth UI with operator badge in header, token expiry banner, recording gate in UI, and polished login screen. This is the final plan that connects all auth UI elements.

Purpose: After this plan, the full auth experience is complete: operators see their name, can switch users, get notified about token expiry, and recording is properly gated in both backend and UI.
Output: operator-badge.tsx, token-expiry-banner.tsx, updated recording-controls.tsx, polished login screen.
</objective>

<execution_context>
@/home/mateoclean/.claude/get-shit-done/workflows/execute-plan.md
@/home/mateoclean/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@.planning/PROJECT.md
@.planning/ROADMAP.md
@.planning/STATE.md
@.planning/phases/02b-station-identity-auth/02b-CONTEXT.md
@.planning/phases/02b-station-identity-auth/02b-05-SUMMARY.md
@station/src/stores/authStore.ts
@station/src/components/auth-gate.tsx
@station/src/components/recording-controls.tsx
@station/src/App.tsx
</context>

<tasks>

<task type="auto">
  <name>Task 1: Create operator badge, token expiry banner, and update header</name>
  <files>
    station/src/components/operator-badge.tsx
    station/src/components/token-expiry-banner.tsx
    station/src/App.tsx
  </files>
  <action>
1. Create `station/src/components/operator-badge.tsx`:
   Per user decision: operator name displayed in the top header bar when logged in, always visible.
   Per user decision: "Switch operator" quick-switch button.
   Per user decision: no auto-logout on inactivity.

   - Display operator's `display_name` from authStore (auth.operator_name when status === "active")
   - Small badge/chip with operator name and a dropdown or two buttons:
     a. "Switch" button -- calls `authStore.switchOperator()` (which calls logout, reverts to login screen, preserving Dora connection/cameras per user decision)
     b. "Logout" button -- calls `authStore.logout()`
   - Use existing shadcn Button component (ghost variant for compact header fit)
   - If not active, render nothing (this component only shows when logged in)

2. Create `station/src/components/token-expiry-banner.tsx`:
   Per user decision: on token expiry mid-session, show "re-login needed" banner, continue local operations.
   - Reads `tokenExpired` from authStore
   - When true: renders a warning banner below the header (similar to LeaseBanner pattern)
   - Banner text: "Session expired. Please re-login to sync with the API."
   - "Re-login" button that calls `authStore.switchOperator()` (shows login form)
   - Use existing Alert component from shadcn/ui with warning variant
   - When tokenExpired is false: render nothing

3. Update `station/src/App.tsx` (the OperatorDashboard component created in plan 05):
   - Add OperatorBadge to the header, between ConnectionStatus and ModeToggle:
     ```tsx
     <div className="flex items-center gap-3">
       <OperatorBadge />
       <ConnectionStatus />
       <ModeToggle />
     </div>
     ```
   - Add TokenExpiryBanner below the header, alongside/above LeaseBanner:
     ```tsx
     <TokenExpiryBanner />
     <LeaseBanner />
     ```
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station && npx tsc --noEmit` -- no type errors.
  </verify>
  <done>Operator name visible in header when logged in. Switch operator and logout buttons work. Token expiry banner renders when session expires.</done>
</task>

<task type="auto">
  <name>Task 2: Add recording UI gate and polish login screen</name>
  <files>
    station/src/components/recording-controls.tsx
    station/src/components/auth-gate.tsx
  </files>
  <action>
1. Update `station/src/components/recording-controls.tsx`:
   Per user decision: recording gate on pending stations is a hard block, not just a warning.
   - Import authStore and check auth status
   - Disable the "Start Recording" button when auth status is NOT "active"
   - Show a tooltip or subtle text: "Login required to record" when disabled due to auth
   - The Rust backend already returns AUTH_NOT_READY error (from plan 04), but the UI should proactively disable to prevent the error from ever being triggered
   - Use `useAuthStore(s => s.auth.status)` with primitive selector to avoid unnecessary re-renders

2. Polish the LoginScreen in `station/src/components/auth-gate.tsx`:
   Per user decision: login page displays station identity (station name + truncated fingerprint) so operators know which station they're at.
   Per user decision: "registered but no operator" state shows login screen only, no teleop, no recording.

   The LoginScreen (created as basic in plan 05) should be polished:
   - Centered card layout with Verlet design (frosted glass, consistent with setup wizard)
   - Station identity display at top: station name in serif font, truncated fingerprint below in mono font
   - Email + password form fields with proper labels
   - Submit button with loading state
   - Error display (from authStore.error) with clear error on input change
   - Enter key submits form
   - Use existing shadcn components: Card, CardHeader, CardContent, Input, Button, Label
   - Station name should be prominent (e.g., "Station: Lab-01")
   - Fingerprint truncated to first 16 hex chars + "..." displayed in JetBrains Mono
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station && npx tsc --noEmit` -- no type errors.
    Run `npm run build` -- production build succeeds.
  </verify>
  <done>Recording button disabled when not logged in. Login screen shows station identity and provides clean email/password form. Auth UI is complete.</done>
</task>

<task type="checkpoint:human-verify" gate="blocking">
  <what-built>Complete auth flow: setup wizard (first launch), pending approval screen, login screen with station identity, operator badge in header, token expiry banner, recording gate</what-built>
  <how-to-verify>
1. Run the station app: `cd station && npm run tauri dev`
2. On first launch, verify the setup wizard appears (not the dashboard)
3. Enter API URL and station name, click Generate Identity
4. Verify the pending approval screen shows with "Check Status" button
5. (If API is running) Approve the station, click Check Status, verify login screen appears
6. Login screen should show station name + truncated fingerprint
7. Enter operator credentials, verify dashboard appears with operator name in header
8. Verify "Switch" button returns to login screen without disconnecting Dora
9. Verify recording button is disabled when not logged in
10. Check light/dark mode renders correctly for all auth screens
  </how-to-verify>
  <resume-signal>Type "approved" or describe issues</resume-signal>
</task>

</tasks>

<verification>
- `npx tsc --noEmit` passes (no type errors)
- `npm run build` succeeds
- Operator name visible in header (always visible per user decision)
- Switch operator preserves station state (cameras, Dora connection)
- Token expiry banner appears when tokenExpired is true
- Recording button disabled when auth status is not "active"
- Login screen displays station identity (name + truncated fingerprint)
- Full auth flow: wizard -> pending -> login -> dashboard works end-to-end
</verification>

<success_criteria>
- Operator badge shows name + switch/logout in header
- Token expiry banner provides re-login option without disrupting local operations
- Recording controls disabled for non-active auth states (UI + Rust backend double gate)
- Login screen renders station identity for multi-station lab identification
- Human verification confirms complete auth flow works
</success_criteria>

<output>
After completion, create `.planning/phases/02b-station-identity-auth/02b-06-SUMMARY.md`
</output>
