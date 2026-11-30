"""``terp release kms-sign``: the signer whose key stays in a key service (ADR 0228 decision 4).

``sign`` holds no key (ADR 0187). It hands a signer the pre-authentication encoding (PAE) on
standard input, and takes ``{"keyid", "sig"}`` from its standard output. This command is that
signer for a key kept in a key service. It:

1. hashes the PAE with SHA-256;
2. has the key service sign that digest with its ECDSA P-256 key;
3. checks the service's answer is a DER signature, the form ``sign`` and every verifier check;
4. verifies it against the public key it was given, and only then prints it, its ``keyid`` that
   key's, never the service's own name for it.

**A key service is one adapter** (:class:`KeyService`). It turns a SHA-256 digest into a DER
signature, and nothing else; the hashing, the check, the key's id and the output stay the
command's, the same for every service. So moving the key, from one cloud's key service to
another, or to a signing server of the owner's own, is a new adapter and a changed argument.
``sign``, the envelope and the deploy side see only an ECDSA P-256 key, and none of them changes.
Azure Key Vault is the first adapter (:class:`AzureKeyVault`).

**The login stands apart from the service** (:func:`github_oidc_token`). It is the job's own OIDC
token, asked for with the request variables GitHub gives a job with ``id-token: write``. Azure
exchanges it with its directory for a token for the vault; a server of one's own can take it
as it is, and check its issuer and subject itself. The token lives only in this process.

**Every request is made with care for the token.** Only https, only to the hosts each step names
(GitHub's request URL as given, the directory, the vault); no redirect is followed; at most
:data:`MOST_BYTES` are read; and no refusal repeats a token.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import http.client
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from terp.cli.release import dsse
from terp.cli.release._common import OIDC_REQUEST_NAMES, ReleaseError

#: The audience Azure's directory takes a GitHub OIDC token for.
AZURE_AUDIENCE = "api://AzureADTokenExchange"
#: The directory that exchanges the job's token for one the vault takes.
AZURE_AUTHORITY = "login.microsoftonline.com"
#: What the exchanged token is for: the data plane of the kind of host the key lives on, a vault or
#: a managed HSM, each its own resource to the directory.
SCOPES = {".vault.azure.net": "https://vault.azure.net/.default", ".managedhsm.azure.net": "https://managedhsm.azure.net/.default"}
#: The hosts a key may live on: a vault, or a managed HSM.
VAULT_HOST_SUFFIXES = tuple(SCOPES)
#: The vault's REST API version the sign call speaks.
VAULT_API_VERSION = "7.4"
#: The most bytes an answer is read to; every answer here is a few hundred.
MOST_BYTES = 1024 * 1024
TIMEOUT_SECONDS = 30.0

_GUID = re.compile(r"\A[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z")
_KEY_PATH = re.compile(r"\A/keys/[A-Za-z0-9-]{1,127}(?:/[0-9a-fA-F]{32})?\Z")

#: One request made, its body answered; a refusal, a redirect or an unreachable host raises.
Transport = Callable[[urllib.request.Request], bytes]


class KeyService(Protocol):
    """Where the key lives: one call that signs a SHA-256 digest with an ECDSA P-256 key."""

    def sign_digest(self, digest: bytes) -> bytes:
        """The DER-encoded ECDSA signature over *digest*, the SHA-256 of the message."""
        ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Follows no redirect: a token is never carried to a host this module did not name."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


def _refusal_body(refusal: urllib.error.HTTPError) -> str:
    """What a refusing host said, its first 2000 bytes; "" where even that cannot be read."""
    try:
        return refusal.read(2000).decode("utf-8", errors="replace")
    except (OSError, http.client.HTTPException, ValueError):
        return ""


def https_transport(request: urllib.request.Request) -> bytes:
    """Make *request* over https, following no redirect; its body, at most :data:`MOST_BYTES`."""
    opener = urllib.request.build_opener(_NoRedirect())
    host = urllib.parse.urlsplit(request.full_url).hostname or "no host"
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            body: bytes = response.read(MOST_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise ReleaseError(f"{host} refused the request ({exc.code})", cause=_refusal_body(exc)) from None
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException, ValueError) as exc:
        raise ReleaseError(f"{host} could not be reached", cause=str(getattr(exc, "reason", exc))) from None
    if len(body) > MOST_BYTES:
        raise ReleaseError(f"{host} answered more than {MOST_BYTES} bytes")
    return body


def _https_parts(url: str, *, what: str, host_ok: Callable[[str], bool]) -> tuple[str, str, str]:
    """*url*'s host, path and query, once it is https to a host *host_ok* admits, with no
    credential or port of its own; a refusal naming *what* otherwise. A request is rebuilt from
    them, so nothing of the given string but those three reaches the wire."""
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        raise ReleaseError(f"{what} is not a URL") from None
    host = parts.hostname or ""
    if parts.scheme != "https" or not host or not host_ok(host) or parts.username or parts.password or port:
        raise ReleaseError(f"{what} must be an https URL on its own host, with no credential or port in it")
    return host, parts.path, parts.query


def _json(body: bytes, what: str) -> dict[str, Any]:
    try:
        answer = json.loads(body)
    except ValueError:
        raise ReleaseError(f"{what} is not JSON") from None
    if not isinstance(answer, dict):
        raise ReleaseError(f"{what} is not a JSON object")
    return answer


def github_oidc_token(audience: str, *, environ: Mapping[str, str], transport: Transport) -> str:
    """The job's OIDC token for *audience*, asked for with the request variables GitHub gives a job
    with ``id-token: write``."""
    url, bearer = (environ.get(name, "") for name in OIDC_REQUEST_NAMES)
    if not url or not bearer:
        raise ReleaseError(
            "no OIDC token can be asked for: this is not a GitHub Actions job, or the job lacks "
            "`permissions: id-token: write`"
        )
    host, path, query = _https_parts(url, what="ACTIONS_ID_TOKEN_REQUEST_URL", host_ok=lambda _host: True)
    asked = "&".join(part for part in (query, urllib.parse.urlencode({"audience": audience})) if part)
    request = urllib.request.Request(
        f"https://{host}{path}?{asked}",
        headers={"Authorization": f"Bearer {bearer}", "Accept": "application/json"},
    )
    answer = _json(transport(request), "GitHub's OIDC answer")
    token = answer.get("value")
    if not isinstance(token, str) or not token:
        raise ReleaseError("GitHub's OIDC answer carries no token")
    return token


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    try:
        return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raise ReleaseError("the key service's signature is not base64url") from None


@dataclass
class AzureKeyVault:
    """A key in Azure Key Vault or a managed HSM, reached with the job's OIDC token exchanged at the
    directory for the app registration *client_id*. The registration needs only the key's ``sign``
    permission, on that one key."""

    key_url: str
    tenant_id: str
    client_id: str
    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    transport: Transport = https_transport

    def __post_init__(self) -> None:
        host, path, _query = _https_parts(
            self.key_url, what="--key-url", host_ok=lambda name: name.endswith(VAULT_HOST_SUFFIXES)
        )
        self.key_url = f"https://{host}{path}"
        self.scope = next(scope for suffix, scope in SCOPES.items() if host.endswith(suffix))
        if not _KEY_PATH.match(path):
            raise ReleaseError("--key-url names a key as https://<vault>.vault.azure.net/keys/<name>[/<version>]")
        for name, value in (("--tenant-id", self.tenant_id), ("--client-id", self.client_id)):
            if not _GUID.match(value):
                raise ReleaseError(f"{name} is a GUID, as Azure shows it")

    def _vault_token(self) -> str:
        assertion = github_oidc_token(AZURE_AUDIENCE, environ=self.environ, transport=self.transport)
        form = urllib.parse.urlencode({
            "client_id": self.client_id,
            "scope": self.scope,
            "grant_type": "client_credentials",
            "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
            "client_assertion": assertion,
        }).encode("ascii")
        request = urllib.request.Request(
            f"https://{AZURE_AUTHORITY}/{self.tenant_id}/oauth2/v2.0/token",
            data=form,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            method="POST",
        )
        token = _json(self.transport(request), "the directory's answer").get("access_token")
        if not isinstance(token, str) or not token:
            raise ReleaseError("the directory's answer carries no access token")
        return token

    def sign_digest(self, digest: bytes) -> bytes:
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

        token = self._vault_token()
        parts = urllib.parse.urlsplit(self.key_url)
        request = urllib.request.Request(
            f"https://{parts.hostname}{parts.path}/sign?api-version={VAULT_API_VERSION}",
            data=json.dumps({"alg": "ES256", "value": _b64url(digest)}).encode("ascii"),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            method="POST",
        )
        value = _json(self.transport(request), "the vault's answer").get("value")
        if not isinstance(value, str):
            raise ReleaseError("the vault's answer carries no signature")
        raw = _b64url_decode(value)
        if len(raw) != 64:
            raise ReleaseError("the vault's signature is not an ES256 one (64 bytes, r then s)")
        return encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))


def kms_sign(service: KeyService, public_key_pem: bytes, message: bytes) -> dict[str, str]:
    """``{"keyid", "sig"}``: *message*, the PAE, signed by *service*, once the signature verifies
    against *public_key_pem*, the key's public half."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec

    key = dsse.load_public_key(public_key_pem)
    if not isinstance(key, ec.EllipticCurvePublicKey):
        raise ReleaseError("a key service signs a digest, so its key is ECDSA P-256; this public key is Ed25519")
    signature = service.sign_digest(hashlib.sha256(message).digest())
    try:
        key.verify(signature, message, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        raise ReleaseError(
            "the key service's signature does not verify against the public key given: it signed with "
            "another key, or --public-key is not the key's public half"
        ) from None
    return {"keyid": dsse.keyid(key), "sig": base64.b64encode(signature).decode("ascii")}


__all__ = [
    "AZURE_AUDIENCE",
    "AzureKeyVault",
    "KeyService",
    "github_oidc_token",
    "https_transport",
    "kms_sign",
]
