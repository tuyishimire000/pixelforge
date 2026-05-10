# Phase 6: Manager Dashboard - Research

**Researched:** 2026-02-09
**Domain:** Next.js web dashboard, React 19, TanStack Table, shadcn/ui, Verlet design system, WebSocket real-time
**Confidence:** HIGH

## Summary

This phase delivers a full-featured manager dashboard as a Next.js web application within the existing monorepo. The dashboard consumes the existing FastAPI REST API and WebSocket endpoint, providing managers with task management, collection assignment, station monitoring, QC review, upload tracking, and operator management.

The standard approach is Next.js 15 (matching the ROADMAP specification) with React 19, Tailwind CSS v4 using the CSS-first `@theme inline` approach (identical to the station app), and shadcn/ui components from the `@verlet` registry for design consistency. TanStack Table provides the data table infrastructure for sortable/filterable lists, and TanStack Query handles server state management with cache invalidation and real-time updates.

Key findings: (1) Next.js 16 is now stable (shipped Oct 2025) with breaking changes including renamed middleware to proxy and async-only request APIs -- but the ROADMAP specifies Next.js 15, so we use Next.js 15 to avoid scope creep. (2) The existing API is largely sufficient but needs new endpoints for user management (`GET/POST/PATCH /users`), station events listing (`GET /stations/{id}/events`), and an enhanced dashboard overview. (3) The Verlet design system's CSS tokens, fonts, and component variants from `station/src/App.css` can be copied verbatim into the dashboard's CSS entry point. (4) The shadcn `Sheet` component (right-side slide-over) is the exact pattern for Linear-style detail panels.

**Primary recommendation:** Use Next.js 15 App Router with TanStack Query for data fetching, TanStack Table for data grids, shadcn `Sheet` for slide-over panels, and the `@verlet` shadcn registry for design-consistent components. Zustand is not needed -- TanStack Query handles server state, and React context handles minimal client state (auth, theme, sidebar).

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions
- Sidebar + top bar combo layout with persistent left sidebar (icons + labels), collapsible to icon-only
- Desktop-only, 1280px+ screens, no mobile/tablet
- Dark + light theme from day one, matching station app Verlet theme
- Reference feel: Linear -- clean, fast, minimal chrome, slide-over detail panels
- Stats cards at top of overview + chronological activity feed below
- Hybrid approach: sortable/filterable data tables for lists, row click opens slide-over detail panel
- Multi-step wizard for task creation (4 steps)
- Dedicated bulk assignment view for collections
- Inline status dropdown on table rows for quick collection status transitions
- Fraction only for collection progress: "12/50 episodes"
- Station fleet: sortable table with status dots (green/yellow/red/gray), columns: name, type, status, current operator, last heartbeat
- Station approval via slide-over detail panel with approve/reject buttons
- Station detail: tabbed slide-over (Overview | Events | Hardware)
- QC review: side-by-side layout (auto-check metrics left, proxy video right), approve/reject buttons
- QC batch mode available as toggle for experienced reviewers
- Upload monitoring: two-level view (station summary cards, drill-down to episode uploads)
- Manual retry button on failed uploads
- Operator management: self-registration + approval flow, CRUD endpoints, list with activity summary, active/inactive toggle
- Operator stats: throughput + quality metrics in detail panel Activity tab

### Claude's Discretion
- Top bar contents and layout
- Heartbeat staleness threshold
- Loading skeletons and empty states
- Exact spacing, typography, and component choices within Verlet
- Activity feed event types and formatting
- Error state handling across all views

### Deferred Ideas (OUT OF SCOPE)
- Operator self-service webapp (separate phase)
- Invite-based user onboarding with email infrastructure
</user_constraints>

## Standard Stack

### Core
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| Next.js | 15.x (latest 15.x) | React framework with App Router | ROADMAP specifies v15; 16 is available but would add migration overhead |
| React | 19.x | UI library | Ships with Next.js 15 App Router |
| TypeScript | ~5.8 | Type safety | Matches station app |
| Tailwind CSS | v4.x | Utility CSS | CSS-first `@theme inline`, matches station app exactly |
| shadcn/ui | latest | Component primitives | `@verlet` registry for design consistency |
| @tanstack/react-query | v5.x | Server state management | Caching, background refetch, mutations, optimistic updates |
| @tanstack/react-table | v8.x | Headless data tables | Sorting, filtering, pagination for all list views |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| lucide-react | latest | Icons | Same icon library as station app |
| class-variance-authority | ^0.7 | Variant-based component styling | Already used in Verlet components |
| clsx + tailwind-merge | latest | Class name merging | `cn()` utility, same as station |
| nuqs | latest | Type-safe URL search params | Filter/sort state in URL for shareable views |
| sonner | latest | Toast notifications | Non-blocking success/error feedback |
| @fontsource-variable/dm-sans | ^5.x | Body font | Verlet design system |
| @fontsource/dm-serif-display | ^5.x | Heading font | Verlet design system |
| @fontsource-variable/jetbrains-mono | ^5.x | Monospace font | Verlet design system |
| tw-animate-css | ^1.x | Tailwind animations | Used by shadcn components |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| Next.js 15 | Next.js 16 | 16 has breaking changes (middleware->proxy rename, async-only APIs). ROADMAP says 15. Not worth migration risk |
| TanStack Query | SWR | TanStack Query has better mutation support, devtools, and cache invalidation patterns |
| Zustand | TanStack Query alone | No client-only state needed beyond auth/theme/sidebar -- React context handles these |
| nuqs | Manual searchParams | nuqs gives type-safe URL state with zero boilerplate for table filters |

**Installation:**
```bash
cd dashboard
npx create-next-app@latest . --typescript --tailwind --eslint --app --src-dir --import-alias "@/*"
npm install @tanstack/react-query @tanstack/react-table
npm install lucide-react class-variance-authority clsx tailwind-merge nuqs sonner
npm install @fontsource-variable/dm-sans @fontsource/dm-serif-display @fontsource-variable/jetbrains-mono
npm install tw-animate-css
npx shadcn@latest init
# Then configure @verlet registry in components.json and add components
```

## Architecture Patterns

### Recommended Project Structure
```
dashboard/
├── src/
│   ├── app/                        # Next.js App Router pages
│   │   ├── layout.tsx              # Root layout (html, body, providers)
│   │   ├── page.tsx                # Dashboard overview
│   │   ├── login/
│   │   │   └── page.tsx            # Login page
│   │   ├── tasks/
│   │   │   └── page.tsx            # Task list + create wizard
│   │   ├── collections/
│   │   │   └── page.tsx            # Collection list + bulk assignment
│   │   ├── stations/
│   │   │   └── page.tsx            # Station fleet table
│   │   ├── qc/
│   │   │   └── page.tsx            # QC review queue
│   │   ├── uploads/
│   │   │   └── page.tsx            # Upload monitoring
│   │   └── users/
│   │       └── page.tsx            # Operator management
│   ├── components/
│   │   ├── ui/                     # shadcn/Verlet primitives
│   │   ├── layout/                 # Sidebar, TopBar, AppShell
│   │   ├── data-table/             # Reusable DataTable, column helpers
│   │   ├── detail-panels/          # Slide-over panels per entity
│   │   ├── forms/                  # Task wizard, collection create, etc.
│   │   └── dashboard/              # Overview-specific widgets
│   ├── lib/
│   │   ├── api-client.ts           # Fetch wrapper with auth headers
│   │   ├── api/                    # Per-resource API functions
│   │   │   ├── tasks.ts
│   │   │   ├── collections.ts
│   │   │   ├── stations.ts
│   │   │   ├── episodes.ts
│   │   │   ├── uploads.ts
│   │   │   ├── qc.ts
│   │   │   ├── users.ts
│   │   │   └── dashboard.ts
│   │   ├── websocket.ts            # WebSocket client for real-time updates
│   │   ├── utils.ts                # cn() utility
│   │   └── types.ts                # Shared TypeScript types matching API schemas
│   ├── hooks/
│   │   ├── use-auth.ts             # Auth context hook
│   │   └── use-websocket.ts        # WebSocket hook for real-time station updates
│   └── providers/
│       ├── query-provider.tsx      # TanStack Query provider
│       ├── auth-provider.tsx       # Auth context (JWT token management)
│       └── theme-provider.tsx      # Dark/light theme (same as station)
├── components.json                 # shadcn config with @verlet registry
├── next.config.ts
├── package.json
└── tsconfig.json
```

### Pattern 1: API Client with Auth
**What:** Typed fetch wrapper that handles JWT auth, token refresh, and error handling
**When to use:** Every API call from the dashboard

```typescript
// src/lib/api-client.ts
const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

class ApiClient {
  private accessToken: string | null = null;
  private refreshToken: string | null = null;

  setTokens(access: string, refresh: string) {
    this.accessToken = access;
    this.refreshToken = refresh;
  }

  async fetch<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(this.accessToken && { Authorization: `Bearer ${this.accessToken}` }),
        ...init?.headers,
      },
    });

    if (res.status === 401 && this.refreshToken) {
      // Token refresh logic
      await this.refresh();
      return this.fetch<T>(path, init);
    }

    if (!res.ok) throw new ApiError(res.status, await res.text());
    return res.json();
  }
}

export const apiClient = new ApiClient();
```

### Pattern 2: TanStack Query + Data Table
**What:** Server state fetching with TanStack Query feeding into TanStack Table
**When to use:** Every list view (collections, stations, episodes, uploads, users)

```typescript
// src/lib/api/collections.ts
export function useCollections() {
  return useQuery({
    queryKey: ["collections"],
    queryFn: () => apiClient.fetch<CollectionResponse[]>("/api/v1/collections"),
  });
}

// src/app/collections/page.tsx (client component)
"use client";
export default function CollectionsPage() {
  const { data, isLoading } = useCollections();
  const [selectedId, setSelectedId] = useState<string | null>(null);

  return (
    <>
      <DataTable
        columns={collectionColumns}
        data={data ?? []}
        isLoading={isLoading}
        onRowClick={(row) => setSelectedId(row.id)}
      />
      <Sheet open={!!selectedId} onOpenChange={() => setSelectedId(null)}>
        <SheetContent side="right" className="w-[540px]">
          {selectedId && <CollectionDetail id={selectedId} />}
        </SheetContent>
      </Sheet>
    </>
  );
}
```

### Pattern 3: Slide-Over Detail Panel (Linear-style)
**What:** shadcn Sheet component opening from the right with tabbed content
**When to use:** All entity detail views (stations, collections, users, QC items)

```typescript
// Sheet from the right, 540px wide, with tabs inside
<Sheet open={!!selectedId} onOpenChange={() => setSelectedId(null)}>
  <SheetContent side="right" className="w-[540px] sm:max-w-[540px]">
    <SheetHeader>
      <SheetTitle>{station.name}</SheetTitle>
    </SheetHeader>
    <Tabs defaultValue="overview">
      <TabsList>
        <TabsTrigger value="overview">Overview</TabsTrigger>
        <TabsTrigger value="events">Events</TabsTrigger>
        <TabsTrigger value="hardware">Hardware</TabsTrigger>
      </TabsList>
      <TabsContent value="overview">...</TabsContent>
      <TabsContent value="events">...</TabsContent>
      <TabsContent value="hardware">...</TabsContent>
    </Tabs>
  </SheetContent>
</Sheet>
```

### Pattern 4: WebSocket for Real-Time Updates
**What:** Client-side WebSocket connection that invalidates TanStack Query caches
**When to use:** Station status updates, collection progress

```typescript
// src/hooks/use-websocket.ts
"use client";
export function useStationWebSocket() {
  const queryClient = useQueryClient();

  useEffect(() => {
    const token = getAccessToken();
    if (!token) return;

    const ws = new WebSocket(
      `${WS_BASE}/api/v1/ws?token=${encodeURIComponent(token)}`
    );

    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.type === "station_update") {
        // Invalidate station queries to trigger refetch
        queryClient.invalidateQueries({ queryKey: ["stations"] });
        // Or set data directly for instant updates:
        queryClient.setQueryData(["stations"], msg.stations);
      }
    };

    return () => ws.close();
  }, [queryClient]);
}
```

### Pattern 5: Multi-Step Wizard Form
**What:** Controlled multi-step form with local state for task creation
**When to use:** Task creation wizard (4 steps)

```typescript
// Track step with useState, validate each step before advancing
const [step, setStep] = useState(0);
const [formData, setFormData] = useState<Partial<TaskCreate>>({});

const steps = [
  { title: "Name & Description", component: <StepNameDescription /> },
  { title: "Objects & Setup", component: <StepObjectsSetup /> },
  { title: "Robot Config", component: <StepRobotConfig /> },
  { title: "Review & Create", component: <StepReview /> },
];

// Use TanStack Query mutation for final submission
const createTask = useMutation({
  mutationFn: (data: TaskCreate) =>
    apiClient.fetch("/api/v1/tasks", { method: "POST", body: JSON.stringify(data) }),
  onSuccess: () => {
    queryClient.invalidateQueries({ queryKey: ["tasks"] });
    // close dialog, show toast
  },
});
```

### Anti-Patterns to Avoid
- **Client-side data fetching in Server Components:** All data fetching pages must be `"use client"` since the API requires auth tokens. Do NOT try to fetch on the server side.
- **Polling instead of WebSocket:** The API already has a WebSocket endpoint. Use it for station status instead of polling REST endpoints.
- **Zustand for server state:** Use TanStack Query for all API data. Zustand would duplicate cache management.
- **Custom table implementation:** Do NOT hand-roll sortable/filterable tables. Use TanStack Table with shadcn's Table component.
- **Separate router for each detail page:** Use Sheet slide-overs instead of `/stations/[id]` routes. Keeps the list visible and matches the Linear pattern.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Data tables with sort/filter | Custom table with sort logic | TanStack Table + shadcn Table | Handles column ordering, multi-sort, filter state, pagination, virtual scrolling |
| Server state caching | Custom fetch + useState | TanStack Query | Automatic cache invalidation, background refetch, loading/error states, devtools |
| Slide-over panels | Custom animated div | shadcn Sheet (Radix Dialog) | Focus management, keyboard dismiss, proper ARIA, backdrop click |
| Theme toggle | Custom localStorage | ThemeProvider (same as station) | System theme detection, class toggle, SSR-safe |
| Form validation | Manual if/else | React Hook Form or controlled form state | Step validation, field errors, dirty tracking |
| Toast notifications | Alert banners | sonner (shadcn Sonner) | Auto-dismiss, stack, undo support |
| URL filter state | Manual searchParams parsing | nuqs | Type-safe, serialization, history push/replace, debounced |
| Sidebar navigation | Custom div with links | shadcn Sidebar component | Collapsible, icon-only mode, keyboard shortcut (Cmd+B), mobile support |
| Tab panels | Custom tab implementation | shadcn Tabs (Radix) | ARIA tabs, keyboard navigation, proper panel association |

**Key insight:** The shadcn component library plus TanStack ecosystem covers 95% of the UI patterns needed. Building custom versions wastes time and loses accessibility.

## Common Pitfalls

### Pitfall 1: Verlet Design System Drift
**What goes wrong:** Dashboard looks different from station app because CSS tokens diverge
**Why it happens:** Different CSS file, possibly different component versions
**How to avoid:** Copy `station/src/App.css` CSS variables verbatim into the dashboard's `globals.css`. Use `npx shadcn@latest add @verlet/<component>` to install from the same registry. Never manually modify Verlet component files.
**Warning signs:** Different pink accent hex, different glass-blur values, different border-radius

### Pitfall 2: Auth Token Management in Client Components
**What goes wrong:** Tokens lost on page refresh, infinite redirect loops, stale tokens
**Why it happens:** Next.js App Router uses server and client boundaries; auth state must persist client-side
**How to avoid:** Store tokens in `localStorage` (not cookies for this SPA-like pattern). Create an `AuthProvider` context. All API calls go through a centralized `apiClient` that handles refresh automatically. Protect routes with a layout-level auth check.
**Warning signs:** Login works but page refresh loses session

### Pitfall 3: Next.js 15 Async Request APIs
**What goes wrong:** Build errors accessing `params` or `searchParams` synchronously
**Why it happens:** Next.js 15 made params/searchParams async (must `await` them)
**How to avoid:** Always `await params` and `await searchParams` in server components. For client components, use the `useParams()` and `useSearchParams()` hooks instead.
**Warning signs:** TypeScript errors about Promise types on params

### Pitfall 4: WebSocket Connection Lifecycle
**What goes wrong:** Multiple WebSocket connections, leaked connections on navigation, reconnect storms
**Why it happens:** React strict mode double-mounts effects, navigation re-renders components
**How to avoid:** Single WebSocket connection managed at the layout level (not per-page). Include cleanup in useEffect return. Implement reconnect with exponential backoff. Use a ref to track connection state.
**Warning signs:** Network tab shows multiple WS connections

### Pitfall 5: TanStack Table Re-renders
**What goes wrong:** Entire table re-renders on every data update, laggy UI
**Why it happens:** Column definitions recreated on every render
**How to avoid:** Define columns outside the component (top-level `const`) or memoize with `useMemo`. Use stable references for cell renderers.
**Warning signs:** React DevTools shows table rows re-rendering when data hasn't changed

### Pitfall 6: Bulk Operations Without Optimistic Updates
**What goes wrong:** UI feels slow after bulk assignment or batch QC approve
**Why it happens:** Waiting for server response before updating UI
**How to avoid:** Use TanStack Query's `onMutate` for optimistic updates. Rollback on error.
**Warning signs:** Buttons feel unresponsive, spinner shows for every action

### Pitfall 7: CORS Misconfiguration
**What goes wrong:** Dashboard can't reach the API
**Why it happens:** API CORS origins list doesn't include the dashboard URL
**How to avoid:** The API config already includes `http://localhost:3000` in `cors_origins`. For production, add the dashboard's domain. Next.js default port is 3000.
**Warning signs:** Browser console shows CORS errors

## Code Examples

### Verlet CSS for Dashboard (copy from station)
```css
/* dashboard/src/app/globals.css */
@import "tailwindcss";
@import "tw-animate-css";
@import "@fontsource-variable/dm-sans";
@import "@fontsource/dm-serif-display";
@import "@fontsource-variable/jetbrains-mono";

@custom-variant dark (&:is(.dark *));

:root {
  /* Copy ALL tokens from station/src/App.css verbatim */
  --background: #f4f4f6;
  --foreground: #1c1c1e;
  --card: rgba(255, 255, 255, 0.65);
  /* ... all Verlet tokens ... */
  --highlight: #d64d7a;
  --glass: rgba(255, 255, 255, 0.65);
  --glass-blur: 20px;
  /* ... etc */
}

.dark {
  /* Copy dark mode tokens from station/src/App.css */
  --background: #0a0a0c;
  /* ... all dark tokens ... */
}

@theme inline {
  /* Copy @theme inline block from station/src/App.css */
  --color-background: var(--background);
  /* ... all mappings ... */
  --font-sans: 'DM Sans Variable', sans-serif;
  --font-serif: 'DM Serif Display', serif;
  --font-mono: 'JetBrains Mono Variable', monospace;
}

@layer base {
  * {
    @apply border-border outline-ring/50;
  }
  body {
    @apply bg-background text-foreground font-sans;
    font-size: 14px;
  }
  .font-serif {
    font-size-adjust: 0.54;
    line-height: 1.1;
  }
  /* Verlet pink radial gradient background */
  body::before {
    content: "";
    position: fixed;
    inset: 0;
    z-index: -1;
    background: radial-gradient(ellipse at 0% 0%, color-mix(in srgb, var(--highlight) 3.5%, transparent) 0%, transparent 60%);
    pointer-events: none;
  }
}
```

### Dashboard components.json
```json
{
  "$schema": "https://ui.shadcn.com/schema.json",
  "style": "new-york",
  "rsc": false,
  "tsx": true,
  "tailwind": {
    "config": "",
    "css": "src/app/globals.css",
    "baseColor": "neutral",
    "cssVariables": true
  },
  "aliases": {
    "components": "@/components",
    "utils": "@/lib/utils",
    "ui": "@/components/ui",
    "lib": "@/lib",
    "hooks": "@/hooks"
  },
  "iconLibrary": "lucide",
  "registries": {
    "@verlet": {
      "url": "https://styles.verlet.co/r/{name}.json",
      "headers": {
        "Authorization": "Bearer 614076207af6405fd0e62bf8a5d8494a8587db3121bd973229407629c40e1dbd"
      }
    }
  }
}
```

### Reusable DataTable Component
```typescript
// src/components/data-table/data-table.tsx
"use client";

import {
  ColumnDef,
  SortingState,
  ColumnFiltersState,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  getFilteredRowModel,
  getPaginationRowModel,
  useReactTable,
} from "@tanstack/react-table";
import {
  Table, TableBody, TableCell, TableHead, TableHeader, TableRow,
} from "@/components/ui/table";
import { Skeleton } from "@/components/ui/skeleton";

interface DataTableProps<TData, TValue> {
  columns: ColumnDef<TData, TValue>[];
  data: TData[];
  isLoading?: boolean;
  onRowClick?: (row: TData) => void;
  searchColumn?: string;
  searchValue?: string;
}

export function DataTable<TData, TValue>({
  columns, data, isLoading, onRowClick, searchColumn, searchValue,
}: DataTableProps<TData, TValue>) {
  const [sorting, setSorting] = useState<SortingState>([]);
  const [columnFilters, setColumnFilters] = useState<ColumnFiltersState>([]);

  const table = useReactTable({
    data,
    columns,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    onSortingChange: setSorting,
    onColumnFiltersChange: setColumnFilters,
    state: { sorting, columnFilters },
  });

  if (isLoading) {
    return <TableSkeleton columns={columns.length} rows={8} />;
  }

  return (
    <Table>
      <TableHeader>
        {table.getHeaderGroups().map((headerGroup) => (
          <TableRow key={headerGroup.id}>
            {headerGroup.headers.map((header) => (
              <TableHead
                key={header.id}
                onClick={header.column.getToggleSortingHandler()}
                className={header.column.getCanSort() ? "cursor-pointer select-none" : ""}
              >
                {flexRender(header.column.columnDef.header, header.getContext())}
              </TableHead>
            ))}
          </TableRow>
        ))}
      </TableHeader>
      <TableBody>
        {table.getRowModel().rows.map((row) => (
          <TableRow
            key={row.id}
            onClick={() => onRowClick?.(row.original)}
            className={onRowClick ? "cursor-pointer hover:bg-hover" : ""}
          >
            {row.getVisibleCells().map((cell) => (
              <TableCell key={cell.id}>
                {flexRender(cell.column.columnDef.cell, cell.getContext())}
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
```

### Station Status Dot
```typescript
// Status dot matching the design spec
function StatusDot({ status }: { status: string }) {
  const colors: Record<string, string> = {
    active: "bg-success",
    idle: "bg-warning",
    error: "bg-destructive",
    offline: "bg-muted-foreground/40",
  };
  return (
    <span className={cn(
      "inline-block size-2.5 rounded-full",
      colors[status] ?? colors.offline
    )} />
  );
}
```

### Heartbeat Staleness Calculation
```typescript
// Recommended threshold: 15 seconds (3 missed heartbeats at 5s interval)
const STALE_THRESHOLD_MS = 15_000;

function isStale(lastHeartbeat: string | null): boolean {
  if (!lastHeartbeat) return true;
  return Date.now() - new Date(lastHeartbeat).getTime() > STALE_THRESHOLD_MS;
}

// Display: "3s ago", "2m ago", "offline"
function heartbeatAge(lastHeartbeat: string | null): string {
  if (!lastHeartbeat) return "never";
  const age = Date.now() - new Date(lastHeartbeat).getTime();
  if (age < 60_000) return `${Math.round(age / 1000)}s ago`;
  if (age < 3_600_000) return `${Math.round(age / 60_000)}m ago`;
  return "offline";
}
```

## API Gaps (New Endpoints Needed)

The existing API covers most needs, but these endpoints are missing and must be added as part of this phase or as a prerequisite:

### User Management Endpoints (Required)
```
GET    /api/v1/users                    # List all users (manager/admin only)
POST   /api/v1/users                    # Create user (manager/admin) or self-register
PATCH  /api/v1/users/{id}               # Update user (toggle active, change role)
POST   /api/v1/auth/register            # Self-registration (creates pending user)
```
**Current state:** Only `POST /auth/login`, `POST /auth/refresh`, `GET /auth/me` exist. No user listing or management.

### Station Events Listing (Required)
```
GET    /api/v1/stations/{id}/events     # List events for a station (paginated)
       ?limit=50&offset=0&event_type=heartbeat
```
**Current state:** Events can be created via `POST /stations/{id}/events` but there is no GET endpoint to list them.

### Enhanced Dashboard Overview (Required)
```
GET    /api/v1/dashboard/overview       # Needs: episodes_today count, uploads_pending count
GET    /api/v1/dashboard/activity       # Recent activity feed (cross-entity events)
```
**Current state:** Overview exists but is missing `episodes_today` and `uploads_pending` counts. No activity feed endpoint.

### Upload Retry (Required)
```
POST   /api/v1/dataset-uploads/{id}/retry   # Reset failed upload to pending
```
**Current state:** Can be done via PATCH (set status back to "pending" -- the state machine allows failed->pending), but a dedicated endpoint is cleaner.

### Bulk Collection Assignment (Nice to have)
```
POST   /api/v1/collections/bulk-assign   # Assign operator+station to multiple collections
       body: { collection_ids: [...], operator_id: "...", station_id: "..." }
```
**Current state:** Would require N PATCH calls. A bulk endpoint reduces round-trips.

## shadcn Components to Install

These components are needed from the `@verlet` registry:

| Component | Usage |
|-----------|-------|
| `button` | Primary, outline, ghost, highlight, destructive variants (already styled by Verlet) |
| `card` | Stats cards, summary panels |
| `badge` | Status badges (pill, inline, chip variants) |
| `table` | Base table rendering for DataTable |
| `sheet` | Right-side slide-over panels for entity details |
| `tabs` | Tabbed content in detail panels |
| `sidebar` | Main navigation sidebar with collapsible mode |
| `dropdown-menu` | Status transition dropdowns, user menu |
| `select` | Operator/station assignment dropdowns |
| `dialog` | Task creation wizard modal, confirmation dialogs |
| `input` | Form fields, search |
| `textarea` | Description fields, notes |
| `tooltip` | Icon button labels, truncated text |
| `skeleton` | Loading states for all views |
| `breadcrumb` | Top bar breadcrumb navigation |
| `separator` | Visual dividers |
| `progress` | Upload progress (if needed beyond fraction text) |
| `command` | Command palette for quick navigation (optional) |
| `alert` | Error/warning states |
| `scroll-area` | Scrollable panels within fixed layouts |
| `avatar` | Operator avatars in assignment views |
| `sonner` | Toast notifications |

Install from Verlet registry:
```bash
npx shadcn@latest add @verlet/button @verlet/card @verlet/badge @verlet/table \
  @verlet/sheet @verlet/tabs @verlet/sidebar @verlet/dropdown-menu @verlet/select \
  @verlet/dialog @verlet/input @verlet/textarea @verlet/tooltip @verlet/skeleton \
  @verlet/breadcrumb @verlet/separator @verlet/progress @verlet/command \
  @verlet/alert @verlet/scroll-area @verlet/avatar @verlet/sonner
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| `tailwind.config.js` | CSS-first `@theme inline` (Tailwind v4) | Early 2025 | No config file needed, tokens in CSS |
| Pages Router | App Router (Next.js 13+) | 2023-2025 | Layouts, server components, streaming |
| SWR | TanStack Query v5 | 2024 | Better mutation handling, offline support |
| Custom modal/drawer | shadcn Sheet + Dialog | 2024 | Standardized, accessible, composable |
| Manual table sort | TanStack Table v8 | 2023 | Headless, plugin-based, type-safe |
| `middleware.ts` (Next.js 16) | Still `middleware.ts` in Next.js 15 | N/A | Using 15 per ROADMAP, no rename needed |

**Deprecated/outdated:**
- `getServerSideProps` / `getStaticProps`: Use App Router `page.tsx` with async functions or client components with TanStack Query
- `tailwind.config.js`: Replaced by CSS-first `@theme inline` in Tailwind v4
- Global state for server data: TanStack Query replaces Zustand/Redux for API-fetched data

## State Machines (Reference for UI)

The dashboard must respect these existing state machine transitions when displaying status dropdowns:

### Collection Status
```
draft -> [assigned, cancelled]
assigned -> [in_progress, cancelled]
in_progress -> [paused, completed, cancelled]
paused -> [in_progress, cancelled]
completed -> (terminal)
cancelled -> (terminal)
```

### QC Status
```
pending -> [auto_passed, flagged]
auto_passed -> [approved]
flagged -> [approved, rejected]
rejected -> (terminal)
approved -> (terminal)
```

### Upload Status
```
pending -> [uploading, failed]
uploading -> [completed, failed]
completed -> [verified]
failed -> [pending]  (retry)
verified -> (terminal)
```

## Heartbeat Staleness Threshold (Claude's Discretion)

**Recommendation: 15 seconds** (3 missed heartbeats)

Rationale: Heartbeats arrive every 5 seconds. A single missed heartbeat (5-10s) can be network jitter. Three consecutive misses (15s) strongly indicates the station is unreachable. The dashboard should show:
- **Green (active):** last heartbeat < 15s ago
- **Yellow (idle):** station status is "idle" AND last heartbeat < 15s ago
- **Red (error):** station status is "error" AND last heartbeat < 15s ago
- **Gray (offline):** last heartbeat >= 15s ago OR never heartbeated

## Activity Feed Event Types (Claude's Discretion)

**Recommended event types for the overview activity feed:**

| Event Type | Icon | Message Template | Source |
|------------|------|------------------|--------|
| station_registered | Monitor | "Station {name} registered" | stations table (new row) |
| station_approved | CheckCircle | "Station {name} approved" | stations.approval_status change |
| station_offline | WifiOff | "Station {name} went offline" | heartbeat staleness detection |
| collection_created | Plus | "Collection {name} created for task {task}" | collections table |
| collection_assigned | UserPlus | "Collection {name} assigned to {operator}" | collections.assigned_operator_id change |
| collection_completed | Check | "Collection {name} completed ({n}/{n} episodes)" | collections.status -> completed |
| episode_recorded | Circle | "{operator} recorded episode {n} for {collection}" | episodes table (new row) |
| qc_flagged | AlertTriangle | "Episode {n} flagged for QC review" | qc_results.status -> flagged |
| qc_approved | CheckCircle | "Episode {n} QC approved" | qc_results.status -> approved |
| upload_completed | Upload | "Episode {n} upload completed" | dataset_uploads.status -> completed |
| upload_failed | XCircle | "Episode {n} upload failed: {error}" | dataset_uploads.status -> failed |
| user_registered | UserPlus | "New user {name} registered (pending approval)" | users table |

**Implementation:** A dedicated `GET /api/v1/dashboard/activity` endpoint that unions recent station_events, collection status changes, and upload status changes, sorted chronologically.

## Open Questions

1. **Self-registration user flow:**
   - What approval_status field to add to User model? The User model currently has `is_active` (bool) but no `pending/approved/rejected` status like stations have.
   - Recommendation: Add an `approval_status` enum to users (`pending`, `approved`, `rejected`) and keep `is_active` for manager toggle. Self-registered users start as `pending` + `is_active=false`. Approval sets `approval_status=approved` + `is_active=true`.

2. **Activity feed implementation:**
   - No centralized event/audit log table exists. Station events exist but are station-specific.
   - Recommendation: Query multiple tables with UNION and ORDER BY created_at for the MVP. If performance becomes an issue, add an `activity_events` table later.

3. **Proxy video streaming for QC:**
   - QC review needs to display proxy videos from MinIO. The `proxy_video_key` field exists in `qc_results`, but no presigned URL endpoint exists.
   - Recommendation: Add `GET /api/v1/qc/{id}/proxy-url` that returns a MinIO presigned URL. This is likely a Phase 5/QC pipeline concern, but the dashboard UI should be built to accept a video URL.

4. **Next.js package manager:**
   - Station app uses Bun. The dashboard could use Bun or npm.
   - Recommendation: Use Bun for consistency with the station app, but npm works fine too. Not a critical decision.

## Sources

### Primary (HIGH confidence)
- Station app codebase (`station/`) -- Verlet design system tokens, component patterns, `components.json` configuration
- API codebase (`api/`) -- all existing models, schemas, routers, state machines
- `PLATFORM_DESIGN.md` -- architecture overview, phase descriptions, data model

### Secondary (MEDIUM confidence)
- [Next.js 15 Official Blog](https://nextjs.org/blog/next-15) -- async request APIs, React 19 support
- [Next.js 16 Upgrade Guide](https://nextjs.org/docs/app/guides/upgrading/version-16) -- breaking changes confirmed (middleware->proxy, async-only APIs)
- [shadcn/ui Data Table Documentation](https://ui.shadcn.com/docs/components/radix/data-table) -- TanStack Table integration pattern
- [shadcn/ui Sheet Component](https://ui.shadcn.com/docs/components/radix/sheet) -- slide-over panel API
- [shadcn/ui Sidebar Component](https://ui.shadcn.com/docs/components/radix/sidebar) -- collapsible sidebar API
- [TanStack Table Sorting Guide](https://tanstack.com/table/latest/docs/guide/sorting) -- sorting/filtering implementation
- [TanStack Query SSR Guide](https://tanstack.com/query/v5/docs/react/guides/advanced-ssr) -- Next.js App Router integration
- [nuqs URL State Management](https://nuqs.dev) -- type-safe search params for React

### Tertiary (LOW confidence)
- Community examples of shadcn admin dashboards with Next.js 16 (confirms compatibility)
- WebSearch results for Linear-style dashboard patterns

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH -- verified against station app's working Tailwind v4 + shadcn + Verlet setup
- Architecture: HIGH -- patterns are well-established (TanStack Query + Table, shadcn Sheet)
- API gaps: HIGH -- verified by reading every existing router and schema in the codebase
- Verlet design system: HIGH -- CSS tokens and component files inspected directly from station/src
- Pitfalls: MEDIUM -- based on framework documentation and common Next.js patterns
- Activity feed design: MEDIUM -- reasonable recommendation but not validated against real data volume

**Research date:** 2026-02-09
**Valid until:** 2026-03-09 (30 days -- stable ecosystem, no fast-moving dependencies)
