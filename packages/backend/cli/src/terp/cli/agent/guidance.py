"""Small, installed API reference and bounded inference options."""

from __future__ import annotations

import argparse
import re
from importlib.metadata import version
from inspect import signature
from typing import Any


def reference() -> str:
    """Only trusted framework types, never the project's modules or configuration."""
    from terp.core import BaseSchema, BaseService, BaseUpdateSchema, FilterField

    lines = [f"Terp {version('terp-core')}, Pydantic {version('pydantic')}"]
    for base in (BaseSchema, BaseUpdateSchema):
        config = base.model_config
        lines.append(
            f"{base.__name__} uses str_strip_whitespace={config.get('str_strip_whitespace', False)}"
            f" and extra={config.get('extra') or 'ignore'}."
        )
    lines.extend([
        "PATCH excludes unset fields. Keep the inherited version and distinguish omission from null.",
        "Raise ValueError in validators. Use a before validator to inspect raw input.",
        "For Annotated query parameters put the default on the function argument only.",
        f"BaseService.list{signature(BaseService.list)}",
        f"FilterField{signature(FilterField)}",
        "For an exact filter import FilterField from terp.core. On a service declare",
        'filterable = (FilterField("code", Product.code),)',
        "and call service.list(session, skip=pagination.skip, limit=pagination.limit,",
        'filters={"code": code}). None omits a filter. Use the returned scoped total.',
    ])
    return "\n".join(lines)


def add_inference(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--inference", choices=("auto", "generic", "qwen", "inkling"), default="auto")
    parser.add_argument("--max-tokens", type=int, default=6144, help="Completion budget (128 to 8192)")


def inference(model: str, profile: str, limit: int) -> dict[str, Any]:
    if not 128 <= limit <= 8192:
        raise ValueError("Choose --max-tokens between 128 and 8192.")
    if profile == "auto":
        name = model.rsplit("/", 1)[-1].lower()
        match = re.match(r"(qwen|inkling)(?:[0-9._:@-]|$)", name)
        profile = match[1] if match else "generic"
    settings: dict[str, Any] = {"max_tokens": limit}
    if profile == "qwen":
        settings["chat_template_kwargs"] = {"enable_thinking": False}
    if profile == "inkling":
        settings["reasoning_effort"] = "low"
    return settings
