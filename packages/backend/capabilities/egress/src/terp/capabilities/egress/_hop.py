"""The egress client's own connection to the operator's proxy, past the egress guard (ADR 0242).

The guard (:mod:`terp.capabilities.egress.guard`, ADR 0177) does not declare the operator's
proxy: declared as infrastructure, it would let every library tunnel through it to any
destination, past the name rule. The client's transport opens its connection to the proxy
inside :func:`admitting_proxy_hop` instead. On that thread, for that call alone, the guard's
hook passes a lookup of the proxy's name and a connect on the proxy's port to an address that
lookup returned, and holds every other event as always.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterator
from contextlib import contextmanager
from threading import local
from typing import Any

from terp.capabilities.egress._socket_events import (
    CONNECTION_EVENTS,
    LOOKUP_EVENTS,
    IPAddress,
    bare_name,
    host_text,
    normalized,
)
from terp.capabilities.egress.ssrf import as_ip_literal, resolve_host

#: Set while the egress client's transport opens its connection to the operator's proxy on
#: this thread: the :class:`ProxyHop` it opens, which the guard's hook asks first.
_proxy_hop = local()


class ProxyHop:
    """The connection to the operator's proxy one transport is opening (ADR 0242).

    It admits a lookup of the proxy's own name, and a connect on the proxy's port to an
    address that lookup returned, and nothing else: until :meth:`resolve` has run, no
    connect passes at all.
    """

    def __init__(self, host: str, port: int) -> None:
        self.name = bare_name(host)
        self.port = port
        self.addresses: frozenset[IPAddress] = frozenset()

    def resolve(self) -> list[str]:
        """The proxy's addresses, in the resolver's order, each once; the ones admitted."""
        found = list(dict.fromkeys(resolve_host(self.name)))
        self.addresses = frozenset(normalized(ipaddress.ip_address(ip)) for ip in found)
        return found

    def admits(self, event: str, args: tuple[Any, ...]) -> bool:
        if event in LOOKUP_EVENTS:
            name = host_text(args[0]) if args else None
            return name is not None and bare_name(name) == self.name
        peer = args[1] if event in CONNECTION_EVENTS and len(args) > 1 else None
        if not (isinstance(peer, tuple) and len(peer) > 1 and peer[1] == self.port):
            return False
        literal = as_ip_literal(host_text(peer[0]) or "")
        return literal is not None and normalized(ipaddress.ip_address(literal)) in self.addresses


@contextmanager
def admitting_proxy_hop(host: str, port: int) -> Iterator[ProxyHop]:
    """Pass the egress transport's own connection to the operator's proxy, and nothing else.

    Inside it, on this thread, a lookup of *host* passes, and once the transport has
    resolved *host* through the hop it yields, a connect to one of those addresses on
    *port* passes; every other event is held as always. The transport opens the connection
    to the proxy and only that inside it, with the address ``HTTPS_PROXY`` named, so no
    destination a request can steer is ever admitted here. The proxy's own address is not
    held to the denylist: on a client network it is almost always private, and it is the
    operator's.
    """
    previous = getattr(_proxy_hop, "peer", None)
    hop = ProxyHop(host, port)
    _proxy_hop.peer = hop
    try:
        yield hop
    finally:
        _proxy_hop.peer = previous


def proxy_hop() -> ProxyHop | None:
    """The hop this thread is opening, or ``None``: what the guard's hook asks first."""
    return getattr(_proxy_hop, "peer", None)


__all__ = ["ProxyHop", "admitting_proxy_hop", "proxy_hop"]
