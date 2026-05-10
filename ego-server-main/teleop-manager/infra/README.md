# Fleet Management (Ansible)

Ansible-based provisioning and deployment for all device classes in the teleop platform: **station PCs**, **ego recording devices**, and **facility servers**.

```
Control machine (your laptop)
  │
  ├─── Station PCs        Tauri desktop app, Dora robot control, CAN hardware
  ├─── Ego devices         Tauri desktop app (or headless RealSense capture)
  └─── Facility servers    MinIO, Facility API, nginx, Docker
```

## Quick Reference

| Action | Command |
|--------|---------|
| Provision a station | `./scripts/station-bootstrap.sh station-rw-01` |
| Provision an ego device | `./scripts/ego-bootstrap.sh ego-rw-01` |
| Provision a facility | `ansible-playbook playbooks/facility.yml --limit facility-sf` |
| Deploy code to all devices | `ansible-playbook playbooks/deploy-code.yml` |
| Health check everything | `ansible-playbook playbooks/health-check.yml` |
| Rotate facility credentials | `ansible-playbook playbooks/rotate-creds.yml --limit facility-sf` |

## Prerequisites

### Control machine (your laptop)

- Python 3.10+
- Ansible 2.15+ (`pip install ansible`)
- SSH key pair (`ssh-keygen -t ed25519` if you don't have one)
- A [Tailscale auth key](https://login.tailscale.com/admin/settings/keys) (reusable, tagged appropriately)

### Target devices

- Ubuntu 22.04 or 24.04 (desktop for stations/ego, server or desktop for facilities)
- Network connectivity (LAN or Tailscale) reachable from your control machine
- SSH server running (the self-register scripts install it automatically)

## Initial Setup

All commands run from `teleop-manager/infra/`.

```bash
cd teleop-manager/infra
```

### 1. Install Ansible Galaxy collections

```bash
ansible-galaxy collection install -r requirements.yml
```

### 2. Create the vault password file

```bash
echo 'your-strong-vault-password' > .vault_pass
chmod 600 .vault_pass
```

This file is gitignored. Everyone who runs playbooks needs this file with the same password. Share it through a secure channel (1Password, Signal, etc.).

### 3. Set shared secrets

Edit `inventory/group_vars/all/vault.yml`:

```yaml
# R2 (primary storage — stations and ego devices upload here)
r2_endpoint_url: "https://YOUR_ACCOUNT_ID.r2.cloudflarestorage.com"
r2_access_key_id: "your-r2-access-key"
r2_secret_access_key: "your-r2-secret-key"

# Tailscale (remote access for all device classes)
tailscale_authkey: "tskey-auth-XXXXXXXXXXXX-XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX"

# GitHub deploy key (for git clone on devices)
github_deploy_key: |
  -----BEGIN OPENSSH PRIVATE KEY-----
  ...
  -----END OPENSSH PRIVATE KEY-----
github_deploy_key_pub: "ssh-ed25519 AAAA... deploy@verlet"
```

Encrypt it:

```bash
ansible-vault encrypt inventory/group_vars/all/vault.yml
```

To edit later: `ansible-vault edit inventory/group_vars/all/vault.yml`.

---

## Station Setup

Stations are desktop PCs running the Tauri station app with Dora robot control. They have CAN bus hardware, USB cameras, and direct R2 cloud uploads.

### Onboarding flow

```
  Station PC                          Control Machine
  ──────────                          ───────────────
  1. Clone repo, run
     ego-self-register.sh rw
     → adds station-rw-01 to
       inventory, pushes
                                      2. Run station-bootstrap.sh station-rw-01
                                         → creates verlet user
                                         → copies SSH key
                                         → runs full Ansible provision
```

### Step 1: Self-register (on the station PC)

Clone the repo on the station and run:

```bash
cd verlet-server/teleop-manager/infra/scripts
./station-self-register.sh rw     # site code: rw=Rwanda, sf=SF, yl=Yale, etc.
```

This will:
- Install and enable SSH server if needed
- Set up passwordless sudo for the current user
- Auto-detect the LAN IP
- Assign the next available hostname (e.g., `station-rw-03`)
- Add the station to `inventory/production.yml`
- Commit and push to GitHub

### Step 2: Bootstrap (from your laptop)

```bash
cd teleop-manager/infra
./scripts/station-bootstrap.sh station-rw-03
```

This will:
1. Look up the station IP from the inventory
2. SSH in (prompts for the initial user)
3. Create the `verlet` user with passwordless sudo
4. Copy your SSH key to `verlet`
5. Run the full `station.yml` Ansible playbook

The provision playbook installs (in order):
- **Network**: Static LAN IP via NetworkManager or netplan
- **Tailscale**: Remote access via tailnet
- **System packages**: Build tools, ffmpeg, Tauri deps, CAN utils
- **Toolchain**: Rust, uv, bun, maturin, dora-cli
- **Deploy key**: GitHub SSH key for repo access
- **Code**: Clone verlet-server repository
- **Environment**: `.env.production` with R2 credentials
- **Station app**: Build Tauri .deb, install, launcher wrapper, dconf (pin to dock, disable sleep/lock)
- **Dora**: Sync Python deps, build Rust recorder
- **Hardware**: CAN bus service, USB camera udev rules (conditional)

### Re-provisioning an existing station

If the `verlet` user already exists and SSH works:

```bash
./scripts/station-provision.sh station-rw-03
```

This skips user creation and just runs the playbook. It also generates vault credentials if they don't exist yet.

### Deploying code updates

```bash
ansible-playbook playbooks/deploy-code.yml --limit station
```

This pulls the latest code, checks if a rebuild is needed (compares git hashes), and only rebuilds the Tauri .deb if the code changed. Skip Tauri rebuild with:

```bash
ansible-playbook playbooks/deploy-code.yml --limit station -e station_force_skip_tauri=true
```

### Manual update (on the station itself)

Each station gets a `~/update-station.sh` script:

```bash
~/update-station.sh            # only rebuilds if code changed
~/update-station.sh --force    # always rebuild
```

### Station configuration reference

Set in `inventory/group_vars/station/vars.yml` or per-host:

| Variable | Default | Description |
|----------|---------|-------------|
| `station_profile` | `production` | Environment profile name |
| `station_static_ip` | `true` | Configure static LAN IP |
| `station_setup_dora` | `true` | Install Dora framework + Rust recorder |
| `station_setup_hardware` | `false` | Configure CAN bus + USB camera rules |
| `station_can_bitrate` | `1000000` | CAN bus bitrate (1 Mbit) |
| `r2_bucket_name` | `robotics-datasets` | R2 bucket for dataset uploads |
| `recorder_dataset_root` | `{{ teleop_root }}/recordings` | Local recording directory |

---

## Ego Device Setup

Ego devices are laptops or small PCs used for egocentric (wearable) camera recording. They run either the **Tauri desktop app** (default, interactive recording with GUI) or a **headless C++ recorder** as a systemd service.

### Onboarding flow

```
  Ego Device                          Control Machine
  ──────────                          ───────────────
  1. Clone repo, run
     ego-self-register.sh rw
     → adds ego-rw-01 to
       inventory, pushes
                                      2. Run ego-bootstrap.sh ego-rw-01
                                         → creates verlet user
                                         → copies SSH key
                                         → runs full Ansible provision
```

### Step 1: Self-register (on the ego device)

Clone the repo on the device and run:

```bash
cd verlet-server/teleop-manager/infra/scripts
./ego-self-register.sh rw     # site code: rw, sf, yl, etc.
```

This will:
- Install and enable SSH server if needed
- Set up passwordless sudo for the current user
- Auto-detect the LAN IP
- Assign the next available hostname (e.g., `ego-rw-01`)
- Add the device to `inventory/production.yml` under the `ego` group
- Commit and push to GitHub

### Step 2: Bootstrap (from your laptop)

```bash
cd teleop-manager/infra
./scripts/ego-bootstrap.sh ego-rw-01
```

This will:
1. Look up the device IP from the inventory
2. SSH in (prompts for the initial user)
3. Create the `verlet` user with passwordless sudo
4. Copy your SSH key to `verlet`
5. Run the full `ego.yml` Ansible playbook

The provision playbook installs (in order):
- **Tailscale**: Remote access via tailnet
- **System packages**: Build tools, ffmpeg, RealSense deps, Tauri deps
- **RealSense SDK**: Intel apt repo (preferred) or source build fallback
- **Toolchain**: Rust + bun (for Tauri app build)
- **Deploy key**: GitHub SSH key for repo access
- **Code**: Clone verlet-server + initialize ego-recorder submodule
- **Environment**: `.env.production` with R2 credentials
- **Ego app**: Build Tauri .deb, install, launcher wrapper, dconf (pin to dock, disable sleep/lock)
- **udev rules**: RealSense USB autosuspend disable, USB3 hub rules
- Verification: RealSense camera detection, API connectivity

### Re-provisioning an existing device

```bash
./scripts/ego-provision.sh ego-rw-01
```

### Deploying code updates

```bash
ansible-playbook playbooks/deploy-code.yml --limit ego
```

Pulls latest code, updates the ego-recorder submodule, and only rebuilds the Tauri .deb if the code changed. Skip Tauri rebuild with:

```bash
ansible-playbook playbooks/deploy-code.yml --limit ego -e ego_force_skip_tauri=true
```

### Manual update (on the device itself)

Each ego device gets a `~/update-ego.sh` script:

```bash
~/update-ego.sh            # only rebuilds if code changed
~/update-ego.sh --force    # always rebuild
```

### Headless mode (dedicated capture boxes)

For unattended recording devices without a display, set headless mode:

```yaml
# inventory/production.yml
ego:
  hosts:
    ego-box-01:
      ansible_host: 100.xx.xx.xx
      ego_setup_app: false
      ego_setup_headless: true
      ego_repo_url: git@github.com:verlet-robotics/ego-recorder.git
```

Headless mode installs the C++ `ego-recorder` binary and `ego-uploader` Python daemon as systemd services instead of the Tauri app. Both modes can be enabled simultaneously on the same device if needed.

Headless-specific tasks:
- **C++ build**: Clone ego-recorder repo, CMake build, install binary to `/usr/local/bin/ego-recorder`
- **Recorder service**: systemd Type=notify, xHCI USB reset on start, watchdog 30s
- **Uploader service**: Python daemon, polls for new recordings, uploads to R2 with sandboxing
- **Lid prevention**: systemd-logind configured to ignore lid close

### Ego configuration reference

Set in `inventory/group_vars/ego/vars.yml` or per-host:

| Variable | Default | Description |
|----------|---------|-------------|
| `ego_setup_app` | `true` | Install Tauri desktop app |
| `ego_setup_headless` | `false` | Install headless C++ recorder + uploader |
| `ego_setup_tailscale` | `true` | Install and connect Tailscale |
| `ego_profile` | `production` | Environment profile name |
| `ego_recordings_dir` | `~/Documents/ego-recordings` | App mode recording directory |
| `ego_r2_bucket_name` | `ego-data-verlet` | R2 bucket for uploads |
| `ego_h264_crf` | `23` | H.264 quality (lower = better, 18-28 range) |
| `ego_disk_min_mb` | `1000` | Stop recording if disk below this |
| `ego_laser_power` | `-1` | RealSense laser power (-1 = default 360) |
| `ego_warmup_frames` | `30` | Frames to skip at startup for auto-exposure |
| `ego_setup_uploader` | `true` | Install uploader daemon (headless only) |
| `ego_data_dir` | `/var/lib/ego-recorder/recordings` | Headless mode recording directory |
| `ego_root` | `/opt/ego-recorder` | Headless C++ repo clone directory |

---

## Facility Setup

Facility servers run MinIO (S3-compatible object storage), the Facility API (station enrollment + credential management), nginx (reverse proxy), and Docker. See **[FACILITY.md](FACILITY.md)** for the full setup guide.

Quick version:

```bash
# Generate credentials
./scripts/init-credentials.sh facility-sf

# Add to inventory/production.yml, then:
ansible-playbook playbooks/facility.yml --limit facility-sf
```

---

## Day-to-Day Operations

### Deploy code to all devices

```bash
# Everything
ansible-playbook playbooks/deploy-code.yml

# Just stations
ansible-playbook playbooks/deploy-code.yml --limit station

# Just ego devices
ansible-playbook playbooks/deploy-code.yml --limit ego

# Single device
ansible-playbook playbooks/deploy-code.yml --limit ego-rw-01
```

### Health checks

```bash
# All devices
ansible-playbook playbooks/health-check.yml

# By device class
ansible-playbook playbooks/health-check.yml --limit station
ansible-playbook playbooks/health-check.yml --limit ego
ansible-playbook playbooks/health-check.yml --limit facility
```

Station health checks report: disk, API connectivity, profile.

Ego health checks report: disk, Tailscale, app install status, API connectivity, recording count (app mode) or service status (headless mode).

Facility health checks report: disk, Tailscale, MinIO health, Facility API health, Docker containers.

### Credential rotation

```bash
# Rotate MinIO credentials on a facility
ansible-playbook playbooks/rotate-creds.yml --limit facility-sf
```

### Ad-hoc commands

```bash
# Ping all devices
ansible all -m ping

# Check disk on all stations
ansible station -m command -a "df -h /"

# Restart ego-recorder service on headless devices
ansible ego -m systemd -a "name=ego-recorder state=restarted" --become

# Run a command on a single device
ansible ego-rw-01 -m command -a "tailscale status"
```

---

## Inventory

The production inventory at `inventory/production.yml` has three device groups:

```yaml
all:
  vars:
    ansible_user: verlet
    ansible_python_interpreter: /usr/bin/python3
  children:
    facility:
      hosts: {}
    station:
      hosts:
        station-rw-01:
          ansible_host: 100.73.35.49       # Tailscale IP
          station_lan_ip: 192.168.1.66     # LAN IP
    ego:
      hosts: {}
```

Devices are added automatically by the self-register scripts, or manually:

```yaml
# Station with LAN IP override
station-sf-01:
  ansible_host: 100.xx.xx.xx
  station_lan_ip: 10.0.1.50

# Ego device (app mode, defaults)
ego-rw-01:
  ansible_host: 100.xx.xx.xx

# Ego device (headless mode)
ego-box-01:
  ansible_host: 100.xx.xx.xx
  ego_setup_app: false
  ego_setup_headless: true
  ego_repo_url: git@github.com:verlet-robotics/ego-recorder.git
```

### Staging

`inventory/staging.yml` overrides `teleop_repo_branch: staging` and `r2_bucket_name: robotics-datasets-staging`. Use it with:

```bash
ansible-playbook playbooks/station.yml -i inventory/staging.yml --limit station-dev-01
```

---

## Secrets Management

Secrets are encrypted with `ansible-vault` using the password in `.vault_pass`.

| File | Scope | Contents |
|------|-------|----------|
| `group_vars/all/vault.yml` | All devices | R2 credentials, Tailscale auth key, GitHub deploy key |
| `host_vars/<host>/vault.yml` | Single host | Per-facility MinIO credentials, facility ID, admin token |

```bash
# View encrypted file
ansible-vault view inventory/group_vars/all/vault.yml

# Edit encrypted file
ansible-vault edit inventory/group_vars/all/vault.yml

# Generate per-host credentials
./scripts/init-credentials.sh <hostname>
```

---

## Directory Structure

```
infra/
├── README.md                    ← you are here
├── FACILITY.md                  # Detailed facility setup guide
├── ansible.cfg                  # SSH pipelining, vault config
├── requirements.yml             # Galaxy collections
├── .vault_pass                  # Vault password (gitignored)
│
├── inventory/
│   ├── production.yml           # All hosts
│   ├── staging.yml              # Staging overrides
│   └── group_vars/
│       ├── all/
│       │   ├── vars.yml         # Shared: repo URL, API URL, MinIO bucket
│       │   └── vault.yml        # Shared secrets (encrypted)
│       ├── station/vars.yml     # Station defaults
│       ├── ego/vars.yml         # Ego defaults
│       └── facility/vars.yml    # Facility defaults
│
├── playbooks/
│   ├── station.yml              # Provision station PCs
│   ├── ego.yml                  # Provision ego devices
│   ├── facility.yml             # Provision facility servers
│   ├── deploy-code.yml          # Deploy code to stations + ego
│   ├── health-check.yml         # Health checks for all classes
│   └── rotate-creds.yml         # MinIO credential rotation
│
├── roles/
│   ├── common/                  # Shared: apt packages, sudo, user cleanup
│   ├── station/                 # Station: toolchain, Tauri app, Dora, CAN, udev
│   ├── ego/                     # Ego: RealSense, Tauri app or headless, udev, uploader
│   └── facility/                # Facility: Docker, MinIO, Facility API, nginx, UFW
│
└── scripts/
    ├── station-self-register.sh # Run ON the station to add to inventory
    ├── station-bootstrap.sh     # Run FROM laptop to create user + provision
    ├── station-provision.sh     # Run FROM laptop to re-provision existing station
    ├── ego-self-register.sh     # Run ON the ego device to add to inventory
    ├── ego-bootstrap.sh         # Run FROM laptop to create user + provision
    ├── ego-provision.sh         # Run FROM laptop to re-provision existing device
    └── init-credentials.sh      # Generate + encrypt per-host vault credentials
```

## Playbooks vs. Scripts

| When to use | Tool |
|-------------|------|
| First-time device setup (new hardware) | `*-self-register.sh` then `*-bootstrap.sh` |
| Re-provision after inventory/config change | `*-provision.sh` or `ansible-playbook playbooks/*.yml --limit host` |
| Push code updates | `ansible-playbook playbooks/deploy-code.yml` |
| Quick manual rebuild on the device | `~/update-station.sh` or `~/update-ego.sh` |

## Troubleshooting

### SSH connection refused

The self-register script installs `openssh-server` automatically. If it wasn't run, install manually:

```bash
sudo apt install -y openssh-server && sudo systemctl enable --now ssh
```

### Tauri build fails (station or ego)

The Tauri build compiles Rust and bundles a .deb. It needs ~4 GB RAM and takes 10-30 minutes on first build. Common fixes:

```bash
# Check swap is available
free -h

# Add swap if needed (on the device)
sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
```

Also verify Tauri system deps are installed:

```bash
dpkg -l | grep -E 'libwebkit2gtk-4.1-dev|libgtk-3-dev|librsvg2-dev'
```

### RealSense not detected (ego)

```bash
# Check USB
lsusb | grep 8086

# Check udev rules applied
udevadm info /dev/bus/usb/*/$(lsusb | grep 8086 | awk '{print $4}' | tr -d :)

# Verify autosuspend is disabled
cat /sys/module/usbcore/parameters/autosuspend    # should be -1
```

### "ego_repo_url must be set" error

This only applies to headless mode. Set it in the inventory or pass as extra var:

```bash
ansible-playbook playbooks/ego.yml --limit ego-box-01 \
  -e ego_repo_url=git@github.com:verlet-robotics/ego-recorder.git
```

App mode doesn't need this — it uses the ego-recorder submodule from the verlet-server repo.

### Vault password errors

```bash
# Verify vault password works
ansible-vault view inventory/group_vars/all/vault.yml

# Re-create .vault_pass if needed
echo 'the-correct-password' > .vault_pass && chmod 600 .vault_pass
```

### Device not in inventory

Run the self-register script on the device first, or add it manually to `inventory/production.yml`:

```yaml
ego:
  hosts:
    ego-rw-01:
      ansible_host: 192.168.1.42   # or Tailscale IP
```
