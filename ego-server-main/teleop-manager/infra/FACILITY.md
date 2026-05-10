# Facility Server Setup

This guide walks through provisioning a facility server from scratch using Ansible. A facility server runs MinIO (S3-compatible object storage), the Facility API (station enrollment + credential management), Tailscale (remote access), and nginx (reverse proxy with IP-based ACLs).

By the end of this guide, the facility server will be fully operational and ready to enroll station PCs.

## Prerequisites

### On the facility server (target machine)

- Ubuntu 22.04 or 24.04 (server or desktop)
- Docker Engine + Docker Compose plugin + Buildx installed
- SSH server running, accessible from your laptop
- A user account with passwordless sudo (the `verlet` user by default)
- The `verlet-server` repo cloned to `/home/verlet/verlet-server`
- A static LAN IP assigned (or you'll let Ansible configure one)

### On your laptop (control machine)

- Python 3.10+
- Ansible 2.15+ (`pip install ansible`)
- SSH access to the facility server (key-based auth recommended)
- A Tailscale auth key from [Tailscale Admin Console](https://login.tailscale.com/admin/settings/keys) (reusable, tagged for the facility)

### Verify Docker on the facility server

SSH into the facility server and confirm:

```bash
docker --version          # Docker Engine 24+
docker compose version    # Docker Compose v2
docker buildx version     # Buildx
```

If any of these are missing, install Docker Engine following the [official docs](https://docs.docker.com/engine/install/ubuntu/). The Ansible playbook checks for these at the start and will fail with a clear error if they're missing.

## Step-by-step Setup

All commands below run from your laptop, inside `teleop-manager/infra/`.

```bash
cd teleop-manager/infra
```

### 1. Install Ansible Galaxy collections

```bash
ansible-galaxy collection install -r requirements.yml
```

This installs `community.docker`, `community.general`, and `ansible.posix`.

### 2. Create the vault password file

The vault password encrypts all secrets at rest. Pick a strong password and store it in `.vault_pass`:

```bash
echo 'your-strong-vault-password' > .vault_pass
chmod 600 .vault_pass
```

This file is gitignored. Everyone who runs playbooks needs this file with the same password. Share it through a secure channel (1Password, Signal, etc.) -- never commit it.

### 3. Set shared secrets

Edit `inventory/group_vars/all/vault.yml` and replace the `CHANGEME` placeholders:

```yaml
# R2 (primary storage — used by stations and ego devices for cloud uploads)
r2_endpoint_url: "https://YOUR_ACCOUNT_ID.r2.cloudflarestorage.com"
r2_access_key_id: "your-r2-access-key"
r2_secret_access_key: "your-r2-secret-key"

# Tailscale (remote access)
tailscale_authkey: "tskey-auth-XXXXXXXXXXXX-XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX"
```

Then encrypt it:

```bash
ansible-vault encrypt inventory/group_vars/all/vault.yml
```

To edit later: `ansible-vault edit inventory/group_vars/all/vault.yml`.

R2 credentials are used by stations for direct cloud uploads and by ego devices. They are the primary storage target. If you're only setting up a facility server for LAN-local use, you still need `tailscale_authkey` but can leave the R2 values as placeholders for now.

### 4. Generate facility credentials

This creates random MinIO root/service-account passwords, a facility ID, and an admin token, then encrypts them:

```bash
./scripts/init-credentials.sh facility-sf
```

Replace `facility-sf` with whatever hostname you want for this facility (e.g., `facility-nyc`, `facility-hq`). The script will:

1. Generate 6 random credentials using `openssl rand`
2. Write them to `inventory/host_vars/facility-sf/vault.yml`
3. Encrypt the file with `ansible-vault`

You'll see the access key and facility ID printed (not the passwords). Save these if you need them for reference -- they're also stored in the encrypted vault file.

### 5. Add the facility to the inventory

Edit `inventory/production.yml` and uncomment/add your facility host:

```yaml
all:
  vars:
    ansible_user: verlet
    ansible_python_interpreter: /usr/bin/python3

  children:
    facility:
      hosts:
        facility-sf:
          ansible_host: 192.168.1.100        # SSH-reachable IP
          facility_lan_ip: 192.168.1.100     # Static LAN IP for services
          facility_tailscale_hostname: teleop-facility-sf
```

**Required host variables:**

| Variable | Description |
|----------|-------------|
| `ansible_host` | IP or hostname your laptop can SSH to |
| `facility_lan_ip` | The static LAN IP where MinIO/nginx will bind. If omitted, Ansible auto-detects the default interface IP |
| `facility_tailscale_hostname` | How this facility appears on the Tailscale network |

**Optional host overrides** (defaults shown from `roles/facility/defaults/main.yml`):

| Variable | Default | Description |
|----------|---------|-------------|
| `minio_host_port` | `9000` | MinIO S3 API port |
| `minio_console_host_port` | `9001` | MinIO web console port |
| `minio_host_bind` | `127.0.0.1` | Docker port binding address |
| `facility_api_port` | `8100` | Facility API port |
| `facility_static_ip` | `true` | Whether to configure static IP |
| `facility_ufw_enabled` | `false` | Whether to configure UFW firewall rules |
| `facility_tailscale_hostname` | `teleop-facility` | Tailscale device name |
| `facility_docker_project` | `teleop-facility` | Docker Compose project name |

### 6. Test SSH connectivity

```bash
ansible facility-sf -m ping
```

Expected output:
```
facility-sf | SUCCESS => {
    "ping": "pong"
}
```

If this fails, check that:
- `ansible_host` is correct and reachable
- `ansible_user` can SSH without a password prompt (use `ssh-copy-id`)
- The user has passwordless sudo (add to `/etc/sudoers.d/`)

### 7. Dry run (optional but recommended)

Preview what Ansible will do without making changes:

```bash
ansible-playbook playbooks/facility.yml --limit facility-sf --check --diff
```

This won't fully work (Docker Compose and health checks can't run in check mode), but it validates variable resolution, template rendering, and task ordering. Any variable errors will show up here before you touch the server.

### 8. Run the playbook

```bash
ansible-playbook playbooks/facility.yml --limit facility-sf
```

This takes 3-10 minutes depending on image pull times. The playbook runs these steps in order:

1. **Common**: apt update, install shared packages (curl, git, ca-certificates, python3)
2. **Preflight**: Verify Docker, Docker Compose, and Buildx are installed
3. **Network**: Detect LAN IP, optionally configure static IP (NetworkManager or netplan)
4. **Credentials**: Assert all required secrets exist in the vault
5. **Tailscale**: Install Tailscale, connect to tailnet, register the Tailscale IP
6. **Template .env**: Write `.env.production` with all service config and credentials
7. **Template Docker Compose override**: Write the production override (MinIO ports, service account sidecar)
8. **MinIO**: Start MinIO via Docker Compose, wait for health, verify the service account sidecar
9. **Facility API**: Start the Facility API (Docker Compose `facility` profile), health check, generate an enrollment token
10. **nginx**: Install and configure the reverse proxy with IP-based ACLs
11. **Firewall**: Configure UFW rules (if `facility_ufw_enabled: true`)
12. **Summary**: Print the credentials file path and all service URLs

On success you'll see a summary like:

```
TASK [Facility provisioning summary] *****
ok: [facility-sf] =>
  msg: |-
    Facility facility-sf provisioned
    LAN IP:       192.168.1.100
    Tailscale IP: 100.64.x.x
    MinIO API:    http://192.168.1.100:9000
    MinIO Console:http://192.168.1.100:9001
    Facility API: http://192.168.1.100:8100
    Credentials:  /home/verlet/verlet-server/teleop-manager/.minio-credentials
```

### 9. Verify the deployment

From a machine on the same LAN:

```bash
# MinIO health
curl http://192.168.1.100:9000/minio/health/live
# Expected: 200 OK

# Facility API health
curl http://192.168.1.100:8100/health
# Expected: {"status": "ok", ...}

# MinIO Console (open in browser)
# http://192.168.1.100:9001
# Log in with the MINIO_ROOT_USER / MINIO_ROOT_PASSWORD from .minio-credentials
```

From a machine on the Tailscale network:

```bash
# MinIO via Tailscale
curl http://100.64.x.x:9000/minio/health/live
# Expected: 200 OK
```

### 10. Retrieve the enrollment token

The playbook generates an enrollment token automatically. To see it:

```bash
ansible-playbook playbooks/facility.yml --limit facility-sf -v 2>&1 | grep "Enrollment token"
```

Or read it from the Ansible output. Stations use this token to self-enroll and get MinIO credentials from the Facility API.

## Network Architecture

```
                    ┌──────────────────────────────────────────────┐
                    │              Facility Server                  │
                    │                                              │
  LAN devices ─────┤  nginx (192.168.1.100)                       │
  (stations)       │    :9000 → 127.0.0.1:9000 (MinIO API)       │
                    │    :9001 → 127.0.0.1:9001 (MinIO Console)   │
                    │    :8100 → 127.0.0.1:8100 (Facility API)    │
                    │                                              │
  Tailscale ───────┤  nginx (100.64.x.x)                          │
  (remote)         │    :9000 → 127.0.0.1:9000 (MinIO API)       │
                    │                                              │
                    │  Docker containers:                          │
                    │    minio         → 127.0.0.1:9000/9001      │
                    │    facility-api  → 127.0.0.1:8100           │
                    └──────────────────────────────────────────────┘
```

MinIO and the Facility API bind to `127.0.0.1` (localhost only). nginx acts as the gatekeeper, listening on the LAN and Tailscale IPs with explicit `allow`/`deny` ACLs:

- **LAN clients** (same `/24` subnet) can reach MinIO API, MinIO Console, and Facility API
- **Tailscale clients** (`100.64.0.0/10`) can reach MinIO API only
- **Everything else** is denied

## Re-running the Playbook

The playbook is idempotent. Running it again will:

- Skip already-installed packages
- Skip Tailscale connection if already running
- Re-template config files only if variables changed
- Restart services only if configs changed
- Skip Docker pulls if images already exist

```bash
# Idempotent re-run — second run should show 0 changed
ansible-playbook playbooks/facility.yml --limit facility-sf
```

## Credential Rotation

To rotate the MinIO service account credentials on a facility:

```bash
ansible-playbook playbooks/rotate-creds.yml --limit facility-sf
```

This will prompt for confirmation, then:

1. Read the current access key from `.env.production`
2. Generate a new service account in MinIO
3. Update `.env.production` with the new credentials
4. Restart the facility stack
5. Verify the API is healthy
6. Remove the old service account

Station credentials are provisioned at runtime via the Facility API enrollment flow, so they automatically pick up new facility credentials on their next enrollment refresh. For R2 credentials, stations auto-provision them from the cloud API after station approval, but Ansible can also pre-configure R2 access via host vars if needed.

## Health Checks

Check the status of all facilities:

```bash
ansible-playbook playbooks/health-check.yml --limit facility
```

This reports disk space, Tailscale status, MinIO health, Facility API health, and running Docker containers.

## Adding a Second Facility

Repeat steps 4-8 with a different hostname:

```bash
# Generate credentials
./scripts/init-credentials.sh facility-nyc

# Add to inventory/production.yml:
#   facility-nyc:
#     ansible_host: 10.0.2.50
#     facility_lan_ip: 10.0.2.50
#     facility_tailscale_hostname: teleop-facility-nyc

# Provision
ansible-playbook playbooks/facility.yml --limit facility-nyc
```

To provision all facilities at once (if you've added multiple):

```bash
ansible-playbook playbooks/facility.yml
```

## Firewall (Optional)

By default, UFW firewall rules are not configured (`facility_ufw_enabled: false`). nginx handles access control via IP-based `allow`/`deny` directives.

To enable UFW on a facility, set in its host_vars or pass as extra vars:

```bash
ansible-playbook playbooks/facility.yml --limit facility-sf -e facility_ufw_enabled=true
```

This opens 5 rules:
- LAN subnet to MinIO API (tcp/9000)
- LAN subnet to MinIO Console (tcp/9001)
- LAN subnet to Facility API (tcp/8100)
- Tailscale range (100.64.0.0/10) to MinIO API (tcp/9000)
- Tailscale range (100.64.0.0/10) to MinIO Console (tcp/9001)

## Troubleshooting

### "MinIO root credentials not set"

You haven't run `init-credentials.sh` for this host, or the vault file isn't decryptable:

```bash
./scripts/init-credentials.sh <hostname>
```

### "Tailscale auth key not set"

Edit the shared vault and add your Tailscale auth key:

```bash
ansible-vault edit inventory/group_vars/all/vault.yml
```

### Docker build fails for facility-api

The Facility API Dockerfile is at `deploy/Dockerfile.facility`. Make sure the repo is cloned and up to date on the facility server:

```bash
ssh verlet@facility-sf "cd ~/verlet-server && git pull"
```

### MinIO sidecar exits with non-zero code

Check the sidecar logs:

```bash
ssh verlet@facility-sf "docker logs teleop-facility-minio-setup-1"
```

Common causes:
- MinIO isn't healthy yet (increase retries)
- Service account credentials conflict (sidecar handles this with remove+recreate, but check logs)

### nginx verification fails

If the Tailscale proxy check fails, verify the Tailscale IP is assigned:

```bash
ssh verlet@facility-sf "tailscale ip -4"
```

And check nginx is listening on that IP:

```bash
ssh verlet@facility-sf "sudo ss -tlnp | grep nginx"
```

### Viewing the credentials

The full credential summary is written to the facility server:

```bash
ssh verlet@facility-sf "cat ~/verlet-server/teleop-manager/.minio-credentials"
```

This file is `chmod 600` and contains all IPs, endpoints, root credentials, service account credentials, and the admin token.

## File Reference

| File | Purpose |
|------|---------|
| `playbooks/facility.yml` | Main playbook (entry point) |
| `roles/facility/tasks/main.yml` | Task orchestration (ordering) |
| `roles/facility/defaults/main.yml` | Default variable values |
| `roles/facility/tasks/preflight.yml` | Docker validation |
| `roles/facility/tasks/network.yml` | Static IP (NetworkManager or netplan) |
| `roles/facility/tasks/credentials.yml` | Vault variable assertions |
| `roles/facility/tasks/tailscale.yml` | Tailscale install + connect |
| `roles/facility/tasks/minio.yml` | Docker Compose + health checks |
| `roles/facility/tasks/facility_api.yml` | API start + enrollment token |
| `roles/facility/tasks/nginx.yml` | Reverse proxy + verification |
| `roles/facility/tasks/firewall.yml` | UFW rules (conditional) |
| `roles/facility/handlers/main.yml` | nginx reload, stack restart |
| `roles/facility/templates/env.production.j2` | `.env.production` template |
| `roles/facility/templates/docker-compose.production.yml.j2` | Docker Compose override |
| `roles/facility/templates/minio-tailscale.conf.j2` | nginx config (4 server blocks) |
| `roles/facility/templates/minio-credentials.j2` | Credential summary file |
| `roles/facility/templates/netplan-static.j2` | Netplan static IP config |
| `scripts/init-credentials.sh` | Credential generator + vault encryption |
| `inventory/group_vars/all/vault.yml` | Shared secrets (Tailscale key, R2 creds) |
| `inventory/host_vars/<host>/vault.yml` | Per-facility secrets (MinIO creds, facility ID) |
