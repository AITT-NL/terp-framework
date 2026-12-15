# Egress resource limits

`EgressPolicy.timeout_seconds` supplies one elapsed-time budget for the default HTTP
transport. TCP connection, TLS negotiation, request writes, response headers and every
response read share that budget. An upstream sending occasional bytes cannot restart
it. Socket operations use the remaining budget and close on failure; no detached HTTP
worker continues the request after the caller times out.

Resolution time reduces the remaining transport budget. If a resolver returns after
the budget expires, no connection is opened. The synchronous operating-system
`getaddrinfo` call is not cancellable through this API, so this is not a hard deadline
for a blocked system resolver. Configure the resolver's own timeout or supply a bounded
resolver. Custom resolver and sender seams must preserve these resource guarantees.

The default transport sends `Accept-Encoding: identity`, overriding a supplied encoding
header, and rejects any other response content encoding before reading its body. It
never passes compressed input through an unbounded decoder. `max_response_bytes` limits
raw identity bytes accumulated in a byte buffer; headers and network framing have the
HTTP parser's separate bounds. Upstreams that require compression need to support
identity encoding before adopting this transport behavior.

Address pinning, the original TLS hostname, certificate verification and disabled
redirects remain enforced. Verified CA selection through `SSL_CERT_FILE` or
`SSL_CERT_DIR` is preserved. Timeout values must be finite and positive; the
response cap must be a positive integer.

# Behind the operator's proxy

On a host whose only way out is a forward proxy, the deployment sets `HTTPS_PROXY`
(`http://host:port`, or `http://user:password@host:port` where the proxy asks for
credentials) and, where some destinations are reached directly, `NO_PROXY`. The client's
default transport reads exactly those two names when the client is built, and nothing
else `trust_env` would read: not the lowercase spellings, not `HTTP_PROXY` or
`ALL_PROXY` (ADR 0242). On Linux that keeps `https_proxy` out; on Windows the process
environment ignores case, so there `https_proxy` is `HTTPS_PROXY`. The deployment contract
reserves all eight names (`refusedEnvironmentNames` in terp-spec's resolved deployment), so
a release sets none of them.

An `https` request is then sent with `CONNECT host:port` to the proxy, and TLS is
negotiated inside the tunnel against the destination's name. The scheme rule and the
exact-host allowlist are checked first, as always, so the proxy is only ever asked for a
declared host. Then the egress guard in force holds the name, and the client resolves it:
an address inside the private-address denylist refuses the request, as it does a direct
one. Nothing found is pinned, because the proxy resolves the name again and connects to
what it finds, and a name that does not resolve here is still sent. So two cases are left
to the proxy's own destination rules: a name only the proxy resolves to an internal
address, and DNS that answers differently between the two lookups. An IP-literal
destination meets the same checks, and an IPv6 literal is refused through the proxy: name
it by a host name, or list it in `NO_PROXY`. One deadline covers the connection to the proxy,
its answer and the exchange inside the tunnel; redirects are not followed. Destinations
`NO_PROXY` names, loopback destinations and plain `http` destinations are reached
directly, resolved and pinned as before. `NO_PROXY` is read by the grammar terp-spec
states for every reader (`docs/proxy-variables.md`, from 0.54.0): `*`, host names, domains
(`.example.com`), IPv4 and IPv6 addresses and CIDR networks, each but `*` with an optional
`:port`. An inspecting proxy's CA is trusted through `SSL_CERT_FILE`.

The proxy's own address may be private or loopback: it is the operator's, not a
destination a request can steer. Its credentials go to the proxy as
`Proxy-Authorization` and appear in no log line, error or `repr`. `create_app` reads both
values once before the app serves (a boot check, ADR 0218), so outside `ENVIRONMENT=local`
a value the client cannot read refuses the start, naming the variable, the entry and what
to write. A client built anyway refuses with `EgressProxyConfigurationError` (500), whose
message is generic and whose log context carries that sentence. With the egress guard installed, the client's own connection
to the proxy is admitted and no other library's is. A client given its own `sender` reads
no proxy: that sender is the deployment's way out. `send_pinned`, called directly with a
target its caller pinned (webhook delivery), is sent directly too.
