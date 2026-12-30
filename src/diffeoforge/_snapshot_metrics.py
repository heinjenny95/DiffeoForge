"""Post-fit calculations for an isolated, unreviewed full-cohort snapshot."""

from __future__ import annotations

from itertools import chain, islice

import numpy as np

from diffeoforge import atlas_surface_qc as qc
from diffeoforge._atlas_distance_metric import distance_matrix
from diffeoforge.analysis.pca import PCAUnavailableError
from diffeoforge.analysis.pca_artifacts import pca_float, write_pca_artifacts
from diffeoforge.analysis.shape_space import (
    _check_lddmm_memory,
    _momenta_pca_dimension_limit,
    lddmm_metric_momenta_pca,
)
from diffeoforge.config import ConfigurationError
from diffeoforge.mesh import read_vtk_polydata
from diffeoforge.mesh_quality import assess_triangle_mesh
from diffeoforge.reference_calibration_metrics import _surface_log_area_distortion
from diffeoforge.reference_pca import (
    _momenta_rows,
    _verify_momenta_csv,
    _write_csv_exclusive,
    _write_json_exclusive,
)
from diffeoforge.registration_screening import inspection_threshold
from diffeoforge.scientific_csv import csv_number_cell as number
from diffeoforge.scientific_csv import csv_text_cell as text


def _consistent_duplicate_distances(p, distances):
    """Identical momenta at shared controls represent exactly the same point.

    A batched matrix product can round identical dot products differently in
    its last columns. Use the first specimen's row and column for exact copies
    so both CSVs preserve ties, without grouping merely close measurements.
    """
    representatives = np.arange(len(p))
    for i in range(1, len(p)):
        for j in np.flatnonzero(distances[i, :i] == 0):
            if np.array_equal(p[i], p[j]):
                representatives[i] = representatives[j]
                break
    if np.all(representatives == np.arange(len(p))):
        return distances
    return distances[np.ix_(representatives, representatives)]


def morphospace(root, parameters, width, labels):
    p, q = parameters["momenta"], parameters["control_points"]
    samples, points = len(labels), len(q)
    _check_lddmm_memory(samples, points, _momenta_pca_dimension_limit(samples, points), bundle=True)
    _write_csv_exclusive(root / "parameters/momenta.csv", _momenta_rows(labels, p))
    _verify_momenta_csv(root, labels, p)
    _write_csv_exclusive(
        root / "parameters/control-points.csv",
        chain([["control_point", "x", "y", "z"]],
              ([str(i), *map(pca_float, row)] for i, row in enumerate(q))),
    )
    distances = distance_matrix(p, q, width)
    if distances.shape != (samples, samples) or not np.isfinite(distances).all():
        raise ConfigurationError("Invalid snapshot distance matrix")
    distances = _consistent_duplicate_distances(p, distances)
    columns = list(map(text, labels))
    matrix = [["subject", *columns]]
    nearest = [["subject", "nearest_neighbour", "distance", "tie_count"]]
    for i, row in enumerate(distances):
        matrix.append([columns[i], *map(number, row)])
        others = np.arange(samples) != i
        tied = np.flatnonzero(others & (row == row[others].min()))
        nearest.extend([columns[i], columns[j], number(row[j]), str(len(tied))] for j in tied)
    _write_csv_exclusive(root / "analysis/distances.csv", matrix)
    _write_csv_exclusive(root / "analysis/nearest-neighbours.csv", nearest)

    try:
        pca = lddmm_metric_momenta_pca(p, q, deformation_kernel_width=width, subject_labels=labels)
    except PCAUnavailableError:
        # A joint origin with zero momenta has no identifiable principal axes.
        # Do not silently downgrade an analysis failure to absent variation.
        if np.any(distances):
            raise
        return {"status": "unavailable_zero_variance", "total_variance": 0.0}
    artifacts = write_pca_artifacts(root, pca)
    return {
        "status": "computed", "method": pca.method, "artifacts": artifacts,
        "numerical_rank": pca.numerical_rank, "total_variance": pca.total_variance,
        "explained_variance": pca.explained_variance.tolist(),
        "explained_variance_ratio": pca.explained_variance_ratio.tolist(),
    }


def _local_measurements(root, index, diagonal, points, distances):
    """Reuse the exact atlas replicates for P99 and pointwise distances."""
    summary = qc._summarize(diagonal, *distances)
    local = np.empty((len(qc.SEEDS), 2, qc.SAMPLES, 4), dtype=np.float64)
    for i, repeat in enumerate(summary["repeats"]):
        for j, direction in enumerate(("target_to_reconstruction", "reconstruction_to_target")):
            d = distances[j][i]
            local[i, j, :, :3] = points[j][i]
            local[i, j, :, 3] = d
            repeat[direction + "_p99"] = float(np.quantile(d, 0.99, method="linear"))
            repeat[direction + "_mean"] = float(np.mean(d))
        for name in ("p99", "mean"):
            repeat[name] = max(repeat["target_to_reconstruction_" + name],
                               repeat["reconstruction_to_target_" + name])
    for name in ("p99", "mean", "target_to_reconstruction_p99", "reconstruction_to_target_p99"):
        summary[name] = max(r[name] for r in summary["repeats"])
    summary["p99_percent"] = 100.0 * (summary["p99"] / diagonal)
    summary["local"] = f"analysis/surface/{index:05d}.npy"
    if not np.isfinite(local).all() or np.any(local[..., 3] < 0):
        raise ConfigurationError("Invalid local surface measurements")
    with (root / summary["local"]).open("xb") as stream:
        np.save(stream, local, allow_pickle=False)
    return summary


def surface_metrics(root, template, subjects, atlas, reconstructions, residuals, cancelled):
    """Same mesh, area and sampling paths as atlas registration screening."""
    initial = read_vtk_polydata(template)
    area = []
    invalid = 0

    def assess(path):
        nonlocal invalid
        if cancelled():
            raise InterruptedError("Snapshot surface QC cancelled")
        mesh = read_vtk_polydata(path)
        quality = assess_triangle_mesh(mesh.vertices, mesh.triangles)
        invalid += (quality.zero_area_faces + quality.zero_length_edge_faces
                    + quality.undefined_angle_faces)
        area.append(_surface_log_area_distortion(initial, mesh))
        return mesh

    assess(atlas)
    (root / "analysis/surface").mkdir(parents=True)
    pairs = zip(subjects, reconstructions, residuals, strict=True)
    measured = []
    while batch := list(islice(pairs, qc._PAIRS_PER_BATCH)):
        diagonals, samples = [], []

        def requests(items=batch, sizes=diagonals, points=samples):
            surfaces = ((subject, assess(reconstructed)) for subject, reconstructed, _ in items)
            for request in qc._queries(surfaces, sizes):
                points.append(request[0])
                yield request

        distances = qc.independent_surface_distances(requests())
        if len(distances) != len(batch) * 2 or len(diagonals) != len(batch):
            raise ConfigurationError("Incomplete snapshot surface measurements")
        for i, (subject, _, residual) in enumerate(batch):
            span = slice(2*i, 2*i+2)
            result = _local_measurements(
                root, len(measured), diagonals[i], samples[span], distances[span],
            )
            measured.append(dict(subject=subject.name, native_residual=float(residual), **result))

    threshold = inspection_threshold(tuple(row["p95"] for row in measured))
    fields = ("native_residual", "target_diagonal", "p95", "p95_percent", "p99", "p99_percent",
              "mean", "target_to_reconstruction_p95", "reconstruction_to_target_p95",
              "target_to_reconstruction_p99", "reconstruction_to_target_p99")
    rows = [["subject", *fields, "prioritize_inspection", "local"]]
    for row in measured:
        row["prioritize_inspection"] = threshold is None or row["p95"] > threshold
        rows.append([text(row["subject"]), *(number(row[k]) for k in fields),
                     str(row["prioritize_inspection"]), row["local"]])
    _write_csv_exclusive(root / "analysis/surface-qc.csv", rows)
    result = {
        "protocol": qc.definition(), "priority_threshold": threshold,
        "invalid_face_count": invalid,
        "distortion_p95": float(np.quantile(np.concatenate(area), 0.95, method="linear")),
        "subjects": measured,
    }
    _write_json_exclusive(root / "analysis/surface-qc.json", result)
    return result
