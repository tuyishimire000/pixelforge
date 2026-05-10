//! Secure private key storage: OS keychain with AES-256-GCM encrypted file fallback.
//!
//! On GUI Linux (GNOME, KDE), uses the D-Bus secret service via the `keyring` crate.
//! On headless Linux (no display server), falls back to an AES-256-GCM encrypted file
//! where the encryption key is derived from the hardware fingerprint.

use std::path::Path;

use aes_gcm::aead::{Aead, AeadCore, KeyInit, OsRng};
use aes_gcm::{Aes256Gcm, Key, Nonce};
use sha2::{Digest, Sha256};

use super::fingerprint::compute_hardware_fingerprint;
use super::IdentityError;

/// Keyring service identifier for this application.
const SERVICE: &str = "com.verlet.teleop-station";
/// Legacy keyring user identifier (shared across all profiles — DO NOT use
/// for new stores). Kept only for migration in `load_signing_key`.
const LEGACY_USER: &str = "station-signing-key";

/// Derive a profile-specific keyring user name from the app data directory.
///
/// This ensures each profile (dev, production, etc.) gets its own keychain
/// entry instead of clobbering each other. The user name is a truncated
/// SHA-256 hex of the canonical path, prefixed for readability.
fn keyring_user(app_data_dir: &Path) -> String {
    let canonical = app_data_dir
        .canonicalize()
        .unwrap_or_else(|_| app_data_dir.to_path_buf());
    let hash = Sha256::digest(canonical.to_string_lossy().as_bytes());
    let hex: String = hash[..8].iter().map(|b| format!("{b:02x}")).collect();
    format!("station-key-{hex}")
}

/// Store a 32-byte Ed25519 signing key securely.
///
/// Tries the OS keychain first (profile-scoped entry); on any failure falls
/// back to an AES-256-GCM encrypted file at `{app_data_dir}/identity/key.enc`.
pub fn store_signing_key(key_bytes: &[u8; 32], app_data_dir: &Path) -> Result<(), IdentityError> {
    let user = keyring_user(app_data_dir);
    // Try OS keychain first
    match keyring::Entry::new(SERVICE, &user) {
        Ok(entry) => match entry.set_secret(key_bytes.as_slice()) {
            Ok(()) => {
                log::info!("Private key stored in OS keychain (user: {user})");
                return Ok(());
            }
            Err(e) => {
                log::warn!("Keychain unavailable: {e}, falling back to encrypted file");
            }
        },
        Err(e) => {
            log::warn!("Keychain unavailable: {e}, falling back to encrypted file");
        }
    }

    fallback_store_encrypted(key_bytes, app_data_dir)
}

/// Load a previously stored 32-byte Ed25519 signing key.
///
/// Checks the profile-scoped keychain entry first, then the legacy global
/// entry (for migration), then the encrypted file fallback. If found in the
/// legacy entry, migrates to the profile-scoped entry automatically.
pub fn load_signing_key(app_data_dir: &Path) -> Result<[u8; 32], IdentityError> {
    let user = keyring_user(app_data_dir);

    // 1. Try profile-scoped keychain entry
    if let Ok(entry) = keyring::Entry::new(SERVICE, &user) {
        if let Ok(secret) = entry.get_secret() {
            if secret.len() == 32 {
                let mut bytes = [0u8; 32];
                bytes.copy_from_slice(&secret);
                return Ok(bytes);
            }
            log::warn!(
                "Keychain returned {} bytes (expected 32), trying other sources",
                secret.len()
            );
        }
    }

    // 2. Try encrypted file (profile-specific by app_data_dir)
    if let Ok(key) = fallback_load_encrypted(app_data_dir) {
        // Migrate to profile-scoped keychain for next time
        if let Ok(entry) = keyring::Entry::new(SERVICE, &user) {
            let _ = entry.set_secret(&key);
            log::info!("Migrated key from encrypted file to profile-scoped keychain");
        }
        return Ok(key);
    }

    // 3. Try legacy global keychain entry (migration path)
    if let Ok(entry) = keyring::Entry::new(SERVICE, LEGACY_USER) {
        if let Ok(secret) = entry.get_secret() {
            if secret.len() == 32 {
                let mut bytes = [0u8; 32];
                bytes.copy_from_slice(&secret);
                log::info!("Found key in legacy keychain entry, migrating to profile-scoped entry");
                // Migrate: store in profile-scoped entry
                if let Ok(new_entry) = keyring::Entry::new(SERVICE, &user) {
                    let _ = new_entry.set_secret(&bytes);
                }
                return Ok(bytes);
            }
        }
    }

    Err(IdentityError::KeyLoad(
        "No signing key found in keychain or encrypted file".to_string(),
    ))
}

/// Check whether a signing key exists in keychain or on disk.
pub fn has_stored_key(app_data_dir: &Path) -> bool {
    let user = keyring_user(app_data_dir);

    // Check profile-scoped keychain
    if let Ok(entry) = keyring::Entry::new(SERVICE, &user) {
        if let Ok(secret) = entry.get_secret() {
            if secret.len() == 32 {
                return true;
            }
        }
    }

    // Check encrypted file
    let key_file = app_data_dir.join("identity").join("key.enc");
    if key_file.exists() {
        return true;
    }

    // Check legacy keychain
    if let Ok(entry) = keyring::Entry::new(SERVICE, LEGACY_USER) {
        if let Ok(secret) = entry.get_secret() {
            if secret.len() == 32 {
                return true;
            }
        }
    }

    false
}

// ---------------------------------------------------------------------------
// AES-256-GCM encrypted file fallback
// ---------------------------------------------------------------------------

/// Derive a 32-byte AES key from the hardware fingerprint string.
fn derive_aes_key_from_fingerprint(fingerprint: &str) -> [u8; 32] {
    let hash = Sha256::digest(fingerprint.as_bytes());
    let mut key = [0u8; 32];
    key.copy_from_slice(&hash);
    key
}

/// Store key bytes as an AES-256-GCM encrypted file.
///
/// The encryption key is derived from the hardware fingerprint (SHA-256 hash).
/// File format: `nonce (12 bytes) || ciphertext (32 + 16 bytes)`.
fn fallback_store_encrypted(key_bytes: &[u8; 32], app_data_dir: &Path) -> Result<(), IdentityError> {
    let fingerprint = compute_hardware_fingerprint()?;
    let aes_key_bytes = derive_aes_key_from_fingerprint(&fingerprint);
    let aes_key = Key::<Aes256Gcm>::from_slice(&aes_key_bytes);
    let cipher = Aes256Gcm::new(aes_key);
    let nonce = Aes256Gcm::generate_nonce(&mut OsRng);

    let ciphertext = cipher
        .encrypt(&nonce, key_bytes.as_slice())
        .map_err(|e| IdentityError::Encryption(format!("AES encrypt failed: {e}")))?;

    // Write nonce || ciphertext
    let identity_dir = app_data_dir.join("identity");
    std::fs::create_dir_all(&identity_dir)
        .map_err(|e| IdentityError::KeyStorage(format!("Failed to create identity dir: {e}")))?;

    let key_file = identity_dir.join("key.enc");
    let mut output = nonce.to_vec();
    output.extend_from_slice(&ciphertext);

    std::fs::write(&key_file, &output)
        .map_err(|e| IdentityError::KeyStorage(format!("Failed to write key file: {e}")))?;

    log::info!("Private key stored in encrypted file: {}", key_file.display());
    Ok(())
}

/// Load key bytes from an AES-256-GCM encrypted file.
fn fallback_load_encrypted(app_data_dir: &Path) -> Result<[u8; 32], IdentityError> {
    let key_file = app_data_dir.join("identity").join("key.enc");
    let data = std::fs::read(&key_file)
        .map_err(|e| IdentityError::KeyLoad(format!("Failed to read key file: {e}")))?;

    // Minimum size: 12 (nonce) + 32 (plaintext) + 16 (GCM tag) = 60
    if data.len() < 60 {
        return Err(IdentityError::KeyLoad(format!(
            "Key file too small ({} bytes, expected >= 60)",
            data.len()
        )));
    }

    let (nonce_bytes, ciphertext) = data.split_at(12);
    let nonce = Nonce::from_slice(nonce_bytes);

    let fingerprint = compute_hardware_fingerprint()?;
    let aes_key_bytes = derive_aes_key_from_fingerprint(&fingerprint);
    let aes_key = Key::<Aes256Gcm>::from_slice(&aes_key_bytes);
    let cipher = Aes256Gcm::new(aes_key);

    let plaintext = cipher
        .decrypt(nonce, ciphertext)
        .map_err(|e| IdentityError::Encryption(format!("AES decrypt failed: {e}")))?;

    if plaintext.len() != 32 {
        return Err(IdentityError::KeyLoad(format!(
            "Decrypted key is {} bytes (expected 32)",
            plaintext.len()
        )));
    }

    let mut key = [0u8; 32];
    key.copy_from_slice(&plaintext);
    Ok(key)
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    #[test]
    fn fallback_roundtrip() {
        let dir = TempDir::new().unwrap();
        let key: [u8; 32] = [42u8; 32];

        fallback_store_encrypted(&key, dir.path()).unwrap();
        let loaded = fallback_load_encrypted(dir.path()).unwrap();
        assert_eq!(key, loaded);
    }

    #[test]
    fn fallback_rejects_corrupted_file() {
        let dir = TempDir::new().unwrap();
        let identity_dir = dir.path().join("identity");
        std::fs::create_dir_all(&identity_dir).unwrap();
        std::fs::write(identity_dir.join("key.enc"), b"too short").unwrap();

        let result = fallback_load_encrypted(dir.path());
        assert!(result.is_err());
    }

    #[test]
    fn has_stored_key_detects_encrypted_file() {
        let dir = TempDir::new().unwrap();
        assert!(!has_stored_key(dir.path()));

        let key: [u8; 32] = [7u8; 32];
        fallback_store_encrypted(&key, dir.path()).unwrap();
        assert!(has_stored_key(dir.path()));
    }
}
