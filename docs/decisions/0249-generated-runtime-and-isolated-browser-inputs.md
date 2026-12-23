# 0249 — Generated builds can select a compatible runtime and a secure browser origin

Proposed on 2026-12-22. Amends ADRs 0187 and 0219.

## Context

A locked native wheel can require a different Python minor and dynamically
linked runtime libraries. A generated build must support that wheel without
opening the Dockerfile to arbitrary shell text. A browser on a service name
over HTTP also loses secure cookies on refresh and cannot use some browser APIs.

## Decision

A generated backend can request the package names listed by the framework.
The python3.13 entry selects the official CPython image for the dependency
stage and the final stage. Both stages follow the same digest. The remaining
entries install individual libraries in the final stage. The recipe uses
Debian's signed trixie archive at the date in the table. Disable the archive
freshness check only for this historical snapshot. Keep signature and package
hash checks and fail on an incomplete update. Review snapshot availability,
security updates, base compatibility and the digest together at each refresh.

A checkout can commit an empty conformance/terp-https beside its suite lock.
The image includes the NSS tools from a dated Ubuntu archive. The build
lists all tests offline as its unprivileged user. The release records the
framework launcher as its signed command. Ordinary suites still receive
their existing command. An older runner cannot run an opted-in suite
successfully because it cannot provide the required isolated origin.

The launcher terminates HTTPS on loopback in the disposable suite container.
It forwards only to the runner-supplied HTTP service, strips hop and forwarded
headers and leaves redirects to the client. The private key of the temporary
CA is discarded after issuance. Only the child process receives the temporary
browser profile and additional Node trust. The endpoint exercises HTTPS
behaviour inside Chromium. Public certificate and ingress checks are separate.
WebSocket upgrades and external routes are outside this first implementation.

## Verification

The deployment generator tests hold the existing default to its golden
bytes and exercise both runtime stages, the library order and refusals.
Release tests check the signed command against the generated Dockerfile.
The Node tests cover invalid targets, request forwarding, cookies and
redirects. Cold builds and a browser with a fresh profile test the two
archive sources and actual certificate trust.
