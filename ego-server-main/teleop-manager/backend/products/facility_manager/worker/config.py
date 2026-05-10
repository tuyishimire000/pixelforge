"""Worker configuration — reads from environment variables."""
import os


# API connection (cloud)
API_URL = os.environ.get("WORKER_API_URL", "http://localhost:8000")
API_SECRET = os.environ.get("WORKER_API_SECRET", "")  # shared secret with API

# Local MinIO (facility LAN)
MINIO_ENDPOINT = os.environ.get("MINIO_ENDPOINT", "http://localhost:9002")
MINIO_ACCESS_KEY = os.environ.get("MINIO_ACCESS_KEY", "teleop-admin")
MINIO_SECRET_KEY = os.environ.get("MINIO_SECRET_KEY", "changeme-in-production")
MINIO_BUCKET = os.environ.get("MINIO_BUCKET", "teleop-staging")
MINIO_REGION = os.environ.get("MINIO_REGION", "us-east-1")

# Destination S3 bucket for aggregated datasets (US)
S3_DEST_BUCKET = os.environ.get("S3_DEST_BUCKET", "")
S3_DEST_REGION = os.environ.get("S3_DEST_REGION", "us-east-1")
S3_DEST_ACCESS_KEY = os.environ.get("S3_DEST_ACCESS_KEY", "")
S3_DEST_SECRET_KEY = os.environ.get("S3_DEST_SECRET_KEY", "")

# Poll interval
POLL_INTERVAL_SECS = int(os.environ.get("WORKER_POLL_INTERVAL", "30"))
