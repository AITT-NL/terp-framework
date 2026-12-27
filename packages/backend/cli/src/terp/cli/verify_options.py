"""The verification table shared by project runs and signed manifest inspection."""

from __future__ import annotations

import pathlib
import tomllib

from terp.cli.authz_surface import pinned_problem

#: Where an app declares its own checks. A list of tables, so the shape reads the
#: same as ``[[tool.importlinter.contracts]]`` an app already writes next to it.
APP_CHECK_TABLE = "[[tool.terp.verify.checks]]"


def declaration_error(message: str) -> SystemExit:
    return SystemExit(f"{APP_CHECK_TABLE} in pyproject.toml: {message}")


def project_manifest(root: pathlib.Path) -> dict:
    manifest = root / "pyproject.toml"
    if not manifest.is_file():
        return {}
    try:
        declared = tomllib.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise declaration_error(
            f"pyproject.toml is unreadable ({exc}), so whether this app declares "
            "checks of its own cannot be established"
        ) from exc
    return declared


def verify_options(declared: dict) -> dict:
    table = ((declared.get("tool") or {}).get("terp") or {}).get("verify", {})
    if not isinstance(table, dict):
        raise declaration_error("[tool.terp.verify] is not a table")
    unknown = sorted(set(table) - {"checks", "pinned", "paired_checks"})
    if unknown:
        raise declaration_error(
            f"[tool.terp.verify] has unknown key(s) {', '.join(unknown)}; its keys are "
            "`checks`, `pinned` and `paired_checks`"
        )
    pairs = table.get("paired_checks", [])
    if not isinstance(pairs, list) or any(pair not in ("tests", "mutations") for pair in pairs):
        raise declaration_error("`paired_checks` must be a list containing only 'tests' or 'mutations'")
    if problem := pinned_problem(table.get("pinned")):
        raise declaration_error(problem)
    return table
