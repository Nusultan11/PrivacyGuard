"""Release-managed profiles for the restricted HTTPS worker.

A route requires a reviewed entry in both approval tables. The profile is
packaged in the worker. The image and isolation report are pinned in Core.
"""

from dataclasses import dataclass
from ipaddress import IPv4Address
import re


@dataclass(frozen=True, slots=True)
class HTTPSProfile:
    address: str
    tls_name: str
    path: str

    def __post_init__(self) -> None:
        address = IPv4Address(self.address)
        if (
            not address.is_global or address.is_multicast or address.is_reserved
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", self.tls_name)
            or not re.fullmatch(r"/[a-zA-Z0-9/_-]{1,127}", self.path)
        ):
            raise ValueError("ROUTE_BLOCKED")


# Populate only after qualifying the exact profile and image on the target
# platform. Each Core entry is (image ID, SHA-256 of the isolation report).
HTTPS_PROFILE: HTTPSProfile | None = None
QUALIFIED_IMAGE: tuple[str, str] | None = None
