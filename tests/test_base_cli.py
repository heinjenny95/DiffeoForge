"""Also run directly against the installed wheel, with no extras or test dependencies."""

import json
import os
import shutil
import subprocess
import sysconfig
from tempfile import TemporaryDirectory

from diffeoforge import __version__


def test_base_installation_cli() -> None:
    cli = shutil.which("diffeoforge", path=sysconfig.get_path("scripts"))
    assert cli is not None, "Missing diffeoforge console entry point"
    with TemporaryDirectory() as workspace:
        # Hide any host Docker installation so doctor gives a deterministic diagnosis.
        def run(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [cli, *args],
                cwd=workspace,
                env={**os.environ, "PATH": workspace, "PYTHONPATH": ""},
                text=True,
                capture_output=True,
                timeout=30,
            )

        help_result = run("--help")
        assert help_result.returncode == 0, help_result.stderr
        assert "usage: diffeoforge " in help_result.stdout
        version = run("--version")
        assert version.returncode == 0, version.stderr
        assert version.stdout.strip() == f"diffeoforge {__version__}"
        doctor = run("doctor", "--workspace", workspace, "--json")
        assert doctor.returncode == 1, doctor.stderr
        report = json.loads(doctor.stdout)
        assert report["status"] == "blocked"
        checks = {item["check_id"]: item["status"] for item in report["checks"]}
        assert checks["container_cli"] == "fail"


if __name__ == "__main__":
    test_base_installation_cli()
