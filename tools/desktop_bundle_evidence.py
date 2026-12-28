"""Create or verify exact-file evidence for a Windows desktop freeze."""

from __future__ import annotations

import argparse
import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

from diffeoforge.desktop.freeze_evidence import (
    WORKER_EXECUTABLE,
    DesktopFreezeEvidenceError,
    create_desktop_freeze_evidence,
    verify_desktop_freeze_evidence,
)
from diffeoforge.desktop.mesh_filter_evidence import run_mesh_filter_probe


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=("Create or verify a non-release exact inventory for a Windows one-dir freeze.")
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    create = subparsers.add_parser("create", help="Create non-overwriting evidence.")
    create.add_argument("bundle", type=Path)
    create.add_argument("--source-commit", required=True)
    create.add_argument("--created-at")
    create.add_argument(
        "--mesh-filter-probe", action="store_true", help="Run the trusted frozen mesh worker."
    )
    probe = subparsers.add_parser("probe-mesh-filter", help="Run the installed mesh worker.")
    probe.add_argument("bundle", type=Path)
    verify = subparsers.add_parser("verify", help="Verify existing evidence.")
    verify.add_argument("bundle", type=Path)
    verify.add_argument("--require-mesh-filter-probe", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "probe-mesh-filter":
            print(json.dumps(run_mesh_filter_probe(args.bundle / WORKER_EXECUTABLE)))
        elif args.command == "create":
            path = create_desktop_freeze_evidence(
                args.bundle,
                source_commit=args.source_commit,
                created_at=args.created_at,
                probe_mesh_filter=args.mesh_filter_probe,
            )
            print(f"Created desktop freeze evidence: {path}")
        else:
            manifest = verify_desktop_freeze_evidence(args.bundle)
            if args.require_mesh_filter_probe and "mesh_filter_probe" not in manifest:
                raise DesktopFreezeEvidenceError("Required mesh filter probe evidence is missing")
            summary = {
                "status": manifest["status"],
                "target": manifest["target"],
                "source_commit": manifest["source"]["commit_sha"],
                "file_count": manifest["bundle"]["file_count"],
                "total_bytes": manifest["bundle"]["total_bytes"],
                "inventory_sha256": manifest["bundle"]["inventory_sha256"],
            }
            print(json.dumps(summary, sort_keys=True))
    except (
        DesktopFreezeEvidenceError, subprocess.SubprocessError, OSError, TypeError, ValueError
    ) as error:
        print(f"ERROR: {error}")
        for note in getattr(error, "__notes__", ()):
            print(f"ERROR: {note}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
