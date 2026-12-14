"""Synthetic local control geometry. No optimizer or user data."""

import numpy as np
import pytest
from test_reconstruction_material_lineage import chain as chain
from test_reconstruction_material_lineage import evidence

from diffeoforge import pilot_probe_sites, regional_joint_surface
from diffeoforge.pilot_adaptive_fit import WIDE_PROBES
from diffeoforge.reconstruction_feedback import ReconstructionMaterialUnavailable


def patches():
    xy = np.linspace(-.75, .75, 16)
    patch = np.asarray([[x, y, 0.] for x in xy for y in xy])
    cells = [i * len(xy) + j for i in range(len(xy) - 1) for j in range(len(xy) - 1)]
    faces = np.array([[i, i + 1, i + 16] for i in cells] +
                     [[i + 1, i + 17, i + 16] for i in cells])
    centres = [[-4., 0., 0.], [0., 0., 0.], [4., 0., 0.], [0., -4., 0.]]
    target = np.vstack([patch + pt for pt in centres])
    faces = np.vstack([faces + i * len(patch) for i in range(len(centres))])
    red = {f"R{i}": dict(center=c, radius=1.2) for i, c in enumerate(centres[:3])}
    fixed = dict(G3=dict(center=centres[-1], radius=1.2, purpose="fixed"))
    points = np.column_stack((np.linspace(-5., 5., 64), np.zeros((64, 2))))
    return target + [0., 0., .3], faces, target, faces, red, fixed, ["R0", "R2"], points, 1.


@pytest.mark.parametrize("joint", [True, False])
def test_denser_control_variant_covers_both_sides_of_each_unresolved_patch(joint):
    args = patches()
    v, f, tv, tf, red, fixed, unresolved, points, width = args
    sparse, _, _ = regional_joint_surface.control_additions(
        v, f, tv, tf, [*red.values(), *fixed.values()], [red[k] for k in unresolved],
        points, width, 2000)
    new, spacing, receipt = pilot_probe_sites.additions(
        *args, joint=joint, material=None, evaluation=None)
    assert receipt["version"] == WIDE_PROBES
    assert spacing == .2 and len(new) > 2 * len(sparse)
    assert len(np.unique(np.vstack((points, new)), axis=0)) == len(points) + len(new)
    assert (np.abs(new[:, 0]) > 3).all() and (new[:, 1] > -1).all()
    counts = receipt["added_sites_by_mark_including_shared"]
    assert set(counts) == {"R0", "R2"}
    for key in unresolved:
        rows = new[abs(new[:, 0] - red[key]["center"][0]) < 1]
        assert len(rows) == counts[key] and len(rows) > 20
        assert rows[:, 2].min() < .15 < rows[:, 2].max()
    # Neither the site order nor the per-mark allocation depends on mark traversal.
    reordered = list(args)
    reordered[6] = unresolved[::-1]
    same, _, _ = pilot_probe_sites.additions(
        *reordered, joint=joint, material=None, evaluation=None)
    np.testing.assert_array_equal(new, same)


def test_coarsening_under_pressure_retains_complete_cells_and_refuses_truncation():
    args = patches()
    new, spacing, report = pilot_probe_sites.additions(
        *args, joint=False, material=None, evaluation=None, limit=170)
    assert .2 < spacing <= .5 and len(new) + len(args[-2]) <= 170
    assert all(report["added_sites_by_mark_including_shared"].values())
    with pytest.raises(ValueError, match="complete larger"):
        pilot_probe_sites.additions(
            *args, joint=False, material=None, evaluation=None, limit=len(args[-2]) + 1)


def test_reconstruction_probe_uses_verified_descendants_and_target_even_when_separated(chain):
    vertices, faces = chain["vertices"], chain["faces"]
    row = dict(center=[0., 0., 0.], radius=2., reconstruction=evidence(
        vertices[0], faces[0], [0, 1]))
    args = (vertices[-1] + [10., 0., 0.], faces[-1], vertices[0], faces[0],
            {"R2": row}, {}, ["R2"], np.asarray([[0., -4., 0.]]), 1.)
    with pytest.raises(ReconstructionMaterialUnavailable):
        pilot_probe_sites.additions(*args, joint=False, material=None, evaluation=None)
    new, _, _ = pilot_probe_sites.additions(
        *args, joint=False, material=None, evaluation=chain["last"])
    assert (new[:, 0] < 2.).any() and (new[:, 0] > 8.).any()
    assert (new[new[:, 0] > 8., 2] < -.75).all()


def test_shared_cells_count_once_on_the_nested_basis():
    args = list(patches())
    args[4]["R2"] = args[4]["R0"]
    new, _, report = pilot_probe_sites.additions(
        *args, joint=False, material=None, evaluation=None)
    assert report["added_sites_by_mark_including_shared"] == {"R0": len(new), "R2": len(new)}
    assert report["added_sites"] == len(new)
