"""``terp release kms-sign``: the signer whose key stays in a key service (ADR 0228 decision 4).

A fake GitHub, directory and vault stand in for the network, answering each request with what the
real ones answer, so each test sees exactly what was sent and what came back. The vault signs with
a real P-256 key, as ES256 answers: ``r || s`` in base64url. What is held: the command hashes the
pre-authentication encoding and signs that digest; it turns the vault's answer into the DER
signature ``sign`` and every verifier check; it prints only what verifies against the public key
it was given, under that key's own id; it refuses an address that is not the vault's own; and the
job's OIDC request variables reach the signer and no other program a job runs.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import io
import json
import pathlib
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from collections.abc import Mapping
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed, decode_dss_signature

from terp.cli import main
from terp.cli.release import dsse, kms_sign
from terp.cli.release._common import ReleaseError, run
from terp.cli.release.kms_sign import AzureKeyVault, github_oidc_token, https_transport

TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT = "66666666-7777-8888-9999-000000000000"
KEY_URL = "https://release-vault.vault.azure.net/keys/release-key/0123456789abcdef0123456789abcdef"
OIDC = {"ACTIONS_ID_TOKEN_REQUEST_URL": "https://token.actions.example.test/oidc?api-version=2.0",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request-bearer"}  # placeholders, not secrets
MESSAGE = dsse.pae(dsse.PAYLOAD_TYPE, b'{"release": "example"}')


def _pem(key: ec.EllipticCurvePrivateKey | ed25519.Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


class _Cloud:
    """GitHub's OIDC endpoint, the directory and the vault, answering as the real ones do."""

    def __init__(self, key: ec.EllipticCurvePrivateKey, *, raw: bytes | None = None) -> None:
        self.key = key
        self.raw = raw
        self.sent: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request) -> bytes:
        self.sent.append(request)
        host = urllib.parse.urlsplit(request.full_url).hostname
        if host == "token.actions.example.test":
            return json.dumps({"value": "github-oidc-token"}).encode()
        if host == "login.microsoftonline.com":
            return json.dumps({"access_token": "vault-token", "token_type": "Bearer"}).encode()
        body = json.loads(request.data or b"{}")
        digest = base64.urlsafe_b64decode(body["value"] + "=" * (-len(body["value"]) % 4))
        r, s = decode_dss_signature(self.key.sign(digest, ec.ECDSA(Prehashed(hashes.SHA256()))))
        raw = self.raw if self.raw is not None else r.to_bytes(32, "big") + s.to_bytes(32, "big")
        return json.dumps({"kid": KEY_URL, "value": base64.urlsafe_b64encode(raw).rstrip(b"=").decode()}).encode()


def _vault(cloud: _Cloud, **given: Any) -> AzureKeyVault:
    return AzureKeyVault(given.pop("key_url", KEY_URL), TENANT, CLIENT, environ=given.pop("environ", OIDC), transport=cloud)


def test_the_vault_signs_the_digest_and_the_command_prints_what_verifies_under_the_key_s_own_id() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    signed = kms_sign.kms_sign(_vault(_Cloud(key)), _pem(key), MESSAGE)
    public = dsse.load_public_key(_pem(key))
    assert signed["keyid"] == dsse.keyid(public)
    envelope = json.dumps(dsse.envelope(b'{"release": "example"}', [signed])).encode()
    assert dsse.verify(envelope, [public])[0] == b'{"release": "example"}'


def test_each_request_goes_where_it_should_carrying_only_what_it_should() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    cloud = _Cloud(key)
    kms_sign.kms_sign(_vault(cloud), _pem(key), MESSAGE)
    oidc, directory, vault = cloud.sent
    asked = urllib.parse.parse_qs(urllib.parse.urlsplit(oidc.full_url).query)
    assert asked == {"api-version": ["2.0"], "audience": ["api://AzureADTokenExchange"]}
    assert oidc.get_header("Authorization") == "Bearer request-bearer"
    assert directory.full_url == f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token"
    form = urllib.parse.parse_qs((directory.data or b"").decode())
    assert form["client_assertion"] == ["github-oidc-token"] and form["client_id"] == [CLIENT]
    assert form["scope"] == ["https://vault.azure.net/.default"] and form["grant_type"] == ["client_credentials"]
    assert vault.full_url == f"{KEY_URL}/sign?api-version=7.4"
    assert vault.get_header("Authorization") == "Bearer vault-token"
    body = json.loads(vault.data or b"{}")
    expected = base64.urlsafe_b64encode(hashlib.sha256(MESSAGE).digest()).rstrip(b"=").decode()
    assert body == {"alg": "ES256", "value": expected}, "the digest of the PAE, never the PAE itself"


def test_a_signature_that_does_not_verify_is_never_printed() -> None:
    signing, given = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(ReleaseError, match="does not verify against the public key given"):
        kms_sign.kms_sign(_vault(_Cloud(signing)), _pem(given), MESSAGE)


def test_an_answer_that_is_no_es256_signature_is_refused() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(ReleaseError, match="not an ES256 one"):
        kms_sign.kms_sign(_vault(_Cloud(key, raw=b"\x01" * 70)), _pem(key), MESSAGE)


def test_an_ed25519_public_key_is_refused_since_a_key_service_signs_a_digest() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(ReleaseError, match="its key is ECDSA P-256"):
        kms_sign.kms_sign(_vault(_Cloud(key)), _pem(ed25519.Ed25519PrivateKey.generate()), MESSAGE)


def test_without_the_job_s_oidc_request_variables_it_says_what_the_job_lacks() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(ReleaseError, match="id-token: write"):
        kms_sign.kms_sign(_vault(_Cloud(key), environ={}), _pem(key), MESSAGE)
    with pytest.raises(ReleaseError, match="https URL"):
        github_oidc_token("x", environ={**OIDC, "ACTIONS_ID_TOKEN_REQUEST_URL": "http://token.example.test/oidc"}, transport=_Cloud(key))


@pytest.mark.parametrize("url", [
    "http://release-vault.vault.azure.net/keys/release-key",
    "https://release-vault.example.test/keys/release-key",
    "https://release-vault.vault.azure.net.example.test/keys/release-key",
    "https://user:secret@release-vault.vault.azure.net/keys/release-key",
    "https://release-vault.vault.azure.net:8443/keys/release-key",
    "https://release-vault.vault.azure.net/secrets/release-key",
    "https://release-vault.vault.azure.net/keys/release-key/../other",
])
def test_a_key_url_that_is_not_the_vault_s_own_is_refused(url: str) -> None:
    with pytest.raises(ReleaseError, match="--key-url"):
        AzureKeyVault(url, TENANT, CLIENT, environ=OIDC, transport=_Cloud(ec.generate_private_key(ec.SECP256R1())))


def test_the_directory_and_the_registration_are_named_by_their_guids() -> None:
    cloud = _Cloud(ec.generate_private_key(ec.SECP256R1()))
    with pytest.raises(ReleaseError, match="--tenant-id is a GUID"):
        AzureKeyVault(KEY_URL, "not-a-guid", CLIENT, environ=OIDC, transport=cloud)
    with pytest.raises(ReleaseError, match="--client-id is a GUID"):
        AzureKeyVault(KEY_URL, TENANT, "not-a-guid", environ=OIDC, transport=cloud)


def test_a_managed_hsm_key_is_asked_for_with_a_token_for_the_hsm_and_a_vault_key_for_the_vault() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    hsm = _Cloud(key)
    kms_sign.kms_sign(_vault(hsm, key_url="https://release-hsm.managedhsm.azure.net/keys/release-key"), _pem(key), MESSAGE)
    assert urllib.parse.parse_qs((hsm.sent[1].data or b"").decode())["scope"] == ["https://managedhsm.azure.net/.default"]
    vault = _Cloud(key)
    kms_sign.kms_sign(_vault(vault), _pem(key), MESSAGE)
    assert urllib.parse.parse_qs((vault.sent[1].data or b"").decode())["scope"] == ["https://vault.azure.net/.default"]


class _Answers(_Cloud):
    """The same cloud, with one answer replaced, by host."""

    def __init__(self, key: ec.EllipticCurvePrivateKey, host: str, body: bytes) -> None:
        super().__init__(key)
        self.host, self.body = host, body

    def __call__(self, request: urllib.request.Request) -> bytes:
        if urllib.parse.urlsplit(request.full_url).hostname == self.host:
            self.sent.append(request)
            return self.body
        return super().__call__(request)


@pytest.mark.parametrize(("host", "body", "refusal"), [
    ("token.actions.example.test", b"not json", "GitHub's OIDC answer is not JSON"),
    ("token.actions.example.test", b"[]", "GitHub's OIDC answer is not a JSON object"),
    ("token.actions.example.test", b'{"value": ""}', "carries no token"),
    ("login.microsoftonline.com", b"{}", "carries no access token"),
    ("release-vault.vault.azure.net", b"{}", "carries no signature"),
    ("release-vault.vault.azure.net", b'{"value": "not base64url!"}', "is not base64url"),
])
def test_an_answer_that_is_not_what_each_step_gives_is_refused_in_its_own_words(host: str, body: bytes, refusal: str) -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(ReleaseError, match=refusal):
        kms_sign.kms_sign(_vault(_Answers(key, host, body)), _pem(key), MESSAGE)


def test_a_request_url_that_is_no_url_is_refused() -> None:
    with pytest.raises(ReleaseError, match="is not a URL"):
        github_oidc_token("x", environ={**OIDC, "ACTIONS_ID_TOKEN_REQUEST_URL": "https://token.example.test:port/oidc"},
                          transport=_Cloud(ec.generate_private_key(ec.SECP256R1())))


@pytest.fixture
def no_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """The loopback server is reached directly, whatever proxy this machine names."""
    for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "*")
    monkeypatch.setenv("no_proxy", "*")


def _serve(handler: type[BaseHTTPRequestHandler]) -> HTTPServer:
    server = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_the_transport_answers_a_body_within_its_bound_and_refuses_one_past_it_a_refusal_and_no_host(no_proxy: None) -> None:
    class _Answering(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = {"/ok": b"hello", "/big": b"x" * (kms_sign.MOST_BYTES + 1), "/fail": b"refused here"}[self.path]
            self.send_response(500 if self.path == "/fail" else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: Any) -> None:
            return None

    server = _serve(_Answering)
    port = server.server_address[1]
    try:
        assert https_transport(urllib.request.Request(f"http://127.0.0.1:{port}/ok")) == b"hello"
        with pytest.raises(ReleaseError, match="answered more than"):
            https_transport(urllib.request.Request(f"http://127.0.0.1:{port}/big"))
        with pytest.raises(ReleaseError, match=r"refused the request \(500\)") as refused:
            https_transport(urllib.request.Request(f"http://127.0.0.1:{port}/fail"))
        assert refused.value.cause == "refused here"
    finally:
        server.shutdown()
        server.server_close()
    with pytest.raises(ReleaseError, match="could not be reached"):
        https_transport(urllib.request.Request(f"http://127.0.0.1:{port}/ok"))


def test_a_refusal_whose_body_cannot_be_read_is_still_a_refusal() -> None:
    class _Broken(io.BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            raise OSError("the connection dropped")

    refusal = urllib.error.HTTPError("https://vault.example.test/x", 500, "x", http.client.HTTPMessage(), _Broken())
    assert kms_sign._refusal_body(refusal) == ""


def test_the_transport_follows_no_redirect_so_a_token_goes_nowhere_else(no_proxy: None) -> None:
    hits: list[str] = []

    class _Redirecting(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            hits.append(self.path)
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/elsewhere")
            self.end_headers()

        def log_message(self, *_args: Any) -> None:
            return None

    server = HTTPServer(("127.0.0.1", 0), _Redirecting)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/first", headers={"Authorization": "Bearer x"})
        with pytest.raises(ReleaseError, match=r"refused the request \(302\)"):
            https_transport(request)
        assert hits == ["/first"]
    finally:
        server.shutdown()
        server.server_close()


def test_the_oidc_request_variables_reach_the_signer_and_no_other_program(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in OIDC.items():
        monkeypatch.setenv(name, value)
    probe = [sys.executable, "-c", "import os; print(os.environ.get('ACTIONS_ID_TOKEN_REQUEST_TOKEN', ''))"]
    assert run(probe).stdout.strip() == b"", "a program a job runs gets none of them by default"
    key = ec.generate_private_key(ec.SECP256R1())
    pem = tmp_path / "key.pem"
    pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    seen = tmp_path / "seen.txt"
    script = tmp_path / "signer.py"
    script.write_text(
        "import base64, json, os, sys\n"
        "from cryptography.hazmat.primitives import hashes, serialization\n"
        "from cryptography.hazmat.primitives.asymmetric import ec\n"
        "from terp.cli.release import dsse\n"
        f"open({str(seen)!r}, 'w').write(os.environ.get('ACTIONS_ID_TOKEN_REQUEST_TOKEN', ''))\n"
        f"key = serialization.load_pem_private_key(open({str(pem)!r}, 'rb').read(), None)\n"
        "sig = key.sign(sys.stdin.buffer.read(), ec.ECDSA(hashes.SHA256()))\n"
        "print(json.dumps({'keyid': dsse.keyid(key.public_key()), 'sig': base64.b64encode(sig).decode()}))\n",
        encoding="utf-8",
    )
    dsse.sign_with_command([sys.executable, str(script)], b"{}")
    assert seen.read_text(encoding="utf-8") == "request-bearer", "the signer alone is handed them"


def test_the_gate_s_verify_and_the_risk_provider_see_no_oidc_request_variables(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from terp.cli import risk_authority
    from terp.cli.dependency_risk import RiskRefused
    from terp.cli.release import gate

    for name, value in OIDC.items():
        monkeypatch.setenv(name, value)
    seen: dict[str, Mapping[str, str]] = {}

    def verify_run(argv: list[str], **options: Any) -> Any:
        seen["gate"] = options["env"]
        raise ReleaseError("stopped here")

    monkeypatch.setattr(gate, "run", verify_run)
    with pytest.raises(ReleaseError, match="stopped here"):
        gate._verify(tmp_path)

    def provider_run(argv: list[str], **options: Any) -> Any:
        seen["provider"] = options["env"]
        return subprocess.CompletedProcess(argv, 1, b"", b"")

    monkeypatch.setattr(risk_authority.subprocess, "run", provider_run)
    checkout, policy = tmp_path / "app", tmp_path / "policy.json"
    checkout.mkdir()
    policy.write_text(json.dumps({"project_id": "p", "environment": "test", "provider": [sys.executable],
                                  "public_keys": ["-----BEGIN PUBLIC KEY-----"]}), encoding="utf-8")
    with pytest.raises(RiskRefused, match="could not be queried"):
        risk_authority.authorize([], policy_file=str(policy), commit="a" * 40, checkout=checkout)
    for who, env in seen.items():
        assert not set(OIDC) & set(env), f"{who} was handed the OIDC request variables"


def test_the_command_line_reads_the_pae_and_prints_the_signature(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    public = tmp_path / "release.pub"
    public.write_bytes(_pem(key))
    built: dict[str, Any] = {}

    def vault(key_url: str, tenant_id: str, client_id: str) -> AzureKeyVault:
        built.update(key_url=key_url, tenant_id=tenant_id, client_id=client_id)
        return _vault(_Cloud(key))

    monkeypatch.setattr(kms_sign, "AzureKeyVault", vault)
    monkeypatch.setattr(sys, "stdin", type("Stdin", (), {"buffer": type("Buffer", (), {"read": staticmethod(lambda: MESSAGE)})()})())
    with pytest.raises(SystemExit) as exited:
        main(["release", "kms-sign", "azure-key-vault", "--public-key", str(public), "--key-url", KEY_URL,
              "--tenant-id", TENANT, "--client-id", CLIENT])
    assert exited.value.code in (0, None)
    printed = json.loads(capsys.readouterr().out)
    assert printed["keyid"] == dsse.keyid(dsse.load_public_key(_pem(key)))
    assert built == {"key_url": KEY_URL, "tenant_id": TENANT, "client_id": CLIENT}
    with pytest.raises(SystemExit) as refused:
        main(["release", "kms-sign", "azure-key-vault", "--public-key", str(tmp_path / "missing.pub"), "--key-url", KEY_URL,
              "--tenant-id", TENANT, "--client-id", CLIENT])
    assert refused.value.code == 1
    assert "--public-key could not be read" in capsys.readouterr().err
