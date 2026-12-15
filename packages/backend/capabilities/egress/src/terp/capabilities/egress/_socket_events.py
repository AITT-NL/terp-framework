"""What the socket module's audit events name, as the egress guard and the proxy hop read them.

The guard (ADR 0177) and the egress client's own hop to the operator's proxy (ADR 0242) read
the same events the same way: which kind an event is, the host it names as text, a name in its
bare form, and an address with an IPv4-mapped IPv6 address read as the IPv4 address it maps.
"""

from __future__ import annotations

import ipaddress

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

LOOKUP_EVENTS = frozenset({"socket.getaddrinfo", "socket.gethostbyname"})
CONNECTION_EVENTS = frozenset({"socket.connect", "socket.sendto", "socket.sendmsg"})


def bare_name(host: str) -> str:
    return host.strip().lower().rstrip(".")


def normalized(ip: IPAddress) -> IPAddress:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def host_text(host: object) -> str | None:
    if isinstance(host, bytes | bytearray):
        return host.decode("ascii", "replace")
    return host if isinstance(host, str) else None


__all__ = [
    "CONNECTION_EVENTS",
    "LOOKUP_EVENTS",
    "IPAddress",
    "bare_name",
    "host_text",
    "normalized",
]
