"""SQLite store for facility local state.

Uses WAL mode for concurrent reads during sync operations.
All timestamps are stored as ISO-8601 UTC strings.
"""

import asyncio
import json
import logging
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from typing import TypeVar, Callable

T = TypeVar("T")

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 2

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS enrolled_stations (
    station_id       TEXT PRIMARY KEY,
    station_name     TEXT NOT NULL,
    station_type     TEXT NOT NULL DEFAULT 'single_arm',
    public_key       TEXT NOT NULL,
    hardware_fingerprint TEXT NOT NULL,
    minio_access_key TEXT NOT NULL,
    minio_secret_key TEXT NOT NULL,
    credential_expires_at TEXT NOT NULL,
    cloud_registered INTEGER NOT NULL DEFAULT 0,
    enrolled_at      TEXT NOT NULL,
    last_heartbeat_at TEXT
);

CREATE TABLE IF NOT EXISTS enrollment_tokens (
    token      TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    max_uses   INTEGER NOT NULL DEFAULT 10,
    use_count  INTEGER NOT NULL DEFAULT 0,
    revoked    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS cloud_sync_queue (
    id              TEXT PRIMARY KEY,
    op              TEXT NOT NULL,
    station_id      TEXT NOT NULL,
    payload_json    TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    queued_at       TEXT NOT NULL,
    attempt_count   INTEGER NOT NULL DEFAULT 0,
    last_attempt_at TEXT,
    status          TEXT NOT NULL DEFAULT 'pending'
);

CREATE INDEX IF NOT EXISTS idx_sync_queue_status ON cloud_sync_queue(status);

CREATE TABLE IF NOT EXISTS cached_tasks (
    id        TEXT PRIMARY KEY,
    data_json TEXT NOT NULL,
    cached_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id          TEXT PRIMARY KEY,
    station_id  TEXT,
    event_type  TEXT NOT NULL,
    details_json TEXT,
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_station ON audit_log(station_id);
CREATE INDEX IF NOT EXISTS idx_audit_type ON audit_log(event_type);

CREATE TABLE IF NOT EXISTS ego_datasets (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT,
    tags_json   TEXT,
    device_id   TEXT,
    s3_prefix   TEXT,
    metadata_json TEXT,
    created_at  TEXT NOT NULL,
    cloud_synced INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ego_episodes (
    id          TEXT PRIMARY KEY,
    dataset_id  TEXT NOT NULL REFERENCES ego_datasets(id),
    filename    TEXT NOT NULL,
    session_name TEXT,
    status      TEXT NOT NULL DEFAULT 'uploading',
    frame_count INTEGER DEFAULT 0,
    duration_s  REAL DEFAULT 0.0,
    resolution_w INTEGER,
    resolution_h INTEGER,
    fps         REAL,
    file_size_bytes INTEGER,
    sha256      TEXT,
    s3_key      TEXT,
    recorded_at TEXT,
    camera_serial TEXT,
    has_depth   INTEGER DEFAULT 1,
    has_imu     INTEGER DEFAULT 0,
    intrinsics_json TEXT,
    rgb_codec   INTEGER,
    depth_codec INTEGER,
    video_streamable INTEGER,
    video_stream_error TEXT,
    created_at  TEXT NOT NULL,
    cloud_synced INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_ego_episodes_dataset ON ego_episodes(dataset_id);
CREATE INDEX IF NOT EXISTS idx_ego_episodes_status ON ego_episodes(status);
"""


class FacilityStore:
    """SQLite-backed store for facility local state.

    All public methods are synchronous. Use ``await store.run(store.method, args)``
    from async context to avoid blocking the event loop.
    """

    def __init__(self, db_path: Path):
        self._db_path = db_path
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()

    def open(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._init_schema()

    async def run(self, fn: Callable[..., T], *args, **kwargs) -> T:
        """Run a sync store method off the event loop in a thread."""
        return await asyncio.to_thread(partial(fn, *args, **kwargs))

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("Store not opened — call open() first")
        return self._conn

    def _init_schema(self) -> None:
        self.conn.executescript(SCHEMA_SQL)
        row = self.conn.execute(
            "SELECT version FROM schema_version ORDER BY version DESC LIMIT 1"
        ).fetchone()
        if row is None:
            self.conn.execute(
                "INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,)
            )
            self.conn.commit()
            return

        current_version = int(row["version"])
        if current_version < 2:
            self._migrate_to_v2()
            current_version = 2

        if current_version != SCHEMA_VERSION:
            self.conn.execute("UPDATE schema_version SET version = ?", (SCHEMA_VERSION,))
            self.conn.commit()

    def _migrate_to_v2(self) -> None:
        self._add_column_if_missing("ego_episodes", "rgb_codec", "INTEGER")
        self._add_column_if_missing("ego_episodes", "depth_codec", "INTEGER")
        self._add_column_if_missing("ego_episodes", "video_streamable", "INTEGER")
        self._add_column_if_missing("ego_episodes", "video_stream_error", "TEXT")
        self.conn.execute("UPDATE schema_version SET version = 2")
        self.conn.commit()

    def _add_column_if_missing(self, table: str, column: str, column_sql: str) -> None:
        columns = {
            row["name"]
            for row in self.conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if column in columns:
            return
        self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_sql}")

    # ── Enrollment Tokens ──

    def create_enrollment_token(
        self, max_uses: int = 10, expires_in_hours: int = 168
    ) -> dict:
        token = f"fac-enroll-{uuid.uuid4().hex[:12]}"
        now = _utcnow()
        expires_at = now + timedelta(hours=expires_in_hours)
        self.conn.execute(
            "INSERT INTO enrollment_tokens (token, created_at, expires_at, max_uses) VALUES (?, ?, ?, ?)",
            (token, _iso(now), _iso(expires_at), max_uses),
        )
        self.conn.commit()
        self._audit(None, "token_created", {"token_prefix": token[:16], "max_uses": max_uses})
        return {
            "token": token,
            "created_at": now,
            "expires_at": expires_at,
            "max_uses": max_uses,
            "use_count": 0,
            "revoked": False,
        }

    def validate_enrollment_token(self, token: str) -> bool:
        row = self.conn.execute(
            "SELECT * FROM enrollment_tokens WHERE token = ?", (token,)
        ).fetchone()
        if row is None:
            return False
        if row["revoked"]:
            return False
        if _parse(row["expires_at"]) < _utcnow():
            return False
        if row["use_count"] >= row["max_uses"]:
            return False
        return True

    def consume_enrollment_token(self, token: str) -> None:
        self.conn.execute(
            "UPDATE enrollment_tokens SET use_count = use_count + 1 WHERE token = ?",
            (token,),
        )
        self.conn.commit()

    def consume_token_atomically(self, token: str) -> bool:
        """Validate and consume a token in a single atomic operation.

        Returns True if the token was valid and consumed, False otherwise.
        Uses UPDATE with WHERE conditions to avoid TOCTOU race.
        """
        now_iso = _iso(_utcnow())
        with self._lock:
            cursor = self.conn.execute(
                """UPDATE enrollment_tokens
                   SET use_count = use_count + 1
                   WHERE token = ?
                     AND revoked = 0
                     AND expires_at > ?
                     AND use_count < max_uses""",
                (token, now_iso),
            )
            self.conn.commit()
            return cursor.rowcount > 0

    def revoke_enrollment_token(self, token: str) -> None:
        self.conn.execute(
            "UPDATE enrollment_tokens SET revoked = 1 WHERE token = ?", (token,)
        )
        self.conn.commit()

    def list_enrollment_tokens(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM enrollment_tokens ORDER BY created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    # ── Enrolled Stations ──

    def enroll_station(
        self,
        station_id: str,
        station_name: str,
        station_type: str,
        public_key: str,
        hardware_fingerprint: str,
        minio_access_key: str,
        minio_secret_key: str,
        credential_expires_at: datetime,
    ) -> dict:
        now = _utcnow()
        self.conn.execute(
            """INSERT INTO enrolled_stations
               (station_id, station_name, station_type, public_key, hardware_fingerprint,
                minio_access_key, minio_secret_key, credential_expires_at, enrolled_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                station_id,
                station_name,
                station_type,
                public_key,
                hardware_fingerprint,
                minio_access_key,
                minio_secret_key,
                _iso(credential_expires_at),
                _iso(now),
            ),
        )
        self.conn.commit()
        self._audit(station_id, "station_enrolled", {
            "station_name": station_name,
            "access_key": minio_access_key,
        })
        return self.get_station(station_id)  # type: ignore

    def get_station(self, station_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM enrolled_stations WHERE station_id = ?", (station_id,)
        ).fetchone()
        return dict(row) if row else None

    def get_station_by_public_key(self, public_key: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM enrolled_stations WHERE public_key = ?", (public_key,)
        ).fetchone()
        return dict(row) if row else None

    def list_stations(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM enrolled_stations ORDER BY enrolled_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def update_station_credentials(
        self,
        station_id: str,
        minio_access_key: str,
        minio_secret_key: str,
        credential_expires_at: datetime,
    ) -> None:
        self.conn.execute(
            """UPDATE enrolled_stations
               SET minio_access_key = ?, minio_secret_key = ?, credential_expires_at = ?
               WHERE station_id = ?""",
            (minio_access_key, minio_secret_key, _iso(credential_expires_at), station_id),
        )
        self.conn.commit()
        self._audit(station_id, "credentials_refreshed", {"access_key": minio_access_key})

    def update_station_heartbeat(self, station_id: str) -> None:
        self.conn.execute(
            "UPDATE enrolled_stations SET last_heartbeat_at = ? WHERE station_id = ?",
            (_iso(_utcnow()), station_id),
        )
        self.conn.commit()

    def mark_cloud_registered(self, station_id: str) -> None:
        self.conn.execute(
            "UPDATE enrolled_stations SET cloud_registered = 1 WHERE station_id = ?",
            (station_id,),
        )
        self.conn.commit()

    def delete_station(self, station_id: str) -> bool:
        cursor = self.conn.execute(
            "DELETE FROM enrolled_stations WHERE station_id = ?", (station_id,)
        )
        self.conn.commit()
        if cursor.rowcount > 0:
            self._audit(station_id, "station_revoked", {})
            return True
        return False

    def count_stations(self) -> int:
        row = self.conn.execute("SELECT COUNT(*) as cnt FROM enrolled_stations").fetchone()
        return row["cnt"] if row else 0

    # ── Cloud Sync Queue ──

    def enqueue_sync(
        self, op: str, station_id: str, payload: dict, idempotency_key: str
    ) -> str:
        item_id = str(uuid.uuid4())
        now = _utcnow()
        try:
            self.conn.execute(
                """INSERT INTO cloud_sync_queue
                   (id, op, station_id, payload_json, idempotency_key, queued_at, status)
                   VALUES (?, ?, ?, ?, ?, ?, 'pending')""",
                (item_id, op, station_id, json.dumps(payload), idempotency_key, _iso(now)),
            )
            self.conn.commit()
        except sqlite3.IntegrityError:
            # Duplicate idempotency key — already queued
            logger.debug("Duplicate idempotency_key %s, skipping", idempotency_key)
        return item_id

    def get_pending_sync_items(self, limit: int = 50) -> list[dict]:
        rows = self.conn.execute(
            """SELECT * FROM cloud_sync_queue
               WHERE status = 'pending'
               ORDER BY queued_at ASC LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def mark_sync_success(self, item_id: str) -> None:
        self.conn.execute(
            "UPDATE cloud_sync_queue SET status = 'synced' WHERE id = ?", (item_id,)
        )
        self.conn.commit()

    def mark_sync_failed(self, item_id: str) -> None:
        self.conn.execute(
            """UPDATE cloud_sync_queue
               SET attempt_count = attempt_count + 1, last_attempt_at = ?, status = 'pending'
               WHERE id = ?""",
            (_iso(_utcnow()), item_id),
        )
        self.conn.commit()

    def mark_sync_dead(self, item_id: str) -> None:
        """Mark item as permanently failed after max retries."""
        self.conn.execute(
            "UPDATE cloud_sync_queue SET status = 'dead' WHERE id = ?", (item_id,)
        )
        self.conn.commit()

    # ── Cached Tasks ──

    def upsert_cached_tasks(self, tasks: list[dict]) -> None:
        now = _iso(_utcnow())
        self.conn.execute("DELETE FROM cached_tasks")
        for task in tasks:
            task_id = task.get("id", str(uuid.uuid4()))
            self.conn.execute(
                "INSERT INTO cached_tasks (id, data_json, cached_at) VALUES (?, ?, ?)",
                (task_id, json.dumps(task), now),
            )
        self.conn.commit()

    def get_cached_tasks(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM cached_tasks ORDER BY id"
        ).fetchall()
        return [
            {"id": r["id"], "data": json.loads(r["data_json"]), "cached_at": r["cached_at"]}
            for r in rows
        ]

    def get_task_cache_age_secs(self) -> float | None:
        row = self.conn.execute(
            "SELECT MAX(cached_at) as latest FROM cached_tasks"
        ).fetchone()
        if row and row["latest"]:
            cached = _parse(row["latest"])
            return (_utcnow() - cached).total_seconds()
        return None

    # ── Audit Log ──

    def _audit(self, station_id: str | None, event_type: str, details: dict) -> None:
        self.conn.execute(
            "INSERT INTO audit_log (id, station_id, event_type, details_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), station_id, event_type, json.dumps(details), _iso(_utcnow())),
        )
        self.conn.commit()

    def get_audit_log(
        self, station_id: str | None = None, limit: int = 100
    ) -> list[dict]:
        if station_id:
            rows = self.conn.execute(
                "SELECT * FROM audit_log WHERE station_id = ? ORDER BY created_at DESC LIMIT ?",
                (station_id, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM audit_log ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ── Ego Datasets ──

    def create_ego_dataset(self, name: str, **kwargs) -> dict:
        dataset_id = str(uuid.uuid4())
        now = _iso(_utcnow())
        self.conn.execute(
            """INSERT INTO ego_datasets (id, name, description, tags_json, device_id,
               s3_prefix, metadata_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                dataset_id, name,
                kwargs.get("description"),
                json.dumps(kwargs.get("tags")) if kwargs.get("tags") else None,
                kwargs.get("device_id"),
                kwargs.get("s3_prefix"),
                json.dumps(kwargs.get("metadata")) if kwargs.get("metadata") else None,
                now,
            ),
        )
        self.conn.commit()
        self._audit(None, "ego_dataset_created", {"dataset_id": dataset_id, "name": name})
        return {"id": dataset_id, "name": name, "created_at": now}

    def get_ego_dataset(self, dataset_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM ego_datasets WHERE id = ?", (dataset_id,)
        ).fetchone()
        return dict(row) if row else None

    def get_ego_dataset_by_name(self, name: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM ego_datasets WHERE name = ?", (name,)
        ).fetchone()
        return dict(row) if row else None

    # ── Ego Episodes ──

    def create_ego_episode(self, dataset_id: str, filename: str, **kwargs) -> dict:
        episode_id = str(uuid.uuid4())
        now = _iso(_utcnow())
        self.conn.execute(
            """INSERT INTO ego_episodes (id, dataset_id, filename, session_name, status,
               frame_count, duration_s, resolution_w, resolution_h, fps,
               file_size_bytes, sha256, s3_key, recorded_at, camera_serial,
               has_depth, has_imu, intrinsics_json, rgb_codec, depth_codec,
               video_streamable, video_stream_error, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                episode_id, dataset_id, filename,
                kwargs.get("session_name"),
                kwargs.get("status", "uploading"),
                kwargs.get("frame_count", 0),
                kwargs.get("duration_s", 0.0),
                kwargs.get("resolution_w"),
                kwargs.get("resolution_h"),
                kwargs.get("fps"),
                kwargs.get("file_size_bytes"),
                kwargs.get("sha256"),
                kwargs.get("s3_key"),
                kwargs.get("recorded_at"),
                kwargs.get("camera_serial"),
                1 if kwargs.get("has_depth", True) else 0,
                1 if kwargs.get("has_imu", False) else 0,
                json.dumps(kwargs.get("intrinsics")) if kwargs.get("intrinsics") else None,
                kwargs.get("rgb_codec"),
                kwargs.get("depth_codec"),
                (
                    1 if kwargs.get("video_streamable") is True
                    else 0 if kwargs.get("video_streamable") is False
                    else None
                ),
                kwargs.get("video_stream_error"),
                now,
            ),
        )
        self.conn.commit()
        return {"id": episode_id, "dataset_id": dataset_id, "filename": filename, "created_at": now}

    def update_ego_episode(self, episode_id: str, **kwargs) -> None:
        sets = []
        values = []
        for key in (
            "status",
            "file_size_bytes",
            "sha256",
            "s3_key",
            "cloud_synced",
            "rgb_codec",
            "depth_codec",
            "video_stream_error",
        ):
            if key in kwargs:
                sets.append(f"{key} = ?")
                values.append(kwargs[key])
        if "video_streamable" in kwargs:
            sets.append("video_streamable = ?")
            values.append(
                1 if kwargs["video_streamable"] is True
                else 0 if kwargs["video_streamable"] is False
                else None
            )
        if not sets:
            return
        values.append(episode_id)
        self.conn.execute(
            f"UPDATE ego_episodes SET {', '.join(sets)} WHERE id = ?", values,
        )
        self.conn.commit()

    def get_ego_episode(self, episode_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM ego_episodes WHERE id = ?", (episode_id,)
        ).fetchone()
        return dict(row) if row else None


# ── Helpers ──


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _parse(s: str) -> datetime:
    return datetime.fromisoformat(s)
