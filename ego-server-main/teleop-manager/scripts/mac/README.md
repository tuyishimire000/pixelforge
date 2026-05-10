# macOS Dev Scripts

Requires Docker Desktop running.

## Unified (all services)

```bash
./scripts/mac/start.sh            # Start everything
./scripts/mac/start.sh --seed     # Start + seed test accounts
./scripts/mac/stop.sh             # Stop everything
./scripts/mac/stop.sh status      # Show what's running
./scripts/mac/reset.sh            # Wipe all data and start fresh
./scripts/mac/reset.sh --dry-run  # Preview what would be deleted
```

## Backend only (PostgreSQL, MinIO, API)

```bash
./scripts/mac/backend/start.sh          # Start all backend services
./scripts/mac/backend/start.sh api      # Start one (postgres|minio|api)
./scripts/mac/backend/stop.sh           # Stop all backend services
./scripts/mac/backend/stop.sh status    # Show backend status
```

## Frontend only (Webapp, Station)

```bash
./scripts/mac/frontend/start.sh          # Start all frontend services
./scripts/mac/frontend/start.sh webapp   # Start one (webapp|station)
./scripts/mac/frontend/stop.sh           # Stop all frontend services
./scripts/mac/frontend/stop.sh status    # Show frontend status
```

Close the Tauri window manually with Cmd+Q after stopping.
