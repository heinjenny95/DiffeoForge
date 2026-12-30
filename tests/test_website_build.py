"""Regression checks for the two static website builds."""

import json
import re
import subprocess
import sys
from pathlib import Path

BUILD = Path(__file__).resolve().parents[1] / "website" / "build.py"


def run_build(output, *options):
    return subprocess.run(
        [sys.executable, str(BUILD), str(output), *options],
        capture_output=True,
        text=True,
    )


def test_default_site_uses_only_public_example_assets(tmp_path):
    out = tmp_path / "guide"
    result = run_build(out)
    assert result.returncode == 0, result.stderr
    page = (out / "index.html").read_text(encoding="utf-8")
    assert 'class="button pending"' in page and "disabled" in page
    assert "Coming with v1.0.0" in page
    assert "PUBLIC_REFERENCE_WALKTHROUGH.md" in page
    assert "DESKTOP_INSTALLATION.md" in page
    assert "data-scores=" not in page
    assert "tutorial.html" not in page
    assert not list(out.rglob("*.zip"))
    assert not list((out / "assets").glob("*.js"))
    ids = re.findall(r' id="([^"]+)"', page)
    assert len(set(ids)) == len(ids)
    assert [i for i in ids if i.startswith("panel")] == [f"panel{i}" for i in range(1, 6)]
    for target in re.findall(r'(?:src|href|poster)="([^"]+)"', page):
        if target.startswith("#"):
            assert target[1:] in ids
        elif target.startswith("https://github.com/heinjenny95/DiffeoForge/blob/main/"):
            path = target.split("/blob/main/", 1)[1].split("#", 1)[0]
            assert (BUILD.parents[1] / path).is_file(), path
        elif not target.startswith("https://"):
            assert (out / target).is_file()
    for image in (out / "assets").glob("first-use-*.png"):
        assert image.read_bytes() == (BUILD.parents[1] / "docs/images" / image.name).read_bytes()


def test_refuse_reusing_output_with_previous_content(tmp_path):
    sentinel = tmp_path / "index.html"
    sentinel.write_text("existing", encoding="utf-8")
    result = run_build(tmp_path)
    assert result.returncode != 0 and "new output directory" in result.stderr
    assert sentinel.read_text(encoding="utf-8") == "existing"


def test_reject_incomplete_external_tutorial_without_partial_output(tmp_path):
    out = tmp_path / "site"
    (tmp_path / "tutorial-body.html").write_text("wrong content", encoding="utf-8")
    (tmp_path / "example.json").write_text(
        json.dumps({"tutorial_sha256": "0" * 64}), encoding="utf-8"
    )
    result = run_build(out, "--example", str(tmp_path))
    assert result.returncode != 0 and "checksum mismatch" in result.stderr
    assert not out.exists()


def test_example_is_never_read_from_source_tree(tmp_path):
    out = tmp_path / "site"
    result = run_build(out, "--example", str(BUILD.parent))
    assert result.returncode != 0 and "outside the checkout" in result.stderr
    assert not out.exists()
