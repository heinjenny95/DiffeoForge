"""Display selection must keep the original specimen indices and bound extra reads."""

import numpy as np
import pytest
from test_shape_descriptor import cube

from diffeoforge.atlas_preview_selection import select_subjects


def _no_read(index):
    pytest.fail(f"Unexpected geometry read for subject {index}")


def _row(index, extents=(1, 1, 1), cells=12, size=640):
    return dict(
        role="subject",
        staged_path=f"input/subject-{index}.vtk",
        geometry=dict(bytes=size, cells=cells, bounding_box_extents=extents),
    )


@pytest.mark.parametrize("count", range(5))
def test_small_cohorts_keep_every_subject_without_parsing(count):
    rows = [_row(i) for i in range(count)]
    assert select_subjects(rows, _no_read) == (tuple(range(count)), "All specimens")


def test_surface_contrast_retains_a_local_difference_despite_matching_bounds():
    vertices, faces = cube()
    centers = vertices[faces].mean(axis=1)
    subdivided = np.asarray(
        [
            [face[j], face[(j + 1) % 3], len(vertices) + i]
            for i, face in enumerate(faces)
            for j in range(3)
        ]
    )
    indented = vertices.copy()
    indented[6] = [0.2, 0.3, 0.1]
    meshes = [
        (vertices, faces),
        (vertices * 500 + [2, 3, 4], faces[::-1, ::-1]),
        (np.vstack((vertices, centers)), subdivided),
        (vertices * 2, faces),
        (vertices * [3, 1, 1], faces),
        (vertices * [1, 3, 1], faces),
        (indented, faces),
    ]
    rows = [_row(i, np.ptp(v, axis=0).tolist(), len(f)) for i, (v, f) in enumerate(meshes)]
    calls = []

    def read(index):
        calls.append(index)
        return meshes[index]

    indices, reason = select_subjects(rows, read)
    assert calls == list(range(len(meshes)))
    assert len(indices) == 4 and indices[1:] == (4, 5, 6)
    assert indices[0] in (0, 2)  # Only one cube, regardless of scale or tessellation.
    assert "aligned surface shapes" in reason
    assert select_subjects(rows, meshes.__getitem__) == (indices, reason)


def test_identical_shapes_favor_native_order():
    vertices, faces = cube()
    rows = [_row(i) for i in range(7)]
    indices, reason = select_subjects(rows, lambda i: (vertices * (i + 1), faces))
    assert indices == (0, 1, 2, 3)
    assert "atlas order" in reason


@pytest.mark.parametrize(
    "count,size,cells",
    [
        (129, 640, 12),  # Subject count.
        (8, 9 * 1024 * 1024, 12),  # Total bytes.
        (8, 640, 150_000),  # Total triangles.
        (8, None, 12),  # Unknown read cost.
    ],
)
def test_expensive_cohorts_use_scale_free_proportions_before_reading(count, size, cells):
    extents = [(s, s, s) for s in range(1, count - 2)] + [(3, 1, 1), (1, 3, 1), (1, 1, 3)]
    rows = [_row(i, box, cells, size) for i, box in enumerate(extents)]
    indices, reason = select_subjects(rows, _no_read)
    assert indices == (0, count - 3, count - 2, count - 1)
    assert "bounding-box proportions" in reason


def test_one_oversized_mesh_at_the_end_skips_the_entire_surface_pass():
    rows = [_row(i) for i in range(5)] + [_row(5, (1, 1, 2), cells=200_001)]
    indices, reason = select_subjects(rows, _no_read)
    assert indices == (0, 1, 2, 5)
    assert "bounding-box proportions" in reason


def test_partial_surface_pass_falls_back_for_the_whole_cohort():
    rows = [_row(i) for i in range(6)] + [_row(6, (1, 1, 2))]

    def read(index):
        if index == 0:
            return cube()
        if index == 1:
            raise FileNotFoundError
        pytest.fail("A failed read should stop the optional surface pass")

    indices, reason = select_subjects(rows, read)
    assert indices == (0, 1, 2, 6)
    assert "bounding-box proportions" in reason


def test_cancellation_stops_selection():
    def cancel(index):
        raise InterruptedError

    with pytest.raises(InterruptedError):
        select_subjects([_row(i) for i in range(6)], cancel)


@pytest.mark.parametrize("box", [None, (1, 2), (0, 0, 0), (1, 2, np.inf), (1, -2, 1)])
def test_invalid_proportions_explain_native_order_fallback(box):
    rows = [_row(i) for i in range(6)] + [_row(6, box, size=None)]
    indices, reason = select_subjects(rows, _no_read)
    assert indices == (0, 1, 2, 3)
    assert "unavailable" in reason
