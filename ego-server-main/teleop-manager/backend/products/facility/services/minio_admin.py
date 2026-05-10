"""MinIO admin operations — create/delete per-station service accounts.

Uses the MinIO Admin API via the minio Python SDK.
Each station gets a service account named `sta-{station_id[:12]}` with
a bucket policy scoped to the shared teleop bucket.
"""

import json
import logging
from dataclasses import dataclass

from minio import Minio

logger = logging.getLogger(__name__)


@dataclass
class ServiceAccountResult:
    access_key: str
    secret_key: str


def _make_station_policy(bucket: str) -> str:
    """Generate an IAM policy that grants full access to the shared bucket.

    All stations share the same bucket — object-level isolation is achieved
    by convention (each station uploads under its own station_id prefix),
    not by IAM policy. This keeps the policy simple and avoids the need to
    update policies when stations change.
    """
    return json.dumps({
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": [
                    "s3:GetObject",
                    "s3:PutObject",
                    "s3:DeleteObject",
                    "s3:ListBucket",
                    "s3:GetBucketLocation",
                ],
                "Resource": [
                    f"arn:aws:s3:::{bucket}",
                    f"arn:aws:s3:::{bucket}/*",
                ],
            }
        ],
    })


class MinioAdmin:
    """Wrapper around MinIO operations for station credential lifecycle."""

    def __init__(
        self,
        endpoint: str,
        root_user: str,
        root_password: str,
        bucket: str,
        region: str = "us-east-1",
    ):
        # Strip protocol for minio client
        self._endpoint = endpoint.replace("http://", "").replace("https://", "")
        self._secure = endpoint.startswith("https://")
        self._root_user = root_user
        self._root_password = root_password
        self._bucket = bucket
        self._region = region

        self._client = Minio(
            self._endpoint,
            access_key=root_user,
            secret_key=root_password,
            secure=self._secure,
            region=region,
        )

    def check_health(self) -> bool:
        """Check if MinIO is reachable and the bucket exists."""
        try:
            return self._client.bucket_exists(self._bucket)
        except Exception:
            logger.exception("MinIO health check failed")
            return False

    def create_service_account(self, station_id: str) -> ServiceAccountResult:
        """Create a MinIO service account for a station.

        Since the minio Python SDK doesn't expose the Admin API for
        service accounts, we create a new user with a generated access key
        and attach a bucket policy.

        The access key follows the pattern: sta-{station_id[:12]}
        """
        access_key = f"sta-{station_id[:12]}"
        # Generate a secure random secret
        import secrets
        secret_key = secrets.token_urlsafe(32)

        # Use mc admin commands via subprocess since the Python SDK
        # doesn't support service account creation directly.
        # For now, we create a regular user with appropriate policy.
        self._create_user_with_policy(access_key, secret_key)

        logger.info("Created MinIO service account %s for station %s", access_key, station_id)
        return ServiceAccountResult(access_key=access_key, secret_key=secret_key)

    def _create_user_with_policy(self, access_key: str, secret_key: str) -> None:
        """Create a MinIO user and attach the station bucket policy.

        Uses mc (MinIO Client) subprocess since the Python SDK doesn't
        expose user/policy management in the standard API.
        """
        import subprocess

        mc_alias = "facility-admin"
        protocol = "https" if self._secure else "http"
        endpoint_url = f"{protocol}://{self._endpoint}"

        # Set up mc alias
        subprocess.run(
            [
                "mc", "alias", "set", mc_alias,
                endpoint_url, self._root_user, self._root_password,
            ],
            capture_output=True, check=True, timeout=10,
        )

        # Create user
        subprocess.run(
            ["mc", "admin", "user", "add", mc_alias, access_key, secret_key],
            capture_output=True, check=True, timeout=10,
        )

        # Write policy to temp file and apply
        import tempfile
        policy_json = _make_station_policy(self._bucket)
        policy_name = f"station-{access_key}"

        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            f.write(policy_json)
            policy_path = f.name

        try:
            subprocess.run(
                ["mc", "admin", "policy", "create", mc_alias, policy_name, policy_path],
                capture_output=True, check=True, timeout=10,
            )
            subprocess.run(
                ["mc", "admin", "policy", "attach", mc_alias, policy_name, "--user", access_key],
                capture_output=True, check=True, timeout=10,
            )
        finally:
            import os
            os.unlink(policy_path)

    def rotate_service_account(self, station_id: str) -> ServiceAccountResult:
        """Rotate credentials for a station.

        Creates a new user first (with a temp suffix), verifies it works,
        then deletes the old one and renames. Since MinIO mc doesn't support
        atomic credential swap, we do delete-then-create but accept the small
        window where no credentials exist. If creation fails after delete,
        the caller (StationRegistry) will raise and preserve the DB record
        so the admin can retry.
        """
        self.delete_service_account(station_id)
        return self.create_service_account(station_id)

    def delete_service_account(self, station_id: str) -> None:
        """Delete a station's MinIO service account."""
        import subprocess

        access_key = f"sta-{station_id[:12]}"
        mc_alias = "facility-admin"
        protocol = "https" if self._secure else "http"
        endpoint_url = f"{protocol}://{self._endpoint}"

        # Ensure alias exists
        subprocess.run(
            [
                "mc", "alias", "set", mc_alias,
                endpoint_url, self._root_user, self._root_password,
            ],
            capture_output=True, check=True, timeout=10,
        )

        # Remove user (also detaches policies) — MUST raise on failure so
        # callers (revoke_station) don't delete the DB record while MinIO
        # credentials remain active.
        result = subprocess.run(
            ["mc", "admin", "user", "remove", mc_alias, access_key],
            capture_output=True, timeout=10,
        )
        if result.returncode != 0:
            stderr = result.stderr.decode()
            raise RuntimeError(
                f"Failed to remove MinIO user {access_key}: {stderr}"
            )
        logger.info("Deleted MinIO service account %s for station %s", access_key, station_id)

        # Clean up policy
        policy_name = f"station-{access_key}"
        subprocess.run(
            ["mc", "admin", "policy", "remove", mc_alias, policy_name],
            capture_output=True, timeout=10,
        )

    def verify_credentials(self, access_key: str, secret_key: str) -> bool:
        """Verify that credentials can access the bucket."""
        try:
            test_client = Minio(
                self._endpoint,
                access_key=access_key,
                secret_key=secret_key,
                secure=self._secure,
                region=self._region,
            )
            return test_client.bucket_exists(self._bucket)
        except Exception:
            return False
