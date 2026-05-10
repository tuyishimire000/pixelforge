//! Hardware fingerprint computation.
//!
//! Produces a stable SHA-256 hash derived from machine-id and the primary
//! MAC address.  The result is a lowercase 64-character hex string that
//! remains constant across reboots on the same hardware.

use sha2::{Digest, Sha256};

use super::IdentityError;

/// Compute a hardware fingerprint for this machine.
///
/// The fingerprint is the hex-encoded SHA-256 of:
///   - `/etc/machine-id` (via `machine_uid::get()`, falls back to `"unknown"`)
///   - Primary non-virtual NIC MAC address (skipped if unavailable)
///
/// Returns a lowercase 64-character hex string.
pub fn compute_hardware_fingerprint() -> Result<String, IdentityError> {
    let mut hasher = Sha256::new();

    // 1. Machine ID
    let machine_id = machine_uid::get().unwrap_or_else(|_| "unknown".to_string());
    hasher.update(machine_id.as_bytes());

    // 2. Primary MAC address
    match mac_address::get_mac_address() {
        Ok(Some(addr)) => {
            hasher.update(addr.bytes());
        }
        Ok(None) => {
            log::warn!("No MAC address found; fingerprint will rely on machine-id only");
        }
        Err(e) => {
            log::warn!("Failed to read MAC address: {e}; fingerprint will rely on machine-id only");
        }
    }

    let result = hasher.finalize();
    Ok(format!("{:x}", result))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fingerprint_is_64_hex_chars() {
        let fp = compute_hardware_fingerprint().unwrap();
        assert_eq!(fp.len(), 64, "SHA-256 hex digest must be 64 characters");
        assert!(
            fp.chars().all(|c| c.is_ascii_hexdigit()),
            "fingerprint must be hex"
        );
    }

    #[test]
    fn fingerprint_is_stable() {
        let fp1 = compute_hardware_fingerprint().unwrap();
        let fp2 = compute_hardware_fingerprint().unwrap();
        assert_eq!(fp1, fp2, "fingerprint must be deterministic");
    }
}
