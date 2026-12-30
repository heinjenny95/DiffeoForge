"""Immutable local fitting objectives for explicit, single-form pilot trials.

Regions are geometric feedback, never anatomical correspondences. Derived point
guides are fitted only after a source/target shape-compatibility check. Ordinary
atlas runs cannot inherit this specimen-specific objective accidentally.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from diffeoforge.mesh import inspect_vtk, sha256_file

VERSION = "regional-fit-v1"
MATERIAL_TERMS = "independent-material-surfaces-v1"


def declaration(config):
    return config.get("project", {}).get("parameter_provenance", {}).get("regional_fit")


def read_plan(config):
    entry = declaration(config)
    if entry is None:
        return None
    path = Path(entry["manifest"])
    if (
        entry.get("version") != VERSION
        or not path.is_absolute()
        or sha256_file(path) != entry["sha256"]
    ):
        raise ValueError("Regional fitting plan identity changed")
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        data.get("version") != VERSION
        or data.get("anatomical_approval") is not False
        or not isinstance(data.get("objects"), list)
        or not data["objects"]
    ):
        raise ValueError("Invalid regional fitting plan")
    names = set()
    confidence = [data.get(k) for k in ('protection_close_distance', 'protection_tolerance')]
    if (any(x is not None and (not isinstance(x, (int, float))
                               or not math.isfinite(x) or x <= 0) for x in confidence)
            or (confidence[0] is None) != (confidence[1] is None)):
        raise ValueError('Invalid regional protection confidence or tolerance')
    if data.get("residual"):
        row = data["residual"]["source"]
        if (
            Path(row["copy"]).name != row["copy"]
            or sha256_file(path.parent / row["copy"]) != row["sha256"]
        ):
            raise ValueError("Residual source changed")
        residual = data["residual"]
        if (
            sha256_file(Path(residual["parent_run"]) / "manifest.json")
            != residual["parent_manifest_sha256"]
        ):
            raise ValueError("Residual parent changed")
        grid = data["residual"].get("original_source_grid")
        if grid and (
            Path(grid["copy"]).name != grid["copy"]
            or sha256_file(path.parent / grid["copy"]) != grid["sha256"]
        ):
            raise ValueError("Original source grid changed")
    automatic = data.get('automatic_reference')
    if automatic:
        asset = path.parent / automatic['copy']
        if (Path(automatic['copy']).name != automatic['copy']
                or not asset.is_file() or asset.stat().st_size != automatic['bytes']
                or sha256_file(asset) != automatic['sha256']):
            raise ValueError('Automatic preservation reference changed')
    for item in data["objects"]:
        if (
            not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", item["id"])
            or item["id"] in names
            or item["kind"] not in {"SurfaceMesh", "Landmark"}
            or not math.isfinite(item["noise_std"])
            or item["noise_std"] <= 0
        ):
            raise ValueError("Invalid regional fitting object")
        if item["kind"] == "SurfaceMesh" and (
            not math.isfinite(item["kernel_width"]) or item["kernel_width"] <= 0
        ):
            raise ValueError("Invalid regional surface scale")
        names.add(item["id"])
        for role in ["source", "target"]:
            row = item[role]
            asset = path.parent / row["copy"]
            if (
                Path(row["copy"]).name != row["copy"]
                or not asset.is_file()
                or asset.stat().st_size != row["bytes"]
                or sha256_file(asset) != row["sha256"]
            ):
                raise ValueError("Regional fitting geometry changed")
    fixed = data.get("fixed_protection")
    if fixed:
        from diffeoforge.regional_preservation import VERSION as FIXED_VERSION

        ids = data.get("fixed_vertex_ids", [])
        obj = next((o for o in data["objects"] if o["id"] == "fixed"), None)
        if (fixed.get("version") != FIXED_VERSION or not obj or obj["kind"] != "Landmark"
                or len(ids) < 3 or len(set(ids)) != len(ids)
                or any(type(i) is not int or i < 0 for i in ids)
                or fixed.get("vertices") != len(ids)
                or not math.isfinite(fixed.get("limit", float("nan")))
                or fixed["limit"] <= 0 or obj["noise_std"] > fixed["limit"] / 4
                or fixed.get("noise_std") != obj["noise_std"]
                or fixed.get("reference_diagonal", 0) * 1e-4 != fixed["limit"]):
            raise ValueError("Invalid explicit Retain-area protection declaration")
        from diffeoforge.mesh import read_vtk_points

        if any(len(read_vtk_points(path.parent / obj[role]["copy"])) != len(ids)
               for role in ("source", "target")):
            raise ValueError("Explicit Retain-area point coverage changed")
    return data


def surface_names(plan):
    """Regional VTKs include both triangle surfaces and cell-free landmark sets."""
    names = {
        obj[role]["copy"]
        for obj in plan["objects"] if obj["kind"] == "SurfaceMesh"
        for role in ("source", "target")
    }
    if plan.get("residual"):
        names.add(plan["residual"]["source"]["copy"])
    return names


def assets(config, *, require_fit_quality=False):
    plan = read_plan(config)
    if plan is None:
        return []
    entry = declaration(config)
    root = Path(entry["manifest"]).parent
    for name in surface_names(plan):
        metadata = inspect_vtk(root / name)
        if require_fit_quality:
            from diffeoforge.report import validate_fit_surface

            validate_fit_surface(metadata, "regional")
    result = [(Path(entry["manifest"]), Path("input/regional/plan.json"), entry["sha256"])]
    if plan.get("residual"):
        row = plan["residual"]["source"]
        result.append((root / row["copy"], Path("input/regional") / row["copy"], row["sha256"]))
        grid = plan["residual"].get("original_source_grid")
        if grid:
            result.append(
                (root / grid["copy"], Path("input/regional") / grid["copy"], grid["sha256"])
            )
    if plan.get('automatic_reference'):
        row = plan['automatic_reference']
        result.append((root / row['copy'], Path('input/regional') / row['copy'], row['sha256']))
    for item in plan["objects"]:
        for role in ["source", "target"]:
            row = item[role]
            result.append((root / row["copy"], Path("input/regional") / row["copy"], row["sha256"]))
    return list({str(staged): (source, staged, sha) for source, staged, sha in result}.values())


def validate_scope(config, summary=None):
    plan = read_plan(config)
    if plan is None:
        return
    if (
        plan.get("execution_scope") != "single_specimen_probe"
        or not config["optimization"]["freeze_template"]
        or not config["optimization"]["freeze_control_points"]
    ):
        raise ValueError("Regional fitting requires an explicit frozen single-form pilot trial")
    if summary is not None:
        if (
            summary.subject_count != 1
            or sha256_file(summary.template)
            != plan.get("residual", {}).get("original_template_sha256", plan["template_sha256"])
            or sha256_file(summary.subjects[0]) != plan["target_sha256"]
        ):
            raise ValueError("Regional fitting source or target changed")


def apply_xml(config, model, dataset):
    import xml.etree.ElementTree as ET

    plan = read_plan(config)
    if plan is None:
        return
    validate_scope(config)
    subjects = dataset.findall("subject")
    if len(subjects) != 1:
        raise ValueError("Regional objectives cannot be shared across atlas subjects")
    template = model.find("template")
    if plan.get("residual"):
        template.find("object/filename").text = (
            "../input/regional/" + plan["residual"]["source"]["copy"]
        )
    existing = {item.attrib["id"] for item in template}
    for item in plan["objects"]:
        if item["id"] in existing:
            raise ValueError("Regional object collides with the surface object")
        obj = ET.SubElement(template, "object", id=item["id"])
        values = {
            "deformable-object-type": item["kind"],
            "attachment-type": "varifold" if item["kind"] == "SurfaceMesh" else "landmark",
            "noise-std": item["noise_std"],
            "filename": "../input/regional/" + item["source"]["copy"],
        }
        if item["kind"] == "SurfaceMesh":
            values.update(
                {
                    "kernel-width": item["kernel_width"],
                    "kernel-type": config["runtime"]["kernel_backend"],
                    "kernel-device": "cpu",
                }
            )
        for key, value in values.items():
            ET.SubElement(obj, key).text = str(value)
        ET.SubElement(subjects[0].find("visit"), "filename", object_id=item["id"]).text = (
            "../input/regional/" + item["target"]["copy"]
        )


def mask(vertices, regions, *, halo=0.0):
    import numpy as np

    points = np.asarray(vertices, float)
    selected = np.zeros(len(points), bool)
    for row in regions:
        if row.get("shape") == "box":
            bounds = np.asarray(row["bounds"], float).reshape(3, 2)
            selected |= ((points >= bounds[:, 0] - halo) & (points <= bounds[:, 1] + halo)).all(
                axis=1
            )
        else:
            selected |= np.linalg.norm(points - row["center"], axis=1) <= row["radius"] + halo
    return selected


def instruction_regions(plan):
    """Full feedback provenance includes fixed/shape instructions, not only fit terms."""
    if 'instruction_regions' in plan:
        return plan['instruction_regions']
    rows = []
    for row in [*plan.get('focus_regions', []), *plan.get('regions', []),
                *(dict(r, purpose='fixed') for r in plan.get('fixed_regions', []))]:
        if row not in rows:
            rows.append(row)
    return rows


def _save(path, vertices, faces=None):
    import numpy as np
    import vtk
    from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray

    mesh = vtk.vtkPolyData()
    points = vtk.vtkPoints()
    points.SetData(numpy_to_vtk(np.asarray(vertices, float), deep=True))
    mesh.SetPoints(points)
    if faces is not None:
        cells = vtk.vtkCellArray()
        cells.ImportLegacyFormat(
            numpy_to_vtkIdTypeArray(
                np.column_stack((np.full(len(faces), 3), faces)).astype(np.int64).ravel(), deep=True
            )
        )
        mesh.SetPolys(cells)
    writer = vtk.vtkPolyDataWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(mesh)
    writer.SetFileTypeToASCII()
    writer.SetPrecision(17)
    if writer.Write() != 1:
        raise ValueError("Could not save regional geometry")


def _patch(path, v, f, selected):
    import numpy as np

    chosen = f[selected]
    if not len(chosen):
        raise ValueError("Marked region contains no faces")
    ids, inv = np.unique(chosen, return_inverse=True)
    _save(path, v[ids], inv.reshape(-1, 3))


def _components(v, f):
    import numpy as np

    parent = np.arange(len(v))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for tri in f:
        roots = [find(int(x)) for x in tri]
        for other in roots[1:]:
            parent[other] = roots[0]
    labels = np.array([find(int(x)) for x in f[:, 0]])
    rows = []
    for key in np.unique(labels):
        faces = f[labels == key]
        t = v[faces]
        area = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
        if area.sum() > 0:
            rows.append(
                dict(
                    faces=faces,
                    area=float(area.sum()),
                    centroid=np.average(t.mean(1), axis=0, weights=area),
                )
            )
    return rows


def _material_objects(root, sv, sf, selection, tv, tf, regions, fixed_ids, width, noise,
                      source_selected, target_selected, lineage, extend_partial):
    """Split the existing reconstruction objective without reassigning inspected material."""
    import numpy as np

    from diffeoforge.reconstruction_feedback import target_support
    from diffeoforge.regional_material_patch import select

    parts = []
    sizes = []
    for region in regions:
        src, _ = select(selection, sf, tv, tf, [region], fixed_ids,
                        extend_partial=extend_partial, material_lineage=lineage)
        dst, _ = target_support(selection, sf, tv, tf, [region], material_lineage=lineage)
        if not src.any() or not dst.any():
            raise ValueError("Each marked material term needs source and target faces")
        triangles = tv[tf[dst]]
        cross = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        size = float((np.linalg.norm(cross, axis=1) * .5).sum())
        if not math.isfinite(size) or size <= 0:
            raise ValueError("Each marked material term needs a positive target area")
        sizes.append(size)
        parts.append((src, dst))
    if (not np.array_equal(np.logical_or.reduce([s for s, _ in parts]), source_selected)
            or not np.array_equal(np.logical_or.reduce([t for _, t in parts]), target_selected)):
        raise ValueError("The separate marked terms changed the selected material coverage")

    scale = sum(sizes) / math.sqrt(len(parts))
    objects = []
    for i, ((src, dst), size) in enumerate(zip(parts, sizes, strict=True)):
        name = "focus" if i == 0 else f"focus{i + 1}"
        obj = dict(id=name, kind="SurfaceMesh", region_index=i, target_area=size,
                   kernel_width=width, noise_std=noise * size / scale)
        for role, vertices, faces, selected in (("source", sv, sf, src), ("target", tv, tf, dst)):
            path = root / f"{name}-{role}.vtk"
            _patch(path, vertices, faces, selected)
            obj[role] = dict(copy=path.name, bytes=path.stat().st_size, sha256=sha256_file(path))
        objects.append(obj)
    return objects


def prepare(
    directory,
    template_path,
    target_path,
    regions,
    *,
    focus_regions=None,
    protection_halo=None,
    focus_width,
    focus_noise,
    protection_noise,
    guide_noise=None,
    guide_points=192,
    retained_path=None,
    automatic_path=None,
    fixed_regions=(),
    protection_close_distance=None,
    protection_tolerance=None,
    capture_profile=False,
    joint_surface=False,
    joint_widths=None,
    material_terms=False,
    fixed_noise_divisor=4,
    material_evaluation=None,
):
    """Prepare native terms from feedback; no optimizer, oracle or acceptance.

    Explicit focus/halo settings are part of the auditable scientific recipe.
    They are not silently inferred from fixed anatomical coordinates.
    """
    import numpy as np

    from diffeoforge.reference_fit_search import distances_to_surface
    from diffeoforge.surface_io import load_surface_mesh

    root = Path(directory)
    if root.exists():
        raise ValueError("Never overwrite a regional fitting plan")
    source, target = load_surface_mesh(template_path), load_surface_mesh(target_path)
    sv, sf = np.asarray(source.geometry.vertices, float), np.asarray(source.geometry.triangles, int)
    tv, tf = np.asarray(target.geometry.vertices, float), np.asarray(target.geometry.triangles, int)
    diagonal = float(np.linalg.norm(np.ptp(tv, axis=0)))
    selection = sv
    if retained_path:
        retained = load_surface_mesh(retained_path).geometry
        if np.asarray(retained.vertices).shape != sv.shape or not np.array_equal(
            retained.triangles, sf
        ):
            raise ValueError("Retained field needs identical source connectivity for protection")
        selection = np.asarray(retained.vertices, float)
    fixed_selection = selection
    if automatic_path:
        automatic = load_surface_mesh(automatic_path).geometry
        if np.asarray(automatic.vertices).shape != sv.shape or not np.array_equal(
            automatic.triangles, sf
        ):
            raise ValueError('Numerical starting fit needs matching material connectivity '
                             'for automatic outside protection')
        selection = np.asarray(automatic.vertices, float)
    focus_regions = focus_regions or regions
    if material_terms and (
        joint_surface or joint_widths is not None or guide_noise is not None
        or len(focus_regions) < 2 or not any(r.get("reconstruction") for r in focus_regions)
        or any(r.get("purpose", "problem") != "problem" for r in focus_regions)
    ):
        raise ValueError("Independent material terms require multiple unguided red marks "
                         "including inspected reconstruction material")
    halo = diagonal * 0.065 if protection_halo is None else protection_halo
    if (
        any(not math.isfinite(x) or x <= 0 for x in [focus_width, focus_noise, protection_noise])
        or not math.isfinite(halo)
        or halo < 0
        or (guide_noise is not None and (not math.isfinite(guide_noise) or guide_noise <= 0))
        or type(guide_points) is not int
        or not 4 <= guide_points <= 2048
        or any(x is not None and (not math.isfinite(x) or x <= 0)
               for x in (protection_close_distance, protection_tolerance))
        or (protection_close_distance is None) != (protection_tolerance is None)
    ):
        raise ValueError("Regional scales must be finite and positive")
    from diffeoforge.regional_material_patch import select
    from diffeoforge.regional_preservation import VERSION as FIXED_VERSION
    from diffeoforge.regional_preservation import vertex_ids

    fixed_ids = (vertex_ids(fixed_selection, sf, fixed_regions)
                 if fixed_regions else np.array([], int))
    for region in fixed_regions:
        if len(vertex_ids(fixed_selection, sf, [region])) < 3:
            raise ValueError("A Retain area has no surface patch in this starting fit. "
                             "Choose the saved fit where that part is correct, or revise the area.")
    from diffeoforge.reconstruction_material_lineage import from_evaluation

    lineage = from_evaluation(material_evaluation or {})
    if lineage is not None:
        from diffeoforge.reconstruction_feedback import topology_sha256

        frame = material_evaluation["material_lineage"]["current"]
        if topology_sha256(sv, sf) != frame["topology_sha256"]:
            raise ValueError("Saved reconstruction ancestry does not match the fitting grid")
    if fixed_noise_divisor not in {4, 16}:
        raise ValueError('Unknown fixed-area weight policy')
    root.mkdir(parents=True)
    objects, inferred, target_support = [], [], []
    capture_measurement = None

    def asset(name, v, f=None):
        path = root / name
        _save(path, v, f)
        return dict(copy=path.name, sha256=sha256_file(path), bytes=path.stat().st_size)

    if joint_surface:
        from diffeoforge.regional_joint_surface import prepare_objects

        if fixed_regions:
            fixed_noise_divisor = 16
        material = fixed_selection if retained_path else selection
        objects, source_selected, proposals = prepare_objects(
            root, sv, sf, material, tv, tf, focus_regions, fixed_ids, focus_width,
            focus_noise, joint_widths)
    else:
        source_selected, proposals = select(
            selection, sf, tv, tf, focus_regions, fixed_ids, infer=guide_noise is None,
            extend_partial=capture_profile, material_lineage=lineage)
        if capture_profile:
            from diffeoforge.regional_protected_capture import patch_capture_width

            focus_width, capture_measurement = patch_capture_width(
                selection, sf, tv, tf, source_selected, focus_regions)
        target_centres = tv[tf].mean(1)
        if any(r.get("reconstruction") for r in focus_regions):
            from diffeoforge.reconstruction_feedback import target_support as select_target_support

            target_selected, target_support = select_target_support(
                selection, sf, tv, tf, focus_regions, material_lineage=lineage)
        else:
            target_selected = mask(target_centres, focus_regions)
        if material_terms:
            objects = _material_objects(
                root, sv, sf, selection, tv, tf, focus_regions, fixed_ids,
                focus_width, focus_noise, source_selected, target_selected, lineage,
                capture_profile)
        else:
            _patch(root / "focus-source.vtk", sv, sf, source_selected)
            _patch(root / "focus-target.vtk", tv, tf, target_selected)

            def row(name):
                p = root / name
                return dict(copy=name, sha256=sha256_file(p), bytes=p.stat().st_size)

            objects.append(
                dict(
                    id="focus",
                    kind="SurfaceMesh",
                    noise_std=focus_noise,
                    kernel_width=focus_width,
                    source=row("focus-source.vtk"),
                    target=row("focus-target.vtk"),
                )
            )
    t = selection[sf]
    area = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    ids = np.unique(
        sf[np.searchsorted(np.cumsum(area), (np.arange(1800) + 0.5) * area.sum() / 1800), 0]
    )
    movable_ids = np.unique(sf[source_selected])
    ids = ids[(~mask(selection[ids], focus_regions, halo=halo)
               & ~np.isin(ids, movable_ids))
              | mask(selection[ids], fixed_regions)]
    if automatic_path:
        # Explicit Retain has its own numerical source. Do not pull those same
        # material vertices toward a different automatic numerical seed as well.
        ids = ids[~np.isin(ids, fixed_ids)]
    if protection_close_distance is not None and len(ids) >= 4:
        close = distances_to_surface(selection[ids], tv, tf) <= protection_close_distance
        ids = ids[close | mask(selection[ids], fixed_regions)]
    if len(ids) < 4:
        raise ValueError("The marked region leaves too little surface for outside protection")
    protected = sv[ids]
    protection = "already-close original source"
    if automatic_path or (retained_path and (
        fixed_regions
        or np.quantile(distances_to_surface(protected, tv, tf), 0.95) > diagonal * 1e-6
    )):
        protected = selection[ids]
        protection = ('current numerical seed outside the marked transition halo' if automatic_path
                      else "retained fit outside the marked transition halo")
    a = asset("protect-source.vtk", sv[ids])
    b = asset("protect-target.vtk", protected)
    objects.append(
        dict(id="protect", kind="Landmark", noise_std=protection_noise, source=a, target=b)
    )
    fixed_protection = None
    if len(fixed_ids):
        limit = diagonal * 1e-4
        fixed_noise = min(protection_noise, limit / fixed_noise_divisor)
        objects.append(dict(id="fixed", kind="Landmark", noise_std=fixed_noise,
            source=asset("fixed-source.vtk", sv[fixed_ids]),
            target=asset("fixed-target.vtk", fixed_selection[fixed_ids])))
        fixed_protection = dict(version=FIXED_VERSION, vertices=len(fixed_ids), limit=limit,
            reference_diagonal=diagonal,
            noise_std=fixed_noise, selection="all marked material vertices and incident faces",
            reference="selected retained starting fit", anatomical_approval=False)
    guidance = []
    if guide_noise is not None:
        from diffeoforge.reference_fit_search import surface_samples

        aa = _components(sv, sf[mask(sv[sf].mean(1), regions)])
        bb = _components(tv, tf[mask(tv[tf].mean(1), regions)])
        if not 1 <= len(aa) == len(bb) <= 8:
            raise ValueError(
                "Mark corresponding separated surface parts before preserving their form"
            )
        centres = np.array([r["centroid"] for r in bb])
        axis = int(np.argmax(np.ptp(centres, axis=0)))
        aa.sort(key=lambda r: r["centroid"][axis])
        bb.sort(key=lambda r: r["centroid"][axis])
        starts, ends = [], []
        for index, (a, b) in enumerate(zip(aa, bb, strict=True)):
            points = surface_samples(sv, a["faces"], guide_points, seed=2026102400 + index)
            delta = b["centroid"] - a["centroid"]
            translated = points + delta
            residual = float(np.quantile(distances_to_surface(translated, tv, b["faces"]), 0.95))
            extent = float(np.linalg.norm(np.ptp(tv[np.unique(b["faces"])], axis=0)))
            if (
                residual > max(extent * 0.02, diagonal * 1e-5)
                or abs(a["area"] / b["area"] - 1) > 0.05
            ):
                raise ValueError(
                    "These marked parts differ in shape: use local shape matching, "
                    "or revise the areas before requesting shape preservation"
                )
            starts.append(points)
            ends.append(translated)
            guidance.append(
                dict(
                    translation=delta.tolist(),
                    surface_p95=residual,
                    source_area=a["area"],
                    target_area=b["area"],
                    points=len(points),
                )
            )
        a = asset("guides-source.vtk", np.vstack(starts))
        b = asset("guides-target.vtk", np.vstack(ends))
        objects.append(
            dict(id="featureguides", kind="Landmark", noise_std=guide_noise, source=a, target=b)
        )
    retained_binding = (
        dict(path=str(Path(retained_path).resolve()), sha256=sha256_file(Path(retained_path)))
        if retained_path
        else None
    )
    data = dict(
        version=VERSION,
        execution_scope="single_specimen_probe",
        template_sha256=source.metadata.sha256,
        target_sha256=target.metadata.sha256,
        regions=regions,
        focus_regions=focus_regions,
        inferred_source_regions=inferred,
        material_selection=dict(version=('nearest-free-geodesic-area-v2' if capture_profile
                                         else 'nearest-free-geodesic-area-v1'),
            source_faces=np.flatnonzero(source_selected).tolist(), inferred_patches=proposals,
            no_selected_triangle_touches_fixed_vertex=True,
            biological_correspondence_claim=False),
        protection_halo=halo,
        protection=protection,
        protection_vertex_ids=ids.tolist(),
        protection_close_distance=protection_close_distance,
        protection_tolerance=protection_tolerance,
        fixed_vertex_ids=fixed_ids.tolist(),
        fixed_regions=list(fixed_regions),
        retained_reference=retained_binding,
        objects=objects,
        guidance=guidance,
        anatomical_approval=False,
        scope="Experimental single-form protected objective; renewed coverage and "
        "a compatible joint scientific protocol are required before an atlas",
    )
    if joint_surface:
        from diffeoforge.regional_joint_surface import VERSION as JOINT

        data["joint_surface"] = dict(version=JOINT, nominal_noise=focus_noise,
                                     nominal_width=focus_width)
    if material_terms:
        data["material_terms"] = dict(version=MATERIAL_TERMS, nominal_noise=focus_noise,
                                      nominal_width=focus_width)
    if fixed_protection:
        data["fixed_protection"] = fixed_protection
    if lineage is not None:
        data["starting_material_lineage"] = material_evaluation["material_lineage"]
    if any(r.get("reconstruction") for r in focus_regions):
        data["focus_target_face_ids"] = np.flatnonzero(target_selected).tolist()
        data["reconstruction_target_support"] = target_support
    if capture_measurement:
        data['patch_capture'] = capture_measurement
    if automatic_path:
        data['automatic_reference'] = asset('automatic-reference.vtk', selection, sf)
    path = root / "regional-plan.json"
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return dict(version=VERSION, manifest=str(path.resolve()), sha256=sha256_file(path))
