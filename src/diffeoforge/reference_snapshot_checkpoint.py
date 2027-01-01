"""Read numeric snapshot blocks without importing classes from native pickle files."""

import hashlib
import io
import json
import math
import pickle
import pickletools

import numpy as np

from diffeoforge.config import ConfigurationError
from diffeoforge.reference_guarded_checkpoint import _ARRAY_TYPE, _Dtype
from diffeoforge.reference_optimizer_state import OPTIMIZER_KEY


def _values(raw, dtype, shape, order):
    if (type(raw) not in (bytes, bytearray) or type(dtype) is not _Dtype or not dtype.ready
            or type(shape) is not tuple or len(shape) > 3 or order not in ("C", "F")
            or any(type(n) is not int or n <= 0 for n in shape)
            or math.prod(shape) * 8 != len(raw)):
        raise ValueError("Invalid snapshot shape, storage or dtype")
    array = np.frombuffer(raw, dtype="<f8").reshape(shape, order=order)
    array.setflags(write=False)
    if not np.isfinite(array).all():
        raise ValueError("Nonfinite snapshot")
    return array


class _Block:
    """Inert proxy for protocol 4 array BUILD and protocol 5 buffer references."""

    def __init__(self):
        self.array = None

    def __setstate__(self, state):
        version, shape, dtype, fortran, raw = state
        if self.array is not None or version != 1 or type(fortran) is not bool:
            raise ValueError("Invalid snapshot array header")
        self.array = _values(raw, dtype, shape, "F" if fortran else "C")


def _block(subtype, shape, dtype):
    if subtype is not _ARRAY_TYPE or shape != (0,) or dtype != b"b":
        raise ValueError("Invalid snapshot array construction")
    return _Block()


def _buffer(raw, dtype, shape, order):
    result = _Block()
    result.array = _values(raw, dtype, shape, order)
    return result


def _scalar(dtype, raw):
    return float(_values(raw, dtype, (), "C"))


class _Reader(pickle.Unpickler):
    def find_class(self, module, name):
        module = module.replace("numpy._core.", "numpy.core.")
        allowed = {
            ("numpy", "ndarray"): _ARRAY_TYPE,
            ("numpy", "dtype"): _Dtype,
            ("numpy.core.multiarray", "_reconstruct"): _block,
            ("numpy.core.multiarray", "scalar"): _scalar,
            ("numpy.core.numeric", "_frombuffer"): _buffer,
        }
        try:
            return allowed[module, name]
        except KeyError as exc:
            raise ValueError("Unsupported snapshot object") from exc


def _array(block):
    if type(block) is not _Block or block.array is None:
        raise ValueError("Missing numeric block")
    return block.array


def _number(value):
    if type(value) is _Block:
        array = _array(value)
        if array.shape:
            raise ValueError("Expected scalar objective")
        return float(array)
    if type(value) is not float or not math.isfinite(value):
        raise ValueError("Expected finite Float64 scalar")
    return value


def _decode(raw):
    # No extension registry, persistent references, arbitrary constructors,
    # out-of-band buffers or memo indices selected by the file.
    allowed = set((
        "PROTO FRAME MEMOIZE MARK EMPTY_DICT EMPTY_TUPLE EMPTY_LIST APPENDS APPEND "
        "SETITEM SETITEMS BININT BININT1 BININT2 LONG1 BINFLOAT SHORT_BINUNICODE "
        "BINUNICODE NONE NEWFALSE NEWTRUE TUPLE TUPLE1 TUPLE2 TUPLE3 BINGET LONG_BINGET "
        "SHORT_BINBYTES BINBYTES BINBYTES8 BYTEARRAY8 STACK_GLOBAL REDUCE BUILD STOP"
    ).split())
    for i, (op, argument, position) in enumerate(pickletools.genops(raw)):
        if (i > 10000 or op.name not in allowed
                or (i == 0 and (op.name != "PROTO" or argument not in (4, 5)))
                or (op.name == "STOP" and position != len(raw) - 1)):
            raise ValueError("Unsupported snapshot encoding")
    return _Reader(io.BytesIO(raw)).load()


def _signature(parameters):
    digest = hashlib.sha256()
    for name, value in sorted(parameters.items()):
        header = json.dumps([name, value.dtype.str, value.shape], separators=(",", ":"))
        digest.update((header + "\n").encode())
        digest.update(np.ascontiguousarray(value).view(np.uint8))
    return digest.hexdigest()


def _check_curvature(pairs, free, iteration):
    count = min(10, (64 * 1024**2) // (2 * sum(v.nbytes for v in free.values())))
    if type(pairs) is not list or len(pairs) > min(iteration, count):
        raise ValueError("Invalid snapshot history length")
    for pair in pairs:
        if type(pair) is not tuple or len(pair) != 2:
            raise ValueError("Invalid snapshot curvature pair")
        for block in pair:
            if (type(block) is not dict or set(block) != set(free)
                    or any(_array(block[k]).shape != v.shape for k, v in free.items())):
                raise ValueError("Invalid snapshot history block")
        s, y = pair
        with np.errstate(over="raise", invalid="raise"):
            dot = math.fsum(float(np.sum(_array(s[k]) * _array(y[k]))) for k in sorted(free))
        if not math.isfinite(dot) or dot <= 0.:
            raise ValueError("Nonpositive snapshot curvature")


def read_blocks(path, expected, iteration, signature, subjects, *, curvature=False):
    """Check integrity, block layout and next-step state before returning any arrays."""
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ConfigurationError("Snapshot checkpoint checksum mismatch.")
    try:
        payload = _decode(raw)
        opt = payload[OPTIMIZER_KEY]
        free = {k: _array(v) for k, v in payload["current_parameters"].items()}
        frozen = payload.get("diffeoforge_fixed_parameters_v1", {})
        fixed = {k: _array(v) for k, v in frozen.items()}
        parameters = {**free, **fixed}
        gradients = {k: _array(v) for k, v in opt["gradient"].items()}
        steps = {k: _number(v) for k, v in opt["step"].items()}
        if (type(iteration) is not int or iteration < 0
                or type(payload["current_iteration"]) is not int
                or payload["current_iteration"] != iteration
                or type(opt["iteration"]) is not int or opt["iteration"] != iteration
                or opt["signature"] != signature or opt["parameters_sha256"] != _signature(free)
                or set(free).intersection(fixed)
                or set(parameters) != {"landmark_points", "control_points", "momenta"}
                or not free or set(free) != set(gradients) or set(free) != set(steps)
                or any(steps[k] <= 0 or gradients[k].shape != v.shape for k, v in free.items())
                or any(parameters[k].shape[1:] != (3,)
                       for k in ("landmark_points", "control_points"))
                or parameters["momenta"].shape != (subjects, len(parameters["control_points"]), 3)):
            raise ValueError("Snapshot optimizer state mismatch")
        if curvature:
            _check_curvature(opt["pairs"], free, iteration)
        elif "pairs" in opt:
            raise ValueError("Unexpected joint optimizer history")
        return {
            "parameters": parameters, "gradient": gradients, "step": steps,
            "stopping": payload.get("diffeoforge_stopping_v1"),
            "initial_objective": _number(opt["initial_log_likelihood"]),
            "attachment": _number(opt["attachment"]), "regularity": _number(opt["regularity"]),
        }
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError,
            EOFError, pickle.UnpicklingError) as exc:
        raise ConfigurationError("Invalid numeric snapshot checkpoint.") from exc
