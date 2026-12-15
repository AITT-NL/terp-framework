"""A single bounded request to an explicitly local model server."""

from __future__ import annotations

import json
import os
import re
import unicodedata
from typing import Any


def checked_text(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or any(
        c not in "\n\t" and unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"}
        for c in value
    ):
        raise ValueError("Expected non-empty text without terminal or formatting controls.")
    return value


def model_id(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:@+-]{0,199}", value):
        raise ValueError("Supply a valid model identifier from 'terp agent models'.")
    return value


def request(port: int, payload: dict[str, Any] | None = None) -> Any:
    try:
        from terp.capabilities.egress import (
            EgressClient,
            EgressFailedError,
            EgressPolicy,
            EgressRefusedError,
        )
    except ImportError:
        raise ValueError("Install 'terp-cli[agent]' to connect to a local model.") from None

    if not 1 <= port <= 65535:
        raise ValueError("Choose a local port between 1 and 65535.")
    client = EgressClient(EgressPolicy(
        allowed_hosts=("127.0.0.1",),
        allowed_schemes=("http",),
        allow_private_addresses=True,
        timeout_seconds=600.0,
        max_response_bytes=524288,
    ))
    base = f"http://127.0.0.1:{port}/v1"
    headers = {"Content-Type": "application/json"}
    if token := os.environ.get("TERP_AGENT_TOKEN"):
        if not token.isascii() or not token.isprintable() or token.strip() != token:
            raise ValueError("Invalid local token.")
        headers["Authorization"] = f"Bearer {token}"
    try:
        if payload is None:
            response = client.get(f"{base}/models", headers=headers)
        else:
            response = client.post(
                f"{base}/chat/completions", body=json.dumps(payload).encode(), headers=headers
            )
        if response.ok:
            return json.loads(response.content)
    except (EgressFailedError, EgressRefusedError, ValueError, RecursionError):
        pass
    raise ValueError("Local request failed. Check the server, port, token and model context limit.")


def models(port: int) -> str:
    data = request(port)
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        raise ValueError("Invalid local model list.")
    return "\n".join(model_id(item.get("id") if isinstance(item, dict) else None)
                     for item in data["data"]) or "No models available."


def complete(port: int, payload: dict[str, Any]) -> str:
    data = request(port, payload)
    match data:
        case {"model": model, "choices": [{"finish_reason": "stop", "message": message}]} if (
            model == payload["model"] and isinstance(message, dict)
            and not message.get("tool_calls") and not message.get("function_call")
        ):
            return checked_text(message.get("content"))
        case _:
            raise ValueError("Expected one complete text answer from the requested model.")
