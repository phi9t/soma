"""Bounded NumPy measurements for a suspended debugger frame."""
import math
import numpy as np

MAX_SAMPLES = 8192
PREVIEW_SIDE = 48
NUMERIC_KINDS = frozenset("biufc")


def _positions(length, limit):
    if length <= limit:
        return np.arange(length, dtype=np.intp)
    # Include both endpoints, even for strided and broadcast views.
    return np.fromiter((i * (length - 1) // (limit - 1) for i in range(limit)),
                       dtype=np.intp, count=limit)


def _sample(plane, indices):
    if not indices.size:
        return np.empty(0, dtype=plane.dtype)
    if plane.ndim == 0:
        return plane.reshape(1)
    return plane[np.unravel_index(indices, plane.shape)]


def _display_values(values):
    if values.dtype.kind == "c":
        with np.errstate(over="ignore"):
            return np.abs(values.astype(np.complex128, copy=False))
    return values


def _number(value):
    if isinstance(value, (int, np.integer, np.bool_)):
        number = int(value)
        # Preserve exact extrema outside JavaScript's safe integer range.
        return str(number) if abs(number) > 2**53 - 1 else number
    return float(value)


def _finite_statistics(raw, count):
    values = _display_values(raw)
    finite = values[np.isfinite(values)]
    stats = {"count": count, "sampled": int(raw.size), "finite": int(finite.size),
             "nan": int(np.count_nonzero(np.isnan(values))),
             "posinf": int(np.count_nonzero(np.isposinf(values))),
             "neginf": int(np.count_nonzero(np.isneginf(values))),
             "min": None, "max": None, "mean": None}
    histogram = {"centers": [], "counts": []}
    if not finite.size:
        return stats, histogram
    smallest, largest = finite.min(), finite.max()
    stats.update(min=_number(smallest), max=_number(largest))
    # Scaling prevents an overflowing sum or bin width for large finite doubles.
    floats = finite.astype(np.float64)
    scale = max(abs(float(smallest)), abs(float(largest))) or 1.0
    normalized = floats / scale
    stats["mean"] = float(np.mean(normalized)) * scale
    unique, exact_counts = np.unique(floats, return_counts=True)
    if unique.size <= 24:
        return stats, {"centers": unique.tolist(), "counts": exact_counts.tolist()}
    # Construct bins in [0,1]. NumPy can otherwise reject a narrow finite
    # range whose 24 bin edges round to the same representable number.
    low = normalized.min()
    span = normalized.max() - low
    counts, edges = np.histogram((normalized - low) / span, bins=24, range=(0., 1.))
    centers = (low + (edges[:-1] * 0.5 + edges[1:] * 0.5) * span) * scale
    histogram.update(centers=centers.tolist(), counts=counts.tolist())
    return stats, histogram


def _json_values(data):
    values = _display_values(data).astype(np.float64)
    # JSON null preserves gaps in a chart containing NaN or infinity.
    return np.where(np.isfinite(values), values.astype(object), None).tolist()


def _preview(plane):
    if plane.ndim == 0:
        return {"kind": "scalar", "values": _json_values(plane)}
    if plane.ndim == 1:
        x = _positions(plane.size, 256)
        return {"kind": "line", "x": x.tolist(), "values": _json_values(plane[x])}
    y = _positions(plane.shape[0], PREVIEW_SIDE)
    x = _positions(plane.shape[1], PREVIEW_SIDE)
    return {"kind": "matrix", "x": x.tolist(), "y": y.tolist(),
            "values": _json_values(plane[np.ix_(y, x)])}


def _compare(left, right):
    mask = np.isfinite(left) & np.isfinite(right)
    a, b = left[mask], right[mask]
    answer = {"sampled": int(left.size), "finitePairs": int(a.size),
              "maxAbs": None, "rmse": None}
    if not a.size:
        return answer
    if a.dtype.kind in "biu" and b.dtype.kind in "biu":
        # Python integer differences preserve small errors in large counters.
        diff = np.fromiter((abs(int(x) - int(y)) for x, y in zip(a, b)),
                           dtype=float, count=a.size)
    else:
        dtype = np.complex128 if a.dtype.kind == "c" or b.dtype.kind == "c" else np.float64
        with np.errstate(over="ignore", invalid="ignore"):
            diff = np.abs(a.astype(dtype) - b.astype(dtype))
    maximum = float(np.max(diff))
    if math.isinf(maximum):
        # Opposite finite floats can exceed the maximum representable distance
        # even when their root-mean-square distance is representable.
        scale = max(float(np.max(np.abs(a.real))), float(np.max(np.abs(b.real))),
                    float(np.max(np.abs(a.imag))), float(np.max(np.abs(b.imag))))
        with np.errstate(over="ignore", invalid="ignore"):
            scaled = np.abs(a.astype(dtype) / scale - b.astype(dtype) / scale)
            maximum = float(np.max(scaled)) * scale
            rms = float(np.sqrt(np.mean(scaled**2))) * scale
        answer.update(maxAbs="∞" if math.isinf(maximum) else maximum,
                      rmse="∞" if math.isinf(rms) else rms)
    else:
        rms = maximum * float(np.sqrt(np.mean((diff / maximum)**2))) if maximum else 0.
        answer.update(maxAbs=maximum, rmse=rms)
    return answer


def inspect_array(value, arguments, reference=None):
    """Inspect one plane. Leading-axis indices select a slice from an N-D array."""
    if not isinstance(value, np.ndarray):
        raise TypeError("Select a NumPy array")
    array = np.asarray(value)
    leading = array.shape[:-2]
    indices = arguments.get("indices", [0] * len(leading))
    if not isinstance(indices, list) or len(indices) != len(leading):
        raise ValueError("Supply one index per leading axis")
    for index, length in zip(indices, leading):
        if type(index) is not int or index < 0 or index >= max(1, length):
            raise ValueError("Slice index is outside this array")
    info = {"shape": list(array.shape), "dtype": str(array.dtype),
            "strides": list(array.strides), "nbytes": array.nbytes,
            "cContiguous": bool(array.flags.c_contiguous),
            "fContiguous": bool(array.flags.f_contiguous),
            "indices": indices, "planeShape": list(array.shape[-2:]),
            "supported": array.dtype.kind in NUMERIC_KINDS and array.dtype.itemsize <= (16 if array.dtype.kind == "c" else 8),
            "magnitude": array.dtype.kind == "c"}
    if not info["supported"]:
        info["message"] = "This dtype has no browser numerical preview."
        return info
    if 0 in leading:
        info["message"] = "A leading axis is empty. This array has no slice to inspect."
        return info
    selection = tuple(indices) if indices else Ellipsis
    plane = np.asarray(array[selection])
    positions = _positions(plane.size, MAX_SAMPLES)
    raw = _sample(plane, positions)
    info["stats"], info["histogram"] = _finite_statistics(raw, plane.size)
    info["preview"] = _preview(plane)
    if reference is not None:
        if not isinstance(reference, np.ndarray):
            raise TypeError("The comparison requires a second NumPy array")
        other = np.asarray(reference)
        if other.shape != array.shape or other.dtype.kind not in NUMERIC_KINDS:
            raise ValueError("Compare numeric arrays with the same shape")
        info["comparison"] = _compare(raw, _sample(np.asarray(other[selection]), positions))
    return info
