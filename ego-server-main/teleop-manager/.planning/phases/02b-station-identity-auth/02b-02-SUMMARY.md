---
phase: 02b-station-identity-auth
plan: 02
subsystem: auth
tags: [ed25519, keyring, aes-gcm, hardware-fingerprint, rust, identity, cryptography]

# Dependency graph
requires:
  - phase: 02a-station-core-shell
    provides: Tauri app structure, lib.rs module system, error.rs pattern
provides:
  - Ed25519 keypair generation, signing, and base64 export (StationKeypair)
  - Hardware fingerprint computation (SHA-256 of machine-id + MAC)
  - Secure private key storage (OS keychain with AES-256-GCM file fallback)
  - Identity config persistence (api_url, station_id, station_name, fingerprint, public_key)
  - IdentityError type for all identity operations
affects: [02b-03, 02b-04, 02b-05, api-client, setup-wizard]

# Tech tracking
tech-stack:
  added: [ed25519-dalek 2.x, keyring 3.6, aes-gcm 0.10, sha2 0.10, base64 0.22, rand 0.8, mac_address 1, machine-uid 0.5, reqwest 0.12, reqwest-middleware 0.4, tempfile 3 (dev)]
  patterns: [keychain-with-fallback, fingerprint-derived-aes-key, identity-module-structure]

key-files:
  created:
    - station/src-tauri/src/identity/mod.rs
    - station/src-tauri/src/identity/keypair.rs
    - station/src-tauri/src/identity/fingerprint.rs
    - station/src-tauri/src/identity/storage.rs
    - station/src-tauri/src/identity/config.rs
  modified:
    - station/src-tauri/Cargo.toml
    - station/src-tauri/src/lib.rs

key-decisions:
  - "IdentityError defined in identity/mod.rs (not error.rs) to keep identity module self-contained"
  - "AES key derived from SHA-256 of hardware fingerprint string (no user passphrase per user decision)"
  - "reqwest added directly (not tauri-plugin-http re-export) per RESEARCH.md open question #3"
  - "tempfile added as dev-dependency for storage and config unit tests"

patterns-established:
  - "Keychain-with-fallback: try keyring Entry first, on any error fall back to AES-256-GCM encrypted file"
  - "Identity module structure: mod.rs re-exports, submodules for keypair/fingerprint/storage/config"
  - "Hardware fingerprint: SHA-256 of machine_uid::get() + mac_address::get_mac_address(), graceful degradation on missing components"

# Metrics
duration: 4min
completed: 2026-02-07
---

# Phase 02b Plan 02: Station Identity Module Summary

**Ed25519 keypair + hardware fingerprint + keychain/AES storage + JSON config persistence in Rust identity module**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-07T23:19:30Z
- **Completed:** 2026-02-07T23:23:51Z
- **Tasks:** 2
- **Files modified:** 7

## Accomplishments
- Ed25519 keypair generation, signing, serialization via ed25519-dalek 2.x with 4 unit tests
- Hardware fingerprint (SHA-256 of machine-id + MAC) stable across reboots with 2 unit tests
- Keychain storage with AES-256-GCM encrypted file fallback (fingerprint-derived key) with 3 unit tests
- Identity config JSON persistence with env var support and 4 unit tests
- 13 total unit tests all passing

## Task Commits

Each task was committed atomically:

1. **Task 1: Add Rust dependencies and create keypair + fingerprint modules** - `2bc038a` (feat)
2. **Task 2: Create storage module (keychain + AES fallback) and config module** - `1f0be0b` (feat)

## Files Created/Modified
- `station/src-tauri/src/identity/mod.rs` - Module exports, IdentityError enum with 6 variants
- `station/src-tauri/src/identity/keypair.rs` - StationKeypair: generate, from_bytes, sign, public_key_base64, private_key_bytes
- `station/src-tauri/src/identity/fingerprint.rs` - compute_hardware_fingerprint() returning 64-char hex SHA-256
- `station/src-tauri/src/identity/storage.rs` - store/load/has_stored_key with keychain primary, AES-GCM file fallback
- `station/src-tauri/src/identity/config.rs` - IdentityConfig: load/save JSON, api_url_from_env()
- `station/src-tauri/Cargo.toml` - 10 new dependencies + tempfile dev-dependency
- `station/src-tauri/src/lib.rs` - Added `mod identity;` declaration

## Decisions Made
- IdentityError defined in identity/mod.rs (self-contained module) rather than extending error.rs
- AES encryption key derived from SHA-256 of hardware fingerprint string (no passphrase, per user decision)
- reqwest added as direct dependency (not tauri-plugin-http re-export) to avoid version mismatch with reqwest-middleware
- tempfile added as dev-dependency for file-based storage/config tests

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- Identity module ready for API client (02b-03) to use StationKeypair for request signing
- Storage ready for setup wizard to persist keypair after generation
- Config ready for registration flow to save station_id and api_url after API registration
- Keyring headless fallback validated via unit tests (AES roundtrip test confirms file-based path works)

## Self-Check: PASSED

---
*Phase: 02b-station-identity-auth*
*Completed: 2026-02-07*
