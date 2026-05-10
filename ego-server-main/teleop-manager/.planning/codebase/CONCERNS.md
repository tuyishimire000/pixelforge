# Codebase Concerns

**Analysis Date:** 2026-02-06

## Security Issues

**Hardcoded Default JWT Secret:**
- Issue: `api/config.py` line 9 uses `jwt_secret = "change-me-in-production"` as default
- Files: `api/config.py`
- Impact: If environment variable `TELEOP_JWT_SECRET` is not set, all JWTs can be forged using the default secret
- Recommendation: Require the environment variable, fail at startup if not provided instead of using unsafe default

**Overly Broad Exception Handling in Signature Verification:**
- Issue: `api/services/crypto.py` line 25 catches `(BadSignatureError, Exception)` which silently masks all errors
- Files: `api/services/crypto.py`
- Current mitigation: Returns False on any error
- Recommendation: Catch specific exceptions (BadSignatureError, ValueError for base64 errors) and log unexpected errors for debugging

**Generic Exception Catching:**
- Issue: Multiple locations catch `Exception` instead of specific types
- Files: `api/routers/ws.py` lines 43-46, `dora/operators/python/robot_interface.py` line 356, multiple control_node handlers
- Impact: Makes debugging harder, may hide unexpected failures
- Recommendation: Catch specific exceptions (ValueError, IOError, etc.) and handle each appropriately

**Bare JSON Parsing Without Validation:**
- Issue: `api/routers/stations.py` lines 109-110, 125-126, 146-147 parse JSON with `json.loads(body) if body else {}`
- Files: `api/routers/stations.py`
- Impact: Malformed JSON in heartbeat/event endpoints could cause unexpected behavior or crashes
- Recommendation: Use Pydantic schemas to validate heartbeat payload and event payload structure

## Performance Bottlenecks

**WebSocket Polling with Hardcoded 2-Second Interval:**
- Issue: `api/routers/ws.py` line 40 polls database every 2 seconds regardless of client count
- Files: `api/routers/ws.py`
- Problem: Each WebSocket client causes a full database query every 2 seconds. With N clients, this is N database hits/2sec
- Scaling: At 100 concurrent clients this is 50 queries/second to get station list (likely < 50 rows)
- Improvement path: Implement server-side event broadcasting (PostgreSQL LISTEN/NOTIFY or Redis pub/sub) instead of polling

**Inefficient Station List Serialization:**
- Issue: `api/routers/ws.py` lines 28-39 fetches all stations and manually constructs response dict
- Files: `api/routers/ws.py`
- Problem: Could be expensive if there are thousands of stations and/or heartbeat/response is large JSON
- Improvement: Consider pagination or filtering by relevant stations only

**Database Connection Pool Not Configured:**
- Issue: `api/database.py` line 8 creates engine without pool settings
- Files: `api/database.py`
- Problem: Default pool settings may not be optimal for async workloads; no explicit pool size limits
- Recommendation: Configure `pool_size`, `max_overflow`, and `pool_pre_ping=True` for connection health checks

## Fragile Areas

**State Machine Transitions Not Persisted as Immutable Log:**
- Issue: Status transitions in collections, episodes, uploads are just field updates
- Files: `api/models/collection.py`, `api/models/episode.py`, `api/routers/episodes.py` line 76, `api/routers/collections.py` line 73
- Why fragile: If transition fails mid-update, inconsistent state possible; no audit trail of who changed what when
- Safe modification: Add immutable TransitionEvent model that records every state change with timestamp and operator_id
- Test coverage: No tests for concurrent state transitions

**WebSocket Error Handling Swallows All Exceptions:**
- Issue: `api/routers/ws.py` line 43 catches generic Exception and silently closes connection
- Files: `api/routers/ws.py`
- Why fragile: Client disconnects without knowing why (could be network, database error, or bug)
- Safe modification: Log exception details before closing, send error message to client if possible
- Risk: Clients may not know they've been disconnected

**Manual setattr in CRUD Updates:**
- Issue: `api/routers/episodes.py` line 76, `api/routers/stations.py` line 78, `api/routers/collections.py` line 73 use `setattr(object, field, value)`
- Files: `api/routers/episodes.py`, `api/routers/stations.py`, `api/routers/collections.py`, `api/routers/tasks.py`
- Why fragile: No validation of which fields can be updated; could accidentally allow setting sensitive fields like `created_at` or `user_id`
- Safe modification: Define explicit UpdateSchema with only mutable fields, use model_validate_assignment
- Test coverage: No tests for boundary cases of what happens if client sends invalid field updates

**Robot Interface Connection State Not Thread-Safe:**
- Issue: `dora/operators/python/robot_interface.py` lines 145-147 set `_robot`, `_connected`, `_smoothed_trigger` without locks
- Files: `dora/operators/python/robot_interface.py`
- Why fragile: If connect() is called while get_state() is reading, race condition on `_robot` pointer
- Safe modification: Use threading.Lock for all state access
- Impact: Could crash with AttributeError if `_robot` becomes None during a read

**LeaseManager Single-Holder State Not Synchronized:**
- Issue: `dora/operators/python/control_node.py` LeaseManager holds mutable state without explicit synchronization
- Files: `dora/operators/python/control_node.py` lines 90-100
- Why fragile: Multiple socket handlers may call try_acquire/release concurrently
- Safe modification: Add threading.Lock or use asyncio.Lock
- Impact: Lease could be double-granted or not properly released

**Hardcoded Trigger Range and Smoothing Constants:**
- Issue: `dora/operators/python/robot_interface.py` lines 113-121 define TRIGGER_RANGE and TRIGGER_SMOOTHING as class constants
- Files: `dora/operators/python/robot_interface.py`
- Why fragile: Values are "measured empirically" but not configurable; different teaching handles may need different ranges
- Safe modification: Accept trigger_range and trigger_smoothing_factor as __init__ parameters
- Impact: Teaching handle may not respond properly if hardware varies

## Missing Error Recovery

**No Retry Logic for Database Operations:**
- Issue: All database commits assume success; no retry on transient failures
- Files: All router files in `api/routers/`
- Problem: Network hiccup or brief database unavailability causes immediate 500 error
- Recommendation: Implement exponential backoff retry for transient database errors

**Robot Reconnection Mechanism Not Implemented:**
- Issue: If robot connection drops in `get_state()`, RobotInterface marks itself disconnected but doesn't auto-reconnect
- Files: `dora/operators/python/robot_interface.py` line 365
- Problem: Once disconnected, operator must restart the process to reconnect
- Recommendation: Implement auto-reconnect with exponential backoff after errors

**WebSocket Client Not Notified of Server Shutdown:**
- Issue: `api/routers/ws.py` has no graceful shutdown; clients just disconnect without message
- Files: `api/routers/ws.py`
- Problem: Clients don't know if they should reconnect or wait
- Recommendation: Implement lifespan shutdown handler that sends close message to all connected clients

## Test Coverage Gaps

**WebSocket Endpoint Not Tested:**
- What's not tested: Full WebSocket connection, message send/receive, token validation in query string
- Files: `api/routers/ws.py`
- Risk: Could have bugs in frame serialization or token handling that only manifest under real load
- Priority: High (real-time is critical for operator safety)

**Station Signature Verification Not Tested:**
- What's not tested: Ed25519 signature validation, missing signature header, invalid base64, key rotation after verification
- Files: `api/middleware/station_auth.py`, `api/routers/stations.py` endpoints
- Risk: Could accept invalid signatures or reject valid ones
- Priority: High (security-critical for station-server communication)

**State Machine Transition Rules Not Exhaustively Tested:**
- What's not tested: All possible valid transitions are tested, but invalid transitions and edge cases (concurrent transitions) are not
- Files: `api/services/state_machines.py`
- Risk: Could allow invalid state transitions in production
- Priority: Medium

**Concurrent Database Transactions Not Tested:**
- What's not tested: Race conditions in refresh token rotation, simultaneous collection status updates
- Files: `api/routers/auth.py` lines 41-64 (refresh token rotation is vulnerable)
- Risk: Could allow double-spend of refresh tokens or lost updates
- Priority: Medium

**Dora Operators Error Handling Not Tested:**
- What's not tested: Behavior when hardware unavailable, network disconnected, malformed IPC messages
- Files: `dora/operators/python/control_node.py`, `follower_node.py`, `leader_node.py`
- Risk: Operator crashes could bring down entire dataflow
- Priority: High

**No Tests for Refresh Token Rotation:**
- What's not tested: Verify refresh token rotation works, old token can't be reused after rotation
- Files: `api/routers/auth.py` lines 41-64
- Risk: Refresh token reuse vulnerability if two requests race
- Priority: High

## Known Bugs

**Refresh Token Concurrent Deletion:**
- Symptoms: Two concurrent refresh requests with same token could both succeed
- Files: `api/routers/auth.py` lines 41-64
- Trigger: Client makes two refresh requests before first completes
- Workaround: Retry after 401
- Root cause: Check-then-delete is not atomic; session could be deleted by first request before second request deletes it
- Fix approach: Use database transaction isolation level SERIALIZABLE or check-then-delete atomically with RETURNING

**WebSocket Sends Stale Data Immediately After Disconnect:**
- Symptoms: Last message sent to disconnected client before closing
- Files: `api/routers/ws.py` line 39-40
- Trigger: Client disconnects between database read and send_json
- Workaround: Client ignores messages after disconnect initiated
- Root cause: No check that client is still connected before sending
- Fix approach: Wrap send_json in try/except WebSocketDisconnect

## Scaling Limits

**Refresh Token Storage in Database:**
- Current: Each user login creates a new row in `sessions` table
- Capacity: With 1000 active users and 4 logins/day per user, table grows ~4000 rows/day, ~1.5M rows/year
- Limit: Becomes slow to query/clean after ~10M rows
- Scaling path: Implement session cleanup cron job to delete expired sessions; consider Redis for session store

**Database Query Per WebSocket Client:**
- Current: Every 2 seconds per client, full SELECT on stations table
- Capacity: With 100 concurrent clients, 50 queries/sec to get <100 stations
- Limit: At 1000 clients, 500 queries/sec on single table
- Scaling path: Implement proper server-side events (LISTEN/NOTIFY or Redis) instead of polling

**Heartbeat Event Logging Unbounded:**
- Current: Each heartbeat creates StationEvent row with full payload
- Capacity: With 1000 stations heartbeating every 5 seconds, 200 events/sec = 17M events/day
- Limit: Becomes slow to query station history after ~100M rows
- Scaling path: Implement time-series table or separate time-series database; archive old events

## Dependencies at Risk

**TOFU Station Registration Not Revocable:**
- Risk: Once a station registers with Ed25519 public key, there's no way to revoke it if device is compromised
- Impact: Compromised station can still authenticate even after being physically removed
- Recommendation: Add "revoked_at" timestamp to stations table; operators can revoke any time

**Ed25519 Key Not Rotated on Schedule:**
- Risk: Public keys stored in plain text in database; no mechanism to force rotation
- Recommendation: Store key rotation epoch and require rotation every 6 months with operator confirmation

**No Audit Log for Sensitive Operations:**
- Risk: Can't prove who registered a station, when keys were rotated, what collections were assigned
- Recommendation: Create audit_log table tracking: user_id, operation (register_station, rotate_key, etc), resource_id, timestamp, outcome

## Missing Critical Features

**No Operator Certification Validation:**
- Problem: Users have `certifications` JSONB field but it's never validated during task assignment
- Blocks: Can't enforce that only certified operators do complex tasks
- Recommendation: In `api/routers/collections.py` PATCH endpoint, validate operator's certifications against task requirements

**No Network Interruption Recovery for Operator App:**
- Problem: If operator app loses connection to API during recording, upload state is unknown
- Blocks: Can't reliably resume failed uploads
- Recommendation: Implement idempotency keys and download API to query upload status

**No Rate Limiting:**
- Problem: API has no rate limiting on login (credential stuffing), heartbeat (resource exhaustion), or general endpoints
- Recommendation: Add rate limiting middleware (e.g., slowapi) with tiered limits by role

**No Health Check Endpoint:**
- Problem: Load balancer has no way to know if API is alive vs deadlocked
- Recommendation: Add GET /health endpoint that checks database connectivity

**No Request Correlation IDs:**
- Problem: Can't trace request through logs across services
- Recommendation: Add X-Request-ID header handling in middleware

## Architecture Concerns

**Synchronous WebSocket Polling in Async Context:**
- Issue: WebSocket handler creates blocking asyncio.sleep(2) in loop while holding DB connection
- Files: `api/routers/ws.py` line 40
- Problem: If many concurrent WebSocket connections, could exhaust database connection pool
- Better approach: Use asyncio.gather to read database once, then broadcast to all clients

**IPC Protocol Version Not Enforced:**
- Issue: `teleop_ipc/ipc_protocol.py` defines message schema but no versioning enforcement between station app and Dora
- Files: `dora/operators/python/control_node.py`, `teleop_ipc/ipc_protocol.py`
- Problem: If station app updates before Dora, incompatible messages could crash dataflow
- Recommendation: Add version negotiation handshake on IPC connection

**No Database Migration Strategy:**
- Issue: Alembic migrations exist but no documented upgrade path
- Files: `api/migrations/`
- Problem: Production deployments may fail or corrupt data during schema changes
- Recommendation: Document: 1) pre-flight checks, 2) downtime windows, 3) rollback procedure

---

*Concerns audit: 2026-02-06*
