"""An image read from a registry as data: every answer held to its digest (ADR 0187 d6).

A registry is a :data:`Getter`; here an in-memory one serves manifests and blobs, answers a
token challenge, redirects a blob the way a blob store does, and lies when a test asks it to.
The layers are real tar archives, with whiteouts, an opaque directory and a hard link.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import re
import tarfile

import pytest

from terp.cli.release import _archives, _image, _registry
from terp.cli.release._common import ReleaseError
from terp.cli.release._registry import Registry, Response

OCI_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
OCI_INDEX = "application/vnd.oci.image.index.v1+json"
GZIP_LAYER = "application/vnd.oci.image.layer.v1.tar+gzip"


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def layer(*entries: tuple) -> bytes:  # type: ignore[type-arg]
    """A gzipped tar: (path, bytes) files, (path, None) directories, (path, "->target") links."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as archive:
        for path, data, *kind in entries:
            info = tarfile.TarInfo(path)
            if data is None:
                info.type = tarfile.DIRTYPE
                archive.addfile(info)
            elif isinstance(data, str):
                info.type = tarfile.LNKTYPE if kind == ["hard"] else tarfile.SYMTYPE
                info.linkname = data
                archive.addfile(info)
            elif kind == ["fifo"]:
                info.type = tarfile.FIFOTYPE
                archive.addfile(info)
            else:
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
    return gzip.compress(raw.getvalue(), mtime=0)


class FakeRegistry:
    """An OCI registry in memory, behind one :data:`Getter`."""

    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}
        self.manifests: dict[str, tuple[str, bytes]] = {}
        self.tags: dict[str, str] = {}
        self.repo_tags: dict[tuple[str, str], str] = {}
        self.token: str | None = None
        self.redirect = False
        self.requests: list[tuple[str, dict]] = []

    def push_image(self, layers: list[bytes], config: dict | None = None, tag: str | None = None) -> str:
        cfg = json.dumps(config or {"architecture": "amd64", "os": "linux", "rootfs": {"diff_ids": []}}).encode()
        self.blobs[digest(cfg)] = cfg
        for blob in layers:
            self.blobs[digest(blob)] = blob
        manifest = json.dumps({
            "mediaType": OCI_MANIFEST,
            "config": {"digest": digest(cfg)},
            "layers": [{"mediaType": GZIP_LAYER, "digest": digest(blob)} for blob in layers],
        }).encode()
        self.manifests[digest(manifest)] = (OCI_MANIFEST, manifest)
        if tag:
            self.tags[tag] = digest(manifest)
        return digest(manifest)

    def __call__(self, url: str, headers: dict, limit: int) -> Response:
        self.requests.append((url, headers))
        if url.startswith("https://auth.example/"):
            return Response(200, {}, json.dumps({"token": "t0k"}).encode())
        if url.startswith("https://blobs.example/"):
            return Response(200, {}, self.blobs[url.rsplit("/", 1)[1]])
        if self.token and headers.get("Authorization") != f"Bearer {self.token}":
            return Response(401, {"www-authenticate": 'Bearer realm="https://auth.example/token",service="reg"'}, b"")
        found = re.search(r"/v2/(?P<repo>.+)/(?P<kind>manifests|blobs)/(?P<name>[^/]+)$", url)
        assert found is not None, url
        kind, name = found.group("kind"), found.group("name")
        if kind == "manifests":
            name = self.repo_tags.get((found.group("repo"), name)) or self.tags.get(name, name)
            found = self.manifests.get(name)
            return Response(404, {}, b"") if found is None else Response(200, {"content-type": found[0]}, found[1])
        if name not in self.blobs:
            return Response(404, {}, b"")
        if self.redirect:
            return Response(307, {"location": f"https://blobs.example/{name}"}, b"")
        return Response(200, {}, self.blobs[name])


REPO = "registry.example/rel/app"


def test_an_image_is_its_manifest_config_and_layers_each_held_to_a_digest() -> None:
    fake = FakeRegistry()
    pushed = fake.push_image([layer(("srv/app/x.py", b"x = 1\n"))], tag="r1")
    registry = Registry(fake)
    found, manifest, config = registry.image(REPO, pushed, "linux/amd64")
    assert found == pushed and config["os"] == "linux"
    assert registry.manifest(REPO, "r1")[0] == pushed
    nodes, _texts = _image.read_filesystem(registry, REPO, manifest)
    assert nodes["srv/app/x.py"].sha256 == hashlib.sha256(b"x = 1\n").hexdigest()


def test_a_registry_that_answers_other_bytes_is_refused() -> None:
    fake = FakeRegistry()
    pushed = fake.push_image([layer(("a", b"1"))])
    registry = Registry(fake)
    media, body = fake.manifests[pushed]
    fake.manifests[pushed] = (media, body + b" ")
    with pytest.raises(ReleaseError, match="answered sha256:.* for the manifest"):
        registry.manifest(REPO, pushed)
    fake.manifests[pushed] = (media, body)
    blob = json.loads(body)["layers"][0]["digest"]
    fake.blobs[blob] = b"tampered"
    with pytest.raises(ReleaseError, match="answered other bytes for the blob"):
        registry.blob(REPO, blob)
    with pytest.raises(ReleaseError, match="has no blob"):
        registry.blob(REPO, "sha256:" + "0" * 64)
    with pytest.raises(ReleaseError, match="is not a sha256 digest"):
        registry.blob(REPO, "md5:abc")
    with pytest.raises(ReleaseError, match="has no manifest"):
        registry.manifest(REPO, "missing")
    fake.manifests["sha256:" + "9" * 64] = (OCI_MANIFEST, b"not json")
    fake.tags["broken"] = "sha256:" + "9" * 64
    with pytest.raises(ReleaseError, match="is not JSON"):
        registry.manifest(REPO, "broken")


def test_an_index_is_resolved_by_platform_and_anything_else_refused() -> None:
    fake = FakeRegistry()
    amd = fake.push_image([layer(("a", b"1"))])
    index = json.dumps({"mediaType": OCI_INDEX, "manifests": [
        {"digest": amd, "platform": {"os": "linux", "architecture": "amd64"}},
        {"digest": "sha256:" + "8" * 64, "platform": {"os": "linux", "architecture": "arm64"}},
    ]}).encode()
    fake.manifests[digest(index)] = (OCI_INDEX, index)
    registry = Registry(fake)
    assert registry.image(REPO, digest(index), "linux/amd64")[0] == amd
    with pytest.raises(ReleaseError, match="holds 0 images for linux/s390x"):
        registry.image(REPO, digest(index), "linux/s390x")
    other = json.dumps({"mediaType": "application/vnd.oci.artifact.manifest.v1+json"}).encode()
    fake.manifests[digest(other)] = ("x", other)
    with pytest.raises(ReleaseError, match="is a application/vnd.oci.artifact"):
        registry.image(REPO, digest(other), "linux/amd64")


def test_a_token_challenge_and_a_blob_store_redirect_are_followed() -> None:
    fake = FakeRegistry()
    pushed = fake.push_image([layer(("a", b"1"))])
    fake.token, fake.redirect = "t0k", True
    registry = Registry(fake, credentials=("user", "secret"))
    _found, manifest, _config = registry.image(REPO, pushed, "linux/amd64")
    _image.read_filesystem(registry, REPO, manifest)
    [token] = [(url, headers) for url, headers in fake.requests if url.startswith("https://auth.example/")]
    assert "scope=repository%3Arel%2Fapp%3Apull" in token[0]
    assert token[1]["Authorization"] == "Basic " + base64.b64encode(b"user:secret").decode()
    assert any(url.startswith("https://blobs.example/") for url, _ in fake.requests)
    blob_hops = [headers for url, headers in fake.requests if url.startswith("https://blobs.example/")]
    assert all("Authorization" not in headers for headers in blob_hops), "no credential follows a redirect"


def test_the_token_service_and_a_basic_challenge_are_held_to_their_answers() -> None:
    calls: list[tuple[str, dict]] = []

    def basic(url, headers, limit):  # type: ignore[no-untyped-def]
        calls.append((url, headers))
        if headers.get("Authorization", "").startswith("Basic "):
            return Response(404, {}, b"")
        return Response(401, {"www-authenticate": 'Basic realm="reg"'}, b"")

    with pytest.raises(ReleaseError, match="has no manifest"):
        Registry(basic, credentials=("u", "p")).manifest(REPO, "r1")
    assert calls[-1][1]["Authorization"].startswith("Basic ")

    def challenge(realm: str, token_answer: Response):  # type: ignore[no-untyped-def]
        def get(url, headers, limit):  # type: ignore[no-untyped-def]
            if url.startswith(realm.split("?")[0]) and "/v2/" not in url:
                return token_answer
            return Response(401, {"www-authenticate": f'Bearer realm="{realm}"'}, b"")
        return get

    with pytest.raises(ReleaseError, match="which is no HTTPS realm"):
        Registry(challenge("http://auth.example/t", Response(200, {}, b""))).manifest(REPO, "r1")
    with pytest.raises(ReleaseError, match="token service answered 500"):
        Registry(challenge("https://auth.example/t", Response(500, {}, b""))).manifest(REPO, "r1")
    with pytest.raises(ReleaseError, match="answered no token"):
        Registry(challenge("https://auth.example/t", Response(200, {}, b"{}"))).manifest(REPO, "r1")
    with pytest.raises(ReleaseError, match="has no manifest"):
        Registry(challenge("https://auth.example/t", Response(200, {}, b'{"access_token": "a"}'))).manifest(REPO, "r1")


def test_a_reference_names_its_registry() -> None:
    assert _registry.Reference.parse("localhost/x") == _registry.Reference("localhost", "x")
    assert _registry.Reference.parse("127.0.0.1:5000/rel/x").host == "127.0.0.1:5000"
    for wrong in ("x", "library/x", "registry.example"):
        with pytest.raises(ReleaseError, match="names no registry host"):
            _registry.Reference.parse(wrong)


def test_the_egress_getter_is_a_declared_client_per_host(monkeypatch) -> None:
    from terp.capabilities import egress

    made: list = []

    class Client:
        def __init__(self, policy):  # type: ignore[no-untyped-def]
            made.append(policy)

        def get(self, url, headers=None):  # type: ignore[no-untyped-def]
            if "refuse" in url:
                raise egress.EgressRefusedError("no", log_context={"reason": "host_not_allowed"})
            return egress.EgressResponse(200, {"Content-Type": "x"}, b"body")

    monkeypatch.setattr(egress, "EgressClient", Client)
    get = _registry.egress_getter("127.0.0.1:5000", http=True)
    answer = get("http://127.0.0.1:5000/v2/x/manifests/r1", {}, 10)
    assert answer == Response(200, {"content-type": "x"}, b"body")
    get("http://127.0.0.1:5000/v2/x/blobs/y", {}, 10)
    assert len(made) == 1, "one client per host"
    assert made[0].allowed_hosts == ("127.0.0.1",) and made[0].allowed_schemes == ("http",)
    assert made[0].allow_private_addresses is True
    get("https://blobs.example/x", {}, 10)
    assert made[1].allowed_schemes == ("https",) and made[1].allow_private_addresses is False
    with pytest.raises(ReleaseError, match="could not be read at refuse.example"):
        get("https://refuse.example/x", {}, 10)


def test_a_layer_is_read_under_the_layer_s_limit_after_a_manifest(monkeypatch) -> None:
    """The sandbox reads a manifest (4 MB at most), then the layers (1 GB) from one registry. A
    client made for the first request held every later one to the manifest's limit, so the
    signer's first run against a real registry refused the image's 30 MB base layer."""
    from terp.capabilities import egress

    class Client:
        def __init__(self, policy):  # type: ignore[no-untyped-def]
            self.policy = policy

        def get(self, url, headers=None):  # type: ignore[no-untyped-def]
            body = b"x" * (64 if "/blobs/" in url else 8)
            if len(body) > self.policy.max_response_bytes:
                raise egress.EgressFailedError("larger", log_context={"limit": self.policy.max_response_bytes})
            return egress.EgressResponse(200, {}, body)

    monkeypatch.setattr(egress, "EgressClient", Client)
    get = _registry.egress_getter("127.0.0.1:5000", http=True)
    assert get("http://127.0.0.1:5000/v2/x/manifests/r1", {}, 16).body == b"x" * 8
    assert get("http://127.0.0.1:5000/v2/x/blobs/sha256:y", {}, 128).body == b"x" * 64
    with pytest.raises(ReleaseError, match="could not be read"):
        get("http://127.0.0.1:5000/v2/x/blobs/sha256:z", {}, 32)


def test_a_proxy_setting_the_egress_client_cannot_read_is_a_refusal_before_the_registry(monkeypatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "socks5://proxy.example:1080")
    get = _registry.egress_getter("registry.example", http=False)
    with pytest.raises(ReleaseError, match="this machine's proxy setting cannot be used: HTTPS_PROXY is not"):
        get("https://registry.example/v2/x/manifests/r1", {}, 10)


def test_without_the_egress_capability_no_registry_is_read(monkeypatch) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "terp.capabilities.egress", None)
    with pytest.raises(ReleaseError, match="needs the egress capability"):
        _registry.egress_getter("r.example", http=False)


# --------------------------------------------------------------------------- the layers
def test_layers_apply_as_an_engine_unpacks_them() -> None:
    state: dict = {}
    texts: dict = {}
    record = b"app/x.py,sha256=" + base64.urlsafe_b64encode(hashlib.sha256(b"x").digest()).rstrip(b"=") + b",1\n"
    metadata_path = "srv/.venv/lib/python3.14/site-packages/app-1.dist-info/METADATA"
    for blob in (
        layer(("srv", None), ("srv/keep.txt", b"keep"), ("srv/gone.txt", b"gone"), ("srv/dir/a", b"a"),
              ("srv/opaque/old", b"old"), ("srv/link", "keep.txt"), (metadata_path, b"Name: app\nVersion: 1\n\nbody")),
        layer(("srv/.wh.gone.txt", b""), ("srv/.wh.dir", b""), ("srv/opaque/.wh..wh..opq", b""),
              ("srv/opaque/new", b"new"), ("srv/hard", "srv/keep.txt", "hard"), ("srv/pipe", b"", "fifo"),
              ("srv/hardmeta", metadata_path, "hard"), ("./srv/rec/RECORD", record)),
    ):
        with _image._open(blob, GZIP_LAYER) as archive:
            _image.apply_layer(state, texts, archive)
    assert "srv/gone.txt" not in state and "srv/dir/a" not in state and "srv/opaque/old" not in state
    assert state["srv/opaque/new"].sha256 == hashlib.sha256(b"new").hexdigest()
    assert state["srv/hard"] == state["srv/keep.txt"]
    assert state["srv/link"] == _image.Node("link", target="keep.txt")
    assert state["srv/pipe"].kind == "other" and state["srv"].kind == "dir"
    assert _image.metadata(texts[metadata_path]) == ("app", "1")
    assert texts["srv/hardmeta"] == texts[metadata_path]
    assert _image.Node.from_data(state["srv/keep.txt"].as_data()) == state["srv/keep.txt"]
    assert _image.record(record.decode() + "app/y.py,,\n\napp/z.py,sha256=x,1\n") == [
        ("app/x.py", hashlib.sha256(b"x").hexdigest()), ("app/y.py", ""), ("app/z.py", "")
    ], "a hash a RECORD cannot decode is no hash, never a crash"


def test_a_record_is_read_as_the_csv_file_it_is() -> None:
    digest = base64.urlsafe_b64encode(hashlib.sha256(b"x").digest()).rstrip(b"=").decode()
    assert _image.record(f'"pkg/a,b.py",sha256={digest},1\npkg/c.py\n') == [
        ("pkg/a,b.py", hashlib.sha256(b"x").hexdigest()), ("pkg/c.py", "")
    ], "a path with a comma is quoted, and a row may carry no hash at all"


def test_the_files_the_migration_reading_reads_keep_their_bytes_wherever_they_lie() -> None:
    """Every ``entry_points.txt``, and every file directly in a ``migrations/versions/`` directory below
    a ``site-packages`` or ``dist-packages`` directory, keeps its bytes, a hard link's from the file it
    names; a layer that removes or replaces one takes them away, and the texts stay as they were."""
    site = "usr/lib/python3.14/site-packages"
    state: dict = {}
    texts: dict = {}
    kept = _image.Kept()
    for blob in (
        layer((f"{site}/x-1.dist-info/entry_points.txt", b"[terp.migrations]\nx = x\n"),
              (f"{site}/x/migrations/versions/a1.py", b"revision = 'a1'"),
              (f"{site}/x/migrations/versions/sub/b2.py", b"nested"),
              ("srv/app/modules/m/migrations/versions/c3.py", b"below no site-packages"),
              ("opt/gone/entry_points.txt", b"gone"), ("opt/replaced/entry_points.txt", b"old"),
              ("opt/kept/entry_points.txt", b"kept bytes"), ("opt/source.txt", b"not kept"), ("opt/adir", None),
              ("opt/renewed/entry_points.txt", b"old bytes")),
        layer(("opt/gone/.wh.entry_points.txt", b""), ("opt/replaced/entry_points.txt", "/elsewhere"),
              ("opt/hard/entry_points.txt", "opt/kept/entry_points.txt", "hard"),
              ("opt/same/data.txt", b"same layer"), ("opt/same/entry_points.txt", "opt/same/data.txt", "hard"),
              (f"{site}/y/migrations/versions/d4.py", b"d4"),
              (f"{site}/y/migrations/versions/d5.py", f"{site}/y/migrations/versions/d4.py", "hard"),
              ("opt/dir/entry_points.txt", "opt/adir", "hard"),
              ("opt/renewed/entry_points.txt", b"renewed"), ("opt/renewal/entry_points.txt", "opt/renewed/entry_points.txt", "hard")),
    ):
        with _image._open(blob, GZIP_LAYER) as archive:
            _image.apply_layer(state, texts, archive, kept)
    assert kept.files == {
        f"{site}/x-1.dist-info/entry_points.txt": b"[terp.migrations]\nx = x\n",
        f"{site}/x/migrations/versions/a1.py": b"revision = 'a1'",
        "opt/kept/entry_points.txt": b"kept bytes",
        "opt/hard/entry_points.txt": b"kept bytes",
        "opt/same/entry_points.txt": b"same layer",
        f"{site}/y/migrations/versions/d4.py": b"d4",
        f"{site}/y/migrations/versions/d5.py": b"d4",
        "opt/renewed/entry_points.txt": b"renewed",
        "opt/renewal/entry_points.txt": b"renewed",
    }, "a link takes the bytes of the file it names in its own layer over a layer below's"
    assert state["opt/replaced/entry_points.txt"].kind == "link" and state["opt/dir/entry_points.txt"].kind == "dir"
    assert texts == {}, "what the comparison reads is unchanged"
    linked = layer(("opt/far/entry_points.txt", "opt/source.txt", "hard"))
    with _image._open(linked, GZIP_LAYER) as archive, pytest.raises(
        ReleaseError, match="links opt/far/entry_points.txt to opt/source.txt, a file of a layer below whose bytes sign did not keep"
    ):
        _image.apply_layer(state, texts, archive, kept)
    with _image._open(linked, GZIP_LAYER) as archive:
        _image.apply_layer(state, texts, archive)
    assert state["opt/far/entry_points.txt"] == state["opt/source.txt"], "a reading that keeps no bytes reads it as before"


def test_a_hard_link_takes_the_bytes_of_the_file_its_own_layer_holds_under_that_name() -> None:
    """tarfile's own link lookup does not root names: ``opt/x`` and ``/opt/x`` were two files to it
    and one to the engine, so a link took the first spelling's bytes and the node the second's."""
    harmless, destructive = b"op.create_table('note')", b"op.drop_table('invoice')"
    revision = "usr/lib/python3.14/site-packages/cap/migrations/versions/r1_x.py"
    for entries in (
        (("opt/x/entry_points.txt", harmless), ("/opt/x/entry_points.txt", destructive), (revision, "opt/x/entry_points.txt", "hard")),
        (("/opt/x/entry_points.txt", destructive), (revision, "opt/x/entry_points.txt", "hard")),
    ):
        state: dict = {}
        kept = _image.Kept()
        with _image._open(layer(*entries), GZIP_LAYER) as archive:
            _image.apply_layer(state, {}, archive, kept)
        assert kept.files[revision] == destructive == kept.files["opt/x/entry_points.txt"], "the engine's file, by the signer's own names"
        assert state[revision].sha256 == hashlib.sha256(destructive).hexdigest()


def test_a_chain_of_hard_links_to_a_file_below_takes_that_file_s_bytes() -> None:
    state: dict = {}
    kept = _image.Kept()
    for blob in (layer(("opt/a/entry_points.txt", b"below")),
                 layer(("opt/b/entry_points.txt", "opt/a/entry_points.txt", "hard"), ("opt/c/entry_points.txt", "opt/b/entry_points.txt", "hard"))):
        with _image._open(blob, GZIP_LAYER) as archive:
            _image.apply_layer(state, {}, archive, kept)
    assert kept.files == {"opt/a/entry_points.txt": b"below", "opt/b/entry_points.txt": b"below", "opt/c/entry_points.txt": b"below"}


def test_a_hard_link_to_a_zip_archive_carries_its_entry_points() -> None:
    """In its own layer, and across a whiteout of the archive below: the link is the archive now."""
    import zipfile

    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("x-1.dist-info/entry_points.txt", b"[terp.migrations]\nx = x\n")
    state: dict = {}
    kept = _image.Kept()
    for blob in (layer(("opt/below.zip", raw.getvalue())),
                 layer(("opt/.wh.below.zip", b""), ("opt/across.zip", "opt/below.zip", "hard"),
                       ("opt/here.zip", raw.getvalue()), ("opt/beside.zip", "opt/here.zip", "hard"))):
        with _image._open(blob, GZIP_LAYER) as archive:
            _image.apply_layer(state, {}, archive, kept)
    members = {"x-1.dist-info/entry_points.txt": b"[terp.migrations]\nx = x\n"}
    assert kept.zipped == {"opt/across.zip": members, "opt/beside.zip": members, "opt/here.zip": members}


def _keep(*blobs: bytes) -> object:
    state: dict = {}
    kept = _image.Kept()
    for blob in blobs:
        with _image._open(blob, GZIP_LAYER) as archive:
            _image.apply_layer(state, {}, archive, kept)
    return kept


def test_what_crosses_from_the_sandbox_is_bounded_file_by_file() -> None:
    """A layer of a few kilobytes held a file of 128 MiB of one byte, every byte of it kept and sent
    on in base64: one kept file is at most 1 MiB, an archive's entry_points.txt included."""
    import zipfile

    most = 1 << 20
    assert _image.MOST_KEPT_FILE == most and _image.MOST_ANSWER == 32 << 20 and _image.MOST_PATHS == 250_000
    assert _archives.MOST_MEMBERS == 100_000
    assert _keep(layer(("opt/a/entry_points.txt", b"#" * most))).files["opt/a/entry_points.txt"] == b"#" * most
    with pytest.raises(ReleaseError, match=f"opt/b/entry_points.txt is {most + 1} bytes, more than the {most} sign keeps of one file"):
        _keep(layer(("opt/b/entry_points.txt", b"#" * (most + 1))))
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("x-1.dist-info/entry_points.txt", b"#" * (most + 1))
    with pytest.raises(ReleaseError, match=f"opt/c.zip: x-1.dist-info/entry_points.txt is {most + 1} bytes, more than the {most} sign keeps"):
        _keep(layer(("opt/c.zip", raw.getvalue())))


def test_an_archive_s_member_is_read_no_further_than_the_bound() -> None:
    """A member that inflates to 64 MiB is refused having read 1 MiB of it, not all of it."""
    import tracemalloc
    import zipfile

    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("x-1.dist-info/entry_points.txt", bytes(64 << 20))
    blob = layer(("opt/bomb.zip", raw.getvalue()))
    tracemalloc.start()
    try:
        with pytest.raises(ReleaseError, match="opt/bomb.zip: x-1.dist-info/entry_points.txt is"):
            _keep(blob)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 16 << 20, f"read {peak} bytes for a member refused past 1 MiB"


def test_what_crosses_from_the_sandbox_is_bounded_in_all(monkeypatch) -> None:
    """The kept bytes and every name the answer carries share one bound: the paths, counted as JSON
    writes them, the directories they make among them, and a link's target and a kept member's name."""
    import zipfile

    names = len('"opt"') + len('"opt/a"') + len('"opt/a/entry_points.txt"')
    monkeypatch.setattr(_image, "MOST_ANSWER", names + 6 + 10)
    _keep(layer(("opt/a/entry_points.txt", b"123456")))
    with pytest.raises(ReleaseError, match="what sign hands on of the image, its names and the files it keeps, comes to more than 52 bytes at opt/b"):
        _keep(layer(("opt/a/entry_points.txt", b"123456")), layer(("opt/b/entry_points.txt", b"123456")))
    with pytest.raises(ReleaseError, match="comes to more than 52 bytes at the target of opt/link"):
        _keep(layer(("opt/a/entry_points.txt", b"123456")), layer(("opt/link", "/" + "t" * 40)))
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("d" * 60 + ".dist-info/entry_points.txt", b"")
    bound = len('"opt"') + len('"opt/x.zip"') + 40
    monkeypatch.setattr(_image, "MOST_ANSWER", bound)
    with pytest.raises(ReleaseError, match=f"comes to more than {bound} bytes at opt/x.zip: d{{60}}.dist-info/entry_points.txt"):
        _keep(layer(("opt/x.zip", raw.getvalue())))


def test_the_bound_counts_what_layers_below_left_and_what_a_hard_link_repeats(monkeypatch) -> None:
    """Each layer starts from what the image holds by then: its paths, its links' targets, its kept
    members' names. A hard link to an archive hands the archive's members on a second time."""
    import zipfile

    def size(text: str) -> int:
        return len(json.dumps(text))

    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("d" * 60 + ".dist-info/entry_points.txt", b"")
    member = size("d" * 60 + ".dist-info/entry_points.txt")
    target = "/" + "t" * 30
    below = size("opt") + size("opt/l") + size(target)
    monkeypatch.setattr(_image, "MOST_ANSWER", below + size("opt/m") - 1)
    _keep(layer(("opt/l", target)))
    with pytest.raises(ReleaseError, match="comes to more than .* bytes at opt/m"):
        _keep(layer(("opt/l", target)), layer(("opt/m", b"")))
    zipped = size("opt") + size("opt/z.zip") + member
    monkeypatch.setattr(_image, "MOST_ANSWER", zipped + size("opt/m") - 1)
    _keep(layer(("opt/z.zip", raw.getvalue())))
    with pytest.raises(ReleaseError, match="comes to more than .* bytes at opt/m"):
        _keep(layer(("opt/z.zip", raw.getvalue())), layer(("opt/m", b"")))
    monkeypatch.setattr(_image, "MOST_ANSWER", zipped + size("opt/h.zip") + member - 1)
    with pytest.raises(ReleaseError, match="comes to more than .* bytes at opt/h.zip: d{60}"):
        _keep(layer(("opt/z.zip", raw.getvalue()), ("opt/h.zip", "opt/z.zip", "hard")))


def test_a_zip_archive_of_more_members_than_sign_reads_is_refused(monkeypatch) -> None:
    import zipfile

    monkeypatch.setattr(_archives, "MOST_MEMBERS", 2)
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        for name in ("a", "b", "c"):
            archive.writestr(name, b"")
    with pytest.raises(ReleaseError, match="opt/x.zip is a zip archive of 3 members, more than the 2 sign reads of one archive"):
        _keep(layer(("opt/x.zip", raw.getvalue())))


@pytest.mark.parametrize(
    ("entry", "refusal"),
    [
        (("opt/" + "d/" * 2047 + "f", b""), "a path of 4099 bytes, longer than the 4096 an engine writes"),
        (("opt/" + "n" * 256, None), "a name of 256 bytes, longer than the 255 an engine writes"),
        (("opt/link", "/" + "t" * 4095), "a link to a target of 4096 bytes, longer than the 4095 an engine writes"),
    ],
    ids=["path", "name", "target"],
)
def test_an_entry_no_engine_writes_is_refused(entry: tuple, refusal: str) -> None:
    """One path of a thousand one-letter directories made a thousand directories the answer carried:
    no engine writes a path, a name or a link's target past the kernel's limits."""
    with pytest.raises(ReleaseError, match=refusal):
        _keep(layer(entry))


def test_the_directories_a_path_makes_are_paths_of_the_image(monkeypatch) -> None:
    monkeypatch.setattr(_image, "MOST_PATHS", 5)
    _keep(layer(("a/b/c/d/e", b"")))
    with pytest.raises(ReleaseError, match="the image holds 6 paths by a/b/c/d/e/f, more than the 5"):
        _keep(layer(("a/b/c/d/e/f", b"")))


def test_the_path_bound_counts_each_path_once(monkeypatch) -> None:
    """A layer that rewrites what the image holds, as a ``chown -R`` does, adds no path: an image of
    six paths, all rewritten, was refused as one of more than ten."""
    monkeypatch.setattr(_image, "MOST_PATHS", 10)
    six = [(f"p{i}", b"x") for i in range(6)]
    _keep(layer(*six), layer(*six), layer(*six))
    with pytest.raises(ReleaseError, match="the image holds 11 paths by p10, more than the 10 sign reads of one image"):
        _keep(layer(*six), layer(*six, *[(f"p{i}", b"x") for i in range(6, 11)]))


def test_the_migration_inputs_are_every_path_but_a_file_and_the_kept_bytes() -> None:
    state = {
        "a/b/c.txt": _image.Node("file", "1", 1), "a/link": _image.Node("link", target="x"), "a/fifo": _image.Node("other"),
        "d": _image.Node("dir"), "d/e/f": _image.Node("file", "2", 1), "x": _image.Node("file", "3", 1),
        "x/y": _image.Node("file", "4", 1),
    }
    assert _image.migration_inputs(state, _image.Kept({"a/b/c.txt": b"bytes"})) == {
        "nodes": {"a": ["dir", "", 0, ""], "a/b": ["dir", "", 0, ""], "a/b/c.txt": ["file", "1", 1, ""],
                  "a/fifo": ["other", "", 0, ""], "a/link": ["link", "", 0, "x"], "d": ["dir", "", 0, ""],
                  "d/e": ["dir", "", 0, ""]},
        "files": {"a/b/c.txt": base64.b64encode(b"bytes").decode()},
        "zipped": {},
    }, "a directory only the paths below it make is one, a file is never taken for one, and a kept file has its node"


def test_an_opaque_root_empties_everything_below_and_a_dangling_hard_link_is_refused() -> None:
    state = {"a": _image.Node("file", "1", 1)}
    texts = {"a": "x"}
    with _image._open(layer((".wh..wh..opq", b""), ("b", b"b")), GZIP_LAYER) as archive:
        _image.apply_layer(state, texts, archive)
    assert set(state) == {"b"} and texts == {}
    with _image._open(layer(("c", "nowhere", "hard")), GZIP_LAYER) as archive, pytest.raises(ReleaseError, match="which no layer holds"):
        _image.apply_layer(state, texts, archive)


def test_an_uncompressed_layer_is_read_and_another_kind_refused() -> None:
    raw = gzip.decompress(layer(("a", b"1")))
    with _image._open(raw, "application/vnd.oci.image.layer.v1.tar") as archive:
        assert [member.name for member in archive] == ["a"]
    with pytest.raises(ReleaseError, match="cannot be read by this signer"):
        _image._open(raw, "application/vnd.oci.image.layer.v1.tar+zstd")


def test_the_final_base_is_named_through_stage_names_when_pinned() -> None:
    pinned = "python@sha256:" + "a" * 64
    text = (
        "# syntax comment\n"
        f"FROM {pinned} AS runtime\n"
        "FROM --platform=linux/amd64 node:26 AS build\n"
        "RUN echo \\\n  continued\n"
        "FROM runtime\n"
    )
    assert _image.final_base(text) == pinned
    assert _image.final_base("FROM python:3.14-slim\n") is None
    assert _image.final_base("ARG BASE\nFROM ${BASE}\n") is None
    assert _image.final_base("RUN nothing\n") is None
