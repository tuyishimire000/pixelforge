//! Auth state machine for ego recorder.

use serde::Serialize;

#[derive(Debug, Clone)]
pub enum StationAuthState {
    Unregistered,
    PendingApproval {
        station_id: String,
        station_name: String,
        fingerprint: String,
    },
    Registered {
        station_id: String,
        station_name: String,
        fingerprint: String,
    },
    OperatorLoggedIn {
        station_id: String,
        station_name: String,
        fingerprint: String,
        operator_id: String,
        operator_name: String,
        operator_email: String,
    },
}

impl Default for StationAuthState {
    fn default() -> Self {
        Self::Unregistered
    }
}

impl StationAuthState {
    pub fn snapshot(&self) -> AuthStateSnapshot {
        match self {
            Self::Unregistered => AuthStateSnapshot::Unregistered,
            Self::PendingApproval {
                station_id,
                station_name,
                fingerprint,
            } => AuthStateSnapshot::PendingApproval {
                station_id: station_id.clone(),
                station_name: station_name.clone(),
                fingerprint: fingerprint.clone(),
            },
            Self::Registered {
                station_id,
                station_name,
                fingerprint,
            } => AuthStateSnapshot::Registered {
                station_id: station_id.clone(),
                station_name: station_name.clone(),
                fingerprint: fingerprint.clone(),
            },
            Self::OperatorLoggedIn {
                station_id,
                station_name,
                fingerprint,
                operator_id,
                operator_name,
                operator_email,
            } => AuthStateSnapshot::Active {
                station_id: station_id.clone(),
                station_name: station_name.clone(),
                fingerprint: fingerprint.clone(),
                operator_id: operator_id.clone(),
                operator_name: operator_name.clone(),
                operator_email: operator_email.clone(),
            },
        }
    }

    pub fn can_record(&self) -> bool {
        matches!(self, Self::OperatorLoggedIn { .. })
    }

    pub fn station_id(&self) -> Option<&str> {
        match self {
            Self::Unregistered => None,
            Self::PendingApproval { station_id, .. }
            | Self::Registered { station_id, .. }
            | Self::OperatorLoggedIn { station_id, .. } => Some(station_id),
        }
    }

    pub fn is_registered(&self) -> bool {
        matches!(
            self,
            Self::Registered { .. } | Self::OperatorLoggedIn { .. }
        )
    }
}

#[derive(Debug, Clone, Serialize)]
#[serde(tag = "status")]
pub enum AuthStateSnapshot {
    #[serde(rename = "unregistered")]
    Unregistered,

    #[serde(rename = "pending")]
    PendingApproval {
        station_id: String,
        station_name: String,
        fingerprint: String,
    },

    #[serde(rename = "registered")]
    Registered {
        station_id: String,
        station_name: String,
        fingerprint: String,
    },

    #[serde(rename = "active")]
    Active {
        station_id: String,
        station_name: String,
        fingerprint: String,
        operator_id: String,
        operator_name: String,
        operator_email: String,
    },
}
