"""The two things that can go wrong on the way out, as typed errors, and the setting
that stops the way out from being taken at all.

Each is an ``AppError`` subclass, so a failed outbound call reaches a client through
the same envelope as every other failure rather than as whichever exception the
transport happened to raise. The distinction between them is who has to act: a refusal
is the application's own declaration saying no, a failure is the far end, and a proxy
configuration error is the environment the process was started in.
"""

from __future__ import annotations

from terp.core import AppError


class EgressRefusedError(AppError):
    """502 — the declared egress policy refuses this target.

    Raised *before* any connection: a scheme the policy does not allow, a host that is
    not on the allowlist, a name that will not resolve, or an address inside a denied
    range. The status is 502 rather than 400 because the caller of the API did not do
    anything wrong — the application is declining to make a call it was configured not
    to make, which from the outside is an upstream that cannot be reached.
    """

    status_code = 502
    code = "egress_refused"
    default_message = "The outbound request was not permitted."


class EgressFailedError(AppError):
    """502 — the far end failed: a timeout, a refused connection, a transport error.

    Deliberately not a carrier for the transport's own message. What went wrong belongs
    in the log with the exception chained to it; what reaches the client is that an
    upstream call did not succeed. A driver's error string routinely names an internal
    host or a path, and an error response is exactly where that must not surface.
    """

    status_code = 502
    code = "egress_failed"
    default_message = "An outbound request did not complete."


class EgressProxyConfigurationError(AppError):
    """500 — the environment names a proxy this application cannot use (ADR 0242).

    Raised when an :class:`~terp.capabilities.egress.EgressClient` is built while
    ``HTTPS_PROXY`` or ``NO_PROXY`` holds a value it cannot read. A 500 rather than a
    502, like a mail relay nobody configured: nothing upstream failed, the process was
    started with a setting it cannot act on. ``create_app`` reads both values before the
    app serves (a boot check), so outside ``ENVIRONMENT=local`` the process does not
    start. The message is the generic default, because it may reach a client; the
    sentence for the operator, naming the variable, the entry and what to write instead,
    is ``log_context["problem"]``. Neither repeats ``HTTPS_PROXY``'s value, which may carry
    credentials.
    """

    status_code = 500
    code = "egress_proxy_misconfigured"
    default_message = "Outbound requests are not configured correctly for this application."


__all__ = ["EgressFailedError", "EgressProxyConfigurationError", "EgressRefusedError"]
