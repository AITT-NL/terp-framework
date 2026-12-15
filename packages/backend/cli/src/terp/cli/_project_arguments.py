"""Shared arguments for regular and agent-driven scaffold and verification commands."""

from __future__ import annotations

import argparse

from terp.cli.decisions import add_level_argument
from terp.cli.profiles import add_profile_arguments
from terp.cli.verify import profile_ids


def add_module_parser(new_parser: argparse.ArgumentParser) -> None:
    new_subcommands = new_parser.add_subparsers(dest="new_command", required=True)
    module_parser = new_subcommands.add_parser(
        "module", help="Scaffold a full-stack module (backend slots + frontend slot)",
        description="A module is the first access-control boundary in a Terp app. Group work "
        "by who should be able to enter it. Choose a profile for who may read and write its rows.",
    )
    module_parser.add_argument("name", help="Module name (lowercase identifier, e.g. invoices)")
    module_parser.add_argument("--root", default=".", help="App root to scaffold into (default: .)")
    module_parser.add_argument("--package", default="app", help="Top-level Python package (default: app)")
    module_parser.add_argument(
        "--no-frontend",
        action="store_true",
        help="Skip the frontend slot even when a frontend app is present",
    )
    add_profile_arguments(module_parser)
    add_level_argument(module_parser)


def add_verify_arguments(verify_parser: argparse.ArgumentParser) -> None:
    verify_parser.add_argument(
        "--profile",
        choices=profile_ids(),
        default="quick",
        help="Which checks run: quick (static enforcement), full (+ tests, AppSec "
        "baseline, build), release (+ docs drift, conformance; default: quick)",
    )
    verify_parser.add_argument("--root", default=".", help="Project root (default: .)")
    verify_parser.add_argument(
        "--only",
        action="append",
        default=[],
        metavar="CHECK",
        help="Run only the named check(s) of the profile (repeatable) — the seam a "
        "driving tool uses for change-scoped reruns",
    )
    verify_parser.add_argument(
        "--list",
        action="store_true",
        help="Print the profile's check manifest without running anything",
    )
    verify_parser.add_argument(
        "--format",
        choices=("text", "json", "assurance"),
        default="text",
        help="Output format: text (human), json (the terp_verify envelope), or "
        "assurance (the release-assurance claim, assurance-profile.schema.json; "
        "requires --profile release; default: text)",
    )
