"""The architecture gate and signed release listing agree about a proven index relaxation."""

import runpy
import textwrap
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from terp.arch import (
    check_no_destructive_migrations,
    destructive_operations,
    destructive_operations_in_history,
)
from terp.cli.release._history import listing


def revision(name, parent, body, declarations=""):
    return (
        f"from alembic import op\nimport sqlalchemy as sa\nrevision = {name!r}\ndown_revision = {parent!r}\n"
        f"{declarations}\ndef upgrade():\n" + textwrap.indent(textwrap.dedent(body).strip(), "    ") + "\n"
    )


BASE = revision(
    "a",
    None,
    """
    op.create_table("article", sa.Column("shelf", sa.String()), sa.Column("series", sa.String()),
                    sa.Column("state", sa.String()), sa.Column("edition", sa.Integer()))
    with op.batch_alter_table("article", schema=None) as batch:
        batch.create_index("old", ["shelf", "series"], unique=True,
                           postgresql_where=sa.text("state = 'open'"), sqlite_where=sa.text("state = 'open'"))
""",
)

SPLIT = """
    scoped = sa.text("state = 'open' AND edition IS NOT NULL")
    other = sa.text("edition IS NULL AND state = 'open'")
    op.create_index("edition", TABLE, ["edition", "shelf", "series"], unique=True,
                    sqlite_where=scoped, postgresql_where=scoped)
    op.create_index("other", TABLE, ["series", "shelf"], unique=True, sqlite_where=other, postgresql_where=other)
    op.drop_index("old", table_name=TABLE)
"""

SNAPSHOT = '''
def snapshot():
    """The columns and indexes the batch copy preserves."""
    meta = sa.MetaData()
    article = sa.Table("article", meta, sa.Column("shelf", sa.Text()), sa.Column("series", sa.Text()),
                       sa.Column("state", sa.String()), sa.Column("edition", sa.Integer()))
    for col in (article.c.shelf, article.c.series):
        sa.Index(f"ix_{col.name}", col)
    sa.Index("old", article.c.shelf, article.c.series, unique=True,
             sqlite_where=sa.text("state = 'open'"), postgresql_where=sa.text("state = 'open'"))
    return article
'''
COPY = """
    with op.batch_alter_table("article", copy_from=snapshot()) as batch:
        batch.add_column(sa.Column("rank", sa.Integer()))
        batch.alter_column("shelf", nullable=True)
        batch.create_index(batch.f("ix_edition"), ["edition"], unique=False)
"""
DATA = """
    db = op.get_bind()
    rows = db.execute(sa.text("SELECT shelf FROM article WHERE edition IS NULL").columns(shelf=sa.JSON()))
    for shelf in rows:
        item = next((entry for entry in shelf if entry["active"]), None)
        if item is not None:
            db.execute(sa.text("UPDATE article SET edition = :edition WHERE shelf = :shelf"),
                       {"edition": item.get("edition"), "shelf": shelf})
"""


def replacement(parent="a", body=SPLIT):
    return revision("z", parent, body, 'TABLE = "article"')


def findings(prior=BASE, final=None):
    files = {"first": prior, "last": final or replacement()}
    return [step.kind for step in destructive_operations_in_history(files)["last"] if step.kind != "opaque"]


def test_both_consumers_prove_the_split_in_revision_order(tmp_path):
    files = {
        "01_last.py": replacement("c"),
        "04_first.py": BASE,
        "02_copy.py": revision("b", "a", COPY, SNAPSHOT),
        "03_data.py": revision("c", "b", DATA),
    }
    directory = tmp_path / "migrations" / "versions"
    directory.mkdir(parents=True)
    for name, source in files.items():
        (directory / name).write_text(source)
    assert check_no_destructive_migrations(tmp_path) == []
    errors = []
    signed = listing("articles", tuple((path, src.encode()) for path, src in files.items()), errors)
    assert not errors
    assert all(step["revision"] != "z" for step in signed["operations"])
    assert [s.kind for s in destructive_operations(files["01_last.py"])] == ["constraint", "constraint"]


@pytest.mark.parametrize(
    ("before", "after", "count"),
    [
        ('"edition", "shelf", "series"', '"edition", "shelf"', 1),
        ("sqlite_where=scoped", 'sqlite_where=sa.text("edition IS NOT NULL")', 1),
        ("postgresql_where=scoped", "postgresql_where=sa.text(\"state = 'open' OR edition IS NULL\")", 1),
        ("postgresql_where=scoped", "postgresql_where=sa.text(\"state = 'open AND public'\")", 1),
        ("postgresql_where=scoped", "postgresql_nulls_not_distinct=True, postgresql_where=scoped", 1),
        ('"series", "shelf"', 'sa.text("lower(series)"), "shelf"', 1),
        ('"series", "shelf"', "", 1),
        ("postgresql_where=scoped", "postgresql_where=unknown", 1),
        ('"edition", TABLE', '"edition", "other_table"', 1),
        ('op.drop_index("old", table_name=TABLE)', "pass", 2),
        (
            'op.drop_index("old", table_name=TABLE)',
            'op.drop_index("old", table_name=TABLE, schema="archive")',
            2,
        ),
        ("scoped = sa.text", 'op.drop_index("old", table_name=TABLE)\n    scoped = sa.text', 2),
        ('"edition", TABLE', '"edition", choose_table()', 2),
        ("scoped = sa.text", 'TABLE = "other"\n    scoped = sa.text', 2),
    ],
)
def test_only_candidates_implied_on_both_dialects_are_exempt(before, after, count):
    assert findings(final=replacement(body=SPLIT.replace(before, after))) == ["constraint"] * count


@pytest.mark.parametrize(
    "source",
    [
        BASE.replace("unique=True", "unique=False"),
        "from . import sibling\n" + BASE,
        "import application_helper\n" + BASE,
        "import collections as sqlmodel\n" + BASE,
        BASE.replace("unique=True", "if_not_exists=True, unique=True"),
        BASE.replace('["shelf", "series"]', '["shelf", "description"]'),
        BASE.replace("state = 'open'", "state = 'closed'"),
        BASE.replace("schema=None", 'schema="archive"'),
        BASE.replace("as batch:", "as batch:\n        change_schema()"),
        BASE.replace("revision =", "another = 0\nanother = 1\nrevision =", 1),
        BASE.replace("def upgrade", "@decorator\ndef upgrade"),
        BASE.replace("def upgrade", "def change"),
        BASE.replace("def upgrade", "if flag:\n    op = other\ndef upgrade"),
        BASE.replace("revision =", "left, right = pair\nrevision =", 1),
        BASE.replace("down_revision = None", 'down_revision = "missing"'),
        BASE.replace("down_revision = None", 'down_revision = ("p", "q")'),
        BASE.replace("down_revision = None", "down_revision = unknown"),
        BASE.replace("down_revision = None", 'down_revision = None\ndepends_on = "side"'),
    ],
)
def test_missing_or_unproven_predecessor_cannot_excuse_an_index(source):
    assert findings(prior=source) == ["constraint", "constraint"]


@pytest.mark.parametrize(
    "snap",
    [
        SNAPSHOT.replace('sa.Index("old"', 'sa.Index("another"'),
        SNAPSHOT.replace("return article", "return other"),
        SNAPSHOT.replace("return article", "pass"),
        SNAPSHOT.replace("    return article", "    sa.MetaData()\n    return article"),
        SNAPSHOT.replace("    return article", "    change_schema()\n    return article"),
        SNAPSHOT.replace(
            "    return article", "    if condition:\n        return article\n    return article"
        ),
        SNAPSHOT.replace("article.c.series, unique", "other.c.series, unique"),
        SNAPSHOT.replace('article = sa.Table("article"', 'article = sa.Table("other"'),
        SNAPSHOT.replace("def snapshot", "@decorator\ndef snapshot"),
    ],
)
def test_a_rebuild_must_explicitly_preserve_the_old_definition(snap):
    history = {"old": BASE, "copy": revision("b", "a", COPY, snap), "split": replacement("b")}
    assert [s.kind for s in destructive_operations_in_history(history)["split"]] == ["constraint"] * 2


@pytest.mark.parametrize(
    "work",
    [
        "op.drop_table('article')",
        "op.execute('unreadable')",
        "db = op.get_bind()\nreturn",
        "db = op.get_bind()\nother = db",
        "name = (alias := 'index')",
        "op.drop_index('old', table_name='another_table')",
        "op.drop_index(unknown_name, table_name='article')",
        "db = op.get_bind()\ndb.execute(sql)",
        "db = op.get_bind()\ndb.execute(sa.text('SELECT apply_changes()'))",
        "db = op.get_bind()\nrows = unknown()",
        "db = op.get_bind()\nif something:\n    return",
        "with op.batch_alter_table('article', copy_from=table) as batch:\n    pass",
        "with op.batch_alter_table('article', copy_from=load()) as batch:\n    pass",
    ],
)
def test_an_intervening_change_loses_the_proof(work):
    history = {"a": BASE, "m": revision("m", "a", work), "z": replacement("m")}
    assert [s.kind for s in destructive_operations_in_history(history)["z"]] == ["constraint"] * 2


def test_a_fork_gives_no_proof():
    files = {"first": BASE, "side": revision("b", "a", "pass"), "split": replacement()}
    assert len(destructive_operations_in_history(files)["split"]) == 2


def test_an_unconditional_prior_key_implies_a_filtered_key():
    assert not findings(
        prior=BASE.replace(
            ", unique=True,\n                           postgresql_where=sa.text(\"state = 'open'\"), sqlite_where=sa.text(\"state = 'open'\")",
            ", unique=True",
        )
    )


def test_a_deep_history_keeps_other_readable_steps_in_the_refusal(monkeypatch):
    from terp.cli.release import _history

    def too_deep(_sources):
        raise RecursionError

    ordinary = _history.destructive_operations

    def read(source):
        if "unreadable" in source:
            raise RecursionError
        return ordinary(source)

    monkeypatch.setattr(_history, "destructive_operations_in_history", too_deep)
    monkeypatch.setattr(_history, "destructive_operations", read)
    errors = []
    signed = listing(
        "articles",
        (
            ("base", revision("a", None, "op.drop_column('article', 'legacy')").encode()),
            ("deep", revision("b", "a", "unreadable()").encode()),
        ),
        errors,
    )
    assert len(errors) == 1 and errors[0].startswith(
        "deep, a revision of the migration history 'articles', nests too deeply"
    )
    assert [op["operation"] for op in signed["operations"]] == ["drop_column article.legacy"]


def test_populated_corpus_accepts_the_split_on_each_database(terp_db_url):
    root = Path(__file__).resolve().parents[2]
    corpus = root / "packages/backend/arch/corpus/backend/no_destructive_migrations/compliant-07"
    versions = corpus / "modules/library/migrations/versions"
    base, split = (runpy.run_path(str(path))["upgrade"] for path in sorted(versions.glob("*.py")))
    insert = sa.text("INSERT INTO article (shelf, series, state, edition) VALUES ('A', 'B', :state, :edition)")
    engine = sa.create_engine(terp_db_url)
    try:
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            base()
            conn.execute(insert, [{"state": "open", "edition": 1}, {"state": "closed", "edition": 1}])
            with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
                conn.execute(insert, {"state": "open", "edition": 2})
            split()
            assert conn.scalar(sa.text("SELECT count(*) FROM article")) == 2
            conn.execute(insert, [{"state": "open", "edition": 2}, {"state": "open", "edition": None}])
            for duplicate in (2, None):
                with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
                    conn.execute(insert, {"state": "open", "edition": duplicate})
    finally:
        engine.dispose()
