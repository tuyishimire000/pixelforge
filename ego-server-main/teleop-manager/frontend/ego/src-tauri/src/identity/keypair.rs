//! Ed25519 keypair generation, serialization, and signing.

use base64::engine::general_purpose::STANDARD as BASE64;
use base64::Engine;
use ed25519_dalek::{Signature, Signer, SigningKey, VerifyingKey};
use rand::rngs::OsRng;

use super::IdentityError;

/// Wrapper around an Ed25519 signing key providing station identity operations.
pub struct StationKeypair {
    signing_key: SigningKey,
}

impl StationKeypair {
    /// Generate a new random Ed25519 keypair using the OS CSPRNG.
    pub fn generate() -> Self {
        let signing_key = SigningKey::generate(&mut OsRng);
        Self { signing_key }
    }

    /// Reconstruct a keypair from stored private key bytes.
    pub fn from_bytes(bytes: &[u8; 32]) -> Result<Self, IdentityError> {
        let signing_key = SigningKey::from_bytes(bytes);
        Ok(Self { signing_key })
    }

    /// Return the public verifying key.
    pub fn verifying_key(&self) -> VerifyingKey {
        self.signing_key.verifying_key()
    }

    /// Return the public key as a base64-encoded string (for API registration).
    pub fn public_key_base64(&self) -> String {
        let vk = self.signing_key.verifying_key();
        BASE64.encode(vk.to_bytes())
    }

    /// Sign an arbitrary message and return the signature as base64.
    pub fn sign(&self, message: &[u8]) -> String {
        let sig: Signature = self.signing_key.sign(message);
        BASE64.encode(sig.to_bytes())
    }

    /// Return the raw 32-byte private key for secure storage.
    pub fn private_key_bytes(&self) -> [u8; 32] {
        self.signing_key.to_bytes()
    }

    /// Return a clone of the inner Ed25519 signing key.
    pub fn signing_key(&self) -> SigningKey {
        self.signing_key.clone()
    }
}
