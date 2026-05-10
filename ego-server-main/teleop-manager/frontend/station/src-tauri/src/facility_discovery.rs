//! Facility auto-discovery via mDNS and enrollment flow.
//!
//! Discovers `_teleop-facility._tcp.local` services on the LAN,
//! fetches facility info, and handles station enrollment to obtain
//! per-station MinIO credentials.

use base64::Engine;
use ed25519_dalek::Signer;
use serde::{Deserialize, Serialize};
use std::time::Duration;

use crate::error::CommandError;

const SERVICE_TYPE: &str = "_teleop-facility._tcp.local.";
const DISCOVERY_TIMEOUT: Duration = Duration::from_secs(3);

/// Shared HTTP client — reuses connection pool across all facility API calls.
fn http_client() -> &'static reqwest::Client {
    static CLIENT: std::sync::OnceLock<reqwest::Client> = std::sync::OnceLock::new();
    CLIENT.get_or_init(reqwest::Client::new)
}

// ── Types ──

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DiscoveredFacility {
    pub facility_id: String,
    pub facility_name: String,
    pub api_url: String,
    pub version: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FacilityInfo {
    pub facility_id: String,
    pub facility_name: String,
    pub version: String,
    pub minio_endpoint: String,
    pub bucket: String,
    pub region: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EnrollmentResult {
    pub station_id: String,
    pub minio_endpoint: String,
    pub access_key: String,
    pub secret_key: String,
    pub bucket: String,
    pub region: String,
    pub credential_expires_at: String,
    pub facility_id: String,
    pub facility_name: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CredentialRefreshResult {
    pub access_key: String,
    pub secret_key: String,
    pub credential_expires_at: String,
}

/// Persisted facility enrollment state.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FacilityConfig {
    /// Facility API URL (e.g. `http://10.0.1.5:8100`).
    pub api_url: String,
    /// Facility ID returned during enrollment.
    pub facility_id: String,
    /// Facility name.
    pub facility_name: String,
    /// Station ID assigned by the facility.
    pub station_id: String,
    /// When credentials expire (ISO-8601).
    pub credential_expires_at: String,
}

impl FacilityConfig {
    pub fn load(app_data_dir: &std::path::Path) -> Result<Option<Self>, CommandError> {
        let path = app_data_dir.join("facility").join("config.json");
        if !path.exists() {
            return Ok(None);
        }
        let contents = std::fs::read_to_string(&path).map_err(|e| CommandError {
            code: "CONFIG_ERROR".to_string(),
            message: format!("Failed to read facility config: {e}"),
        })?;
        let config: Self = serde_json::from_str(&contents).map_err(|e| CommandError {
            code: "CONFIG_ERROR".to_string(),
            message: format!("Failed to parse facility config: {e}"),
        })?;
        Ok(Some(config))
    }

    pub fn save(&self, app_data_dir: &std::path::Path) -> Result<(), CommandError> {
        let dir = app_data_dir.join("facility");
        std::fs::create_dir_all(&dir).map_err(|e| CommandError {
            code: "CONFIG_ERROR".to_string(),
            message: format!("Failed to create facility dir: {e}"),
        })?;
        let path = dir.join("config.json");
        let json = serde_json::to_string_pretty(self).map_err(|e| CommandError {
            code: "CONFIG_ERROR".to_string(),
            message: format!("Failed to serialize facility config: {e}"),
        })?;
        std::fs::write(&path, json).map_err(|e| CommandError {
            code: "CONFIG_ERROR".to_string(),
            message: format!("Failed to write facility config: {e}"),
        })?;
        log::info!("Facility config saved to {}", path.display());
        Ok(())
    }
}

// ── mDNS Discovery ──

/// Browse for facility services on the LAN via mDNS.
///
/// Returns discovered facilities within the timeout period (default 3s).
pub async fn discover_facilities() -> Result<Vec<DiscoveredFacility>, CommandError> {
    // mDNS browsing is blocking — run on a blocking thread
    tokio::task::spawn_blocking(|| {
        let mdns = mdns_sd::ServiceDaemon::new().map_err(|e| CommandError {
            code: "MDNS_ERROR".to_string(),
            message: format!("Failed to create mDNS daemon: {e}"),
        })?;

        let receiver = mdns.browse(SERVICE_TYPE).map_err(|e| CommandError {
            code: "MDNS_ERROR".to_string(),
            message: format!("Failed to browse mDNS: {e}"),
        })?;

        let mut facilities = Vec::new();
        let deadline = std::time::Instant::now() + DISCOVERY_TIMEOUT;

        while std::time::Instant::now() < deadline {
            let remaining = deadline.saturating_duration_since(std::time::Instant::now());
            match receiver.recv_timeout(remaining) {
                Ok(mdns_sd::ServiceEvent::ServiceResolved(info)) => {
                    let ip = info
                        .get_addresses_v4()
                        .iter()
                        .next()
                        .map(|a| a.to_string())
                        .unwrap_or_default();

                    if ip.is_empty() {
                        continue;
                    }

                    let port = info.get_port();
                    let props = info.get_properties();

                    let facility_id = match props.get_property_val_str("facility_id") {
                        Some(id) if !id.is_empty() => id.to_string(),
                        _ => {
                            log::warn!(
                                "Skipping mDNS service with missing facility_id: {}",
                                info.get_fullname()
                            );
                            continue;
                        }
                    };
                    let facility_name = props
                        .get_property_val_str("facility_name")
                        .unwrap_or("Unknown Facility")
                        .to_string();
                    let version = props
                        .get_property_val_str("version")
                        .unwrap_or("1.0.0")
                        .to_string();

                    let api_url = format!("http://{}:{}", ip, port);

                    facilities.push(DiscoveredFacility {
                        facility_id,
                        facility_name,
                        api_url,
                        version,
                    });
                }
                Ok(_) => {} // Ignore other events
                Err(_) => break, // Timeout or disconnected
            }
        }

        mdns.shutdown().ok();

        log::info!("mDNS discovery found {} facilities", facilities.len());
        Ok(facilities)
    })
    .await
    .map_err(|e| CommandError {
        code: "MDNS_ERROR".to_string(),
        message: format!("Discovery task failed: {e}"),
    })?
}

// ── Facility API Client ──

/// Fetch facility info from a known URL.
pub async fn fetch_facility_info(api_url: &str) -> Result<FacilityInfo, CommandError> {
    let url = format!("{}/facility/info", api_url.trim_end_matches('/'));
    let resp = http_client()
        .get(&url)
        .timeout(Duration::from_secs(5))
        .send()
        .await
        .map_err(|e| CommandError {
            code: "NETWORK_ERROR".to_string(),
            message: format!("Failed to reach facility at {url}: {e}"),
        })?;

    if !resp.status().is_success() {
        return Err(CommandError {
            code: "FACILITY_ERROR".to_string(),
            message: format!("Facility returned status {}", resp.status()),
        });
    }

    resp.json::<FacilityInfo>().await.map_err(|e| CommandError {
        code: "PARSE_ERROR".to_string(),
        message: format!("Failed to parse facility info: {e}"),
    })
}

/// Enroll this station with the facility.
///
/// Sends the station's Ed25519 public key and enrollment token,
/// receives per-station MinIO credentials.
pub async fn enroll_with_facility(
    api_url: &str,
    enrollment_token: &str,
    station_name: &str,
    public_key_b64: &str,
    hardware_fingerprint: &str,
    station_type: &str,
) -> Result<EnrollmentResult, CommandError> {
    let url = format!("{}/facility/enroll", api_url.trim_end_matches('/'));

    let body = serde_json::json!({
        "enrollment_token": enrollment_token,
        "station_name": station_name,
        "public_key_ed25519": public_key_b64,
        "hardware_fingerprint": hardware_fingerprint,
        "station_type": station_type,
    });

    let resp = http_client()
        .post(&url)
        .json(&body)
        .timeout(Duration::from_secs(10))
        .send()
        .await
        .map_err(|e| CommandError {
            code: "NETWORK_ERROR".to_string(),
            message: format!("Enrollment request failed: {e}"),
        })?;

    if !resp.status().is_success() {
        let status = resp.status();
        let body_text = resp.text().await.unwrap_or_default();
        return Err(CommandError {
            code: "ENROLLMENT_ERROR".to_string(),
            message: format!("Enrollment failed ({}): {}", status, body_text),
        });
    }

    resp.json::<EnrollmentResult>()
        .await
        .map_err(|e| CommandError {
            code: "PARSE_ERROR".to_string(),
            message: format!("Failed to parse enrollment response: {e}"),
        })
}

/// Refresh credentials with the facility API.
///
/// Signs the request body with the station's Ed25519 key for auth.
pub async fn refresh_facility_credentials(
    api_url: &str,
    station_id: &str,
    signing_key: &ed25519_dalek::SigningKey,
) -> Result<CredentialRefreshResult, CommandError> {
    let url = format!(
        "{}/facility/credentials/refresh",
        api_url.trim_end_matches('/')
    );

    let body = serde_json::json!({ "station_id": station_id });
    let body_bytes = serde_json::to_vec(&body).map_err(|e| CommandError {
        code: "SERIALIZATION_ERROR".to_string(),
        message: format!("Failed to serialize refresh body: {e}"),
    })?;

    // Sign the body
    let signature = signing_key.sign(&body_bytes);
    let sig_b64 = base64::engine::general_purpose::STANDARD.encode(signature.to_bytes());

    let resp = http_client()
        .post(&url)
        .header("X-Station-ID", station_id)
        .header("X-Station-Signature", sig_b64)
        .json(&body)
        .timeout(Duration::from_secs(10))
        .send()
        .await
        .map_err(|e| CommandError {
            code: "NETWORK_ERROR".to_string(),
            message: format!("Credential refresh failed: {e}"),
        })?;

    if !resp.status().is_success() {
        let status = resp.status();
        let body_text = resp.text().await.unwrap_or_default();
        return Err(CommandError {
            code: "CREDENTIAL_ERROR".to_string(),
            message: format!("Credential refresh failed ({}): {}", status, body_text),
        });
    }

    resp.json::<CredentialRefreshResult>()
        .await
        .map_err(|e| CommandError {
            code: "PARSE_ERROR".to_string(),
            message: format!("Failed to parse credential response: {e}"),
        })
}
