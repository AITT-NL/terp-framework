"""``https://example.com/`` as the stack check serves it: one page, behind a proxy of its own.

    python scripts/upstream_stand_in.py DIRECTORY    # what check_stack.compose.yml runs

The app calls one host it does not run (``app/modules/notices/upstream.py``), and the stack
check requires a stored 200 from it. The real host answers a CI runner as it likes: a 403
once turned the lane red with nothing wrong in the app. Accepting any status would prove
less, so the check brings a host that answers.

The app does not change for it. Its policy refuses a private address, which is all a
container has, so this is not a second host the policy would have to admit. It is the way
out a client network has: an inspecting forward proxy. The worker is given its address in
``HTTPS_PROXY`` and its authority in ``SSL_CERT_FILE``, two settings that belong to whoever
runs an app and never to the app. The job still asks for ``https://example.com/``, its client
still holds the call to the policy and the certificate to that name, and the answer still
goes through file storage.

It answers ``CONNECT`` for that one host, ends the TLS itself and serves the page; it never
connects onwards. Its authority is made when it starts. Only the authority's certificate is
written to DIRECTORY, for the worker to trust; the keys are gone once they are loaded.
"""

from __future__ import annotations

import pathlib
import ssl
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

#: The one host it plays: the one the app's egress policy declares.
HOST = "example.com"

#: Where it listens, and the file in DIRECTORY that holds its authority's certificate. Both
#: are named to the worker in check_stack.compose.yml.
PORT = 3128
AUTHORITY = "authority.pem"

PAGE = b"<!doctype html><title>Example Domain</title><p>Served by the stack check.</p>\n"

#: Shaped as RFC 5280 asks (key usages, key identifiers): Python's client verifies strictly.
_CERTIFICATES = f"""
[req]
distinguished_name = name
prompt = no
[name]
CN = {HOST}
[authority]
basicConstraints = critical, CA:true
keyUsage = critical, keyCertSign
subjectKeyIdentifier = hash
[upstream]
basicConstraints = critical, CA:false
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = DNS:{HOST}
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
"""


def issue(directory: pathlib.Path) -> ssl.SSLContext:
    """A new authority, its certificate in *directory*, and a server context for :data:`HOST`.

    With the image's own ``openssl``: it is there wherever the CA bundle is, and the app
    declares no library that makes certificates.
    """
    with tempfile.TemporaryDirectory() as scratch:
        made = pathlib.Path(scratch)
        (made / "certificates.cnf").write_text(_CERTIFICATES, encoding="utf-8")
        for name, *signed in (
            ("authority", "-subj", "/CN=The stack check's authority"),
            ("upstream", "-CA", "authority.pem", "-CAkey", "authority.key"),
        ):
            subprocess.run(  # noqa: S603 - a fixed argv: every argument is written above or here
                [  # noqa: S607 - openssl is found on PATH, wherever the image keeps it
                    *("openssl", "req", "-x509", "-config", "certificates.cnf", "-extensions", name),
                    *("-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-noenc", "-days", "30"),
                    *("-keyout", f"{name}.key", "-out", f"{name}.pem", *signed),
                ],
                cwd=made,
                check=True,
                stderr=subprocess.DEVNULL,
            )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(made / "upstream.pem", made / "upstream.key")
        (directory / AUTHORITY).write_bytes((made / "authority.pem").read_bytes())
    return context


class _Page(BaseHTTPRequestHandler):
    """The host's own side, inside the tunnel."""

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)


class _Proxy(BaseHTTPRequestHandler):
    """The proxy's side: a tunnel to the one host, a refusal for every other."""

    server: StandIn

    def do_CONNECT(self) -> None:
        if self.path != f"{HOST}:443":
            self.send_error(403, f"only {HOST}:443 is reached from here")
            return
        self.send_response(200, "Connection established")
        self.end_headers()
        with self.server.tls.wrap_socket(self.connection, server_side=True) as tunnel:
            _Page(tunnel, self.client_address, self.server)


class StandIn(ThreadingHTTPServer):
    """The proxy and the host behind it. Each request is logged, so the check can read it."""

    daemon_threads = True

    def __init__(self, address: tuple[str, int], directory: pathlib.Path) -> None:
        # Before it listens: whoever finds the port open finds the certificate written.
        self.tls = issue(directory)
        super().__init__(address, _Proxy)


def main(argv: list[str] | None = None) -> int:
    (directory,) = sys.argv[1:] if argv is None else argv
    with StandIn(("", PORT), pathlib.Path(directory)) as server:
        server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
