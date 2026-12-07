"""The npm trees an app keeps, as the npm checks of ``terp verify`` read them.

An app on Terp has more than one npm tree (``frontend/`` and ``conformance/`` from the template,
a static site's ``site/``, and any of its own), and each npm check runs in one of them. This
says which tree an ``npm`` argument list works in, and whether that tree's ``node_modules`` can
run it on this machine: one never installed, or installed for another platform, is named with
its fix before npm's own stack trace says nothing useful. :mod:`terp.cli.verify` keeps the
names its checks and its tests use.
"""

from __future__ import annotations

import json
import os
import pathlib
import struct
import sys

#: The three gates npm puts on a platform-specific package.
_GATES = ("os", "cpu", "libc")

#: Where a musl system keeps its dynamic loader.
_MUSL_LOADERS = pathlib.Path("/lib")


def _pointer_bits() -> int:
    """The width of this process's own pointers, which a 64-bit kernel does not change."""
    return struct.calcsize("P") * 8


def node_platform() -> tuple[str, str]:
    """This machine as npm names it — ``process.platform`` / ``process.arch``.

    On Linux ``platform.machine`` names the kernel's processor. A 32-bit userland on a
    64-bit kernel (32-bit Raspberry Pi OS on a Pi 4) runs a 32-bit Node, which names
    itself ``arm`` or ``ia32``; there this process's own width decides. Not on Windows:
    there a 32-bit Python reports the processor too (``AMD64``), and it often runs
    beside a 64-bit Node, so its width says nothing about Node's.
    """
    import platform as _platform

    system = {"win32": "win32", "darwin": "darwin"}.get(sys.platform, "linux")
    machine = _platform.machine().lower()
    arch = {
        "amd64": "x64",
        "x86_64": "x64",
        "aarch64": "arm64",
        "arm64": "arm64",
        "armv6l": "arm",
        "armv7l": "arm",
        "armv8l": "arm",
        "i386": "ia32",
        "i686": "ia32",
        "x86": "ia32",
        "loongarch64": "loong64",
        "ppc64le": "ppc64",
    }.get(machine, machine)
    if system == "linux" and _pointer_bits() == 32:
        arch = {"x64": "ia32", "arm64": "arm"}.get(arch, arch)
    return system, arch


#: Every ``process.arch`` Node reports. A machine named otherwise is one this
#: module cannot name as npm does, so nothing installed is judged foreign there.
_NODE_ARCHES = frozenset(
    {
        "arm",
        "arm64",
        "ia32",
        "loong64",
        "mips",
        "mipsel",
        "ppc",
        "ppc64",
        "riscv64",
        "s390",
        "s390x",
        "x64",
    }
)


def node_libc(system: str) -> str | None:
    """This machine's libc flavour as npm names it, or None where npm ignores it.

    npm gates Linux binaries on ``libc`` as well as ``os``/``cpu``: a x64 Linux
    bundler ships a ``-gnu`` *and* a ``-musl`` binding, and the machine runs one.
    npm tells them apart by reading ``/usr/bin/ldd``, and asks its own process only
    where it cannot read that file. This asks its own process first, which agrees
    with npm wherever Python and Node run on the system's own libc, whose ``ldd``
    that is. Musl's loader file alone is no answer: a glibc system can hold it as
    well (Debian's ``musl`` package puts it in ``/lib``) and keeps glibc's ``ldd``.
    Only a process that reports no glibc is judged by whether musl's loader is there.
    """
    if system != "linux":
        return None
    confstr = getattr(os, "confstr", None)
    try:
        glibc = confstr("CS_GNU_LIBC_VERSION") if confstr is not None else None
    except (ValueError, OSError):
        glibc = None
    if glibc:
        return "glibc"
    return "musl" if any(_MUSL_LOADERS.glob("ld-musl-*.so.1")) else "glibc"


def _allows(gate: object, current: str) -> bool:
    """Whether npm's ``os``, ``cpu`` or ``libc`` *gate* lets *current* install.

    npm's own reading: a gate lists names, any of them negated with ``!``, so
    ``["!win32"]`` is every system but Windows; ``"any"``, or no gate, lets
    everything in.
    """
    if isinstance(gate, str):
        gate = [gate]
    if not isinstance(gate, list) or not gate or gate == ["any"]:
        return True
    names = [name for name in gate if isinstance(name, str)]
    if f"!{current}" in names:
        return False
    wanted = [name for name in names if not name.startswith("!")]
    return not wanted or current in wanted


def _installed_gates(package: pathlib.Path) -> dict[str, object]:
    """The gates the package installed at *package* declares in its own manifest.

    npm before 11.11.0 does not copy ``libc`` into the lockfile, so in a lockfile
    it wrote the installed manifest is the only record of ``libc``.
    """
    try:
        manifest = json.loads((package / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return (
        {gate: manifest[gate] for gate in _GATES if gate in manifest}
        if isinstance(manifest, dict)
        else {}
    )


def argv_workspace(argv: list[str]) -> str:
    """Which directory an ``npm`` argv installs into and reads, relative to the root.

    ``npm --prefix conformance test`` resolves against ``conformance/node_modules``;
    the same command without a prefix uses the directory npm runs in, which for a
    manifest command is the project root. Read out of the argv rather than assumed,
    because an app on Terp has more than one npm tree: the template ships
    ``frontend/`` *and* ``conformance/`` (``terp.cli.verify._terp_frontend_manifests``
    discovers both rather than naming one), and the profile is open at the app end
    (ADR 0106) so a third is the app's business.

    A precondition read against the wrong tree is worse than none. It refuses a
    check whose own tree is installed and healthy — naming a fix that has nothing
    to do with the failure — while passing the tree that is actually missing,
    straight into the raw Node stack the precondition exists to replace.
    """
    for index, token in enumerate(argv):
        if token == "--prefix":
            following = argv[index + 1 : index + 2]
            # A dangling `--prefix` is npm's own argv to complain about, not a
            # precondition failure: fall back to the root so the guard stays quiet
            # and the command reports its own usage error.
            return following[0] if following else "."
        if token.startswith("--prefix="):
            return token.removeprefix("--prefix=") or "."
    return "."


def node_modules_problem(root: pathlib.Path, workspace: str) -> str | None:
    """Explain an unusable ``<workspace>/node_modules``, or None if it looks fine.

    An npm install is platform-specific: the native binaries a bundler needs are
    optional dependencies gated on ``os``/``cpu``, so a tree installed on the
    Windows host has no Linux binary, and running the gate in the container dies
    with a raw Node stack (``Cannot find module '@rolldown/binding-linux-x64-gnu'``)
    that names neither the cause nor the fix. Every Terp failure states the fix, so
    this is detected up front rather than left to the reader to decode.

    The lockfile records each optional package's ``os`` and ``cpu``, and from npm
    11.11.0 its ``libc``; each installed package's own manifest records all three,
    the only record of ``libc`` where an older npm wrote the lockfile. So the check
    needs no list of native package names to maintain. Two things say a tree is another
    platform's: a package installed in it for another system or processor, or
    for another libc where none for this machine's is installed; and a package
    this machine needs that is not there.

    *workspace* is required rather than defaulted to ``frontend``: an implicit
    default is what let every npm check be judged by the frontend tree, and a
    caller that has to name its tree cannot inherit the wrong one silently.
    """
    directory = root / workspace
    if not (directory / "package.json").is_file():
        return None
    # `npm ci` with no prefix is the shape a root-level manifest command has, and
    # `./node_modules`, `npm --prefix . ci` and "the . checks" would all read as a typo.
    root_level = workspace == "."
    label = "node_modules" if root_level else f"{workspace}/node_modules"
    fix = "npm ci" if root_level else f"npm --prefix {workspace} ci"
    subject = "the root npm checks" if root_level else f"the {workspace} checks"
    modules = directory / "node_modules"
    if not modules.is_dir():
        return f"{label} is missing — {subject} cannot run.\n  Fix: {fix}"

    lockfile = directory / "package-lock.json"
    if not lockfile.is_file():
        return None
    try:
        packages = json.loads(lockfile.read_text(encoding="utf-8")).get("packages", {})
    except (OSError, ValueError):
        return None

    # A directory with none of the lockfile's platform-neutral packages in it is not
    # a tree for another platform but no tree at all -- an install that never ran,
    # or a fresh mount point. Calling it "a different platform" sends the reader
    # looking for a second machine that does not exist. Neutral ones only: every
    # platform installs those, so not one of them present means nothing was.
    neutral = [
        name
        for name, entry in packages.items()
        if name.startswith("node_modules/")
        and isinstance(entry, dict)
        and not (entry.get("os") or entry.get("cpu") or entry.get("libc"))
    ]
    if neutral and not any((directory / name).exists() for name in neutral):
        return (
            f"{label} is missing (the directory is there, but holds none of the "
            f"lockfile's packages) — {subject} cannot run.\n  Fix: {fix}"
        )

    system, arch = node_platform()
    libc = node_libc(system)

    def fits(gates: dict[str, object]) -> bool:
        return (
            _allows(gates.get("os"), system)
            and _allows(gates.get("cpu"), arch)
            and (libc is None or _allows(gates.get("libc"), libc))
        )

    # An entry with no gate is platform-neutral: its absence is a stale install,
    # a different problem with a different fix.
    gated = {
        name: entry
        for name, entry in packages.items()
        if name.startswith("node_modules/")
        and isinstance(entry, dict)
        and any(entry.get(gate) for gate in _GATES)
    }
    # A package installed here for another machine is the tree's own record of
    # where it was installed. Its os and cpu say so outright: the lockfile records
    # them and npm installs nothing they keep out. Its libc says so only when the
    # tree holds no package for this machine's libc at all: installing from a
    # lockfile that records no libc, as npm before 11.11.0 wrote them, npm can
    # give a tree both flavours of a binding, and the one it does not use is
    # harmless.
    installed = {
        name: {**entry, **_installed_gates(directory / name)}
        for name, entry in gated.items()
        if arch in _NODE_ARCHES and (directory / name).is_dir()
    }
    elsewhere = [
        name
        for name, gates in installed.items()
        if not (_allows(gates.get("os"), system) and _allows(gates.get("cpu"), arch))
    ]
    other_libc = [
        name
        for name, gates in installed.items()
        if name not in elsewhere and not fits(gates)
    ]
    this_libc = [
        name
        for name, gates in installed.items()
        if name not in elsewhere and gates.get("libc") and fits(gates)
    ]
    foreign = elsewhere + (other_libc if not this_libc else [])
    # Only packages this platform is *supposed* to have: one gated elsewhere is
    # absent by design rather than by a bad install. On Linux an entry that
    # records no libc cannot say which flavour it is: npm before 11.11.0 wrote
    # neither a -gnu nor a -musl binding's libc into the lockfile, and installs
    # one of them or both, so the flavour this machine is not may well be absent.
    # An entry that records its libc, as later npm writes it, is judged by it. Those
    # entries' absence counts only when not one of them is here, which no Linux
    # install leaves. A tree that holds one binding and lacks another is an
    # incomplete install rather than another platform's, and npm's own error
    # names the module it lacks.
    needed = [name for name, entry in gated.items() if fits(entry)]
    unsure = [
        name for name in needed if libc is not None and not gated[name].get("libc")
    ]
    missing = [
        name
        for name in needed
        if name not in unsure and not (directory / name).exists()
    ]
    if unsure and not any((directory / name).exists() for name in unsure):
        missing += unsure
    if missing:
        found = (
            f"{len(missing)} package(s) this machine ({system}/{arch}) needs are absent, "
            f"e.g. {missing[0].removeprefix('node_modules/')}"
        )
    elif foreign:
        machine = f"{system}/{arch}/{libc}" if libc else f"{system}/{arch}"
        found = (
            f"{len(foreign)} package(s) in it are built for another machine than this "
            f"one ({machine}), e.g. {foreign[0].removeprefix('node_modules/')}"
        )
    else:
        return None
    return (
        f"{label} was installed for a different platform: {found}.\n"
        "  This happens when the tree is installed on the host and the gate runs in "
        "a container (or vice versa); native binaries are per-platform optional "
        "dependencies and do not travel.\n"
        f"  Fix: {fix}   (run it where the gate runs)"
    )


__all__ = ["argv_workspace", "node_libc", "node_modules_problem", "node_platform"]
