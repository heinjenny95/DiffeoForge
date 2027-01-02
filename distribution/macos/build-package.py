"""Build, relocate and qualify the Mac test package on a native Mac runner."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

from diffeoforge import __version__
from diffeoforge._macos_version import mac_version
from diffeoforge.config import load_config
from diffeoforge.desktop.mesh_filter_evidence import run_mesh_filter_probe
from diffeoforge.desktop.reference_execution_controller import ReferenceExecutionController
from diffeoforge.desktop.reference_prelaunch import DesktopReferenceLaunchRequest
from diffeoforge.reference_atlas_stop import ITERATION_TARGET, independent_policy
from diffeoforge.reference_final_export_recovery import checkpoint_iteration
from diffeoforge.reference_production import PROFILE
from diffeoforge.runs import EXECUTION_CHECKPOINT_PATH, execute_run, prepare_resume_run, prepare_run

if not __debug__:
    raise RuntimeError("Mac qualification requires assertions. Disable -O and PYTHONOPTIMIZE.")


def package_identity(identity, host):
    """Derive the only supported image name from the local checkout and runner."""
    label = identity.label
    if label == "v1.0.0rc1":
        label += "-r7"
    architecture = {"arm64": "AppleSilicon", "x86_64": "Intel"}.get(host)
    if architecture is None:
        raise ValueError(f"Unsupported macOS host architecture {host!r}")
    return f"DiffeoForge-{label}-macOS-{architecture}.dmg", f"DiffeoForge {label} {architecture}"


def check_native_proof(proof, commit, host):
    if (proof["source_commit"] != commit or proof["status"] != "passed"
            or proof["private_inputs_used"] is not False or proof["host_architecture"] != host
            or proof["native_architecture"] != "x86_64"):
        raise ValueError("Native reference proof does not match the public Mac build")
    for kernel in ("torch", "keops"):
        result = proof["public_native_runs"].get(kernel, {})
        if (result.get("status") != "completed" or type(result.get("return_code")) is not int
                or result["return_code"] != 0):
            raise ValueError(f"Native reference proof lacks a completed {kernel} run")

MACHO_MAGICS = {b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe",
                b"\xbe\xba\xfe\xca", b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca"}


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def run(command, **kwargs):
    return subprocess.run([str(value) for value in command], check=True, **kwargs)


def checked_source_commit(repository):
    """Return the exact clean checkout identity expected by the runner."""
    commit = run(["git", "rev-parse", "HEAD"], cwd=repository,
                 capture_output=True, text=True).stdout.strip()
    runner_commit = os.environ.get("GITHUB_SHA")
    if (
        (runner_commit is not None and runner_commit != commit)
        or (os.environ.get("GITHUB_ACTIONS") == "true" and runner_commit is None)
    ):
        raise RuntimeError("The checked-out source does not match GITHUB_SHA")
    status = run(["git", "status", "--porcelain", "--untracked-files=all"],
                 cwd=repository, capture_output=True, text=True).stdout
    if status:
        raise RuntimeError("Mac packaging and verification require a clean source checkout")
    return commit


def inventory(root):
    return {p.relative_to(root).as_posix(): {"bytes": p.stat().st_size, "sha256": digest(p)}
            for p in sorted(root.rglob("*")) if p.is_file() and not p.is_symlink()}


def verify_bundle_identity(application, identity, host):
    """Rosetta can launch Intel-only binaries on an arm64 runner."""
    contents = application / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    expected = {
        "CFBundleIdentifier": "org.diffeoforge.desktop",
        "CFBundleExecutable": "DiffeoForge",
        "CFBundleShortVersionString": identity.short,
        "CFBundleVersion": identity.build,
        "LSMinimumSystemVersion": "15.0",
    }
    for key, value in expected.items():
        if info.get(key) != value:
            raise RuntimeError(f"Mac bundle {key} differs from the package identity")
    binaries = {
        contents / "MacOS" / name: host
        for name in (
            "DiffeoForge", "DiffeoForgeWorker", "DiffeoForgeReferenceWorker",
            "DiffeoForgeReferencePreparationWorker", "DiffeoForgeReferenceExecutionWorker",
        )
    }
    binaries[contents / "Resources/ReferenceRuntime/bin/python3.8"] = "x86_64"
    for path, required in binaries.items():
        archs = run(["/usr/bin/lipo", "-archs", path], capture_output=True, text=True)
        if required not in archs.stdout.split():
            raise RuntimeError(f"Mac binary {path.name} lacks the {required} architecture")


def verify_app_icon(repository, application):
    contents = application / "Contents"
    source = repository / "src/diffeoforge/desktop/assets/app-icon.icns"
    name = plistlib.loads((contents / "Info.plist").read_bytes()).get("CFBundleIconFile")
    if name != source.name:
        raise RuntimeError("The Mac application does not advertise the DiffeoForge icon")
    bundled = contents / "Resources" / name
    checksum = digest(source)
    if not bundled.is_file() or digest(bundled) != checksum:
        raise RuntimeError("The Mac application icon differs from the source asset")
    return {"name": name, "sha256": checksum}


def mesh_filter_check(application, env):
    return run_mesh_filter_probe(application / "Contents/MacOS/DiffeoForgeWorker", env=env)


def reference_request(path, destination, native, identifier):
    return DesktopReferenceLaunchRequest(
        request_id=identifier, config_path=path.resolve(), destination=destination.resolve(),
        run_id=identifier, expected_config_sha256=digest(path), launcher_type="native",
        launcher_executable=str(native), launcher_engine=None, launcher_image=None,
    )


def production_fixture(config):
    """Exercise the current CPU solver on public meshes with a bounded target."""
    config["runtime"].update(
        production_profile=PROFILE, precision="float64", kernel_backend="keops"
    )
    config["model"]["deformation"]["use_rk2"] = True
    config["project"]["atlas_stop"] = independent_policy(ITERATION_TARGET)
    config["optimization"].update(max_iterations=2, save_every_n_iterations=1)


def reference_check(repository, root, native, worker):
    """Production frozen worker, normal export, checkpoint successor and cancellation."""
    meshes = root / "Example Käfer/meshes"
    shutil.copytree(repository / "examples/synthetic/meshes", meshes)
    base = load_config(repository / "examples/minimal-atlas.yaml")
    base["input"].update(directory=str(meshes), template=str(meshes / "template.vtk"))
    base["output"]["directory"] = str(root / "runs")
    base["runtime"].update(threads=1, launcher={"type": "native", "executable": str(native)})
    results = {}
    for name, kernel, cap in (("worker-keops", "keops", 100), ("varifold", "keops", 100),
                              ("checkpoint", "keops", 2), ("production", "keops", 2)):
        config = json.loads(json.dumps(base))
        config["runtime"]["kernel_backend"] = kernel
        config["optimization"].update(max_iterations=cap, save_every_n_iterations=1)
        if name == "varifold":
            config["model"]["attachment"]["type"] = "varifold"
        if name == "production":
            production_fixture(config)
        path = root / f"{name}.yaml"
        path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
        destination = root / "runs" / name
        if name in ("worker-keops", "production"):
            request = reference_request(path, destination, native, name)
            request.verify_launch_inputs()
            result = ReferenceExecutionController(request, worker_command=(str(worker),)).run()
            assert result.completed and result.exit_code == 0, (result.outcome, result.stderr)
            key = "production_worker" if name == "worker-keops" else "production_f64_worker"
            results[key] = dict(outcome=result.outcome, exit_code=result.exit_code)
        else:
            prepared = prepare_run(path, run_id=name)
            if execute_run(prepared) != 0:
                raise RuntimeError(f"Mac qualification failed during {name}")
        saved = json.loads((destination / "result.json").read_text())
        assert saved["status"] == "completed" and saved["return_code"] == 0
        results[name] = {"status": saved["status"], "return_code": saved["return_code"]}
        if name == "production":
            effective = json.loads((destination / "manifest.json").read_text())["effective_config"]
            assert effective["runtime"]["production_profile"] == PROFILE
            assert effective["runtime"]["precision"] == "float64"
            assert effective["runtime"]["kernel_backend"] == "keops"
            assert effective["model"]["deformation"]["use_rk2"] is True
            assert effective["project"]["atlas_stop"] == config["project"]["atlas_stop"]
            iteration = checkpoint_iteration(destination / EXECUTION_CHECKPOINT_PATH)
            assert iteration == cap, iteration
            results[name].update(profile=PROFILE, precision="float64", rk2=True, kernel=kernel,
                                 iteration=iteration, policy=effective["project"]["atlas_stop"])
    parent = root / "runs/checkpoint"
    before = inventory(parent)
    continued = prepare_resume_run(parent, run_id="checkpoint-plus300", additional_iterations=300)
    if execute_run(continued) != 0:
        raise RuntimeError("Mac qualification failed during continuation")
    successor = json.loads((continued / "manifest.json").read_text())
    assert successor["effective_config"]["optimization"]["max_iterations"] == 302
    assert inventory(parent) == before
    results["checkpoint_continuation"] = {"cap": 302, "source_unchanged": True}
    # A queued safe cancellation must stop without creating a scientific run.
    path = root / "worker-keops.yaml"
    request = reference_request(path, root / "runs/cancelled", native, "cancelled")
    controller = ReferenceExecutionController(request, worker_command=(str(worker),))
    if not controller.request_cancel():
        raise RuntimeError("The controller rejected queued cancellation")
    cancelled = controller.run()
    assert cancelled.outcome == "stopped_before_prepare" and not request.destination.exists()
    results["safe_cancellation"] = cancelled.outcome
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("native_root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    assert platform.system() == "Darwin"
    identity = mac_version(__version__)
    package_name, volume_name = package_identity(identity, platform.machine())
    repository = Path(__file__).resolve().parents[2]
    build_commit = checked_source_commit(repository)
    native_root = args.native_root.resolve()
    proof = json.loads((native_root / "mac-reference-probe.json").read_text())
    check_native_proof(proof, build_commit, platform.machine())
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", MPLBACKEND="Agg", OMP_NUM_THREADS="1")
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", root / "dist",
         "--workpath", root / "work", repository / "distribution/macos/DiffeoForge.spec"], env=env)
    app = root / "dist/DiffeoForge.app"
    contents = app / "Contents"
    native_prefix = contents / "Resources/ReferenceRuntime"
    shutil.copytree(native_root / "python", native_prefix, symlinks=True)
    # A relocated check must not silently use its original interpreter/libraries
    # or already-compiled kernels from the native setup phase.
    (native_root / "python").rename(native_root / "python-build-prefix-retained")
    fresh_home = root / "Qualification Home"
    fresh_home.mkdir()
    os.environ["HOME"] = str(fresh_home)
    os.environ["MPLCONFIGDIR"] = str(fresh_home / "matplotlib")
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(HOME=str(fresh_home), MPLCONFIGDIR=str(fresh_home / "matplotlib"),
               PYTHONDONTWRITEBYTECODE="1")
    native = native_prefix / "bin/deformetrica"
    executable = contents / "MacOS/DiffeoForge"
    worker = contents / "MacOS/DiffeoForgeReferenceExecutionWorker"
    assert native.is_file() and worker.is_file()
    # Ad-hoc signing is explicit; no Developer ID or notarization is claimed.
    signed = []
    for path in sorted(native_prefix.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as stream:
                magic = stream.read(4)
            if magic in MACHO_MAGICS:
                run(["codesign", "--force", "--sign", "-", path], capture_output=True)
                signed.append(str(path.relative_to(app)))
    run(["codesign", "--force", "--deep", "--sign", "-", app], capture_output=True)
    run(["codesign", "--verify", "--deep", "--strict", app], capture_output=True)
    verify_bundle_identity(app, identity, platform.machine())
    reported_version = run([executable, "--version"], env=env, capture_output=True,
                           text=True).stdout.split()[-1]
    assert reported_version == __version__
    icon = verify_app_icon(repository, app)
    run([executable, "--smoke"], env=env)
    run([executable, "--smoke-media"], env=env)
    before = inventory(app)
    mesh_probe = mesh_filter_check(app, env)
    checks = reference_check(repository, root / "qualification", native, worker)
    assert inventory(app) == before, "Using the app modified signed application files"
    # Construct a normal Cocoa window too; offscreen-only success is insufficient.
    cocoa = dict(env)
    cocoa.pop("QT_QPA_PLATFORM", None)
    run([executable, "--smoke"], env=cocoa)
    run(["codesign", "--verify", "--deep", "--strict", app], capture_output=True)
    staging = root / "DMG"
    staging.mkdir()
    shutil.move(str(app), staging / app.name)
    app = staging / app.name
    (staging / "Applications").symlink_to("/Applications")
    shutil.copyfile(repository / "distribution/macos/README-macOS.txt", staging / "README.txt")
    license_path = (app / "Contents/Resources/ReferenceRuntime/lib/python3.8/site-packages"
                    / "deformetrica-4.3.0.dist-info/LICENSE.txt")
    if digest(license_path) != "1f5feae769411dee522b7830c3fb307947455d1ca327dde544931b92d6cc8c7c":
        raise RuntimeError("The bundled Deformetrica license has changed")
    shutil.copyfile(license_path, staging / "Deformetrica-LICENSE.txt")
    shutil.copyfile(repository / "LICENSE", staging / "DiffeoForge-LICENSE.txt")
    shutil.copytree(repository / "examples/synthetic", staging / "Example/synthetic")
    example = load_config(repository / "examples/minimal-atlas.yaml")
    example["runtime"]["launcher"]["executable"] = (
        "/Applications/DiffeoForge.app/Contents/Resources/ReferenceRuntime/bin/deformetrica"
    )
    example["runtime"]["threads"] = 1
    (staging / "Example/atlas.yaml").write_text(yaml.safe_dump(example, sort_keys=False))
    output = root / "delivery"
    output.mkdir()
    package = output / package_name
    run(["hdiutil", "create", "-volname", volume_name, "-srcfolder",
         staging, "-ov", "-format", "UDZO", package], capture_output=True)
    run(["hdiutil", "verify", package], capture_output=True)
    # Mount, copy out of the image into a second path and run the actual copied app.
    attached = run(["hdiutil", "attach", "-readonly", "-nobrowse", "-plist", package],
                   capture_output=True)
    mounted = plistlib.loads(attached.stdout)
    mount = next(Path(row["mount-point"]) for row in mounted["system-entities"]
                 if row.get("mount-point"))
    installed = root / "Clean Install Käfer/DiffeoForge.app"
    try:
        installed.parent.mkdir()
        run(["ditto", mount / "DiffeoForge.app", installed])
    finally:
        run(["hdiutil", "detach", mount], capture_output=True)
    verify_bundle_identity(installed, identity, platform.machine())
    run([installed / "Contents/MacOS/DiffeoForge", "--smoke"], env=cocoa)
    installed_mesh_probe = mesh_filter_check(installed, cocoa)
    if installed_mesh_probe != mesh_probe:
        raise RuntimeError("The installed Mac mesh worker differs from the signed build")
    run([installed / "Contents/Resources/ReferenceRuntime/bin/deformetrica", "--help"],
        capture_output=True, env=env)
    assert inventory(installed) == inventory(app)
    assert verify_app_icon(repository, installed) == icon
    run(["codesign", "--verify", "--deep", "--strict", installed], capture_output=True)
    package_hash = digest(package)
    (output / (package.name + ".sha256")).write_text(f"{package_hash}  {package.name}\n")
    evidence = dict(status="macos_test_package_verified", version=__version__,
                    application_feature_baseline=build_commit,
                    build_commit=build_commit,
                    host_architecture=platform.machine(), reference_architecture="x86_64",
                    native_reference_probe=proof, checks=checks, cocoa_smoke=True,
                    mesh_filter_probe=mesh_probe, installed_mesh_filter_probe=installed_mesh_probe,
                    application_icon=icon,
                    relocated_installed_copy_verified=True, application_inventory_unchanged=True,
                    native_macho_files_signed=len(signed), signature="ad-hoc", notarized=False,
                    colleague_interactive_acceptance=False, gpu_or_modern_engine_claim=False,
                    package={"name": package.name, "bytes": package.stat().st_size,
                             "sha256": package_hash}, application_files=inventory(app))
    (output / "verification.json").write_text(json.dumps(evidence, indent=2))
    shutil.copyfile(repository / "distribution/macos/README-macOS.txt", output / "README.txt")
    print(json.dumps({key: value for key, value in evidence.items()
                      if key != "application_files"}), flush=True)


if __name__ == "__main__":
    main()
