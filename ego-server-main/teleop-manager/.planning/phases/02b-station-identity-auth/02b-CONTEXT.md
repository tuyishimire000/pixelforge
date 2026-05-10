# Phase 2b: Station Identity & Auth - Context

**Gathered:** 2026-02-07
**Status:** Ready for planning

<domain>
## Phase Boundary

The station gets a cryptographic identity (Ed25519 keypair + hardware fingerprint), can register with and authenticate against the central API, and operators can log in with email/password to access their assigned work. This phase transitions the app from local-only (Phase 2a) to API-connected with identity. Task queues, recording workflows, and uploads are Phase 3.

</domain>

<decisions>
## Implementation Decisions

### First-launch experience
- API connectivity required on first launch — station cannot proceed without registering
- Multi-step setup wizard showing keypair generation, fingerprint display, and API registration status — transparent about what's happening
- TOFU registration requires admin approval — station registers as "pending" until an admin approves it in the API
- While pending approval: local teleop (camera viewing, robot control) is allowed, but recording is blocked
- Recording gate enforced at the station level — pending stations cannot start recordings

### Operator login flow
- Email + password authentication — standard login form
- Session persisted via refresh token stored locally — operator stays logged in across app restarts until explicit logout or token expiry
- On token expiry mid-session: graceful degradation — continue local operations (teleop, recording) but show "re-login needed" banner, queue API calls until re-authenticated
- "Switch operator" quick-switch button — shows login form without clearing station state, enabling faster shift changes
- No auto-logout on inactivity — operator stays logged in until explicit logout or switch

### Auth state transitions
- Four states: unregistered → pending approval → registered (no operator) → operator logged in
- "Registered but no operator" state shows login screen only — no teleop, no recording, station is a terminal waiting for operator identification
- Login page displays station identity (station name + truncated fingerprint) so operators know which station they're at in multi-station labs
- Operator name displayed in the top header bar when logged in — always visible, clear who's operating

### Headless/fallback behavior
- When OS keychain unavailable (headless Ubuntu, no GNOME keyring): AES-encrypted file on disk with derived key from hardware fingerprint — no user passphrase needed
- API unreachable during first-launch registration: error screen with manual "Retry" button — operator decides when to try again (no auto-retry)
- Keypair loss/corruption: handled at Claude's discretion (re-register as new station vs recovery mechanism)

### Claude's Discretion
- API URL configuration method (wizard input vs config file/env var)
- Keypair loss recovery strategy (re-register as new vs admin recovery token)
- Exact setup wizard step breakdown and animations
- Refresh token storage mechanism details
- Hardware fingerprint composition (which hardware attributes to include)

</decisions>

<specifics>
## Specific Ideas

- Setup wizard should be transparent — show the operator what's happening at each step (generating keys, computing fingerprint, contacting server)
- Quick-switch operator flow preserves station state (Dora connection, camera feeds) — only the operator identity changes
- "Pending approval" state should feel like a clear waiting state, not a broken/error state
- Recording gate on pending stations is a hard block, not just a warning

</specifics>

<deferred>
## Deferred Ideas

- None — discussion stayed within phase scope

</deferred>

---

*Phase: 02b-station-identity-auth*
*Context gathered: 2026-02-07*
