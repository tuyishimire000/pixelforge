//! Station auth state machine.
//!
//! Four states that drive every UI and permission decision:
//!
//! | State           | can_teleop | can_record | Notes                          |
//! |-----------------|------------|------------|--------------------------------|
//! | Unregistered    | false      | false      | First launch -- setup wizard   |
//! | PendingApproval | true       | false      | Local teleop OK, no recording  |
//! | Registered      | false      | false      | Approved but no operator login |
//! | OperatorLoggedIn| true       | true       | Full functionality             |

use serde::Serialize;

// ---------------------------------------------------------------------------
// Internal state (not serialized directly)
// ---------------------------------------------------------------------------

/// The four lifecycle states of a station.
#[derive(Debug, Clone)]
pub enum StationAuthState {
    /// No keypair exists. First launch -- must run setup wizard.
    Unregistered,

    /// Registered with API but admin hasn't approved yet.
    /// Per user decision: local teleop allowed, recording blocked.
    PendingApproval {
        station_id: String,
        station_name: String,
        fingerprint: String,
    },

    /// Approved by admin. No operator logged in.
    /// Per user decision: login screen only -- no teleop, no recording.
    Registered {
        station_id: String,
        station_name: String,
        fingerprint: String,
    },

    /// Operator logged in. Full functionality.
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
    /// Convert to a serializable snapshot for the frontend.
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

    /// Whether the operator can record episodes (collect data).
    ///
    /// Only `OperatorLoggedIn` -- recordings must be attributed to an operator.
    pub fn can_record(&self) -> bool {
        matches!(self, Self::OperatorLoggedIn { .. })
    }

    /// Whether the operator can use teleop controls.
    ///
    /// `PendingApproval` allows local teleop (useful for initial testing before
    /// admin approves). `OperatorLoggedIn` also allows teleop.
    /// `Registered` does NOT -- it shows login screen only.
    pub fn can_teleop(&self) -> bool {
        matches!(
            self,
            Self::PendingApproval { .. } | Self::OperatorLoggedIn { .. }
        )
    }

    /// Extract the station ID, if the station has been registered.
    pub fn station_id(&self) -> Option<&str> {
        match self {
            Self::Unregistered => None,
            Self::PendingApproval { station_id, .. }
            | Self::Registered { station_id, .. }
            | Self::OperatorLoggedIn { station_id, .. } => Some(station_id),
        }
    }

    /// Whether the station has been approved by an admin.
    ///
    /// True for `Registered` and `OperatorLoggedIn`.
    pub fn is_registered(&self) -> bool {
        matches!(
            self,
            Self::Registered { .. } | Self::OperatorLoggedIn { .. }
        )
    }
}

// ---------------------------------------------------------------------------
// Serializable snapshot for frontend
// ---------------------------------------------------------------------------

/// Frontend-facing auth state, serialized as a discriminated union via
/// `serde(tag = "status")`.
///
/// ```json
/// { "status": "active", "station_id": "...", "operator_name": "Alice", ... }
/// ```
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

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_is_unregistered() {
        let state = StationAuthState::default();
        assert!(!state.can_record());
        assert!(!state.can_teleop());
        assert!(state.station_id().is_none());
        assert!(!state.is_registered());
    }

    #[test]
    fn pending_can_teleop_not_record() {
        let state = StationAuthState::PendingApproval {
            station_id: "s1".into(),
            station_name: "Station 1".into(),
            fingerprint: "fp1".into(),
        };
        assert!(state.can_teleop());
        assert!(!state.can_record());
        assert_eq!(state.station_id(), Some("s1"));
        assert!(!state.is_registered());
    }

    #[test]
    fn registered_cannot_teleop_or_record() {
        let state = StationAuthState::Registered {
            station_id: "s2".into(),
            station_name: "Station 2".into(),
            fingerprint: "fp2".into(),
        };
        assert!(!state.can_teleop());
        assert!(!state.can_record());
        assert_eq!(state.station_id(), Some("s2"));
        assert!(state.is_registered());
    }

    #[test]
    fn operator_logged_in_full_access() {
        let state = StationAuthState::OperatorLoggedIn {
            station_id: "s3".into(),
            station_name: "Station 3".into(),
            fingerprint: "fp3".into(),
            operator_id: "op1".into(),
            operator_name: "Alice".into(),
            operator_email: "alice@example.com".into(),
        };
        assert!(state.can_teleop());
        assert!(state.can_record());
        assert_eq!(state.station_id(), Some("s3"));
        assert!(state.is_registered());
    }

    #[test]
    fn snapshot_serialization() {
        let state = StationAuthState::OperatorLoggedIn {
            station_id: "s1".into(),
            station_name: "Station 1".into(),
            fingerprint: "fp".into(),
            operator_id: "op1".into(),
            operator_name: "Alice".into(),
            operator_email: "alice@example.com".into(),
        };
        let snap = state.snapshot();
        let json = serde_json::to_value(&snap).unwrap();
        assert_eq!(json["status"], "active");
        assert_eq!(json["operator_name"], "Alice");
    }

    #[test]
    fn snapshot_unregistered() {
        let state = StationAuthState::Unregistered;
        let snap = state.snapshot();
        let json = serde_json::to_value(&snap).unwrap();
        assert_eq!(json["status"], "unregistered");
    }

    #[test]
    fn snapshot_pending() {
        let state = StationAuthState::PendingApproval {
            station_id: "s1".into(),
            station_name: "Test".into(),
            fingerprint: "fp".into(),
        };
        let snap = state.snapshot();
        let json = serde_json::to_value(&snap).unwrap();
        assert_eq!(json["status"], "pending");
        assert_eq!(json["station_id"], "s1");
    }
}
