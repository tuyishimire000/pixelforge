---
phase: 06-manager-dashboard
plan: 03
subsystem: auth, ui
tags: [react, typescript, jwt, react-router-dom, tanstack-query, auth, login, api-client]

# Dependency graph
requires:
  - phase: 06-manager-dashboard
    provides: Bun SPA with Verlet design system, shadcn components, ThemeProvider (plan 02)
  - phase: 06-manager-dashboard
    provides: Auth API endpoints (login, refresh, me, register) from plan 13
provides:
  - Typed API client with JWT Bearer auth and automatic 401 refresh+retry
  - TypeScript interfaces for all API entities matching backend models
  - AuthProvider with login/logout/session restore
  - Login page with Verlet glass card styling
  - AuthGuard redirecting unauthenticated users to /login
  - BrowserRouter with react-router-dom routing
  - TanStack Query provider configured for data fetching
affects: [06-04, 06-05, 06-06, 06-07, 06-08, 06-09, 06-10, 06-11, 06-12]

# Tech tracking
tech-stack:
  added: ["react-router-dom"]
  patterns: ["ApiClient singleton with token auto-refresh", "AuthProvider + AuthGuard pattern", "react-router-dom BrowserRouter with layout routes"]

key-files:
  created:
    - webapp/src/lib/types.ts
    - webapp/src/lib/api-client.ts
    - webapp/src/providers/query-provider.tsx
    - webapp/src/providers/auth-provider.tsx
    - webapp/src/components/auth-guard.tsx
    - webapp/src/pages/login.tsx
  modified:
    - webapp/src/App.tsx
    - webapp/src/components/layout/sidebar.tsx
    - webapp/src/components/layout/top-bar.tsx
    - webapp/src/components/ui/button.tsx
    - webapp/package.json

key-decisions:
  - "react-router-dom over @tanstack/react-router for simpler SPA routing without file-based convention"
  - "ApiClient singleton pattern with localStorage token persistence and concurrent refresh deduplication"
  - "AuthProvider wraps all routes; AuthGuard wraps only dashboard routes (login is exempt)"
  - "Sidebar and TopBar use react-router-dom Link/useLocation for client-side navigation"
  - "TopBar displays real user data from auth context instead of hardcoded values"
  - "Button highlight variant added for Verlet accent CTA buttons"

patterns-established:
  - "Auth: import { useAuth } from @/providers/auth-provider for user/login/logout"
  - "API: import { apiClient } from @/lib/api-client for all typed API calls"
  - "Types: import types from @/lib/types for entity interfaces"
  - "Routing: add new pages as <Route> children of AppShell in App.tsx"
  - "Navigation: use react-router-dom <Link to=...> not <a href=...>"

# Metrics
duration: 4min
completed: 2026-02-09
---

# Phase 6 Plan 03: Auth Layer & Data Fetching Summary

**JWT auth with auto-refresh API client, AuthProvider with session restore, login page, react-router-dom routing, and TypeScript types for all API entities**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-09T02:03:27Z
- **Completed:** 2026-02-09T02:07:00Z
- **Tasks:** 2
- **Files modified:** 12

## Accomplishments
- TypeScript interfaces for all 10 API entities plus state machine transition maps
- ApiClient class with JWT Bearer auth, automatic 401 token refresh with retry, localStorage persistence
- AuthProvider with login/logout and automatic session restore on page refresh
- Login page with Verlet glass card styling and highlight button
- AuthGuard redirecting unauthenticated users to /login with skeleton loading state
- react-router-dom routing with login outside app shell, dashboard routes inside

## Task Commits

Each task was committed atomically:

1. **Task 1: TypeScript types, API client, and TanStack Query provider** - `3594a55` (feat)
2. **Task 2: Auth provider, login page, routing, and auth guard** - `7df93ca` (feat)

## Files Created/Modified
- `webapp/src/lib/types.ts` - TypeScript interfaces for User, Station, Task, Collection, Episode, Upload, QcResult, DashboardOverview, ActivityEvent, TokenResponse + state machine transitions
- `webapp/src/lib/api-client.ts` - ApiClient class with JWT auth, auto-refresh, typed get/post/patch/put/del methods
- `webapp/src/providers/query-provider.tsx` - TanStack QueryClient with 30s staleTime defaults
- `webapp/src/providers/auth-provider.tsx` - AuthProvider context with login/logout/session restore
- `webapp/src/components/auth-guard.tsx` - AuthGuard redirecting to /login when unauthenticated
- `webapp/src/pages/login.tsx` - Login page with Verlet glass card, error display, loading state
- `webapp/src/App.tsx` - BrowserRouter, provider hierarchy, route definitions
- `webapp/src/components/layout/sidebar.tsx` - Updated to use react-router-dom Link/useLocation
- `webapp/src/components/layout/top-bar.tsx` - Updated to use auth context for user data and react-router-dom for location
- `webapp/src/components/ui/button.tsx` - Added highlight variant
- `webapp/package.json` - Added react-router-dom dependency

## Decisions Made
- **react-router-dom over @tanstack/react-router:** @tanstack/react-router was already installed from plan 02, but react-router-dom is simpler for an SPA without file-based routing conventions. Both can coexist; dashboard pages use react-router-dom.
- **ApiClient singleton with concurrent refresh dedup:** Multiple simultaneous 401 responses share a single refresh promise to avoid race conditions with token rotation.
- **AuthGuard as wrapper component, not route middleware:** Keeps login page exempt from auth checks while all dashboard routes go through the guard.
- **Sidebar/TopBar updated for react-router-dom:** Changed from `<a href>` to `<Link to>` and from `window.location` to `useLocation()` for proper SPA navigation without full page reloads.
- **TopBar uses real auth user data:** Avatar initials and dropdown show actual user.display_name and user.email from AuthProvider instead of hardcoded "Manager" / "manager@teleop.local".

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Missing Critical] Added highlight variant to Button component**
- **Found during:** Task 2 (Login page creation)
- **Issue:** Plan specifies login button with `variant="highlight"` but button component only had default, destructive, outline, secondary, ghost, link variants
- **Fix:** Added `highlight` variant with bg-highlight styling to button.tsx
- **Files modified:** webapp/src/components/ui/button.tsx
- **Verification:** Build passes, login page renders highlight button
- **Committed in:** 7df93ca

**2. [Rule 1 - Bug] Updated sidebar and top-bar to use react-router-dom**
- **Found during:** Task 2 (Routing integration)
- **Issue:** Existing layout components used `<a href>` and `window.location` which cause full page reloads in an SPA with client-side routing
- **Fix:** Replaced with `<Link to>`, `useLocation()`, and integrated auth context into TopBar
- **Files modified:** webapp/src/components/layout/sidebar.tsx, webapp/src/components/layout/top-bar.tsx
- **Verification:** Build passes, navigation uses client-side routing
- **Committed in:** 7df93ca

---

**Total deviations:** 2 auto-fixed (1 missing critical, 1 bug)
**Impact on plan:** Both fixes essential for correct SPA behavior. No scope creep.

## Issues Encountered
- App.tsx was modified by a parallel plan execution (06-04 layout system) between reading and writing. Re-read the file and integrated with the new DashboardLayout/AppShell/TopBar structure instead of using the simpler standalone Sidebar from plan 02.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- All pages can now use `useAuth()` for user data and `apiClient.get/post/patch/del` for API calls
- TanStack Query ready for `useQuery`/`useMutation` hooks in feature pages
- TypeScript types available for all API entities
- New pages added as `<Route>` children of AppShell in App.tsx
- react-router-dom `<Link>` and `useLocation` established for all navigation

## Self-Check: PASSED

---
*Phase: 06-manager-dashboard*
*Completed: 2026-02-09*
