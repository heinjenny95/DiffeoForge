from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
import pytest

from diffeoforge.analysis.landmarks import LANDMARK_COLUMNS, write_landmark_csv
from diffeoforge.analysis.mesh_scaling import MeshScalingMode, mesh_scale_metrics
from diffeoforge.analysis.procrustes import SimilarityTransform
from diffeoforge.config import ConfigurationError
from diffeoforge.input_preflight import inspect_mesh_input_cohort
from diffeoforge.mesh import read_vtk_polydata, sha256_file, write_vtk_polydata
from diffeoforge.preprocessing import (
    prepare_landmark_aligned_inputs,
    preview_landmark_alignment,
)

ROOT = Path(__file__).parents[1]
MESH_DIRECTORY = ROOT / "examples" / "synthetic" / "meshes"


def _write_landmarks(path: Path) -> Path:
    meshes = [MESH_DIRECTORY / "template.vtk", *sorted(MESH_DIRECTORY.glob("subject-*.vtk"))]
    indices = (0, 40, 80)
    labels = ("anterior", "dorsal", "posterior")
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(LANDMARK_COLUMNS)
        for mesh in meshes:
            points = read_vtk_polydata(mesh).vertices
            for label, point_index in zip(labels, indices, strict=True):
                writer.writerow((mesh.name, label, *points[point_index]))
    return path


def test_windows_staging_inherits_parent_permissions(monkeypatch, tmp_path: Path) -> None:
    from diffeoforge import preprocessing

    monkeypatch.setattr(preprocessing.sys, "platform", "win32")
    original_mkdir = Path.mkdir
    calls = []

    def checked_mkdir(path, mode=0o777, parents=False, exist_ok=False):
        calls.append((path, mode, parents, exist_ok))
        return original_mkdir(path, mode=mode, parents=parents, exist_ok=exist_ok)

    def forbidden_private_temp(*args, **kwargs):
        raise AssertionError("Windows project staging must not install tempfile's private ACL")

    monkeypatch.setattr(Path, "mkdir", checked_mkdir)
    monkeypatch.setattr(preprocessing.tempfile, "mkdtemp", forbidden_private_temp)
    result = preprocessing._create_alignment_staging_directory(tmp_path)
    assert result.parent == tmp_path
    assert result.name.startswith(".aligning-")
    assert calls == [(result, 0o777, False, False)]
    (result / "raw").mkdir()
    (result / "raw" / "probe.txt").write_text("working copy", encoding="utf-8")


def test_windows_staging_collision_never_reuses_existing_path(monkeypatch, tmp_path: Path) -> None:
    from types import SimpleNamespace

    from diffeoforge import preprocessing

    occupied = tmp_path / ".aligning-collision"
    occupied.mkdir()
    sentinel = occupied / "keep.txt"
    sentinel.write_text("preserve", encoding="utf-8")
    names = iter(("collision", "fresh"))
    monkeypatch.setattr(preprocessing.sys, "platform", "win32")
    monkeypatch.setattr(preprocessing, "uuid4", lambda: SimpleNamespace(hex=next(names)))
    result = preprocessing._create_alignment_staging_directory(tmp_path)
    assert result == tmp_path / ".aligning-fresh"
    assert sentinel.read_text(encoding="utf-8") == "preserve"


def test_windows_staging_collision_retries_are_bounded(monkeypatch, tmp_path: Path) -> None:
    from types import SimpleNamespace

    from diffeoforge import preprocessing

    occupied = tmp_path / ".aligning-collision"
    occupied.mkdir()
    monkeypatch.setattr(preprocessing.sys, "platform", "win32")
    monkeypatch.setattr(preprocessing, "uuid4", lambda: SimpleNamespace(hex="collision"))
    with pytest.raises(FileExistsError, match="unique alignment staging"):
        preprocessing._create_alignment_staging_directory(tmp_path)
    assert list(tmp_path.iterdir()) == [occupied]


def test_windows_staging_preserves_real_access_denial(monkeypatch, tmp_path: Path) -> None:
    from diffeoforge import preprocessing

    monkeypatch.setattr(preprocessing.sys, "platform", "win32")
    calls = []

    def denied(path, **kwargs):
        calls.append(path)
        raise PermissionError("project is read-only")

    monkeypatch.setattr(Path, "mkdir", denied)
    with pytest.raises(PermissionError, match="project is read-only"):
        preprocessing._create_alignment_staging_directory(tmp_path)
    assert len(calls) == 1
    assert list(tmp_path.iterdir()) == []


def test_non_windows_staging_keeps_private_tempfile_policy(monkeypatch, tmp_path: Path) -> None:
    from diffeoforge import preprocessing

    calls = []

    def private_temp(**kwargs):
        calls.append(kwargs)
        return str(tmp_path / ".aligning-private")

    monkeypatch.setattr(preprocessing.sys, "platform", "linux")
    monkeypatch.setattr(preprocessing.tempfile, "mkdtemp", private_temp)
    assert preprocessing._create_alignment_staging_directory(tmp_path) == (
        tmp_path / ".aligning-private"
    )
    assert calls == [{"prefix": ".aligning-", "dir": tmp_path}]


def test_procrustes_preprocessing_is_engine_independent_and_preserves_raw_meshes(
    tmp_path: Path,
) -> None:
    sources = (MESH_DIRECTORY / "template.vtk", *sorted(MESH_DIRECTORY.glob("subject-*.vtk")))
    hashes_before = {path: sha256_file(path) for path in sources}
    landmarks = _write_landmarks(tmp_path / "landmarks.csv")

    result = prepare_landmark_aligned_inputs(
        MESH_DIRECTORY,
        project_directory=tmp_path / "project",
        landmarks_file=landmarks,
    )

    assert result.template.name == "template.vtk"
    assert len(result.subjects) == 5
    assert result.directory.name == f"aligned-{result.fingerprint[:16]}"
    assert result.evidence.is_file()
    assert {path: sha256_file(path) for path in sources} == hashes_before
    evidence = json.loads(result.evidence.read_text(encoding="utf-8"))
    assert evidence["method"] == "generalized_procrustes"
    assert evidence["converged"] is True
    assert evidence["landmark_labels"] == ["anterior", "dorsal", "posterior"]
    assert len(evidence["meshes"]) == 6
    assert all(
        Path(result.directory / item["aligned_path"]).is_file()
        for item in evidence["meshes"]
    )
    assert all(
        Path(result.directory / item["raw_copy_path"]).read_bytes()
        == (MESH_DIRECTORY / item["source_filename"]).read_bytes()
        for item in evidence["meshes"]
    )

    aligned_surface_sizes = []
    for mesh in (result.template, *result.subjects):
        geometry = read_vtk_polydata(mesh)
        aligned_surface_sizes.append(
            mesh_scale_metrics(
                geometry.vertices, geometry.triangles
            ).area_weighted_rms_radius
        )
    assert np.allclose(aligned_surface_sizes, 1.0, rtol=1e-11, atol=1e-11)
    assert evidence["settings"]["scaling_mode"] == (
        MeshScalingMode.PAMS_AREA_WEIGHTED.value
    )
    sensitivity_path = result.directory / "scaling-sensitivity.csv"
    assert sensitivity_path.is_file()
    assert evidence["scaling_sensitivity"]["computed_without_atlas_reruns"] is True
    assert evidence["scaling_sensitivity"]["csv_sha256"] == sha256_file(
        sensitivity_path
    )


def test_area_weighted_pams_after_large_translation(tmp_path: Path) -> None:
    # This regular tetrahedron has surface RMS radius 1. Both the offsets and
    # the landmark centroids are exact in float64, leaving only local roundoff.
    unit = np.array([[1, 1, 1], [-1, -1, 1], [-1, 1, -1], [1, -1, -1]], dtype=float)
    faces = ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3))
    vertices = np.stack((unit, unit + 1e8, 2 * unit + 1e8))
    names = ("template.vtk", "a.vtk", "b.vtk")
    paths = tuple(
        write_vtk_polydata(tmp_path / name, points, faces)
        for name, points in zip(names, vertices, strict=True)
    )
    hashes = tuple(sha256_file(path) for path in paths)
    landmarks = write_landmark_csv(
        tmp_path / "landmarks.csv", names, ("a", "b", "c", "d"), vertices
    )

    mode = MeshScalingMode.PAMS_AREA_WEIGHTED
    report = inspect_mesh_input_cohort(paths, landmark_csv=landmarks, scaling_mode=mode)
    assert report.ready
    preview = preview_landmark_alignment(
        tmp_path, landmarks_file=landmarks, scaling_mode=mode,
        source_metadata=report.metadata, source_scale_metrics=report.mesh_scale_metrics,
    )
    cohort = prepare_landmark_aligned_inputs(
        tmp_path, landmarks_file=landmarks, project_directory=tmp_path / "project",
        scaling_mode=mode, approved_preview=preview,
    )

    radii = [metric.area_weighted_rms_radius for metric in report.mesh_scale_metrics]
    np.testing.assert_allclose(radii, [1, 1, 2], rtol=1e-12)
    scales = [transform.scale for transform in preview.alignment.transforms]
    np.testing.assert_allclose(scales, [1, 1, 0.5], rtol=1e-12)
    evidence = json.loads(cohort.evidence.read_bytes())
    assert evidence["landmark_source_sha256"] == report.landmark_sha256 == sha256_file(landmarks)
    for path, digest, record in zip(paths, hashes, evidence["meshes"], strict=True):
        assert record["source_filename"] == path.name
        assert sha256_file(path) == record["source_sha256"] == digest
        assert sha256_file(cohort.raw_directory / path.name) == record["raw_copy_sha256"] == digest
        aligned = read_vtk_polydata(cohort.directory / record["aligned_path"])
        assert aligned.triangles == faces
        np.testing.assert_allclose(aligned.vertices, unit, rtol=0, atol=1e-12)


@pytest.fixture
def tetrahedra(tmp_path: Path) -> Path:
    """Same outward-facing tetrahedron in three frames, one left-handed."""
    vertices = np.array([[0., 0., 0.], [1., 0., 0.], [0., 2., 0.], [0., 0., 3.]])
    triangles = ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3))
    rotated = vertices @ np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]]) + [4, 2, -1]
    with (tmp_path / "landmarks.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(LANDMARK_COLUMNS)
        for name, points, faces in (
            ("template.vtk", vertices, triangles),
            ("rotated.vtk", rotated, triangles),
            ("mirror.vtk", vertices * [-1, 1, 1], [(a, c, b) for a, b, c in triangles]),
        ):
            write_vtk_polydata(tmp_path / name, points, faces)
            for index, point in enumerate(points):
                writer.writerow((name, f"LM{index}", *point))
    return tmp_path


def test_nearly_singular_rotation_is_rejected_before_export() -> None:
    with pytest.raises(ValueError, match="orthogonal"):
        SimilarityTransform(centroid=np.zeros(3), scale=1.0, rotation=np.diag([1., 1., 1e-14]))


@pytest.mark.parametrize("allow_reflection", [False, True])
def test_alignment_preserves_surface_orientation(tetrahedra: Path, allow_reflection: bool) -> None:
    landmarks = tetrahedra / "landmarks.csv"
    originals = {path: path.read_bytes() for path in tetrahedra.glob("*.vtk")}
    project = tetrahedra / "project"
    cohort = prepare_landmark_aligned_inputs(
        tetrahedra, project_directory=project, landmarks_file=landmarks,
        allow_reflection=allow_reflection,
    )
    template = read_vtk_polydata(cohort.template)
    reference = np.asarray(template.vertices)[np.asarray(template.triangles)]
    for path in (cohort.template, *cohort.subjects):
        source = tetrahedra / path.name
        assert source.read_bytes() == (cohort.raw_directory / path.name).read_bytes() == (
            originals[source]
        )
        aligned = read_vtk_polydata(path)
        faces = np.asarray(aligned.vertices)[np.asarray(aligned.triangles)]
        # Positive signed volume for this closed, outward-oriented mesh.
        assert np.linalg.det(faces).sum() / 6 > 0
        if not allow_reflection or path.name != "mirror.vtk":
            assert aligned.triangles == read_vtk_polydata(source).triangles
        else:
            assert np.allclose(faces, reference, atol=1e-12, rtol=0)
            # Squared Current distance with a unit-width Gaussian on face centers.
            pair = np.concatenate((faces, reference))
            centers = pair.mean(axis=1)
            normals = np.cross(pair[:, 1] - pair[:, 0], pair[:, 2] - pair[:, 0]) / 2
            normals[len(faces):] *= -1
            distances = np.sum((centers[:, None] - centers[None, :]) ** 2, axis=2)
            assert np.sum(np.exp(-distances) * (normals @ normals.T)) == pytest.approx(
                0.0, abs=1e-12
            )
    assert prepare_landmark_aligned_inputs(
        tetrahedra, project_directory=project, landmarks_file=landmarks,
        allow_reflection=allow_reflection,
    ) == cohort


def test_old_reflection_publication_and_preview_are_not_reused(
    tetrahedra: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tetrahedra / "project"
    landmarks = tetrahedra / "landmarks.csv"

    def old_writer(path, vertices, triangles, *, title, reverse_winding=False):
        return write_vtk_polydata(path, vertices, triangles, title=title)

    # Recreate the old fingerprint and inverted output, including matching file hashes.
    with monkeypatch.context() as legacy:
        legacy.setattr("diffeoforge.preprocessing.REFLECTION_WINDING", None)
        legacy.setattr("diffeoforge.preprocessing.write_vtk_polydata", old_writer)
        preview = preview_landmark_alignment(
            tetrahedra, landmarks_file=landmarks, allow_reflection=True
        )
        old = prepare_landmark_aligned_inputs(
            tetrahedra, project_directory=project, landmarks_file=landmarks, allow_reflection=True
        )
    evidence = json.loads(old.evidence.read_bytes())
    evidence.pop("reflection_winding", None)
    old.evidence.write_text(json.dumps(evidence), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="preview"):
        prepare_landmark_aligned_inputs(
            tetrahedra, project_directory=project, landmarks_file=landmarks, allow_reflection=True,
            approved_preview=preview, expected_fingerprint=preview.fingerprint,
        )
    rebuilt = prepare_landmark_aligned_inputs(
        tetrahedra, project_directory=project, landmarks_file=landmarks, allow_reflection=True
    )
    assert rebuilt.fingerprint != old.fingerprint
    assert rebuilt.directory != old.directory
    assert json.loads(old.evidence.read_bytes()) == evidence
    mirrored = read_vtk_polydata(rebuilt.aligned_directory / "mirror.vtk")
    assert mirrored.triangles == read_vtk_polydata(rebuilt.template).triangles


def test_approved_preview_rejects_malformed_cached_reflection_settings(tetrahedra: Path) -> None:
    project = tetrahedra / "project"
    landmarks = tetrahedra / "landmarks.csv"
    preview = preview_landmark_alignment(tetrahedra, landmarks_file=landmarks)
    cohort = prepare_landmark_aligned_inputs(
        tetrahedra, project_directory=project, landmarks_file=landmarks, approved_preview=preview
    )
    evidence = json.loads(cohort.evidence.read_bytes())
    evidence["settings"] = None
    cohort.evidence.write_text(json.dumps(evidence), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="settings"):
        prepare_landmark_aligned_inputs(
            tetrahedra, project_directory=project, landmarks_file=landmarks,
            approved_preview=preview,
        )


def test_procrustes_preview_is_read_only_and_binds_later_publication(
    tmp_path: Path,
) -> None:
    landmarks = _write_landmarks(tmp_path / "landmarks.csv")
    project = tmp_path / "project"
    sources = (MESH_DIRECTORY / "template.vtk", *sorted(MESH_DIRECTORY.glob("subject-*.vtk")))
    before = {path: sha256_file(path) for path in (*sources, landmarks)}

    preview = preview_landmark_alignment(
        MESH_DIRECTORY,
        landmarks_file=landmarks,
    )

    assert preview.alignment.converged is True
    assert preview.landmark_labels == ("anterior", "dorsal", "posterior")
    assert len(preview.subjects) == 5
    assert len(preview.fingerprint) == 64
    assert not project.exists()
    assert {path: sha256_file(path) for path in (*sources, landmarks)} == before

    result = prepare_landmark_aligned_inputs(
        MESH_DIRECTORY,
        project_directory=project,
        landmarks_file=landmarks,
        expected_fingerprint=preview.fingerprint,
    )
    assert result.fingerprint == preview.fingerprint


def test_published_pams_and_legacy_landmark_scaling_are_distinct(
    tmp_path: Path,
) -> None:
    landmarks = _write_landmarks(tmp_path / "landmarks.csv")
    pams = preview_landmark_alignment(
        MESH_DIRECTORY,
        landmarks_file=landmarks,
        scaling_mode=MeshScalingMode.PAMS_VERTEX_CENTROID,
        target_size=1000.0,
    )
    legacy = preview_landmark_alignment(
        MESH_DIRECTORY,
        landmarks_file=landmarks,
        scaling_mode=MeshScalingMode.LANDMARK_CENTROID_LEGACY,
        target_size=1.0,
    )

    assert np.allclose(pams.post_vertex_centroid_sizes, 1000.0, rtol=1e-12)
    assert max(legacy.post_vertex_centroid_sizes) - min(
        legacy.post_vertex_centroid_sizes
    ) > 0.01
    assert pams.fingerprint != legacy.fingerprint


def test_procrustes_preview_reuses_verified_preflight_metadata(
    monkeypatch,
    tmp_path: Path,
) -> None:
    from diffeoforge import preprocessing

    landmarks = _write_landmarks(tmp_path / "landmarks.csv")
    first = preview_landmark_alignment(MESH_DIRECTORY, landmarks_file=landmarks)

    def unexpected_surface_parse(_path: Path) -> None:
        raise AssertionError("cached GPA preview reparsed a full-resolution surface")

    monkeypatch.setattr(preprocessing, "read_surface_mesh", unexpected_surface_parse)
    cached = preview_landmark_alignment(
        MESH_DIRECTORY,
        landmarks_file=landmarks,
        source_metadata=first.source_metadata,
        source_scale_metrics=first.mesh_scale_metrics,
    )

    assert cached.fingerprint == first.fingerprint
    assert np.allclose(cached.alignment.mean_shape, first.alignment.mean_shape)


def test_preparation_reuses_approved_preview_without_recomputing_gpa(
    monkeypatch,
    tmp_path: Path,
) -> None:
    from diffeoforge import preprocessing

    landmarks = _write_landmarks(tmp_path / "landmarks.csv")
    preview = preview_landmark_alignment(MESH_DIRECTORY, landmarks_file=landmarks)

    def unexpected_preview(*_args, **_kwargs) -> None:
        raise AssertionError("approved GPA was recomputed during project preparation")

    monkeypatch.setattr(
        preprocessing,
        "preview_landmark_alignment",
        unexpected_preview,
    )
    result = prepare_landmark_aligned_inputs(
        MESH_DIRECTORY,
        project_directory=tmp_path / "project",
        landmarks_file=landmarks,
        expected_fingerprint=preview.fingerprint,
        approved_preview=preview,
    )

    assert result.fingerprint == preview.fingerprint


def test_procrustes_publication_rejects_changed_approved_preview(
    tmp_path: Path,
) -> None:
    landmarks = _write_landmarks(tmp_path / "landmarks.csv")
    preview = preview_landmark_alignment(MESH_DIRECTORY, landmarks_file=landmarks)
    rows = landmarks.read_text(encoding="utf-8").splitlines()
    final = rows[-1].split(",")
    final[2] = str(float(final[2]) + 0.001)
    rows[-1] = ",".join(final)
    landmarks.write_text("\n".join(rows) + "\n", encoding="utf-8")
    project = tmp_path / "project"

    with pytest.raises(ConfigurationError, match="approved preview"):
        prepare_landmark_aligned_inputs(
            MESH_DIRECTORY,
            project_directory=project,
            landmarks_file=landmarks,
            expected_fingerprint=preview.fingerprint,
        )

    assert not project.exists()


def test_procrustes_publication_rejects_source_drift_during_copy_preparation(
    monkeypatch,
    tmp_path: Path,
) -> None:
    landmarks = _write_landmarks(tmp_path / "landmarks.csv")
    project = tmp_path / "project"
    from diffeoforge import preprocessing

    original_write = preprocessing.write_vtk_polydata
    changed = False

    def write_then_change_landmarks(*args, **kwargs) -> None:
        nonlocal changed
        original_write(*args, **kwargs)
        if not changed:
            changed = True
            with landmarks.open("a", encoding="utf-8", newline="") as handle:
                handle.write("\n")

    monkeypatch.setattr(preprocessing, "write_vtk_polydata", write_then_change_landmarks)

    with pytest.raises(ConfigurationError, match="changed while the aligned copies"):
        prepare_landmark_aligned_inputs(
            MESH_DIRECTORY,
            project_directory=project,
            landmarks_file=landmarks,
        )

    preprocessing_root = project / "preprocessing"
    assert list(preprocessing_root.glob("aligned-*")) == []
    assert list(preprocessing_root.glob(".aligning-*")) == []


def test_identical_preprocessing_request_reuses_verified_content_addressed_cohort(
    tmp_path: Path,
) -> None:
    landmarks = _write_landmarks(tmp_path / "landmarks.csv")
    first = prepare_landmark_aligned_inputs(
        MESH_DIRECTORY,
        project_directory=tmp_path / "project",
        landmarks_file=landmarks,
    )
    evidence_before = first.evidence.read_bytes()

    second = prepare_landmark_aligned_inputs(
        MESH_DIRECTORY,
        project_directory=tmp_path / "project",
        landmarks_file=landmarks,
    )

    assert second == first
    assert second.evidence.read_bytes() == evidence_before
    assert list((tmp_path / "project" / "preprocessing").glob(".aligning-*")) == []


def test_existing_preprocessing_rejects_tampered_scaling_sensitivity(
    tmp_path: Path,
) -> None:
    landmarks = _write_landmarks(tmp_path / "landmarks.csv")
    first = prepare_landmark_aligned_inputs(
        MESH_DIRECTORY,
        project_directory=tmp_path / "project",
        landmarks_file=landmarks,
    )
    sensitivity = first.directory / "scaling-sensitivity.csv"
    sensitivity.write_text(
        sensitivity.read_text(encoding="utf-8") + "tampered\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigurationError, match="scaling-sensitivity"):
        prepare_landmark_aligned_inputs(
            MESH_DIRECTORY,
            project_directory=tmp_path / "project",
            landmarks_file=landmarks,
        )
