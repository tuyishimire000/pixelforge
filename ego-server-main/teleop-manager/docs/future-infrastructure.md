# Future Infrastructure Improvements

Ideas discussed but deferred. Revisit when the trigger conditions are met.

## Split DNS for Media Routing

**What:** Single hostname (`media.verlet.co`) resolves to facility MinIO on LAN, R2 endpoint externally. DNS handles routing instead of API presign logic.

**Benefit:** Frontend uses one URL pattern regardless of user location. No site-mode toggle, no API decision path for which storage backend to presign against.

**Trigger:** When you have many concurrent users and want to remove the API from the presign decision path entirely. Or when you want CDN-style edge caching in front of R2.

**Implementation:** Tailscale MagicDNS with overrides, or a local DNS server on the facility (dnsmasq/CoreDNS) that returns LAN IPs for `media.verlet.co` while public DNS points to R2/CDN.

## HLS/Proxy Video Derivatives

**What:** Generate lower-bitrate MP4 or HLS chunks + manifest for each episode after recording.

**Benefit:** Better scrubbing, partial loading, less bandwidth for remote playback, nicer UX for dashboards. HLS lets browsers load only the chunks they need instead of downloading entire MP4s.

**Trigger:** When remote video playback feels slow, or when you're streaming many episodes concurrently for annotation review. Also useful if you add a public demo dashboard.

**Implementation:** Transcode worker on the facility (has local MinIO access). ffmpeg to generate HLS (`-hls_time 4 -hls_list_size 0`). Store chunks alongside originals. Sync both to R2. Add `proxy_video_key` or `hls_manifest_key` to the episode/upload model.

## Dedicated `/videos/:id/access` Endpoint

**What:** Single API endpoint that returns the best playback URL based on sync status, user location, and available derivatives.

**Response example:**
```json
{
  "video_id": "vid_123",
  "playback_mode": "r2",
  "url": "https://r2.verlet.co/...",
  "expires_at": "2026-03-01T20:10:00Z",
  "quality": "original",
  "sync_status": "synced"
}
```

**Benefit:** Decouples video access logic from episode routes. Frontend doesn't need to know about MinIO vs R2 — it just calls one endpoint and gets a URL. Easier to extend with quality selection, HLS support, etc.

**Trigger:** When presign logic gets complex (multiple storage backends, quality tiers, access policies) or when you extract video playback into a standalone component.

## Cloudflare Tunnel as Tailscale Alternative

**What:** Use Cloudflare Tunnel instead of (or alongside) Tailscale for facility-to-cloud connectivity. Outbound-only, no open inbound ports.

**Benefit:** Browser-based access to pre-sync content without installing Tailscale. Better for external collaborators who can't join your tailnet. Cloudflare Zero Trust policies for access control.

**Trigger:** When you have external users (collaborators, demo reviewers) who need video access but can't install Tailscale. Or when you want to expose the facility MinIO console to specific users without a VPN.

**Implementation:** `cloudflared tunnel` on the facility, Cloudflare Zero Trust access policies, expose MinIO via `media-private.verlet.co` through the tunnel.

## Dedicated Facility Worker

**What:** Run the arq worker on the facility server instead of Railway, so it reads from MinIO over LAN instead of Tailscale.

**Benefit:** Eliminates Tailscale bandwidth bottleneck for QC analysis and R2 sync. Worker reads multi-GB files locally, only writes metadata to cloud Postgres and pushes to R2.

**Trigger:** When worker tasks are slow due to Tailscale throughput limits, or when you're processing many episodes concurrently.

**Implementation:** Same worker code, different deploy target. Point `MINIO_INTERNAL_ENDPOINT` to `localhost:9000`, `TELEOP_DATABASE_URL` to cloud Postgres over Tailscale (low bandwidth — just SQL queries). R2 uploads go direct to Cloudflare.
