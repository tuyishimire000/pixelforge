# Phase 2b: Station Identity & Auth - Research

**Researched:** 2026-02-07
**Domain:** Rust cryptographic identity, OS keychain, HTTP client with request signing, React auth state management
**Confidence:** HIGH

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions
- API connectivity required on first launch -- station cannot proceed without registering
- Multi-step setup wizard showing keypair generation, fingerprint display, and API registration status -- transparent about what's happening
- TOFU registration requires admin approval -- station registers as "pending" until an admin approves it in the API
- While pending approval: local teleop (camera viewing, robot control) is allowed, but recording is blocked
- Recording gate enforced at the station level -- pending stations cannot start recordings
- Email + password authentication -- standard login form
- Session persisted via refresh token stored locally -- operator stays logged in across app restarts until explicit logout or token expiry
- On token expiry mid-session: graceful degradation -- continue local operations (teleop, recording) but show "re-login needed" banner, queue API calls until re-authenticated
- "Switch operator" quick-switch button -- shows login form without clearing station state, enabling faster shift changes
- No auto-logout on inactivity -- operator stays logged in until explicit logout or switch
- Four states: unregistered -> pending approval -> registered (no operator) -> operator logged in
- "Registered but no operator" state shows login screen only -- no teleop, no recording, station is a terminal waiting for operator identification
- Login page displays station identity (station name + truncated fingerprint) so operators know which station they're at in multi-station labs
- Operator name displayed in the top header bar when logged in -- always visible, clear who's operating
- When OS keychain unavailable (headless Ubuntu, no GNOME keyring): AES-encrypted file on disk with derived key from hardware fingerprint -- no user passphrase needed
- API unreachable during first-launch registration: error screen with manual "Retry" button -- operator decides when to try again (no auto-retry)
- Keypair loss/corruption: handled at Claude's discretion (re-register as new station vs recovery mechanism)

### Claude's Discretion
- API URL configuration method (wizard input vs config file/env var)
- Keypair loss recovery strategy (re-register as new vs admin recovery token)
- Exact setup wizard step breakdown and animations
- Refresh token storage mechanism details
- Hardware fingerprint composition (which hardware attributes to include)

### Deferred Ideas (OUT OF SCOPE)
- None -- discussion stayed within phase scope
</user_constraints>

## Summary

This phase adds cryptographic identity and authentication to the Tauri station app, transitioning it from a local-only application (Phase 2a) to one that can register with and authenticate against the central API. The work spans three layers: Rust backend (keypair generation, keychain storage, HTTP client with request signing), API updates (pending approval status for TOFU registration), and React frontend (setup wizard, auth state machine, login form, operator display).

The existing API already has most of the needed infrastructure: the `/api/v1/stations/register` endpoint accepts Ed25519 public keys and hardware fingerprints, `/api/v1/auth/login` returns JWT access + refresh tokens, and `verify_station_signature` middleware validates `X-Station-Signature` headers. The primary API-side gap is the missing "pending" approval status -- currently registration immediately sets stations to "offline" without admin approval. The Station model needs a new `approval_status` field (or the status enum needs extension) to support the pending -> approved workflow.

On the Rust side, the standard stack is well-established: `ed25519-dalek 2.x` for Ed25519, `keyring 3.x` for OS keychain with a custom AES-256-GCM fallback for headless Linux, `reqwest` (via `tauri-plugin-http`) for API communication, and `sha2` for hardware fingerprint hashing. The frontend needs a new `authStore` Zustand store following the existing pattern (separate stores per update frequency) to manage the four-state auth machine.

**Primary recommendation:** Build the Rust identity module (`src/identity/`) as a standalone module with keypair generation, hardware fingerprinting, keychain storage (with encrypted file fallback), and an API client that signs all requests. Wire it into the Tauri app through new commands exposed to the React frontend, which manages auth state via a dedicated Zustand store and renders the setup wizard / login flow.

## Standard Stack

The established libraries/tools for this domain:

### Core (Rust -- station/src-tauri)
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| ed25519-dalek | 2.2.0 | Ed25519 keypair generation, signing, verification | RustCrypto ecosystem standard, constant-time, audited |
| keyring | 3.6.x | OS keychain access (macOS Keychain, Linux secret-service) | Cross-platform keyring abstraction, well-maintained |
| tauri-plugin-http | 2.x | HTTP client (re-exports reqwest) | Official Tauri plugin, avoids duplicate reqwest dep |
| reqwest-middleware | 0.4.x | Add X-Station-Signature header to all requests | Standard middleware pattern for reqwest interceptors |
| sha2 | 0.10.x | SHA-256 for hardware fingerprint computation | RustCrypto standard, pure Rust, no_std compatible |
| aes-gcm | 0.10.x | AES-256-GCM encryption for keychain fallback | RustCrypto standard, audited by NCC Group |
| base64 | 0.22.x | Base64 encode/decode for keys and signatures | De facto standard Rust base64 crate |
| rand | 0.8.x | CSPRNG for key generation | Standard Rust randomness, OsRng for crypto |
| mac_address | 1.x | MAC address retrieval for hardware fingerprint | 292K downloads/month, cross-platform |
| machine-uid | 0.5.x | Read /etc/machine-id for hardware fingerprint | Simple, focused crate for machine ID |

### Core (React -- station/src)
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| zustand | 5.0.x | Auth state store (already in project) | Already used for doraStore, cameraStore |
| @tauri-apps/api | 2.10.x | Invoke Rust commands (already in project) | Already used for all IPC commands |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| serde_json | 1.x | JSON serialization for API payloads (already in project) | Request/response body serialization |
| tokio | 1.x | Async runtime (already in project) | HTTP requests, async key storage |
| thiserror | 2.x | Error types (already in project) | Identity/auth error definitions |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| keyring 3.x | tauri-plugin-stronghold | Stronghold requires password management; keyring is transparent to user |
| reqwest-middleware | Manual header injection per request | Middleware ensures signing is never forgotten; manual is error-prone |
| machine-uid | Read /etc/machine-id directly | Crate handles cross-platform; direct read is Linux-only but simpler |
| aes-gcm (fallback) | keyring linux-native (keyutils) | keyutils survives reboots poorly; AES file is more reliable on headless |

**Installation (Rust):**
```toml
# station/src-tauri/Cargo.toml additions
ed25519-dalek = { version = "2.2", features = ["rand_core"] }
keyring = { version = "3.6", features = ["linux-native-sync-persistent"] }
tauri-plugin-http = "2"
reqwest-middleware = "0.4"
sha2 = "0.10"
aes-gcm = "0.10"
base64 = "0.22"
rand = "0.8"
mac_address = "1"
machine-uid = "0.5"
```

**No new npm packages needed** -- existing zustand + @tauri-apps/api are sufficient.

## Architecture Patterns

### Recommended Project Structure (Rust additions)
```
station/src-tauri/src/
├── identity/
│   ├── mod.rs              # Module exports
│   ├── keypair.rs          # Ed25519 generation, serialization, signing
│   ├── fingerprint.rs      # Hardware fingerprint computation
│   ├── storage.rs          # Keychain + AES fallback for private key
│   └── config.rs           # Station identity config (API URL, station ID)
├── api_client/
│   ├── mod.rs              # Module exports
│   ├── client.rs           # reqwest client with signing middleware
│   ├── middleware.rs        # X-Station-Signature middleware impl
│   └── models.rs           # API request/response types
├── auth/
│   ├── mod.rs              # Module exports
│   ├── operator.rs         # Operator login/logout, token management
│   └── state.rs            # Auth state machine (4 states)
├── commands.rs             # EXISTING -- add auth commands
├── state.rs                # EXISTING -- add auth state to AppState
└── lib.rs                  # EXISTING -- register new plugins/commands
```

### Recommended Project Structure (React additions)
```
station/src/
├── stores/
│   ├── doraStore.ts        # EXISTING
│   ├── cameraStore.ts      # EXISTING
│   └── authStore.ts        # NEW -- auth state machine, operator info
├── components/
│   ├── setup-wizard/
│   │   ├── setup-wizard.tsx      # Wizard container with step navigation
│   │   ├── api-url-step.tsx      # API URL input
│   │   ├── keypair-step.tsx      # Keypair generation display
│   │   ├── fingerprint-step.tsx  # Hardware fingerprint display
│   │   ├── register-step.tsx     # Registration + pending status
│   │   └── pending-step.tsx      # Waiting for admin approval
│   ├── login-form.tsx            # Email/password login
│   ├── operator-badge.tsx        # Operator name in header
│   └── auth-gate.tsx             # Route guard based on auth state
├── hooks/
│   └── useAuthState.ts           # Auth state hydration on mount
└── lib/
    └── tauri.ts            # EXISTING -- add auth commands
```

### Pattern 1: Auth State Machine (Rust backend)
**What:** Four-state machine controlling what the station can do
**When to use:** Every app startup, every API interaction decision
**States:** `Unregistered -> PendingApproval -> Registered -> OperatorLoggedIn`
```rust
// Source: Custom pattern based on CONTEXT.md decisions
#[derive(Debug, Clone, Serialize, PartialEq)]
pub enum StationAuthState {
    /// No keypair exists. First launch -- must run setup wizard.
    Unregistered,
    /// Registered with API but admin hasn't approved yet.
    /// Local teleop allowed, recording blocked.
    PendingApproval {
        station_id: String,
        station_name: String,
    },
    /// Approved by admin. No operator logged in.
    /// Login screen only -- no teleop, no recording.
    Registered {
        station_id: String,
        station_name: String,
    },
    /// Operator logged in. Full functionality.
    OperatorLoggedIn {
        station_id: String,
        station_name: String,
        operator_id: String,
        operator_name: String,
        operator_email: String,
    },
}
```

### Pattern 2: Signing Middleware for reqwest
**What:** Automatically sign every outgoing API request with Ed25519
**When to use:** All API client requests after registration
```rust
// Source: reqwest-middleware pattern
use reqwest::{Request, Response};
use reqwest_middleware::{Middleware, Next, Result};
use http::Extensions;

pub struct StationSigningMiddleware {
    station_id: String,
    signing_key: ed25519_dalek::SigningKey,
}

#[async_trait::async_trait]
impl Middleware for StationSigningMiddleware {
    async fn handle(
        &self,
        mut req: Request,
        extensions: &mut Extensions,
        next: Next<'_>,
    ) -> Result<Response> {
        // Sign the request body (or empty bytes for GET)
        let body_bytes = req.body()
            .and_then(|b| b.as_bytes())
            .unwrap_or(&[]);
        let signature = self.signing_key.sign(body_bytes);
        let sig_b64 = base64::engine::general_purpose::STANDARD
            .encode(signature.to_bytes());

        // Add X-Station-Signature header
        req.headers_mut().insert(
            "X-Station-Signature",
            sig_b64.parse().unwrap(),
        );

        next.run(req, extensions).await
    }
}
```

### Pattern 3: Keychain with AES Fallback
**What:** Try OS keychain first; if unavailable, use AES-256-GCM encrypted file
**When to use:** Storing/retrieving Ed25519 private key
```rust
// Source: keyring docs + aes-gcm docs
use keyring::Entry;

pub fn store_private_key(service: &str, user: &str, key_bytes: &[u8]) -> Result<()> {
    // Try keychain first
    match Entry::new(service, user) {
        Ok(entry) => match entry.set_secret(key_bytes) {
            Ok(()) => return Ok(()),
            Err(e) => log::warn!("Keychain unavailable: {e}, falling back to encrypted file"),
        },
        Err(e) => log::warn!("Keychain unavailable: {e}, falling back to encrypted file"),
    }

    // Fallback: AES-256-GCM encrypted file
    // Derive key from hardware fingerprint (no user passphrase)
    let fingerprint = compute_hardware_fingerprint()?;
    let derived_key = sha256_derive_key(&fingerprint);
    encrypt_to_file(key_bytes, &derived_key, &get_key_file_path()?)
}
```

### Pattern 4: Auth Store (React Zustand)
**What:** Dedicated store for auth state, separate from doraStore
**When to use:** All auth-related UI decisions
```typescript
// Source: Existing doraStore pattern + Zustand auth patterns
import { create } from "zustand";
import { commands } from "@/lib/tauri";

export type AuthState =
  | { status: "unregistered" }
  | { status: "pending"; stationId: string; stationName: string; fingerprint: string }
  | { status: "registered"; stationId: string; stationName: string; fingerprint: string }
  | { status: "active"; stationId: string; stationName: string; fingerprint: string;
      operatorId: string; operatorName: string; operatorEmail: string };

interface AuthStore {
  auth: AuthState;
  isLoading: boolean;
  error: string | null;
  tokenExpired: boolean;

  // Actions
  initialize: () => Promise<void>;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  switchOperator: () => void;
  setTokenExpired: (expired: boolean) => void;
}
```

### Pattern 5: Conditional App Rendering (Auth Gate)
**What:** Show different UI based on auth state
**When to use:** App.tsx root component
```tsx
// AuthGate wraps the entire app
function App() {
  const authStatus = useAuthStore(s => s.auth.status);

  switch (authStatus) {
    case "unregistered":
      return <SetupWizard />;
    case "pending":
      return <PendingApprovalScreen />;
    case "registered":
      return <LoginScreen />;
    case "active":
      return <OperatorDashboard />;  // Current App content
  }
}
```

### Anti-Patterns to Avoid
- **Storing private key in plaintext on disk:** Always encrypt. Even the "fallback" path uses AES-256-GCM.
- **Signing requests in the frontend (React):** Never expose private key to the webview. All signing happens in Rust.
- **Polling for approval status:** Use a manual "Check Status" button or check on app focus, not a timer. The admin approval is a rare event.
- **Sharing auth state with doraStore:** Auth changes infrequently; keep it separate to avoid re-renders from 5Hz status updates.
- **Hardcoding API URL:** Must be configurable -- these stations connect to different API instances in different labs.

## Don't Hand-Roll

Problems that look simple but have existing solutions:

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Ed25519 key generation | Custom keypair code | `ed25519_dalek::SigningKey::generate()` | Constant-time, audited, handles zeroization |
| Request body signing | Manual header injection per call | `reqwest-middleware` with signing middleware | Ensures every request is signed, impossible to forget |
| OS keychain access | Direct dbus/secret-service calls | `keyring 3.x` crate | Cross-platform abstraction, handles error cases |
| AES-256 encryption | OpenSSL bindings or custom crypto | `aes-gcm` crate | Pure Rust, NCC-audited, constant-time |
| Hardware fingerprint hashing | Custom hash function | `sha2::Sha256` | RustCrypto standard, well-tested |
| MAC address retrieval | Parsing /sys/class/net manually | `mac_address` crate | Handles edge cases across platforms |
| Machine ID reading | Manual file read of /etc/machine-id | `machine-uid` crate | Cross-platform fallback paths |
| Base64 encoding | Custom encode/decode | `base64` crate with engine API | Handles padding, URL-safe variants |
| JWT token storage | Custom encrypted store | Tauri app_data_dir + serde_json | Refresh token is not high-sensitivity (server can revoke) |

**Key insight:** Cryptographic operations must never be hand-rolled. Even "simple" operations like signing a message body have subtle constant-time requirements, key zeroization needs, and encoding conventions that the standard crates handle correctly.

## Common Pitfalls

### Pitfall 1: Keyring Fails Silently on Headless Linux
**What goes wrong:** The `keyring` crate uses D-Bus secret-service on Linux, which requires a running GNOME Keyring or KDE Wallet daemon. On headless Ubuntu (no display server), these services don't exist.
**Why it happens:** Lab stations may run headless Ubuntu with no GNOME desktop environment. The keyring crate may return an error or panic when trying to access a non-existent credential store.
**How to avoid:** Always wrap keyring operations in try/catch. On failure, fall back to AES-256-GCM encrypted file with key derived from hardware fingerprint. Test this fallback path explicitly during development.
**Warning signs:** `keyring::Error::NoStorageAccess` or similar errors in logs. Test on a fresh Ubuntu server install without GUI.

### Pitfall 2: Station Model Lacks "Pending" Approval Status
**What goes wrong:** The existing Station model has `status` enum with values `offline | idle | active | error`. There is no "pending approval" state, and the `register_station` service sets status to `"offline"` immediately -- no admin approval workflow.
**Why it happens:** Phase 1 API built CRUD endpoints without the approval workflow. The TOFU registration was stubbed.
**How to avoid:** Add an `approval_status` field to the Station model (enum: `pending | approved | rejected`) separate from operational `status`. Update `register_station` to set `approval_status = "pending"`. Add an admin endpoint `PATCH /api/v1/stations/{id}/approve`. The station checks `approval_status` on the registration response and on subsequent status checks.
**Warning signs:** New stations immediately appearing as "offline" (approved) in the admin view without any approval step.

### Pitfall 3: Token Refresh Race Condition
**What goes wrong:** Multiple concurrent API calls detect expired access token and all try to refresh simultaneously. Only the first refresh succeeds; the rest get "invalid refresh token" because the server rotates the refresh token.
**Why it happens:** The existing API rotates refresh tokens on each use (old token deleted, new one created). If two requests both try to refresh with the same token, only the first succeeds.
**How to avoid:** Use a single-flight pattern in the Rust API client: when a 401 is received, acquire a mutex/lock before refreshing. Other pending requests wait for the refresh to complete and then retry with the new access token.
**Warning signs:** Intermittent 401 errors after token refresh, operators being unexpectedly logged out.

### Pitfall 4: Hardware Fingerprint Instability
**What goes wrong:** The hardware fingerprint changes between boots or after hardware changes, causing the station to appear as a "new" station.
**Why it happens:** If the fingerprint includes volatile attributes (e.g., dynamic MAC addresses from virtual interfaces, USB-attached disk serials that change), the fingerprint won't be stable.
**How to avoid:** Use only stable attributes: `/etc/machine-id` (stable across reboots, unique per install), primary NIC MAC address (filter out virtual/docker interfaces), and optionally root disk serial. Hash them together with SHA-256. Store the computed fingerprint alongside the keypair so it doesn't need to be recomputed.
**Warning signs:** Station appearing as unregistered after reboot. Different fingerprint in logs between sessions.

### Pitfall 5: CSP Blocks API Requests from Tauri Webview
**What goes wrong:** API calls from the React frontend (via fetch or Tauri HTTP plugin's JS side) get blocked by the Content Security Policy configured in tauri.conf.json.
**Why it happens:** The existing CSP is restrictive: `default-src 'self'`. HTTP requests to the API server would be blocked.
**How to avoid:** All API calls go through Rust commands (invoke), not from the webview directly. The Rust backend makes HTTP requests using reqwest, which is not subject to CSP. This is already the correct pattern from Phase 2a. Never make API calls from JavaScript.
**Warning signs:** CORS or CSP errors in the webview console.

### Pitfall 6: Forgetting to Gate Recording on Pending Status
**What goes wrong:** A station in "pending approval" state can start recordings because the recording gate only checks Dora connection + lease, not approval status.
**Why it happens:** The existing `start_recording` command pre-checks connection and lease but doesn't know about auth state.
**How to avoid:** Add an auth state check to the `start_recording` command. Also enforce in the React UI by disabling the recording button when auth state is not `OperatorLoggedIn`.
**Warning signs:** Episodes recorded by unapproved stations appearing in the system.

## Code Examples

Verified patterns from official sources:

### Ed25519 Key Generation (Rust)
```rust
// Source: https://docs.rs/ed25519-dalek/2.2.0/ed25519_dalek/
use ed25519_dalek::{SigningKey, VerifyingKey, Signature, Signer, Verifier};
use rand::rngs::OsRng;

// Generate a new keypair
let signing_key = SigningKey::generate(&mut OsRng);
let verifying_key: VerifyingKey = signing_key.verifying_key();

// Export public key as base64 (to send to API)
let pub_key_bytes = verifying_key.to_bytes();
let pub_key_b64 = base64::engine::general_purpose::STANDARD.encode(pub_key_bytes);

// Sign a message
let message = b"request body content";
let signature: Signature = signing_key.sign(message);
let sig_b64 = base64::engine::general_purpose::STANDARD.encode(signature.to_bytes());

// Serialize private key for storage
let priv_key_bytes = signing_key.to_bytes(); // 32 bytes
```

### Hardware Fingerprint Computation (Rust)
```rust
// Source: sha2 docs + machine-uid docs + mac_address docs
use sha2::{Sha256, Digest};

pub fn compute_hardware_fingerprint() -> Result<String, Box<dyn std::error::Error>> {
    let mut hasher = Sha256::new();

    // 1. Machine ID (/etc/machine-id on Linux)
    let machine_id = machine_uid::get().unwrap_or_else(|_| "unknown".to_string());
    hasher.update(machine_id.as_bytes());

    // 2. Primary MAC address (filter virtual interfaces)
    if let Ok(Some(addr)) = mac_address::get_mac_address() {
        hasher.update(addr.bytes());
    }

    // 3. Finalize to hex string
    let result = hasher.finalize();
    Ok(format!("{:x}", result))
}
```

### AES-256-GCM Encrypted File Fallback (Rust)
```rust
// Source: https://docs.rs/aes-gcm/0.10.3/aes_gcm/
use aes_gcm::{
    aead::{Aead, AeadCore, KeyInit, OsRng},
    Aes256Gcm, Nonce, Key,
};

pub fn encrypt_private_key(
    private_key: &[u8],
    fingerprint_hash: &[u8; 32], // SHA-256 of hardware fingerprint = 32 bytes = AES-256 key
) -> Result<Vec<u8>, Box<dyn std::error::Error>> {
    let key = Key::<Aes256Gcm>::from_slice(fingerprint_hash);
    let cipher = Aes256Gcm::new(key);
    let nonce = Aes256Gcm::generate_nonce(&mut OsRng); // 96 bits

    let ciphertext = cipher.encrypt(&nonce, private_key)?;

    // Prepend nonce to ciphertext for storage
    let mut output = nonce.to_vec();
    output.extend_from_slice(&ciphertext);
    Ok(output)
}

pub fn decrypt_private_key(
    encrypted: &[u8],
    fingerprint_hash: &[u8; 32],
) -> Result<Vec<u8>, Box<dyn std::error::Error>> {
    let key = Key::<Aes256Gcm>::from_slice(fingerprint_hash);
    let cipher = Aes256Gcm::new(key);
    let (nonce_bytes, ciphertext) = encrypted.split_at(12); // 96-bit nonce
    let nonce = Nonce::from_slice(nonce_bytes);

    Ok(cipher.decrypt(nonce, ciphertext)?)
}
```

### Keyring Storage with Fallback (Rust)
```rust
// Source: https://docs.rs/keyring/3.6.3/keyring/
use keyring::Entry;

const SERVICE: &str = "com.mateoclean.station";
const USER: &str = "station-identity";

pub fn store_signing_key(key_bytes: &[u8]) -> Result<(), IdentityError> {
    // Try OS keychain first
    match Entry::new(SERVICE, USER) {
        Ok(entry) => match entry.set_secret(key_bytes) {
            Ok(()) => {
                log::info!("Private key stored in OS keychain");
                return Ok(());
            }
            Err(e) => {
                log::warn!("Keychain store failed: {e}");
            }
        },
        Err(e) => {
            log::warn!("Keychain unavailable: {e}");
        }
    }

    // Fallback: AES-encrypted file
    fallback_store_encrypted(key_bytes)
}

pub fn load_signing_key() -> Result<Vec<u8>, IdentityError> {
    // Try OS keychain first
    if let Ok(entry) = Entry::new(SERVICE, USER) {
        if let Ok(secret) = entry.get_secret() {
            return Ok(secret);
        }
    }

    // Fallback: AES-encrypted file
    fallback_load_encrypted()
}
```

### Tauri App Data Directory (Rust)
```rust
// Source: https://docs.rs/tauri/latest/tauri/path/struct.PathResolver.html
use tauri::Manager;

// In setup hook or command
fn get_identity_dir(app: &tauri::AppHandle) -> Result<std::path::PathBuf, Box<dyn std::error::Error>> {
    let data_dir = app.path().app_data_dir()?;
    let identity_dir = data_dir.join("identity");
    std::fs::create_dir_all(&identity_dir)?;
    Ok(identity_dir)
}

// Stores:
// ~/.local/share/com.mateoclean.station/identity/
//   ├── config.json        # station_id, api_url, station_name
//   ├── fingerprint.txt    # cached hardware fingerprint
//   └── key.enc            # AES-encrypted private key (fallback only)
```

### Tauri Commands for Auth (Rust)
```rust
// Source: Existing commands.rs pattern from Phase 2a
use tauri::State;
use std::sync::Arc;

#[tauri::command]
pub async fn get_auth_state(
    app_state: State<'_, Arc<AppState>>,
) -> Result<AuthStateSnapshot, CommandError> {
    let auth = app_state.auth.lock().unwrap();
    Ok(auth.snapshot())
}

#[tauri::command]
pub async fn generate_identity(
    app_handle: tauri::AppHandle,
    app_state: State<'_, Arc<AppState>>,
    api_url: String,
    station_name: String,
) -> Result<IdentityInfo, CommandError> {
    // 1. Generate keypair
    // 2. Compute fingerprint
    // 3. Store private key (keychain or encrypted file)
    // 4. Register with API
    // 5. Update auth state
    todo!()
}

#[tauri::command]
pub async fn operator_login(
    app_state: State<'_, Arc<AppState>>,
    email: String,
    password: String,
) -> Result<OperatorInfo, CommandError> {
    // 1. POST /api/v1/auth/login
    // 2. Store tokens
    // 3. GET /api/v1/auth/me for operator info
    // 4. Update auth state to OperatorLoggedIn
    todo!()
}

#[tauri::command]
pub async fn operator_logout(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    // 1. Clear tokens
    // 2. Update auth state to Registered
    todo!()
}
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| ed25519-dalek 1.x | ed25519-dalek 2.2.0 | June 2023 | New `SigningKey`/`VerifyingKey` API replaces `Keypair` |
| keyring 2.x | keyring 3.6.x | 2024 | No default features -- must explicitly enable backends |
| reqwest default_headers | reqwest-middleware | 2023 | Middleware can access request body for signing (default_headers cannot) |
| base64::encode/decode functions | Engine-based API (base64 0.22) | 2023 | Old functions removed; use `engine::general_purpose::STANDARD` |
| Tauri 1 `app.path_resolver()` | Tauri 2 `app.path()` | 2024 | PathResolver accessed directly via Manager trait |

**Deprecated/outdated:**
- `ed25519_dalek::Keypair`: Replaced by `SigningKey` in 2.x. Use `SigningKey::generate()` and `.verifying_key()`.
- `base64::encode()` / `base64::decode()`: Removed in 0.22. Use `engine::general_purpose::STANDARD.encode()` and `.decode()`.
- `keyring::Keyring::new()`: V2 API. In v3, use `Entry::new(service, user)`.

## API-Side Changes Required

The existing API needs modifications to support this phase. These are important for the planner to understand:

### 1. Station Approval Status (NEW)
The Station model needs an `approval_status` field:
```python
# Add to api/models/station.py
approval_status: Mapped[str] = mapped_column(
    Enum("pending", "approved", "rejected", name="approval_status", create_constraint=False),
    nullable=False,
    default="pending",
)
```

### 2. Register Endpoint Update
`register_station` service must set `approval_status="pending"` and return it in the response. The station uses this to determine its initial state.

### 3. Admin Approval Endpoint (NEW)
```
PATCH /api/v1/stations/{station_id}/approve
Body: { "approval_status": "approved" | "rejected" }
Auth: require_role("admin")
```

### 4. Station Status Check Endpoint
The station needs to poll its approval status. The existing `GET /api/v1/stations/{station_id}` already returns the station, but needs to include `approval_status` in the response schema.

### 5. StationResponse Schema Update
Add `approval_status` field to `StationResponse` Pydantic model.

## Discretion Recommendations

For items left to Claude's discretion:

### API URL Configuration: Environment Variable + Wizard Input
**Recommendation:** Use `TELEOP_API_URL` environment variable as primary, with wizard input as fallback on first launch. Store the configured URL in the identity config file (`~/.local/share/com.mateoclean.station/identity/config.json`). This allows fleet deployment via env vars while supporting manual setup.

### Keypair Loss Recovery: Re-register as New Station
**Recommendation:** On keypair loss/corruption, treat the station as a new station and re-register. Rationale: (1) the old keypair is irrecoverable, (2) the admin must approve the new registration anyway, which provides human oversight, (3) admin recovery tokens add significant complexity for a rare edge case. Display a clear message: "Station identity corrupted. A new identity will be generated and will require admin approval."

### Hardware Fingerprint Composition
**Recommendation:** SHA-256 of `/etc/machine-id` + primary non-virtual NIC MAC address. Skip disk serial -- it requires additional dependencies (libudev) and may not be available in all environments. These two attributes are stable across reboots and unique per machine. The `sysinfo` crate already in the project can help filter virtual interfaces, but `mac_address` crate is simpler for getting the primary MAC.

### Refresh Token Storage
**Recommendation:** Store refresh token in a JSON config file at `app_data_dir/auth/session.json`, not in the keychain. Rationale: refresh tokens are server-revocable (limited blast radius if leaked), storing them in keychain complicates the fallback path, and the existing API rotates tokens on each refresh (short-lived). Access token kept in memory only (never persisted).

### Setup Wizard Steps
**Recommendation:** Four steps with progress indicator:
1. **API Connection** -- Enter API URL (pre-filled from env var if set), test connectivity
2. **Station Identity** -- Generate keypair + compute fingerprint, display fingerprint to operator
3. **Registration** -- Send to API, show result (success = pending, error = retry)
4. **Awaiting Approval** -- Polling-free waiting screen with manual "Check Status" button

## Open Questions

Things that couldn't be fully resolved:

1. **keyring crate v3 vs v4 pre-release**
   - What we know: v3.6.3 is latest stable, v4.0.0-rc.3 released 2026-02-01
   - What's unclear: Whether v4 changes the API significantly or adds file-based backend
   - Recommendation: Use v3.6.x (stable). Monitor v4 but don't adopt pre-release.

2. **keyring linux-native feature behavior without keyutils**
   - What we know: `linux-native-sync-persistent` uses both keyutils and sync-secret-service. If neither is available, it falls back to mock (in-memory, non-persistent).
   - What's unclear: Exact error behavior when D-Bus is unavailable on headless Ubuntu
   - Recommendation: Test explicitly on a headless Ubuntu during development. The AES file fallback is designed to handle this case regardless.

3. **reqwest-middleware compatibility with tauri-plugin-http's reqwest re-export**
   - What we know: tauri-plugin-http re-exports reqwest. reqwest-middleware wraps reqwest::Client.
   - What's unclear: Whether the re-exported reqwest version is compatible with reqwest-middleware's expected version
   - Recommendation: If version mismatch occurs, add reqwest as a direct dependency instead of using the re-export. Alternatively, implement signing without middleware (manual header injection in a wrapper function).

4. **Station name source on first launch**
   - What we know: Registration requires a station name. On first launch there's no name configured.
   - What's unclear: Whether the name should come from the hostname, be entered by the operator in the wizard, or be assigned by admin post-approval.
   - Recommendation: Default to system hostname, allow operator to override in the wizard. Admin can rename post-approval via existing PATCH endpoint.

## Sources

### Primary (HIGH confidence)
- [ed25519-dalek 2.2.0 docs](https://docs.rs/ed25519-dalek/latest/ed25519_dalek/) -- SigningKey API, key generation, signing
- [keyring 3.6.3 docs](https://docs.rs/keyring/latest/keyring/) -- Entry API, features, Linux backends
- [aes-gcm 0.10.3 docs](https://docs.rs/aes-gcm/latest/aes_gcm/) -- Aes256Gcm API, encryption/decryption
- [Tauri 2 PathResolver](https://docs.rs/tauri/latest/tauri/path/struct.PathResolver.html) -- app_data_dir, Manager trait
- [Tauri 2 HTTP Plugin](https://v2.tauri.app/plugin/http-client/) -- reqwest re-export, Rust-side HTTP
- [Tauri 2 Manager trait](https://docs.rs/tauri/latest/tauri/trait.Manager.html) -- app.path() method
- Existing codebase: `api/services/crypto.py`, `api/middleware/station_auth.py`, `api/routers/stations.py` -- API already implements Ed25519 verification with PyNaCl

### Secondary (MEDIUM confidence)
- [reqwest-middleware docs](https://docs.rs/reqwest-middleware/latest/reqwest_middleware/) -- Middleware trait, ClientBuilder
- [machine-uid crate](https://docs.rs/machine-uid/) -- /etc/machine-id reading
- [mac_address crate](https://docs.rs/mac_address/) -- MAC address retrieval
- [sha2 crate](https://docs.rs/sha2/) -- SHA-256 hashing
- [keyring-rs GitHub](https://github.com/open-source-cooperative/keyring-rs) -- v4.0 pre-release info

### Tertiary (LOW confidence)
- [Zustand auth patterns (Medium)](https://medium.com/@giwon.yi339/react-persistant-login-using-zustand-state-management-prevent-ui-change-on-refreshing-the-page-4ec53fe8ce5e) -- persist middleware for auth
- [keyring headless Linux issues](https://github.com/jaraco/keyring/issues/477) -- Python keyring, similar concerns apply to Rust

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH -- all crates verified via official docs, APIs confirmed
- Architecture: HIGH -- patterns follow existing codebase conventions (Phase 2a commands, stores, state)
- Pitfalls: HIGH -- keychain headless issue flagged as known blocker in STATE.md, API gaps identified from code review
- API changes: HIGH -- Station model and endpoints reviewed, specific gaps documented

**Research date:** 2026-02-07
**Valid until:** 2026-03-07 (stable domain, Rust crypto crates change slowly)
