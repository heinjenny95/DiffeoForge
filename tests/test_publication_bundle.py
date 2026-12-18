from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("numpy")

from test_reference_pca import _reference_run_with_pca  # noqa: E402

from diffeoforge.cli import main  # noqa: E402
from diffeoforge.publication_bundle import (  # noqa: E402
    PUBLICATION_CAPTIONS,
    PUBLICATION_INDEX,
    PUBLICATION_README,
    PublicationBundleError,
    verify_publication_bundle,
    write_publication_bundle,
)

FIXED_TIME = "2026-08-30T12:00:00+00:00"


def test_publication_bundle_packages_verified_open_artifacts(tmp_path: Path) -> None:
    run = _reference_run_with_pca(tmp_path, created_at=FIXED_TIME)

    artifact = write_publication_bundle(
        run,
        tmp_path / "publication",
        created_at=FIXED_TIME,
    )

    verified = verify_publication_bundle(artifact.directory)
    copied = verified.manifest["selection"]["copied_artifacts"]
    roles = {record["role"] for record in copied}
    keys = {record["source_key"] for record in copied}
    assert {"figures", "tables-and-evidence", "meshes"} <= roles
    assert {"estimated-template", "pca-scores", "pca-scree", "pca-score-plot"} <= keys
    assert not {"pca-mean-shape", "pc1-minus", "pc1-plus"} & keys
    assert not (artifact.directory / "reconstructions").exists()
    assert (artifact.directory / "scientific-report" / "scientific-report.html").is_file()
    assert (artifact.directory / PUBLICATION_INDEX).is_file()
    assert (artifact.directory / PUBLICATION_CAPTIONS).is_file()
    readme = (artifact.directory / PUBLICATION_README).read_text(encoding="utf-8")
    assert "not synthesized from endpoint meshes" in readme


def test_publication_bundle_detects_tampering_and_verify_cli(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    artifact = write_publication_bundle(
        _reference_run_with_pca(tmp_path, created_at=FIXED_TIME),
        tmp_path / "publication",
        created_at=FIXED_TIME,
    )
    assert main(["publication-verify", str(artifact.directory)]) == 0
    assert "Publication bundle verified" in capsys.readouterr().out

    index = artifact.directory / PUBLICATION_INDEX
    index.write_bytes(index.read_bytes() + b"\n")
    with pytest.raises(PublicationBundleError, match="artifact changed"):
        verify_publication_bundle(artifact.directory)
