"""Mac package entrypoints retain their production worker dispatch contracts."""
import importlib.util
import json
import pickle
import plistlib
import runpy
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from diffeoforge._macos_version import mac_version

ROOT = Path(__file__).resolve().parents[1] / "distribution/macos"


@pytest.mark.parametrize("filename", [
    "build-package.py", "verify-downloaded-package.py", "reference-probe.py",
])
def test_qualification_rejects_stripped_assertions(filename):
    script = ROOT / filename
    compiled = compile(script.read_bytes(), str(script), "exec", optimize=1)
    with pytest.raises(RuntimeError, match="requires assertions"):
        exec(compiled, {"__name__": "probe", "__file__": str(script)})


def _qualification_script(filename):
    spec = importlib.util.spec_from_file_location("mac_probe", ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("host", ["x86_64", "arm64"])
def test_mac_bundle_matches_host_despite_rosetta(tmp_path, host, monkeypatch):
    checker = _qualification_script("build-package.py")
    identity = mac_version("1.0.0")
    (tmp_path / "Contents").mkdir()
    plist = tmp_path / "Contents/Info.plist"
    fields = dict(CFBundleIdentifier="org.diffeoforge.desktop", CFBundleExecutable="DiffeoForge",
                  CFBundleShortVersionString="1.0.0", CFBundleVersion="1.0.0",
                  LSMinimumSystemVersion="15.0")
    plist.write_bytes(plistlib.dumps(fields))
    binaries = {"python3.8": "x86_64"}
    checked = []

    def lipo(command, **kwargs):
        assert command[:2] == ["/usr/bin/lipo", "-archs"]
        checked.append(command[-1].name)
        return SimpleNamespace(stdout=binaries.get(command[-1].name, host))

    monkeypatch.setattr(checker, "run", lipo)
    checker.verify_bundle_identity(tmp_path, identity, host)
    assert len(set(checked)) == 6 and "python3.8" in checked
    for name in checked.copy():
        original = binaries.get(name, host)
        binaries[name] = "arm64" if original == "x86_64" else "x86_64"
        with pytest.raises(RuntimeError, match="architecture"):
            checker.verify_bundle_identity(tmp_path, identity, host)
        binaries[name] = original
    for key in fields:
        plist.write_bytes(plistlib.dumps({**fields, key: "stale"}))
        with pytest.raises(RuntimeError, match=key):
            checker.verify_bundle_identity(tmp_path, identity, host)


@pytest.mark.parametrize(("host", "label"), [
    ("x86_64", "Intel"), ("arm64", "AppleSilicon"),
])
def test_only_the_expected_local_mac_image_is_accepted(tmp_path, host, label, monkeypatch):
    builder = _qualification_script("build-package.py")
    verifier = _qualification_script("verify-downloaded-package.py")
    monkeypatch.setattr(verifier, "__version__", "1.0.0")
    commit = "a" * 40
    image = tmp_path / f"DiffeoForge-v1.0.0-macOS-{label}.dmg"
    image.write_bytes(b"fixture")
    native = dict(status="passed", private_inputs_used=False, source_commit=commit,
                  public_native_runs={key: dict(status="completed", return_code=0)
                                      for key in ("torch", "keops")},
                  host_architecture=host, native_architecture="x86_64")
    proof = dict(status="macos_test_package_verified", build_commit=commit,
                 application_feature_baseline=commit, version="1.0.0", host_architecture=host,
                 reference_architecture="x86_64", native_reference_probe=native,
                 package=dict(name=image.name, bytes=7, sha256=builder.digest(image)))

    def check(**updates):
        (tmp_path / "verification.json").write_text(json.dumps({**proof, **updates}))
        return verifier.verify_candidate(builder, tmp_path, commit, host)

    assert check() == (proof, image)
    for update in (dict(version="1.0.1"), dict(build_commit="b" * 40),
                   dict(host_architecture="unknown"), dict(reference_architecture="arm64")):
        with pytest.raises(ValueError, match="checkout"):
            check(**update)
    for update in (dict(status="failed"), dict(source_commit="c" * 40),
                   dict(public_native_runs={"torch": native["public_native_runs"]["torch"]}),
                   dict(private_inputs_used=True), dict(host_architecture="unknown")):
        with pytest.raises(ValueError, match="Native reference"):
            check(native_reference_probe={**native, **update})
    for update in (dict(name="../" + image.name), dict(bytes=7.0), dict(sha256="0" * 64)):
        with pytest.raises(ValueError, match="Mac image"):
            check(package={**proof["package"], **update})
    image.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Mac image"):
        check()
    with pytest.raises(ValueError, match="Unsupported"):
        builder.package_identity(mac_version("1.0.0"), "unknown")


@pytest.mark.parametrize("accepted, interrupted", [(False, False), (True, False), (True, True)])
def test_mac_live_cancel_requires_request_and_interruption(tmp_path, monkeypatch, accepted,
                                                         interrupted):
    checker = SimpleNamespace(reference_request=lambda *args: None)
    verifier = _qualification_script("verify-downloaded-package.py")
    calls = []

    class Controller:
        def __init__(self, request, worker_command):
            pass

        def request_cancel(self):
            calls.append("cancel")
            return accepted

        def run(self, event_callback):
            event_callback(SimpleNamespace(kind="progress"))
            return SimpleNamespace(interrupted=interrupted, stderr="",
                                   outcome="interrupted" if interrupted else "completed")

    monkeypatch.setattr(verifier, "ReferenceExecutionController", Controller)

    def probe():
        return verifier.live_cancellation(checker, ROOT.parents[1], tmp_path / "test", "x", "y")

    if not accepted:
        with pytest.raises(RuntimeError, match="rejected live cancellation"):
            probe()
    elif not interrupted:
        with pytest.raises(AssertionError, match="completed"):
            probe()
    else:
        assert probe()["cancelled_after_progress"] is True
    assert calls == ["cancel"]


@pytest.mark.parametrize(("version", "label", "short", "build"), [
    ("0.0.0.dev300", "v300", "0.0.300", "300"),
    ("1.0.0rc1", "v1.0.0rc1", "1.0.0", "1.0.0fc1"),
    ("1.0.0rc2", "v1.0.0rc2", "1.0.0", "1.0.0fc2"),
    ("1.12.3rc255", "v1.12.3rc255", "1.12.3", "1.12.3fc255"),
    ("1.0.0", "v1.0.0", "1.0.0", "1.0.0"),
    ("1.0.1", "v1.0.1", "1.0.1", "1.0.1"),
])
def test_mac_bundle_identity(version, label, short, build, tmp_path, monkeypatch):
    assert mac_version(version) == (label, short, build)
    # Execute the real spec with a stand-in for the shared native freezer.
    stub = tmp_path / "distribution/windows/DiffeoForge.spec"
    stub.parent.mkdir(parents=True)
    stub.write_text("bundle = object()\n", encoding="utf-8")
    package = tmp_path / "src/diffeoforge"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(f"__version__ = {version!r}", encoding="utf-8")
    (package / "_macos_version.py").write_bytes(
        (ROOT.parents[1] / "src/diffeoforge/_macos_version.py").read_bytes()
    )
    monkeypatch.setattr("diffeoforge.__version__", "9.9.9")
    monkeypatch.setenv("DIFFEOFORGE_BUILD_ENTRYPOINT_PLATFORM", "test")
    result = runpy.run_path(str(ROOT / "DiffeoForge.spec"), init_globals={
        "SPEC": str(tmp_path / "distribution/macos/DiffeoForge.spec"),
        "asset_directory": tmp_path,
        "BUNDLE": lambda _, **kw: SimpleNamespace(**kw),
        "mesh_bundle": {"install_mac_filters": lambda *_: None},
        "mesh_package": None,
    })["application"]
    assert result.version == build
    assert result.info_plist["CFBundleVersion"] == build
    assert result.info_plist["CFBundleShortVersionString"] == short


@pytest.mark.parametrize("version", [
    "300", "0.0.0.dev", "0.0.0.dev01", "1.0.0rc0", "1.0.0+local", "1.0", "1.0.０",
    "1.0.0rc256", "1.0.0rc01", "1.0.0rc１", "1.0.0fc1", "1.0.0rc1-r7",
])
def test_mac_package_rejects_ambiguous_labels(version):
    with pytest.raises(ValueError, match="Unsupported macOS"):
        mac_version(version)


@pytest.mark.parametrize(("host", "chip"), [("arm64", "AppleSilicon"), ("x86_64", "Intel")])
def test_r7_mac_package_and_bounded_production_check(host, chip):
    from diffeoforge.config import load_config, validate_schema
    from diffeoforge.reference_atlas_stop import validate_atlas_stop

    builder = _qualification_script("build-package.py")
    image, _ = builder.package_identity(mac_version("1.0.0rc1"), host)
    assert image == f"DiffeoForge-v1.0.0rc1-r7-macOS-{chip}.dmg"
    assert "-r7" not in builder.package_identity(mac_version("1.0.0rc2"), host)[0]
    fixture = load_config(ROOT.parents[1] / "examples/minimal-atlas.yaml")
    builder.production_fixture(fixture)
    validate_schema(fixture)
    validate_atlas_stop(fixture, subject_count=5)
    assert fixture["runtime"]["precision"] == "float64"
    assert fixture["model"]["deformation"]["use_rk2"] is True
    policy = fixture["project"]["atlas_stop"]
    assert policy["mode"] == "iteration_target" and policy["version"] == 3
    assert "unlimited_iterations" not in policy
    assert fixture["optimization"]["max_iterations"] == 2


@pytest.mark.parametrize("entry,module,method", [
    ("diffeoforge_desktop.py", "diffeoforge.desktop.app", "main"),
    ("diffeoforge_reference_worker.py", "diffeoforge.desktop.reference_worker_harness", "main"),
    ("diffeoforge_reference_preparation_worker.py",
     "diffeoforge.desktop.reference_preparation_worker_harness", "main"),
    ("diffeoforge_reference_execution_worker.py",
     "diffeoforge.desktop.reference_execution_worker", "_process_main"),
])
def test_frozen_mac_entrypoints_configure_then_use_the_correct_parent_protocol(
    monkeypatch, entry, module, method,
):
    calls = []
    bootstrap, target = ModuleType("macos_bootstrap"), ModuleType(module)
    bootstrap.configure_runtime_path = lambda: calls.append("configure")
    bootstrap.offer_compiler_setup = lambda: calls.append("prerequisites")
    setattr(target, method, lambda: calls.append("main"))
    monkeypatch.setitem(sys.modules, "macos_bootstrap", bootstrap)
    monkeypatch.setitem(sys.modules, module, target)
    monkeypatch.setattr(sys, "argv", [entry])
    try:
        runpy.run_path(str(ROOT / entry), run_name="__main__")
    except SystemExit as exit_event:
        assert exit_event.code is None
    expected = ["prerequisites"] if entry == "diffeoforge_desktop.py" else []
    assert calls == ["configure", *expected, "main"]


def test_frozen_mac_mesh_worker_forwards_filter_arguments(monkeypatch):
    bootstrap = ModuleType("macos_bootstrap")
    calls = []
    bootstrap.configure_runtime_path = lambda: calls.append("configure")
    worker = ModuleType("diffeoforge.mesh_filter_worker")
    worker.main = lambda argv: calls.append(argv)
    monkeypatch.setitem(sys.modules, "macos_bootstrap", bootstrap)
    monkeypatch.setitem(sys.modules, "diffeoforge.mesh_filter_worker", worker)
    args = ["distances", "source", "output"]
    monkeypatch.setattr(sys, "argv", ["worker", "--mesh-filter-worker", *args])
    with pytest.raises(SystemExit) as exit_event:
        runpy.run_path(str(ROOT / "diffeoforge_worker.py"), run_name="__main__")
    assert exit_event.value.code is None
    assert calls == ["configure", args]


def bootstrap():
    spec = importlib.util.spec_from_file_location(
        "mac_package_bootstrap", ROOT / "macos_bootstrap.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(("args", "responses", "commands"), [
    (["--smoke"], [], []),
    (["--version"], [], []),
    ([], [0, 0], ["xcode-select", "xcrun"]),
    ([], [1, 1], ["xcode-select", "osascript"]),
    ([], [1, 0, 0], ["xcode-select", "osascript", "xcode-select"]),
    ([], [0, 1, 0, 1, 0], ["xcode-select", "xcrun", "osascript", "xcode-select", "osascript"]),
])
def test_mac_compiler_setup_only_opens_with_consent(monkeypatch, args, responses, commands):
    module = bootstrap()
    calls = []

    def invoke(cmd, **kwargs):
        calls.append(cmd)
        return SimpleNamespace(returncode=responses[len(calls) - 1])

    monkeypatch.setattr(module.subprocess, "run", invoke)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", ["DiffeoForge", *args])
    module.offer_compiler_setup()
    assert [Path(cmd[0]).name for cmd in calls] == commands
    for i, cmd in enumerate(calls):
        if "--install" in cmd:
            assert calls[i - 1][0] == "/usr/bin/osascript" and responses[i - 1] == 0


def test_moved_mac_application_discovers_its_own_reference_environment(tmp_path, monkeypatch):
    contents = tmp_path / "Applications Käfer/DiffeoForge.app/Contents"
    executable = contents / "MacOS/DiffeoForge"
    executable.parent.mkdir(parents=True)
    executable.touch()
    native = contents / "Resources/ReferenceRuntime/bin"
    native.mkdir(parents=True)
    (native / "deformetrica").touch()
    module = bootstrap()
    module.sys = SimpleNamespace(platform="darwin", frozen=True, executable=str(executable))
    monkeypatch.setenv("PATH", "/original")
    module.configure_runtime_path()
    assert module.os.environ["PATH"].split(module.os.pathsep) == [str(native), "/original"]


@pytest.mark.parametrize("platform,frozen", [("win32", True), ("darwin", False)])
def test_mac_packaging_does_not_change_other_launch_environments(monkeypatch, platform, frozen):
    module = bootstrap()
    module.sys = SimpleNamespace(platform=platform, frozen=frozen)
    monkeypatch.setenv("PATH", "/original")
    module.configure_runtime_path()
    assert module.os.environ["PATH"] == "/original"


def test_mac_qualification_uses_the_real_native_launch_request_contract(tmp_path):
    spec = importlib.util.spec_from_file_location("mac_package_check", ROOT / "build-package.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    config = tmp_path / "atlas.yaml"
    config.write_text("native request contract fixture\n")
    request = module.reference_request(
        config, tmp_path / "new-run", tmp_path / "Runtime/bin/deformetrica", "new-run"
    )
    assert request.launcher_type == "native"
    assert request.launcher_engine is None and request.launcher_image is None
    assert request.destination == tmp_path / "new-run"


def test_mac_packaging_binds_runner_sha_and_clean_source(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("mac_package_check", ROOT / "build-package.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    commit = "a" * 40
    status = ""

    def read_git(command, **kwargs):
        assert kwargs["cwd"] == tmp_path
        return SimpleNamespace(stdout=commit + "\n" if command[1] == "rev-parse" else status)

    monkeypatch.setattr(module, "run", read_git)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    with pytest.raises(RuntimeError, match="GITHUB_SHA"):
        module.checked_source_commit(tmp_path)
    monkeypatch.setenv("GITHUB_SHA", "b" * 40)
    with pytest.raises(RuntimeError, match="GITHUB_SHA"):
        module.checked_source_commit(tmp_path)
    monkeypatch.setenv("GITHUB_SHA", commit)
    assert module.checked_source_commit(tmp_path) == commit
    status = " M src/diffeoforge/__init__.py\n"
    with pytest.raises(RuntimeError, match="clean source checkout"):
        module.checked_source_commit(tmp_path)


@pytest.mark.parametrize(("saved_iteration", "tampered", "error"), [
    (4, False, None),
    (2, False, "did not advance"),
    (4, True, "Output artifact integrity"),
])
def test_mac_open_ended_proof_requires_verified_post_limit_checkpoint(
    tmp_path, saved_iteration, tampered, error,
):
    from test_reference_morphospace_stopping import _retained_report

    from diffeoforge.runs import EXECUTION_CHECKPOINT_PATH, _inventory_outputs

    spec = importlib.util.spec_from_file_location(
        "mac_package_verify", ROOT / "verify-downloaded-package.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    run, evidence = _retained_report(
        tmp_path, interrupted=True, full_window=False, unlimited=True,
    )
    checkpoint = run / EXECUTION_CHECKPOINT_PATH
    checkpoint.write_bytes(pickle.dumps({"current_iteration": saved_iteration}))
    result_path = run / "result.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    (run / "output-inventory.json").unlink()
    result["outputs"] = _inventory_outputs(run)
    result_path.write_text(json.dumps(result), encoding="utf-8")
    if tampered:
        checkpoint.write_bytes(pickle.dumps({"current_iteration": saved_iteration + 1}))
    if error is None:
        assert module.verified_open_ended_checkpoint(run, evidence["policy"], 2) == saved_iteration
    else:
        with pytest.raises(AssertionError, match=error):
            module.verified_open_ended_checkpoint(run, evidence["policy"], 2)
