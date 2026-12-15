"""Exercise the local agent without an inference service or external network."""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages/backend/cli/src"))

from terp.cli import main
from terp.cli.agent import context, local


@pytest.fixture
def project(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TERP_AGENT_MODEL", raising=False)
    monkeypatch.delenv("TERP_AGENT_TOKEN", raising=False)
    main(["agent", "create", "module", "rooms", "--profile", "owner-private"])
    capsys.readouterr()
    return tmp_path / "app/modules/rooms"


@pytest.fixture
def endpoint():
    calls = []
    replies = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append((self.path, self.headers, self.rfile.read(int(self.headers.get("Content-Length", 0)))))
            status, body = replies.pop(0)
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/unexpected")
            self.end_headers()
            self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

        do_POST = do_GET

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield ["--port", str(server.server_port)], calls, replies
        finally:
            server.shutdown()
            thread.join()


def answer(text):
    return {"model": "local/a", "choices": [{"finish_reason": "stop", "message": {"content": text}}]}


def test_local_protocol(project, endpoint, monkeypatch, capsys):
    port, calls, replies = endpoint
    monkeypatch.setenv("TERP_AGENT_TOKEN", "test-only")
    replies.extend([
        (200, {"data": [{"id": "local/a"}]}),
        (200, answer("Check the read schema.")),
        (302, "private response"),
        (200, b"not-json"),
        (200, {"data": []}),
    ])
    main(["agent", "models", *port])
    assert capsys.readouterr().out == "local/a\n"
    main(["agent", "init", "--model", "local/a"])
    assert json.loads(Path(".terp-agent.json").read_text()) == {"model": "local/a"}
    main(["agent", "review", "rooms", *port])
    assert "Check the read schema." in capsys.readouterr().out
    assert calls[0][0] == "/v1/models"
    path, headers, body = calls[1]
    assert path == "/v1/chat/completions"
    assert headers["Authorization"] == "Bearer test-only"
    assert b"test-only" not in body
    assert json.loads(body)["model"] == "local/a"
    with pytest.raises(SystemExit, match="Local request failed") as err:
        main(["agent", "models", *port])
    assert "private" not in str(err.value)
    assert len(calls) == 3
    with pytest.raises(SystemExit, match="Local request failed"):
        main(["agent", "models", *port])
    main(["agent", "models", *port])
    assert "No models" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="overwrite"):
        main(["agent", "init", "--model", "other"])


def test_preview_is_offline_and_scoped(project, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "terp.capabilities.egress", None)
    monkeypatch.setenv("TERP_AGENT_MODEL", "local/a")
    (project / "private.py").write_text("private_source")
    Path(".env").write_text("private_environment")
    main(["agent", "implement", "rooms", "Add notes", "--dry-run", "--file", "schemas.py"])
    preview = capsys.readouterr().out
    assert "private_source" not in preview and "private_environment" not in preview
    payload = json.loads(preview)
    assert payload["model"] == "local/a"
    sources = json.loads(payload["messages"][1]["content"])["sources"]
    assert set(sources) == {*context.EDITABLE, "module.py"}
    assert "RowAccess.owner()" in sources["models.py"]
    with pytest.raises(SystemExit, match="terp-cli"):
        main(["agent", "models"])


def test_proposal_never_applied_or_executed(project, monkeypatch, capsys):
    before = (project / "schemas.py").read_bytes()
    text = '<file name="schemas.py">\nraise RuntimeError("never run")\n</file>'
    monkeypatch.setattr(local, "request", lambda port, payload: answer(text))
    command = ["agent", "repair", "rooms", "Fix validation", "--file", "schemas.py", "--model", "local/a"]
    main(command)
    patch = capsys.readouterr().out
    assert patch.startswith("--- a/app/modules/rooms/schemas.py\n+++ b/app/modules/rooms/schemas.py\n")
    assert '+raise RuntimeError("never run")' in patch
    main([*command, "--output", "fix.patch"])
    assert Path("fix.patch").read_bytes() == patch.encode()
    with pytest.raises(SystemExit, match="overwrite"):
        main([*command, "--output", "fix.patch"])
    with pytest.raises(SystemExit, match="patch file"):
        main([*command, "--output", "fix.py"])
    assert (project / "schemas.py").read_bytes() == before
    assert not Path("fix.py").exists()


def test_check_uses_verify(project, capsys):
    with pytest.raises(SystemExit) as result:
        main(["agent", "check", "--list"])
    assert result.value.code == 0
    listed = capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["verify", "--list"])
    assert listed and listed == capsys.readouterr().out


@pytest.mark.parametrize("reply", [
    {}, {"model": "another", "choices": answer("ok")["choices"]},
    {"model": "local/a", "choices": [{"finish_reason": "length", "message": {"content": "part"}}]},
    {"model": "local/a", "choices": [{"finish_reason": "stop", "message": {"tool_calls": [{}]}}]},
    answer("\x1b[2J"), answer("\u202e"), answer(None), answer(" "),
])
def test_bad_answer(monkeypatch, reply):
    monkeypatch.setattr(local, "request", lambda port, payload: reply)
    with pytest.raises(ValueError):
        local.complete(1234, {"model": "local/a"})


@pytest.mark.parametrize("reply", [
    '<file name="../models.py">\nx=2\n</file>',
    '<file name="module.py">\nx=2\n</file>',
    '<file name="router.py">\nx=2\n</file>',
    '<file name="models.py">\nx=2',
    '<file name="models.py">\nx=2\n</file>' * 2,
    '<file name="models.py">\nx=2\n</file>\ntrailing',
    '<file name="models.py">\nx=1\n</file>',
    '<file name="models.py">\nx=\n</file>',
    '<file name="models.py">\nreturn 1\n</file>',
    '<file name="models.py">\nawait save()\n</file>',
    '<file name="models.py">\ndef save(x, x): pass\n</file>',
])
def test_invalid_proposal(reply):
    with pytest.raises(ValueError):
        context.proposal("app/modules/rooms", {"models.py": "x=1\n"}, ["models.py"], reply)


def test_incomplete_or_unterminated():
    block = '<file name="models.py">\nx=2\n</file>'
    inline = block.replace(">\n", ">")
    assert "+x=2" in context.proposal("p", {"models.py": "x=1\n"}, ["models.py"], inline)
    with pytest.raises(ValueError, match=r"incomplete\. Missing schemas\.py"):
        context.proposal("p", {"models.py": "x=1\n"}, ["models.py", "schemas.py"], block)
    with pytest.raises(ValueError, match="unchanged"):
        context.proposal("p", {"models.py": "x=2\n"}, ["models.py"], block.replace("</", "\n</"))
    with pytest.raises(ValueError, match="newline"):
        context.proposal("p", {"models.py": "x=1"}, ["models.py"], block)


def test_scope_and_size(project):
    with pytest.raises(SystemExit, match="model identifier"):
        main(["agent", "review", "rooms"])
    with pytest.raises(SystemExit, match="identifiers"):
        main(["agent", "review", "../rooms", "--model", "local/a"])
    with pytest.raises(SystemExit, match="project files"):
        main(["agent", "review", "absent", "--model", "local/a"])
    source = project / "models.py"
    source.write_bytes(b"x" * 24001)
    with pytest.raises(ValueError, match="limit"):
        context.read_source(source)
    with pytest.raises(ValueError, match="limit"):
        context.build_request("local/a", "review", "x" * 24001, {}, [])
    (project / "link.py").hardlink_to(source)
    with pytest.raises(ValueError, match="unlinked"):
        context.read_source(source)


def test_transport_errors(monkeypatch):
    with pytest.raises(ValueError, match="port"):
        local.request(65536)
    monkeypatch.setenv("TERP_AGENT_TOKEN", "bad\nheader")
    with pytest.raises(ValueError, match="token"):
        local.request(1234)
    monkeypatch.setattr(local, "request", lambda port: {})
    with pytest.raises(ValueError, match="model list"):
        local.models(1234)
