"""Build the internal automatic NVIDIA/CPU installer from a verified desktop freeze.

Preserves the original desktop-only plan. Records its identity, the new packaging
sources and the embedded runtime separately. Never signs, runs or publishes Setup.
"""

import argparse
import json
import re
import subprocess
from pathlib import Path

from prepare_inputs import HERE, LICENSE, digest, verified

SETUP = HERE.parents[1] / "distribution/windows/DiffeoForge.iss"
SETUP_REVISION = "r6"
CUDA_LICENSE = "b9ee12782ca117b887588d99ae1b8c24deb59105e05417fe28ffbd7a55896dd1"


def read(path):
    return json.loads(path.read_bytes())


def check_freeze(plan):
    inputs = plan["inputs"]
    evidence = inputs["evidence"]
    bundle = Path(inputs["bundle"]["directory"])
    folder = Path(evidence["directory"])
    names = {
        "freeze-evidence": "freeze_evidence_sha256",
        "freeze-dependency-metadata": "dependency_evidence_sha256",
        "freeze-sbom.cdx": "sbom_sha256",
    }
    desktop_bytes = 0
    for name, field in names.items():
        key = evidence[field]
        verified(folder / f"{name}.json", key)
        if (folder / f"{name}.sha256").read_text().split()[0] != key:
            raise ValueError(f"Evidence checksum mismatch: {name}")
        for ext in ("json", "sha256"):
            desktop_bytes += (folder / f"{name}.{ext}").stat().st_size
    freeze = read(folder / "freeze-evidence.json")
    if (
        freeze["source"]["commit_sha"] != plan["source"]["commit_sha"]
        or freeze["runtime_packages"]["diffeoforge"] != plan["source"]["application_version"]
        or inputs["bundle"]["freeze_evidence_sha256"] != evidence["freeze_evidence_sha256"]
    ):
        raise ValueError("Desktop identity mismatch")
    files = set()
    for row in freeze["bundle"]["files"]:
        path = Path(row["path"])
        if path.anchor or ".." in path.parts or path in files:
            raise ValueError("Unexpected desktop file path")
        verified(bundle / path, row["sha256"])
        files.add(path)
    for name in ("freeze-evidence.json", "freeze-evidence.sha256"):
        verified(bundle / name, digest(folder / name))
        files.add(Path(name))
    for path in bundle.rglob("*"):
        if path.is_symlink() or path.resolve(strict=True) != path.absolute():
            raise ValueError(f"Linked desktop file: {path.name}")
        if path.is_file():
            relative = path.relative_to(bundle)
            if relative not in files:
                raise ValueError(f"Untracked desktop file: {relative}")
            desktop_bytes += path.stat().st_size
            files.remove(relative)
    if files:
        raise ValueError("Missing desktop files")
    return desktop_bytes


def compile_setup(args):
    plan = read(verified(args.plan, args.plan_sha256))
    verified(args.compiler, args.compiler_sha256)
    verified(args.archive, args.runtime_sha256)
    verified(args.license, LICENSE)
    verified(args.cuda_license, CUDA_LICENSE)
    inputs = plan["inputs"]
    desktop_license = verified(Path(inputs["license"]["path"]), inputs["license"]["sha256"])
    runtime_helper = SETUP.with_name("install-reference-runtime.ps1")
    desktop_bytes = check_freeze(plan) + sum(
        p.stat().st_size for p in (desktop_license, runtime_helper, args.license, args.cuda_license)
    )
    version = plan["source"]["application_version"]
    commit = plan["source"]["commit_sha"]
    if not re.fullmatch(r"[a-z0-9.]+", version) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid source identity")
    name = f"DiffeoForge-{version}-Windows-x64-Auto-with-Deformetrica-Setup-{SETUP_REVISION}"
    args.output.mkdir()
    terms = args.output.resolve() / "runtime-terms.txt"
    terms.write_text(
        args.license.read_text(encoding="utf-8-sig")
        + "\n\nOptional NVIDIA CUDA components\n\n"
        + args.cuda_license.read_text(encoding="utf-8-sig"),
        encoding="utf-8-sig",
    )
    defines = {
        "AppVersion": version,
        "SetupRevision": SETUP_REVISION,
        "DesktopPayloadBytes": desktop_bytes,
        "SourceCommit": commit,
        "BundleDir": inputs["bundle"]["directory"],
        "EvidenceDir": inputs["evidence"]["directory"],
        "LicenseFile": inputs["license"]["path"],
        "OutputDir": args.output.resolve(),
        "OutputBaseFilename": name,
        "ReferenceRuntimeArchive": args.archive.resolve(),
        "ReferenceRuntimeSha256": args.runtime_sha256,
        "ReferenceRuntimeLicenseFile": args.license.resolve(),
        "CudaLicenseFile": args.cuda_license.resolve(),
        "RuntimeTermsFile": terms,
    }
    command = [args.compiler.resolve(), "/Qp"]
    command.extend(f"/D{key}={value}" for key, value in defines.items())
    sources = [SETUP, runtime_helper, SETUP.with_name("install-gpu.py"),
               SETUP.with_name("warm-kernels.py"),
               terms, args.cuda_license, args.license]
    hashes = {p.name: digest(p) for p in sources}
    with (args.output / "compiler.log").open("xb") as log:
        subprocess.run(
            [*command, SETUP], check=True, stdout=log, stderr=subprocess.STDOUT, cwd=SETUP.parent
        )
    for path in sources:
        verified(path, hashes[path.name])
    exe = args.output / f"{name}.exe"
    sha = digest(exe)
    result = {
        "desktop": plan["source"],
        "setup_revision": SETUP_REVISION,
        "desktop_payload_bytes": desktop_bytes,
        "original_desktop_plan_sha256": args.plan_sha256,
        "compiler_sha256": args.compiler_sha256,
        "packaging": hashes,
        "runtime_sha256": args.runtime_sha256,
        "deformetrica_license_sha256": LICENSE,
        "filename": exe.name,
        "bytes": exe.stat().st_size,
        "sha256": sha,
        "scope": (f"Internal Windows Setup {SETUP_REVISION}, CPU plus optional CUDA. "
                  "Unsigned, pending laptop test."),
    }
    (args.output / "build.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (args.output / "SHA256SUMS.txt").write_text(f"{sha}  {exe.name}\n", encoding="utf-8")
    print(f"{sha}  {exe.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("plan", "compiler", "archive", "license", "cuda-license", "output"):
        parser.add_argument("--" + key, required=True, type=Path)
    for key in ("plan", "compiler", "runtime"):
        parser.add_argument(f"--{key}-sha256", required=True)
    compile_setup(parser.parse_args())
