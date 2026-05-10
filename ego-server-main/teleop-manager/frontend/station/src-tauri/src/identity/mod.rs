//! Station identity module.
//!
//! Handles Ed25519 keypair generation, hardware fingerprint computation,
//! secure private key storage (OS keychain with AES-256-GCM file fallback),
//! and identity configuration persistence.

pub mod config;
pub mod fingerprint;
pub mod keypair;
pub mod storage;

pub use config::IdentityConfig;
pub use fingerprint::compute_hardware_fingerprint;
pub use keypair::StationKeypair;
pub use storage::{has_stored_key, load_signing_key, store_signing_key};

/// Errors that can occur during identity operations.
#[derive(Debug, thiserror::Error)]
pub enum IdentityError {
    /// Failed to generate a keypair.
    #[error("Key generation failed: {0}")]
    KeyGeneration(String),

    /// Failed to store a key in keychain or fallback.
    #[error("Key storage failed: {0}")]
    KeyStorage(String),

    /// Failed to load a key from keychain or fallback.
    #[error("Key load failed: {0}")]
    KeyLoad(String),

    /// Failed to compute hardware fingerprint.
    #[error("Fingerprint computation failed: {0}")]
    Fingerprint(String),

    /// Failed to read/write identity config.
    #[error("Config error: {0}")]
    Config(String),

    /// AES encryption/decryption failure.
    #[error("Encryption error: {0}")]
    Encryption(String),
}
