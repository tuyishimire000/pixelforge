# CI/CD Pipeline Plan — Verlet Server (Teleop Manager)

*Generated: 2026-03-02*

---

## 1. Current State Analysis

### What Exists ✅

| Area | Status | Details |
|------|--------|---------|
| **Backend CI** | ✅ Solid | `quality.yml` — lint-imports, pytest, alembic migrate, schema drift check against Postgres 16 |
| **Railway Deploy** | ✅ Working | `railway.toml` + 2 Dockerfiles (cloud, gpu). 3 services: API, arq worker, taskiq GPU worker |
| **Dockerfiles** | ✅ Production-ready | `Dockerfile.cloud` (lean), `Dockerfile.gpu` (with ML deps), `Dockerfile.sync` (MinIO→R2) |
| **Facility Setup** | ✅ Scripted | `facility-setup.sh`, `setup-station.sh` for on-prem MinIO |
| **Backend Tests** | ✅ Comprehensive | 30+ test files in `backend/testing-new/api-tests/` |
| **Dora Tests** | ✅ Some | `test_ipc_protocol.py`, `test_ipc_schema.py` |

### What's Missing ❌

| Area | Gap | Impact |
|------|-----|--------|
| **Frontend CI** | ❌ None | Webapp and Station have zero CI checks |
| **Linting/Formatting** | ❌ No Python lint (ruff) | Style inconsistencies, no auto-fix |
| **Type Checking** | ❌ No mypy/pyright, no tsc --noEmit | Type errors only caught at runtime |
| **Security Scanning** | ❌ No dep audits | Vulnerable dependencies go unnoticed |
| **Station Builds** | ❌ No Tauri CI | Can't verify Rust+TS builds compile |
| **Docker Build CI** | ❌ Not verified in CI | Broken Dockerfiles only caught on deploy |
| **CD Automation** | ⚠️ Manual Railway deploys | No auto-deploy on merge to main |
| **Caching** | ❌ No pip/uv cache | CI reinstalls everything every run (~2-3 min wasted) |
| **Dora CI** | ❌ Tests not in CI | Dora tests exist but aren't run |
| **Coverage** | ❌ No reporting | No visibility into test coverage trends |

### Component Map

```
verlet-server/
└── teleop-manager/
    ├── backend/                    # Python 3.12, FastAPI, SQLAlchemy 2
    │   ├── gateway/                # API entrypoint
    │   ├── services/               # 17 service modules
    │   ├── core/                   # Domain logic (19 bounded contexts)
    │   ├── tests/                  # Unit/integration tests (pytest)
    │   ├── testing-new/api-tests/  # 30+ API integration tests
    │   └── products/station/dora/  # Dora operators + Rust recorder (PyO3)
    ├── frontend/
    │   ├── webapp/                 # Bun + React 19, TanStack, Tailwind 4
    │   └── station/                # Tauri 2 (Rust + React 19, Vite 7)
    ├── deploy/
    │   ├── Dockerfile.cloud        # API + Worker
    │   ├── Dockerfile.gpu          # GPU Worker
    │   ├── railway.toml            # Railway config
    │   └── start.sh                # Entrypoint script
    └── docker-compose.minio.yml    # Local MinIO
```

---

## 2. Proposed Pipeline Architecture

```
                          ┌─────────────────────────────────────────────┐
                          │              GitHub Events                   │
                          │  push (any branch) │ PR (to main) │ tag     │
                          └─────────┬──────────┴──────┬───────┴────┬────┘
                                    │                 │            │
                    ┌───────────────▼─────────────────▼────┐       │
                    │         CI: quality.yml (existing)    │       │
                    │  ┌──────────┐ ┌────────┐ ┌────────┐  │       │
                    │  │lint-imports│ │ pytest │ │alembic │  │       │
                    │  └──────────┘ └────────┘ └────────┘  │       │
                    │  ┌──────────────┐                     │       │
                    │  │schema-drift  │                     │       │
                    │  └──────────────┘                     │       │
                    └──────────────────────────────────────-┘       │
                                                                    │
  ┌─────────────────────────────────────────────────────────┐       │
  │              CI: frontend.yml (NEW)                     │       │
  │  ┌──────────────┐ ┌────────────┐ ┌──────────────────┐  │       │
  │  │webapp: build  │ │webapp: lint│ │webapp: typecheck │  │       │
  │  └──────────────┘ └────────────┘ └──────────────────┘  │       │
  └─────────────────────────────────────────────────────────┘       │
                                                                    │
  ┌─────────────────────────────────────────────────────────┐       │
  │              CI: lint.yml (NEW)                          │       │
  │  ┌──────────┐ ┌──────────┐ ┌──────────────┐            │       │
  │  │ruff check│ │ruff format│ │pip-audit     │            │       │
  │  └──────────┘ └──────────┘ └──────────────┘            │       │
  └─────────────────────────────────────────────────────────┘       │
                                                                    │
  ┌─────────────────────────────────────────────────────────┐       │
  │              CI: station.yml (NEW — on path change)     │       │
  │  ┌──────────────┐ ┌──────────────┐                      │       │
  │  │cargo check   │ │tsc --noEmit  │                      │       │
  │  └──────────────┘ └──────────────┘                      │       │
  └─────────────────────────────────────────────────────────┘       │
                                                                    │
                          ┌─────────────────────────────────────────┤
                          │            CD: deploy.yml (NEW)         │
                          │                                         │
                          │  on: push to main                       │
                          │  ┌──────────────┐ ┌─────────────────┐  │
                          │  │Railway deploy │ │Docker build test│  │
                          │  │(via webhook)  │ │(verify builds)  │  │
                          │  └──────────────┘ └─────────────────┘  │
                          │                                         │
                          │  on: tag v*                              │
                          │  ┌──────────────────────────────────┐  │
                          │  │Tauri build (Linux .deb/.AppImage)│  │
                          │  │→ GitHub Release artifacts         │  │
                          │  └──────────────────────────────────┘  │
                          └─────────────────────────────────────────┘
```

---

## 3. Phase-by-Phase Implementation

### Phase 1: Enhance Existing Backend CI (1-2 hours)

**Goal:** Add linting, caching, and coverage to the existing `quality.yml`.

**File: `.github/workflows/quality.yml`** (modify existing)

Changes:
- Add `uv` caching (saves ~2 min per run)
- Add `ruff check` and `ruff format --check` steps
- Add coverage reporting with `pytest --cov`
- Add `pip-audit` security scan

```yaml
name: Quality Gates

on:
  push:
    branches: ["**"]
  pull_request:
    branches: [main]

jobs:
  quality-gates:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: teleop-manager/backend

    services:
      postgres:
        image: postgres:16
        env:
          POSTGRES_USER: test
          POSTGRES_PASSWORD: test
          POSTGRES_DB: teleop_test
        ports:
          - 5432:5432
        options: >-
          --health-cmd "pg_isready -U test -d teleop_test"
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5

    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install uv
        uses: astral-sh/setup-uv@v4

      - name: Cache uv
        uses: actions/cache@v4
        with:
          path: ~/.cache/uv
          key: uv-${{ runner.os }}-${{ hashFiles('teleop-manager/backend/uv.lock') }}
          restore-keys: uv-${{ runner.os }}-

      - name: Install dependencies
        run: uv sync --frozen --extra dev

      - name: Lint (ruff check)
        run: uv run ruff check .

      - name: Format (ruff format --check)
        run: uv run ruff format --check .

      - name: Architectural boundaries (lint-imports)
        run: PYTHONPATH=. uv run lint-imports --config api/pyproject.toml

      - name: Test suite (pytest + coverage)
        env:
          TELEOP_TEST_DATABASE_URL: postgresql+asyncpg://test:test@localhost:5432/teleop_test
          TELEOP_RATE_LIMIT_ENABLED: "false"
        run: |
          PYTHONPATH=. uv run python -m pytest tests/ -v --tb=short \
            --cov=core --cov=services --cov=gateway \
            --cov-report=term-missing --cov-report=xml

      - name: Apply migrations
        working-directory: teleop-manager
        env:
          TELEOP_DATABASE_URL: postgresql+asyncpg://test:test@localhost:5432/teleop_test
        run: PYTHONPATH=backend uv run alembic -c backend/api/alembic.ini upgrade head

      - name: Schema drift check
        working-directory: teleop-manager
        env:
          TELEOP_DATABASE_URL: postgresql+asyncpg://test:test@localhost:5432/teleop_test
        run: PYTHONPATH=backend backend/scripts/check-schema-drift.sh

      - name: Security audit
        run: uv run pip-audit
        continue-on-error: true  # advisory only initially
```

**Prerequisites:**
- Add `ruff`, `pip-audit`, `pytest-cov` to `[project.optional-dependencies] dev`

---

### Phase 2: Frontend CI (1-2 hours)

**Goal:** Verify webapp builds and passes type checking on every push.

**File: `.github/workflows/frontend.yml`** (new)

```yaml
name: Frontend

on:
  push:
    branches: ["**"]
    paths:
      - "teleop-manager/frontend/webapp/**"
      - ".github/workflows/frontend.yml"
  pull_request:
    branches: [main]
    paths:
      - "teleop-manager/frontend/webapp/**"

jobs:
  webapp:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: teleop-manager/frontend/webapp

    steps:
      - uses: actions/checkout@v4

      - uses: oven-sh/setup-bun@v2
        with:
          bun-version: latest

      - name: Install dependencies
        run: bun install --frozen-lockfile

      - name: Type check
        run: bun run tsc --noEmit
        continue-on-error: true  # enable strict later

      - name: Build
        run: bun run build
```

**Triggers:** Only runs when webapp files change (path filter).

---

### Phase 3: Station Build Verification (2-3 hours)

**Goal:** Verify Tauri (Rust + TS) compiles on every relevant change.

**File: `.github/workflows/station.yml`** (new)

```yaml
name: Station

on:
  push:
    branches: ["**"]
    paths:
      - "teleop-manager/frontend/station/**"
      - ".github/workflows/station.yml"
  pull_request:
    branches: [main]
    paths:
      - "teleop-manager/frontend/station/**"

jobs:
  check:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: teleop-manager/frontend/station

    steps:
      - uses: actions/checkout@v4

      - uses: oven-sh/setup-bun@v2

      - name: Install frontend deps
        run: bun install --frozen-lockfile

      - name: TypeScript check
        run: bun run tsc --noEmit

      - name: Install system deps (Tauri)
        run: |
          sudo apt-get update
          sudo apt-get install -y libwebkit2gtk-4.1-dev \
            libappindicator3-dev librsvg2-dev patchelf

      - uses: dtolnay/rust-toolchain@stable

      - name: Cache Cargo
        uses: actions/cache@v4
        with:
          path: |
            ~/.cargo/registry
            ~/.cargo/git
            teleop-manager/frontend/station/src-tauri/target
          key: cargo-station-${{ runner.os }}-${{ hashFiles('teleop-manager/frontend/station/src-tauri/Cargo.lock') }}
          restore-keys: cargo-station-${{ runner.os }}-

      - name: Cargo check
        working-directory: teleop-manager/frontend/station/src-tauri
        run: cargo check

      - name: Cargo clippy
        working-directory: teleop-manager/frontend/station/src-tauri
        run: cargo clippy -- -D warnings
        continue-on-error: true  # advisory initially
```

---

### Phase 4: Docker Build Verification (1 hour)

**Goal:** Ensure Dockerfiles build successfully before deploy.

**File: `.github/workflows/docker.yml`** (new)

```yaml
name: Docker Build

on:
  push:
    branches: [main]
    paths:
      - "teleop-manager/backend/**"
      - "teleop-manager/deploy/**"
  pull_request:
    branches: [main]
    paths:
      - "teleop-manager/backend/**"
      - "teleop-manager/deploy/**"

jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        dockerfile: [Dockerfile.cloud, Dockerfile.gpu]
    steps:
      - uses: actions/checkout@v4

      - name: Build ${{ matrix.dockerfile }}
        run: |
          docker build \
            -f teleop-manager/deploy/${{ matrix.dockerfile }} \
            teleop-manager/
```

---

### Phase 5: Continuous Deployment (1-2 hours)

**Goal:** Auto-deploy API to Railway on merge to main. Tauri release builds on tags.

**File: `.github/workflows/deploy.yml`** (new)

```yaml
name: Deploy

on:
  push:
    branches: [main]

jobs:
  deploy-railway:
    runs-on: ubuntu-latest
    needs: []  # runs after quality gates pass (branch protection)
    steps:
      - uses: actions/checkout@v4

      - name: Deploy to Railway
        env:
          RAILWAY_TOKEN: ${{ secrets.RAILWAY_TOKEN }}
        run: |
          npm install -g @railway/cli
          railway up --service api
```

**File: `.github/workflows/release.yml`** (new — for Station releases)

```yaml
name: Release Station

on:
  push:
    tags: ["v*"]

permissions:
  contents: write

jobs:
  build-station:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: teleop-manager/frontend/station

    steps:
      - uses: actions/checkout@v4

      - uses: oven-sh/setup-bun@v2
      - run: bun install --frozen-lockfile

      - name: Install system deps
        run: |
          sudo apt-get update
          sudo apt-get install -y libwebkit2gtk-4.1-dev \
            libappindicator3-dev librsvg2-dev patchelf

      - uses: dtolnay/rust-toolchain@stable

      - name: Cache Cargo
        uses: actions/cache@v4
        with:
          path: |
            ~/.cargo/registry
            ~/.cargo/git
            teleop-manager/frontend/station/src-tauri/target
          key: cargo-release-${{ runner.os }}-${{ hashFiles('teleop-manager/frontend/station/src-tauri/Cargo.lock') }}

      - name: Build Tauri app
        run: bun run tauri build

      - name: Upload to GitHub Release
        uses: softprops/action-gh-release@v2
        with:
          files: |
            teleop-manager/frontend/station/src-tauri/target/release/bundle/deb/*.deb
            teleop-manager/frontend/station/src-tauri/target/release/bundle/appimage/*.AppImage
```

---

### Phase 6: Dora Tests in CI (30 min)

Add Dora tests to `quality.yml` as a separate job:

```yaml
  dora-tests:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: teleop-manager/backend/products/station/dora
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - uses: astral-sh/setup-uv@v4
      - run: uv sync --frozen
      - run: PYTHONPATH=. uv run python -m pytest tests/ -v
```

---

## 4. Summary of All Workflow Files

| File | Trigger | Jobs | Est. Duration |
|------|---------|------|---------------|
| `quality.yml` (enhanced) | push *, PR→main | lint, test, migrate, drift, audit | ~4 min |
| `frontend.yml` (new) | push/PR when webapp changes | typecheck, build | ~1 min |
| `station.yml` (new) | push/PR when station changes | tsc, cargo check, clippy | ~5 min (cached) |
| `docker.yml` (new) | push main/PR when backend changes | build cloud + gpu images | ~3 min |
| `deploy.yml` (new) | push main | Railway deploy | ~2 min |
| `release.yml` (new) | tag v* | Tauri build → GitHub Release | ~8 min |

---

## 5. Required Secrets & Prerequisites

| Secret | Where | Purpose |
|--------|-------|---------|
| `RAILWAY_TOKEN` | GitHub Secrets | Railway CLI deploy |
| *(none needed)* | — | All CI jobs use only public deps |

### Dev Dependencies to Add

In `teleop-manager/backend/pyproject.toml` `[project.optional-dependencies] dev`:
```
"ruff>=0.9.0",
"pip-audit>=2.7.0",
"pytest-cov>=6.0.0",
```

### Branch Protection Rules (GitHub Settings)

Set on `main`:
- ✅ Require status checks: `quality-gates`, `webapp`
- ✅ Require branches to be up to date
- ✅ Require PR reviews (optional, team preference)

---

## 6. Implementation Timeline

| Phase | Work | Time |
|-------|------|------|
| **Phase 1** | Enhance quality.yml (ruff, cache, coverage, audit) | 1-2h |
| **Phase 2** | Frontend CI (webapp build/typecheck) | 1h |
| **Phase 3** | Station CI (cargo check, tsc) | 2h |
| **Phase 4** | Docker build verification | 30min |
| **Phase 5** | CD (Railway auto-deploy, Tauri releases) | 1-2h |
| **Phase 6** | Dora tests in CI | 30min |
| **Total** | | **6-8 hours** |

**Recommended order:** Phase 1 → 2 → 4 → 6 → 3 → 5

Phase 1 gives the highest ROI immediately (catches more bugs in existing pipeline). Phase 3 and 5 can wait until the Station app is more mature.

---

## 7. Future Considerations

- **Coverage gates**: Once baseline is established, enforce minimum coverage (e.g., 70%)
- **E2E tests**: Playwright for webapp, if it grows complex enough
- **macOS Station builds**: Add `runs-on: macos-latest` to release.yml for .dmg
- **Windows Station builds**: Same, if Windows is a target
- **Preview deployments**: Railway preview environments on PRs
- **Performance benchmarks**: API response time regression tests
- **Dependabot/Renovate**: Automated dependency updates
