"""Immutable, input-bound PCA media and an offline presentation-only sharing ZIP.

Only a verified reference PCA and physical-t=1 Shooting result are accepted.
Source geometry, scores and approvals are never rewritten. Render proxies are
bound to corresponding original vertices; heatmap ranges use full surfaces.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import shutil
import threading
import uuid
import zipfile
from itertools import combinations
from pathlib import Path

import numpy as np

from diffeoforge.mesh import sha256_file
from diffeoforge.reference_pca import (
    DEFAULT_REFERENCE_PCA_DIRECTORY,
    REFERENCE_PCA_MANIFEST,
    load_reference_momenta,
    verify_reference_pca_bundle,
)
from diffeoforge.reference_pca_deformations import (
    DEFAULT_RESULT_DIRECTORY,
    RESULT_NAME,
    verify_reference_pca_deformation_result,
)
from diffeoforge.runs import publish_directory_exclusive

MEDIA_VERSION = "5"


class MediaCancelled(RuntimeError):
    pass


def _record(path):
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": sha256_file(path)}


def _check(record):
    path = Path(record["path"])
    if (
        path.is_symlink()
        or path.stat().st_size != record["bytes"]
        or sha256_file(path) != record["sha256"]
    ):
        raise ValueError("PCA media source or output differs from verified bytes")


def _read_manifest(directory: Path) -> dict:
    manifest = directory / "media.json"
    if (directory / "media.sha256").read_text().strip() != sha256_file(manifest):
        raise ValueError("PCA media manifest differs")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if (data.get("version") not in {"2", "3", "4", MEDIA_VERSION}
            or data.get("status") != "complete"):
        raise ValueError("Unsupported or incomplete PCA media")
    return data


def verify_media(directory: Path, *, source_run: Path | None = None) -> dict:
    data = _read_manifest(directory)
    if source_run is not None and Path(data["source_run"]).resolve() != source_run.resolve():
        raise ValueError("PCA media belongs to another result")
    run_root = Path(data["source_run"]).resolve()
    _verify_records(directory, data, run_root)
    return data


def _verify_records(directory, data, run_root):
    for record in data["sources"]:
        try:
            Path(record["path"]).resolve().relative_to(run_root)
        except ValueError as error:
            raise ValueError("PCA media source escapes its result") from error
        _check(record)
    expected = set()
    for record in data["files"]:
        relative = Path(record["path"])
        if relative.anchor or ".." in relative.parts:
            raise ValueError("Unsafe PCA media path")
        try:
            (directory / relative).resolve().relative_to(directory.resolve())
        except ValueError as error:
            raise ValueError("PCA media output escapes its cache") from error
        _check({**record, "path": str(directory / relative)})
        expected.add(relative.as_posix())
    actual = {
        p.relative_to(directory).as_posix()
        for p in directory.rglob("*")
        if p.is_file() and p.name not in {"media.json", "media.sha256"}
    }
    if actual != expected:
        raise ValueError("PCA media inventory differs")


def _media_source_directories(metadata: dict) -> tuple[Path, Path]:
    """Find the exact bound PCA and endpoint manifests in verified media."""
    directories = []
    for manifest in (REFERENCE_PCA_MANIFEST, RESULT_NAME):
        matches = [
            Path(record["path"]).resolve().parent
            for record in metadata["sources"]
            if Path(record["path"]).name == manifest
        ]
        if len(matches) != 1:
            raise ValueError(f"PCA media must bind exactly one {manifest}")
        directories.append(matches[0])
    return directories[0], directories[1]


def _local_media(directory, run, bundle, endpoints, phase):
    """Keep the original immutable cache when a project changes location."""
    data = _read_manifest(directory)
    old = Path(data["source_run"])
    if old == run:
        return directory
    key = hashlib.sha256(str(run).encode()).hexdigest()[:20]
    target = directory.with_name(f"{directory.name}-{key}")
    if target.exists():
        return target

    # Never dereference a path on the previous machine or fall back to its
    # copy. Check every declared source against this run before publication.
    if not old.is_absolute() or data.get("version") != MEDIA_VERSION:
        raise ValueError("PCA media belongs to another result")
    data["source_run"] = str(run)
    paths = set()
    for record in data["sources"]:
        relative = Path(record["path"]).relative_to(old)
        if ".." in relative.parts or relative in paths:
            raise ValueError("Invalid source in moved PCA media")
        paths.add(relative)
        record["path"] = str(run / relative)
    required = {Path(p) for p in ("manifest.json", "result.json", "output-inventory.json")}
    if not required <= paths:
        raise ValueError("Moved PCA media is missing its atlas binding")
    phase("Checking saved visualizations in the moved project")
    _verify_records(directory, data, run)
    if _media_source_directories(data) != (bundle, endpoints):
        raise ValueError("Saved visualization uses a different PCA cohort or endpoint result")

    # The viewer and oriented exports also read these paths from disk.
    # Publish a local copy with updated references and identical media bytes.
    stage = target.with_name(f".{target.name}.tmp-{uuid.uuid4().hex}")
    stage.mkdir()
    try:
        for index, record in enumerate(data["files"]):
            if index % 20 == 0:
                phase("Copying verified visualizations for this project")
            dest = stage / record["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(directory / record["path"], dest)
        manifest = stage / "media.json"
        manifest.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")
        (stage / "media.sha256").write_text(sha256_file(manifest), encoding="ascii")
        verify_media(stage, source_run=run)
        phase("Saving verified visualizations for this project")
        publish_directory_exclusive(stage, target)
    finally:
        if stage.exists() and stage.parent == target.parent:
            shutil.rmtree(stage)
    return target


def prepare_reference_media(
    run: Path,
    project: Path,
    *,
    bundle_directory: Path | None = None,
    deformation_directory: Path | None = None,
    progress=lambda _text: None,
    cancelled: threading.Event | None = None,
) -> Path:
    """Prepare once or freshly verify/reuse the matching immutable media cache."""
    run, project = run.resolve(), project.resolve()
    cancelled = cancelled or threading.Event()

    def phase(text):
        if cancelled.is_set():
            raise MediaCancelled("Visualization preparation cancelled")
        progress(text)

    phase("Checking saved PCA and axis shapes")
    bundle_path = (
        run / DEFAULT_REFERENCE_PCA_DIRECTORY if bundle_directory is None
        else Path(bundle_directory)
    ).resolve()
    endpoint_root = (
        run / DEFAULT_RESULT_DIRECTORY if deformation_directory is None
        else Path(deformation_directory)
    ).resolve()
    if not bundle_path.is_relative_to(run) or not endpoint_root.is_relative_to(run):
        raise ValueError("PCA media inputs must be located within the verified atlas run")
    identity = hashlib.sha256(
        (
            sha256_file(bundle_path / REFERENCE_PCA_MANIFEST)
            + sha256_file(endpoint_root / RESULT_NAME)
        ).encode()
    ).hexdigest()
    target = project / "visualizations" / f"pca-{identity[:20]}-v{MEDIA_VERSION}"
    if target.exists():
        target = _local_media(target, run, bundle_path, endpoint_root, phase)
        data = verify_media(target, source_run=run)
        if _media_source_directories(data) != (bundle_path, endpoint_root):
            raise ValueError("Saved visualization uses a different PCA cohort or endpoint result")
        return target
    bundle = verify_reference_pca_bundle(bundle_path, source_run=run)
    endpoint_result = verify_reference_pca_deformation_result(
        endpoint_root, source_run=run, source_pca_bundle=bundle_path,
    )
    if endpoint_result["result_version"] != "0.2":
        raise ValueError("Axis media require verified native physical endpoints (v0.2)")
    inputs = load_reference_momenta(run)
    pca = bundle.pca
    sources = [
        _record(bundle_path / REFERENCE_PCA_MANIFEST),
        _record(endpoint_root / RESULT_NAME),
        _record(run / "manifest.json"),
        _record(run / "result.json"),
        _record(run / "output-inventory.json"),
    ]
    reconstruction_records = []
    for label in pca.sample_labels:
        matches = [
            r
            for r in inputs.run_report.inventory
            if Path(r["path"]).name.endswith(f"__subject_{label}.vtk")
            and "__Reconstruction__" in Path(r["path"]).name
        ]
        if len(matches) != 1:
            raise ValueError("PCA subject does not bind exactly one reconstruction")
        record = matches[0]
        path = run / "output" / record["path"]
        source = {**record, "path": str(path)}
        _check(source)
        sources.append(source)
        reconstruction_records.append(source)
    endpoints = []
    for endpoint in endpoint_result["endpoints"]:
        source = {**endpoint, "path": str(endpoint_root / endpoint["path"])}
        _check(source)
        sources.append(source)
        endpoints.append(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp-{uuid.uuid4().hex}")
    temporary.mkdir()
    try:
        _render_media(
            temporary,
            pca,
            reconstruction_records,
            endpoints,
            phase,
            cancelled,
            endpoint_root=endpoint_root,
            config=inputs.run_report.manifest["effective_config"],
        )
        phase("Verifying source preservation and sharing ZIP")
        for source in sources:
            _check(source)
        records = [
            {**_record(path), "path": path.relative_to(temporary).as_posix()}
            for path in sorted(temporary.rglob("*"))
            if path.is_file()
        ]
        data = {
            "version": MEDIA_VERSION,
            "status": "complete",
            "source_run": str(run),
            "sources": sources,
            "files": records,
            "subject_count": len(pca.sample_labels),
            "specimen_labels": list(pca.sample_labels),
            "pca_method": pca.method,
            "scores_unchanged": True,
            "native_anchors": "physical t=1; mean and +/-2 SD",
            "observed_pc_shapes": "physical t=1 native shooting at saved score extrema",
            "movie": "17 native PC-path samples per axis; smooth display interpolation "
            "between adjacent corresponding samples, not optimizer iterations.",
            "coordinate_unit": "model coordinate units",
            "anatomical_approval": False,
        }
        manifest = temporary / "media.json"
        manifest.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")
        (temporary / "media.sha256").write_text(sha256_file(manifest), encoding="ascii")
        verify_media(temporary, source_run=run)
        publish_directory_exclusive(temporary, target)
        return target
    except BaseException:
        if temporary.exists() and temporary.parent == target.parent:
            shutil.rmtree(temporary)
        raise


def _render_media(
    root,
    pca,
    reconstructions,
    endpoints,
    phase,
    cancelled,
    *,
    endpoint_root,
    config,
    sample_source=None,
    rotation=None,
    view_name=None,
):
    # Imports stay in the background worker; ordinary workflow startup remains light.
    import imageio.v2 as imageio
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import findfont
    from matplotlib.offsetbox import AnnotationBbox, OffsetImage
    from PIL import Image, ImageDraw, ImageFont

    from diffeoforge.analysis.pca_media_rendering import (
        VIEWS,
        SurfaceRenderer,
        display_proxy,
        faces,
        merge_bounds,
        point_normals,
        points,
        read_mesh,
        topology,
        with_points,
    )

    gallery = root / "PCA-Gallery"
    figures, videos, thumbs = (gallery / name for name in ("figures", "videos", "thumbnails"))
    # Keep exact MSAA coverage in the verified private cache. The shareable
    # gallery, PDF and video still use publication-ready white paper.
    coverage = root / "plate-coverage"
    for folder in (figures, videos, thumbs, coverage):
        folder.mkdir(parents=True)
    phase("Preparing corresponding display surfaces")
    mean_record = next(r for r in endpoints if r["role"] == "mean")
    mean_mesh = read_mesh(mean_record["path"])
    mean, mean_topology = points(mean_mesh), topology(mean_mesh)
    proxy, ids = display_proxy(mean_mesh)
    normal = point_normals(mean_mesh)
    axis_values = {}
    limits = 0.0
    bounds = [mean_mesh.GetBounds()]
    for record in endpoints:
        mesh = read_mesh(record["path"])
        if not mean_topology.matches(topology(mesh)):
            raise ValueError("Native axis topology differs from mean")
        value = points(mesh)
        difference = value - mean
        limits = max(limits, float(np.linalg.norm(difference, axis=1).max()))
        if record["role"] != "mean":
            axis_values[(int(record["component"]), record["direction"])] = (
                value[ids],
                np.linalg.norm(difference, axis=1)[ids],
                np.einsum("ij,ij->i", difference, normal)[ids],
            )
        bounds.append(mesh.GetBounds())
    limits = max(limits, 1e-12)
    bounds = merge_bounds(bounds)
    components = sorted({key[0] for key in axis_values})
    from diffeoforge.analysis.pca_shape_plate import shape_plate
    from diffeoforge.reference_pca_samples import native_axis_samples, observed_axis_endpoints

    anchors = {
        (pc, direction): axis_values[(pc, direction)][0]
        for pc in components
        for direction in ("minus", "plus")
    }
    anchors.update({(pc, "mean"): mean[ids] for pc in components})
    if sample_source is None:
        origin = read_mesh(endpoint_root / "source/estimated-template.vtk")
        if not mean_topology.matches(topology(origin)):
            raise ValueError("PC sample source topology differs from full native anchors")
        samples, observed = native_axis_samples(
            root / "native-display-samples",
            endpoint_root=endpoint_root,
            pca=pca,
            config=config,
            template_proxy=with_points(proxy, points(origin)[ids]),
            components=components,
            anchors=anchors,
            scale=np.linalg.norm(bounds[1::2] - bounds[::2]),
            progress=phase,
        )
    else:
        # Camera changes reuse the inventoried native samples. Never shoot again.
        receipt = json.loads((sample_source / "native-display-samples/samples.json").read_text())
        if (
            receipt["return_code"] != 0
            or receipt["components"] != components
            or not np.array_equal(
                np.load(sample_source / "proxy-source-vertex-ids.npy", allow_pickle=False), ids
            )
        ):
            raise ValueError("Saved display samples do not match the rendering basis")
        proxy_topology = topology(proxy)
        values = []
        for index in range(len(components) * 17):
            phase("Reading saved PC-path display samples")
            mesh = read_mesh(
                sample_source / f"native-display-samples/output/Shooting_{index}__endpoint.vtk"
            )
            if not proxy_topology.matches(topology(mesh)):
                raise ValueError("Saved PC-path sample topology differs")
            values.append(points(mesh))
        samples = np.asarray(values).reshape(len(components), 17, len(ids), 3)
        for j, pc in enumerate(components):
            for k, label in ((0, "minus"), (8, "mean"), (16, "plus")):
                if (
                    np.linalg.norm(samples[j, k] - anchors[pc, label], axis=1).max()
                    > receipt["anchor_tolerance"]
                ):
                    raise ValueError("Saved PC-path anchor differs")
        observed = {}
        if "observed_endpoints" in receipt:
            observed_endpoints = observed_axis_endpoints(pca, components)
            if receipt["observed_endpoints"] != observed_endpoints:
                raise ValueError("Saved observed PC sample scores differ")
            for item in observed_endpoints:
                mesh = read_mesh(sample_source / (
                    f"native-display-samples/output/Shooting_{item['output_index']}__endpoint.vtk"
                ))
                if not proxy_topology.matches(topology(mesh)):
                    raise ValueError("Saved observed PC sample topology differs")
                observed[item["pc"], item["side"]] = points(mesh)
    limits = max(limits, float(np.linalg.norm(samples - mean[ids], axis=-1).max()))
    flattened = samples.reshape(-1, 3)
    sample_bounds = np.column_stack((flattened.min(axis=0), flattened.max(axis=0))).ravel()
    bounds = merge_bounds((bounds, sample_bounds))
    np.save(root / "proxy-source-vertex-ids.npy", ids)
    views = VIEWS
    if rotation is not None:
        from diffeoforge.desktop.mesh_view import checked_rotation

        rotation = checked_rotation(rotation)
        labels = ("Chosen view", "Opposite", "Below", "Above", "Right", "Left")
        views = tuple(
            (label, np.asarray(direction) @ rotation, np.asarray(up) @ rotation)
            for label, (_, direction, up) in zip(labels, VIEWS, strict=True)
        )
    primary = views[0]
    shape_bounds = merge_bounds((
        bounds,
        *(np.column_stack((value.min(axis=0), value.max(axis=0))).ravel()
          for value in observed.values()),
    ))
    (root / "rendering.json").write_text(
        json.dumps(
            {
                "camera_bounds": bounds.tolist(),
                "displacement_range": [0, limits],
                "normal_component_range": [-limits, limits],
                "units": "model coordinate units",
                "views": [[label, list(direction), list(up)] for label, direction, up in views],
                "mesh_view": view_name,
                "projection": "orthographic",
                "components": components,
                "source_vertices": len(mean),
                "display_vertices": len(ids),
                "display_triangles": int(len(faces(proxy))),
                "display_only": True,
                "heatmap_measurement": "corresponding full-resolution endpoint vertices",
                "normal_orientation": "consistently oriented mean-surface normals",
                "sd_sample_spacing": 0.25,
                "samples_per_axis": 17,
                "movie_frames": 128,
                "movie_fps": 12,
                "movie_dimensions": [1260, 840],
                "mean_shape": "native shooting of mean momenta; no intrinsic-mean claim",
                "pc_shape_camera_bounds": shape_bounds.tolist(),
                "observed_pc_shapes": bool(observed),
            },
            indent=2,
            allow_nan=False,
        ),
        encoding="utf-8",
    )
    renderer = SurfaceRenderer()
    font = ImageFont.truetype(findfont("DejaVu Sans"), 20)

    def six_plate(values, title, scalars=None, signed=False, *, moving=False, mask=None):
        mesh = with_points(proxy, values)
        image = Image.new("RGB", (1260, 840), "white")
        draw = ImageDraw.Draw(image)
        draw.text((20, 10), title, fill="#243c47", font=font)
        for i, view in enumerate(views):
            phase("Rendering view panels")
            x, y = i // 2 * 420, 90 + i % 2 * 360
            frame = renderer.render(
                mesh, bounds, view, scalars, (-limits, limits) if signed else (0, limits), signed
            )
            image.paste(frame, (x, y), frame)
            if mask is not None:
                mask.paste(frame.getchannel("A"), (x, y))
            draw.text((x + 12, y - 26), view[0], fill="#3f5963", font=font)
        draw.text((20, 42), ("Six views at this score · reference: mean shape" if moving else
                            "Six views of this endpoint · reference: mean shape"),
                  fill="#3f5963", font=font)
        draw.text((20, 812), "PC score path" if moving else "Static endpoint map",
                  fill="#3f5963", font=font)
        draw.text(
            (340, 816),
            "Signed normal · model units" if signed else "Distance · model units",
            fill="#3f5963",
            font=font,
        )
        cmap = matplotlib.colormaps["coolwarm" if signed else "viridis"]
        bar = np.uint8(np.asarray(cmap(np.linspace(0, 1, 360)))[:, :3] * 255)
        image.paste(Image.fromarray(np.repeat(bar[None, :, :], 12, axis=0)), (730, 800))
        draw.text(
            (650, 816),
            f"{'−' if signed else ''}{limits:.3g}" if signed else "0",
            fill="#3f5963",
            font=font,
        )
        draw.text((1100, 816), f"{limits:.3g}", fill="#3f5963", font=font)
        return image

    image_files = []
    try:
        phase("Rendering PC shapes and observed score ranges")
        for pc in components:
            scores = pca.scores[:, pc - 1]
            deviation = float(np.sqrt(pca.explained_variance[pc - 1]))
            modes = [(
                "SD", (-2 * deviation, 0.0, 2 * deviation), ("−2 SD", "Mean", "+2 SD"),
                (axis_values[(pc, "minus")][0], mean[ids], axis_values[(pc, "plus")][0]),
            )]
            if observed:
                modes.append((
                    "observed", (float(scores.min()), 0.0, float(scores.max())),
                    ("Observed minimum", "Mean", "Observed maximum"),
                    (observed[pc, "minimum"], mean[ids], observed[pc, "maximum"]),
                ))
            for suffix, coordinates, labels, values in modes:
                phase(f"Rendering PC{pc} · {suffix} shapes")
                frames = [
                    renderer.render(with_points(proxy, value), shape_bounds, primary)
                    for value in values
                ]
                row = shape_plate(
                    pc, scores, coordinates, labels, frames, font, standard_deviation=deviation
                )
                name = f"PC{pc}-{suffix}.png"
                mask = Image.new("L", row.size, 0)
                for index, frame in enumerate(frames):
                    mask.paste(frame.getchannel("A"), (420 * index, 216))
                mask.save(coverage / name)
                row.save(figures / name)
                row.save(figures / name.replace(".png", ".pdf"), resolution=180)
                image_files.append((f"PC{pc} · {' / '.join(labels)}", name))
            for direction in ("minus", "plus"):
                value, magnitude, signed = axis_values[(pc, direction)]
                for kind, scalar, diverging in (
                    ("displacement", magnitude, False),
                    ("normal-displacement", signed, True),
                ):
                    label = f"PC{pc} · {'−2' if direction == 'minus' else '+2'} SD · {kind}"
                    mask = Image.new("L", (1260, 840), 0)
                    image = six_plate(value, label, scalar, diverging, mask=mask)
                    name = f"PC{pc}-{direction}-{kind}.png"
                    mask.save(coverage / name)
                    image.save(figures / name)
                    image.save(figures / name.replace(".png", ".pdf"), resolution=180)
                    image_files.append((label, name))
        phase("Rendering specimen meshes at saved PCA scores")
        thumb_images, specimen_bounds, meshes = [], [], []
        for i, record in enumerate(reconstructions):
            phase(f"Preparing specimen {i + 1}/{len(reconstructions)}")
            mesh = read_mesh(record["path"])
            if not mean_topology.matches(topology(mesh)):
                raise ValueError("Reconstruction topology differs from the reference basis")
            meshes.append(points(mesh)[ids])
            specimen_bounds.append(mesh.GetBounds())
            _check(record)
        specimen_bounds = merge_bounds(specimen_bounds)
        # Private display-only geometry. It is inventoried outside the sharing
        # gallery, whose allowlist deliberately excludes geometry and checkpoints.
        from diffeoforge.desktop.morphospace_geometry import glyph_topology

        budget = max(8, min(128, 24000 // max(1, len(meshes))))
        vertex_ids, display_faces = glyph_topology(proxy, budget)
        np.savez_compressed(
            root / "morphospace-3d.npz",
            vertices=np.asarray(meshes)[:, vertex_ids],
            faces=display_faces,
            scores=pca.scores,
            ratios=pca.explained_variance_ratio,
        )
        for i, value in enumerate(meshes):
            phase(f"Rendering specimen {i + 1}/{len(meshes)}")
            frame = renderer.render(with_points(proxy, value), specimen_bounds, primary)
            frame.save(thumbs / f"{i + 1}.png")
            thumb_images.append(np.asarray(frame))
        pairs = [(0, 1)] if pca.number_of_components >= 2 else []
        if pca.number_of_components >= 3:
            pairs.extend(((0, 2), (1, 2)))
        for x, y in pairs:
            fig, ax = plt.subplots(figsize=(14, 10), dpi=150)
            try:
                scores = pca.scores
                for axis, values in ((ax.set_xlim, scores[:, x]), (ax.set_ylim, scores[:, y])):
                    pad = max(float(np.ptp(values)), 1e-6) * 0.15
                    axis(float(values.min()) - pad, float(values.max()) + pad)
                for i, frame in enumerate(thumb_images):
                    ax.add_artist(
                        AnnotationBbox(
                            OffsetImage(frame, zoom=0.14), scores[i, [x, y]], frameon=False
                        )
                    )
                ax.set_xlabel(f"PC{x + 1} ({pca.explained_variance_ratio[x]:.2%})")
                ax.set_ylabel(f"PC{y + 1} ({pca.explained_variance_ratio[y]:.2%})")
                ax.set_title(f"Mesh PCA · PC{x + 1} / PC{y + 1}")
                ax.grid(alpha=0.15)
                name = f"PCA-PC{x + 1}-PC{y + 1}"
                fig.savefig(figures / f"{name}.png", bbox_inches="tight")
                fig.savefig(figures / f"{name}.pdf", bbox_inches="tight")
                image_files.insert(0, (f"Mesh PCA · PC{x + 1} / PC{y + 1}", f"{name}.png"))
            finally:
                plt.close(fig)
        video_files = []
        for axis_index, pc in enumerate(components):
            phase(f"Rendering PC{pc} · six synchronized views")
            path = videos / f"PC{pc}-six-views.mp4"
            writer = imageio.get_writer(
                path,
                fps=12,
                codec="libx264",
                pixelformat="yuv420p",
                macro_block_size=1,
                ffmpeg_params=["-crf", "21", "-threads", "2", "-movflags", "+faststart"],
            )
            try:
                for sd in np.r_[
                    np.repeat(-2.0, 8),
                    np.linspace(-2, 0, 50),
                    np.repeat(0.0, 12),
                    np.linspace(0, 2, 50),
                    np.repeat(2.0, 8),
                ]:
                    if cancelled.is_set():
                        raise MediaCancelled("Video rendering cancelled")
                    coordinate = (float(sd) + 2) * 4
                    left = min(15, max(0, int(np.floor(coordinate))))
                    weight = coordinate - left
                    value = (1 - weight) * samples[axis_index, left] + weight * samples[
                        axis_index, left + 1
                    ]
                    magnitude = np.linalg.norm(value - mean[ids], axis=1)
                    position = "Mean · 0 SD" if abs(sd) < 1e-10 else f"{sd:+.2f} SD"
                    frame = six_plate(value, f"PC{pc} · {position}", magnitude, moving=True)
                    writer.append_data(np.asarray(frame))
            finally:
                writer.close()
            reader = imageio.get_reader(path)
            try:
                if reader.count_frames() != 128 or reader.get_data(64).shape[:2] != (840, 1260):
                    raise ValueError("Encoded PC video differs from declared frames")
            finally:
                reader.close()
            video_files.append((f"PC{pc} · −2 SD → Mean → +2 SD", path.name))
        # Keep the presentation archive scoped to the same PC1–PC3 score
        # columns checked by the saved-view renderer.
        _write_gallery(gallery, image_files, video_files, pca, max_columns=3)
        if rotation is not None:
            (gallery / "mesh-view.json").write_text(
                json.dumps(
                    {
                        "name": view_name,
                        "camera_rotation": rotation.tolist(),
                        "scores_unchanged": True,
                        "scope": "all visualizations",
                        "six_views": "Chosen view and five opposing/orthogonal views "
                        "in the chosen basis",
                    }
                ),
                encoding="utf-8",
            )
        _archive_gallery(gallery, root / "PCA-Gallery.zip")
    finally:
        renderer.close()


def _gallery_axes(pca, scores, ratios):
    """Offer only informative saved dimensions. Never amplify numerical noise."""
    if not scores.size:
        return "", "No PCA scores were saved for this gallery."
    zero = set(getattr(pca, "zero_variance_components", ()))
    rank = getattr(pca, "numerical_rank", scores.shape[1])
    columns = range(scores.shape[1])
    varying = [
        i for i in columns
        if i < rank and i not in zero and ratios[i] > 0 and np.ptp(scores[:, i]) > 0
    ]
    choices = combinations(varying, min(2, len(varying))) if varying else ()
    options = "".join(
        f'<option value="{",".join(map(str, pair))}">'
        + " / ".join(f"PC{i + 1}" for i in pair) + "</option>"
        for pair in choices
    )
    notices = []
    if len(varying) == 1:
        notices.append("One varying component is shown on a single axis.")
    omitted = [f"PC{i + 1}" for i in columns if i not in varying]
    if omitted:
        notices.append(
            f"Components with zero variance at numerical precision are omitted "
            f"({', '.join(omitted)})."
        )
    return options, " ".join(notices)


def _write_gallery(gallery, images, videos, pca, *, max_columns=None):
    sections = [
        '<section><h2>Mesh PCA</h2><iframe title="Mesh PCA" src="mesh-pca.html" '
        'style="border:0;width:100%;height:780px"></iframe></section>'
    ]
    for title, name in images:
        sections.append(
            f"<section><h2>{html.escape(title)}</h2>"
            f'<a href="figures/{name.replace(".png", ".pdf")}">'
            f'<img loading="lazy" src="figures/{name}" alt="{html.escape(title)}"></a></section>'
        )
    for title, name in videos:
        sections.append(
            f'<section><h2>{html.escape(title)}</h2><video controls preload="metadata" '
            f'loop src="videos/{name}"></video></section>'
        )
    text = (
        '<!doctype html><meta charset="utf-8"><title>PCA Visualization</title><style>'
        "body{font:16px system-ui;background:#f5f8f9;color:#243c47;margin:24px}"
        "section{max-width:1400px;background:white;margin:20px auto;"
        "padding:20px;border-radius:12px}"
        "img,video{width:100%;height:auto}h2{font-size:22px}</style><h1>PCA Visualization</h1>"
    )
    comparison = (
        "<style>main.compare{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));"
        "gap:12px}main.compare section{min-width:0;margin:0}"
        "main.compare iframe{height:500px}</style>"
        '<label><input type="checkbox" onchange="document.querySelector(\'main\').classList.toggle('
        "'compare',this.checked)\"> All side by side</label> "
        '<button id="play-all">Play / Pause all videos</button><main>'
    )
    video_script = r"""</main><script>
const movies=[...document.querySelectorAll('video')];
document.querySelector('#play-all').onclick=()=>{if(!movies.length)return;
let first=movies[0],start=first.paused;
movies.forEach(v=>{v.currentTime=first.currentTime;
if(start)v.play().catch(()=>{});else v.pause()})};
if(movies.length)movies[0].addEventListener('timeupdate',()=>{
if(movies[0].paused)return;movies.slice(1).forEach(v=>{
if(Math.abs(v.currentTime-movies[0].currentTime)>.12)v.currentTime=movies[0].currentTime})});
</script>"""
    (gallery / "index.html").write_text(
        text + comparison + "".join(sections) + video_script, encoding="utf-8"
    )
    scores = pca.scores[:, :max_columns]
    ratios = pca.explained_variance_ratio[: scores.shape[1]]
    if ratios.shape != (scores.shape[1],):
        raise ValueError("Gallery scores must have matching variance labels")
    options, notice = _gallery_axes(pca, scores, ratios)
    items = [
        {
            "id": i + 1,
            "label": str(pca.sample_labels[i])
            if hasattr(pca, "sample_labels")
            else f"Mesh {i + 1}",
            "scores": row.tolist(),
            "image": "data:image/png;base64,"
            + base64.b64encode((gallery / "thumbnails" / f"{i + 1}.png").read_bytes()).decode(),
        }
        for i, row in enumerate(scores)
    ]
    (gallery / "mesh-pca.json").write_text(json.dumps(items, allow_nan=False), encoding="utf-8")
    # The offline document embeds images/data; no network, paths or identity key.
    script = r"""<!doctype html><meta charset="utf-8"><title>Mesh PCA</title>
<style>body{font:15px system-ui;color:#243c47;margin:8px}canvas{width:100%;height:680px;
touch-action:none;cursor:grab}button,select,input{margin:0 12px 8px 0}</style>
<div role="status">NOTICE</div>
<div VISIBILITY>
<label>Axes <select id="axes">OPTIONS</select></label>
<label>Mesh size <input id="size" type="range" min="25" max="140" value="72"></label>
<button id="reset">Reset</button><canvas id="plot" width="1200" height="680"></canvas></div>
<script>
const items=DATA,ratios=RATIOS,canvas=document.getElementById('plot'),ctx=canvas.getContext('2d');
const selector=document.getElementById('axes'),size=document.getElementById('size');
let range,drag,x,y;
function extent(index){
    const values=items.map(item=>item.scores[index]);
    const lo=Math.min(...values),hi=Math.max(...values),pad=(hi-lo)*.2;
    return [lo-pad,hi+pad];
}
function reset(){
    if(!selector.options.length)return;
    if(selector.selectedIndex<0)selector.selectedIndex=0;
    [x,y]=selector.value.split(',').map(Number);
    range=[...extent(x),...(y===undefined ? [-1,1] : extent(y))];
    drag=null;
    canvas.title='';
    draw();
}
function X(v){return 80+(v-range[0])/(range[1]-range[0])*1080}
function Y(v){return y===undefined ? 330 : 610-(v-range[2])/(range[3]-range[2])*560}
function label(i){return 'PC'+(i+1)+' ('+(ratios[i]*100).toFixed(2)+'%)'}
function draw(){
if(!range)return;
ctx.clearRect(0,0,1200,680);
const [a,b,c,d]=range,n=+size.value;
ctx.font='15px system-ui';ctx.fillStyle='#243c47';ctx.strokeStyle='#e1e9ec';
const strip=y===undefined;
if(strip){ctx.beginPath();ctx.moveTo(80,330);ctx.lineTo(1160,330);ctx.stroke()}
for(let j=0;j<=5;j++){
    const v=a+(b-a)*j/5;
    ctx.beginPath();ctx.moveTo(X(v),strip?250:40);ctx.lineTo(X(v),strip?410:610);
    ctx.fillText(v.toPrecision(3),X(v)-20,strip?435:635);
    if(!strip){
        const w=c+(d-c)*j/5;
        ctx.moveTo(80,Y(w));ctx.lineTo(1160,Y(w));ctx.fillText(w.toPrecision(3),8,Y(w)+5);
    }
    ctx.stroke();
}
ctx.fillText(label(x),500,strip?470:670);
if(!strip)ctx.fillText(label(y),8,22);
ctx.save();ctx.beginPath();ctx.rect(80,40,1080,570);ctx.clip();
for(let item of items){let px=X(item.scores[x]),py=Y(item.scores[y]);
if(item.img.naturalWidth)ctx.drawImage(item.img,px-n/2,py-n*3/7,n,n*6/7);
ctx.fillText(item.id,px,py-n*.4)}ctx.restore()}
canvas.onwheel=e=>{if(!range)return;e.preventDefault();let b=canvas.getBoundingClientRect();
let px=(e.clientX-b.left)*1200/b.width,py=(e.clientY-b.top)*680/b.height;
let [a,z,c,d]=range,u=a+(px-80)/1080*(z-a),v=d-(py-50)/560*(d-c),k=e.deltaY>0?1.15:1/1.15;
range=[u+(a-u)*k,u+(z-u)*k,v+(c-v)*k,v+(d-v)*k];draw()};
canvas.onpointerdown=e=>{if(!range)return;drag=[e.clientX,e.clientY,...range];
canvas.setPointerCapture(e.pointerId)};
canvas.onpointermove=e=>{let b=canvas.getBoundingClientRect();
if(!drag){canvas.title='';if(!range)return;
let px=(e.clientX-b.left)*1200/b.width,py=(e.clientY-b.top)*680/b.height;
let n=+size.value;
for(let item of [...items].reverse()){let gx=X(item.scores[x]),gy=Y(item.scores[y]);
if(Math.abs(px-gx)<=n/2&&Math.abs(py-gy)<=n*3/7){canvas.title=item.label;break}}return}
let dx=(e.clientX-drag[0])/b.width*1200/1080*(drag[3]-drag[2]);
let dy=(e.clientY-drag[1])/b.height*680/560*(drag[5]-drag[4]);
range=[drag[2]-dx,drag[3]-dx,drag[4]+dy,drag[5]+dy];draw()};
canvas.onpointerup=()=>drag=null;canvas.onpointercancel=()=>drag=null;
items.forEach(item=>{item.img=new Image();item.img.onload=draw;item.img.src=item.image});
selector.onchange=reset;size.oninput=draw;
window.addEventListener('pageshow',reset);
document.getElementById('reset').onclick=reset;reset();
</script>"""
    encoded_items = (
        json.dumps(items, allow_nan=False).replace("<", "\\u003c").replace(">", "\\u003e")
    )
    # Substitute the template before inserting user labels/base64: specimen IDs
    # may themselves contain words such as RATIOS or DATA.
    script = (
        script.replace("OPTIONS", options, 1)
        .replace("NOTICE", notice, 1)
        .replace("VISIBILITY", "" if options else "hidden", 1)
        .replace("RATIOS", json.dumps(ratios.tolist(), allow_nan=False), 1)
        .replace("DATA", encoded_items, 1)
    )
    (gallery / "mesh-pca.html").write_text(script, encoding="utf-8")


def _archive_gallery(gallery: Path, target: Path) -> None:
    """Reject unexpected scientific/log/identity files before creating a share archive."""
    files = []
    for path in sorted(gallery.rglob("*")):
        if path.is_symlink():
            raise ValueError("Sharing gallery must not contain symbolic links")
        if not path.is_file():
            continue
        relative = path.relative_to(gallery)
        allowed = relative.as_posix() in {
            "index.html",
            "mesh-pca.html",
            "mesh-pca.json",
            "mesh-view.json",
        }
        allowed |= len(relative.parts) == 2 and (
            (relative.parts[0] == "figures" and path.suffix in {".png", ".pdf"})
            or (relative.parts[0] == "thumbnails" and path.suffix == ".png")
            or (relative.parts[0] == "videos" and path.suffix == ".mp4")
        )
        if not allowed:
            raise ValueError("Unexpected file in presentation-only sharing gallery")
        files.append(path)
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(gallery.parent).as_posix())
    with zipfile.ZipFile(target) as archive:
        if archive.testzip() is not None:
            raise ValueError("Sharing archive did not verify")
