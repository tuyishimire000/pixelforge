/**
 * Session lifecycle types for the Dora session management UI.
 *
 * Types match Rust serde serialization format exactly:
 * - Unit enum variants serialize as plain strings ("Checking", "idle")
 * - Tuple variants serialize as { "VariantName": value }
 */

// ---------------------------------------------------------------------------
// Session lifecycle
// ---------------------------------------------------------------------------

/** Matches Rust DoraSessionState enum. */
export type SessionStatus =
  | "idle"
  | "starting"
  | "running"
  | "stopping"
  | "crashed"
  | "stopped";

/** Progress step emitted during session startup. */
export interface SessionProgress {
  step: string; // "generating_yaml" | "starting_daemon" | "starting_dataflow" | "connecting" | "ready"
  status: string; // "in_progress" | "complete" | "failed"
  message?: string;
  error?: string;
}

// ---------------------------------------------------------------------------
// Pre-flight checks
// ---------------------------------------------------------------------------

/**
 * Rust enum serialized with `#[serde(tag = "type", content = "message", rename_all = "snake_case")]`.
 *
 * Serde serialization:
 * - Checking  -> { "type": "checking" }
 * - Passed    -> { "type": "passed" }
 * - Warning(m) -> { "type": "warning", "message": "m" }
 * - Failed(m)  -> { "type": "failed", "message": "m" }
 */
export type PreflightStatus =
  | { type: "checking" }
  | { type: "passed" }
  | { type: "warning"; message: string }
  | { type: "failed"; message: string };

export interface PreflightCheck {
  id: string;
  label: string;
  status: PreflightStatus;
  is_critical: boolean;
  fix_hint?: string;
  fix_action?: string;
}

// ---------------------------------------------------------------------------
// Log streaming
// ---------------------------------------------------------------------------

export interface LogEntry {
  timestamp: string;
  stream: string;
  node: string;
  message: string;
}

// ---------------------------------------------------------------------------
// Dataflow health
// ---------------------------------------------------------------------------

export interface DataflowHealth {
  uuid: string;
  name: string;
  status: string;
  node_count?: number;
  nodes: string[];
  cpu?: number;
  memory?: number;
}

// ---------------------------------------------------------------------------
// Arm health
// ---------------------------------------------------------------------------

export interface ArmInfo {
  name: string;
  leader_connected: boolean;
  follower_connected: boolean;
  tracking_error: number;
}

export interface ArmHealthEvent {
  arms: ArmInfo[];
  all_connected: boolean;
}

// ---------------------------------------------------------------------------
// CAN health
// ---------------------------------------------------------------------------

export interface CanInterfaceHealth {
  name: string;
  state: string;
  tx_errors: number;
  rx_errors: number;
}

export interface CanHealthEvent {
  interfaces: CanInterfaceHealth[];
}

// ---------------------------------------------------------------------------
// Navigation
// ---------------------------------------------------------------------------

/** Top-level app pages managed by sessionStore. */
export type AppPage = "dashboard" | "tasks" | "record" | "history" | "settings" | "session-launch";

/** @deprecated Use AppPage instead. Kept for migration period. */
export type AppView = AppPage;
