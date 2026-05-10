# Technology Stack

**Analysis Date:** 2026-02-06

## Languages

**Primary:**
- Python 3.11+ - Backend API (`api/` directory)
- TypeScript 5.8+ - Frontend and desktop app (`station/` directory)
- Rust 2021 edition - Desktop app backend via Tauri, teleop recorder library

**Secondary:**
- JavaScript (ES module format) - Build configuration for station app

## Runtime

**Environment:**
- Python 3.11+ (specified in `api/pyproject.toml`)
- Node.js (implied for station build tools)
- Rust 1.70+ (for Tauri desktop app compilation)

**Package Manager:**
- Python: pip/uv (with poetry-style pyproject.toml)
  - Lockfile: `api/` uses standard pip, `dora/` uses `uv.lock`
- Node.js: npm (package-lock.json format)
  - Lockfile: `station/package.json` with exact versions

## Frameworks

**Core Backend:**
- FastAPI 0.115.0+ - REST API framework (`api/main.py`)
- SQLAlchemy 2.0.35+ with asyncio support - ORM (`api/database.py`, `api/models/`)
- Uvicorn 0.30.0+ - ASGI server for FastAPI

**Desktop/UI:**
- Tauri 2 - Cross-platform desktop framework (`station/src-tauri/Cargo.toml`)
- React 19.1.0 - Frontend framework (`station/package.json`)
- Vite 7.0.4+ - Build tool and dev server (`station/vite.config.ts`)

**Data Processing:**
- Dora Framework 0.4.1+ - Dataflow orchestration (`dora/pyproject.toml`)
- PyArrow 14.0.0+ - Arrow data format support (`dora/pyproject.toml`)
- Arrow2 0.18 - Rust Parquet writing (`dora/operators/rust/teleop_recorder/Cargo.toml`)

**Testing:**
- pytest 8.0.0+ - Python test runner (`api/pyproject.toml`)
- pytest-asyncio 0.24.0+ - Async test support (`api/pyproject.toml`)

**Build/Dev:**
- Alembic 1.14.0+ - Database migrations (`api/pyproject.toml`)
- Tailwind CSS 4.1.18 - Utility-first CSS (`station/package.json`)
- DaisyUI 5.5.16 - Component library (`station/package.json`)

## Key Dependencies

**Critical - API Backend:**
- `sqlalchemy[asyncio]` 2.0.35+ - Async database access (`api/database.py`)
- `asyncpg` 0.30.0+ - PostgreSQL async driver (`api/pyproject.toml`)
- `aiosqlite` 0.20.0+ - SQLite async driver for testing
- `fastapi` 0.115.0+ - REST framework (`api/main.py`)
- `uvicorn[standard]` 0.30.0+ - ASGI server
- `python-jose[cryptography]` 3.3.0+ - JWT tokens (`api/services/auth_service.py`)
- `passlib[bcrypt]` 1.7.4+ - Password hashing
- `PyNaCl` 1.5.0+ - Cryptography primitives
- `websockets` 13.0+ - WebSocket support (`api/routers/ws.py`)
- `httpx` 0.27.0+ - Async HTTP client (for testing, potential external requests)
- `pydantic-settings` 2.6.0+ - Configuration management (`api/config.py`)

**Infrastructure - Data Processing:**
- `ffmpeg-next` 7.0 - Video encoding (teleop_recorder)
- `arrow` 53 + `parquet` 53 - Apache Arrow-rs for LeRobot v2.1 parquet writing
- `crossbeam` 0.8 - Lock-free data structures
- `parking_lot` 0.12 - Synchronization primitives
- `pyo3` 0.21 - Python bindings for Rust (teleop_recorder)
- `rayon` 1.10 - Data parallelism (teleop_recorder)
- `tempfile` 3.10 - Temporary file handling
- `i2rt` (from git: https://github.com/i2rt-robotics/i2rt.git) - Robot control SDK

**Frontend/Desktop:**
- `@tauri-apps/api` 2 - Tauri IPC and system APIs
- `@tauri-apps/plugin-opener` 2 - File opener plugin

## Configuration

**Environment:**
- Configuration via Pydantic settings at `api/config.py`
- Environment variables prefixed with `TELEOP_` (e.g., `TELEOP_DATABASE_URL`)
- `.env` file support via pydantic-settings (file present: `api/.env`)
- Key configs required:
  - `TELEOP_DATABASE_URL`: PostgreSQL connection string (default: postgresql+asyncpg://postgres:postgres@localhost:5432/teleop)
  - `TELEOP_JWT_SECRET`: Secret for JWT signing
  - `TELEOP_JWT_ALGORITHM`: Token algorithm (HS256)
  - `TELEOP_ACCESS_TOKEN_EXPIRE_MINUTES`: Access token TTL (default: 30)
  - `TELEOP_REFRESH_TOKEN_EXPIRE_DAYS`: Refresh token TTL (default: 7)
  - `TELEOP_CORS_ORIGINS`: Allowed CORS origins (default: ["http://localhost:3000", "http://localhost:1420"])

**Build:**
- TypeScript configuration: `station/tsconfig.json` with strict mode enabled
- Vite build config: `station/vite.config.ts` with Tauri-specific settings (port 1420)
- Tauri build config: `station/src-tauri/Cargo.toml` with minimal feature set
- Python build: setuptools via `api/pyproject.toml`

## Platform Requirements

**Development:**
- Python 3.11+ with pip/uv
- Node.js 18+ with npm
- Rust 1.70+ (for Tauri desktop builds)
- PostgreSQL 16 (or compatible) for local testing
- Docker/container runtime (optional, for PostgreSQL)

**Production:**
- Deployment target: Linux servers or container platforms
- PostgreSQL 16 database backend required
- WebSocket support required (for real-time station updates)
- Async Python runtime (Uvicorn ASGI server)

---

*Stack analysis: 2026-02-06*
