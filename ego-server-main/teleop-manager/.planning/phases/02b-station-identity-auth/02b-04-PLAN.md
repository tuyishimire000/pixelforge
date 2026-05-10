---
phase: 02b-station-identity-auth
plan: 04
type: execute
wave: 3
depends_on: ["02b-01", "02b-03"]
files_modified:
  - station/src-tauri/src/auth/operator.rs
  - station/src-tauri/src/auth/session.rs
  - station/src-tauri/src/auth/mod.rs
  - station/src-tauri/src/commands.rs
  - station/src-tauri/src/state.rs
  - station/src-tauri/src/lib.rs
autonomous: true

must_haves:
  truths:
    - "generate_identity Tauri command creates keypair, computes fingerprint, registers with API, stores key"
    - "check_approval_status Tauri command queries API for current approval status"
    - "operator_login Tauri command authenticates with email/password and updates auth state"
    - "operator_logout Tauri command clears tokens and reverts to Registered state"
    - "start_recording is gated on OperatorLoggedIn auth state"
    - "Auth state hydrates from persisted config on app startup"
  artifacts:
    - path: "station/src-tauri/src/auth/operator.rs"
      provides: "Operator login/logout logic"
      min_lines: 40
    - path: "station/src-tauri/src/auth/session.rs"
      provides: "Session persistence (refresh token file)"
      min_lines: 20
    - path: "station/src-tauri/src/commands.rs"
      provides: "Auth Tauri commands (generate_identity, operator_login, operator_logout, check_approval, get_auth_state)"
      contains: "generate_identity"
  key_links:
    - from: "station/src-tauri/src/commands.rs"
      to: "station/src-tauri/src/api_client/client.rs"
      via: "Commands call ApiClient methods"
      pattern: "api_client|ApiClient|register|login"
    - from: "station/src-tauri/src/commands.rs"
      to: "station/src-tauri/src/identity/mod.rs"
      via: "generate_identity creates keypair and stores it"
      pattern: "StationKeypair|store_signing_key|compute_hardware_fingerprint"
    - from: "station/src-tauri/src/commands.rs"
      to: "station/src-tauri/src/auth/state.rs"
      via: "Commands update StationAuthState"
      pattern: "StationAuthState|auth_state"
    - from: "station/src-tauri/src/commands.rs (start_recording)"
      to: "station/src-tauri/src/auth/state.rs"
      via: "Recording gate checks can_record()"
      pattern: "can_record|auth.*state|OperatorLoggedIn"
---

<objective>
Wire the identity, API client, and auth state modules into Tauri commands that the React frontend can invoke. Add session persistence (refresh token file) and gate recording on auth state.

Purpose: This plan connects all Rust backend pieces into the command interface. After this, the frontend has everything it needs to drive the setup wizard, login flow, and auth-gated features.
Output: New Tauri commands (generate_identity, check_approval_status, operator_login, operator_logout, get_auth_state, initialize_auth), session file persistence, recording gate update.
</objective>

<execution_context>
@/home/mateoclean/.claude/get-shit-done/workflows/execute-plan.md
@/home/mateoclean/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@.planning/PROJECT.md
@.planning/ROADMAP.md
@.planning/STATE.md
@.planning/phases/02b-station-identity-auth/02b-RESEARCH.md
@.planning/phases/02b-station-identity-auth/02b-02-SUMMARY.md
@.planning/phases/02b-station-identity-auth/02b-03-SUMMARY.md
@station/src-tauri/src/commands.rs
@station/src-tauri/src/state.rs
@station/src-tauri/src/lib.rs
@station/src-tauri/src/identity/mod.rs
@station/src-tauri/src/api_client/client.rs
@station/src-tauri/src/auth/state.rs
</context>

<tasks>

<task type="auto">
  <name>Task 1: Create session persistence and operator logic modules, update AppState</name>
  <files>
    station/src-tauri/src/auth/session.rs
    station/src-tauri/src/auth/operator.rs
    station/src-tauri/src/auth/mod.rs
    station/src-tauri/src/state.rs
  </files>
  <action>
1. Create `station/src-tauri/src/auth/session.rs` -- refresh token file persistence:
   Per RESEARCH.md discretion: store refresh token in JSON file at `app_data_dir/auth/session.json`, not in keychain. Access token kept in memory only.
   - `SessionFile` struct (Serialize + Deserialize):
     ```rust
     pub struct SessionFile {
         pub refresh_token: String,
         pub operator_id: String,
         pub operator_name: String,
         pub operator_email: String,
     }
     ```
   - `SessionFile::save(app_data_dir: &Path) -> Result<()>`:
     Write to `{app_data_dir}/auth/session.json` with serde_json.
     Create `auth/` directory if needed.
   - `SessionFile::load(app_data_dir: &Path) -> Result<Option<SessionFile>>`:
     Read from `{app_data_dir}/auth/session.json`. Return None if not found.
   - `SessionFile::delete(app_data_dir: &Path) -> Result<()>`:
     Remove session.json if it exists.

2. Create `station/src-tauri/src/auth/operator.rs` -- operator login/logout orchestration:
   These are pure functions that coordinate API calls and state updates. They do NOT access Tauri state directly -- they take references to what they need.
   - `login_operator(api_client: &ApiClient, email: &str, password: &str) -> Result<OperatorInfo, AuthError>`:
     a. Call `api_client.login(email, password)`
     b. Extract operator info from UserResponse
     c. Return `OperatorInfo { id, name, email }` struct
   - `logout_operator(api_client: &ApiClient) -> Result<()>`:
     a. Call `api_client.logout()` to clear tokens
   - `try_restore_session(api_client: &ApiClient, session: &SessionFile) -> Result<OperatorInfo, AuthError>`:
     a. Set tokens on api_client from session file
     b. Call refresh to get new access token
     c. GET /api/v1/auth/me to verify session is valid
     d. Return OperatorInfo if valid, error if invalid (clear stale session)
   - `OperatorInfo` struct: `id: String, name: String, email: String`

3. Update `station/src-tauri/src/auth/mod.rs`:
   ```rust
   pub mod state;
   pub mod session;
   pub mod operator;

   pub use state::{StationAuthState, AuthStateSnapshot};
   pub use session::SessionFile;
   pub use operator::{OperatorInfo, login_operator, logout_operator, try_restore_session};
   ```

4. Update `station/src-tauri/src/state.rs` -- add auth-related fields to AppState:
   ```rust
   pub struct AppState {
       // ... existing fields (status, camera_frames, ipc_tx) ...

       /// Auth state machine -- current station authentication state
       pub auth_state: Mutex<StationAuthState>,

       /// API client -- initialized during setup or startup
       pub api_client: Mutex<Option<ApiClient>>,

       /// App data directory path (set during Tauri setup)
       pub app_data_dir: std::path::PathBuf,
   }
   ```
   - Update `AppState::new()` to accept `app_data_dir: PathBuf`:
     ```rust
     pub fn new(app_data_dir: PathBuf) -> Self { ... }
     ```
   - Add helper methods:
     - `fn set_auth_state(&self, state: StationAuthState)` -- lock and update
     - `fn get_auth_snapshot(&self) -> AuthStateSnapshot` -- lock, snapshot, return
     - `fn get_api_client(&self) -> Result<ApiClient, CommandError>` -- clone from mutex, error if None
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station/src-tauri && cargo check` -- compiles without errors.
  </verify>
  <done>Session persistence saves/loads refresh token + operator info from JSON file. Operator module handles login/logout/restore orchestration. AppState extended with auth_state, api_client, and app_data_dir fields.</done>
</task>

<task type="auto">
  <name>Task 2: Create auth Tauri commands, update recording gate, wire into app</name>
  <files>
    station/src-tauri/src/commands.rs
    station/src-tauri/src/lib.rs
  </files>
  <action>
1. Add new auth commands to `station/src-tauri/src/commands.rs`:

   **`initialize_auth`** -- called on app startup to hydrate auth state:
   ```rust
   #[tauri::command]
   pub async fn initialize_auth(
       app_handle: tauri::AppHandle,
       app_state: State<'_, Arc<AppState>>,
   ) -> Result<AuthStateSnapshot, CommandError> {
       // 1. Check if identity config exists
       // 2. If no config: set Unregistered, return
       // 3. If config exists: load keypair from storage
       // 4. If keypair corrupt/missing: set Unregistered (per discretion: re-register as new)
       //    Log: "Station identity corrupted. A new identity will be generated."
       // 5. Create ApiClient with loaded keypair and stored api_url
       // 6. Store ApiClient in app_state.api_client
       // 7. Check approval_status via GET /api/v1/stations/{id}
       //    - If API unreachable: use last-known config values to determine state
       //    - If "pending": set PendingApproval
       //    - If "approved": try restore session (load SessionFile, try_restore_session)
       //      - If session valid: set OperatorLoggedIn
       //      - If session invalid/missing: set Registered
       //    - If "rejected": set Unregistered (force re-registration)
       // 8. Return auth snapshot
   }
   ```

   **`generate_identity`** -- called from setup wizard:
   ```rust
   #[tauri::command]
   pub async fn generate_identity(
       app_handle: tauri::AppHandle,
       app_state: State<'_, Arc<AppState>>,
       api_url: String,
       station_name: String,
   ) -> Result<AuthStateSnapshot, CommandError> {
       // 1. Generate keypair via StationKeypair::generate()
       // 2. Compute fingerprint via compute_hardware_fingerprint()
       // 3. Store private key via store_signing_key()
       // 4. Create ApiClient with new keypair
       // 5. POST /api/v1/stations/register with RegisterRequest
       // 6. Save IdentityConfig (api_url, station_id from response, station_name, fingerprint, public_key)
       // 7. Store ApiClient in app_state.api_client
       // 8. Check approval_status from response:
       //    - "pending" -> set PendingApproval
       //    - "approved" -> set Registered (unlikely on first register, but handle it)
       // 9. Return auth snapshot
   }
   ```

   **`check_approval_status`** -- manual check button from pending screen:
   ```rust
   #[tauri::command]
   pub async fn check_approval_status(
       app_state: State<'_, Arc<AppState>>,
   ) -> Result<AuthStateSnapshot, CommandError> {
       // 1. Get station_id from current auth state
       // 2. GET /api/v1/stations/{id} via api_client
       // 3. If approval_status changed to "approved": update to Registered
       // 4. If still "pending": no change
       // 5. Return auth snapshot
   }
   ```

   **`operator_login`** -- called from login form:
   ```rust
   #[tauri::command]
   pub async fn operator_login(
       app_state: State<'_, Arc<AppState>>,
       email: String,
       password: String,
   ) -> Result<AuthStateSnapshot, CommandError> {
       // 1. Call login_operator(api_client, email, password)
       // 2. Save SessionFile with refresh token + operator info
       // 3. Update auth state to OperatorLoggedIn
       // 4. Return auth snapshot
   }
   ```

   **`operator_logout`** -- called from header button:
   ```rust
   #[tauri::command]
   pub async fn operator_logout(
       app_state: State<'_, Arc<AppState>>,
   ) -> Result<AuthStateSnapshot, CommandError> {
       // 1. Call logout_operator(api_client)
       // 2. Delete SessionFile
       // 3. Update auth state to Registered (NOT Unregistered -- station keeps identity)
       // 4. Return auth snapshot
   }
   ```

   **`get_auth_state`** -- non-blocking snapshot:
   ```rust
   #[tauri::command]
   pub fn get_auth_state(
       app_state: State<'_, Arc<AppState>>,
   ) -> AuthStateSnapshot {
       app_state.get_auth_snapshot()
   }
   ```

2. **Update `start_recording` command** -- add auth gate:
   Before the existing connection and lease checks, add:
   ```rust
   // Auth gate: only OperatorLoggedIn can record
   // Per user decision: pending stations cannot start recordings (hard block)
   {
       let auth = app_state.auth_state.lock().unwrap();
       if !auth.can_record() {
           return Err(CommandError {
               code: "AUTH_NOT_READY".to_string(),
               message: "Must be logged in as operator to record".to_string(),
           });
       }
   }
   ```

3. **Update `station/src-tauri/src/lib.rs`**:
   - Update `AppState::new()` call to pass `app_data_dir`:
     ```rust
     let app_data_dir = app.path().app_data_dir()
         .expect("Failed to get app data directory");
     std::fs::create_dir_all(&app_data_dir).ok();
     let app_state = Arc::new(AppState::new(app_data_dir));
     ```
   - Register new commands in `invoke_handler`:
     ```rust
     .invoke_handler(tauri::generate_handler![
         // ... existing commands ...
         commands::initialize_auth,
         commands::generate_identity,
         commands::check_approval_status,
         commands::operator_login,
         commands::operator_logout,
         commands::get_auth_state,
     ])
     ```
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station/src-tauri && cargo check` -- compiles without errors.
    Run `cargo build` -- full build succeeds.
  </verify>
  <done>All auth Tauri commands registered and callable from frontend. Auth state hydrates on startup. Recording is gated on OperatorLoggedIn state. Session persists via refresh token file.</done>
</task>

</tasks>

<verification>
- `cargo build` succeeds in station/src-tauri
- 6 new Tauri commands registered: initialize_auth, generate_identity, check_approval_status, operator_login, operator_logout, get_auth_state
- start_recording has auth gate that checks can_record()
- AppState includes auth_state, api_client, app_data_dir
- Session file saves/loads from app_data_dir/auth/session.json
</verification>

<success_criteria>
- initialize_auth hydrates auth state from persisted config + session on startup
- generate_identity creates keypair, registers with API, saves config
- operator_login authenticates, saves session, transitions to OperatorLoggedIn
- operator_logout clears session, reverts to Registered
- start_recording returns AUTH_NOT_READY if not OperatorLoggedIn
- All commands compile and are registered in invoke_handler
</success_criteria>

<output>
After completion, create `.planning/phases/02b-station-identity-auth/02b-04-SUMMARY.md`
</output>
