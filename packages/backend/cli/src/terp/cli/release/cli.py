"""The command line of ``terp release build | gate | sign`` and ``terp promote``.

The parsers are added to ``terp``'s own; each job's module is imported only when it runs. A
refusal prints its sentence (and what a program said, beneath it) on standard error and exits
1; what a job wrote, and where, is its answer on standard output.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from terp.cli._output import emit


def add_parsers(subcommands: Any) -> None:
    """``terp release`` with its three jobs, and ``terp promote``."""
    release = subcommands.add_parser(
        "release",
        help="Cut a release in three jobs: build from the pristine tree, gate without credentials, "
        "sign without running the app (ADR 0187)",
    )
    jobs = release.add_subparsers(dest="release_command", required=True)

    build = jobs.add_parser("build", help="Build and push the commit's images from its pristine tree")
    gate = jobs.add_parser("gate", help="Run the release profile and read the schedules from the pushed image")
    sign = jobs.add_parser("sign", help="Check the pushed images against the commit, then sign the manifest")
    for parser in (build, gate, sign):
        parser.add_argument("--sha", required=True, help="The exact commit (full object name)")
        parser.add_argument("--repo", default=".", help="The git repository (default: .)")
    for parser in (build, sign):
        parser.add_argument("--tag", required=True, help="The release tag: the value TERP_RELEASE_TAG takes")
        parser.add_argument("--registry", required=True, help="host[:port][/path] the images are pushed under")
        parser.add_argument(
            "--registry-http",
            action="store_true",
            help="The registry speaks plain HTTP on this machine's loopback (a job-local one)",
        )
    build.add_argument("--platform", default="linux/amd64", help="The one platform built (default: linux/amd64)")
    build.add_argument("--out", default="terp-release-build.json", help="The build document to write")
    gate.add_argument("--build", required=True, help="The build document terp release build wrote")
    gate.add_argument("--out", default="terp-release-gate.json", help="The gate document to write")
    gate.add_argument("--pull-credentials", default=None, help="A docker config.json holding only a pull credential")
    gate.add_argument("--risk-policy", default=None, help="Operator-owned dependency risk authority policy")
    sign.add_argument("--build", required=True, help="The build document")
    sign.add_argument("--gate", required=True, help="The gate document")
    sign.add_argument(
        "--hosts", required=True, choices=("separated", "shared"),
        help="Whether build, gate and sign ran on separate, discarded hosts (recorded in the manifest)",
    )
    sign.add_argument("--out-dir", default=".", help="Where the envelope, the manifest and the SBOMs go")
    sign.add_argument("--signer", default=None, help='The signer, a JSON argument list: ["kms-sign", "--key", "release"]')
    sign.add_argument("--public-key", default=None, help="The public key the signer signs with (PEM)")
    sign.add_argument("--sign-key", default=None, help="A private key file (PEM): refused without --test-key")
    sign.add_argument("--test-key", action="store_true", help="Allow --sign-key: a throwaway key, in a test")
    sign.add_argument("--terp-arch-releases", default=None, help="The signer's terp-arch release table")
    sign.add_argument("--terp-index", default=None, help="The index (or directory) the pinned terp-arch wheel comes from")
    sign.add_argument("--registry-credentials", default=None, help='A JSON file {"username": ..., "password": ...}')
    sign.add_argument("--osv", default=None, help="The vulnerability database (default: https://api.osv.dev)")
    sign.add_argument("--gitleaks", default="gitleaks", help="The gitleaks executable (default: gitleaks on PATH)")
    sign.add_argument("--risk-policy", default=None, help="Operator-owned dependency risk authority policy")

    kms = jobs.add_parser(
        "kms-sign",
        help="The signer sign --signer runs for a key kept in a key service: the PAE on stdin, "
        '{"keyid", "sig"} on stdout (ADR 0228)',
    )
    services = kms.add_subparsers(dest="kms_service", required=True)
    azure = services.add_parser("azure-key-vault", help="A P-256 key in Azure Key Vault or a managed HSM")
    azure.add_argument("--public-key", required=True, help="The key's public half (PEM): the signature is checked against it")
    azure.add_argument("--key-url", required=True, help="https://<vault>.vault.azure.net/keys/<name>[/<version>]")
    azure.add_argument("--tenant-id", dest="directory_id", required=True, help="The directory the job's OIDC token is exchanged with")
    azure.add_argument("--client-id", required=True, help="The app registration that holds the key's sign permission")

    promote = subcommands.add_parser(
        "promote",
        help="Verify a signed release and deploy exactly its images, without rebuilding (ADR 0187)",
    )
    promote.add_argument("envelope", help="The release's DSSE envelope (release.dsse.json)")
    promote.add_argument("--public-key", action="append", required=True, help="A trusted public key (PEM); repeatable")
    promote.add_argument("--project-dir", required=True, help="Where the carried profile is written and run")
    promote.add_argument("--require-generated", action="store_true", help='Refuse a release that is not "build": "generated"')
    promote.add_argument("--undo-to", default=None, help="The envelope of the release running now, started again if this one fails")
    promote.add_argument("--rollback", action="store_true", help="This promotion goes back to an earlier release")
    promote.add_argument("--restored", action="store_true", help="With --rollback: the database was restored first")
    promote.add_argument("--risk-policy", default=None, help="Operator-owned dependency risk authority policy")


def _signer(value: str | None) -> list[str] | None:
    if value is None:
        return None
    try:
        argv = json.loads(value)
    except ValueError:
        argv = None
    if not isinstance(argv, list) or not argv or not all(isinstance(part, str) for part in argv):
        raise argparse.ArgumentTypeError('--signer is a JSON list of strings, such as ["kms-sign", "--key", "x"]')
    return argv


def run_release(args: argparse.Namespace) -> int:
    """Run the job *args* names; its exit code."""
    from terp.cli.release._common import ReleaseError, write_document

    try:
        if args.command == "promote":
            from terp.cli.release.promote import promote

            for line in promote(
                args.envelope, args.public_key, args.project_dir,
                require_generated=args.require_generated, undo_to=args.undo_to,
                rollback=args.rollback, restored=args.restored, risk_policy=args.risk_policy,
            ):
                emit(line)
            return 0
        if args.release_command == "build":
            from terp.cli.release.build import build

            document = build(args.repo, args.sha, args.tag, args.registry, platform=args.platform, registry_http=args.registry_http)
            write_document(args.out, document)
            for image in document["images"]:
                emit(f"pushed {image['repository']}:{image['tag']} as {image['digest']}")
            emit(f"wrote {args.out}")
            return 0
        if args.release_command == "gate":
            from terp.cli.release.gate import APPLICABLE_SINCE, gate, red, require_passed

            document = gate(args.repo, args.sha, args.build, pull_credentials=args.pull_credentials)
            write_document(args.out, document)
            admission = None
            if args.risk_policy and red(document):
                admission = require_passed(document, APPLICABLE_SINCE, risk_policy=args.risk_policy, checkout=args.repo)
                document["admission"] = admission
                write_document(args.out, document)
                emit("release permitted with recorded dependency risk acceptance; raw audit results are unchanged")
            emit(f"read {len(document['schedules'])} schedules from {document['image']}")
            failed = red(document)
            emit(
                f"the release profile is RED: {', '.join(failed)} (`terp verify --only <check>` says why)"
                if failed else "the release profile is green"
            )
            emit(f"the release-assurance claim {'holds' if document['assurance']['ok'] else 'does NOT hold'}")
            emit(f"wrote {args.out}")
            return 0 if admission is not None or (not failed and document["assurance"]["ok"]) else 1
        if args.release_command == "kms-sign":
            from terp.cli.release.kms_sign import AzureKeyVault, kms_sign

            try:
                with open(args.public_key, "rb") as handle:
                    public = handle.read()
            except OSError as exc:
                raise ReleaseError("--public-key could not be read", cause=str(exc)) from None
            # One entry per key service: a service that joins adds its own (ADR 0228 decision 4).
            services = {"azure-key-vault": lambda: AzureKeyVault(args.key_url, args.directory_id, args.client_id)}
            signed = kms_sign(services[args.kms_service](), public, sys.stdin.buffer.read())
            sys.stdout.write(json.dumps(signed) + "\n")
            return 0
        from terp.cli.release.sign import sign

        options: dict[str, Any] = {
            key: value for key, value in (
                ("releases", args.terp_arch_releases), ("index", args.terp_index), ("osv", args.osv),
                ("risk_policy", args.risk_policy),
            ) if value is not None
        }
        done = sign(
            args.repo, args.sha, args.tag, args.registry, args.build, args.gate, args.out_dir,
            hosts=args.hosts, signer=_signer(args.signer), public_key=args.public_key,
            sign_key=args.sign_key, test_key=args.test_key, registry_http=args.registry_http,
            registry_credentials=args.registry_credentials, gitleaks=args.gitleaks, **options,
        )
        emit(f"signed {', '.join(done['images'])} with key {done['keyid'][:16]}")
        emit(f"wrote {done['envelope']}")
        return 0
    except (ReleaseError, argparse.ArgumentTypeError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1


__all__ = ["add_parsers", "run_release"]
