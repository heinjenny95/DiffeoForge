"""Saved scientific values are shared by the graph, table, inspector and export."""

import hashlib
import json
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_saved_axes_specimen_selection_and_review_reset(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop import results_explorer as module

    app = QApplication.instance() or QApplication([])
    csv = tmp_path / "scores.csv"
    csv.write_text("subject_label,PC1,PC2,PC3\na,1,2,3\nb,4,5,6\n")
    summary = tmp_path / "summary.json"
    summary.write_text(
        json.dumps({"explained_variance_ratio": [0.6, 0.3, 0.1], "sample_labels": ["a", "b"]})
    )
    monkeypatch.setattr(
        module,
        "verify_result_artifact",
        lambda _, key: {"pca-scores": csv, "pca-summary": summary}[key],
    )
    review = SimpleNamespace(
        pca_pending=False,
        run_directory=tmp_path,
        registration_qc=[SimpleNamespace(subject_name="b")],
    )
    view = module.ResultsExplorer()
    view.set_review(review)
    assert view.plot.rows == [[1, 2, 3], [4, 5, 6]]
    assert view.plot.axes == (0, 1)
    view.y_axis.setCurrentIndex(2)
    assert view.plot.axes == (0, 2)
    view.plot.selected.emit(1)
    assert view.table.currentRow() == 1 and view.inspect.isEnabled()
    requests = []
    view.inspect_requested.connect(lambda name, path: requests.append((name, path)))
    view.inspect.click()
    assert requests == [("b", tmp_path)]
    view.plot.grab()
    point = view.plot._points[1]
    hover = SimpleNamespace(position=lambda: point)
    view.plot.mouseMoveEvent(hover)
    assert view.plot.toolTip() == "b"
    review.pca_pending = True
    view.set_review(review)
    view.plot.mouseMoveEvent(hover)
    assert not view.plot.toolTip() and not view.plot._points
    assert not view.plot.rows and not view.inspect.isEnabled() and not view.export.isEnabled()
    view.close()
    app.processEvents()


def test_score_export_adds_csv_without_overwriting_an_implicit_destination(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QFileDialog

    from diffeoforge.desktop import results_explorer as module

    app = QApplication.instance() or QApplication([])
    run = tmp_path / "run"
    run.mkdir()
    scores = run / "scores.csv"
    data = b"subject_label,PC1\nsample,-1\n"
    scores.write_bytes(data)
    artifact = SimpleNamespace(
        path=scores, bytes=len(data), sha256=hashlib.sha256(data).hexdigest()
    )
    view = module.ResultsExplorer()
    view.review = SimpleNamespace(
        run_directory=run, artifacts=[artifact], artifact=lambda _key: artifact
    )
    view.export.setEnabled(True)
    monkeypatch.setattr(module, "verify_result_artifact", lambda *_args: scores)
    destination = tmp_path / "My scores"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *_args: (str(destination), "CSV (*.csv)")
    )
    try:
        view.export.click()
        target = destination.with_suffix(".csv")
        assert target.read_bytes() == data and not destination.exists()
        target.write_bytes(b"edited")
        view.export.click()
        assert "already exists" in view.status.text()
        assert target.read_bytes() == b"edited"
        assert not list(tmp_path.glob(".*.tmp"))
    finally:
        view.close()
        app.processEvents()


@pytest.mark.parametrize("clear", [False, True])
def test_score_export_stops_if_review_changes_during_file_dialog(tmp_path, monkeypatch, clear):
    from PySide6.QtWidgets import QApplication, QFileDialog

    from diffeoforge.desktop import results_explorer as module

    app = QApplication.instance() or QApplication([])
    view = module.ResultsExplorer()
    target = tmp_path / "Müller.csv"
    target.write_bytes(b"existing data")
    scores = tmp_path / "run" / "scores.csv"
    scores.parent.mkdir()
    data = b"subject_label,PC1\nsample,0\n"
    scores.write_bytes(data)
    artifact = SimpleNamespace(
        path=scores, bytes=len(data), sha256=hashlib.sha256(data).hexdigest()
    )
    view.review = SimpleNamespace(run_directory=tmp_path / "first")

    def select(*_args):
        view.review = None if clear else SimpleNamespace(
            run_directory=scores.parent, artifacts=[artifact], artifact=lambda _key: artifact
        )
        return str(target), "CSV (*.csv)"

    monkeypatch.setattr(module, "verify_result_artifact", lambda *_args: scores)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", select)
    try:
        view._export_scores()
        assert target.read_bytes() == b"existing data"
    finally:
        view.close()
        app.processEvents()


def test_single_axis_and_inconsistent_score_table(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop import results_explorer as module

    app = QApplication.instance() or QApplication([])
    scores, summary = tmp_path / "scores.csv", tmp_path / "pca.json"
    scores.write_text("subject_label,PC1\nsample,0\n")
    summary.write_text('{"sample_labels":["sample"],"explained_variance_ratio":[1]}')
    monkeypatch.setattr(
        module, "verify_result_artifact", lambda _, key: scores if key == "pca-scores" else summary
    )
    review = SimpleNamespace(pca_pending=False, registration_qc=[])
    view = module.ResultsExplorer()
    view.set_review(review)
    assert view.plot.axes == (0, 0) and not view.y_axis.isEnabled()
    scores.write_text("subject_label,PC1\nsample,nan\n")
    view.set_review(review)
    assert not view.plot.rows and "unavailable" in view.status.text()
    view.close()
    app.processEvents()


def test_saved_scores_preserve_apostrophe_labels_and_reject_ambiguous_rows(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from diffeoforge.desktop import results_explorer as module

    app = QApplication.instance() or QApplication([])
    scores, summary = tmp_path / "scores.csv", tmp_path / "pca.json"
    labels = ["-A.vtk", "'-A.vtk"]
    summary.write_text(json.dumps({
        "sample_labels": labels, "explained_variance_ratio": [1],
        "csv_text_encoding": "apostrophe-v2",
    }))
    monkeypatch.setattr(
        module, "verify_result_artifact", lambda _, key: scores if key == "pca-scores" else summary
    )
    review = SimpleNamespace(pca_pending=False, registration_qc=[])
    view = module.ResultsExplorer()
    try:
        scores.write_text("subject_label,PC1\n'-A.vtk,-1\n''-A.vtk,1\n")
        view.set_review(review)
        assert view.plot.labels == labels
        assert [view.table.item(i, 0).text() for i in range(2)] == labels
        scores.write_text("subject_label,PC1\n'-A.vtk,-1\n'-A.vtk,1\n")
        view.set_review(review)
        assert not view.plot.rows and not view.export.isEnabled()
    finally:
        view.close()
        app.processEvents()


def test_changed_endpoint_is_refused_before_rendering(tmp_path):
    from diffeoforge.desktop.axis_shape_view import checked_file

    path = tmp_path / "sample.vtk"
    path.write_bytes(b"same length")
    digest = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "bytes": path.stat().st_size}
    assert checked_file(tmp_path, path.name, digest) == path
    path.write_bytes(b"other bytes")
    with pytest.raises(ValueError, match="changed"):
        checked_file(tmp_path, path.name, digest)


@pytest.mark.parametrize(
    "ids,limits",
    [
        ([-1, 1, 2], [0, 1]),
        ([0.0, 1.0, 2.0], [0, 1]),
        ([0, 1, 3], [0, 1]),
        ([0, 1, 2], [2, 1]),
        ([0, 1, 2], [0, float("nan")]),
    ],
)
def test_maps_reject_invalid_display_binding(tmp_path, monkeypatch, ids, limits):
    import numpy as np

    from diffeoforge.analysis import pca_media_rendering as render
    from diffeoforge.desktop import axis_shape_view as view

    def record(path):
        return {
            "path": str(path),
            "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }

    mean = tmp_path / "mean-momenta.vtk"
    mean.write_bytes(b"geometry read by the test double")
    np.save(tmp_path / "proxy-source-vertex-ids.npy", ids)
    rendering = tmp_path / "rendering.json"
    rendering.write_text(json.dumps({"displacement_range": limits}))
    records = {p.name: record(p) for p in (rendering, tmp_path / "proxy-source-vertex-ids.npy")}
    monkeypatch.setattr(view, "read_axis_shapes", lambda *_: ([], None, 1.0, None))
    monkeypatch.setattr(render, "read_mesh", lambda _: object())
    monkeypatch.setattr(render, "points", lambda _: np.eye(3))
    with pytest.raises(ValueError, match="map scale|display vertex"):
        view.read_axis_maps(tmp_path, records, tmp_path, [record(mean)], 1, False)
