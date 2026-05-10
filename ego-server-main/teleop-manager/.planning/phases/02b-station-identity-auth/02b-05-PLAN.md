---
phase: 02b-station-identity-auth
plan: 05
type: execute
wave: 4
depends_on: ["02b-04"]
files_modified:
  - station/src/stores/authStore.ts
  - station/src/stores/doraStore.ts
  - station/src/components/auth-gate.tsx
  - station/src/components/setup-wizard.tsx
  - station/src/App.tsx
  - station/src/main.tsx
autonomous: true

must_haves:
  truths:
    - "On first launch, user sees setup wizard (not the main dashboard)"
    - "Setup wizard has steps for API URL, identity generation, and awaiting approval"
    - "After registration, pending screen allows manual Check Status button"
    - "Auth state drives which screen renders (wizard, pending, login, or dashboard)"
    - "Auth state hydrates on app mount before any UI renders"
  artifacts:
    - path: "station/src/stores/authStore.ts"
      provides: "Auth state management with Tauri command integration"
      min_lines: 50
    - path: "station/src/components/auth-gate.tsx"
      provides: "Root component that switches UI based on auth state"
      min_lines: 20
    - path: "station/src/components/setup-wizard.tsx"
      provides: "Multi-step setup wizard for first launch"
      min_lines: 80
    - path: "station/src/App.tsx"
      provides: "Updated to wrap content in AuthGate"
  key_links:
    - from: "station/src/stores/authStore.ts"
      to: "station/src/stores/doraStore.ts (tauri commands)"
      via: "Invokes Tauri auth commands"
      pattern: "invoke|initializeAuth|generateIdentity|checkApproval"
    - from: "station/src/components/auth-gate.tsx"
      to: "station/src/stores/authStore.ts"
      via: "Reads auth.status to decide which screen to show"
      pattern: "useAuthStore|auth\\.status"
    - from: "station/src/components/setup-wizard.tsx"
      to: "station/src/stores/authStore.ts"
      via: "Calls generateIdentity action"
      pattern: "generateIdentity|useAuthStore"
---

<objective>
Create the React auth store, auth gate component, and setup wizard that drives the first-launch experience. The auth gate wraps the entire app and conditionally renders the setup wizard, pending screen, login screen, or operator dashboard based on auth state.

Purpose: This is the frontend half of the auth system. It makes the four-state auth machine visible and interactive. Without it, the Rust backend has commands but no way for the operator to use them.
Output: authStore.ts, auth-gate.tsx, setup-wizard.tsx, updated App.tsx.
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
@.planning/phases/02b-station-identity-auth/02b-RESEARCH.md
@.planning/phases/02b-station-identity-auth/02b-04-SUMMARY.md
@station/src/stores/doraStore.ts
@station/src/App.tsx
@station/src/main.tsx
</context>

<tasks>

<task type="auto">
  <name>Task 1: Create authStore with Tauri command integration</name>
  <files>
    station/src/stores/authStore.ts
    station/src/stores/doraStore.ts
  </files>
  <action>
1. Create `station/src/stores/authStore.ts`:
   Follow the existing doraStore pattern (separate Zustand store, typed commands wrapper).

   ```typescript
   import { create } from "zustand";
   import { invoke } from "@tauri-apps/api/core";

   // Auth state discriminated union matching Rust AuthStateSnapshot
   export type AuthState =
     | { status: "unregistered" }
     | { status: "pending"; station_id: string; station_name: string; fingerprint: string }
     | { status: "registered"; station_id: string; station_name: string; fingerprint: string }
     | { status: "active"; station_id: string; station_name: string; fingerprint: string;
         operator_id: string; operator_name: string; operator_email: string };

   interface AuthStore {
     auth: AuthState;
     isLoading: boolean;
     error: string | null;
     tokenExpired: boolean;
     initialized: boolean;

     // Actions
     initialize: () => Promise<void>;
     generateIdentity: (apiUrl: string, stationName: string) => Promise<void>;
     checkApproval: () => Promise<void>;
     login: (email: string, password: string) => Promise<void>;
     logout: () => Promise<void>;
     switchOperator: () => void;
     setTokenExpired: (expired: boolean) => void;
     clearError: () => void;
   }
   ```

   Implementation:
   - `initialize`: Call `invoke("initialize_auth")`, set auth from result, set initialized=true. Catch errors and set error state. This is called once on app mount.
   - `generateIdentity(apiUrl, stationName)`: Set isLoading=true. Call `invoke("generate_identity", { apiUrl, stationName })`. Set auth from result. Clear loading. Catch errors, set error.
   - `checkApproval`: Call `invoke("check_approval_status")`. Set auth from result. If status changed from "pending" to "registered", the UI will auto-switch.
   - `login(email, password)`: Set isLoading=true. Call `invoke("operator_login", { email, password })`. Set auth from result. Clear loading/error. Catch errors.
   - `logout`: Call `invoke("operator_logout")`. Set auth from result.
   - `switchOperator`: Just call logout -- per user decision, this shows login form without clearing station state. The station state (Dora connection, cameras) lives in doraStore which is unaffected. Set auth to result of logout.
   - `setTokenExpired(expired)`: Set tokenExpired flag. Per user decision: continue local operations, show banner.
   - `clearError`: Set error=null.

   Use `invoke` from `@tauri-apps/api/core` directly for auth commands since the existing `commands` wrapper in stores/doraStore.ts only wraps IPC commands. Add the auth commands to a new section or create auth command wrappers.

   Default state: `auth: { status: "unregistered" }`, `isLoading: false`, `error: null`, `tokenExpired: false`, `initialized: false`.

2. Update `station/src/stores/doraStore.ts` -- no changes needed since auth is a separate store per 02a-02 decision (separate stores per update frequency). But verify the existing `commands` wrapper pattern. If there's a shared `lib/tauri.ts` commands file, add auth commands there too. Check if `station/src/lib/tauri.ts` or similar exists -- if so, add auth command wrappers to it as well.

   NOTE: The stores/ directory shows doraStore.ts and cameraStore.ts. There was a reference to "stores/tauri.ts" and "stores/utils.ts" in the listing. Check if these export command wrappers. If they do, add auth commands there.
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station && npx tsc --noEmit` -- no type errors.
  </verify>
  <done>authStore manages the four-state auth machine, maps to Tauri auth commands, and provides typed actions for all auth flows.</done>
</task>

<task type="auto">
  <name>Task 2: Create auth gate component and setup wizard, update App.tsx</name>
  <files>
    station/src/components/auth-gate.tsx
    station/src/components/setup-wizard.tsx
    station/src/App.tsx
    station/src/main.tsx
  </files>
  <action>
1. Create `station/src/components/auth-gate.tsx`:
   The root-level component that conditionally renders based on auth state.
   Per user decisions:
   - "unregistered" -> SetupWizard
   - "pending" -> PendingApprovalScreen (inline in auth-gate, simple card)
   - "registered" -> LoginScreen (will be created in plan 06)
   - "active" -> children (the existing App content)

   ```tsx
   import { useAuthStore } from "@/stores/authStore";
   import { SetupWizard } from "@/components/setup-wizard";
   import { Loader2 } from "lucide-react"; // or spinner

   export function AuthGate({ children }: { children: React.ReactNode }) {
     const auth = useAuthStore(s => s.auth);
     const initialized = useAuthStore(s => s.initialized);
     const isLoading = useAuthStore(s => s.isLoading);
     const initialize = useAuthStore(s => s.initialize);

     // Initialize auth on mount
     React.useEffect(() => {
       if (!initialized) initialize();
     }, [initialized, initialize]);

     // Show loading while initializing
     if (!initialized || isLoading) {
       return <LoadingScreen />;
     }

     switch (auth.status) {
       case "unregistered":
         return <SetupWizard />;
       case "pending":
         return <PendingApprovalScreen auth={auth} />;
       case "registered":
         return <LoginScreen auth={auth} />;
       case "active":
         return <>{children}</>;
     }
   }
   ```

   **PendingApprovalScreen** (inline in auth-gate.tsx or as separate component):
   Per user decision: feel like a clear waiting state, not broken/error.
   Per user decision: local teleop allowed while pending, recording blocked.
   - Display station name + truncated fingerprint
   - "Awaiting admin approval" message with explanation
   - Manual "Check Status" button (calls checkApproval)
   - "You can use local teleop features while waiting"
   - Use existing Card, Button from shadcn/ui
   - Note: For now this shows the pending screen. Phase 2b scope does NOT include rendering the full teleop dashboard behind pending -- the pending screen is a standalone view. Local teleop "allowed" means the Rust backend won't block it; the UI gate is the auth-gate. We render the full App as children ONLY for "active" status for now. (The pending-can-teleop behavior can be refined in gap closure if needed.)

   **LoginScreen** (placeholder for now -- plan 06 will flesh it out):
   Per user decision: login screen only, no teleop, no recording.
   Per user decision: displays station identity (station name + truncated fingerprint).
   - Render a card with station identity info + login form
   - For now, create a basic login form inline. Plan 06 will refine it.
   - Email + password fields, submit button
   - Error display from authStore.error
   - Call authStore.login(email, password)

2. Create `station/src/components/setup-wizard.tsx`:
   Per user decision: multi-step wizard, transparent about what's happening at each step.
   Per RESEARCH.md discretion: 4 steps with progress indicator.

   **Step 1: API Connection**
   - Text input for API URL
   - Pre-filled from env var if `TELEOP_API_URL` was set (the Rust command handles this, but we can also check)
   - Default placeholder: `http://localhost:8000`
   - "Test Connection" button that does a simple fetch/invoke to verify URL is reachable
   - Per user decision: API unreachable shows error with manual Retry button (no auto-retry)

   **Step 2: Station Identity**
   - Input for station name (default: system hostname if available, or empty)
   - "Generate Identity" button calls `generateIdentity(apiUrl, stationName)`
   - Shows progress: "Generating keypair...", "Computing fingerprint...", "Registering..."
   - On success: display the generated fingerprint (truncated to first 16 chars + "...")
   - On error: show error message + Retry button

   **Step 3: Registration Complete**
   - Auto-advances here after successful registration
   - Shows "Station registered! Awaiting admin approval."
   - Transitions to PendingApprovalScreen (which is the auth-gate's pending view)

   Use a simple state machine for wizard steps: `step: 1 | 2 | 3`.
   Use existing shadcn Card, Button, Input components.
   Per specifics: transparent about each step, operator sees what's happening.

   Styling: centered card layout, consistent with Verlet design (frosted glass, existing theme tokens).

3. Update `station/src/App.tsx`:
   Wrap the existing App content inside AuthGate:
   ```tsx
   import { AuthGate } from "@/components/auth-gate";

   function App() {
     return (
       <AuthGate>
         {/* Existing app content (header, camera grid, sidebar, e-stop) */}
         <div className="flex flex-col h-screen">
           <header>...</header>
           <LeaseBanner />
           <div>...</div>
           <EStopButton />
         </div>
       </AuthGate>
     );
   }
   ```
   Move the `useDoraConnection()` and `useKeyboardShortcuts()` hooks INSIDE a wrapper component that only renders when auth is "active", so they don't run during setup/login. Create an `OperatorDashboard` component that holds the existing App content + hooks.

4. Verify `station/src/main.tsx` renders App correctly (should already be fine, but check ThemeProvider wrapping).
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station && npx tsc --noEmit` -- no type errors.
    Run `npm run build` -- production build succeeds.
  </verify>
  <done>Auth gate conditionally renders setup wizard, pending screen, login screen, or operator dashboard. Setup wizard walks through API connection, identity generation, and registration. Auth state hydrates on mount before any content renders.</done>
</task>

</tasks>

<verification>
- `npx tsc --noEmit` passes (no type errors)
- `npm run build` succeeds (production build)
- AuthGate renders SetupWizard when auth.status is "unregistered"
- AuthGate renders PendingApprovalScreen with Check Status button when "pending"
- AuthGate renders LoginScreen when "registered"
- AuthGate renders existing dashboard content when "active"
- Setup wizard has API URL input, station name input, identity generation
- authStore initializes by calling initialize_auth Tauri command
</verification>

<success_criteria>
- First launch shows setup wizard (unregistered state hydrated from backend)
- Wizard generates identity and registers with API
- Pending screen shows station info and manual check button
- Login screen shows station identity + email/password form
- Active state renders the full operator dashboard
- Hooks (useDoraConnection, useKeyboardShortcuts) only run in active state
</success_criteria>

<output>
After completion, create `.planning/phases/02b-station-identity-auth/02b-05-SUMMARY.md`
</output>
