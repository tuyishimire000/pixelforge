# Hardware Requirements

## Network

| Item | Spec |
|------|------|
| Ethernet switch | Gigabit, enough ports for server + all stations |
| Cables | Cat6 |

All machines must be on the same LAN subnet. No internet required after initial setup.

---

## Central Server (1x)

Runs the API, PostgreSQL, MinIO, and manager webapp.

| Component | Spec | Notes |
|-----------|------|-------|
| CPU | 6-core (i5-13400 / Ryzen 5 7600) | All services are lightweight |
| RAM | 32 GB DDR5 | PostgreSQL caching + MinIO upload buffers |
| Boot drive | 500 GB NVMe SSD | OS + PostgreSQL + application code |
| Storage drive | 1 TB NVMe SSD | MinIO dataset storage (LeRobot episodes are compact) |
| NIC | 2.5 Gbps Ethernet | Prevents saturation with multiple stations uploading concurrently |
| OS | Ubuntu 24.04 LTS | |

**Services:** FastAPI (:8000), PostgreSQL (:5432 localhost), MinIO Docker (:9000/:9001), Webapp (:3000)

**Firewall:** Open ports 8000, 9000 to LAN subnet.

---

## Station Desktop (1x per robot)

Runs the Tauri operator UI, Dora dataflow (60 Hz control loop), camera capture, and Rust recorder (concurrent ffmpeg encoding + parquet writes).

| Component | Spec | Notes |
|-----------|------|-------|
| CPU | 8-core / 16-thread (i7-13700 / Ryzen 7 7700) | Each ffmpeg process pins a core. 4 cameras + control loop + Tauri = 8+ cores needed. |
| RAM | 32 GB DDR5 | Dora frame buffers (512 frames/camera), ffmpeg buffers, Tauri WebKit |
| Storage | 500 GB NVMe SSD | Local episode buffer before upload. Any modern NVMe with 3+ GB/s write. |
| USB | Multiple USB 3.0 controllers | Critical — see USB layout section below |
| NIC | 1 Gbps Ethernet | Background uploads to MinIO |
| GPU | Not required | ffmpeg uses CPU encoding (libx264) |
| OS | Ubuntu 24.04 LTS | CAN support out of the box |

### USB Layout (important)

Cameras and CAN adapters compete for USB bandwidth. Spread them across **physically separate USB controllers** — not just different ports on the same hub.

| Controller | Devices |
|------------|---------|
| Onboard USB controller #1 | CAN adapters (low bandwidth, latency-sensitive) |
| Onboard USB controller #2 | 1-2 cameras |
| PCIe USB 3.0 expansion card (~$25) | Remaining cameras |

Check topology with `lsusb -t` to verify devices are on separate root hubs.

---

## Robot Hardware (per station)

### Arms

| Item | Qty (single-arm) | Qty (bimanual) |
|------|-------------------|----------------|
| I2RT YAM Pro follower arm | 1 | 2 |
| I2RT YAM teaching handle (leader) | 1 | 2 |
| Gripper (Crank-4310 / Linear-4310 / Linear-3507) | 1 | 2 |
| CAN-USB adapter (Peak PCAN-USB or similar) | 2 | 4 |

CAN bus: 1 Mbps bitrate, one adapter per arm (leader + follower).

### Cameras

| Item | Qty | Purpose |
|------|-----|---------|
| Intel RealSense D435i/D455 (optional) | 0-1 | Wrist-mounted RGBD |
| USB webcams (e.g. Logitech) | 2-3 | Environment views (top-down, side) |

Supported configurations: up to 4 cameras (`wrist`, `env1`, `env2`, `wrist_right` for bimanual).

---

## Dataflow Configurations

Production dataflows are generated dynamically by the station app based on detected hardware profile.
`test_full_stack.yaml` is the only checked-in dataflow — a smoke test with dummy nodes (no hardware required).
