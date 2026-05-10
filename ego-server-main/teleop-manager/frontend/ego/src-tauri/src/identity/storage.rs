//! Secure private key storage: OS keychain with AES-256-GCM encrypted file fallback.

use std::path::Path;

use aes_gcm::aead::{Aead, AeadCore, KeyInit, OsRng};
use aes_gcm::{Aes256Gcm, Key, Nonce};
use sha2::{Digest, Sha256};

use super::fingerprint::compute_hardware_fingerprint;
use super::IdentityError;

const SERVICE: &str = "com.verlet.ego-recorder";
const LEGACY_USER: &str = "ego-signing-key";

fn keyring_user(app_data_dir: &Path) -> String {
    let canonical = app_data_dir
        .canonicalize()
        .unwrap_or_else(|_| app_data_dir.to_path_buf());
    let hash = Sha256::digest(canonical.to_string_lossy().as_bytes());
    let hex: String = hash[..8].iter().map(|b| format!("{b:02x}")).collect();
    format!("ego-key-{hex}")
}

pub fn store_signing_key(key_bytes: &[u8; 32], app_data_dir: &Path) -> Result<(), IdentityError> {
    let user = keyring_user(app_data_dir);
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

    // 2. Try encrypted file
    if let Ok(key) = fallback_load_encrypted(app_data_dir) {
        if let Ok(entry) = keyring::Entry::new(SERVICE, &user) {
            let _ = entry.set_secret(&key);
            log::info!("Migrated key from encrypted file to profile-scoped keychain");
        }
        return Ok(key);
    }

    // 3. Try legacy global keychain entry
    if let Ok(entry) = keyring::Entry::new(SERVICE, LEGACY_USER) {
        if let Ok(secret) = entry.get_secret() {
            if secret.len() == 32 {
                let mut bytes = [0u8; 32];
                bytes.copy_from_slice(&secret);
                log::info!("Found key in legacy keychain entry, migrating to profile-scoped entry");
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

pub fn has_stored_key(app_data_dir: &Path) -> bool {
    let user = keyring_user(app_data_dir);

    if let Ok(entry) = keyring::Entry::new(SERVICE, &user) {
        if let Ok(secret) = entry.get_secret() {
            if secret.len() == 32 {
                return true;
            }
        }
    }

    let key_file = app_data_dir.join("identity").join("key.enc");
    if key_file.exists() {
        return true;
    }

    if let Ok(entry) = keyring::Entry::new(SERVICE, LEGACY_USER) {
        if let Ok(secret) = entry.get_secret() {
            if secret.len() == 32 {
                return true;
            }
        }
    }

    false
}

fn derive_aes_key_from_fingerprint(fingerprint: &str) -> [u8; 32] {
    let hash = Sha256::digest(fingerprint.as_bytes());
    let mut key = [0u8; 32];
    key.copy_from_slice(&hash);
    key
}

fn fallback_store_encrypted(key_bytes: &[u8; 32], app_data_dir: &Path) -> Result<(), IdentityError> {
    let fingerprint = compute_hardware_fingerprint()?;
    let aes_key_bytes = derive_aes_key_from_fingerprint(&fingerprint);
    let aes_key = Key::<Aes256Gcm>::from_slice(&aes_key_bytes);
    let cipher = Aes256Gcm::new(aes_key);
    let nonce = Aes256Gcm::generate_nonce(&mut OsRng);

    let ciphertext = cipher
        .encrypt(&nonce, key_bytes.as_slice())
        .map_err(|e| IdentityError::Encryption(format!("AES encrypt failed: {e}")))?;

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

fn fallback_load_encrypted(app_data_dir: &Path) -> Result<[u8; 32], IdentityError> {
    let key_file = app_data_dir.join("identity").join("key.enc");
    let data = std::fs::read(&key_file)
        .map_err(|e| IdentityError::KeyLoad(format!("Failed to read key file: {e}")))?;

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
