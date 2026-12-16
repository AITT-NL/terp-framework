"""Preflight the same transfer a user could apply between two trusted projects."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from terp.cli._output import emit
from terp.cli.module_transfer import add_plan


def verify(args):
    """Keep the two projects' app modules, control planes and ORM registries separate."""
    source = args.root.resolve()
    target = args.portable.resolve()
    if not source.is_dir() or not target.is_dir():
        raise SystemExit(
            "Supply an existing app directory for both source and receiver"
        )
    if source == target:
        raise SystemExit("Choose a different app as the receiver")
    try:
        with TemporaryDirectory(prefix="terp-verify-") as scratch:
            bundle = Path(scratch) / "module"
            # An isolated Python imports the installed CLI before the trusted
            # loader adds the source. Never load both apps in this interpreter.
            result = subprocess.run(  # noqa: S603 - installed interpreter, literal program and argv, no shell
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    "from terp.cli import main; main()",
                    "module",
                    "export",
                    args.name,
                    str(bundle),
                    "--apply",
                ],
                cwd=source,
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode:
                raise ValueError(result.stderr.strip() or "Export failed")
            files, review = add_plan(target, bundle)
    except (OSError, ValueError, KeyError, TypeError, SyntaxError) as error:
        raise SystemExit(f"Cannot verify module: {error}") from None
    emit(
        json.dumps(
            {
                "module": args.name,
                "status": "preflight-only",
                "receiver": str(target),
                "files": sorted(files),
                "review": review,
                "remaining": [
                    "Review grants, service wiring, external dependencies and shared fixtures",
                    "Apply the transfer in a disposable app and regenerate its outputs",
                    "Check database revisions, run app tests and exercise the frontend",
                ],
            },
            indent=2,
        )
    )
