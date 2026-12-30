"""Reconcile one verified PyInstaller freeze with the SBOM and local notice texts."""

from __future__ import annotations

import argparse
import ast
import base64
import csv
import hashlib
import json
import os
import re
import sys
import sysconfig
from collections import defaultdict
from importlib.metadata import FileHash, distributions
from pathlib import Path, PurePosixPath

from diffeoforge.desktop.freeze_evidence import verify_desktop_freeze_evidence
from diffeoforge.desktop.sbom import verify_desktop_cyclonedx_sbom


def digest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or linked evidence file: {path.name}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def normalized(name):
    return re.sub("[-_.]+", "-", name.lower())


def notice(path):
    return bool(
        re.match(r"^(copying|licen[cs]e|notice|copyright)([-_.]|$)", path.name, re.I)
        or "/licenses/" in path.as_posix().lower()
        or path.name.lower().endswith("-notice.txt")
    )


def table(path, slot):
    """Use only the literal entries in the trusted local build's PyInstaller table."""
    entries = ast.literal_eval(path.read_text(encoding="utf-8"))[slot]
    rows = {}
    for key, source, kind in entries:
        if key in rows:
            raise ValueError(f"Duplicate entry in {path.name}: {key}")
        rows[key] = (source, kind)
    if not rows:
        raise ValueError(f"Empty build table: {path.name}")
    return rows


def file_map(work, files):
    sources = {}
    for target, (source, kind) in table(work / "COLLECT-00.toc", 0).items():
        name = ("" if kind == "EXECUTABLE" else "_internal/") + Path(target).as_posix()
        if name in sources or files.get(name) != digest(Path(source)):
            raise ValueError(f"Freeze and collected source disagree: {name}")
        sources[name] = Path(os.path.abspath(source))
    if files.keys() != sources.keys():
        raise ValueError("Incomplete COLLECT table for this bundle")
    return sources


def module_map(archive, work):
    [member] = [item for item in archive.toc if item.endswith(".pyz")]
    wanted = hashlib.sha256(archive.extract(member)).hexdigest()
    tables = [table(f.with_suffix(".toc"), 1) for f in sorted(work.glob("PYZ-*.pyz"))
              if digest(f) == wanted]
    if not tables or any(t != tables[0] for t in tables):
        raise ValueError("Missing or inconsistent source tables for embedded PYZ")
    rows = tables[0]
    if archive.open_embedded_archive(member).toc.keys() != rows.keys():
        raise ValueError("Embedded module inventory differs from PYZ table")
    return wanted, rows


def packages(roots):
    owners = {}
    packages = {}
    for root in roots:
        if not root.is_dir():
            raise ValueError(f"Missing package directory: {root.name}")
        seen = set()
        for dist in distributions(path=[str(root)]):
            name = normalized(dist.metadata["Name"])
            if name in seen:
                raise ValueError(f"Ambiguous distribution: {name}")
            seen.add(name)
            # A build overlay can contain a newer DiffeoForge than the packaging venv.
            if name in packages:
                if name == "diffeoforge":
                    continue
                raise ValueError(f"Shadowed distribution: {name}")
            packages[name] = dist
            for record in dist.files or []:
                source = Path(os.path.abspath(dist.locate_file(record)))
                owners.setdefault(source, {})[name] = record.hash
    return packages, owners


def check_record(location, expected, actual):
    if expected is None or expected.mode != "sha256":
        return False
    value = base64.urlsafe_b64encode(bytes.fromhex(actual)).decode().rstrip("=")
    if value != expected.value:
        raise ValueError(f"RECORD mismatch: {location.name}")
    return True


def component(name, dist, declared, files, modules, matches):
    # Distribution.files can silently omit deleted files on some Python versions.
    raw = dist.read_text("RECORD")
    if not raw:
        raise ValueError(f"Missing package file inventory: {name}")
    records = {}
    for filename, hash_value, _ in csv.reader(raw.splitlines()):
        item = PurePosixPath(filename)
        if item in records:
            raise ValueError(f"Duplicate RECORD path: {name}")
        records[item] = FileHash(hash_value) if hash_value else None
    [metadata] = [item for item in records if len(item.parts) == 2 and item.name == "METADATA"
                  and item.parent.name.endswith(".dist-info")]
    metadata_path = Path(dist.locate_file(metadata))
    meta_sha = digest(metadata_path)
    check_record(metadata_path, records[metadata], meta_sha)
    if declared and (dist.version != declared["version"]
                     or meta_sha != declared["metadata"]["sha256"]):
        raise ValueError(f"Declared metadata mismatch: {name}")
    notices = []
    root = Path(dist.locate_file("")).resolve()
    for item in sorted(records, key=str):
        if not notice(item) or item.suffix.lower() in {".py", ".pyc", ".pyd"}:
            continue
        path = Path(dist.locate_file(item))
        if not path.resolve().is_relative_to(root):
            raise ValueError(f"Notice outside package root: {name}")
        sha = digest(path)
        notices.append(dict(source=item.as_posix(), sha256=sha,
                            record_match=check_record(path, records[item], sha),
                            matching_bundle_files=sorted(matches.get(sha, []))))
    return dict(name=name, version=dist.version, metadata_sha256=meta_sha,
                declared=bool(declared), files=sorted(files), modules=sorted(modules),
                notice_candidates=notices)


def reconcile(freeze, dependencies, sources, archives, roots):
    declared = {normalized(row["name"]): row for row in dependencies["packages"]}
    if len(declared) != len(dependencies["packages"]):
        raise ValueError("Duplicate declared package")
    installed, owners = packages(roots)
    files = {f["path"]: f["sha256"] for f in freeze["bundle"]["files"]}
    matches = defaultdict(list)
    by_file, by_module = defaultdict(set), defaultdict(set)
    unassigned = {"files": [], "modules": []}
    runtime = Path(sys.base_prefix)
    missing_digest = []
    shared = {}
    for path, source in sources.items():
        matches[files[path]].append(path)
        if source in owners:
            if len(owners[source]) > 1:
                shared[path] = sorted(owners[source])
            for name, record in owners[source].items():
                if not check_record(source, record, files[path]):
                    missing_digest.append(path)
                by_file[name].add(path)
            continue
        elif path in freeze["entry_points"].values() or path.startswith(
                ("_internal/diffeoforge/", "_internal/third-party/")):
            name = "diffeoforge"
        elif source.is_relative_to(runtime) or path == "_internal/base_library.zip":
            name = "python-runtime"
        else:
            unassigned["files"].append(path)
            continue
        by_file[name].add(path)
    module_files = {}
    for _, entries in archives.values():
        for mod, (src, _) in entries.items():
            source = Path(os.path.abspath(src))
            if src == "-":
                unassigned["modules"].append(mod)
                continue
            if source not in module_files:
                module_files[source] = digest(source)
            if source in owners:
                if len(owners[source]) > 1:
                    shared[mod] = sorted(owners[source])
                for name, record in owners[source].items():
                    if not check_record(source, record, module_files[source]):
                        missing_digest.append(mod)
                    by_module[name].add(mod)
                continue
            elif mod == "diffeoforge" or mod.startswith("diffeoforge."):
                name = "diffeoforge"
            elif source.is_relative_to(runtime):
                name = "python-runtime"
            else:
                unassigned["modules"].append(mod)
                continue
            by_module[name].add(mod)

    observed = (set(by_file) | set(by_module)) - {"python-runtime"}
    components = []
    for name in sorted(observed | set(declared)):
        if name not in installed:
            raise ValueError(f"Missing packaging metadata: {name}")
        components.append(component(name, installed[name], declared.get(name), by_file[name],
                                    by_module[name], matches))
    return dict(
        release_authorized=False,
        source_commit=freeze["source"]["commit_sha"],
        bundle_files=len(files),
        embedded_archives={exe: dict(sha256=sha, modules=len(modules))
                           for exe, (sha, modules) in archives.items()},
        outside_sbom=sorted(observed - set(declared)),
        declared_without_direct_match=sorted(set(declared) - observed),
        without_source_text=[c["name"] for c in components if not c["notice_candidates"]],
        observed_without_exact_text=[
            c["name"] for c in components if c["name"] in observed and
            not any(n["matching_bundle_files"] for n in c["notice_candidates"])
        ],
        partially_matched_texts={
            c["name"]: sorted(n["source"] for n in c["notice_candidates"]
                              if not n["matching_bundle_files"])
            for c in components if c["name"] in observed
            and any(n["matching_bundle_files"] for n in c["notice_candidates"])
            and not all(n["matching_bundle_files"] for n in c["notice_candidates"])
        },
        runtime=dict(version=freeze["builder"]["python"],
                     files=sorted(by_file["python-runtime"]),
                     modules=sorted(by_module["python-runtime"])),
        unassigned={k: sorted(set(v)) for k, v in unassigned.items()},
        shared_records=shared,
        missing_record_digest=sorted(set(missing_digest)),
        bundled_notice_candidates={path: sha for path, sha in files.items() if notice(Path(path))},
        distributions=components,
    )


def run(args):
    from PyInstaller.archive.readers import CArchiveReader

    bundle = args.bundle
    evidence = args.evidence
    freeze = verify_desktop_freeze_evidence(bundle)
    if digest(bundle / "freeze-evidence.json") != args.freeze_sha256:
        raise ValueError("Bundle differs from expected freeze")
    dep = evidence / "freeze-dependency-metadata.json"
    verify_desktop_cyclonedx_sbom(
        evidence / "freeze-sbom.cdx.json", freeze_evidence_path=evidence / "freeze-evidence.json",
        dependency_evidence_path=dep, expected_freeze_evidence_sha256=args.freeze_sha256,
        expected_dependency_evidence_sha256=args.dependency_sha256,
        expected_sbom_sha256=args.sbom_sha256,
    )
    raw = dep.read_bytes()
    if hashlib.sha256(raw).hexdigest() != args.dependency_sha256:
        raise ValueError("Dependency evidence changed")
    files = {f["path"]: f["sha256"] for f in freeze["bundle"]["files"]}
    sources = file_map(args.work, files)
    archives = {name: module_map(CArchiveReader(str(bundle / name)), args.work)
                for name in freeze["entry_points"].values()}
    roots = [Path(sysconfig.get_path("purelib"))]
    if args.overlay:
        roots.insert(0, args.overlay)
    report = reconcile(freeze, json.loads(raw), sources, archives, roots)
    report["input_sha256"] = dict(freeze=args.freeze_sha256, dependencies=args.dependency_sha256,
                                  sbom=args.sbom_sha256)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("bundle", "evidence", "work"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--overlay", type=Path)
    for key in ("freeze", "dependency", "sbom"):
        parser.add_argument(f"--{key}-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = run(args)
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(report, stream, indent=2, sort_keys=True)
            stream.write("\n")
    except (OSError, ImportError, ValueError, RuntimeError, SyntaxError, IndexError,
            TypeError, KeyError, csv.Error) as error:
        print(f"Notice audit failed: {error}", file=sys.stderr)
        return 1
    print(f"Reconciled {len(report['distributions'])} distributions for technical review. "
          f"{len(report['outside_sbom'])} outside declared SBOM.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
