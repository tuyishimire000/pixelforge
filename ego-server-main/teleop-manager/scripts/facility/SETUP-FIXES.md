# Facility Setup — Required Fixes

Three issues prevent `setup.sh` from completing cleanly on a fresh Ubuntu machine with Docker installed from the default Ubuntu repo.

---

## 1. Docker Buildx not installed

**Symptom:** `WARN: Docker Compose is configured to build using Bake, but buildx isn't installed`

**Cause:** Ubuntu's `docker.io` package doesn't include the buildx plugin. `docker-buildx-plugin` is only available from Docker's official apt repo.

**Fix:** Install buildx manually during preflight in `setup.sh`:

```bash
mkdir -p ~/.docker/cli-plugins
BUILDX_VERSION=$(curl -sf https://api.github.com/repos/docker/buildx/releases/latest \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['tag_name'])")
ARCH=$(uname -m); [[ "$ARCH" == "x86_64" ]] && ARCH="amd64"; [[ "$ARCH" == "aarch64" ]] && ARCH="arm64"
curl -fSL "https://github.com/docker/buildx/releases/download/${BUILDX_VERSION}/buildx-${BUILDX_VERSION}.linux-${ARCH}" \
  -o ~/.docker/cli-plugins/docker-buildx
chmod +x ~/.docker/cli-plugins/docker-buildx
```

**Where:** Add to preflight checks, after the `docker compose` check. Non-fatal — builds succeed without it but emit the warning.

---

## 2. Zeroconf `EventLoopBlocked` crashes Facility API on startup

**Symptom:** Container starts, then immediately exits with:
```
zeroconf._exceptions.EventLoopBlocked
ERROR: Application startup failed. Exiting.
```

**Cause:** `mdns.start()` calls `zeroconf.register_service()` synchronously from inside the async `lifespan()`. That method internally uses `asyncio.run_coroutine_threadsafe()` to schedule work on the event loop — but the event loop is already occupied running the lifespan, so it deadlocks.

**Fix in `backend/products/facility/main.py` line 68:**

```python
# Before (deadlocks):
mdns.start()

# After (runs in a thread, event loop stays free):
import asyncio
await asyncio.to_thread(mdns.start)
```

This is already applied on the current branch.

---

## 3. nginx and Facility API both bind `LAN_IP:8100`

**Symptom:** `nginx: [emerg] bind() to 192.168.1.67:8100 failed (98: Address already in use)`

**Cause:** The nginx template listens on `LAN_IP:8100` and proxies to `127.0.0.1:8100`. But the Facility API container binds `0.0.0.0:8100` (via `FACILITY_API_BIND` defaulting to `0.0.0.0` in `docker-compose.minio.yml`), which claims the LAN address first.

This is the same pattern already solved for MinIO (`MINIO_HOST_BIND=127.0.0.1`), just missing for the Facility API.

**Fix:** Add to the "Writing .env.production" section of `setup.sh`, next to the existing `MINIO_HOST_BIND` line:

```bash
update_env_key "$ENV_FILE" "FACILITY_API_BIND" "127.0.0.1"
```

This restricts the container to localhost, letting nginx own the LAN-facing socket.
