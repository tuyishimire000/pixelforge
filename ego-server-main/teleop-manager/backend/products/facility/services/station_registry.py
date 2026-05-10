"""Station enrollment, credential lifecycle, and registry management."""

import logging
import uuid
from datetime import datetime, timedelta, timezone

from products.facility.config import FacilitySettings
from products.facility.db.sqlite_store import FacilityStore
from products.facility.services.minio_admin import MinioAdmin

logger = logging.getLogger(__name__)


class StationRegistry:
    """Coordinates enrollment flow: token validation → MinIO account → SQLite record."""

    def __init__(
        self,
        store: FacilityStore,
        minio_admin: MinioAdmin,
        settings: FacilitySettings,
    ):
        self._store = store
        self._minio = minio_admin
        self._settings = settings

    def enroll(
        self,
        enrollment_token: str,
        station_name: str,
        public_key: str,
        hardware_fingerprint: str,
        station_type: str,
    ) -> dict:
        """Enroll a station: validate token, create MinIO creds, persist.

        Returns dict with station_id, minio_endpoint, access_key, secret_key,
        bucket, region, credential_expires_at, facility_id, facility_name.

        Raises ValueError on invalid token, duplicate public key, or MinIO failure.
        """
        # 1. Atomically validate + consume enrollment token (prevents TOCTOU race)
        if not self._store.consume_token_atomically(enrollment_token):
            raise ValueError("Invalid, expired, or exhausted enrollment token")

        # From this point, the token has been consumed. If enrollment fails,
        # the token use is "spent" — this is acceptable because the alternative
        # (rolling back the token) would re-open the race window.

        try:
            return self._do_enroll(
                station_name, public_key, hardware_fingerprint, station_type,
            )
        except Exception:
            # Log but don't try to un-consume the token (avoids race).
            # Tokens have max_uses > 1 to absorb occasional failures.
            logger.exception("Enrollment failed after token consumed")
            raise

    def _do_enroll(
        self,
        station_name: str,
        public_key: str,
        hardware_fingerprint: str,
        station_type: str,
    ) -> dict:
        # 2. Check for duplicate public key (TOFU — one key per station)
        existing = self._store.get_station_by_public_key(public_key)
        if existing:
            raise ValueError(
                f"Public key already enrolled for station '{existing['station_name']}'. "
                "Re-enrollment requires admin revocation first."
            )

        # 3. Generate station ID
        station_id = str(uuid.uuid4())

        # 4. Create per-station MinIO service account
        try:
            creds = self._minio.create_service_account(station_id)
        except Exception as e:
            raise ValueError(f"Failed to create MinIO service account: {e}") from e

        # 5. Verify the new credentials actually work
        if not self._minio.verify_credentials(creds.access_key, creds.secret_key):
            # Rollback: delete the MinIO account
            try:
                self._minio.delete_service_account(station_id)
            except Exception:
                logger.warning("Failed to rollback MinIO account %s", station_id)
            raise ValueError(
                "MinIO service account created but credentials failed verification. "
                "Check MinIO health and bucket configuration."
            )

        # 6. Calculate credential expiry
        expires_at = datetime.now(timezone.utc) + timedelta(
            days=self._settings.credential_ttl_days
        )

        # 7. Persist enrollment in SQLite
        try:
            self._store.enroll_station(
                station_id=station_id,
                station_name=station_name,
                station_type=station_type,
                public_key=public_key,
                hardware_fingerprint=hardware_fingerprint,
                minio_access_key=creds.access_key,
                minio_secret_key=creds.secret_key,
                credential_expires_at=expires_at,
            )
        except Exception as e:
            # Rollback: delete the MinIO account since SQLite persist failed
            try:
                self._minio.delete_service_account(station_id)
            except Exception:
                logger.warning("Failed to rollback MinIO account %s after SQLite error", station_id)
            raise ValueError(f"Failed to persist enrollment: {e}") from e

        logger.info(
            "Enrolled station '%s' (id=%s, key=%s)",
            station_name, station_id, creds.access_key,
        )

        return {
            "station_id": station_id,
            "minio_endpoint": self._settings.minio_external_endpoint or self._settings.minio_endpoint,
            "access_key": creds.access_key,
            "secret_key": creds.secret_key,
            "bucket": self._settings.minio_bucket,
            "region": self._settings.minio_region,
            "credential_expires_at": expires_at,
            "facility_id": self._settings.ensure_facility_id(),
            "facility_name": self._settings.facility_name,
        }

    def refresh_credentials(self, station_id: str) -> dict:
        """Rotate MinIO credentials for an enrolled station.

        Returns dict with access_key, secret_key, credential_expires_at.
        Raises ValueError if station not found or MinIO rotation fails.
        """
        station = self._store.get_station(station_id)
        if not station:
            raise ValueError(f"Station {station_id} not enrolled")

        # Rotate MinIO credentials
        try:
            creds = self._minio.rotate_service_account(station_id)
        except Exception as e:
            raise ValueError(f"Failed to rotate MinIO credentials: {e}") from e

        expires_at = datetime.now(timezone.utc) + timedelta(
            days=self._settings.credential_ttl_days
        )

        # Update store
        self._store.update_station_credentials(
            station_id=station_id,
            minio_access_key=creds.access_key,
            minio_secret_key=creds.secret_key,
            credential_expires_at=expires_at,
        )

        logger.info("Refreshed credentials for station %s", station_id)

        return {
            "access_key": creds.access_key,
            "secret_key": creds.secret_key,
            "credential_expires_at": expires_at,
        }

    def get_credential_status(self, station_id: str) -> dict:
        """Get credential status for a station.

        Returns dict with station_id, access_key, credential_expires_at,
        days_until_expiry, needs_refresh, facility_healthy.
        Raises ValueError if station not found.
        """
        station = self._store.get_station(station_id)
        if not station:
            raise ValueError(f"Station {station_id} not enrolled")

        expires_at = datetime.fromisoformat(station["credential_expires_at"])
        now = datetime.now(timezone.utc)
        days_until = (expires_at - now).days

        return {
            "station_id": station_id,
            "access_key": station["minio_access_key"],
            "credential_expires_at": expires_at,
            "days_until_expiry": max(0, days_until),
            "needs_refresh": days_until <= self._settings.credential_refresh_window_days,
            "facility_healthy": self._minio.check_health(),
        }

    def revoke_station(self, station_id: str) -> bool:
        """Revoke a station's enrollment and delete MinIO credentials.

        Returns True if station was found and fully revoked.
        Raises RuntimeError if MinIO deletion fails (station record is NOT
        removed to prevent orphaned credentials).
        """
        station = self._store.get_station(station_id)
        if not station:
            return False

        # Delete MinIO service account FIRST — if this fails, don't remove
        # the DB record so we can retry later.
        try:
            self._minio.delete_service_account(station_id)
        except Exception as e:
            logger.exception("Failed to delete MinIO account for station %s", station_id)
            raise RuntimeError(
                f"MinIO account deletion failed for station {station_id}. "
                f"Station record preserved for retry. Error: {e}"
            ) from e

        # MinIO account deleted — now safe to remove from store
        self._store.delete_station(station_id)
        logger.info("Revoked station %s (%s)", station_id, station.get("station_name"))
        return True

    def record_heartbeat(self, station_id: str) -> None:
        """Update last_heartbeat_at for a station."""
        self._store.update_station_heartbeat(station_id)
