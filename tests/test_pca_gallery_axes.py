"""Offline PCA galleries must display every offered selection at the saved scores."""

import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from diffeoforge.analysis.pca import principal_component_analysis
from diffeoforge.pca_media import _archive_gallery, _write_gallery


def _gallery(tmp_path, pca, max_columns=None):
    gallery = tmp_path / "PCA-Gallery"
    (gallery / "thumbnails").mkdir(parents=True)
    for index in range(len(pca.scores)):
        Image.new("RGB", (84, 72), "teal").save(gallery / f"thumbnails/{index + 1}.png")
    _write_gallery(gallery, [], [], pca, max_columns=max_columns)
    saved = json.loads((gallery / "mesh-pca.json").read_text(encoding="utf-8"))
    np.testing.assert_array_equal([row["scores"] for row in saved], pca.scores[:, :max_columns])
    return gallery


def _pca(subjects, limit=None):
    return principal_component_analysis(
        np.eye(subjects), n_components=limit, feature_space="synthetic shape"
    )


@pytest.mark.parametrize(("subjects", "limit", "choices"), [
    (2, None, ["0"]),
    (3, None, ["0,1"]),
    (4, None, ["0,1", "0,2", "1,2"]),
    (5, None, ["0,1", "0,2", "0,3", "1,2", "1,3", "2,3"]),
    (5, 1, ["0"]),
])
def test_axes_follow_saved_columns_including_a_capped_result(tmp_path, subjects, limit, choices):
    gallery = _gallery(tmp_path, _pca(subjects, limit))
    page = (gallery / "mesh-pca.html").read_text(encoding="utf-8")
    assert re.findall(r'<option value="([^"]*)"', page) == choices
    if limit == 1 or subjects == 2:
        assert "PC1" in page and "PC2" not in page


def test_presentation_export_options_stay_within_published_columns(tmp_path):
    gallery = _gallery(tmp_path, _pca(5), max_columns=3)
    page = (gallery / "mesh-pca.html").read_text(encoding="utf-8")
    assert re.findall(r'<option value="([^"]*)"', page) == ["0,1", "0,2", "1,2"]


def _rank_one():
    return principal_component_analysis(
        np.outer(np.arange(4.0), [1.0, 2.0, 3.0]), feature_space="synthetic shape"
    )


def test_rank_deficient_scores_preserved_without_magnifying_numerical_noise(tmp_path):
    pca = _rank_one()
    assert pca.numerical_rank == 1
    gallery = _gallery(tmp_path, pca)
    page = (gallery / "mesh-pca.html").read_text(encoding="utf-8")
    assert re.findall(r'<option value="([^"]*)"', page) == ["0"]
    assert "zero variance" in page and "PC2" in page and "PC3" in page


@pytest.mark.parametrize("count", [0, 2])
def test_no_usable_axis_explains_why_instead_of_showing_empty_plot(tmp_path, count):
    pca = SimpleNamespace(scores=np.zeros((3, count)), explained_variance_ratio=np.zeros(count))
    page = (_gallery(tmp_path, pca) / "mesh-pca.html").read_text(encoding="utf-8")
    assert "<option " not in page
    expected = "zero variance" if count else "No PCA scores"
    assert expected in page


def test_browser_loads_archived_galleries_offline_and_draws_every_selection(tmp_path):
    # A separate process keeps Chromium and its event loop out of the desktop tests.
    pages = []
    for i, pca in enumerate((_pca(2), _pca(3), _pca(4), _pca(5), _pca(5, 1), _rank_one())):
        root = tmp_path / str(i)
        gallery = _gallery(root, pca)
        _archive_gallery(gallery, root / "export.zip")
        with zipfile.ZipFile(root / "export.zip") as archive:
            archive.extractall(root / "unpacked")
        pages.append(root / "unpacked/PCA-Gallery/mesh-pca.html")
    subprocess.run(
        [sys.executable, __file__, *pages],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        check=True, timeout=90,
    )


def _browser_check(paths):
    from PySide6.QtCore import QEventLoop, QUrl
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PySide6.QtWidgets import QApplication

    errors = []

    class Page(QWebEnginePage):
        def javaScriptConsoleMessage(self, level, message, line, source):
            if level == self.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
                errors.append((message, line))

    app = QApplication([])
    profile = QWebEngineProfile(app)
    page = Page(profile)
    loop = QEventLoop()
    loaded = []
    results = []

    def done(value):
        results.append(value)
        loop.quit()

    def opened(ok):
        loaded.append(ok)
        if ok:
            page.runJavaScript(_RENDER_CHECK, done)
        else:
            loop.quit()

    page.loadFinished.connect(opened)
    for path, count in zip(paths, [1, 1, 3, 6, 1, 1], strict=True):
        page.load(QUrl.fromLocalFile(str(Path(path).resolve())))
        loop.exec()
        assert not errors, (path, errors)
        assert loaded[-1] and json.loads(results.pop()) == [True] * (count + 2), path
    page.deleteLater()
    app.processEvents()


_RENDER_CHECK = r"""
JSON.stringify((() => {
    const selector=document.getElementById('axes');
    const plot=document.getElementById('plot'), context=plot.getContext('2d');
    const choices=Array.from(selector.options, option=>option.value);
    return [null, ...choices, '98,99'].map(choice=>{
        if(choice!==null){
            selector.value=choice;
            selector.dispatchEvent(new Event('change'));
        }
        const rgba=context.getImageData(0,0,plot.width,plot.height).data;
        for(let i=0;i<rgba.length;i+=4){
            if(rgba[i]===0 && rgba[i+1]===128 && rgba[i+2]===128 && rgba[i+3]===255){
                const expected=choices.includes(choice)?choice:choices[0];
                const row=Math.floor(i/(plot.width*4));
                const placed=expected.includes(',') || Math.abs(row-plot.height/2)<50;
                return selector.value===expected && placed;
            }
        }
        return false;
    });
})())
"""


if __name__ == "__main__":
    _browser_check(sys.argv[1:])
