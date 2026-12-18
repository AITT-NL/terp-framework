"""Review and apply a small, deterministic edit without loading application code."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from terp.cli import scaffold
from terp.cli._output import emit


def stock_schemas(model):
    """Match complete stock files. Preserve the PATCH contract an existing app shipped."""
    return scaffold._schemas_py(model), _original_schema(model)


def shapes(name):
    """The scaffold writes a module plain, or registered when its app has a control plane.

    A registered table also carries the directory name. Where that table would pass
    PostgreSQL's 63-byte limit, the scaffold refuses the name, so only plain is stock.
    """
    return [
        registered
        for registered in (False, True)
        if len(scaffold._table_name(name, registered)) <= 63
    ]


# Frozen pre-fix template. Deriving it by substituting text in the current
# template could silently accept a hybrid after a later generator change.
def _original_schema(model: str) -> str:
    return f'''\
"""``{model}`` DTOs — compose the kernel schema bases and cap every input string.

Match editable defaults on Create. For example, given quantity: int = Field(default=1)
on the table, use quantity: int = 1 on Create, quantity: int | None = None on Update
and quantity: int on Read. Keep declared business bounds on the table so a refusal
carries the rule ID even on a partial update.
"""

from __future__ import annotations

import datetime
import uuid

from sqlmodel import Field

from terp.core import BaseSchema, BaseUpdateSchema


class {model}Create(BaseSchema):
    name: str = Field(max_length=200)


class {model}Update(BaseUpdateSchema):
    name: str | None = Field(default=None, max_length=200)
    # `version: int` is inherited and required (optimistic concurrency).


class {model}Read(BaseSchema):
    id: uuid.UUID
    name: str
    version: int
    created_at: datetime.datetime
    updated_at: datetime.datetime
'''


def _need(condition, reason="unsupported"):
    if not condition:
        raise ValueError(reason)


def _git(*args, data=None):
    return subprocess.run(  # noqa: S603 - fixed Git subcommands with separate arguments
        [shutil.which("git") or "git", "-c", "core.fsmonitor=false", *args],
        input=data,
        capture_output=True,
        check=True,
        timeout=15,
    ).stdout


def _tree(paths):
    """Bind the preview to HEAD and tracked and unignored working bytes, even outside the module."""
    _need(not _git("rev-parse", "--show-prefix").strip(), "root")
    h = hashlib.sha256(_git("rev-parse", "--verify", "HEAD"))
    files = set(
        _git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split(
            b"\0"
        )
    )
    _need(all(os.fsencode(path) in files for path in paths), "path")
    for name in sorted(files - {b""}):
        path = Path(os.fsdecode(name))
        _need(path.parent.resolve() == Path.cwd() / path.parent, "link")
        h.update(name + b"\0")
        try:
            info = path.lstat()
        except FileNotFoundError:
            h.update(b"deleted\0")
            continue
        _need(stat.S_ISREG(info.st_mode), "link")
        h.update(f"{info.st_mode}\0".encode())
        with path.open("rb") as stream:
            h.update(hashlib.file_digest(stream, "sha256").digest())
    return h.hexdigest()


def _read(path):
    _need(path.resolve() == Path.cwd() / path and path.is_file(), "path")
    info = path.stat()
    _need(info.st_nlink == 1 and info.st_size <= 65536, "path")
    source = path.read_bytes().decode("utf-8")
    _need(source.endswith("\n") and "\r" not in source, "format")
    return source


def review(fields, paths, edit, checks, apply, *, create=None):
    """Fingerprint every input, but show only files the operation actually changes.

    *create* names one new file. *edit* returns its content after the others.
    """
    tree = _tree(paths)
    before = [_read(path) for path in paths]
    after = edit(before)
    if create:
        _need(create.parent.resolve() == Path.cwd() / create.parent, "path")
        _need(not os.path.lexists(create), "path")
        _need(not _git("ls-files", "--cached", "--", str(create)), "path")
        try:
            _git("check-ignore", "-q", "--", str(create))
        except subprocess.CalledProcessError as exc:
            _need(exc.returncode == 1, "path")
        else:
            raise ValueError("path")
        paths = [*paths, create]
    changed = []
    diff = ""
    for path, old, new in zip(
        paths, [*before, ""] if create else before, after, strict=True
    ):
        if new == old:
            continue
        if path.suffix == ".py":
            compile(new, str(path), "exec", dont_inherit=True)
        changed.append(str(path))
        diff += "".join(
            difflib.unified_diff(
                old.splitlines(True),
                new.splitlines(True),
                f"a/{path}" if old else "/dev/null",
                f"b/{path}",
            )
        )
    report = dict(inputs=fields, tree=tree, paths=changed, diff=diff, checks=checks)
    revision = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
    status = "preview" if diff else "unchanged"
    if apply is not None:
        _need(apply == revision and diff, "stale")
        existing = paths[:-1] if create else paths
        _need(
            tree == _tree(existing) and before == [_read(p) for p in existing], "stale"
        )
        _need(not create or not os.path.lexists(create), "stale")
        _git("apply", "--no-index", "--whitespace=nowarn", "-", data=diff.encode())
        status = "applied"
    return dict(report, revision=revision, status=status)


def run_proposal(propose, args):
    try:
        emit(json.dumps(propose(args)))
    except (ValueError, SyntaxError, OSError, subprocess.SubprocessError) as exc:
        code = (
            str(exc)
            if type(exc) is ValueError and re.fullmatch("[a-z]+", str(exc))
            else "unsupported"
        )
        sys.stderr.write(json.dumps({"error": code}) + "\n")
        return 2
    return 0
