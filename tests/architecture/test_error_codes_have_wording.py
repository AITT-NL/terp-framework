"""Every error code that a packaged screen can meet has wording in the UI, or a stated reason.

The backend answers a failure with ``{code, detail, request_id}``; the UI shows its own wording
for a code it knows and the backend's English ``detail`` for one it does not. The middleware's
codes -- the rate limiter's, the body-size limit's, the idempotency layer's and the JSON guard's
-- and the unhandled-exception handler's ``internal_error`` were emitted with no wording, so a
Dutch screen said "Er is iets misgegaan." over "Too many requests; please retry later.". The
first version of this gate was written for three of them and found the rest; a review then found
that it read the one file of error classes where the core declares them in several.

**Scope: the core**, every module of ``terp.core``, which every app mounts, **and each capability
that react-core has a screen or a control for**: one whose routes its source names. So a new code
there needs wording, and so do all codes of a capability that gets its first packaged screen. The
other capabilities are not held here: an app builds the screens itself, and words their codes with
``ErrorMessagesProvider``.

The codes are read from where they are emitted -- an error class's ``code``, a middleware
envelope, the last-resort handler's body -- and every envelope call site must be one the gate
can read, so a call written another way fails here instead of passing as nothing to word.
"""

from __future__ import annotations

import pathlib
import re

_ROOT = pathlib.Path(__file__).resolve().parents[2]
_CORE = _ROOT / "packages" / "backend" / "core" / "src" / "terp" / "core"
_CAPABILITIES = _ROOT / "packages" / "backend" / "capabilities"
_REACT_CORE = _ROOT / "packages" / "frontend" / "react-core" / "src"
_MESSAGES = _REACT_CORE / "errorMessages.tsx"

_OWN_PAGE = "answers an app's own page for closing one's account: react-core has none"
_SSO = "the sign-in screen says of each failure of single sign-on that it did not work (`ssoFailed`)"

#: Codes without wording on purpose, each with its reason.
_UNWORDED = {
    "account_signs_in_elsewhere": _OWN_PAGE,
    "password_not_confirmed": _OWN_PAGE,
    "second_factor_not_confirmed": _OWN_PAGE,
    "second_factor_required": _OWN_PAGE,
    "mfa_required": "tells an app's own sign-in to ask for a code: the packaged one has no field for it",
    "native_client_only": "answers a program on a route that no screen calls",
    "oidc_provider_unavailable": _SSO,
    "sso_not_configured": _SSO,
    "weak_password": (
        "each of its reasons has wording, with the number of the policy; without reasons, as from "
        "an older server or an app's own check, its detail is shown"
    ),
}

_CLASS_CODE = re.compile(r'^\s+code(?::\s*ClassVar\[str\])?\s+=\s+"([a-z0-9_]+)"', re.M)
_MODULE = re.compile(r'ModuleSpec\(\s*name="([a-z_]+)"')
#: The first part of an address of the API, in the source of react-core.
_ROUTE = re.compile(r"/api/v1/([a-z_]+)")
_ENVELOPE = re.compile(r'_envelope\(\s*"([a-z0-9_]+)"')
_SEND = re.compile(r'_send_json_error\(\s*send,\s*\d+,\s*"([a-z0-9_]+)"')
_HANDLER = re.compile(r'"code":\s*"([a-z0-9_]+)"')
#: The one call that passes a code on rather than naming one: ``_send_json_error``'s own body.
_FORWARD = re.compile(r"_envelope\(code, detail\)")


def _calls(text: str, name: str) -> int:
    """Call sites of ``name`` in ``text``: every use of the name itself (not ``build_error_envelope``), less its definition."""
    return len(re.findall(rf"(?<!\w){name}\(", text)) - text.count(f"def {name}(")


def _emitted() -> set[str]:
    codes: set[str] = set()
    for path in sorted(_CORE.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for pattern in (_CLASS_CODE, _ENVELOPE, _SEND, _HANDLER):
            codes.update(pattern.findall(text))
        read = len(_ENVELOPE.findall(text)) + len(_FORWARD.findall(text))
        assert read == _calls(text, "_envelope"), (
            f"{path.name}: an _envelope call the gate cannot read; name its code as a literal"
        )
        assert len(_SEND.findall(text)) == _calls(text, "_send_json_error"), (
            f"{path.name}: a _send_json_error call the gate cannot read; name its status as a "
            "number and its code as a literal, in that order"
        )
    return codes


def _packaged_capabilities() -> set[str]:
    """The capabilities whose routes react-core names, by the name of the module or of the package."""
    asked: set[str] = set()
    for path in _REACT_CORE.rglob("*.ts*"):
        if ".test." not in path.name:
            asked.update(_ROUTE.findall(path.read_text(encoding="utf-8")))
    # Who signs in is an account, which identity keeps. Its refusals come out of the routes of auth.
    found = {"identity"} if "auth" in asked else set()
    for package in _CAPABILITIES.iterdir():
        source = "".join(path.read_text(encoding="utf-8") for path in package.rglob("src/**/*.py"))
        if asked & {package.name, *_MODULE.findall(source)}:
            found.add(package.name)
    return found


def _emitted_by_capabilities() -> set[str]:
    return {
        code
        for name in _packaged_capabilities()
        for path in (_CAPABILITIES / name).rglob("src/**/*.py")
        for code in _CLASS_CODE.findall(path.read_text(encoding="utf-8"))
    }


def _worded() -> set[str]:
    source = _MESSAGES.read_text(encoding="utf-8")
    body = source[source.index("function builtInErrorMessages") :]
    body = body[: body.index("\n}\n")]
    return set(re.findall(r"^\s+([a-z0-9_]+): strings\.\w+", body, re.M))


def test_every_emitted_error_code_has_wording() -> None:
    missing = sorted((_emitted() | _emitted_by_capabilities()) - _worded() - set(_UNWORDED))
    assert not missing, (
        f"error codes a packaged screen can meet with no wording in the UI: {missing}. Map each in "
        "builtInErrorMessages (errorMessages.tsx) to an errorCode* framework string -- a new one "
        "in uiText.tsx and every locale catalog where none fits -- or, where the backend's detail "
        "must reach the reader as written, list it in _UNWORDED with the reason; otherwise the "
        "English detail is shown under every locale."
    )


def test_an_unworded_code_is_still_emitted_and_still_unworded() -> None:
    # An exception that outlived its reason is a gap the next reader takes for a decision.
    emitted, worded = _emitted() | _emitted_by_capabilities(), _worded()
    assert sorted(code for code in _UNWORDED if code not in emitted or code in worded) == []


def test_each_reason_of_a_weak_password_has_wording() -> None:
    # One reason without words, and the reader gets the server's English for all of them.
    sources = [
        text
        for root in (_CORE, _CAPABILITIES)
        for path in root.rglob("*.py")
        if "WeakPasswordError(" in (text := path.read_text(encoding="utf-8"))
    ]
    reasons = {code for text in sources for code in re.findall(r'\bcode="(\w+)"', text)}
    messages = _MESSAGES.read_text(encoding="utf-8")
    words = messages[messages.index("function wordedReasons") :]
    words = words[: words.index("\n}\n")]
    worded = set(re.findall(r'\["(\w+)", strings\.\w+\]', words))
    assert "password_too_short" in reasons
    assert sorted(reasons - worded) == [], "give each words in wordedReasons (errorMessages.tsx)"


def test_the_core_is_read_whole() -> None:
    # A code from each place the core declares one: the taxonomy's base and a subclass, a class
    # in another module, a middleware envelope, a middleware send and the last-resort handler.
    # A pattern that stopped matching any of them would read as "nothing to word" rather than fail.
    assert {
        "bad_request",
        "stale_data",
        "lease_held",
        "rate_limited",
        "request_too_large",
        "internal_error",
        "idempotency_not_supported",
        "idempotency_replay_not_authorized",
    } <= _emitted()


def test_the_packaged_screens_are_found() -> None:
    # The sign-in, the administration and the files control. An address written another way, or a
    # module named another way, would read as "nothing to word" rather than fail.
    assert {"auth", "identity", "users", "groups", "access", "audit", "tenancy", "files", "oidc"} <= (
        _packaged_capabilities()
    )
    assert "webhooks" not in _packaged_capabilities()
