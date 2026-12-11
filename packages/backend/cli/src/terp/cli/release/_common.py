"""What the three release jobs and ``terp promote`` share: the error, the tag, bytes, processes.

Every job reads and writes JSON documents another job or a deploy tool reads back, so each is
written one way, :func:`canonical`: sorted keys, no whitespace, UTF-8, no floats, no integer
past 2^53 - 1 and no nesting past 64, the form the signed manifest takes (ADR 0187 decision 6). Every external program - git, docker, uv,
gitleaks - is run through :func:`run`: a fixed argument list, no shell, a missing program an
answer rather than a traceback, and one seam a test replaces.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import urllib.parse
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

#: The per-release tag: Docker's own tag grammar, because it is the tag of every image a
#: release pushes and the value ``TERP_RELEASE_TAG`` takes when the release is promoted.
RELEASE_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")

#: An exact commit: the full object name, SHA-1 or SHA-256. A branch, a tag or an abbreviation
#: names whatever it names at the moment it is read, and a release is cut from one commit.
COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")

#: The exit status a shell gives a program it cannot find; :func:`run` answers the same.
NOT_FOUND = 127


class ReleaseError(Exception):
    """A release job or ``terp promote`` refusing, in a sentence written for its operator.

    *cause* is what a program or a library said, kept apart from the sentence so the sentence
    stays the job's own words; the command line prints both.
    """

    def __init__(self, message: str, *, cause: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.cause = cause.strip()

    def __str__(self) -> str:
        return f"{self.message}\n  {self.cause}" if self.cause else self.message


#: Makes the client for one URL: ``(url, response limit) -> client``, :func:`egress_client` outside a
#: test. Injectable, so every path is held without a network.
ClientFor = Callable[[str, int], Any]


def egress_client(url: str, limit: int) -> Any:
    """A declared egress client for exactly *url*'s host: HTTPS, or HTTP on this machine's loopback.

    The one way the release jobs and ``terp maintenance`` reach a package index or the
    vulnerability database (ADR 0117): an allowlist of that host, a timeout and a bounded
    read, and every address held to the SSRF denylist that only the loopback relaxes. Through
    an operator's proxy that is every address this machine resolves the name to (ADR 0242).
    """
    parts = urllib.parse.urlsplit(url)
    try:
        from terp.capabilities.egress import EgressClient, EgressPolicy
    except ImportError as exc:
        raise ReleaseError(
            f"reaching {parts.hostname} needs the egress capability: install terp-cap-egress "
            "(terp-cli[release] brings it, and a generated app's dev group carries it)"
        ) from exc
    local = parts.hostname in ("localhost", "127.0.0.1")
    with proxy_setting_refused():
        return EgressClient(
            EgressPolicy(
                allowed_hosts=(parts.hostname or "",),
                timeout_seconds=60.0,
                max_response_bytes=limit,
                allow_private_addresses=local,
                allowed_schemes=("http", "https") if local else ("https",),
            )
        )


@contextlib.contextmanager
def proxy_setting_refused() -> Iterator[None]:
    """Turn an ``HTTPS_PROXY`` or ``NO_PROXY`` the egress client cannot read into a refusal.

    The egress client reads both when it is built (ADR 0242). On this machine they are the
    operator's own settings, so the refusal names the variable, the entry and what to write.
    """
    from terp.capabilities.egress import EgressProxyConfigurationError

    try:
        yield
    except EgressProxyConfigurationError as exc:
        raise ReleaseError(
            f"this machine's proxy setting cannot be used: {exc.log_context['problem']}"
        ) from exc


def release_tag(value: str) -> str:
    """*value* when it is a release tag, refused otherwise."""
    if RELEASE_TAG.fullmatch(value) is None:
        raise ReleaseError(
            f"{value!r} is not a release tag (allowed: letters, digits, '_', '.' and '-', at "
            "most 128, not starting with '.' or '-': a Docker image tag)"
        )
    return value


def commit_id(value: str) -> str:
    """*value* when it names one commit exactly, refused otherwise."""
    if COMMIT.fullmatch(value) is None:
        raise ReleaseError(
            f"{value!r} is not an exact commit (allowed: the full 40- or 64-character "
            "lower-case hexadecimal object name; a branch, a tag or a prefix moves)"
        )
    return value


#: The largest integer a release document may hold: 2^53 - 1, the range every JSON reader
#: holds exactly (RFC 8259 section 6). Past it a reader that holds numbers as doubles rounds,
#: so the program that deploys a document could read another number than the one signed.
LARGEST_INTEGER = 2**53 - 1

#: How deep a release document's objects and arrays may nest, the document itself the first:
#: the depth terp-spec's shared fixtures hold a deployment declaration's readers to, counted
#: the same way, since a parser's own nesting limit differs from one to the next.
DEEPEST = 64


def _readable(value: Any, where: str = "", depth: int = 1) -> None:
    """Refuse what JSON readers do not read back alike: a float, an integer past ±(2^53 - 1),
    and objects and arrays nested deeper than :data:`DEEPEST`."""
    at = where or "the document"
    if isinstance(value, float):
        raise ReleaseError(f"{at} holds a float, which no release document may")
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) > LARGEST_INTEGER:
        raise ReleaseError(
            f"{at} holds {value}, past the largest integer a release document may hold "
            f"(allowed: from -{LARGEST_INTEGER} to {LARGEST_INTEGER}, which every JSON reader "
            "holds exactly)"
        )
    if not isinstance(value, (dict, list)):
        return
    if depth > DEEPEST:
        raise ReleaseError(
            f"{at} nests deeper than {DEEPEST} (allowed: objects and arrays nested at most "
            f"{DEEPEST} deep, the document itself the first)"
        )
    if isinstance(value, dict):
        for key, item in value.items():
            _readable(item, f"{where}.{key}" if where else str(key), depth + 1)
    else:
        for index, item in enumerate(value):
            _readable(item, f"{where}[{index}]", depth + 1)


def canonical(value: Any) -> bytes:
    """*value* as the one byte string every release document is: sorted, compact, UTF-8.

    It refuses what JSON readers do not read back alike: a float, an integer past
    ±(2^53 - 1), and nesting deeper than 64, so what is signed is what the program that
    deploys it reads.
    """
    _readable(value)
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def sha256(data: bytes) -> str:
    """The hexadecimal SHA-256 of *data*."""
    return hashlib.sha256(data).hexdigest()


def read_document(
    path: str | os.PathLike[str], kind: str, version: int | tuple[int, ...] = 1
) -> dict[str, Any]:
    """A job's JSON document at *path*: one object whose *kind* key holds *version*, or one of
    them. The number is compared exactly, so JSON's ``true`` or ``1.0`` is no version."""
    versions = (version,) if isinstance(version, int) else version
    try:
        with open(path, encoding="utf-8") as handle:
            loaded = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ReleaseError(f"{path} is not a readable JSON document", cause=str(exc)) from exc
    found = loaded.get(kind) if isinstance(loaded, dict) else None
    if not isinstance(found, int) or isinstance(found, bool) or found not in versions:
        raise ReleaseError(f"{path} is not a {kind} document of version {' or '.join(map(str, versions))}")
    return loaded


def write_document(path: str | os.PathLike[str], value: dict[str, Any]) -> None:
    """Write *value* canonically, with a final newline, so it reads back as written."""
    with open(path, "wb") as handle:
        handle.write(canonical(value) + b"\n")


#: The variables GitHub gives a job with ``id-token: write``, with which anything that holds them can
#: ask for the job's OIDC token, and so reach what trusts the job. No program a job runs is given
#: them (:func:`without_oidc`) but the signer, which is handed the whole environment, these
#: included, since it may log in to the key service with them (ADR 0228 decision 4).
OIDC_REQUEST_NAMES = ("ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN")


def without_oidc(environ: Mapping[str, str]) -> dict[str, str]:
    """*environ* but for :data:`OIDC_REQUEST_NAMES`: what a program other than the signer may see."""
    return {name: value for name, value in environ.items() if name not in OIDC_REQUEST_NAMES}


def run(
    argv: Sequence[str],
    *,
    cwd: str | os.PathLike[str] | None = None,
    env: Mapping[str, str] | None = None,
    stdin: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run *argv* exactly as given, no shell; a program not found exits :data:`NOT_FOUND`.

    *env* replaces the environment when given: a job decides what a program it runs may see. When
    it is not, the program sees this process's environment but for :data:`OIDC_REQUEST_NAMES`.
    """
    seen = without_oidc(os.environ)
    executable = shutil.which(argv[0]) or argv[0]
    try:
        return subprocess.run(  # noqa: S603 - a fixed argument list, never a shell
            [executable, *argv[1:]],
            cwd=cwd,
            env=seen if env is None else dict(env),
            input=stdin,
            capture_output=True,
            check=False,
        )
    except FileNotFoundError:
        return subprocess.CompletedProcess(
            list(argv), NOT_FOUND, b"", f"{argv[0]}: not found on PATH".encode()
        )


def output_of(completed: subprocess.CompletedProcess[bytes]) -> str:
    """A finished program's standard error, then its output, as text for a message."""
    return (completed.stderr + completed.stdout).decode("utf-8", errors="replace").strip()


def require(completed: subprocess.CompletedProcess[bytes], what: str) -> bytes:
    """The output of a program that had to succeed, or a refusal naming what failed."""
    if completed.returncode != 0:
        raise ReleaseError(f"{what} failed (exit {completed.returncode})", cause=output_of(completed)[-4000:])
    return completed.stdout


#: Where a job finds the programs it runs and their own per-user files, and nothing else of the
#: operator's environment: the operating system's names, POSIX and Windows alike.
_OS_NAMES = (
    "PATH", "HOME", "TEMP", "TMP", "TMPDIR", "LANG", "SYSTEMROOT", "WINDIR", "COMSPEC",
    "PATHEXT", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
)

#: What a docker client needs to reach its engine, beside the operating system's names.
DOCKER_NAMES = ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY")


def os_environment(
    extra: Mapping[str, str] | None = None,
    *,
    names: Sequence[str] = (),
    source: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """The operating system's own variables, *names* too, then *extra*: from *source*, this
    process's environment by default."""
    given = os.environ if source is None else source
    wanted = (*_OS_NAMES, *names)
    found = {name: given[name] for name in wanted if name in given}
    return {**found, **(extra or {})}


__all__ = [
    "COMMIT",
    "ClientFor",
    "DOCKER_NAMES",
    "NOT_FOUND",
    "OIDC_REQUEST_NAMES",
    "without_oidc",
    "RELEASE_TAG",
    "ReleaseError",
    "canonical",
    "commit_id",
    "egress_client",
    "proxy_setting_refused",
    "os_environment",
    "output_of",
    "read_document",
    "release_tag",
    "require",
    "run",
    "sha256",
    "write_document",
]
