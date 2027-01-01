"""Dependency-free preflight inspection for legacy VTK surface meshes."""

from __future__ import annotations

import hashlib
import math
import re
import struct
import threading
from array import array
from collections import OrderedDict
from collections.abc import Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace
from io import BytesIO
from numbers import Integral, Real
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

from diffeoforge.config import ConfigurationError, InputSummary

if TYPE_CHECKING:
    import numpy as np

_HEADER_RE = re.compile(rb"# vtk DataFile Version\s+([0-9]+\.[0-9]+)", re.IGNORECASE)
_POINTS_RE = re.compile(rb"POINTS\s+(\d{1,20})\s+(float|double)", re.IGNORECASE)
_POLYGONS_RE = re.compile(rb"POLYGONS\s+(\d{1,20})\s+(\d{1,20})", re.IGNORECASE)
_FIELD_RE = re.compile(rb"FIELD\s+\S+\s+\d+", re.IGNORECASE)
_ATTRIBUTES_RE = re.compile(
    rb"(?:POINT_DATA|CELL_DATA)\s+\d+|METADATA", re.IGNORECASE,
)
_METADATA_CACHE: OrderedDict[str, MeshMetadata] = OrderedDict()
_METADATA_LOCK = threading.Lock()


@dataclass(frozen=True)
class MeshMetadata:
    """Observable geometry and integrity metadata for one VTK mesh."""

    path: str
    bytes: int
    sha256: str
    vtk_version: str
    encoding: str
    dataset_type: str
    points: int
    cells: int
    triangular: bool
    bounds: tuple[float, float, float, float, float, float]
    bounding_box_extents: tuple[float, float, float]
    bounding_box_diagonal: float

    def as_manifest(self) -> dict[str, object]:
        """Return a JSON-serializable representation."""

        value = asdict(self)
        value["bounds"] = list(self.bounds)
        value["bounding_box_extents"] = list(self.bounding_box_extents)
        return value


@dataclass(frozen=True)
class TriangleMesh:
    """Complete dependency-free geometry from one supported VTK surface."""

    vertices: tuple[tuple[float, float, float], ...]
    triangles: tuple[tuple[int, int, int], ...]


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest of *path* without loading it all into memory."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class _VTKReader:
    """Read the exact declared arrays, hashing the same bytes as we validate.

    Inventory and topology checks discard unneeded rows as they go. In
    particular, file-supplied counts never determine an allocation size.
    """

    _BLOCK = 64 * 1024

    def __init__(self, stream: BinaryIO, path: Path):
        self.stream = stream
        self.path = path
        self.digest = hashlib.sha256()
        self.size = 0

    def _read(self, size: int, *, line: bool = False) -> bytes:
        data = self.stream.readline(size) if line else self.stream.read(size)
        self.digest.update(data)
        self.size += len(data)
        return data

    def _line(self, *, skip_blank=True) -> bytes:
        while True:
            data = self._read(self._BLOCK, line=True)
            if len(data) == self._BLOCK and not data.endswith(b"\n"):
                raise ConfigurationError(f"Overlong VTK section header: {self.path}")
            if not data or data.strip() or not skip_blank:
                return data.strip()

    def _ascii_values(self, count: int, label: str, convert):
        # A writer may wrap arrays anywhere between values, or put the
        # entire array on one line. Keep only the unfinished token.
        carry = b""
        while count:
            block = self._read(self._BLOCK, line=True)
            data = carry + block
            if not data:
                raise ConfigurationError(f"ASCII VTK {label} payload is truncated: {self.path}")
            tokens = data.split()
            carry = b""
            if len(block) == self._BLOCK and not block[-1:].isspace():
                carry = tokens.pop()
                if len(carry) > self._BLOCK:
                    raise ConfigurationError(f"Overlong VTK {label} value: {self.path}")
            if len(tokens) > count or (len(tokens) == count and carry):
                raise ConfigurationError(f"Excess values in VTK {label} payload: {self.path}")
            count -= len(tokens)
            if b"_" in data:
                raise ConfigurationError(f"Invalid ASCII VTK {label} value: {self.path}")
            try:
                yield from map(convert, tokens)
            except ValueError as error:
                raise ConfigurationError(
                    f"Could not parse ASCII VTK {label}: {self.path}"
                ) from error

    def _after_attributes(self, declaration):
        # VTK writers can prepend FIELD data to POINTS or attach component
        # metadata to a completed point array. Ignore these optional blocks
        # only at section boundaries, never search the geometry payloads.
        while True:
            line = self._read(self._BLOCK, line=True)
            if not line:
                return None
            if len(line) == self._BLOCK and not line.endswith(b"\n"):
                while line and not line.endswith(b"\n"):
                    line = self._read(self._BLOCK, line=True)
                continue
            match = declaration.fullmatch(line.strip())
            if match:
                return match

    def rows(self, count: int, columns: int, code: str, label: str):
        if self.encoding == "ASCII":
            convert = float if code in {"f", "d"} else int
            values = self._ascii_values(count * columns, label, convert)
            yield from zip(*([values] * columns), strict=True)
            return
        record = struct.Struct(f">{columns}{code}")
        while count:
            rows = min(count, self._BLOCK // record.size)
            block = self._read(rows * record.size)
            if len(block) != rows * record.size:
                raise ConfigurationError(f"Binary VTK {label} payload is truncated: {self.path}")
            yield from record.iter_unpack(block)
            count -= rows

    def point_header(self) -> str:
        header = _HEADER_RE.fullmatch(self._line(skip_blank=False))
        self._line(skip_blank=False)  # Title, including an empty one.
        encoding = self._line().upper()
        dataset = self._line().upper().split()
        line = self._line()
        declaration = (self._after_attributes(_POINTS_RE) if _FIELD_RE.fullmatch(line)
                       else _POINTS_RE.fullmatch(line))
        if (header is None or encoding not in {b"ASCII", b"BINARY"}
                or dataset != [b"DATASET", b"POLYDATA"] or declaration is None):
            raise ConfigurationError(
                f"VTK mesh must be legacy PolyData with a POINTS section: {self.path}"
            )
        self.version = header[1].decode("ascii").strip()
        self.encoding = encoding.decode("ascii")
        self.point_count = int(declaration[1])
        if not self.point_count:
            raise ConfigurationError(f"VTK mesh contains no points: {self.path}")
        return declaration[2].lower().decode("ascii")

    def points(self, vertices):
        code = "f" if self.point_header() == "float" else "d"
        minima = [math.inf] * 3
        maxima = [-math.inf] * 3
        for row in self.rows(self.point_count, 3, code, "POINTS"):
            for axis, value in enumerate(row):
                if not math.isfinite(value):
                    raise ConfigurationError(f"Non-finite VTK coordinates: {self.path}")
                minima[axis] = min(minima[axis], value)
                maxima[axis] = max(maxima[axis], value)
            if vertices is not None:
                vertices.append(row)
        return tuple(v for pair in zip(minima, maxima, strict=True) for v in pair)

    def _integer_type(self, name: bytes) -> str:
        fields = self._line().lower().split()
        if len(fields) == 2 and fields[0] == name:
            if fields[1] in {b"vtktypeint32", b"int"}:
                return "i"
            if fields[1] in {b"vtktypeint64", b"long"}:
                return "q"
        raise ConfigurationError(
            f"Missing or invalid VTK 5.1 {name.decode().upper()} declaration: {self.path}"
        )

    def polygons(self, triangles) -> int:
        line = self._line()
        declaration = (self._after_attributes(_POLYGONS_RE) if line.upper() == b"METADATA"
                       else _POLYGONS_RE.fullmatch(line))
        if declaration is None:
            raise ConfigurationError(f"Expected POLYGONS after VTK point coordinates: {self.path}")
        count, size = int(declaration[1]), int(declaration[2])
        if count <= 0 or size <= 0:
            raise ConfigurationError(f"VTK mesh contains no polygons: {self.path}")

        if size == 4 * count:
            # Classic cells prefix each row with its own vertex count.
            records = self.rows(count, 4, "i", "POLYGONS")
        elif size == 3 * (count - 1):
            # In VTK 5.1 the first header count includes the final offset.
            code = self._integer_type(b"offsets")
            for index, (offset,) in enumerate(self.rows(count, 1, code, "OFFSETS")):
                if offset != 3 * index:
                    raise ConfigurationError(f"Invalid VTK triangle offsets: {self.path}")
            count -= 1
            code = self._integer_type(b"connectivity")
            records = self.rows(count, 3, code, "CONNECTIVITY")
        else:
            raise ConfigurationError(
                f"VTK POLYGONS are not exclusively triangular or size is invalid: {self.path}"
            )
        for row in records:
            if len(row) == 4:
                if row[0] != 3:
                    raise ConfigurationError(
                        f"VTK POLYGONS are not exclusively triangular: {self.path}"
                    )
                row = row[1:]
            a, b, c = row
            if min(row) < 0 or max(row) >= self.point_count:
                raise ConfigurationError(f"VTK triangle index is out of range: {self.path}")
            if a == b or b == c or c == a:
                raise ConfigurationError(f"VTK triangle has a repeated vertex index: {self.path}")
            if triangles is not None:
                triangles.append(row)

        # Attributes may follow the surface. Another number, binary record or
        # geometry block would contradict the validated declarations.
        tail = self._line()
        if tail:
            if not (_ATTRIBUTES_RE.fullmatch(tail) or _FIELD_RE.fullmatch(tail)):
                raise ConfigurationError(f"Unexpected data after VTK connectivity: {self.path}")
            while self._read(self._BLOCK):
                pass
        return count

    def inspect(self, *, vertices=None, triangles=None) -> MeshMetadata:
        bounds = self.points(vertices)
        extents = (bounds[1] - bounds[0], bounds[3] - bounds[2], bounds[5] - bounds[4])
        diagonal = math.sqrt(sum(value * value for value in extents))
        if not math.isfinite(diagonal) or diagonal <= 0:
            raise ConfigurationError(f"VTK mesh has a degenerate bounding box: {self.path}")
        cells = self.polygons(triangles)
        return MeshMetadata(
            path=str(self.path),
            bytes=self.size,
            sha256=self.digest.hexdigest(),
            vtk_version=self.version,
            encoding=self.encoding,
            dataset_type="POLYDATA",
            points=self.point_count,
            cells=cells,
            triangular=True,
            bounds=bounds,
            bounding_box_extents=extents,
            bounding_box_diagonal=diagonal,
        )


def _cache_vtk_metadata(metadata: MeshMetadata) -> None:
    with _METADATA_LOCK:
        _METADATA_CACHE[metadata.sha256] = metadata
        _METADATA_CACHE.move_to_end(metadata.sha256)
        while len(_METADATA_CACHE) > 256:
            _METADATA_CACHE.popitem(last=False)


def inspect_vtk(path: Path | str, *, expected_sha256: str | None = None) -> MeshMetadata:
    """Reuse bounded scalar metadata after a fresh streaming content hash.

    Repeated project/pilot preparation never retains a mesh cohort or reparses
    unchanged coordinates merely to rediscover counts and bounds. Fresh hashes
    remain mandatory; stat/mtime alone never establish scientific identity.
    """
    source = Path(path).resolve()
    try:
        before = source.stat()
        digest = sha256_file(source)
        if expected_sha256 is not None and digest != expected_sha256:
            raise ConfigurationError(f"Protected artifact checksum mismatch: {source}")
        with _METADATA_LOCK:
            cached = _METADATA_CACHE.get(digest)
            if cached is not None:
                _METADATA_CACHE.move_to_end(digest)
        if cached is None:
            cached = _inspect_vtk_uncached(source)
        after = source.stat()
        if (cached.sha256 != digest or cached.bytes != after.st_size
                or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)):
            raise ConfigurationError(f"VTK mesh changed during inspection: {source}")
        _cache_vtk_metadata(cached)
        return replace(cached, path=str(source))
    except OSError as error:
        raise ConfigurationError(f"Could not read VTK mesh {source}: {error}") from error


def _inspect_vtk_uncached(path: Path, *, triangles=None) -> MeshMetadata:
    """Inventory one legacy VTK surface without retaining the arrays."""
    with path.open("rb") as stream:
        return _VTKReader(stream, path).inspect(triangles=triangles)


def _inspect_vtk_bytes(
    raw: bytes,
    mesh_path: Path,
    *,
    with_geometry: bool = False,
) -> tuple[MeshMetadata, TriangleMesh | None]:
    reader = _VTKReader(BytesIO(raw), mesh_path)
    if not with_geometry:
        return reader.inspect(), None
    vertices, triangles = [], []
    metadata = reader.inspect(vertices=vertices, triangles=triangles)
    return metadata, TriangleMesh(vertices=tuple(vertices), triangles=tuple(triangles))


def read_vtk_topology(
    path: Path | str,
) -> tuple[MeshMetadata, tuple[tuple[int, int, int], ...]]:
    """Read ordered triangles and metadata from the same stream, discarding coordinates."""
    source = Path(path).resolve()
    triangles = []
    try:
        before = source.stat()
        metadata = _inspect_vtk_uncached(source, triangles=triangles)
        after = source.stat()
    except OSError as error:
        raise ConfigurationError(f"Could not read VTK mesh {source}: {error}") from error
    if metadata.bytes != after.st_size or (before.st_size, before.st_mtime_ns) != (
        after.st_size, after.st_mtime_ns
    ):
        raise ConfigurationError(f"VTK mesh changed during inspection: {source}")
    _cache_vtk_metadata(metadata)
    return metadata, tuple(triangles)


def vtk_point_type(path: Path) -> str:
    """Return the scalar type VTK will apply before handing points to the solver."""
    try:
        with path.open("rb") as stream:
            return _VTKReader(stream, path).point_header()
    except OSError as error:
        raise ConfigurationError(f"Could not read VTK mesh {path}: {error}") from error


def read_vtk_points(path: Path | str) -> tuple[tuple[float, float, float], ...]:
    """Read coordinates only, including landmark point clouds without cells."""
    source = Path(path).resolve()
    vertices = []
    try:
        with source.open("rb") as stream:
            _VTKReader(stream, source).points(vertices)
    except OSError as error:
        raise ConfigurationError(f"Could not read VTK mesh {source}: {error}") from error
    return tuple(vertices)


_PARSED = ContextVar("verified_vtk_snapshots", default=None)


@contextmanager
def reuse_vtk_snapshots():
    """Keep immutable tuples for one check only. Every lookup rereads all bytes."""
    entries = OrderedDict()
    token = _PARSED.set(entries)
    try:
        yield
    finally:
        entries.clear()
        _PARSED.reset(token)


def _read_vtk_polydata_bytes(raw: bytes, path: Path) -> tuple[MeshMetadata, TriangleMesh]:
    """Derive validated metadata and geometry from the same immutable snapshot."""
    entries = _PARSED.get()
    if entries is not None:
        digest = hashlib.sha256(raw).hexdigest()
        if digest in entries:
            entries.move_to_end(digest)
            metadata, geometry, _ = entries[digest]
            return replace(metadata, path=str(path)), geometry
    metadata, geometry = _inspect_vtk_bytes(raw, path, with_geometry=True)
    assert geometry is not None
    _cache_vtk_metadata(metadata)
    if entries is not None:
        # Conservative allowance for nested tuples, row pointers and three
        # Python scalars per xyz/face. Oversized surfaces are still validated.
        cost = (metadata.points + metadata.cells) * 224
        budget = 256 * 1024**2
        if cost <= budget:
            used = sum(row[2] for row in entries.values())
            while entries and (used + cost > budget or len(entries) >= 8):
                used -= entries.popitem(last=False)[1][2]
            entries[metadata.sha256] = metadata, geometry, cost
    return metadata, geometry


def read_vtk_polydata_with_metadata(path: Path | str) -> tuple[MeshMetadata, TriangleMesh]:
    """Read legacy VTK PolyData metadata and geometry from one byte snapshot."""
    mesh_path = Path(path).resolve()
    try:
        before = mesh_path.stat()
        raw = mesh_path.read_bytes()
        after = mesh_path.stat()
    except OSError as error:
        raise ConfigurationError(f"Could not read VTK mesh {mesh_path}: {error}") from error
    if len(raw) != after.st_size or (before.st_size, before.st_mtime_ns) != (
        after.st_size, after.st_mtime_ns
    ):
        raise ConfigurationError(f"VTK mesh changed during inspection: {mesh_path}")
    return _read_vtk_polydata_bytes(raw, mesh_path)


class _PackedRows:
    """Keep only the actual numeric payload while the standard reader validates it."""

    def __init__(self, code: str):
        self.values = array(code)

    def append(self, row):
        self.values.extend(row)


def read_vtk_arrays_with_metadata(
    path: Path | str,
) -> tuple[MeshMetadata, np.ndarray, np.ndarray]:
    """Read full validated geometry and its digest from one stream, without row tuples."""
    import numpy as np

    source = Path(path).resolve()
    vertices, faces = _PackedRows("d"), _PackedRows("q")
    try:
        before = source.stat()
        with source.open("rb") as stream:
            metadata = _VTKReader(stream, source).inspect(vertices=vertices, triangles=faces)
        after = source.stat()
    except OSError as error:
        raise ConfigurationError(f"Could not read VTK mesh {source}: {error}") from error
    if metadata.bytes != after.st_size or (before.st_size, before.st_mtime_ns) != (
        after.st_size, after.st_mtime_ns
    ):
        raise ConfigurationError(f"VTK mesh changed during inspection: {source}")
    return (
        metadata,
        np.asarray(vertices.values, dtype=np.float64).reshape(metadata.points, 3),
        np.asarray(faces.values, dtype=np.int64).reshape(metadata.cells, 3),
    )


def read_vtk_polydata(path: Path | str) -> TriangleMesh:
    """Return vertices and triangle connectivity from supported legacy VTK PolyData."""
    _, geometry = read_vtk_polydata_with_metadata(path)
    return geometry


def write_vtk_polydata(
    path: Path | str,
    vertices: Sequence[Sequence[Real]],
    triangles: Sequence[Sequence[Integral]],
    *,
    title: str = "DiffeoForge surface",
    reverse_winding: bool = False,
) -> Path:
    """Write deterministic, exclusive ASCII legacy VTK triangular PolyData.

    Validation and output are deliberately streamed over the supplied sequences.
    The former implementation materialized normalized copies of every vertex,
    triangle, and output line at once, which multiplied peak memory for legitimate
    high-resolution cohorts during landmark-GPA preparation.
    """

    destination = Path(path).resolve()
    if not isinstance(title, str) or not title.strip() or "\n" in title or "\r" in title:
        raise ValueError("title must be a non-empty single line")
    try:
        title.encode("ascii")
    except UnicodeEncodeError as error:
        raise ValueError("title must contain only ASCII characters") from error
    if len(vertices) == 0 or any(len(vertex) != 3 for vertex in vertices):
        raise ValueError("vertices must have shape (n, 3)")
    try:
        for vertex in vertices:
            if not all(math.isfinite(float(value)) for value in vertex):
                raise ValueError("vertices must contain only finite values")
    except (TypeError, ValueError) as error:
        if isinstance(error, ValueError) and "finite" in str(error):
            raise
        raise TypeError("vertices must be a sequence of numeric rows") from error
    if len(triangles) == 0:
        raise ValueError("triangles must contain at least one face")
    maximum_index = len(vertices) - 1
    try:
        for triangle in triangles:
            if len(triangle) != 3:
                raise ValueError("triangles must have shape (n, 3)")
            if any(
                isinstance(index, bool) or not isinstance(index, Integral)
                for index in triangle
            ):
                raise TypeError("triangle indices must be integers")
            if min(triangle) < 0 or max(triangle) > maximum_index:
                raise ValueError("triangles contain an out-of-range vertex index")
            if len(set(triangle)) != 3:
                raise ValueError("triangles contain a repeated vertex index")
    except TypeError as error:
        if "triangle indices" in str(error):
            raise
        raise TypeError("triangles must be a sequence of integer rows") from error

    def coordinate(value: float) -> str:
        return format(0.0 if value == 0.0 else value, ".17g")

    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="ascii", newline="\n") as handle:
        handle.write("# vtk DataFile Version 3.0\n")
        handle.write(f"{title.strip()}\n")
        handle.write("ASCII\nDATASET POLYDATA\n")
        handle.write(f"POINTS {len(vertices)} double\n")
        for vertex in vertices:
            handle.write(" ".join(coordinate(float(value)) for value in vertex))
            handle.write("\n")
        handle.write(f"POLYGONS {len(triangles)} {len(triangles) * 4}\n")
        for a, b, c in triangles:
            if reverse_winding:
                b, c = c, b
            handle.write(f"3 {int(a)} {int(b)} {int(c)}\n")
    return destination


def inspect_inputs(summary: InputSummary) -> tuple[MeshMetadata, tuple[MeshMetadata, ...]]:
    """Inspect the template and every selected subject in stable order."""

    template = inspect_vtk(summary.template)
    subjects = tuple(inspect_vtk(path) for path in summary.subjects)
    return template, subjects
