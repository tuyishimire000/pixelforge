# Phase 7: Perfect Onboarding for Devs - Research

**Researched:** 2026-02-11
**Domain:** Bash shell scripting, developer experience, error handling, progress feedback
**Confidence:** HIGH

## Summary

This phase fixes known bugs and gaps in five existing shell scripts (`setup.sh`, `dev.sh`, `api/dev.sh`, `reset.sh`, `dora/setup.sh`) and the root README. The work is entirely within the existing codebase -- no new libraries, frameworks, or architectural decisions are needed. The bugs have already been identified through a thorough prior audit (documented in the additional context), so the research question is: **what are the correct fix patterns for each category of bug?**

There are four categories of work: (1) silent-failure elimination (exit code checking, removing `|| true` on import checks, subshell error propagation), (2) progress indicators for long-running operations, (3) idempotent seeding, and (4) README documentation. All fixes use standard bash patterns and one small Python change (SQLAlchemy upsert for seed idempotency).

**Primary recommendation:** Fix bugs category-by-category across all scripts, then add progress indicators, then make seeding idempotent, then write the README. Each script's fixes are independent and can be verified in isolation.

## Standard Stack

No new libraries are needed. The entire phase works within existing tools:

### Core
| Tool | Version | Purpose | Why Standard |
|------|---------|---------|--------------|
| Bash | 5.x | All setup/dev scripts | Already in use, `set -euo pipefail` is the baseline |
| SQLAlchemy 2.x | Already installed | Seed script upsert (ON CONFLICT DO NOTHING) | Already the ORM in use |
| PostgreSQL | 16.x | asyncpg dialect for upsert | Already the database |

### Supporting
| Tool | Purpose | When to Use |
|------|---------|-------------|
| `tput` / ANSI escapes | Progress spinner display | Already used for colors in all scripts |
| `\r` (carriage return) | In-place line updates for spinners | For overwriting spinner frames |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| Custom spinner | `pv` or `dialog` | External deps not worth it for simple spinners |
| SQLAlchemy upsert | Raw SQL `ON CONFLICT` | ORM approach is consistent with existing codebase |

## Architecture Patterns

### Pattern 1: Subshell Error Propagation
**What:** Ensure subshell failures propagate to the parent script and halt execution.
**When to use:** Every `(cd ... && command > log 2>&1)` pattern in dev.sh.
**Current bug:** Subshells wrapped in `( ... )` without checking `$?` after.

```bash
# BAD: subshell failure is silently swallowed
(cd "$ROOT" && PYTHONPATH="$ROOT" uv run --project api alembic -c api/alembic.ini upgrade head > "$LOG_DIR/migrations.log" 2>&1)
ok "Migrations up to date"

# GOOD: check exit code or let set -e propagate
if ! (cd "$ROOT" && PYTHONPATH="$ROOT" uv run --project api alembic -c api/alembic.ini upgrade head > "$LOG_DIR/migrations.log" 2>&1); then
    err "Migration failed -- check $LOG_DIR/migrations.log"
    exit 1
fi
ok "Migrations up to date"
```

**Key insight:** With `set -e`, a subshell `( ... )` on its own line DOES propagate failure. But when the subshell is part of a command list or its exit code is used in an `if`/`&&`/`||`, `set -e` is disabled within it. The current scripts put subshells on their own lines, which means `set -e` *should* propagate -- **but** the real problem is that many commands inside the subshells use `|| true` or `2>/dev/null` which mask failures. The fix is to remove those masks and add explicit error checking after the subshell.

### Pattern 2: Import Check Without `|| true`
**What:** Remove `|| true` from import validation commands so failures are actually detected.
**Where:** `setup.sh` lines 434 and 474, `api/dev.sh` line 139.

```bash
# BAD: || true hides the failure, IMPORT_CHECK gets whatever junk was on stdout
IMPORT_CHECK=$(... python3 -c "..." 2>&1 | tail -1) || true

# GOOD: capture exit code separately
IMPORT_CHECK=$(... python3 -c "..." 2>&1 | tail -1) || IMPORT_CHECK="FAILED"
if [[ "$IMPORT_CHECK" == "OK" ]]; then
    ok "All critical packages importable"
elif [[ "$IMPORT_CHECK" == FAILED ]]; then
    error "Import check command failed to execute"
else
    error "Missing packages: ${IMPORT_CHECK#MISSING:}"
fi
```

### Pattern 3: `wait_for_port` Return Code Checking
**What:** dev.sh calls `wait_for_port` but ignores its return code on 5 call sites.
**Where:** dev.sh lines 259, 271, 305, 319, 333.

```bash
# BAD: prints "ok" even if wait_for_port returned 1
wait_for_port 8000 "API" 15
ok "Started on port 8000"

# GOOD: conditional on success
if ! wait_for_port 8000 "API" 15; then
    err "API failed to start -- check $LOG_DIR/api.log"
    # Don't increment STARTED, optionally exit or continue
else
    ok "Started on port 8000"
    STARTED=$((STARTED + 1))
fi
```

### Pattern 4: `kill_service()` Boolean Bug
**What:** Line 114 of dev.sh executes `$killed` as a command instead of testing the boolean.
**Why it breaks:** When `killed=false`, `$killed` runs the `false` command which returns 1 (correct). When `killed=true`, `$killed` runs the `true` command which returns 0 (correct). BUT the function is used in `if kill_service ...; then` which makes the return inverted for the *caller's semantics*. Actually -- re-reading the code, `$killed` as a bare statement with `set -e` would exit the script if `killed=false`. The fix:

```bash
# BAD: executes $killed as a command -- risky with set -e
$killed

# GOOD: explicit return based on boolean
if [[ "$killed" == true ]]; then
    return 0
else
    return 1
fi
```

### Pattern 5: Safe `((ERRORS++))` with `set -e`
**What:** Post-increment from 0 returns 0 (falsy in arithmetic context), which triggers `set -e` exit.
**Where:** `api/dev.sh` line 25, `dora/setup.sh` line 93.

```bash
# BAD: ((ERRORS++)) when ERRORS=0 evaluates to 0 (falsy) -> set -e kills script
error() { fail "$*"; ((ERRORS++)); }

# GOOD: use arithmetic assignment
error() { fail "$*"; ERRORS=$((ERRORS + 1)); }
```

### Pattern 6: Progress Spinner for Long-Running Operations
**What:** Show a spinner with elapsed time for operations that take >5 seconds.
**Where:** MinIO wait loop (setup.sh), Tauri first build (dev.sh 120s wait), Rust compilation (setup.sh step 9), dora coordinator wait (dev.sh).

```bash
# Reusable spinner function
spin_wait() {
    local label="$1" pid="$2" timeout="${3:-120}"
    local frames=('|' '/' '-' '\')
    local i=0 elapsed=0
    while kill -0 "$pid" 2>/dev/null; do
        printf "\r  [%s] %s (%ds)" "${frames[$((i % 4))]}" "$label" "$elapsed"
        sleep 1
        elapsed=$((elapsed + 1))
        i=$((i + 1))
        if (( elapsed >= timeout )); then
            printf "\r"
            return 1
        fi
    done
    printf "\r  %-60s\r" " "  # clear the spinner line
    wait "$pid"
    return $?
}

# Usage for background process
some_long_command > /dev/null 2>&1 &
local bg_pid=$!
spin_wait "Building Tauri (first build takes 2-5 min)" "$bg_pid" 300
```

For port-waiting loops (not background processes), use an inline countdown:

```bash
# Port wait with progress
wait_for_port() {
    local port="$1" label="$2" timeout="${3:-30}"
    local frames=('|' '/' '-' '\')
    for i in $(seq 1 "$timeout"); do
        if is_port_listening "$port"; then
            printf "\r  %-60s\r" " "
            return 0
        fi
        printf "\r  [%s] Waiting for %s (%d/%ds)" "${frames[$((i % 4))]}" "$label" "$i" "$timeout"
        sleep 1
    done
    printf "\r  %-60s\r" " "
    err "$label did not start within ${timeout}s"
    return 1
}
```

### Pattern 7: Idempotent Seed Script (SQLAlchemy Upsert)
**What:** Make `seed_test_data.py` safe to run multiple times without duplicate key errors.
**Current bug:** Uses `db.add_all()` which always INSERTs -- fails on second run.

```python
from sqlalchemy.dialects.postgresql import insert as pg_insert

async def upsert_by_email(db: AsyncSession, model, values: dict):
    """Insert if not exists (by email), skip if already present."""
    stmt = pg_insert(model).values(**values)
    stmt = stmt.on_conflict_do_nothing(index_elements=["email"])
    await db.execute(stmt)

# For models without email (stations, tasks, collections),
# use a different conflict target or check-then-insert:
async def ensure_exists(db: AsyncSession, model, unique_field: str, unique_value, defaults: dict):
    """Insert if unique field value doesn't exist."""
    from sqlalchemy import select
    existing = await db.execute(
        select(model).where(getattr(model, unique_field) == unique_value)
    )
    if existing.scalar_one_or_none() is None:
        obj = model(**{unique_field: unique_value, **defaults})
        db.add(obj)
    return existing.scalar_one_or_none()
```

Alternative simpler approach (preferred for seed scripts): check-before-insert with the email as the natural key:

```python
async def seed():
    async with async_session_factory() as db:
        # Check if already seeded
        result = await db.execute(select(User).where(User.email == "admin@teleop.local"))
        if result.scalar_one_or_none():
            print("Seed data already exists -- skipping")
            return
        # ... proceed with inserts
```

### Pattern 8: PATH Re-export After Rust Installation
**What:** setup.sh exports PATH on line 37 before Rust is installed on line 179, but never re-exports after.
**Fix:** Re-export PATH after Rust/cargo installation completes:

```bash
# After Rust installation (line 181)
source "$HOME/.cargo/env"
export PATH="$HOME/.cargo/bin:$HOME/.local/bin:${DORA_VENV}/bin:$PATH"
ok "Rust installed: $(rustc --version)"
```

### Pattern 9: Safe sed for JWT Secret
**What:** `sed -i` on line 353 of setup.sh uses `|` delimiter which could conflict with JWT secret characters. Also `sed -i` without backup extension is not portable to macOS.
**Fix:**

```bash
# BAD: | in secret breaks sed, -i not portable
sed -i "s|^TELEOP_JWT_SECRET=.*|TELEOP_JWT_SECRET=${secret}|" "$ENV_FILE"

# GOOD: use a delimiter that can't appear in base64url, add macOS compat
# token_urlsafe(32) produces only [A-Za-z0-9_-] so any non-alphanumeric delimiter works
# But for safety, use python/grep/temp-file approach instead of sed:
tmpfile=$(mktemp)
while IFS= read -r line; do
    if [[ "$line" == TELEOP_JWT_SECRET=* ]]; then
        echo "TELEOP_JWT_SECRET=${secret}"
    else
        echo "$line"
    fi
done < "$ENV_FILE" > "$tmpfile"
mv "$tmpfile" "$ENV_FILE"
```

### Pattern 10: Dora Coordinator Failure Gating
**What:** dev.sh lines 354-365 start the dataflow even if the coordinator failed to start.
**Fix:** Gate dataflow start on coordinator success:

```bash
if is_dora_running; then
    ok "Coordinator running"
    info "Starting test_full_stack dataflow..."
    if ! (cd "$ROOT/dora" && dora start dataflows/test_full_stack.yaml --name test_full_stack --detach > "$LOG_DIR/dora-dataflow.log" 2>&1); then
        err "Dataflow start failed -- check $LOG_DIR/dora-dataflow.log"
    else
        ok "test_full_stack dataflow started"
        STARTED=$((STARTED + 1))
    fi
else
    err "Dora coordinator failed to start -- check $LOG_DIR/dora-up.log"
    warn "Skipping dataflow start"
fi
```

### Anti-Patterns to Avoid
- **`|| true` on validation commands:** Hides the exact failure you're trying to detect. Only use `|| true` when you genuinely don't care about the result (e.g., cleanup commands).
- **`eval "$2"` in scripts:** Security risk -- use functions or direct command execution instead. (reset.sh line 82)
- **`((VAR++))` with `set -e`:** Arithmetic post-increment from 0 is falsy, triggers exit. Always use `VAR=$((VAR + 1))`.
- **Bare `$boolean_var` execution:** `$killed` executes the string as a command. Use `[[ "$killed" == true ]]` instead.
- **`head -14 | tail -8` for help extraction:** Brittle -- breaks when help text changes. Use a heredoc or function.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Progress spinner | Custom frame-by-frame printf | Reusable `spin_wait` function defined once | DRY -- used in 4+ places |
| Idempotent upsert | Manual SQL strings | SQLAlchemy `on_conflict_do_nothing()` or check-then-insert | Handles edge cases, type-safe |
| Port readiness check | Bare `ss` grep loops | Reusable `wait_for_port` with spinner | Already exists, just needs return code checking |
| Help text extraction | `head -N | tail -M` | Heredoc or explicit `--help` case | Brittle line counting breaks on edits |

## Common Pitfalls

### Pitfall 1: `set -e` Does Not Propagate Through `|| true`
**What goes wrong:** Adding `|| true` to a command disables `set -e` for that command AND all commands in the pipeline/subshell.
**Why it happens:** Bash spec -- commands on the left side of `||` or in `if` conditions are exempt from `set -e`.
**How to avoid:** Only use `|| true` for genuinely optional commands (cleanup, cosmetic). For validation commands, capture the exit code explicitly:
```bash
result=$(command 2>&1) || rc=$?
```
**Warning signs:** Any `|| true` after an import check, validation, or migration command.

### Pitfall 2: Subshell Output Redirection Hiding Errors
**What goes wrong:** `(command > log 2>&1)` succeeds silently even when command fails, because stderr was redirected.
**Why it happens:** The subshell captures all output but the caller doesn't check the log for errors.
**How to avoid:** Always check the subshell exit code:
```bash
if ! (command > log 2>&1); then
    err "Command failed -- see log"
fi
```
**Warning signs:** Any `( ... > log 2>&1)` on its own line without subsequent error checking.

### Pitfall 3: Alembic Revision Parsing Brittleness
**What goes wrong:** `grep -oP '[a-f0-9]{12}'` assumes revision hashes are exactly 12 hex chars. Alembic can output different formats.
**Why it happens:** Alembic output format is not guaranteed stable.
**How to avoid:** Use `alembic current --head-only` or parse more robustly. Or simply run `alembic upgrade head` unconditionally (it's idempotent -- running it when already at head is a no-op).

### Pitfall 4: RECORDER_DATASET_ROOT Not Set in .env
**What goes wrong:** `.env.example` has `/path/to/your/teleop-manager/recordings` as a placeholder. If setup.sh doesn't replace it, the recorder writes to a nonsensical path.
**How to avoid:** setup.sh should detect and replace the placeholder with `$ROOT/recordings`.

### Pitfall 5: FFmpeg Not In System Dependency Check
**What goes wrong:** FFmpeg CLI (`ffmpeg` command) is required by the recorder but is not checked in setup.sh's system dependency validation. The dev libraries (libavcodec-dev etc.) ARE checked, but the runtime binary is not.
**How to avoid:** Add `ffmpeg` to the `check_cmd` calls in setup.sh step 1.

### Pitfall 6: DATABASE_URL Regex Match Not Validated
**What goes wrong:** `api/dev.sh` line 221 uses `=~` regex match on DATABASE_URL but doesn't validate that BASH_REMATCH is non-empty before using it. If the URL format is unexpected, variables get empty values silently.
**How to avoid:** Check match result:
```bash
if [[ "$DB_URL" =~ ://([^:]+):([^@]+)@([^:]+):([0-9]+)/([a-zA-Z0-9_]+) ]]; then
    DB_USER="${BASH_REMATCH[1]}"
    # ...
else
    error "Could not parse DATABASE_URL: $DB_URL"
    exit 1
fi
```

## Code Examples

### Complete Spinner Implementation (for all scripts to share)

```bash
# spinner.sh -- sourced by setup.sh, dev.sh, etc.
# Displays a spinner while a background process runs.
# Usage: start_background_command & spin_wait "label" $! [timeout]

spin_wait() {
    local label="$1" pid="$2" timeout="${3:-120}"
    local frames=('|' '/' '-' '\')
    local i=0 elapsed=0

    while kill -0 "$pid" 2>/dev/null; do
        printf "\r  [${CYAN}%s${NC}] %s (${DIM}%ds${NC})" \
            "${frames[$((i % 4))]}" "$label" "$elapsed"
        sleep 1
        elapsed=$((elapsed + 1))
        i=$((i + 1))
        if (( elapsed >= timeout )); then
            printf "\r  %-70s\n" " "
            err "$label timed out after ${timeout}s"
            kill "$pid" 2>/dev/null || true
            return 1
        fi
    done
    printf "\r  %-70s\r" " "  # clear spinner line
    wait "$pid"
    return $?
}

# For inline loops (port waiting, health checks)
wait_for_port() {
    local port="$1" label="$2" timeout="${3:-30}"
    local frames=('|' '/' '-' '\')
    for i in $(seq 1 "$timeout"); do
        if is_port_listening "$port"; then
            printf "\r  %-70s\r" " "
            return 0
        fi
        printf "\r  [${CYAN}%s${NC}] Waiting for %s (${DIM}%d/%ds${NC})" \
            "${frames[$(( (i - 1) % 4))]}" "$label" "$i" "$timeout"
        sleep 1
    done
    printf "\r  %-70s\n" " "
    err "$label did not start within ${timeout}s"
    return 1
}
```

### Complete Idempotent Seed Script

```python
"""Populate DB with test users, stations, and tasks for development.

Idempotent: safe to run multiple times. Checks for existing data by email/name
before inserting.
"""
import asyncio
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.database import async_session_factory, engine
from api.models import Base
from api.models.collection import TaskCollection
from api.models.station import Station
from api.models.task import Task
from api.models.user import User
from api.services.auth_service import hash_password


async def get_or_create(db: AsyncSession, model, lookup_field: str, lookup_value, defaults: dict):
    """Return existing record or create new one. Idempotent."""
    stmt = select(model).where(getattr(model, lookup_field) == lookup_value)
    result = await db.execute(stmt)
    existing = result.scalar_one_or_none()
    if existing:
        return existing, False  # (object, created)
    obj = model(**{lookup_field: lookup_value, **defaults})
    db.add(obj)
    await db.flush()
    return obj, True


async def seed():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with async_session_factory() as db:
        created_any = False

        # Users
        admin, c = await get_or_create(db, User, "email", "admin@teleop.local", {
            "id": str(uuid.uuid4()),
            "display_name": "Admin User",
            "password_hash": hash_password("admin123"),
            "role": "admin",
        })
        created_any = created_any or c

        manager, c = await get_or_create(db, User, "email", "manager@teleop.local", {
            "id": str(uuid.uuid4()),
            "display_name": "Manager User",
            "password_hash": hash_password("manager123"),
            "role": "manager",
        })
        created_any = created_any or c

        operator, c = await get_or_create(db, User, "email", "operator@teleop.local", {
            "id": str(uuid.uuid4()),
            "display_name": "Operator User",
            "password_hash": hash_password("operator123"),
            "role": "operator",
        })
        created_any = created_any or c

        # Stations
        station1, c = await get_or_create(db, Station, "name", "Station-01", {
            "id": str(uuid.uuid4()),
            "station_type": "single_arm",
            "status": "idle",
        })
        created_any = created_any or c

        station2, c = await get_or_create(db, Station, "name", "Station-02", {
            "id": str(uuid.uuid4()),
            "station_type": "bimanual",
            "status": "offline",
        })
        created_any = created_any or c

        # Tasks
        task1, c = await get_or_create(db, Task, "name", "Pick red cup", {
            "id": str(uuid.uuid4()),
            "description": "Pick up red cup from table and place on tray",
            "task_type": "data_collection",
            "created_by": manager.id,
        })
        created_any = created_any or c

        task2, c = await get_or_create(db, Task, "name", "Stack blocks", {
            "id": str(uuid.uuid4()),
            "description": "Stack 3 colored blocks in order",
            "task_type": "data_collection",
            "created_by": manager.id,
        })
        created_any = created_any or c

        # Collections
        _, c = await get_or_create(db, TaskCollection, "name", "Pick cup batch 1", {
            "id": str(uuid.uuid4()),
            "task_id": task1.id,
            "target_episodes": 50,
            "assigned_operator_id": operator.id,
            "assigned_station_id": station1.id,
            "status": "assigned",
        })
        created_any = created_any or c

        await db.commit()

        if created_any:
            print("Seed data created successfully!")
        else:
            print("Seed data already exists -- nothing to do.")
        print(f"  Admin:    admin@teleop.local / admin123")
        print(f"  Manager:  manager@teleop.local / manager123")
        print(f"  Operator: operator@teleop.local / operator123")


if __name__ == "__main__":
    asyncio.run(seed())
```

### README Prerequisites Section

```markdown
## Prerequisites

**Operating System:** Linux with systemd (Ubuntu 22.04+ recommended). macOS is not fully supported (systemd-dependent PostgreSQL management, `sed -i` differences).

### Required Software

| Dependency | Minimum Version | Install Command |
|------------|----------------|-----------------|
| Python | 3.11+ | `sudo apt install python3.12 python3.12-venv` |
| uv | latest | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| Rust | 1.70+ | `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \| sh` |
| PostgreSQL | 16+ | `sudo apt install postgresql` |
| Docker + Compose | latest | [docs.docker.com/engine/install](https://docs.docker.com/engine/install) |
| Bun | 1.3+ | `curl -fsSL https://bun.sh/install \| bash` |
| FFmpeg | 4.4+ | `sudo apt install ffmpeg` |

### System Packages (installed automatically by setup.sh)

build-essential, pkg-config, clang, cmake, libavcodec-dev, libavformat-dev, libavutil-dev, libswscale-dev, libavdevice-dev, can-utils, v4l-utils, python3-dev, patchelf

### Optional (for Dora robotics)

| Dependency | Purpose | Install |
|------------|---------|---------|
| maturin | Build Rust-Python recorder | `uv tool install maturin` |
| dora-cli | Robotics dataflow orchestrator | `cargo install dora-cli --locked` |
| CAN utilities | Robot arm communication | `sudo apt install can-utils` |

### Known Gotchas

**PYTHONPATH:** `uv run` does NOT add cwd to `sys.path`. The setup scripts handle this automatically, but if you run alembic or uvicorn manually, you must set `export PYTHONPATH="/path/to/teleop-manager"` first.

**First Build Time:** The Tauri desktop app (station/) compiles Rust code on first launch. This takes **2-5 minutes** on a typical machine. Subsequent launches are fast (~5s). The `dev.sh` script waits up to 120s for this.

**Rust Recorder Build:** The `maturin develop --release` step compiles the H.264 encoder and Parquet writer from Rust source. First build takes **3-8 minutes**. setup.sh step 9 handles this.
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| `((VAR++))` | `VAR=$((VAR + 1))` | Bash + `set -e` interaction | Prevents script exit on first increment |
| `eval "$cmd"` | Direct function calls or `bash -c` | Security best practice | Prevents command injection |
| `sed -i` (GNU-only) | Temp file + mv pattern | macOS/BSD compatibility | Portable across platforms |
| `|| true` on validators | Explicit exit code capture | Error handling clarity | Failures are detected instead of hidden |

## Bug Inventory (Complete)

### setup.sh (8 bugs)
| Line(s) | Bug | Severity | Fix Pattern |
|---------|-----|----------|-------------|
| 434, 474 | `\|\| true` hides import check failures | HIGH | Pattern 2: capture exit code explicitly |
| 37 vs 179 | PATH exported before Rust installed, never re-exported | MEDIUM | Pattern 8: re-export after install |
| 352 | `sed -i` not portable to macOS | LOW | Pattern 9: temp file + mv |
| 352 | JWT secret with special chars can break sed delimiter | MEDIUM | Pattern 9: line-by-line rewrite |
| N/A | FFmpeg binary not in system dependency check | MEDIUM | Add `ffmpeg` to check_cmd calls |
| 625-631 | MinIO wait loop has no progress indicator | MEDIUM | Pattern 6: inline spinner |
| 676-677 | Alembic parsing fragile (regex assumes 12-char hex) | LOW | Run `upgrade head` unconditionally |
| N/A | `RECORDER_DATASET_ROOT` placeholder not auto-replaced | MEDIUM | Auto-set to `$ROOT/recordings` |

### dev.sh (7 bugs)
| Line(s) | Bug | Severity | Fix Pattern |
|---------|-----|----------|-------------|
| 114 | `$killed` executed as command instead of boolean test | HIGH | Pattern 4: explicit return |
| 259,271,305,319,333 | `wait_for_port` return codes ignored | HIGH | Pattern 3: if/else on return |
| 279,292,346,365 | Subshell failures silently swallowed | HIGH | Pattern 1: check exit code |
| 354-365 | Dataflow starts even if coordinator failed | HIGH | Pattern 10: gate on success |
| N/A | No progress indicators for 30-120s waits | MEDIUM | Pattern 6: spinner |
| N/A | STARTED counter unreliable due to above bugs | LOW | Follows naturally from other fixes |
| N/A | Station first build can take 2-5 min with no feedback | MEDIUM | Pattern 6: add estimated time |

### api/dev.sh (4 bugs)
| Line(s) | Bug | Severity | Fix Pattern |
|---------|-----|----------|-------------|
| 25 | `((ERRORS++))` with `set -e` | HIGH | Pattern 5: use `$((VAR + 1))` |
| 139 | `\|\| true` hides import check failures | HIGH | Pattern 2: capture exit code |
| 221-227 | DATABASE_URL regex match not validated | MEDIUM | Pattern in Pitfall 6 |
| 304 | Seed script not idempotent | HIGH | Pattern 7: get_or_create |

### reset.sh (1 bug)
| Line(s) | Bug | Severity | Fix Pattern |
|---------|-----|----------|-------------|
| 82 | `eval "$2"` is risky | LOW | Replace with function-based dispatch |

### dora/setup.sh (4 bugs)
| Line(s) | Bug | Severity | Fix Pattern |
|---------|-----|----------|-------------|
| 52 | Brittle help extraction (`head -14 \| tail -8`) | LOW | Use heredoc for help |
| 93 | `((errors++))` with `set -e` | HIGH | Pattern 5: use `$((VAR + 1))` |
| 285, 295 | `curl \| sh` without hash verification | LOW | Acceptable for dev setup scripts (rustup, uv are official) |
| 319, 329 | Shell profile PATH additions could duplicate | LOW | Already uses `grep -qF` guard |

### README (6 gaps)
| Gap | Severity | Fix |
|-----|----------|-----|
| Missing full prerequisites list | HIGH | Add table with all 14 system packages + tools |
| No first-build timing warning | HIGH | Add "Known Gotchas" section |
| PYTHONPATH gotcha not documented | HIGH | Add to "Known Gotchas" |
| Linux/systemd assumption not stated | MEDIUM | Add to prerequisites |
| No troubleshooting section | MEDIUM | Add common issues + solutions |
| MinIO bucket creation unclear | LOW | Clarify sidecar auto-creates bucket |

## Open Questions

1. **Should reset.sh's `eval` pattern be changed?**
   - What we know: `eval "$2"` on line 82 is used in the `run()` helper to conditionally execute or dry-run commands. The input comes from hardcoded strings within the script, not user input.
   - What's unclear: Whether refactoring to direct function calls is worth the effort given the low risk.
   - Recommendation: Replace with a simple function-based approach for safety, but LOW priority.

2. **Should `curl | sh` patterns be secured with checksums?**
   - What we know: rustup and uv install scripts are official, HTTPS-delivered, widely used.
   - What's unclear: Whether the project's security posture requires checksum verification.
   - Recommendation: Skip for this phase. The existing pattern matches industry norms for developer setup scripts.

3. **Should macOS compatibility be a goal?**
   - What we know: setup.sh uses `sed -i` (GNU), `dpkg -s` (Debian), `systemctl` (systemd), all Linux-specific.
   - What's unclear: Whether any developers use macOS.
   - Recommendation: Document "Linux required" in README. Fix `sed -i` for safety but don't refactor systemd/dpkg patterns.

## Sources

### Primary (HIGH confidence)
- Direct code audit of all 5 scripts in the repository
- Bash reference manual (set -e behavior, subshell semantics)
- SQLAlchemy 2.0 documentation for `on_conflict_do_nothing()`

### Secondary (MEDIUM confidence)
- [Baeldung: Bash Spinners](https://www.baeldung.com/linux/bash-show-spinner-long-tasks) -- spinner implementation patterns
- [Greg's Wiki BashFAQ/105](https://mywiki.wooledge.org/BashFAQ/105) -- `set -e` gotchas and workarounds
- [Greg's Wiki BashFAQ/048](https://mywiki.wooledge.org/BashFAQ/048) -- eval alternatives
- [SQLAlchemy Discussion #9675](https://github.com/sqlalchemy/sqlalchemy/discussions/9675) -- INSERT OR IGNORE with ORM
- [Safely Execute Commands with Bash Eval Alternatives](https://sqlpey.com/bash/safely-execute-commands-bash-eval-alternatives/)

### Tertiary (LOW confidence)
- None -- all findings verified against code and official documentation

## Metadata

**Confidence breakdown:**
- Bug inventory: HIGH -- based on direct code audit already completed
- Fix patterns: HIGH -- standard bash patterns verified against official docs
- Seed idempotency: HIGH -- SQLAlchemy upsert is well-documented
- README content: HIGH -- gaps identified by comparing code against docs
- Progress indicators: MEDIUM -- spinner UX is subjective, pattern is standard

**Research date:** 2026-02-11
**Valid until:** Indefinite (bash patterns and SQLAlchemy upsert are stable)
