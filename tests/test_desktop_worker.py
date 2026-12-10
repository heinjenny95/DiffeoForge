import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_protocol_import_does_not_import_qt_or_numerical_engine() -> None:
    code = (
        "import sys; import diffeoforge.desktop.worker_protocol; "
        "assert 'PySide6' not in sys.modules; assert 'torch' not in sys.modules; "
        "assert 'numpy' not in sys.modules"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
