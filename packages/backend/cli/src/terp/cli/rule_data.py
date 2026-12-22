"""Read-only, cross-tenant inspection of stored business-rule inputs and outputs."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.parse import quote, unquote

from sqlalchemy import select, type_coerce
from sqlalchemy.engine import make_url
from sqlalchemy.types import NullType
from sqlmodel import SQLModel

from terp.cli._output import emit
from terp.cli.schema import (
    IncompleteRuleDiscovery,
    project_package,
    project_schema,
    require_loaded_models,
)
from terp.core.config import get_settings
from terp.core.db import maintenance_engine
from terp.core.rule_data import StoredRulePlan


class ScanError(ValueError):
    """A diagnostic safe to show in an operator report."""


def add_rules_parser(commands):
    rules = commands.add_parser(
        "rules",
        help="Check stored business-rule data and measure example coverage with targeted edits",
        epilog="To declare or review a rule, run terp guide business-rules.",
    )
    from terp.cli.date_order import add_date_parser
    from terp.cli.exact_filter import add_filter_parser
    from terp.cli.order_number import add_order_parser
    from terp.cli.rule_mutation import add_mutation_parser

    children = rules.add_subparsers(dest="rules_command", required=True)
    add_mutation_parser(children)
    add_date_parser(children)
    add_filter_parser(children)
    add_order_parser(children)
    check = children.add_parser(
        "check-data",
        help="Report stored rule violations across tenants, without changing rows",
    )
    check.add_argument(
        "--app-root",
        default=".",
        help="Project root containing the application package",
    )
    check.add_argument(
        "--package",
        help="App package owning the modules (default: detect the scaffold)",
    )
    check.add_argument(
        "--database-url",
        help="Database to scan (default: migration URL, then DATABASE_URL)",
    )
    check.add_argument("--format", choices=("text", "json"), default="text")


def _database_url(raw):
    url = make_url(raw)
    if url.get_backend_name() == "postgresql":
        return url
    if url.get_backend_name() != "sqlite":
        raise ScanError("Stored rule checks support SQLite and PostgreSQL.")
    if (
        unquote(url.database or "") in ("", ":memory:", "file:", "file::memory:")
        or url.query.get("mode") == "memory"
    ):
        raise ScanError(
            "Choose an existing, persistent SQLite file or PostgreSQL database."
        )
    # SQLite would otherwise create an empty file for a mistyped path. Use the
    # native read-only URI, preserving escaped filenames and other URI options.
    database = url.database
    if str(url.query.get("uri", "")).lower() == "true" and database.startswith("file:"):
        # SQLAlchemy decodes its URL before sqlite3 sees the nested URI. Keep
        # filename characters out of the URI query that enforces read-only mode.
        database = "file:" + quote(unquote(database[5:]), safe="/:")
    else:
        database = Path(database).resolve().as_uri()
    return url.set(database=database).update_query_dict({"uri": "true", "mode": "ro"})


def _scan_table(connection, mapper, plan, schema):
    records = {
        key: {
            "id": key,
            "contentHash": revision,
            "table": mapper.local_table.fullname,
            "checked_rows": 0,
            "failed_rows": 0,
            "findings": [],
        }
        for key, revision in plan.revisions.items()
    }
    if len(mapper.primary_key) != 1 or mapper.primary_key[0].name != "id":
        raise ScanError(
            f"{mapper.local_table.fullname} needs a single row ID to report findings."
        )
    row_id = mapper.primary_key[0]
    fields = [
        type_coerce(column, NullType()).label(field)
        if field in plan.decimals
        else column.label(field)
        for field, column in plan.columns.items()
    ]
    stmt = select(row_id, *fields).order_by(row_id).execution_options(yield_per=500)
    if schema:
        stmt = stmt.execution_options(schema_translate_map={None: schema})
    count = 0
    with connection.execute(stmt) as rows:
        for row in rows.mappings():
            count += 1
            for key, issues in plan.check(row):
                record = records[key]
                record["findings"].append(
                    {"row_id": str(row[row_id]), "issues": issues}
                )
    for record in records.values():
        record["checked_rows"] = count
        record["failed_rows"] = len(record["findings"])
    return list(records.values())


def scan_database(raw_url, plans):
    url = _database_url(raw_url)
    engine = maintenance_engine(url.render_as_string(hide_password=False))
    try:
        with engine.connect() as connection:
            if engine.dialect.name == "postgresql":
                connection.execution_options(isolation_level="REPEATABLE READ")
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                # PostgreSQL raises if a policy would hide rows from this role.
                connection.exec_driver_sql("SET LOCAL row_security = off")
            else:
                connection.exec_driver_sql("PRAGMA query_only = ON")
                connection.exec_driver_sql("BEGIN")
            records = [
                record
                for mapper, plan, schema in plans
                if plan.revisions
                for record in _scan_table(connection, mapper, plan, schema)
            ]
    finally:
        engine.dispose()
    unproven = [
        {
            "id": key,
            "contentHash": revision,
            "table": mapper.local_table.fullname,
            "reason": "needs_change_history",
        }
        for mapper, plan, _ in plans
        for key, revision in plan.unproven.items()
    ]
    return {
        "rules": sorted(records, key=lambda record: record["id"]),
        "not_checked": sorted(unproven, key=lambda record: record["id"]),
    }


def _plans(root, package):
    package = package or project_package(root)
    package_dir = root / package
    if not package.isidentifier() or not package_dir.is_dir():
        raise ScanError(
            "Cannot find the project root or requested application package."
        )
    loaded = sys.modules.get(package)
    if loaded is not None and package_dir not in (
        Path(path).resolve() for path in getattr(loaded, "__path__", ())
    ):
        raise ScanError(
            "A different application package is loaded. Run the scan in a fresh process."
        )
    graph = project_schema(str(root), package, reviewing=True)
    require_loaded_models(graph)
    owners = {
        r["id"]: table["module"]
        for table in graph["tables"]
        for r in table.get("rules", ())
    }
    plans = []
    for mapper in SQLModel._sa_registry.mappers:
        plan = StoredRulePlan(mapper.class_)
        if declared := plan.revisions | plan.unproven:
            schema = None
            if get_settings().DB_SCHEMA_LAYOUT == "per-module":
                schema = owners[next(iter(declared))]
                if not schema:
                    raise ScanError(
                        f"No migration schema owns {mapper.local_table.fullname}."
                    )
            plans.append((mapper, plan, schema))
    return plans


def _text(report):
    lines = []
    for rule in report["rules"]:
        lines.append(
            f"{rule['id']}  {rule['failed_rows']} of {rule['checked_rows']} rows failed"
        )
        for finding in rule["findings"]:
            reasons = [
                item["reason"]
                + (" (" + item["column"] + ")" if "column" in item else "")
                for item in finding["issues"]
            ]
            lines.append(f"  {finding['row_id']}  {', '.join(reasons)}")
    for lock in report["not_checked"]:
        lines.append(
            f"{lock['id']}  not checked. A field lock judges changes, and stored rows do not show them."
        )
    return "\n".join(lines) or "No declared business rules."


def run_check_data(args):
    try:
        plans = _plans(Path(args.app_root).resolve(), args.package)
        url = (
            args.database_url
            or os.environ.get("TERP_MIGRATION_DATABASE_URL")
            or get_settings().DATABASE_URL
        )
        report = scan_database(url, plans)
    except (ScanError, IncompleteRuleDiscovery) as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    except Exception as exc:
        # Driver messages and conversion errors can contain credentials or row values.
        sys.stderr.write(
            f"Rule scan incomplete ({type(exc).__name__}). Check model discovery, the database URL, the migrated schema and cross-tenant read access.\n"
        )
        return 2
    emit(json.dumps(report, indent=2) if args.format == "json" else _text(report))
    return int(any(rule["failed_rows"] for rule in report["rules"]))


def run_rules(args):
    if args.rules_command == "order-number":
        from terp.cli.order_number import propose
        from terp.cli.proposal import run_proposal

        return run_proposal(propose, args)
    if args.rules_command == "exact-filter":
        from terp.cli.exact_filter import propose
        from terp.cli.proposal import run_proposal

        return run_proposal(propose, args)
    if args.rules_command == "date-order":
        from terp.cli.date_order import run_date_order

        return run_date_order(args)
    if args.rules_command == "mutate":
        from terp.cli.rule_mutation import run_mutation

        return run_mutation(args)
    return run_check_data(args)
