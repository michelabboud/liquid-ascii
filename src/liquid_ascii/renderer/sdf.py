"""
Signed Distance Function (SDF) primitives and operations.

Based on Inigo Quilez's SDF functions: https://iquilezles.org/articles/distfunctions/
Provides both scalar and NumPy-vectorized primitives/operations for high-FPS
3D shape composition and CPU raymarching.
"""

from typing import Union

import numpy as np

# Type aliases for clarity
Vec3 = Union[np.ndarray, tuple[float, float, float]]


def _to_array(v: Vec3) -> np.ndarray:
    """Convert to numpy float64 array if needed."""
    if isinstance(v, np.ndarray):
        return v
    return np.array(v, dtype=np.float64)


def length(v: Vec3) -> float:
    """Compute the length (magnitude) of a vector."""
    if isinstance(v, np.ndarray):
        return float(np.sqrt(np.sum(v * v)))
    x, y, z = v
    return float((x * x + y * y + z * z) ** 0.5)


def length_vec(v: np.ndarray) -> np.ndarray:
    """Vectorized length for arrays of points of shape (..., D)."""
    return np.sqrt(np.sum(v * v, axis=-1))


def normalize(v: Vec3) -> np.ndarray:
    """Normalize a vector to unit length."""
    v = _to_array(v)
    vec_length = length(v)
    if vec_length < 1e-10:
        return np.zeros_like(v, dtype=np.float64)
    return v / vec_length


def normalize_vec(v: np.ndarray) -> np.ndarray:
    """Normalize an array of vectors of shape (..., D)."""
    lens = np.sqrt(np.sum(v * v, axis=-1, keepdims=True))
    res: np.ndarray = v / np.maximum(lens, 1e-10)
    return res


# =============================================================================
# SDF Primitives (Scalar + Vectorized)
# =============================================================================


def sdf_sphere(p: Vec3, center: Vec3 = (0, 0, 0), radius: float = 1.0) -> float:
    """Signed distance to a sphere."""
    p = _to_array(p)
    center = _to_array(center)
    return length(p - center) - radius


def sdf_sphere_vec(p: np.ndarray, center: Vec3 = (0, 0, 0), radius: float = 1.0) -> np.ndarray:
    """Vectorized sphere SDF for batch evaluation, p shape (..., 3)."""
    c = _to_array(center)
    return length_vec(p - c) - radius


def sdf_ellipsoid(p: Vec3, center: Vec3 = (0, 0, 0), radii: Vec3 = (1, 1, 1)) -> float:
    """Approximate signed distance to an ellipsoid (Inigo Quilez)."""
    p = _to_array(p)
    center = _to_array(center)
    radii = np.maximum(_to_array(radii), 1e-10)

    q = (p - center) / radii
    k0 = length(q)
    if k0 < 1e-10:
        return float(-np.min(radii))

    k1 = length(q / radii)
    if k1 < 1e-10:
        return float(-np.min(radii))

    return float(k0 * (k0 - 1.0) / k1)


def sdf_ellipsoid_vec(
    p: np.ndarray, center: Vec3 = (0, 0, 0), radii: Vec3 = (1, 1, 1)
) -> np.ndarray:
    """Vectorized ellipsoid SDF for batch evaluation, p shape (..., 3)."""
    c = _to_array(center)
    r = np.maximum(_to_array(radii), 1e-10)

    q = (p - c) / r
    k0 = length_vec(q)
    k1 = length_vec(q / r)

    min_r = float(np.min(r))
    safe_k1 = np.maximum(k1, 1e-10)
    dist = k0 * (k0 - 1.0) / safe_k1
    return np.where((k0 < 1e-10) | (k1 < 1e-10), -min_r, dist)


def sdf_box(p: Vec3, center: Vec3 = (0, 0, 0), size: Vec3 = (1, 1, 1)) -> float:
    """Signed distance to an axis-aligned box (size = half-extents)."""
    p = _to_array(p)
    center = _to_array(center)
    size = _to_array(size)

    q = np.abs(p - center) - size
    return float(length(np.maximum(q, 0.0)) + min(max(q[0], max(q[1], q[2])), 0.0))


def sdf_box_vec(p: np.ndarray, center: Vec3 = (0, 0, 0), size: Vec3 = (1, 1, 1)) -> np.ndarray:
    """Vectorized axis-aligned box SDF (size = half-extents)."""
    c = _to_array(center)
    s = _to_array(size)
    q = np.abs(p - c) - s
    outside = length_vec(np.maximum(q, 0.0))
    inside = np.minimum(np.max(q, axis=-1), 0.0)
    return outside + inside


def sdf_rounded_box(
    p: Vec3, center: Vec3 = (0, 0, 0), size: Vec3 = (1, 1, 1), radius: float = 0.1
) -> float:
    """Signed distance to a rounded box (size = outer half-extents, radius = fillet)."""
    s = np.maximum(_to_array(size) - radius, 1e-6)
    return sdf_box(p, center, s) - radius


def sdf_rounded_box_vec(
    p: np.ndarray, center: Vec3 = (0, 0, 0), size: Vec3 = (1, 1, 1), radius: float = 0.1
) -> np.ndarray:
    """Vectorized rounded box SDF."""
    s = np.maximum(_to_array(size) - radius, 1e-6)
    return sdf_box_vec(p, center, s) - radius


def sdf_torus(p: Vec3, center: Vec3 = (0, 0, 0), R: float = 1.0, r: float = 0.3) -> float:
    """Signed distance to a torus in the XZ plane."""
    p = _to_array(p) - _to_array(center)
    q = np.array([np.sqrt(p[0] ** 2 + p[2] ** 2) - R, p[1]])
    return length(q) - r


def sdf_torus_vec(
    p: np.ndarray,
    center: Vec3 = (0, 0, 0),
    R: float = 1.0,
    r: float = 0.3,
    axis: str = "y",
) -> np.ndarray:
    """Vectorized torus SDF oriented around 'x', 'y', or 'z' axis."""
    q = p - _to_array(center)
    if axis == "z":
        ring = np.sqrt(q[..., 0] ** 2 + q[..., 1] ** 2) - R
        axial = q[..., 2]
    elif axis == "x":
        ring = np.sqrt(q[..., 1] ** 2 + q[..., 2] ** 2) - R
        axial = q[..., 0]
    else:  # y
        ring = np.sqrt(q[..., 0] ** 2 + q[..., 2] ** 2) - R
        axial = q[..., 1]
    res: np.ndarray = np.sqrt(ring * ring + axial * axial) - r
    return res


def sdf_capsule(p: Vec3, a: Vec3 = (0, -0.5, 0), b: Vec3 = (0, 0.5, 0), r: float = 0.2) -> float:
    """Signed distance to a capsule (line segment with radius)."""
    p = _to_array(p)
    a = _to_array(a)
    b = _to_array(b)

    pa = p - a
    ba = b - a
    denom = float(np.dot(ba, ba))
    if denom < 1e-12:
        return length(pa) - r
    h = float(np.clip(np.dot(pa, ba) / denom, 0.0, 1.0))
    return length(pa - ba * h) - r


def sdf_capsule_vec(
    p: np.ndarray, a: Vec3 = (0, -0.5, 0), b: Vec3 = (0, 0.5, 0), r: float = 0.2
) -> np.ndarray:
    """Vectorized capsule SDF for batch evaluation."""
    a_arr = _to_array(a)
    b_arr = _to_array(b)
    pa = p - a_arr
    ba = b_arr - a_arr
    denom = float(np.dot(ba, ba))
    if denom < 1e-12:
        return length_vec(pa) - r
    h = np.clip(np.sum(pa * ba, axis=-1, keepdims=True) / denom, 0.0, 1.0)
    return length_vec(pa - ba * h) - r


def sdf_round_cone(p: Vec3, a: Vec3, b: Vec3, r1: float, r2: float) -> float:
    """Exact SDF to a tapered capsule / round cone from a (radius r1) to b (radius r2)."""
    p = _to_array(p)
    a = _to_array(a)
    b = _to_array(b)
    ba = b - a
    l2 = float(np.dot(ba, ba))
    if l2 < 1e-12:
        return length(p - a) - max(r1, r2)
    rr = r1 - r2
    a2 = l2 - rr * rr
    il2 = 1.0 / l2

    pa = p - a
    y = float(np.dot(pa, ba))
    z = y - l2
    x2 = float(np.dot(pa * l2 - ba * y, pa * l2 - ba * y))
    y2 = y * y * l2
    z2 = z * z * l2

    k = np.sign(rr) * rr * rr * x2
    if np.sign(z) * a2 * z2 > k:
        return float(np.sqrt(x2 + z2) * il2 - r2)
    if np.sign(y) * a2 * y2 < k:
        return float(np.sqrt(x2 + y2) * il2 - r1)
    if a2 <= 1e-12:
        return float(min(length(pa) - r1, length(p - b) - r2))
    return float((np.sqrt(x2 * a2 * il2) + y * rr) * il2 - r1)


def sdf_round_cone_vec(p: np.ndarray, a: Vec3, b: Vec3, r1: float, r2: float) -> np.ndarray:
    """Vectorized exact round-cone (tapered capsule) SDF (Inigo Quilez)."""
    a_arr = _to_array(a)
    b_arr = _to_array(b)
    ba = b_arr - a_arr
    l2 = float(np.dot(ba, ba))
    if l2 < 1e-12:
        return length_vec(p - a_arr) - max(r1, r2)
    rr = r1 - r2
    a2 = l2 - rr * rr
    if a2 <= 1e-12:
        return np.minimum(length_vec(p - a_arr) - r1, length_vec(p - b_arr) - r2)
    il2 = 1.0 / l2

    pa = p - a_arr
    y = np.sum(pa * ba, axis=-1)
    z = y - l2
    cross_v = pa * l2 - ba * y[..., None]
    x2 = np.sum(cross_v * cross_v, axis=-1)
    y2 = y * y * l2
    z2 = z * z * l2

    k = np.sign(rr) * rr * rr * x2
    d_top = np.sqrt(x2 + z2) * il2 - r2
    d_bot = np.sqrt(x2 + y2) * il2 - r1
    d_mid = (np.sqrt(np.maximum(x2 * a2 * il2, 0.0)) + y * rr) * il2 - r1

    res = np.where(np.sign(y) * a2 * y2 < k, d_bot, d_mid)
    res = np.where(np.sign(z) * a2 * z2 > k, d_top, res)
    return res


def sdf_cylinder(
    p: Vec3, center: Vec3 = (0, 0, 0), height: float = 1.0, radius: float = 0.5
) -> float:
    """Signed distance to a vertical cylinder (height = half-height)."""
    p = _to_array(p) - _to_array(center)
    d = np.array([np.sqrt(p[0] ** 2 + p[2] ** 2) - radius, abs(p[1]) - height])
    return float(min(max(d[0], d[1]), 0.0) + length(np.maximum(d, 0.0)))


def sdf_cylinder_vec(
    p: np.ndarray, center: Vec3 = (0, 0, 0), height: float = 1.0, radius: float = 0.5
) -> np.ndarray:
    """Vectorized vertical cylinder SDF (height = half-height)."""
    q = p - _to_array(center)
    dx = np.sqrt(q[..., 0] ** 2 + q[..., 2] ** 2) - radius
    dy = np.abs(q[..., 1]) - height
    outside = np.sqrt(np.maximum(dx, 0.0) ** 2 + np.maximum(dy, 0.0) ** 2)
    inside = np.minimum(np.maximum(dx, dy), 0.0)
    res: np.ndarray = outside + inside
    return res


# =============================================================================
# SDF Boolean Operations (Sharp)
# =============================================================================


def sdf_union(d1: float, d2: float) -> float:
    """Union of two SDFs (sharp blend)."""
    return min(d1, d2)


def sdf_union_vec(d1: np.ndarray, d2: np.ndarray) -> np.ndarray:
    """Vectorized sharp union."""
    res: np.ndarray = np.minimum(d1, d2)
    return res


def sdf_subtraction(d1: float, d2: float) -> float:
    """Subtraction of d1 from d2 (sharp carve)."""
    return max(-d1, d2)


def sdf_subtraction_vec(d1: np.ndarray, d2: np.ndarray) -> np.ndarray:
    """Vectorized sharp subtraction (carve d1 from d2)."""
    res: np.ndarray = np.maximum(-d1, d2)
    return res


def sdf_intersection(d1: float, d2: float) -> float:
    """Intersection of two SDFs (sharp)."""
    return max(d1, d2)


def sdf_intersection_vec(d1: np.ndarray, d2: np.ndarray) -> np.ndarray:
    """Vectorized sharp intersection."""
    res: np.ndarray = np.maximum(d1, d2)
    return res


# =============================================================================
# SDF Smooth Boolean Operations (KEY for liquid effect!)
# =============================================================================


def sdf_smooth_union(d1: float, d2: float, k: float = 0.1) -> float:
    """Smooth union of two SDFs - creates liquid-like blending."""
    if k < 1e-10:
        return min(d1, d2)
    h = max(k - abs(d1 - d2), 0.0) / k
    return min(d1, d2) - h * h * k * 0.25


def sdf_smooth_union_vec(d1: np.ndarray, d2: np.ndarray, k: float = 0.1) -> np.ndarray:
    """Vectorized smooth union."""
    if k < 1e-10:
        res: np.ndarray = np.minimum(d1, d2)
        return res
    h = np.maximum(k - np.abs(d1 - d2), 0.0) / k
    res = np.minimum(d1, d2) - h * h * k * 0.25
    return res


def sdf_smooth_subtraction(d1: float, d2: float, k: float = 0.1) -> float:
    """Smooth subtraction of d1 from d2 - creates smooth cavities."""
    if k < 1e-10:
        return max(-d1, d2)
    h = max(k - abs(-d1 - d2), 0.0) / k
    return max(-d1, d2) + h * h * k * 0.25


def sdf_smooth_subtraction_vec(d1: np.ndarray, d2: np.ndarray, k: float = 0.1) -> np.ndarray:
    """Vectorized smooth subtraction (carve d1 from d2)."""
    if k < 1e-10:
        res: np.ndarray = np.maximum(-d1, d2)
        return res
    h = np.maximum(k - np.abs(-d1 - d2), 0.0) / k
    res = np.maximum(-d1, d2) + h * h * k * 0.25
    return res


def sdf_smooth_intersection(d1: float, d2: float, k: float = 0.1) -> float:
    """Smooth intersection of two SDFs."""
    if k < 1e-10:
        return max(d1, d2)
    h = max(k - abs(d1 - d2), 0.0) / k
    return max(d1, d2) + h * h * k * 0.25


def sdf_smooth_intersection_vec(d1: np.ndarray, d2: np.ndarray, k: float = 0.1) -> np.ndarray:
    """Vectorized smooth intersection."""
    if k < 1e-10:
        res: np.ndarray = np.maximum(d1, d2)
        return res
    h = np.maximum(k - np.abs(d1 - d2), 0.0) / k
    res = np.maximum(d1, d2) + h * h * k * 0.25
    return res


# =============================================================================
# SDF Transformations
# =============================================================================


def sdf_translate(p: Vec3, offset: Vec3) -> np.ndarray:
    """Translate point (use with SDF evaluation)."""
    res: np.ndarray = _to_array(p) - _to_array(offset)
    return res


def sdf_scale(p: Vec3, scale: float) -> np.ndarray:
    """Scale point (remember to scale result by same factor)."""
    return _to_array(p) / scale


def sdf_rotate_y(p: Vec3, angle: float) -> np.ndarray:
    """Rotate point around Y axis."""
    p = _to_array(p)
    c, s = np.cos(angle), np.sin(angle)
    return np.array([c * p[0] + s * p[2], p[1], -s * p[0] + c * p[2]])


def sdf_rotate_x(p: Vec3, angle: float) -> np.ndarray:
    """Rotate point around X axis."""
    p = _to_array(p)
    c, s = np.cos(angle), np.sin(angle)
    return np.array([p[0], c * p[1] - s * p[2], s * p[1] + c * p[2]])


def sdf_rotate_z(p: Vec3, angle: float) -> np.ndarray:
    """Rotate point around Z axis."""
    p = _to_array(p)
    c, s = np.cos(angle), np.sin(angle)
    return np.array([c * p[0] - s * p[1], s * p[0] + c * p[1], p[2]])


# =============================================================================
# Gradient / Normal Calculation
# =============================================================================


def compute_normal(p: Vec3, sdf_func, eps: float = 0.001) -> np.ndarray:
    """Compute surface normal at a single point using central differences."""
    p = _to_array(p)
    normal = np.array(
        [
            sdf_func((p[0] + eps, p[1], p[2])) - sdf_func((p[0] - eps, p[1], p[2])),
            sdf_func((p[0], p[1] + eps, p[2])) - sdf_func((p[0], p[1] - eps, p[2])),
            sdf_func((p[0], p[1], p[2] + eps)) - sdf_func((p[0], p[1], p[2] - eps)),
        ]
    )
    return normalize(normal)


# Tetrahedral offsets for 4-tap normal gradient (Inigo Quilez)
_TETRA_K = np.array(
    [
        [1.0, -1.0, -1.0],
        [-1.0, -1.0, 1.0],
        [-1.0, 1.0, -1.0],
        [1.0, 1.0, 1.0],
    ],
    dtype=np.float64,
)


def compute_normal_vec(points: np.ndarray, sdf_vec_func, eps: float = 0.0015) -> np.ndarray:
    """
    Vectorized tetrahedral normal estimation for an array of points (N, 3).

    Uses 4 SDF evaluations instead of 6, all batched in NumPy.
    """
    if len(points) == 0:
        return np.zeros_like(points)

    n = np.zeros_like(points, dtype=np.float64)
    for k in _TETRA_K:
        d = sdf_vec_func(points + k * eps)
        n += k * d[:, None]
    return normalize_vec(n)
