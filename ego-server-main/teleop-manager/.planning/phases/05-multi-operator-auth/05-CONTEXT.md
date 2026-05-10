# Phase 5: Multi-Operator Auth - Context

**Gathered:** 2026-02-09
**Status:** Ready for planning

<domain>
## Phase Boundary

Support multiple operators on a single station with cached credentials, fast switching, and session handoff. Stations already have single-operator auth (Phase 2b) — this phase extends it to multiple concurrent cached operators with token-based auto-login and clean session transitions. User management, role changes, and admin controls are out of scope.

</domain>

<decisions>
## Implementation Decisions

### Operator picker UX
- Claude's discretion on layout style (avatar list, card grid, etc.) — match existing Verlet design system
- Claude's discretion on cache limit (reasonable number of recent operators)
- Each cached entry has a remove action (swipe or X button) to clear that operator's stored token and remove from list
- Selecting a cached operator attempts silent refresh token validation — if valid, go straight to dashboard (no password needed)
- Password entry only required when refresh token has expired or is missing

### Switching behavior
- Recording blocks switch: if an operator is mid-recording, they must stop or discard before switching — no auto-save
- No confirmation dialog when switching (no active recording) — instant switch
- Claude's discretion on where the "switch operator" action lives in the UI
- After switching, stay on the same collection/view if the new operator is also assigned to it; otherwise go to their task queue

### Session persistence
- Claude's discretion on refresh token lifetime (pick reasonable duration)
- Claude's discretion on data isolation model and token storage approach
- Upload queue is station-level: Operator A's pending uploads continue uploading in the background while Operator B is active
- Offline queue entries are stamped with the operator who created them — they drain with that operator's identity, not the currently active operator

### Edge cases & security
- Any authenticated operator can log in on any approved station (no station-level operator restrictions)
- Claude's discretion on remote deactivation behavior (force logout vs graceful)
- Claude's discretion on offline operator switching (trust cached tokens vs require connectivity)
- Offline API calls preserve the original operator's identity — episode metadata, heartbeats, sync calls are attributed to whoever created them

### Claude's Discretion
- Operator picker layout and visual design
- Cache size limit
- Token storage architecture (single encrypted store vs per-operator entries)
- Data isolation model (per-operator vs station-level episode visibility)
- Refresh token lifetime
- "Switch operator" UI placement
- Remote deactivation handling
- Offline switching policy

</decisions>

<specifics>
## Specific Ideas

- User specifically changed their mind from "always require password" to "skip password if refresh token is valid" — fast switching is a priority
- "Instant switch" was explicitly chosen over confirmation dialogs — minimize friction
- Upload queue is explicitly station-level, not per-operator — uploads must never stall due to operator switches

</specifics>

<deferred>
## Deferred Ideas

None — discussion stayed within phase scope

</deferred>

---

*Phase: 05-multi-operator-auth*
*Context gathered: 2026-02-09*
