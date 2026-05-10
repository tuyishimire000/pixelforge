"""Auth dependencies for the Facility API.

Station auth: Ed25519 signature verification against enrolled stations.
Admin auth: Bearer token matching FACILITY_ADMIN_TOKEN.
"""

from fastapi import HTTPException, Request, status

from core.integrations.crypto import verify_ed25519_signature
from products.facility.models import StationAuth


async def verify_station_signature(request: Request) -> StationAuth:
    """Verify X-Station-Signature against the station's enrolled public key.

    The station signs the request body with its Ed25519 private key and sends:
      X-Station-ID: <station_id>
      X-Station-Signature: <base64 signature>
    """
    store = request.app.state.store

    station_id = request.headers.get("X-Station-ID")
    signature_b64 = request.headers.get("X-Station-Signature")

    if not station_id or not signature_b64:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing X-Station-ID or X-Station-Signature header",
        )

    # Run SQLite lookup off the event loop
    station = await store.run(store.get_station, station_id)
    if station is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Station not enrolled at this facility",
        )

    body = await request.body()
    if not verify_ed25519_signature(station["public_key"], body, signature_b64):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid station signature",
        )

    return StationAuth(
        station_id=station["station_id"],
        station_name=station["station_name"],
        public_key=station["public_key"],
    )


async def verify_admin_token(request: Request) -> None:
    """Verify the admin bearer token."""
    settings = request.app.state.settings

    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header",
        )

    token = auth_header[7:]
    if not settings.admin_token or token != settings.admin_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid admin token",
        )
