//! Hardware fingerprint computation.

use sha2::{Digest, Sha256};

use super::IdentityError;

/// Compute a hardware fingerprint for this machine.
pub fn compute_hardware_fingerprint() -> Result<String, IdentityError> {
    let mut hasher = Sha256::new();

    let machine_id = machine_uid::get().unwrap_or_else(|_| "unknown".to_string());
    hasher.update(machine_id.as_bytes());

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
