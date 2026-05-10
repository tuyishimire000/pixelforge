"""Preflight connectivity checks for all external dependencies.

Usage as standalone script (from teleop-manager/backend/):
    PYTHONPATH=. python -m core.infrastructure.preflight

Usage as library (e.g. in lifespan or health endpoint):
    from core.infrastructure.preflight import run_preflight
    results = await run_preflight()
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

TIMEOUT_S = 5


@dataclass
class CheckResult:
    name: str
    ok: bool
    latency_ms: float = 0.0
    detail: str = ""
    error: str = ""


@dataclass
class PreflightReport:
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def all_ok(self) -> bool:
        return all(c.ok for c in self.checks)

    def to_dict(self) -> dict:
        return {
            "healthy": self.all_ok,
            "checks": {
                c.name: {
                    "ok": c.ok,
                    "latency_ms": round(c.latency_ms, 1),
                    **({"detail": c.detail} if c.detail else {}),
                    **({"error": c.error} if c.error else {}),
                }
                for c in self.checks
            },
        }


async def check_postgres() -> CheckResult:
    """Verify PostgreSQL is reachable and responding."""
    from sqlalchemy import text
    from core.infrastructure.database import async_session_factory

    t0 = time.monotonic()
    try:
        async with async_session_factory() as db:
            row = await db.execute(text("SELECT version()"))
            version = row.scalar()
        latency = (time.monotonic() - t0) * 1000
        short_version = version.split(",")[0] if version else "unknown"
        return CheckResult("postgres", True, latency, detail=short_version)
    except Exception as exc:
        latency = (time.monotonic() - t0) * 1000
        return CheckResult("postgres", False, latency, error=str(exc))


async def check_redis() -> CheckResult:
    """Verify Redis is reachable by PINGing it directly (no arq pool)."""
    from core.infrastructure.config import settings

    t0 = time.monotonic()
    try:
        import redis.asyncio as aioredis

        r = aioredis.from_url(settings.redis_url, socket_connect_timeout=TIMEOUT_S)
        try:
            pong = await asyncio.wait_for(r.ping(), timeout=TIMEOUT_S)
            latency = (time.monotonic() - t0) * 1000
            if pong:
                info = await asyncio.wait_for(r.info("server"), timeout=TIMEOUT_S)
                version = info.get("redis_version", "unknown")
                return CheckResult("redis", True, latency, detail=f"Redis {version}")
            return CheckResult("redis", False, latency, error="PING returned False")
        finally:
            await r.aclose()
    except ImportError:
        latency = (time.monotonic() - t0) * 1000
        try:
            from arq.connections import RedisSettings, create_pool

            rs = RedisSettings.from_dsn(settings.redis_url)
            rs.conn_timeout = TIMEOUT_S
            pool = await asyncio.wait_for(create_pool(rs), timeout=TIMEOUT_S)
            try:
                pong = await pool.ping()
                latency = (time.monotonic() - t0) * 1000
                return CheckResult(
                    "redis", bool(pong), latency,
                    detail="via arq" if pong else "",
                    error="" if pong else "PING failed",
                )
            finally:
                await pool.close()
        except Exception as exc:
            latency = (time.monotonic() - t0) * 1000
            return CheckResult("redis", False, latency, error=str(exc))
    except Exception as exc:
        latency = (time.monotonic() - t0) * 1000
        return CheckResult("redis", False, latency, error=str(exc))


async def check_r2() -> CheckResult:
    """Verify R2 is reachable by listing buckets (lightweight HEAD-like call)."""
    from core.infrastructure.config import settings
    from core.infrastructure.r2 import get_ego_r2_bucket_name, get_teleop_r2_bucket_name

    t0 = time.monotonic()

    if not settings.r2_endpoint_url:
        return CheckResult("r2", False, 0, error="R2 endpoint URL not configured (TELEOP_R2_ENDPOINT_URL)")

    if not settings.r2_access_key_id:
        return CheckResult("r2", False, 0, error="R2 access key not configured (TELEOP_R2_ACCESS_KEY_ID)")

    try:
        import boto3
        from botocore.config import Config as BotoConfig

        client = boto3.client(
            "s3",
            endpoint_url=settings.r2_endpoint_url,
            aws_access_key_id=settings.r2_access_key_id,
            aws_secret_access_key=settings.r2_secret_access_key,
            config=BotoConfig(connect_timeout=TIMEOUT_S, read_timeout=TIMEOUT_S),
        )

        buckets = [get_teleop_r2_bucket_name(), get_ego_r2_bucket_name()]
        unique_buckets: list[str] = []
        for bucket in buckets:
            if bucket and bucket not in unique_buckets:
                unique_buckets.append(bucket)

        def _head_bucket():
            for bucket in unique_buckets:
                client.head_bucket(Bucket=bucket)

        await asyncio.wait_for(asyncio.to_thread(_head_bucket), timeout=TIMEOUT_S)
        latency = (time.monotonic() - t0) * 1000
        return CheckResult(
            "r2", True, latency,
            detail=(
                f"buckets={','.join(unique_buckets)} "
                f"endpoint={settings.r2_endpoint_url}"
            ),
        )
    except Exception as exc:
        latency = (time.monotonic() - t0) * 1000
        err_str = str(exc)
        if "NoSuchBucket" in err_str:
            return CheckResult(
                "r2", False, latency,
                error=f"Configured R2 bucket does not exist at {settings.r2_endpoint_url}: {err_str}",
            )
        if "InvalidAccessKeyId" in err_str or "SignatureDoesNotMatch" in err_str:
            return CheckResult("r2", False, latency, error="R2 credentials are invalid")
        return CheckResult("r2", False, latency, error=err_str)


def check_worker_secret() -> CheckResult:
    """Verify WORKER_API_SECRET is configured (needed for internal endpoints)."""
    import os
    secret = os.environ.get("WORKER_API_SECRET", "")
    if not secret:
        return CheckResult(
            "worker_secret", False, 0,
            error="WORKER_API_SECRET not set — internal endpoints (Pi uploader, facility sync, RunPod callbacks) will return 503",
        )
    return CheckResult("worker_secret", True, 0, detail="configured")


async def run_preflight() -> PreflightReport:
    """Run all preflight checks concurrently and return a report."""
    results = await asyncio.gather(
        check_postgres(),
        check_redis(),
        check_r2(),
        return_exceptions=True,
    )

    checks: list[CheckResult] = []
    names = ["postgres", "redis", "r2"]
    for i, result in enumerate(results):
        if isinstance(result, Exception):
            checks.append(CheckResult(names[i], False, error=f"Check crashed: {result}"))
        else:
            checks.append(result)

    # Synchronous checks
    checks.append(check_worker_secret())

    return PreflightReport(checks=checks)


def _format_report(report: PreflightReport) -> str:
    """Format a preflight report for terminal output."""
    lines = []
    width = max(len(c.name) for c in report.checks)
    for c in report.checks:
        icon = "\033[32m✓\033[0m" if c.ok else "\033[31m✗\033[0m"
        name = c.name.ljust(width)
        latency = f"{c.latency_ms:.0f}ms" if c.latency_ms > 0 else ""
        if c.ok:
            lines.append(f"  {icon} {name}  {latency:>6s}  {c.detail}")
        else:
            lines.append(f"  {icon} {name}  {latency:>6s}  \033[31m{c.error}\033[0m")

    status = "\033[32mAll checks passed\033[0m" if report.all_ok else "\033[31mSome checks failed\033[0m"
    lines.append(f"\n  {status}")
    return "\n".join(lines)


async def _main() -> None:
    """Entry point for standalone execution."""
    print("\n── Preflight checks ──\n")
    report = await run_preflight()
    print(_format_report(report))
    print()
    if not report.all_ok:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(_main())
