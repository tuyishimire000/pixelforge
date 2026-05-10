# IPC Protocol — Control Node ↔ GUI

## Wire Format

| Direction | Format |
|-----------|--------|
| Client → Server | Newline-delimited JSON (`{...}\n`) |
| Server → Client | 4-byte big-endian length prefix + JSON body |

## Envelope

Every message includes four envelope fields:

```json
{
  "v": 1,
  "id": "req-abc123",
  "type": "acquire_lease",
  "ts": 1706886400000
}
```

| Field | Description |
|-------|-------------|
| `v` | Protocol version (always `1`) |
| `id` | Request ID — non-null for request/response pairs, `null` for broadcasts |
| `type` | Discriminator string (see table below) |
| `ts` | Milliseconds since Unix epoch |

## Message Types

### Requests (client → server)

| Type | Fields | Lease Required |
|------|--------|:--------------:|
| `acquire_lease` | `client_name` | No |
| `release_lease` | — | No |
| `enable_teleop` | `enable` | Yes |
| `emergency_stop` | — | Yes |
| `start_recording` | `dataset_path`, `task`, `cameras`, `episode_index` | Yes |
| `stop_recording` | — | Yes |
| `discard_recording` | — | Yes |
| `get_status` | — | No |
| `enable_robot_forwarding` | `enable` | No |

### Responses (server → client)

| Type | Fields |
|------|--------|
| `lease_granted` | `lease_id`, `ttl_secs` |
| `lease_denied` | `current_holder`, `reason` |
| `ack` | `command`, `success`, `error` |
| `error` | `code`, `message` |

### Broadcasts (server → all clients)

| Type | Fields |
|------|--------|
| `lease_changed` | `lease_id`, `holder` |
| `lease_released` | `reason` |
| `status` | `recording`, `teleop`, `timestamp_ns` |
| `camera_frames` | `frames` (array of `{camera, image, width, height, fps}`) |
| `robot_frame` | `state`, `action` |

## Lease Rules

- Only one client may hold the lease at a time.
- Mutating commands (`enable_teleop`, `emergency_stop`, `start_recording`, `stop_recording`, `discard_recording`) require the lease. Without it the server responds with `error` / `LEASE_NOT_HELD`.
- The lease has a configurable TTL (default 60 s). **Every** command from the holder (including read-only ones like `get_status`) resets the TTL timer.
- If the holder disconnects the lease is auto-released and a `lease_released` broadcast is sent to all remaining clients.
- If the TTL expires without any command from the holder the lease is auto-released.

## Error Codes

| Code | Meaning |
|------|---------|
| `INVALID_STATE` | Operation not valid in current state |
| `NOT_CONNECTED` | Required subsystem is not connected |
| `INVALID_PARAMS` | Malformed or missing parameters |
| `UNKNOWN_TYPE` | Unrecognised command type |
| `LEASE_NOT_HELD` | Mutating command sent without holding the lease |
| `LEASE_HELD` | Lease is already held (used internally) |
| `INTERNAL_ERROR` | Unexpected server error |

## Schema Source of Truth

The canonical schema lives in `teleop_ipc/ipc_protocol.py` (Pydantic v2 models). A generated JSON Schema is committed as `teleop_ipc/ipc_protocol.schema.json`.

### Update Workflow

1. Edit models in `teleop_ipc/ipc_protocol.py`.
2. Regenerate the golden schema:
   ```bash
   python -m teleop_ipc.ipc_protocol --update
   ```
3. Update any affected fixture files in `dora/tests/fixtures/ipc_messages/`.
4. Run CI tests:
   ```bash
   cd dora && python -m pytest tests/test_ipc_schema.py -v
   ```
5. Commit all changed files together.

### Drift Detection

`test_schema_matches_golden` compares the regenerated schema dict against the committed `.schema.json` file. If models change without re-running `--update`, this test fails.
