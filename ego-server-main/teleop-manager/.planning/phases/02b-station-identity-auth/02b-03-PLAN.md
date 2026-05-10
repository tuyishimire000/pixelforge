---
phase: 02b-station-identity-auth
plan: 03
type: execute
wave: 2
depends_on: ["02b-02"]
files_modified:
  - station/src-tauri/src/api_client/mod.rs
  - station/src-tauri/src/api_client/client.rs
  - station/src-tauri/src/api_client/middleware.rs
  - station/src-tauri/src/api_client/models.rs
  - station/src-tauri/src/auth/mod.rs
  - station/src-tauri/src/auth/state.rs
  - station/src-tauri/src/lib.rs
autonomous: true

must_haves:
  truths:
    - "API client signs all outgoing requests with X-Station-Signature header"
    - "API client can POST to /api/v1/stations/register with public key and fingerprint"
    - "API client can POST to /api/v1/auth/login and receive JWT tokens"
    - "API client handles 401 by attempting token refresh with single-flight pattern"
    - "Auth state machine has four states matching user decisions"
  artifacts:
    - path: "station/src-tauri/src/api_client/client.rs"
      provides: "HTTP client with signing middleware"
      min_lines: 60
    - path: "station/src-tauri/src/api_client/middleware.rs"
      provides: "X-Station-Signature signing middleware"
      min_lines: 30
    - path: "station/src-tauri/src/api_client/models.rs"
      provides: "API request/response types"
      min_lines: 30
    - path: "station/src-tauri/src/auth/state.rs"
      provides: "StationAuthState enum with 4 variants"
      min_lines: 30
  key_links:
    - from: "station/src-tauri/src/api_client/middleware.rs"
      to: "station/src-tauri/src/identity/keypair.rs"
      via: "Uses StationKeypair.sign() for request signing"
      pattern: "sign|SigningKey|X-Station-Signature"
    - from: "station/src-tauri/src/api_client/client.rs"
      to: "station/src-tauri/src/api_client/middleware.rs"
      via: "reqwest-middleware wraps client with signing middleware"
      pattern: "ClientWithMiddleware|with_middleware"
    - from: "station/src-tauri/src/auth/state.rs"
      to: "station/src-tauri/src/api_client/models.rs"
      via: "Auth state stores operator info from login response"
      pattern: "OperatorLoggedIn|operator_id|operator_name"
---

<objective>
Create the Rust API client with Ed25519 request signing middleware and the auth state machine that manages the four-state station lifecycle.

Purpose: The API client is how the station communicates with the central API. The signing middleware ensures every request is authenticated. The auth state machine drives all UI decisions about what the operator can do.
Output: `station/src-tauri/src/api_client/` module (HTTP client + signing middleware + API types) and `station/src-tauri/src/auth/` module (state machine).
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
@station/src-tauri/src/identity/mod.rs
@station/src-tauri/src/identity/keypair.rs
@station/src-tauri/src/error.rs
@api/schemas/auth.py
@api/schemas/station.py
@api/routers/auth.py
@api/routers/stations.py
</context>

<tasks>

<task type="auto">
  <name>Task 1: Create API client with signing middleware and API models</name>
  <files>
    station/src-tauri/src/api_client/mod.rs
    station/src-tauri/src/api_client/client.rs
    station/src-tauri/src/api_client/middleware.rs
    station/src-tauri/src/api_client/models.rs
  </files>
  <action>
1. Create `station/src-tauri/src/api_client/mod.rs`:
   ```rust
   pub mod client;
   pub mod middleware;
   pub mod models;

   pub use client::ApiClient;
   pub use models::*;
   ```

2. Create `station/src-tauri/src/api_client/models.rs` -- API request/response types matching the existing Python schemas:
   - `RegisterRequest` (Serialize): `name: String, public_key_ed25519: String, hardware_fingerprint: String, station_type: String`
   - `StationResponse` (Deserialize): `id: String, name: String, station_type: String, status: String, approval_status: String, public_key_ed25519: Option<String>, hardware_fingerprint: Option<String>`
   - `LoginRequest` (Serialize): `email: String, password: String`
   - `TokenResponse` (Deserialize): `access_token: String, refresh_token: String, token_type: String`
   - `RefreshRequest` (Serialize): `refresh_token: String`
   - `UserResponse` (Deserialize): `id: String, email: String, display_name: String, role: String, is_active: bool`
   - `ApiError` (Deserialize): `detail: String`

3. Create `station/src-tauri/src/api_client/middleware.rs`:
   - `StationSigningMiddleware` struct holding `station_id: String` and `signing_key: ed25519_dalek::SigningKey`
   - Implement `reqwest_middleware::Middleware` trait:
     a. Extract request body bytes (use `req.body().and_then(|b| b.as_bytes()).unwrap_or(&[])`)
     b. Sign body with `signing_key.sign(body_bytes)` from ed25519-dalek
     c. Encode signature as base64 via `base64::engine::general_purpose::STANDARD.encode(signature.to_bytes())`
     d. Insert `X-Station-Signature` header
     e. Insert `X-Station-ID` header with station_id (the API uses station_id in URL path, but having it in header is useful for logging)
     f. Call `next.run(req, extensions).await`
   - Requires `#[async_trait::async_trait]` -- add `async-trait` to Cargo.toml if not already present (reqwest-middleware pulls it in transitively, but verify)

4. Create `station/src-tauri/src/api_client/client.rs`:
   - `ApiClient` struct:
     ```rust
     pub struct ApiClient {
         client: reqwest_middleware::ClientWithMiddleware,
         base_url: String,
         tokens: Arc<tokio::sync::Mutex<Option<TokenState>>>,
         refresh_lock: Arc<tokio::sync::Mutex<()>>,
     }
     ```
     Where `TokenState` holds `access_token: String, refresh_token: String`.

   - `ApiClient::new(base_url: String, station_id: String, signing_key: ed25519_dalek::SigningKey) -> Self`:
     a. Create `reqwest::Client::new()` (direct, not via tauri-plugin-http)
     b. Wrap with `reqwest_middleware::ClientBuilder::new(client).with(StationSigningMiddleware::new(station_id, signing_key)).build()`
     c. Initialize tokens as None

   - `ApiClient::register(&self, req: RegisterRequest) -> Result<StationResponse, ApiClientError>`:
     POST to `{base_url}/api/v1/stations/register` with JSON body. Return StationResponse.

   - `ApiClient::login(&self, email: String, password: String) -> Result<(TokenResponse, UserResponse), ApiClientError>`:
     a. POST to `{base_url}/api/v1/auth/login` with LoginRequest
     b. Store tokens in self.tokens
     c. GET `{base_url}/api/v1/auth/me` with Authorization header
     d. Return both token and user info

   - `ApiClient::refresh_token(&self) -> Result<(), ApiClientError>`:
     Single-flight pattern -- acquire refresh_lock before refreshing.
     POST to `{base_url}/api/v1/auth/refresh`. Update stored tokens. Per RESEARCH.md pitfall #3.

   - `ApiClient::logout(&self)`:
     Clear stored tokens.

   - `ApiClient::get_station(&self, station_id: &str) -> Result<StationResponse, ApiClientError>`:
     GET `{base_url}/api/v1/stations/{station_id}` with auth header. Used to check approval_status.

   - `ApiClient::set_tokens(&self, access: String, refresh: String)`:
     Store tokens (used on startup when loading saved refresh token).

   - `ApiClient::get_access_token(&self) -> Option<String>`:
     Return current access token (for auth header injection).

   - `ApiClient::get_refresh_token(&self) -> Option<String>`:
     Return current refresh token (for persistence).

   - Private `authed_request(&self, method, url) -> RequestBuilder`:
     Injects `Authorization: Bearer {access_token}` header. Used by login/me, get_station, etc.

   - `ApiClientError` enum (thiserror):
     - `Network(reqwest_middleware::Error)`
     - `Api { status: u16, detail: String }`
     - `TokenExpired`
     - `Unauthorized`
     - `Deserialization(String)`

5. Add `mod api_client;` to `station/src-tauri/src/lib.rs`.
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station/src-tauri && cargo check` -- compiles without errors.
  </verify>
  <done>API client signs all requests with Ed25519 via reqwest-middleware. Registration, login, token refresh, and station status check methods exist. Single-flight token refresh prevents race conditions.</done>
</task>

<task type="auto">
  <name>Task 2: Create auth state machine module</name>
  <files>
    station/src-tauri/src/auth/mod.rs
    station/src-tauri/src/auth/state.rs
    station/src-tauri/src/lib.rs
  </files>
  <action>
1. Create `station/src-tauri/src/auth/mod.rs`:
   ```rust
   pub mod state;

   pub use state::{StationAuthState, AuthStateSnapshot};
   ```

2. Create `station/src-tauri/src/auth/state.rs`:
   - `StationAuthState` enum with four variants matching user decisions:
     ```rust
     #[derive(Debug, Clone)]
     pub enum StationAuthState {
         /// No keypair exists. First launch -- must run setup wizard.
         Unregistered,
         /// Registered with API but admin hasn't approved yet.
         /// Per user decision: local teleop allowed, recording blocked.
         PendingApproval {
             station_id: String,
             station_name: String,
             fingerprint: String,
         },
         /// Approved by admin. No operator logged in.
         /// Per user decision: login screen only -- no teleop, no recording.
         Registered {
             station_id: String,
             station_name: String,
             fingerprint: String,
         },
         /// Operator logged in. Full functionality.
         OperatorLoggedIn {
             station_id: String,
             station_name: String,
             fingerprint: String,
             operator_id: String,
             operator_name: String,
             operator_email: String,
         },
     }
     ```

   - `AuthStateSnapshot` (Serialize) -- the serializable version sent to frontend:
     ```rust
     #[derive(Debug, Clone, Serialize)]
     #[serde(tag = "status")]
     pub enum AuthStateSnapshot {
         #[serde(rename = "unregistered")]
         Unregistered,
         #[serde(rename = "pending")]
         PendingApproval {
             station_id: String,
             station_name: String,
             fingerprint: String,
         },
         #[serde(rename = "registered")]
         Registered {
             station_id: String,
             station_name: String,
             fingerprint: String,
         },
         #[serde(rename = "active")]
         Active {
             station_id: String,
             station_name: String,
             fingerprint: String,
             operator_id: String,
             operator_name: String,
             operator_email: String,
         },
     }
     ```

   - `impl StationAuthState`:
     - `fn snapshot(&self) -> AuthStateSnapshot` -- convert to serializable form
     - `fn can_record(&self) -> bool` -- only true for OperatorLoggedIn (per user decision: pending can teleop but not record, registered has no teleop at all)
     - `fn can_teleop(&self) -> bool` -- true for PendingApproval and OperatorLoggedIn (per user decision: pending allows local teleop)
     - `fn station_id(&self) -> Option<&str>` -- extract station_id from any non-Unregistered variant
     - `fn is_registered(&self) -> bool` -- true if Registered or OperatorLoggedIn

   - Implement `Default` for `StationAuthState` as `Unregistered`.

3. Add `mod auth;` to `station/src-tauri/src/lib.rs`.
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station/src-tauri && cargo check` -- compiles without errors.
  </verify>
  <done>Auth state machine defines four states (Unregistered, PendingApproval, Registered, OperatorLoggedIn) with correct permission gates per user decisions. AuthStateSnapshot provides serde-serializable output for frontend.</done>
</task>

</tasks>

<verification>
- `cargo check` passes in station/src-tauri
- api_client/ module has client, middleware, models submodules
- auth/ module has state submodule
- StationSigningMiddleware adds X-Station-Signature to all requests
- ApiClient has register, login, refresh_token, logout, get_station methods
- StationAuthState has 4 variants with correct permission methods
- AuthStateSnapshot serializes with serde(tag = "status") discriminated union
</verification>

<success_criteria>
- API client wraps reqwest with signing middleware (every request signed)
- Registration request matches API schema (name, public_key_ed25519, hardware_fingerprint, station_type)
- Login returns tokens + user info via two API calls
- Token refresh uses single-flight lock pattern
- Auth state machine gates: pending=can_teleop only, registered=nothing, active=everything
- All compiles cleanly
</success_criteria>

<output>
After completion, create `.planning/phases/02b-station-identity-auth/02b-03-SUMMARY.md`
</output>
