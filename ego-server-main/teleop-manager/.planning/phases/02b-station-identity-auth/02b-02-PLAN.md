---
phase: 02b-station-identity-auth
plan: 02
type: execute
wave: 1
depends_on: []
files_modified:
  - station/src-tauri/Cargo.toml
  - station/src-tauri/src/identity/mod.rs
  - station/src-tauri/src/identity/keypair.rs
  - station/src-tauri/src/identity/fingerprint.rs
  - station/src-tauri/src/identity/storage.rs
  - station/src-tauri/src/identity/config.rs
autonomous: true

must_haves:
  truths:
    - "Ed25519 keypair can be generated and serialized to/from bytes"
    - "Hardware fingerprint is a stable SHA-256 hex string from machine-id + MAC"
    - "Private key can be stored in OS keychain and retrieved"
    - "When keychain is unavailable, private key is stored in AES-256-GCM encrypted file"
    - "Identity config (API URL, station ID, station name) persists in app data directory"
  artifacts:
    - path: "station/src-tauri/src/identity/keypair.rs"
      provides: "Ed25519 keypair generation, signing, serialization"
      min_lines: 40
    - path: "station/src-tauri/src/identity/fingerprint.rs"
      provides: "Hardware fingerprint computation"
      min_lines: 20
    - path: "station/src-tauri/src/identity/storage.rs"
      provides: "Keychain + AES fallback for private key storage"
      min_lines: 60
    - path: "station/src-tauri/src/identity/config.rs"
      provides: "Station identity config file persistence"
      min_lines: 30
    - path: "station/src-tauri/src/identity/mod.rs"
      provides: "Module exports"
  key_links:
    - from: "station/src-tauri/src/identity/storage.rs"
      to: "station/src-tauri/src/identity/fingerprint.rs"
      via: "AES fallback derives key from fingerprint hash"
      pattern: "compute_hardware_fingerprint|fingerprint_hash"
    - from: "station/src-tauri/src/identity/storage.rs"
      to: "station/src-tauri/src/identity/keypair.rs"
      via: "Stores/loads SigningKey bytes"
      pattern: "SigningKey|signing_key|to_bytes|from_bytes"
---

<objective>
Create the Rust identity module that handles Ed25519 keypair generation, hardware fingerprint computation, and secure private key storage (OS keychain with AES-256-GCM encrypted file fallback for headless Linux).

Purpose: This is the cryptographic foundation for station identity. Every subsequent auth operation (registration, API signing, operator login) depends on having a keypair and fingerprint.
Output: `station/src-tauri/src/identity/` module with keypair, fingerprint, storage, and config submodules.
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
@station/src-tauri/Cargo.toml
@station/src-tauri/src/lib.rs
@station/src-tauri/src/error.rs
</context>

<tasks>

<task type="auto">
  <name>Task 1: Add Rust dependencies and create keypair + fingerprint modules</name>
  <files>
    station/src-tauri/Cargo.toml
    station/src-tauri/src/identity/mod.rs
    station/src-tauri/src/identity/keypair.rs
    station/src-tauri/src/identity/fingerprint.rs
  </files>
  <action>
1. Add dependencies to `station/src-tauri/Cargo.toml`:
   ```toml
   ed25519-dalek = { version = "2.1", features = ["rand_core"] }
   keyring = { version = "3.6", features = ["linux-native-sync-persistent"] }
   reqwest = { version = "0.12", features = ["json", "rustls-tls"], default-features = false }
   reqwest-middleware = "0.4"
   sha2 = "0.10"
   aes-gcm = "0.10"
   base64 = "0.22"
   rand = "0.8"
   mac_address = "1"
   machine-uid = "0.5"
   ```
   Note: Use reqwest directly (not tauri-plugin-http re-export) to avoid version mismatch with reqwest-middleware per RESEARCH.md open question #3. Use rustls-tls to avoid OpenSSL dependency.

2. Create `station/src-tauri/src/identity/mod.rs`:
   ```rust
   pub mod keypair;
   pub mod fingerprint;
   pub mod storage;
   pub mod config;

   pub use keypair::StationKeypair;
   pub use fingerprint::compute_hardware_fingerprint;
   pub use storage::{store_signing_key, load_signing_key};
   pub use config::IdentityConfig;
   ```

3. Create `station/src-tauri/src/identity/keypair.rs`:
   - `StationKeypair` struct wrapping `ed25519_dalek::SigningKey`
   - `StationKeypair::generate()` -- creates new keypair using `OsRng`
   - `StationKeypair::from_bytes(bytes: &[u8; 32])` -- reconstruct from stored key
   - `StationKeypair::public_key_base64(&self) -> String` -- base64-encoded public key for API registration
   - `StationKeypair::sign(&self, message: &[u8]) -> String` -- signs message, returns base64-encoded signature
   - `StationKeypair::private_key_bytes(&self) -> [u8; 32]` -- for storage
   - Use `base64::engine::general_purpose::STANDARD` for encoding (not the deprecated encode/decode functions per RESEARCH.md state-of-art notes)
   - Use `ed25519_dalek::SigningKey` (not deprecated `Keypair` from v1)

4. Create `station/src-tauri/src/identity/fingerprint.rs`:
   - `compute_hardware_fingerprint() -> Result<String, IdentityError>` -- returns hex-encoded SHA-256
   - Hash composition: SHA-256 of `machine_uid::get()` + primary non-virtual MAC address
   - Use `mac_address::get_mac_address()` for MAC (per RESEARCH.md discretion recommendation)
   - Skip disk serial (requires libudev, may not be available, per RESEARCH.md)
   - Handle missing machine-id gracefully (fallback to "unknown" string)
   - Handle missing MAC gracefully (skip if unavailable)
   - Return hex string (lowercase, 64 chars) via `format!("{:x}", hasher.finalize())`

5. Add `mod identity;` to `station/src-tauri/src/lib.rs` (just the module declaration, no wiring yet).

6. Define `IdentityError` in a suitable location (either in identity/mod.rs or extend existing error.rs). Use `thiserror` derive macro to define variants:
   - `KeyGeneration(String)`
   - `KeyStorage(String)`
   - `KeyLoad(String)`
   - `Fingerprint(String)`
   - `Config(String)`
   - `Encryption(String)`
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station/src-tauri && cargo check` -- compiles without errors.
  </verify>
  <done>identity/keypair.rs generates Ed25519 keypairs with base64 public key export and message signing. identity/fingerprint.rs computes stable SHA-256 hardware fingerprint. Both compile cleanly.</done>
</task>

<task type="auto">
  <name>Task 2: Create storage module (keychain + AES fallback) and config module</name>
  <files>
    station/src-tauri/src/identity/storage.rs
    station/src-tauri/src/identity/config.rs
  </files>
  <action>
1. Create `station/src-tauri/src/identity/storage.rs`:
   - Constants: `SERVICE = "com.mateoclean.teleop-station"`, `USER = "station-signing-key"`
   - `store_signing_key(key_bytes: &[u8; 32], app_data_dir: &Path) -> Result<(), IdentityError>`:
     a. Try OS keychain via `keyring::Entry::new(SERVICE, USER)` then `entry.set_secret(key_bytes)`
     b. On success: log info and return Ok
     c. On any error: log warning "Keychain unavailable: {e}, falling back to encrypted file"
     d. Call `fallback_store_encrypted(key_bytes, app_data_dir)`
   - `load_signing_key(app_data_dir: &Path) -> Result<[u8; 32], IdentityError>`:
     a. Try OS keychain via `keyring::Entry::new(SERVICE, USER)` then `entry.get_secret()`
     b. If secret found and is 32 bytes: return it
     c. On error or wrong length: try `fallback_load_encrypted(app_data_dir)`
   - `fallback_store_encrypted(key_bytes: &[u8; 32], app_data_dir: &Path) -> Result<(), IdentityError>`:
     a. Compute hardware fingerprint via `compute_hardware_fingerprint()`
     b. SHA-256 hash the fingerprint string to get a 32-byte AES key
     c. Generate random 96-bit nonce via `Aes256Gcm::generate_nonce(&mut OsRng)`
     d. Encrypt key_bytes with AES-256-GCM
     e. Write `nonce || ciphertext` to `{app_data_dir}/identity/key.enc`
     f. Create parent directory if needed (`std::fs::create_dir_all`)
   - `fallback_load_encrypted(app_data_dir: &Path) -> Result<[u8; 32], IdentityError>`:
     a. Read `{app_data_dir}/identity/key.enc`
     b. Compute fingerprint, derive AES key
     c. Split first 12 bytes as nonce, rest as ciphertext
     d. Decrypt and return 32-byte key
   - Per user decision: AES-encrypted file with key derived from hardware fingerprint, no user passphrase needed.
   - `has_stored_key(app_data_dir: &Path) -> bool`:
     a. Check keychain first, then check if key.enc file exists
     b. Used to determine if this is first launch

2. Create `station/src-tauri/src/identity/config.rs`:
   - `IdentityConfig` struct (Serialize + Deserialize):
     ```rust
     pub struct IdentityConfig {
         pub api_url: String,
         pub station_id: String,
         pub station_name: String,
         pub fingerprint: String,
         pub public_key_base64: String,
     }
     ```
   - `IdentityConfig::load(app_data_dir: &Path) -> Result<Option<IdentityConfig>, IdentityError>`:
     Read from `{app_data_dir}/identity/config.json`. Return None if file doesn't exist.
   - `IdentityConfig::save(&self, app_data_dir: &Path) -> Result<(), IdentityError>`:
     Write to `{app_data_dir}/identity/config.json` with `serde_json::to_string_pretty`.
   - Per discretion: API URL comes from `TELEOP_API_URL` env var with wizard input as fallback. Store in config for subsequent launches.
   - `IdentityConfig::api_url_from_env() -> Option<String>`:
     Read `TELEOP_API_URL` env var.
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/station/src-tauri && cargo check` -- compiles without errors.
    Run `cargo test` if any unit tests were added -- all pass.
  </verify>
  <done>storage.rs implements keychain storage with AES-256-GCM encrypted file fallback. config.rs persists station identity configuration. Both handle missing/corrupt data gracefully. Full identity module compiles.</done>
</task>

</tasks>

<verification>
- `cargo check` passes in station/src-tauri
- identity/ module has 4 submodules: keypair, fingerprint, storage, config
- StationKeypair can generate, export, and sign
- Fingerprint returns 64-char hex SHA-256
- Storage tries keychain, falls back to AES file
- Config loads/saves to app_data_dir/identity/config.json
</verification>

<success_criteria>
- Ed25519 keypair generation works via ed25519-dalek 2.x SigningKey API
- Hardware fingerprint is SHA-256 of machine-id + MAC address (stable across reboots)
- Private key storage: keychain primary, AES-256-GCM encrypted file fallback
- Identity config (api_url, station_id, station_name, fingerprint, public_key) persists to JSON
- All new Rust code compiles cleanly with cargo check
</success_criteria>

<output>
After completion, create `.planning/phases/02b-station-identity-auth/02b-02-SUMMARY.md`
</output>
