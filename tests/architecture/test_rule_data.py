"""Stored rules can be checked across tenant and historical rows without writing them."""

import json
import os
import shutil
import subprocess
import sys
from argparse import Namespace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.engine import make_url

from terp.cli import main
from terp.cli import rule_data
from terp.core.rule_data import StoredRulePlan

from .declared_data_fixture import StoredQuote


def project(root):
    package = root / "sales/modules/quotes"
    package.mkdir(parents=True)
    for folder in (package, package.parent, package.parent.parent):
        (folder / "__init__.py").touch()
    shutil.copyfile(
        Path(__file__).with_name("declared_data_fixture.py"), package / "models.py"
    )


def run_cli(root, url):
    return subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "from terp.cli import main; main()",
            "rules",
            "check-data",
            "--format",
            "json",
        ],
        env=dict(os.environ, TERP_MIGRATION_DATABASE_URL=url),
        cwd=root,
        text=True,
        capture_output=True,
    )


def plan():
    return inspect(StoredQuote), StoredRulePlan(StoredQuote), None


def quote(uid, **changes):
    values = dict(
        id=uid,
        deleted_at=None,
        tenant="tenant-one",
        status="draft",
        fee=Decimal("10.00"),
        net=Decimal("40.10"),
        copied=Decimal("40.10"),
        discount=Decimal("25.00"),
    )
    return {**values, "gross amount": Decimal("50.105"), **changes}


def test_preflight_lists_only_ids_and_reason_codes_and_preserves_every_row(
    tmp_path, terp_db_url, monkeypatch
):
    project(tmp_path)
    engine = create_engine(terp_db_url)
    table = StoredQuote.__table__
    table.create(engine)
    good, old, wide = (UUID(int=i) for i in (1, 2, 3))
    with engine.begin() as conn:
        conn.execute(
            table.insert(),
            [
                quote(good),
                quote(
                    old,
                    tenant="tenant-two",
                    deleted_at=datetime(2024, 1, 1, tzinfo=UTC),
                    status="private-old-value",
                    discount=Decimal("25.01"),
                    net=Decimal("-1"),
                    copied=Decimal("-1"),
                ),
                quote(wide, **{"gross amount": Decimal("10000")}, status="ordered"),
            ],
        )
    with engine.connect() as conn:
        before = conn.execute(select(table).order_by(table.c.id)).all()
    result = run_cli(tmp_path, terp_db_url)
    assert result.returncode == 1, result.stderr
    assert (
        "private-old-value" not in result.stdout + result.stderr
        and "tenant-two" not in result.stdout
    )
    report = json.loads(result.stdout)
    original = rule_data._scan_table

    def observe(connection, *args):
        if connection.dialect.name == "postgresql":
            assert (
                connection.exec_driver_sql("SHOW transaction_read_only").scalar_one()
                == "on"
            )
            assert (
                connection.exec_driver_sql("SHOW transaction_isolation").scalar_one()
                == "repeatable read"
            )
        else:
            assert connection.exec_driver_sql("PRAGMA query_only").scalar_one() == 1
        return original(connection, *args)

    monkeypatch.setattr(rule_data, "_scan_table", observe)
    assert report == rule_data.scan_database(terp_db_url, [plan()])
    rules = {r["id"]: r for r in report["rules"]}
    assert all(
        r["checked_rows"] == 3 and r["failed_rows"] == len(r["findings"])
        for r in rules.values()
    )

    def affected(key):
        return [
            (r["row_id"], [i["reason"] for i in r["issues"]])
            for r in rules[key]["findings"]
        ]

    assert (
        affected("scan.discount")
        == affected("scan.nonnegative")
        == [(str(old), ["invariant_failed"])]
    )
    assert affected("scan.flow") == [(str(old), ["unknown_state"])]
    assert affected("scan.net") == [
        (str(old), ["derived_mismatch"]),
        (str(wide), ["formula_out_of_range"]),
    ]
    assert affected("scan.copy") == [
        (str(old), ["derived_mismatch"]),
        (str(wide), ["dependency_unavailable"]),
    ]
    with engine.begin() as conn:
        assert before == conn.execute(select(table).order_by(table.c.id)).all()
        conn.execute(table.delete().where(table.c.id != good))
    assert run_cli(tmp_path, terp_db_url).returncode == 0
    engine.dispose()


def test_numeric_storage_is_checked_before_model_conversion(tmp_path):
    path = tmp_path / "space # and %.sqlite"
    url = "sqlite:///" + str(path)
    engine = create_engine(url)
    table = StoredQuote.__table__
    table.create(engine)
    key = uuid4()
    with engine.begin() as conn:
        conn.execute(table.insert().values(quote(key)))
        conn.exec_driver_sql(
            "UPDATE scan_quote SET fee=12.345, discount=1000, net=1.234"
        )
        assert conn.scalar(select(table.c.fee)) == Decimal("12.35")
    report = rule_data.scan_database(url, [plan()])
    findings = {
        r["id"]: r["findings"][0]["issues"] for r in report["rules"] if r["failed_rows"]
    }
    assert findings["scan.net"] == [
        {"reason": "invalid_decimal", "column": "fee"},
        {"reason": "invalid_decimal", "column": "net"},
    ]
    assert findings["scan.discount"] == [
        {"reason": "invalid_decimal", "column": "discount"}
    ]
    assert findings["scan.copy"] == [
        {"reason": "invalid_decimal", "column": "net"},
        {"reason": "dependency_unavailable"},
    ]
    assert "invalid_decimal (fee)" in rule_data._text(report)
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE scan_quote SET fee=10, net=1.234, discount=25")
    again = rule_data.scan_database(
        "sqlite:///" + path.as_uri() + "?uri=true", [plan()]
    )
    records = {r["id"]: r for r in again["rules"]}
    assert records["scan.net"]["failed_rows"] == 1
    assert records["scan.copy"]["findings"][0]["issues"] == [
        {"reason": "invalid_decimal", "column": "net"}
    ]
    engine.dispose()


def test_missing_database_and_unreadable_data_are_incomplete(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(rule_data, "_plans", lambda *args: [plan()])
    for url in (
        "sqlite://",
        "mysql://",
        "sqlite:///" + str(tmp_path / "missing.db"),
        "invalid-private-url",
    ):
        with pytest.raises(SystemExit) as exc:
            main(["rules", "check-data", "--database-url", url])
        assert exc.value.code == 2
        out = capsys.readouterr()
        assert not out.out and "private-url" not in out.err
    assert not (tmp_path / "missing.db").exists()
    path = tmp_path / "empty.db"
    path.touch()
    url = "sqlite:///" + str(path)
    with pytest.raises(SystemExit) as exc:
        main(["rules", "check-data", "--database-url", url])
    assert exc.value.code == 2
    monkeypatch.setattr(rule_data, "_plans", lambda *args: [])
    main(["rules", "check-data", "--database-url", url])
    assert "No declared business rules" in capsys.readouterr().out


def test_source_discovery_refuses_an_incomplete_scan(tmp_path, monkeypatch):
    with pytest.raises(rule_data.ScanError, match="project root"):
        rule_data._plans(tmp_path, "absent")
    with pytest.raises(rule_data.ScanError, match="project root"):
        rule_data._plans(tmp_path, None)
    (tmp_path / "sales/modules").mkdir(parents=True)
    with monkeypatch.context() as patch:
        patch.setitem(sys.modules, "sales", Namespace(__path__=[str(tmp_path / "other")]))
        with pytest.raises(rule_data.ScanError, match="fresh process"):
            rule_data._plans(tmp_path, None)
    db = tmp_path / "empty.db"
    db.touch()
    result = run_cli(tmp_path, "sqlite:///" + str(db))
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"rules": [], "not_checked": []}
    (tmp_path / "stray.py").write_text("class Forgotten(BaseTable, table=True): pass")
    with pytest.raises(ValueError, match="Forgotten"):
        rule_data._plans(tmp_path, None)

    model, bound, _ = plan()
    monkeypatch.setattr(
        rule_data,
        "project_schema",
        lambda *a, **k: {
            "unimported_models": [],
            "tables": [
                {
                    "module": "quotes",
                    "rules": [{"id": key} for key in bound.revisions],
                }
            ],
        },
    )
    monkeypatch.setattr(
        rule_data, "SQLModel", Namespace(_sa_registry=Namespace(mappers=[model]))
    )
    monkeypatch.setattr(
        rule_data, "get_settings", lambda: Namespace(DB_SCHEMA_LAYOUT="per-module")
    )
    assert rule_data._plans(tmp_path, None)[0][2] == "quotes"
    monkeypatch.setattr(
        rule_data,
        "project_schema",
        lambda *a, **k: {
            "unimported_models": [],
            "tables": [
                {"module": None, "rules": [{"id": key} for key in bound.revisions]}
            ],
        },
    )
    with pytest.raises(rule_data.ScanError, match="migration schema"):
        rule_data._plans(tmp_path, None)
    with pytest.raises(rule_data.ScanError, match="single row ID"):
        rule_data._scan_table(
            None, Namespace(primary_key=[], local_table=model.local_table), bound, None
        )


def test_postgres_reads_the_migration_schema_and_refuses_a_filtered_result(terp_pg_url):
    engine = create_engine(terp_pg_url)
    table = StoredQuote.__table__
    role = "rule_reader_" + uuid4().hex
    schema = "quotes"
    mapper, bound, _ = plan()
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE SCHEMA quotes")
            conn.execution_options(schema_translate_map={None: schema})
            table.create(conn)
            conn.execute(
                table.insert(), [quote(uuid4()), quote(uuid4(), tenant="tenant-two")]
            )
            conn.exec_driver_sql(
                "ALTER TABLE quotes.scan_quote ENABLE ROW LEVEL SECURITY"
            )
            conn.exec_driver_sql(
                "CREATE POLICY tenant_one ON quotes.scan_quote USING (tenant = 'tenant-one')"
            )
            conn.exec_driver_sql(f"CREATE ROLE {role}")
            conn.exec_driver_sql(f"GRANT USAGE ON SCHEMA quotes TO {role}")
            conn.exec_driver_sql(f"GRANT SELECT ON quotes.scan_quote TO {role}")
        report = rule_data.scan_database(terp_pg_url, [(mapper, bound, schema)])
        assert all(r["checked_rows"] == 2 for r in report["rules"])
        restricted = make_url(terp_pg_url).update_query_dict(
            {"options": "-c role=" + role}
        )
        from sqlalchemy.exc import DBAPIError

        with pytest.raises(DBAPIError, match="row-level security"):
            rule_data.scan_database(
                restricted.render_as_string(hide_password=False),
                [(mapper, bound, schema)],
            )
    finally:
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP SCHEMA IF EXISTS quotes CASCADE")
            conn.exec_driver_sql(f"DROP ROLE IF EXISTS {role}")
        engine.dispose()


def test_postgres_reports_only_the_decimal_precision_storage_retains(terp_pg_url):
    engine = create_engine(terp_pg_url)
    table = StoredQuote.__table__
    table.create(engine)
    uid = uuid4()
    with engine.begin() as conn:
        conn.execute(table.insert().values(quote(uid)))
        conn.exec_driver_sql("UPDATE scan_quote SET fee=12.345")
        assert conn.scalar(select(table.c.fee)) == Decimal("12.35")
    first = rule_data.scan_database(terp_pg_url, [plan()])
    net = next(r for r in first["rules"] if r["id"] == "scan.net")
    assert net["findings"][0]["issues"] == [{"reason": "derived_mismatch"}]
    with engine.begin() as conn:
        # Legacy physical schema predates the tighter declaration in the model.
        conn.exec_driver_sql("ALTER TABLE scan_quote ALTER COLUMN fee TYPE NUMERIC")
        conn.exec_driver_sql("UPDATE scan_quote SET fee=12.345")
    second = rule_data.scan_database(terp_pg_url, [plan()])
    net = next(r for r in second["rules"] if r["id"] == "scan.net")
    assert net["findings"] == [
        {"row_id": str(uid), "issues": [{"reason": "invalid_decimal", "column": "fee"}]}
    ]
    engine.dispose()
