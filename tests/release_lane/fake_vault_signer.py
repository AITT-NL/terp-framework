"""The release lane's key-service signer: `terp release kms-sign` with a fake Azure (ADR 0228).

``sign`` runs this in the signer image as its ``--signer``, where a release workflow runs
``terp release kms-sign azure-key-vault``. What that command does with a key runs here as it is:
the Azure Key Vault adapter, the token exchange, the ``r || s`` to DER conversion, and the check
against the public key before anything is printed. Its command line, which reads the arguments
and the public key, is held by ``test_release_kms_sign.py`` instead. Only the network is
replaced: a fake GitHub OIDC endpoint, a fake directory and a fake vault, signing with the P-256
key beside this file. Each refuses a request without the token, the assertion, the registration
or the key the lane's setup gives. The request token is one only the lane hands ``sign``, so
the lane also holds that ``sign`` passes the OIDC request variables on to its signer.
"""

from __future__ import annotations

import base64
import json
import pathlib
import sys
import urllib.parse
from dataclasses import dataclass
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed, decode_dss_signature

from terp.cli.release import kms_sign

HERE = pathlib.Path(__file__).resolve().parent
KEY_URL = "https://lane-vault.vault.azure.net/keys/release/" + "0" * 32
DIRECTORY = "11111111-2222-3333-4444-555555555555"
CLIENT = "66666666-7777-8888-9999-000000000000"
OIDC_HOST = "token.actions.lane.test"
#: The request token the lane hands sign, and sign its signer, as GitHub hands a job one.
REQUEST_TOKEN = "lane-request-token"


@dataclass
class _Answer:
    status_code: int
    content: bytes


def _refuse(why: str) -> _Answer:
    return _Answer(401, why.encode())


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


class _Azure:
    """GitHub's OIDC endpoint, the directory and the vault, each refusing what the real one would."""

    def __init__(self, key: ec.EllipticCurvePrivateKey) -> None:
        self.key = key

    def __call__(self, url: str, most: int) -> Any:
        azure = self

        class _Client:
            def request(self, method: str, asked: str, *, body: bytes | None = None,
                        headers: dict[str, str] | None = None) -> _Answer:
                return azure.answer(method, asked, body or b"", headers or {})

        return _Client()

    def answer(self, method: str, asked: str, body: bytes, headers: dict[str, str]) -> _Answer:
        host = urllib.parse.urlsplit(asked).hostname
        if host == OIDC_HOST:
            if headers.get("Authorization") != f"Bearer {REQUEST_TOKEN}":
                return _refuse("not the request token the lane handed sign")
            return _Answer(200, json.dumps({"value": "lane-oidc-token"}).encode())
        if host == "login.microsoftonline.com":
            form = urllib.parse.parse_qs(body.decode())
            if method != "POST" or form.get("client_assertion") != ["lane-oidc-token"] or form.get("client_id") != [CLIENT]:
                return _refuse("not the job's token for this registration")
            return _Answer(200, json.dumps({"access_token": "lane-vault-token", "token_type": "Bearer"}).encode())
        if asked != f"{KEY_URL}/sign?api-version={kms_sign.VAULT_API_VERSION}" or headers.get("Authorization") != "Bearer lane-vault-token":
            return _refuse("not this key, or not the directory's token")
        value = json.loads(body)["value"]
        digest = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        r, s = decode_dss_signature(self.key.sign(digest, ec.ECDSA(Prehashed(hashes.SHA256()))))
        return _Answer(200, json.dumps({"kid": KEY_URL, "value": _b64url(r.to_bytes(32, "big") + s.to_bytes(32, "big"))}).encode())


def main() -> int:
    key = serialization.load_pem_private_key((HERE / "vault-key.pem").read_bytes(), None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise SystemExit("the lane's vault key is not ECDSA P-256")
    vault = kms_sign.AzureKeyVault(KEY_URL, DIRECTORY, CLIENT, client_for=_Azure(key))
    signed = kms_sign.kms_sign(vault, (HERE / "vault-key.pub").read_bytes(), sys.stdin.buffer.read())
    sys.stdout.write(json.dumps(signed) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
