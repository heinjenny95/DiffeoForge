"""Legacy regional trials can resume. New guarded trials keep their no-resume policy."""

import os
import subprocess
import sys

import pytest
import yaml
from test_reference_finite_accepted_guard import config_fixture
from test_runs import abandon_prepared_run, write_run_config

from diffeoforge import runs
from diffeoforge.config import ConfigurationError


def _check_native_binding(tmp_path, adapter):
    # Deformetrica imports its estimator (and binds minimize) on first package
    # import, even when the caller only requested the singleton shape helper.
    # Run the real generated startup hook in a child because it can call os._exit.
    modules = tmp_path / "modules"
    for package in ("scipy", "deformetrica"):
        (modules / package).mkdir(parents=True, exist_ok=True)
    (modules / "scipy/__init__.py").write_text("", encoding="utf-8")
    (modules / "scipy/optimize.py").write_text(
        "from types import SimpleNamespace\n"
        "def minimize(x, *, message):\n"
        "    return SimpleNamespace(x=x, message=message)\n", encoding="utf-8"
    )
    (modules / "deformetrica/__init__.py").write_text(
        "from scipy.optimize import minimize\n", encoding="utf-8"
    )
    core = modules / "deformetrica/core"
    for package in ("models", "estimators", "model_tools/deformations"):
        (core / package).mkdir(parents=True, exist_ok=True)
    (core / "models/deterministic_atlas.py").write_text("initialize_momenta = None\n")
    (core / "estimators/gradient_ascent.py").write_text(
        """class GradientAscent:
    update = write = _dump_state_file = write_flow = None
""", encoding="utf-8"
    )
    (core / "model_tools/deformations/exponential.py").write_text(
        "class Exponential: write_flow = None\n", encoding="utf-8"
    )
    code = """
import logging
import sitecustomize
from deformetrica import minimize
logger = logging.getLogger("deformetrica.core.estimators.scipy_optimize")
logger.setLevel(logging.INFO)
logger.addHandler(logging.StreamHandler())
logger.info("State file loaded, it was at iteration", 2)
logger.warning("unchanged %s", "warning")
for message in ('converged', b'converged'):
    point = object()
    result = minimize(point, message=message)
    assert result.x is point
    assert result.message.decode('utf-8') == 'converged'
"""
    result = subprocess.run(
        [sys.executable, "-S", "-c", code], cwd=tmp_path, timeout=30,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(map(str, (adapter.parent, modules))),
             "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr.splitlines() == [
        "State file loaded, it was at iteration 2", "unchanged warning"
    ]


@pytest.mark.parametrize("warm", [False, True])
@pytest.mark.parametrize("mode", ["native_full_outputs", "compact_final_export"])
def test_legacy_regional_lbfgs_uses_one_compatible_binding_on_start_and_resume(
    tmp_path, warm, mode,
):
    config = config_fixture(tmp_path, warm=warm)
    config["output"]["checkpoint_mode"] = mode
    config["runtime"]["launcher"] = dict(type="native", executable="deformetrica")
    path = tmp_path / "atlas.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    source = runs.prepare_run(path, run_id="source")
    start = source / "engine/sitecustomize.py"
    original = start.read_bytes()
    abandon_prepared_run(source, checkpoint=b"synthetic-checkpoint")
    runs.recover_run(source, reason="test interruption", confirm_process_stopped=True)
    resumed = runs.prepare_resume_run(source, run_id="resumed")
    runs.verify_prepared_run(resumed)
    assert start.read_bytes() == original
    _check_native_binding(tmp_path, start)
    restart = resumed / "engine/sitecustomize.py"
    assert restart.read_bytes() == original
    assert original.count(b"def _df_message_compat(") == 1
    assert original.count(b"def _initialize(") == int(warm)
    _check_native_binding(tmp_path, restart)
    restart.write_bytes(original + b"\n# modified\n")
    with pytest.raises(ConfigurationError, match="checksum mismatch"):
        runs.verify_prepared_run(resumed)


def test_gradient_resume_does_not_import_scipy_adapter(tmp_path):
    source = runs.prepare_run(write_run_config(tmp_path), run_id="source")
    abandon_prepared_run(source, checkpoint=b"synthetic-checkpoint")
    runs.recover_run(source, reason="test interruption", confirm_process_stopped=True)
    resumed = runs.prepare_resume_run(source, run_id="resumed")
    for run in (source, resumed):
        assert b"_df_message_compat" not in (run / "engine/sitecustomize.py").read_bytes()
