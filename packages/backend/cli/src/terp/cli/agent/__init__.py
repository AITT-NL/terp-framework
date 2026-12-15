"""Opt-in local coding assistance. Model output never runs in this command."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from terp.cli._output import emit
from terp.cli._project_arguments import add_module_parser, add_verify_arguments

from . import guidance, validator
from .context import EDITABLE, build_request, proposal, read_source, snapshot
from .local import complete, model_id, models


def add_agent_parser(subcommands) -> None:
    agent = subcommands.add_parser("agent", help="Prepare and review local model proposals")
    actions = agent.add_subparsers(dest="agent_command", required=True)
    actions.add_parser("context", help="Print the installed coding reference offline")
    init = actions.add_parser("init", help="Save a default model identifier for this project")
    init.add_argument("--model", required=True)
    init.add_argument("--root", type=Path, default=Path("."))
    listing = actions.add_parser("models", help="List models on the local server")
    listing.add_argument("--port", type=int, default=1234)

    # Reuse the canonical parsers and dispatch so every profile and check stays intact.
    create = actions.add_parser("create", help="Scaffold using the regular Terp generators")
    create.set_defaults(command="new")
    add_module_parser(create)
    check = actions.add_parser("check", help="Run terp verify in a trusted project")
    check.set_defaults(command="verify")
    add_verify_arguments(check)

    for action, description in (
        ("implement", "Propose a patch for a feature"),
        ("repair", "Propose a fix from a sanitized failure description"),
        ("review", "Ask for an advisory review of the current module"),
    ):
        parser = actions.add_parser(action, help=description, description=description)
        parser.add_argument("module", help="Scaffolded module name")
        if action == "review":
            parser.add_argument("task", nargs="?", default="Review the module.")
        else:
            parser.add_argument("task", help="Feature or sanitized diagnostic")
            parser.add_argument("--file", choices=EDITABLE, action="append", help="Repeat to limit edits")
            parser.add_argument("--validator", metavar="FIELD", help="Propose one validator for both input schemas")
            parser.add_argument("--output", type=Path, help="Write a new .patch file instead of stdout")
        parser.add_argument("--root", type=Path, default=Path("."))
        parser.add_argument("--package", default="app")
        parser.add_argument("--model", help="Override TERP_AGENT_MODEL and the project default")
        parser.add_argument("--port", type=int, default=1234, help="Local port on 127.0.0.1")
        guidance.add_inference(parser)
        parser.add_argument("--dry-run", action="store_true", help="Show the request without sending it")


def _run(args: argparse.Namespace) -> str:
    action = args.agent_command
    if action == "context":
        return guidance.reference()
    if action == "models":
        return models(args.port)
    config = args.root.resolve(strict=True) / ".terp-agent.json"
    if action == "init":
        settings = json.dumps({"model": model_id(args.model)})
        with config.open("x", encoding="utf-8") as stream:
            stream.write(settings + "\n")
        return "Saved the model identifier in .terp-agent.json."

    selected = args.model or os.environ.get("TERP_AGENT_MODEL")
    if not selected and config.exists():
        defaults = json.loads(read_source(config))
        selected = defaults.get("model") if isinstance(defaults, dict) else None
    model = model_id(selected)
    field = getattr(args, "validator", None)
    if field is not None and args.file:
        raise ValueError("--validator already selects schemas.py. Omit --file.")
    sources = snapshot(args.root, args.package, args.module, schema_only=field is not None)
    targets = list(dict.fromkeys(getattr(args, "file", None) or EDITABLE))
    if field is not None:
        targets = ["schemas.py"]
        # Refuse unsupported targets before disclosing source or spending tokens.
        validator.render(sources["schemas.py"], field, "def validate(value): return value")
    payload = build_request(
        model, action, args.task, sources, targets,
        field=field, profile=args.inference, limit=args.max_tokens,
    )
    if args.dry_run:
        return json.dumps(payload, indent=2, ensure_ascii=False)
    answer = complete(args.port, payload)
    if action == "review":
        return "Advisory model review (unverified)\n\n" + answer
    if field is not None:
        source = validator.render(sources["schemas.py"], field, answer)
        answer = '<file name="schemas.py">\n' + source + '</file>'
    diff = proposal(f"{args.package}/modules/{args.module}", sources, targets, answer)
    if args.output is None:
        return diff.removesuffix("\n")
    if args.output.suffix != ".patch":
        raise ValueError("Choose a new .patch file.")
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(diff)
    return "Saved a proposal. Review every hunk before applying it, then run 'terp verify'."


def run_agent(args: argparse.Namespace) -> None:
    try:
        emit(_run(args))
    except FileExistsError:
        raise SystemExit("Refusing to overwrite an existing file.") from None
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        raise SystemExit("Check project files, scaffold layout, configuration and output path.") from None
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
