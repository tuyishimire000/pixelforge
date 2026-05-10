# Teleop Manager Webapp

Manager dashboard SPA for administering the teleoperation platform. Provides task creation, collection assignment, station approval, QC review, upload monitoring, and real-time fleet oversight.

## Tech Stack

- **Runtime**: Bun 1.3+
- **Framework**: React 19, TypeScript 5.8
- **Routing**: React Router DOM v7
- **Server State**: TanStack Query v5
- **Tables**: TanStack Table v8
- **Styling**: Tailwind CSS 4, shadcn/ui (Radix UI primitives)
- **Design System**: Verlet (glassmorphic cards, pink accent, DM Sans / DM Serif Display / JetBrains Mono)

## Quick Start

```bash
cd webapp
bun install
bun dev          # Dev server on http://localhost:3000
```

Or start via the root orchestrator:
```bash
./dev.sh         # Starts all services including webapp
```

Default API: `http://localhost:8000`

## Pages

### Dashboard (`/`)

System-wide overview with 4 stat cards (active stations, active collections, today's episodes, pending uploads) and a real-time activity feed. Auto-refreshes every 30 seconds.

### Tasks (`/tasks`)

CRUD for task definitions. Supports 3 task types: `data_collection`, `model_eval`, `dagger`.

**Task Wizard** — 4-step creation flow:
1. Name, description, task type
2. Objects list (chip-based multi-add), setup notes
3. Robot config (JSON textarea with validation)
4. Review summary

### Collections (`/collections`)

Task collection management with state machine enforcement (`draft → assigned → in_progress → paused → completed`).

**Bulk Assign Mode** — select multiple collections, assign multiple operators at once. Auto-transitions `draft → assigned` on assignment.

**Detail Panel** — inline status dropdown, episode list with QC status, operator assignment controls.

### Stations (`/stations`)

Fleet monitoring with filter buttons (All / Active / Idle / Error / Offline / Pending Approval). Status considers heartbeat staleness (>30s = offline). Auto-refreshes every 10 seconds.

**Detail Panel** — hardware config, GPU info, public key, event log (last 50 events), approve/reject buttons for pending stations.

### QC Review (`/qc`)

Quality control review queue with filter tabs (All / Pending / Flagged / Auto Passed).

**Batch Mode** — multi-select approve/reject with batch toolbar.

**Review Panel** — side-by-side layout:
- Left: metric cards (Hz variance, alignment score, dropped frames, frozen frames) with color-coded thresholds
- Right: proxy video player (presigned S3 URL, 1h expiry)

### Uploads (`/uploads`)

Two-level navigation:
1. **Station cards** — summary per station (pending/uploading/completed/failed counts)
2. **Detail table** — drill into individual uploads with progress bars, speed, timestamps

Retry button for failed uploads. Auto-refreshes every 10 seconds.

### Users (`/users`)

User management with filter buttons (All / Pending Approval / Operators / Managers / Admins).

**Detail Panel** — edit role, approval status, active flag, assigned collections list.

## Data Layer

### API Client (`lib/api-client.ts`)

Custom fetch wrapper with:
- JWT auth (access + refresh tokens in localStorage)
- Automatic token refresh on 401 with retry
- Auth failure handler redirects to `/login`

### TanStack Query Hooks

Organized by domain in `lib/api/`:

| Module | Hooks |
|--------|-------|
| `dashboard.ts` | `useOverview`, `useActivity` |
| `collections.ts` | `useCollections`, `useCollection`, `useCreateCollection`, `useUpdateCollection`, `useAssignOperators` |
| `tasks.ts` | `useTasks`, `useTask`, `useCreateTask`, `useUpdateTask` |
| `stations.ts` | `useStations`, `useStation`, `useStationEvents`, `useApproveStation` |
| `users.ts` | `useUsers`, `useUser`, `useCreateUser`, `useUpdateUser`, `useUserCollections` |
| `uploads.ts` | `useUploads`, `useUploadSummary`, `useRetryUpload` |
| `qc.ts` | `useQcQueue`, `useQcResult`, `useUpdateQc`, `useBatchUpdateQc`, `useProxyVideoUrl` |

**Patterns**: centralized query keys, auto-invalidation on mutations, background refetch intervals (10s for stations, 30s for dashboard).

### WebSocket (`hooks/use-websocket.ts`)

Connects to `/api/v1/ws?token={jwt}` for real-time station status updates. Auto-reconnect with exponential backoff (1s to 30s). Invalidates station and dashboard queries on `station_update` messages.

## State Machines

Client-side state machine validation mirrors the API:

```typescript
COLLECTION_TRANSITIONS: draft → [assigned, cancelled], assigned → [in_progress, cancelled], ...
UPLOAD_TRANSITIONS: pending → [uploading, failed], uploading → [completed, failed], ...
QC_TRANSITIONS: pending → [auto_passed, flagged], flagged → [approved, rejected], ...
```

## Design System

The Verlet design system provides:
- **Glass cards**: `backdrop-blur` with 65% white opacity
- **Pink highlight**: `#d64d7a` for primary action buttons (`variant="highlight"`)
- **Status badges**: color-coded chips for all entity states
- **Metric cards**: icon + label + monospace value + color threshold
- **Radial gradient background**: mandatory full-page background
- **Fonts**: DM Sans (body), DM Serif Display (titles), JetBrains Mono (data)

## Development

```bash
bun dev          # Dev server with hot reload (port 3000)
bun start        # Production server
bun run build    # Build to dist/ with minification + sourcemaps
```

## File Structure

```
webapp/
├── package.json                    # Bun deps, scripts
├── build.ts                        # Custom Bun build script
├── tsconfig.json                   # TypeScript config (strict, bundler resolution)
├── src/
│   ├── index.html                  # SPA entry
│   ├── index.tsx                   # React root with router + query provider
│   ├── pages/
│   │   ├── dashboard.tsx           # Overview stats + activity feed
│   │   ├── tasks.tsx               # Task CRUD + creation wizard
│   │   ├── collections.tsx         # Collection management + bulk assign
│   │   ├── stations.tsx            # Fleet monitoring + approval
│   │   ├── qc.tsx                  # QC review queue + batch operations
│   │   ├── uploads.tsx             # Upload monitoring + retry
│   │   ├── users.tsx               # User management + approval
│   │   └── login.tsx               # Authentication
│   ├── components/
│   │   ├── layout.tsx              # App shell with sidebar navigation
│   │   ├── data-table/             # Reusable sortable/filterable table
│   │   └── ui/                     # shadcn/ui primitives
│   └── lib/
│       ├── api-client.ts           # JWT-aware fetch wrapper
│       ├── api/                    # TanStack Query hooks per domain
│       ├── types.ts                # TypeScript types + state machines
│       └── utils.ts                # Helpers
└── public/
    └── fonts/                      # DM Sans, DM Serif Display, JetBrains Mono
```
