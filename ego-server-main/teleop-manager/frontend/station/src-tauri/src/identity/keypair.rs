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
    ///
    /// Used when constructing an [`ApiClient`] that needs its own copy of the
    /// signing key for request-signing middleware.
    pub fn signing_key(&self) -> SigningKey {
        self.signing_key.clone()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use base64::Engine;
    use ed25519_dalek::Verifier;

    #[test]
    fn generate_produces_valid_keypair() {
        let kp = StationKeypair::generate();
        let pub_b64 = kp.public_key_base64();
        // Ed25519 public key is 32 bytes -> 44 base64 chars (with padding)
        assert_eq!(pub_b64.len(), 44);
    }

    #[test]
    fn roundtrip_from_bytes() {
        let kp = StationKeypair::generate();
        let bytes = kp.private_key_bytes();
        let restored = StationKeypair::from_bytes(&bytes).unwrap();
        assert_eq!(kp.public_key_base64(), restored.public_key_base64());
    }

    #[test]
    fn sign_and_verify() {
        let kp = StationKeypair::generate();
        let message = b"test message for signing";
        let sig_b64 = kp.sign(message);

        // Decode signature and verify with public key
        let sig_bytes = BASE64.decode(&sig_b64).unwrap();
        let sig = Signature::from_slice(&sig_bytes).unwrap();
        let vk = kp.verifying_key();
        assert!(vk.verify(message, &sig).is_ok());
    }

    #[test]
    fn different_keypairs_produce_different_public_keys() {
        let kp1 = StationKeypair::generate();
        let kp2 = StationKeypair::generate();
        assert_ne!(kp1.public_key_base64(), kp2.public_key_base64());
    }
}
