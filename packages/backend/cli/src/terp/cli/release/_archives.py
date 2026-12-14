"""What importlib.metadata reads of a zip archive on the interpreter's path, read as data.

importlib.metadata reads the distributions in a zip archive on the interpreter's path, whatever the
archive is called, so the sandbox keeps the ``entry_points.txt`` members of every zip archive in an
image (:mod:`._image`), and the listing of the migration histories refuses one that declares a
history (:mod:`._migrations`). Nothing here runs anything; an archive is attacker-built data.
"""

from __future__ import annotations

import io
import posixpath
import zipfile

from terp.cli.release._common import ReleaseError

ENTRY_POINTS = "entry_points.txt"

#: The members of one archive sign reads at most, where a wheel holds hundreds; one with more is
#: refused by name.
MOST_MEMBERS = 100_000

#: The signature of an end of central directory record, which zipfile and zipimport look for
#: first.
_END = b"PK\x05\x06"

#: The last bytes of a file in which a reader looks for that signature: zipimport looks in the
#: last 65,633 (a comment of up to 65,535 bytes, the 22-byte record, and the 56 and 20 bytes of
#: the two records a ZIP64 archive puts before it). zipfile searches a shorter window.
_SEARCHED = 65_535 + 22 + 56 + 20

#: The last bytes of a file in which zipfile, and so importlib.metadata, looks for that signature:
#: Python 3.13 looks in the last 65,558, one byte further than a newer zipfile's 65,557 (a comment
#: of up to 65,535 bytes and the 22-byte record). No zipfile reads a record further from the end.
_ZIPFILE_SEARCHED = (1 << 16) + 22
_NEWER_ZIPFILE_SEARCHED = 65_535 + 22


def _archive_end_record(data: bytes) -> int:
    """Offset of the last end record signature in the readers' search window, or -1.

    sign decides this itself rather than asking :func:`zipfile.is_zipfile`, whose answer depends
    on the Python that runs sign: for a record that names a central directory starting before the
    file, Python 3.13 answers True, 3.14.0 to 3.14.10 and 3.15.0 to 3.15.2 raise ``ValueError``,
    and 3.14.11 and 3.15.3 answer False (CPython gh-161094). What matters is what the image's own
    Python reads, and in no version does zipfile or zipimport read a member of a file without
    that signature where it looks.
    """
    return data.rfind(_END, max(len(data) - _SEARCHED, 0))


def _member(path: str, archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    """At most *limit* bytes of the member *info* of the archive at *path*.

    A member sign cannot read is refused: the image's own Python may read it where sign's does
    not, as Python 3.14 reads a member compressed with Zstandard and 3.13 does not, and
    importlib.metadata would then find the histories it declares.
    """
    try:
        with archive.open(info) as handle:
            return handle.read(limit)
    except Exception as exc:
        raise ReleaseError(
            f"{path}: {info.filename} is an entry_points.txt sign cannot read, in an archive whose "
            "central directory it reads: the image's own Python may read it, as a newer one reads a "
            "member compressed with Zstandard, and importlib.metadata would then find the histories "
            "it declares; write the member with deflate or none, or keep the archive out of the image",
            cause=str(exc),
        ) from exc


def zipped(path: str, data: bytes, limit: int) -> dict[str, bytes] | None:
    """At most *limit* bytes of each ``entry_points.txt`` the zip archive *data* at *path* holds,
    or ``None`` for a file without an end record signature in the readers' search window."""
    end_record = _archive_end_record(data)
    if end_record < 0:
        return None
    distance = len(data) - end_record
    if distance > _ZIPFILE_SEARCHED:
        # zipimport looks this far back, but no zipfile does, so importlib.metadata reads nothing.
        return {}
    if distance > _NEWER_ZIPFILE_SEARCHED:
        # Trailing bytes can put the record in Python 3.13's search window but beyond a
        # newer reader's. Keep the complete record and its comment at their original offsets.
        comment_start = end_record + 22
        comment_size = int.from_bytes(data[comment_start - 2 : comment_start], "little")
        data = data[:comment_start + comment_size]
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        infos = archive.infolist()
    except Exception:  # importlib.metadata suppresses whatever opening an archive raises
        return {}
    if len(infos) > MOST_MEMBERS:
        raise ReleaseError(
            f"{path} is a zip archive of {len(infos)} members, more than the {MOST_MEMBERS} sign reads "
            "of one archive, where a wheel holds hundreds: keep it out of the image"
        )
    return {info.filename: _member(path, archive, info, limit) for info in infos if posixpath.basename(info.filename) == ENTRY_POINTS}


__all__ = ["ENTRY_POINTS", "MOST_MEMBERS", "zipped"]
