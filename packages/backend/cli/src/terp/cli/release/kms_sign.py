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

**Every request goes through the declared egress client** (:func:`~terp.cli.release._common.egress_client`,
ADR 0117), the one way the release jobs reach the network. Each is allowed exactly the host its
step names (GitHub's request URL as given, the directory, the vault), over https only; it
follows no redirect, reads at most :data:`MOST_BYTES`, and holds the address to the SSRF
denylist. No refusal repeats a token, and a token is sent only in the characters a token is
written in. So it runs where ADR 0228 runs it, on a GitHub-hosted runner: it reaches the vault's
public endpoint directly, never a private endpoint and never through a proxy.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import urllib.parse
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from terp.cli.release import dsse
from terp.cli.release._common import OIDC_REQUEST_NAMES, ClientFor, ReleaseError, egress_client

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
#: How much of a refusing host's answer its refusal quotes.
QUOTED_BYTES = 2000

_GUID = re.compile(r"\A[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z")
_KEY_PATH = re.compile(r"\A/keys/[A-Za-z0-9-]{1,127}(?:/[0-9a-fA-F]{32})?\Z")
#: What a bearer token or a JWT is written in. Anything else is refused before it is sent, so no
#: header the transport refuses ever echoes a token into its own error.
_TOKEN = re.compile(r"\A[A-Za-z0-9._~+/=-]+\Z")


class KeyService(Protocol):
    """Where the key lives: one call that signs a SHA-256 digest with an ECDSA P-256 key."""

    def sign_digest(self, digest: bytes) -> bytes:
        """The DER-encoded ECDSA signature over *digest*, the SHA-256 of the message."""
        ...


def _https_parts(url: str, *, what: str, host_ok: Callable[[str], bool]) -> tuple[str, str, str]:
    """*url*'s host, path and query, once it is https to a host *host_ok* admits, with no
    credential or port of its own; a refusal naming *what* otherwise. A request is rebuilt from
    them, so nothing of the given string but those three reaches the wire."""
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
        (parts.hostname or "").encode("idna")  # a host no resolver takes, a label past 63 characters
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


def _token(value: Any, refusal: str) -> str:
    """*value* when it is a token as tokens are written; *refusal* otherwise."""
    if not isinstance(value, str) or not _TOKEN.match(value):
        raise ReleaseError(refusal)
    return value


def _ask(
    client_for: ClientFor, method: str, url: str, *, what: str, headers: Mapping[str, str], body: bytes | None = None
) -> dict[str, Any]:
    """The JSON object *url* answered, asked through an egress client allowed only its host.

    A refusal names the host and quotes what it said, never the request: a request carries a
    token, an answer does not. A redirect is an answer that is not 200, so it is refused here
    and followed by nobody.
    """
    host = urllib.parse.urlsplit(url).hostname or "no host"
    client = client_for(url, MOST_BYTES)
    from terp.capabilities.egress import EgressFailedError, EgressRefusedError

    try:
        answer = client.request(method, url, body=body, headers=headers)
    except (EgressFailedError, EgressRefusedError) as exc:
        # The failure's kind (ReadTimeout, ConnectError, the egress refusal) and its log context,
        # never the transport's text, which may quote a header.
        kind = type(exc.__cause__ or exc).__name__
        raise ReleaseError(f"{host} could not be reached", cause=f"{kind}: {exc.log_context}") from exc
    if answer.status_code != 200:
        quoted = answer.content[:QUOTED_BYTES].decode("utf-8", errors="replace")
        raise ReleaseError(f"{host} refused the request ({answer.status_code})", cause=quoted)
    return _json(answer.content, what)


def github_oidc_token(audience: str, *, environ: Mapping[str, str], client_for: ClientFor = egress_client) -> str:
    """The job's OIDC token for *audience*, asked for with the request variables GitHub gives a job
    with ``id-token: write``."""
    url, bearer = (environ.get(name, "") for name in OIDC_REQUEST_NAMES)
    if not url or not bearer:
        raise ReleaseError(
            "no OIDC token can be asked for: this is not a GitHub Actions job, or the job lacks "
            "`permissions: id-token: write`"
        )
    _token(bearer, "ACTIONS_ID_TOKEN_REQUEST_TOKEN is not a token as GitHub writes one")
    host, path, query = _https_parts(url, what="ACTIONS_ID_TOKEN_REQUEST_URL", host_ok=lambda _host: True)
    asked = "&".join(part for part in (query, urllib.parse.urlencode({"audience": audience})) if part)
    answer = _ask(
        client_for, "GET", f"https://{host}{path}?{asked}", what="GitHub's OIDC answer",
        headers={"Authorization": f"Bearer {bearer}", "Accept": "application/json"},
    )
    return _token(answer.get("value"), "GitHub's OIDC answer carries no token")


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
    directory *directory_id* (what Azure calls the tenant id) for the app registration *client_id*.
    The registration needs only the key's ``sign`` permission, on that one key."""

    key_url: str
    directory_id: str
    client_id: str
    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    client_for: ClientFor = egress_client

    def __post_init__(self) -> None:
        host, path, _query = _https_parts(
            self.key_url, what="--key-url", host_ok=lambda name: name.endswith(VAULT_HOST_SUFFIXES)
        )
        self.key_url = f"https://{host}{path}"
        self.scope = next(scope for suffix, scope in SCOPES.items() if host.endswith(suffix))
        if not _KEY_PATH.match(path):
            raise ReleaseError("--key-url names a key as https://<vault>.vault.azure.net/keys/<name>[/<version>]")
        for name, value in (("--tenant-id", self.directory_id), ("--client-id", self.client_id)):
            if not _GUID.match(value):
                raise ReleaseError(f"{name} is a GUID, as Azure shows it")

    def _vault_token(self) -> str:
        assertion = github_oidc_token(AZURE_AUDIENCE, environ=self.environ, client_for=self.client_for)
        form = urllib.parse.urlencode({
            "client_id": self.client_id,
            "scope": self.scope,
            "grant_type": "client_credentials",
            "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
            "client_assertion": assertion,
        }).encode("ascii")
        answer = _ask(
            self.client_for, "POST", f"https://{AZURE_AUTHORITY}/{self.directory_id}/oauth2/v2.0/token",
            what="the directory's answer", body=form,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        )
        return _token(answer.get("access_token"), "the directory's answer carries no access token")

    def sign_digest(self, digest: bytes) -> bytes:
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

        token = self._vault_token()
        answer = _ask(
            self.client_for, "POST", f"{self.key_url}/sign?api-version={VAULT_API_VERSION}",
            what="the vault's answer", body=json.dumps({"alg": "ES256", "value": _b64url(digest)}).encode("ascii"),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        value = answer.get("value")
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
    "kms_sign",
]
