//! Auto-provisioned storage credentials from the central API.

use serde::{Deserialize, Serialize};

/// R2 storage credentials provisioned by the central API.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct StorageCredentials {
    pub endpoint: String,
    pub access_key: String,
    pub secret_key: String,
    pub bucket: String,
    pub region: String,
}
