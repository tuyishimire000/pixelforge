//! Ego recorder identity module.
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
    #[error("Key generation failed: {0}")]
    KeyGeneration(String),

    #[error("Key storage failed: {0}")]
    KeyStorage(String),

    #[error("Key load failed: {0}")]
    KeyLoad(String),

    #[error("Fingerprint computation failed: {0}")]
    Fingerprint(String),

    #[error("Config error: {0}")]
    Config(String),

    #[error("Encryption error: {0}")]
    Encryption(String),
}
