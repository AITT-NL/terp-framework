# 0241 — Egress goes out through the operator's proxy, and the proxy resolves the name

- **Status:** Accepted on 2026-12-11 and built in the same change. Held by
  `tests/architecture/test_egress_proxy.py`: a request through a real `CONNECT` proxy on
  loopback whose destination name does not resolve, the proxy's credentials sent and kept out
  of every message, TLS verified against the name inside the tunnel, a redirect returned and
  not followed, one deadline over a proxy that never answers, the declaration checked before
  the proxy hears anything, what goes direct, the guard admitting the client's own hop and
  nothing else, and every value of `HTTPS_PROXY` and `NO_PROXY` that is refused.
- **Date:** 2026-12-11.
- **Amends:** [ADR 0117](0117-the-egress-capability-the-rule-was-already-naming.md) (the
  default transport read no proxy and sent a deployment that needed one to write its own
  sender), [ADR 0177](0177-egress-is-refused-at-the-socket-not-only-at-the-import.md) (the
  guard admits the client's connection to the proxy).
- **Relates:** [ADR 0220](0220-a-deploy-tools-edge-adds-its-hop-and-a-release-records-the-framework-it-runs.md)
  (a fact of the host the deploy tool sets, under a name the app may not declare), the
  resolved deployment's `refusedEnvironmentNames` (`HTTPS_PROXY`, `NO_PROXY`,
  `REQUESTS_CA_BUNDLE`, and the `SSL_CERT_` prefix are the executor's).

## Context

On a client network the host often reaches the internet through a forward proxy and nothing
else. The deployment contract already provides for it: the resolved deployment refuses
`HTTPS_PROXY`, `NO_PROXY` and the certificate variables in a release, because "the executor
owns them, and sets from its own host's configuration what a host needs, such as a proxy or a
certificate bundle".

The egress client never read them. Its transport built its HTTP client with
`trust_env=False`, so that an ambient proxy could not quietly unpin a request, and the README
said a proxy needed "an explicitly supplied sender that preserves the declared policy and
verified target". No deployment supplies one, and an app author cannot: the proxy's address is
a fact of the host the app lands on, not of its source. So on such a host every outbound call
an app made through `EgressClient` failed in Test and production, while it worked in
development, where the machine had a direct way out.

Turning `trust_env` on is not the fix. It reads more than the operator set: the lowercase
spellings, which an app may declare as variables of its own, `HTTP_PROXY` and `ALL_PROXY`.
And the request it would hand a proxy is still pinned to an address this process resolved,
which says nothing about the address the proxy connects to.

## Decision

**The default transport sends `https` through the proxy `HTTPS_PROXY` names.** The client
reads exactly `HTTPS_PROXY` and `NO_PROXY`, the two names the deployment contract reserves,
once, when it is built, and nothing else `trust_env` would read. An `https` request whose host
`NO_PROXY` does not name goes to the proxy as `CONNECT host:port`; TLS is negotiated inside the
tunnel and verified against the destination's name, with the deployment's CA selection
(`SSL_CERT_FILE`, `SSL_CERT_DIR`), which is where an inspecting proxy's CA is trusted. The
scheme rule and the exact-host allowlist are checked first, as before, so the proxy is only
ever asked for a declared host. Redirects are not followed. One deadline covers the
connection to the proxy, its answer to `CONNECT`, the handshake and the exchange. A failure
names the proxy's `host:port` in its log context, so a refusal by the proxy reads as one.

**The proxy resolves the name, so there is no address to pin or check here.** The client does
not look a proxied name up. It could not pin what it found: the proxy resolves the name
itself, and the address the proxy connects to is not the one this process would see, which is
the very gap between check and connect that the pin exists to close. And on a network whose
only way out is a proxy, the host's own DNS often answers nothing for an outside name, so a
local lookup would refuse every call. Through the proxy the destination is bounded by the
exact-host allowlist: a request goes only to a name the app declared. A declared host whose DNS
points inside the client's network is the proxy's to refuse, as other traffic the process
cannot attribute is the deployment's network policy's (ADR 0177). An IP-literal destination
needs no lookup, so it still meets the private-address denylist here before it is tunnelled.

**What goes direct is resolved, checked and pinned as before:** a destination `NO_PROXY`
names; a loopback destination (`localhost`, `127.0.0.0/8`, `::1`), because the proxy's
loopback is not this machine's; and a plain `http` destination a policy allows, because
`HTTPS_PROXY` carries `https` and `HTTP_PROXY` is not read. `NO_PROXY` takes `*`, host names,
domains (`.example.com`, `example.com`, `*.example.com`), IP addresses and CIDR networks, each
with an optional `:port`. A network matches only an IP-literal destination: a name is never
resolved to match one.

**The proxy's own address may be private or loopback.** On a client network it nearly always
is, and refusing it would refuse the only way out. It is not a destination a request can steer:
it is the operator's, under a name a release may not set. It is reached with `http://` and an
explicit port; an `https://` or SOCKS proxy is refused. Credentials in the address
(`http://user:password@host:port`) are decoded and sent as `Proxy-Authorization`, and appear in
no log line, error or `repr`.

**The egress guard admits the client's own hop and nothing else's.** Declaring the proxy as
infrastructure would let every library in the process tunnel through it to any destination,
past the guard's name rule. Instead the transport opens its connection to the proxy inside a
window, on its own thread, in which a lookup of the proxy's name and a connect to the proxy's
port pass; every other event in that window is held as always. A vendor SDK that reads
`HTTPS_PROXY` itself is held at the proxy's address as before.

**A value the client cannot read refuses the client.** `EgressProxyConfigurationError`, a 500
like a mail relay nobody configured, names the variable and what to write, and never repeats
`HTTPS_PROXY`'s value. Most apps build their client at import, so the process does not start. A
value without a scheme is read as `http://`, as curl and httpx read it; an empty one is unset.

**A sender supplied to the client reads no proxy.** It is the deployment's own way out and is
handed a pinned target as before.

## Consequences

- An app on a proxy-only host reaches its declared APIs with no change to its code, once the
  deploy tool sets `HTTPS_PROXY` on its services. The terp CLI's release jobs and
  `terp maintenance`, which use the same client, go through a proxy their machine names too.
- **The private-address check does not hold a proxied name.** A policy that keeps
  `allow_private_addresses` off still refuses a private IP literal, but a declared name that
  resolves inside is reached if the proxy allows it. That is a smaller promise than a direct
  request's, and the README says so.
- **Webhook delivery stays direct.** `send_pinned` called with a target its caller pinned is
  never proxied: a webhook's destination is a subscriber's URL with no allowlist, so the
  private-address check is its only control, and a proxy that resolves the name would take it
  away. Delivering webhooks from a proxy-only host is left open.
- **What is not read:** the lowercase spellings, `HTTP_PROXY`, `ALL_PROXY`, PAC files and WPAD,
  and proxy authentication other than Basic (NTLM, Negotiate). An app that installs the egress
  guard and uses a vendor SDK on a proxy-only host has no way out for the SDK yet: admitting the
  SDK's tunnel would take its destinations past the name rule.
