# 0242 — Egress goes out through the operator's proxy, and the proxy resolves the name

- **Status:** Accepted on 2026-12-11 and built in the same change. Held by
  `tests/architecture/test_egress_proxy.py`: a request through a real `CONNECT` proxy on
  loopback whose destination name does not resolve, the proxy's credentials sent and kept out
  of every message, TLS verified against the name inside the tunnel, a redirect returned and
  not followed, one deadline over a proxy that never answers, the declaration checked before
  the proxy hears anything, a name that resolves to a denied address refused with a direct
  request's refusal, an undeclared host refused by the egress guard before the tunnel, what
  goes direct, the guard admitting the client's own hop and nothing else, every value of
  `HTTPS_PROXY` and `NO_PROXY` that is refused, and `create_app` refusing a deployed start on
  one. `tests/architecture/test_oidc.py` holds the SSO login route's 502 on such a value.
- **Date:** 2026-12-11.
- **Amends:** [ADR 0117](0117-the-egress-capability-the-rule-was-already-naming.md) (the
  default transport read no proxy and sent a deployment that needed one to write its own
  sender), [ADR 0177](0177-egress-is-refused-at-the-socket-not-only-at-the-import.md) (the
  guard admits the client's connection to the proxy).
- **Relates:** [ADR 0220](0220-a-deploy-tools-edge-adds-its-hop-and-a-release-records-the-framework-it-runs.md)
  (a fact of the host the deploy tool sets, under a name the app may not declare), the
  resolved deployment's `refusedEnvironmentNames` (the proxy names in both spellings,
  `REQUESTS_CA_BUNDLE`, and the `SSL_CERT_` prefix are the executor's; terp-spec 0.54.0 adds
  the lowercase four).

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
spellings, `HTTP_PROXY` and `ALL_PROXY`, which a process inherits from wherever it was
started.
And the request it would hand a proxy is still pinned to an address this process resolved,
which says nothing about the address the proxy connects to.

## Decision

**The default transport sends `https` through the proxy `HTTPS_PROXY` names.** The client
reads exactly `HTTPS_PROXY` and `NO_PROXY`, two of the eight proxy names the deployment
contract reserves (the four `*_PROXY` names in both spellings), once, when it is built, and
nothing else `trust_env` would read. An `https` request whose host
`NO_PROXY` does not name goes to the proxy as `CONNECT host:port`; TLS is negotiated inside the
tunnel and verified against the destination's name, with the deployment's CA selection
(`SSL_CERT_FILE`, `SSL_CERT_DIR`), which is where an inspecting proxy's CA is trusted. The
scheme rule and the exact-host allowlist are checked first, as before, so the proxy is only
ever asked for a declared host. Redirects are not followed. One deadline covers the
connection to the proxy, its answer to `CONNECT`, the handshake and the exchange. A failure
names the proxy's `host:port` in its log context, so a refusal by the proxy reads as one.

**The proxy resolves the name and connects, so nothing is pinned here; the name is still
checked here first.** Before a request is tunnelled it meets two checks a direct request also
meets. First the egress guard in force holds the destination's name. The proxy opens the
connection, so no socket of this process ever names the destination and no event reaches the
guard's hook; the client asks the guard itself, and an undeclared host is refused with
`undeclared_host` through the proxy too. Then the name is resolved here. If any address found
is one the private-address denylist refuses, the request is refused with the same
`denied_address` a direct request gets. A name that resolves only to allowed addresses is
tunnelled, and so is a name that does not resolve here at all: on a network whose only way out
is a proxy, the host's own DNS often answers nothing for an outside name, and the proxy resolves
it itself. Nothing found is pinned, because the proxy connects to the address it finds, not to
this one. An IP-literal destination meets the denylist and the guard's address rule the same
way. A policy with `allow_private_addresses` skips the local lookup, as it skips the denylist.
An IPv6-literal destination is refused through the proxy (`ipv6_literal_through_proxy`, whose
log context names the remedy: a host name, or the address in `NO_PROXY`). The transport writes
the `CONNECT` line from the bare address, and `2001:db8::1:443` is itself an IPv6 address, so a
proxy could dial one that was never checked here.

**Two cases pass those checks, and the proxy's own destination rules hold them.** A name that
only the proxy can resolve, to an address inside the client's network, is reached if the proxy
allows it: this host found nothing to refuse. So is a name whose DNS gives this process an
allowed address and the proxy an internal one a moment later, a rebinding between the two
lookups. This decision makes no wider claim than that.

**What goes direct is resolved, checked and pinned as before:** a destination `NO_PROXY`
names; a loopback destination (`localhost`, `127.0.0.0/8`, `::1`), because the proxy's
loopback is not this machine's; and a plain `http` destination a policy allows, because
`HTTPS_PROXY` carries `https` and `HTTP_PROXY` is not read. `NO_PROXY` is read by the one
grammar terp-spec states for every reader, from 0.54.0 (`docs/proxy-variables.md`): `*`, host
names, domains (`.example.com`, `example.com`, `*.example.com`), IPv4 and IPv6 addresses and
CIDR networks, each but `*` with an optional `:port`, and an IPv6 entry in brackets before a
port. A network matches only an IP-literal destination: a name is never resolved to match one.
The executor that writes the value runs the same examples (`proxy-variables.fixtures.json`,
which the spec ships in both packages), so it refuses at its own start what this reader would
refuse.

**The proxy's own address may be private or loopback.** On a client network it nearly always
is, and refusing it would refuse the only way out. It is not a destination a request can steer:
it is the operator's, under a name a release may not set. It is reached with `http://` and an
explicit port; an `https://` or SOCKS proxy is refused. Credentials in the address
(`http://user:password@host:port`) are decoded and sent as `Proxy-Authorization`, and appear in
no log line, error or `repr`.

**The egress guard admits the client's own hop and nothing else's.** Declaring the proxy as
infrastructure would let every library in the process tunnel through it to any destination,
past the guard's name rule. Instead the transport opens its connection to the proxy inside a
window, on its own thread. It resolves the proxy's name there and connects to those addresses
in turn, and the window passes exactly that: a lookup of the proxy's name, and a connect on
the proxy's port to an address that lookup returned. Every other event in that window is held
as always. The destination named to the
proxy has met the guard's rules before the window opens. A vendor SDK that reads `HTTPS_PROXY`
itself is held at the proxy's address as before.

**A value the client cannot read stops the process at its start.** The capability registers a
boot check (ADR 0218), so `create_app` reads both values once before the app serves: outside
`ENVIRONMENT=local` a value the client cannot read refuses the start, and in local it is a
warning. The check is needed because a client built on first use, as OIDC builds one per
provider host, would otherwise let the process start and fail on a request. A client built
anyway with such a value refuses with `EgressProxyConfigurationError`, a 500 like a mail relay
nobody configured. Its message is generic, because it can reach a client of the app; the
sentence for the operator, naming the variable, the `NO_PROXY` entry and what to write, is in
its log context and in the boot refusal, never in a response. OIDC answers it with its uniform
502, as it answers every egress error. The terp CLI's release jobs and `terp maintenance` turn
it into their own refusal with the same sentence. Neither repeats `HTTPS_PROXY`'s value. A
value without a scheme is read as `http://`, as curl and httpx read it; an empty one is unset.

**A sender supplied to the client reads no proxy.** It is the deployment's own way out and is
handed a pinned target as before.

## Consequences

- An app on a proxy-only host reaches its declared APIs with no change to its code, once the
  deploy tool sets `HTTPS_PROXY` on its services. The terp CLI's release jobs and
  `terp maintenance`, which use the same client, go through a proxy their machine names too.
- **The private-address check holds a proxied name as far as this host's DNS can see.** A
  declared name that resolves inside here is refused, through the proxy as directly. A name
  only the proxy resolves inside, or one rebound between the two lookups, is reached if the
  proxy allows it. That is a smaller promise than a pinned request's, and the README says so.
- **A host resolver that hangs on outside names delays each proxied request until its deadline.**
  The lookup before the tunnel has no time limit of its own. The operating system's resolver
  takes none, and a thread the request waits on for a while and then leaves behind is the ad-hoc
  background runtime `no_adhoc_background_runtime` refuses. So on a host whose resolver waits
  instead of answering for an outside name, a proxied request waits as long as the resolver does.
  One whose deadline passes meanwhile fails when the lookup returns, before the proxy hears it.
  The remedy is a resolver that answers, even if only with "no such name". A `NO_PROXY` entry
  does not help: a direct request resolves the name here too. A time limit on the lookup waits
  for a sanctioned background seam to run it on; the jobs seam runs work, not a bounded wait.
- **Webhook delivery stays direct.** `send_pinned` called with a target its caller pinned is
  never proxied: a webhook's destination is a subscriber's URL with no allowlist, so the
  private-address check is its only control, and a proxy that resolves the name would take it
  away. Delivering webhooks from a proxy-only host is left open.
- **What is not read:** the lowercase spellings (on Linux; on Windows the process environment
  ignores case, so there `https_proxy` is `HTTPS_PROXY`), `HTTP_PROXY`, `ALL_PROXY`, PAC files
  and WPAD,
  and proxy authentication other than Basic (NTLM, Negotiate). An app that installs the egress
  guard and uses a vendor SDK on a proxy-only host has no way out for the SDK yet: admitting the
  SDK's tunnel would take its destinations past the name rule.
