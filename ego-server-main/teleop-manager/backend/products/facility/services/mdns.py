"""mDNS advertisement for facility auto-discovery.

Advertises _teleop-facility._tcp.local so station apps can discover
the facility API without manual IP entry.
"""

import logging
import socket

from zeroconf import ServiceInfo, Zeroconf

logger = logging.getLogger(__name__)

SERVICE_TYPE = "_teleop-facility._tcp.local."


class FacilityMDNS:
    """Advertise the facility API via mDNS/DNS-SD."""

    def __init__(
        self,
        facility_id: str,
        facility_name: str,
        api_port: int,
        lan_ip: str,
    ):
        self._facility_id = facility_id
        self._facility_name = facility_name
        self._api_port = api_port
        self._lan_ip = lan_ip
        self._zeroconf: Zeroconf | None = None
        self._info: ServiceInfo | None = None

    def start(self) -> None:
        """Register the mDNS service."""
        ip_addr = self._lan_ip or _detect_lan_ip()
        if not ip_addr:
            logger.warning("Could not detect LAN IP — mDNS advertisement skipped")
            return

        service_name = f"{self._facility_name}.{SERVICE_TYPE}"
        self._info = ServiceInfo(
            type_=SERVICE_TYPE,
            name=service_name,
            addresses=[socket.inet_aton(ip_addr)],
            port=self._api_port,
            properties={
                "facility_id": self._facility_id,
                "facility_name": self._facility_name,
                "version": "1.0.0",
                "api_path": "/facility",
            },
        )

        self._zeroconf = Zeroconf()
        self._zeroconf.register_service(self._info)
        logger.info(
            "mDNS: advertising %s at %s:%d",
            service_name, ip_addr, self._api_port,
        )

    def stop(self) -> None:
        """Unregister the mDNS service."""
        if self._zeroconf and self._info:
            self._zeroconf.unregister_service(self._info)
            self._zeroconf.close()
            logger.info("mDNS: stopped advertising")
        self._zeroconf = None
        self._info = None


def _detect_lan_ip() -> str | None:
    """Best-effort LAN IP detection.

    Creates a UDP socket to a public DNS and reads the local address.
    No actual traffic is sent.
    """
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.1)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        # Skip loopback and Docker default bridge (172.17.x.x only —
        # 172.16-31.x.x are valid RFC 1918 LAN addresses)
        if ip.startswith("127.") or ip.startswith("172.17."):
            return None
        return ip
    except Exception:
        return None
