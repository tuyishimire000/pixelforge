---
phase: quick
plan: 001
type: execute
wave: 1
depends_on: []
files_modified:
  - api/routers/stations.py
  - station/src-tauri/src/api_client/client.rs
  - station/src-tauri/src/commands.rs
autonomous: true

must_haves:
  truths:
    - "Station can check its approval status without any operator logged in"
    - "Check Status button works from PendingApproval state with no Bearer token"
    - "App startup (initialize_auth) checks approval without needing stored tokens"
  artifacts:
    - path: "api/routers/stations.py"
      provides: "GET /{station_id}/approval-status endpoint with station signature auth"
      contains: "async def get_approval_status"
    - path: "station/src-tauri/src/api_client/client.rs"
      provides: "get_approval_status method using station signature only (no Bearer)"
      contains: "pub async fn get_approval_status"
    - path: "station/src-tauri/src/commands.rs"
      provides: "check_approval_status and initialize_auth use get_approval_status instead of get_station"
      contains: "get_approval_status"
  key_links:
    - from: "station/src-tauri/src/commands.rs"
      to: "station/src-tauri/src/api_client/client.rs"
      via: "api_client.get_approval_status(&station_id)"
      pattern: "get_approval_status"
    - from: "station/src-tauri/src/api_client/client.rs"
      to: "api/routers/stations.py"
      via: "GET /api/v1/stations/{station_id}/approval-status (station signature, no Bearer)"
      pattern: "approval-status"
---

<objective>
Fix the chicken-and-egg auth bug: station cannot check its approval status when no operator is logged in because `GET /api/v1/stations/{station_id}` requires a Bearer token. Add a station-signature-only `GET /api/v1/stations/{station_id}/approval-status` endpoint and wire the Rust client to use it.

Purpose: Unblock the pending-approval "Check Status" flow that currently fails with "Unauthorized (no tokens available)" when no operator has logged in yet.
Output: Working approval-status check using only the station's Ed25519 signature (already present on every request via middleware).
</objective>

<execution_context>
@/home/mateoclean/.claude/get-shit-done/workflows/execute-plan.md
@/home/mateoclean/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@api/routers/stations.py
@api/middleware/station_auth.py
@api/schemas/station.py
@station/src-tauri/src/api_client/client.rs
@station/src-tauri/src/api_client/middleware.rs
@station/src-tauri/src/api_client/models.rs
@station/src-tauri/src/commands.rs
</context>

<tasks>

<task type="auto">
  <name>Task 1: Add GET /approval-status backend endpoint</name>
  <files>api/routers/stations.py</files>
  <action>
Add a new endpoint `GET /{station_id}/approval-status` to `api/routers/stations.py`. Place it in the station-signature section (after the heartbeat endpoint, before or after events). It uses `verify_station_signature` for auth (no Bearer token, no `get_current_user`).

Follow the exact pattern of the existing station-signature endpoints (heartbeat, events, rotate-key). The key difference: this is a GET, not a POST. The signature verification still works because the middleware signs empty body for GETs, and `verify_station_signature` calls `await request.body()` which returns `b""` for GET requests.

Implementation:

```python
# --- Approval status (station signature required) ---

@router.get("/{station_id}/approval-status")
async def get_approval_status(
    station_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Return the station's approval status. Authenticated by station signature only (no Bearer token needed)."""
    station = await verify_station_signature(station_id, request, db)
    return {"approval_status": station.approval_status}
```

Return a minimal JSON response `{"approval_status": "pending"|"approved"|"rejected"}` -- NOT the full StationResponse. This endpoint is intentionally narrow: a station should only be able to read its own approval status, not its full record (which includes other stations' public keys, etc.).

Do NOT use `response_model=StationResponse`. The response is a simple dict with one field.
  </action>
  <verify>
Run `cd /home/mateoclean/Documents/GitHub/teleop-manager && python -c "from api.routers.stations import router; routes = [r.path for r in router.routes]; assert '/{station_id}/approval-status' in routes, f'Route not found in {routes}'"` to confirm the route is registered.

Also verify the endpoint function signature takes `request: Request` (needed for signature verification) and does NOT have any `_user: User = Depends(get_current_user)` parameter.
  </verify>
  <done>GET /{station_id}/approval-status endpoint exists in stations router, uses verify_station_signature for auth, returns {"approval_status": "..."}, does not require Bearer token.</done>
</task>

<task type="auto">
  <name>Task 2: Add Rust client method and update Tauri commands</name>
  <files>
    station/src-tauri/src/api_client/client.rs
    station/src-tauri/src/commands.rs
  </files>
  <action>
**In `station/src-tauri/src/api_client/client.rs`:**

Add a new public method `get_approval_status` that uses station-signature-only auth (same pattern as `send_heartbeat` -- uses `self.client.get()` directly, NOT `self.authed_get()`).

Place it near `get_station` (around line 170) or in the station-signature section. Add a small response struct for the minimal JSON.

```rust
/// Response from GET /api/v1/stations/{station_id}/approval-status
#[derive(Debug, Clone, Deserialize)]
struct ApprovalStatusResponse {
    approval_status: String,
}
```

Note: This struct can be private (not `pub`) since it's only used internally by the client method. Or define it in models.rs -- either is fine since no external code needs it. Prefer keeping it local (private in client.rs) for simplicity.

```rust
/// Check a station's approval status (station signature auth only, no Bearer).
///
/// GET /api/v1/stations/{station_id}/approval-status
pub async fn get_approval_status(
    &self,
    station_id: &str,
) -> Result<String, ApiClientError> {
    let url = format!(
        "{}/api/v1/stations/{}/approval-status",
        self.base_url, station_id,
    );
    let resp = self.client.get(&url).send().await?;
    let parsed: ApprovalStatusResponse = self.parse_response(resp).await?;
    Ok(parsed.approval_status)
}
```

Key: uses `self.client.get(&url).send()` (NOT `self.authed_get`) -- this means only the station signature middleware fires, no Bearer token is injected. This is the same pattern as `send_heartbeat`.

The return type is `Result<String, ApiClientError>` (just the status string), not `Result<StationResponse, ...>`.

**In `station/src-tauri/src/commands.rs`:**

Update two functions to use `get_approval_status` instead of `get_station`:

1. **`check_approval_status` (line 292-298):** Replace:
   ```rust
   let station = api_client
       .get_station(&station_id)
       .await
       .map_err(|e| CommandError {
           code: "API_ERROR".to_string(),
           message: format!("Failed to check approval status: {e}"),
       })?;
   ```
   With:
   ```rust
   let approval_status = api_client
       .get_approval_status(&station_id)
       .await
       .map_err(|e| CommandError {
           code: "API_ERROR".to_string(),
           message: format!("Failed to check approval status: {e}"),
       })?;
   ```
   And update line 300 from `if station.approval_status == "approved"` to `if approval_status == "approved"`.

2. **`initialize_auth` (line 107-119):** Replace:
   ```rust
   let approval_status = match api_client.get_station(&config.station_id).await {
       Ok(station) => station.approval_status,
   ```
   With:
   ```rust
   let approval_status = match api_client.get_approval_status(&config.station_id).await {
       Ok(status) => status,
   ```
   The error/fallback branch remains exactly the same (lines 109-118 stay unchanged).
  </action>
  <verify>
Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station && cargo check 2>&1` -- should compile with zero errors.

Grep to confirm no remaining calls to `get_station` in commands.rs (the `get_station` method itself stays in client.rs for other potential callers, but commands.rs should no longer use it for approval checks):
`grep -n "get_station" station/src-tauri/src/commands.rs` should return zero lines.
`grep -n "get_approval_status" station/src-tauri/src/commands.rs` should return 2 lines (one in check_approval_status, one in initialize_auth).
  </verify>
  <done>
Rust ApiClient has `get_approval_status` method using station-signature-only auth (no Bearer). Both `check_approval_status` and `initialize_auth` commands use `get_approval_status` instead of `get_station`. Code compiles cleanly.
  </done>
</task>

</tasks>

<verification>
1. Backend route exists: `python -c "from api.routers.stations import router; ..."` confirms route registration
2. Rust compiles: `cargo check` passes in station directory
3. No Bearer dependency: `grep -n "authed_get" station/src-tauri/src/api_client/client.rs` does NOT appear in `get_approval_status` method
4. Commands updated: `grep -n "get_station" station/src-tauri/src/commands.rs` returns zero results
</verification>

<success_criteria>
- GET /api/v1/stations/{station_id}/approval-status endpoint exists with station-signature auth
- Endpoint returns `{"approval_status": "pending"|"approved"|"rejected"}`
- Rust client `get_approval_status` uses `self.client.get()` (station signature only, no Bearer)
- `check_approval_status` Tauri command uses new endpoint
- `initialize_auth` Tauri command uses new endpoint
- `cargo check` passes
- The "Check Status" button will no longer fail with "Unauthorized (no tokens available)"
</success_criteria>

<output>
After completion, create `.planning/quick/001-station-signed-approval-status-endpoint/001-SUMMARY.md`
</output>
