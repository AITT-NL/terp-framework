"""The release's check of the published template decides what it reads correctly (ADR 0237).

``tools/check_published_template.py`` runs against GitHub, PyPI and npm, so the release runs it
for real. These hold the decisions it makes on what it reads: which release an update starts
from, what counts as a conflict, what the answers file records, how it changes the README's
block, and that a registry which never serves the release is a refusal that names it.

They also hold what it runs, and in which order, with the commands stood in for by a recorder
that does what each would have done to the folder: the README's block as one bash script that
stops at its first failing line, the app's own gate in the app, the previous release committed
before it is updated, and the refusal when any of them did not do its part. ``_run`` itself runs
a real process.
"""

from __future__ import annotations

import os
import pathlib
import runpy
import stat
import sys
import urllib.error

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))

import check_published_template as check

_REPOSITORY = "AITT-NL/terp-template"
_SOURCE = f"gh:{_REPOSITORY}"
_LISTING = "\n".join(
    f"{index:040x}\trefs/tags/{tag}"
    for index, tag in enumerate(["v0.9.0", "v0.10.0", "v0.49.0", "v0.50.0", "v0.51.0", "v1.0.0", "experiment"])
)


class _Served:
    """What ``urlopen`` returns for a registry that serves the release."""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _record_runs(monkeypatch, effect) -> list[tuple[list[str], pathlib.Path, dict[str, str]]]:
    """Stand in for ``_run``: record each command, let *effect* do to the folder what it would
    have done, and answer with what *effect* returns."""
    ran: list[tuple[list[str], pathlib.Path, dict[str, str]]] = []

    def run(argv, cwd, env):
        ran.append((list(argv), cwd, env))
        return effect(list(argv), cwd) or ""

    monkeypatch.setattr(check, "_run", run)
    return ran


def _render(app: pathlib.Path, commit: str, source: str = _SOURCE) -> None:
    app.mkdir(parents=True, exist_ok=True)
    (app / ".copier-answers.yml").write_text(f"_commit: {commit}\n_src_path: {source}\n", encoding="utf-8")


def _a_bash(tmp_path: pathlib.Path) -> pathlib.Path:
    """A folder holding an executable named bash, found the way the check finds one."""
    folder = tmp_path / "bin"
    folder.mkdir()
    for name in ("bash", "bash.exe"):
        (folder / name).write_text("", encoding="utf-8")
        (folder / name).chmod(stat.S_IRWXU)
    return folder


def _work(tmp_path: pathlib.Path) -> pathlib.Path:
    work = tmp_path / "work"
    work.mkdir()
    return work


def test_an_update_starts_from_the_newest_release_before_this_one_by_version_not_by_text() -> None:
    assert check.previous_release(_LISTING, "v0.51.0") == "v0.50.0"
    # "v0.10.0" sorts before "v0.9.0" as text; as a version it is the newer one.
    assert check.previous_release(_LISTING, "v0.11.0") == "v0.10.0"
    assert check.previous_release(_LISTING, "v0.9.0") is None, "the first release updates from nothing"


def test_a_tag_that_is_not_a_release_is_refused() -> None:
    with pytest.raises(check.Refusal, match="not a release tag"):
        check.release("v0.51")


def test_a_conflict_marker_or_a_rejected_hunk_is_a_conflict(tmp_path) -> None:
    (tmp_path / "merged.py").write_text("a = 1\n", encoding="utf-8")
    (tmp_path / "inline.py").write_text("<<<<<<< before updating\na = 1\n=======\na = 2\n>>>>>>> after updating\n", encoding="utf-8")
    (tmp_path / "quoted.md").write_text("A line that mentions <<<<<<< in passing.\n", encoding="utf-8")

    found = check.conflicts(tmp_path, ["merged.py", "inline.py", "quoted.md", "pyproject.toml.rej", "gone.py"])

    assert found == ["inline.py", "pyproject.toml.rej"]


def test_the_answers_file_is_read_for_its_top_level_keys(tmp_path) -> None:
    (tmp_path / ".copier-answers.yml").write_text(
        "# Changes here will be overwritten by Copier\n_commit: v0.51.0\n_src_path: gh:AITT-NL/terp-template\n"
        "project_name: My Terp App\nnested:\n  _commit: not-this\n",
        encoding="utf-8",
    )
    recorded = check.answers(tmp_path)
    assert recorded["_commit"] == "v0.51.0"
    assert recorded["_src_path"] == "gh:AITT-NL/terp-template"


def test_an_app_copier_did_not_render_is_refused(tmp_path) -> None:
    with pytest.raises(check.Refusal, match="copier did not render it"):
        check.answers(tmp_path)


@pytest.mark.parametrize(
    ("readme", "refusal"),
    [
        ("# Terp template\n\n## Develop\n\n```bash\nuv sync\n```\n", "no '## Use it' section"),
        ("# Terp template\n\n## Use it\n\nRun copier.\n", "no bash block under '## Use it'"),
    ],
    ids=["no-section", "no-block"],
)
def test_a_readme_without_the_quickstart_is_refused(readme, refusal) -> None:
    with pytest.raises(check.Refusal, match=refusal):
        check.quickstart(readme)


@pytest.mark.parametrize(
    "block",
    [
        ["cd my-app", "uv sync"],
        ["uvx copier copy gh:a/b one", "uvx copier copy gh:a/b two"],
    ],
    ids=["none", "two"],
)
def test_a_block_without_exactly_one_copier_copy_is_refused(block) -> None:
    with pytest.raises(check.Refusal, match="`copier copy` lines"):
        check.with_defaults(block)


def test_defaults_go_to_the_copier_line_and_not_its_comment() -> None:
    block = ["uvx copier copy gh:a/b my-app   # copier copy asks questions", "cd my-app"]
    assert check.with_defaults(block) == [
        "uvx copier copy --defaults gh:a/b my-app   # copier copy asks questions",
        "cd my-app",
    ]


def test_a_registry_that_never_serves_the_release_is_named(monkeypatch) -> None:
    served = {"https://pypi.org/pypi/terp-core/0.51.0/json"}

    def urlopen(url, timeout):
        if url in served:
            return _Served()
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)

    monkeypatch.setattr(check.urllib.request, "urlopen", urlopen)

    with pytest.raises(check.Refusal) as refused:
        check.wait_for_registries("v0.51.0", timeout=0, pause=0)

    message = str(refused.value)
    assert "npm: @terpjs/react-core" in message and "PyPI: terp-cli" in message
    assert "PyPI: terp-core" not in message, "only what is still missing is named"


def test_registries_that_serve_the_release_let_the_check_go_on(monkeypatch) -> None:
    asked: list[str] = []

    def urlopen(url, timeout):
        asked.append(url)
        return _Served()

    monkeypatch.setattr(check.urllib.request, "urlopen", urlopen)

    check.wait_for_registries("v0.51.0", timeout=0, pause=0)

    assert len(asked) == len(check.REGISTRY_PROBES)
    assert all("0.51.0" in url for url in asked)


def test_a_registry_that_serves_late_is_asked_again_after_a_pause(monkeypatch) -> None:
    late = "https://registry.npmjs.org/@terpjs%2Fcontract/0.51.0"
    asked: list[str] = []
    paused: list[float] = []

    def urlopen(url, timeout):
        asked.append(url)
        if url == late and asked.count(late) == 1:
            raise urllib.error.URLError("not yet")
        return _Served()

    monkeypatch.setattr(check.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(check.time, "sleep", paused.append)

    check.wait_for_registries("v0.51.0", timeout=600, pause=7)

    assert asked.count(late) == 2, "only the registry that did not serve is asked again"
    assert len(asked) == len(check.REGISTRY_PROBES) + 1
    assert paused == [7]


def test_a_command_s_output_is_returned_and_its_failure_is_a_refusal_with_its_last_lines(tmp_path) -> None:
    env = dict(os.environ)
    assert check._run([sys.executable, "-c", "print('served')"], tmp_path, env) == "served\n"

    failing = "import sys\nfor i in range(50): print(f'line {i}')\nsys.exit(3)"
    with pytest.raises(check.Refusal) as refused:
        check._run([sys.executable, "-c", failing], tmp_path, env)

    message = str(refused.value)
    assert "exited 3" in message
    lines = message.splitlines()
    assert lines[-40:] == [f"line {i}" for i in range(10, 50)]
    assert "line 9" not in lines, "the last 40 lines, no more"


def test_the_quickstart_runs_as_one_script_that_stops_at_a_failing_line_then_the_app_s_gate(
    monkeypatch, tmp_path
) -> None:
    bash_folder = _a_bash(tmp_path)
    bash = check.shutil.which("bash", path=str(bash_folder))
    ran = _record_runs(monkeypatch, lambda argv, cwd: _render(cwd / "my-app", "v0.51.0") if argv[0] == bash else None)
    work = _work(tmp_path)

    check.check_render(_REPOSITORY, "v0.51.0", work, {"PATH": str(bash_folder)})

    (script, script_folder, _), (gate, gate_folder, _) = ran
    assert script[:2] == [bash, "-c"], "the bash the PATH names, not one Windows finds first"
    assert pathlib.Path(bash).parent == bash_folder
    block = check.with_defaults(check.quickstart(check.README.read_text(encoding="utf-8")))
    assert script[2] == "set -euo pipefail\n" + "\n".join(block) + "\n"
    assert script_folder == work / "quickstart"
    assert gate == ["uv", "run", "terp", "verify", "--profile", "full"]
    assert gate_folder == work / "quickstart" / "my-app", "the gate runs in the app the block made"


@pytest.mark.parametrize(
    ("made", "refusal"),
    [
        ({"my-app": ("v0.51.0", "gh:AITT-NL/terp-framework")}, "rendered from 'gh:AITT-NL/terp-framework'"),
        ({"my-app": ("v0.50.0", _SOURCE)}, "rendered from 'v0.50.0', not this release, v0.51.0"),
        ({}, "made 0 folders"),
        ({"my-app": ("v0.51.0", _SOURCE), "second-app": ("v0.51.0", _SOURCE)}, "made 2 folders"),
    ],
    ids=["another-source", "another-release", "no-app", "two-apps"],
)
def test_a_quickstart_that_renders_anything_but_this_release_from_this_repository_is_refused(
    monkeypatch, tmp_path, made, refusal
) -> None:
    bash_folder = _a_bash(tmp_path)

    def effect(argv, cwd):
        if argv[1:2] == ["-c"]:
            for name, (commit, source) in made.items():
                _render(cwd / name, commit, source)

    ran = _record_runs(monkeypatch, effect)

    with pytest.raises(check.Refusal, match=refusal):
        check.check_render(_REPOSITORY, "v0.51.0", _work(tmp_path), {"PATH": str(bash_folder)})
    assert len(ran) == 1, "only the block ran: no gate runs on a refused app"


def test_no_bash_on_the_path_is_refused_before_anything_runs(monkeypatch, tmp_path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.chdir(empty)  # Windows looks in the current folder too
    ran = _record_runs(monkeypatch, lambda argv, cwd: None)

    with pytest.raises(check.Refusal, match="no bash on PATH"):
        check.check_render(_REPOSITORY, "v0.51.0", _work(tmp_path), {"PATH": str(empty)})
    assert ran == []


def _update_effect(*, recorded: str = "v0.51.0", changed: dict[str, str] | None = None, untracked=()):
    """What copier and git do to the previous release's app, for ``check_update``."""
    changed = {"app/main.py": "print('updated')\n"} if changed is None else changed

    def effect(argv, cwd):
        if argv[:3] == ["uvx", "copier", "copy"]:
            _render(pathlib.Path(argv[-1]), argv[argv.index("--vcs-ref") + 1])
        elif argv[:3] == ["uvx", "copier", "update"]:
            _render(cwd, recorded)
            for name, text in changed.items():
                (cwd / name).parent.mkdir(parents=True, exist_ok=True)
                (cwd / name).write_text(text, encoding="utf-8")
        elif argv[:2] == ["git", "status"]:
            lines = [" M .copier-answers.yml", *(f" M {name}" for name in changed)]
            return "\n".join([*lines, *(f"?? {name}" for name in untracked)]) + "\n"
        return None

    return effect


def test_the_previous_release_is_rendered_committed_then_updated_to_this_one(monkeypatch, tmp_path) -> None:
    ran = _record_runs(monkeypatch, _update_effect())
    work = _work(tmp_path)

    check.check_update(_REPOSITORY, "v0.51.0", "v0.50.0", work, {})

    app = work / "previous-release"
    assert [argv for argv, _, _ in ran] == [
        ["uvx", "copier", "copy", "--defaults", "--vcs-ref", "v0.50.0", _SOURCE, str(app)],
        ["git", "init", "-q"],
        ["git", "add", "-A"],
        ["git", "commit", "-qm", "Render v0.50.0"],
        ["uvx", "copier", "update", "--defaults", "--vcs-ref", "v0.51.0"],
        ["git", "status", "--porcelain", "--untracked-files=all"],
    ]
    assert [cwd for _, cwd, _ in ran] == [work, app, app, app, app, app]


def test_an_update_that_does_not_reach_this_release_is_refused(monkeypatch, tmp_path) -> None:
    _record_runs(monkeypatch, _update_effect(recorded="v0.50.0"))

    with pytest.raises(check.Refusal, match="records 'v0.50.0', not v0.51.0"):
        check.check_update(_REPOSITORY, "v0.51.0", "v0.50.0", _work(tmp_path), {})


def test_an_update_that_leaves_a_conflict_is_refused_and_names_every_one(monkeypatch, tmp_path) -> None:
    conflicted = "<<<<<<< before updating\na = 1\n=======\na = 2\n>>>>>>> after updating\n"
    _record_runs(
        monkeypatch,
        _update_effect(changed={"app/main.py": conflicted, "README.md": "fine\n"}, untracked=["pyproject.toml.rej"]),
    )

    with pytest.raises(check.Refusal) as refused:
        check.check_update(_REPOSITORY, "v0.51.0", "v0.50.0", _work(tmp_path), {})

    assert str(refused.value).endswith("left conflicts in: app/main.py, pyproject.toml.rej")


def _stand_in_for_the_checks(monkeypatch, listing: str):
    """Stand in for the three checks, and answer ``git ls-remote`` with *listing*."""
    calls: list[tuple] = []
    monkeypatch.setattr(check, "wait_for_registries", lambda tag, timeout: calls.append(("wait", tag, timeout)))
    monkeypatch.setattr(
        check, "check_render", lambda repository, tag, work, env: calls.append(("render", repository, tag, work, env))
    )
    monkeypatch.setattr(
        check,
        "check_update",
        lambda repository, tag, previous, work, env: calls.append(("update", repository, tag, previous, work)),
    )
    ran = _record_runs(monkeypatch, lambda argv, cwd: listing if argv[:2] == ["git", "ls-remote"] else None)
    return calls, ran


def test_the_release_is_rendered_then_the_previous_one_updated_to_it(monkeypatch, tmp_path, capsys) -> None:
    checks, ran = _stand_in_for_the_checks(monkeypatch, _LISTING)
    work = tmp_path / "work"

    assert check.main(["--repository", _REPOSITORY, "--tag", "v0.51.0", "--work", str(work), "--wait", "5"]) == 0

    (_, _, _, _, env) = checks[1]
    assert checks == [
        ("wait", "v0.51.0", 5.0),
        ("render", _REPOSITORY, "v0.51.0", work, env),
        ("update", _REPOSITORY, "v0.51.0", "v0.50.0", work),
    ]
    assert work.is_dir()
    assert [argv for argv, _, _ in ran] == [["git", "ls-remote", "--tags", "--refs", f"https://github.com/{_REPOSITORY}.git"]]
    assert {key: env[key] for key in check.IDENTITY} == check.IDENTITY, "commits never take the runner's identity"
    assert "updates to v0.51.0 without a conflict" in capsys.readouterr().out


def test_the_first_release_has_nothing_to_update_from(monkeypatch, tmp_path, capsys) -> None:
    calls, _ = _stand_in_for_the_checks(monkeypatch, _LISTING)
    made = tmp_path / "made"
    monkeypatch.setattr(check.tempfile, "mkdtemp", lambda prefix: str(made))

    assert check.main(["--repository", _REPOSITORY, "--tag", "v0.9.0"]) == 0

    assert [call[0] for call in calls] == ["wait", "render"], "no update without an older release"
    assert calls[1][3] == made and made.is_dir(), "with no --work it works in a new temporary folder"
    assert "nothing to update from" in capsys.readouterr().out


def test_a_refusal_exits_nonzero_with_its_message_before_any_registry_is_asked(monkeypatch, capsys) -> None:
    calls, ran = _stand_in_for_the_checks(monkeypatch, _LISTING)

    assert check.main(["--repository", _REPOSITORY, "--tag", "v0.51"]) == 1

    assert calls == [] and ran == []
    assert capsys.readouterr().err.startswith("check_published_template: 'v0.51' is not a release tag")


def test_run_as_a_script_it_exits_with_main_s_verdict(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["check_published_template.py", "--repository", _REPOSITORY, "--tag", "latest"])

    with pytest.raises(SystemExit) as exited:
        runpy.run_path(str(_REPO_ROOT / "tools" / "check_published_template.py"), run_name="__main__")

    assert exited.value.code == 1
