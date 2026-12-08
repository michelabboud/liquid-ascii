"""
Raymarching renderer for SDF-based 3D graphics.

Supports both fast NumPy-vectorized batch raymarching (20-50x faster on CPU
when given a vectorized SDF) and general scalar SDF callables, with ambient
occlusion, edge detection, feature-colored output, and wireframe rendering.
"""

from collections.abc import Callable
from typing import Any, cast

import numpy as np

from .camera import Camera
from .quality import QualityLevel, get_quality_preset
from .sdf import compute_normal, compute_normal_vec
from .shading import ASCIIShader

# Type aliases for SDF functions
SDFFunc = Callable[[Any], float]
FeatureSDFFunc = Callable[[Any], tuple[float, Any]]


class Raymarcher:
    """
    Raymarching renderer for ASCII output.

    Casts rays through a scene defined by signed distance functions,
    computing lighting, ambient occlusion, and converting to ASCII characters.
    """

    def __init__(
        self,
        width: int = 80,
        height: int = 40,
        camera: Camera | None = None,
        shader: ASCIIShader | None = None,
        max_steps: int = 64,
        max_distance: float = 100.0,
        epsilon: float = 0.001,
        quality: QualityLevel | None = None,
        enable_ao: bool = True,
    ):
        """
        Initialize the raymarcher.

        Args:
            width: Output width in characters
            height: Output height in characters
            camera: Camera for view/projection (default: front-facing perspective)
            shader: ASCII shader for rendering (default: standard shader)
            max_steps: Maximum raymarching iterations
            max_distance: Maximum ray travel distance
            epsilon: Surface hit threshold
            quality: Quality preset (overrides max_steps, epsilon if provided)
            enable_ao: Enable SDF ambient occlusion for crisp facial cavity contrast
        """
        self.width = width
        self.height = height
        self.camera = camera or Camera()
        self.shader = shader or ASCIIShader()
        self.enable_ao = enable_ao

        if quality is not None:
            preset = get_quality_preset(quality)
            self.max_steps = preset.max_steps
            self.max_distance = preset.max_distance
            self.epsilon = preset.epsilon
            self._quality_preset = preset
        else:
            self.max_steps = max_steps
            self.max_distance = max_distance
            self.epsilon = epsilon
            self._quality_preset = None

        # Pre-allocate buffers
        self._hit_buffer = np.zeros((height, width), dtype=bool)
        self._distance_buffer = np.zeros((height, width), dtype=np.float64)
        self._normal_buffer = np.zeros((height, width, 3), dtype=np.float64)
        self._intensity_buffer = np.zeros((height, width), dtype=np.float64)

    def resize(self, width: int, height: int):
        """Resize the render output."""
        self.width = width
        self.height = height
        self._hit_buffer = np.zeros((height, width), dtype=bool)
        self._distance_buffer = np.zeros((height, width), dtype=np.float64)
        self._normal_buffer = np.zeros((height, width, 3), dtype=np.float64)
        self._intensity_buffer = np.zeros((height, width), dtype=np.float64)

    def set_quality(self, quality: QualityLevel):
        """Update quality settings dynamically."""
        preset = get_quality_preset(quality)
        self.max_steps = preset.max_steps
        self.max_distance = preset.max_distance
        self.epsilon = preset.epsilon
        self._quality_preset = preset

    def raymarch_single(
        self, origin: np.ndarray, direction: np.ndarray, sdf: SDFFunc
    ) -> tuple[float | None, np.ndarray | None]:
        """March a single ray through the scene."""
        t = 0.0

        for _ in range(self.max_steps):
            point = origin + t * direction
            dist = sdf(tuple(point))

            if dist < self.epsilon:
                return t, point

            t += dist

            if t > self.max_distance:
                break

        return None, None

    def _raymarch_grid_vec(
        self,
        origins: np.ndarray,
        directions: np.ndarray,
        sdf_vec: Callable[[np.ndarray], np.ndarray],
        bounding_sphere: tuple[tuple[float, float, float], float] | None = None,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Fully vectorized NumPy raymarching over the entire (H, W) pixel grid.

        When `bounding_sphere=(center, radius)` is provided, rays missing the
        sphere are culled immediately and surviving rays start at the entry
        intersection for a 2-4x CPU speedup with identical output.
        """
        h, w = origins.shape[:2]
        n_total = h * w

        flat_orig = origins.reshape(n_total, 3)
        flat_dir = directions.reshape(n_total, 3)

        t = np.zeros(n_total, dtype=np.float64)
        hit = np.zeros(n_total, dtype=bool)
        active = np.ones(n_total, dtype=bool)

        eps = self.epsilon
        max_dist = self.max_distance

        if bounding_sphere is not None:
            b_center = np.asarray(bounding_sphere[0], dtype=np.float64)
            b_radius = float(bounding_sphere[1])
            oc = flat_orig - b_center
            b = np.sum(oc * flat_dir, axis=-1)
            c = np.sum(oc * oc, axis=-1) - b_radius * b_radius
            disc = b * b - c
            intersects = disc >= 0.0
            sqrt_disc = np.sqrt(np.maximum(disc, 0.0))
            t_near = -b - sqrt_disc
            t_far = -b + sqrt_disc
            valid = intersects & (t_far >= 0.0) & (t_near <= max_dist)
            active &= valid
            t = np.where(valid, np.maximum(0.0, t_near), 0.0)
            ray_max = np.where(valid, np.minimum(max_dist, t_far + 0.05), max_dist)
        else:
            ray_max = np.full(n_total, max_dist, dtype=np.float64)

        for _ in range(self.max_steps):
            idx = np.flatnonzero(active)
            if idx.size == 0:
                break

            pts = flat_orig[idx] + t[idx, None] * flat_dir[idx]
            dists = sdf_vec(pts)

            newly_hit = dists < eps
            if np.any(newly_hit):
                hit_idx = idx[newly_hit]
                hit[hit_idx] = True
                active[hit_idx] = False

            t[idx] = np.where(newly_hit, t[idx], t[idx] + dists)
            escaped = (~newly_hit) & (t[idx] > ray_max[idx])
            if np.any(escaped):
                active[idx[escaped]] = False

        hit_mask = hit.reshape(h, w)
        distances = np.where(hit, t, max_dist).reshape(h, w)
        hit_points = (flat_orig + t[:, None] * flat_dir).reshape(h, w, 3)
        hit_points = np.where(hit_mask[:, :, None], hit_points, 0.0)
        return hit_mask, hit_points, distances

    def _compute_ao_vec(
        self,
        hit_points: np.ndarray,
        normals: np.ndarray,
        sdf_vec: Callable[[np.ndarray], np.ndarray],
    ) -> np.ndarray:
        """
        Fast 3-tap SDF ambient occlusion on hit points (N, 3).

        Darkens recessed features (eye sockets, mouth cavity, nostrils, ear creases)
        so faces read dramatically better in ASCII.
        """
        if len(hit_points) == 0:
            return np.ones(0, dtype=np.float64)

        occ = np.zeros(len(hit_points), dtype=np.float64)
        weight = 1.0
        for step_dist in (0.04, 0.11, 0.22):
            sample_d = sdf_vec(hit_points + normals * step_dist)
            occ += weight * np.maximum(step_dist - sample_d, 0.0)
            weight *= 0.55
        return np.clip(1.0 - 2.4 * occ, 0.12, 1.0)

    def _trace_scene(
        self, sdf: SDFFunc | FeatureSDFFunc
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """
        Trace scene and compute hit_mask, hit_points, distances, normals, intensities, directions.

        Automatically uses the vectorized path when `sdf` exposes `.eval_vec`.
        """
        origins, directions = self.camera.get_rays_batch(self.width, self.height)
        sdf_vec = getattr(sdf, "eval_vec", None)

        if sdf_vec is not None:
            bounding_sphere = getattr(sdf, "bounding_sphere", None)
            hit_mask, hit_points, distances = self._raymarch_grid_vec(
                origins, directions, sdf_vec, bounding_sphere=bounding_sphere
            )
            normals = np.zeros((self.height, self.width, 3), dtype=np.float64)
            ao = np.ones((self.height, self.width), dtype=np.float64)

            ys, xs = np.where(hit_mask)
            if ys.size > 0:
                pts_hit = hit_points[ys, xs]
                eps = self._quality_preset.normal_delta if self._quality_preset else 0.0015
                norm_hit = compute_normal_vec(pts_hit, sdf_vec, eps=max(eps, 0.001))
                normals[ys, xs] = norm_hit
                if self.enable_ao:
                    ao[ys, xs] = self._compute_ao_vec(pts_hit, norm_hit, sdf_vec)
        else:
            scalar_sdf = cast(SDFFunc, sdf)
            hit_mask = np.zeros((self.height, self.width), dtype=bool)
            hit_points = np.zeros((self.height, self.width, 3), dtype=np.float64)
            distances = np.full((self.height, self.width), self.max_distance, dtype=np.float64)
            normals = np.zeros((self.height, self.width, 3), dtype=np.float64)
            ao = np.ones((self.height, self.width), dtype=np.float64)

            for y in range(self.height):
                for x in range(self.width):
                    t, pt = self.raymarch_single(origins[y, x], directions[y, x], scalar_sdf)
                    if pt is not None:
                        hit_mask[y, x] = True
                        hit_points[y, x] = pt
                        distances[y, x] = t
                        normals[y, x] = compute_normal(pt, scalar_sdf)

        # Compute Blinn-Phong lighting
        view_dirs = -directions
        intensities = self.shader.compute_lighting_batch(normals, view_dirs)

        # Apply AO + subtle silhouette rim darkening for better ASCII contour readability
        if self.enable_ao and sdf_vec is not None:
            intensities = np.clip(intensities * ao, 0.0, 1.0)

        # Store in reusable buffers
        self._hit_buffer = hit_mask
        self._distance_buffer = distances
        self._normal_buffer = normals
        self._intensity_buffer = np.where(hit_mask, intensities, 0.0)

        return hit_mask, hit_points, distances, normals, intensities, directions

    def get_last_intensities(self) -> np.ndarray:
        """Return the lighting intensity buffer from the most recent frame."""
        return self._intensity_buffer

    def render_frame(self, sdf: SDFFunc, background: str = " ") -> str:
        """Render a complete frame to ASCII."""
        hit_mask, _, _, _, intensities, _ = self._trace_scene(sdf)
        char_indices = self.shader.intensity_to_char_batch(intensities)
        ramp = self.shader.ramp

        lines = []
        for y in range(self.height):
            row_hits = hit_mask[y]
            row_idx = char_indices[y]
            lines.append(
                "".join(ramp[row_idx[x]] if row_hits[x] else background for x in range(self.width))
            )
        return "\n".join(lines)

    def render_frame_fast(self, sdf: SDFFunc, background: str = " ") -> str:
        """Fast rendering using vectorized raymarching and lighting."""
        return self.render_frame(sdf, background=background)

    def render_head(
        self,
        head,
        color_scheme=None,
        background: str = " ",
        use_emojis: bool = False,
        use_edges: bool = True,
        edge_boost: float = 0.5,
        wireframe: bool = False,
        edge_char: str = "#",
        edge_threshold: float = 0.5,
        edge_thickness: int = 1,
    ) -> str:
        """
        Unified head rendering helper (mirrors OpenCLRenderer.render_frame(head)).
        """
        if wireframe:
            return self.render_frame_wireframe(
                head.get_sdf(),
                edge_char=edge_char,
                background=background,
                normal_threshold=edge_threshold,
                edge_thickness=edge_thickness,
            )
        if color_scheme is not None:
            return self.render_frame_with_features(
                head.get_sdf_with_features(),
                color_scheme,
                background=background,
                use_emojis=use_emojis,
                use_edges=use_edges,
                edge_boost=edge_boost,
            )
        return self.render_frame(head.get_sdf(), background=background)

    def _detect_edges(
        self,
        hit_mask: np.ndarray,
        normals: np.ndarray,
        hit_points: np.ndarray,
        normal_threshold: float = 0.5,
        depth_threshold: float = 0.15,
    ) -> np.ndarray:
        """
        Vectorized edge detection using silhouette boundaries, normal discontinuities,
        and depth changes.
        """
        h, w = hit_mask.shape
        edge_mask = np.zeros((h, w), dtype=bool)
        if h < 3 or w < 3:
            return edge_mask

        center_hit = hit_mask[1:-1, 1:-1]
        center_n = normals[1:-1, 1:-1]
        center_p = hit_points[1:-1, 1:-1]

        dot_thresh = 1.0 - normal_threshold
        is_edge = np.zeros_like(center_hit, dtype=bool)

        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nb_hit = hit_mask[1 + dy : h - 1 + dy, 1 + dx : w - 1 + dx]
            nb_n = normals[1 + dy : h - 1 + dy, 1 + dx : w - 1 + dx]
            nb_p = hit_points[1 + dy : h - 1 + dy, 1 + dx : w - 1 + dx]

            boundary = ~nb_hit
            dot = np.sum(center_n * nb_n, axis=-1)
            normal_disc = dot < dot_thresh
            depth_disc = np.linalg.norm(center_p - nb_p, axis=-1) > depth_threshold

            is_edge |= boundary | normal_disc | depth_disc

        edge_mask[1:-1, 1:-1] = center_hit & is_edge
        return edge_mask

    def render_frame_with_features(
        self,
        sdf_with_features: FeatureSDFFunc,
        color_scheme,
        background: str = " ",
        use_emojis: bool = False,
        use_edges: bool = True,
        edge_boost: float = 0.6,
    ) -> str:
        """
        Render frame with feature-specific coloring (eyes, pupils, mouth, brows, skin).

        Uses vectorized raymarching when `sdf_with_features` exposes `.eval_vec` and
        `.classify_vec`.
        """
        from ..model.head import FacialFeature
        from ..terminal.colors import reset_color, rgb_to_ansi_escape

        emoji_chars = {
            FacialFeature.PUPIL: "⚫",
            FacialFeature.EYE: "⚪",
            FacialFeature.MOUTH: "🔴",
        }

        eval_vec = getattr(sdf_with_features, "eval_vec", None)
        classify_vec = getattr(sdf_with_features, "classify_vec", None)

        if eval_vec is not None and classify_vec is not None:
            hit_mask, hit_points, _, normals, intensities, _ = self._trace_scene(sdf_with_features)
            features = np.full((self.height, self.width), FacialFeature.SKIN, dtype=object)
            ys, xs = np.where(hit_mask)
            if ys.size > 0:
                features[ys, xs] = classify_vec(hit_points[ys, xs])
        else:
            origins, directions = self.camera.get_rays_batch(self.width, self.height)
            hit_mask = np.zeros((self.height, self.width), dtype=bool)
            hit_points = np.zeros((self.height, self.width, 3), dtype=np.float64)
            features = np.full((self.height, self.width), FacialFeature.SKIN, dtype=object)
            normals = np.zeros((self.height, self.width, 3), dtype=np.float64)

            for y in range(self.height):
                for x in range(self.width):
                    t = 0.0
                    origin = origins[y, x]
                    direction = directions[y, x]
                    for _ in range(self.max_steps):
                        point = origin + t * direction
                        dist, feature = sdf_with_features(tuple(point))
                        if dist < self.epsilon:
                            hit_mask[y, x] = True
                            hit_points[y, x] = point
                            features[y, x] = feature
                            normals[y, x] = self._compute_normal_for_feature(
                                point, sdf_with_features
                            )
                            break
                        t += dist
                        if t > self.max_distance:
                            break

            view_dirs = -directions
            intensities = self.shader.compute_lighting_batch(normals, view_dirs)

        char_indices = self.shader.intensity_to_char_batch(intensities)

        if use_edges:
            edge_mask = self._detect_edges(hit_mask, normals, hit_points)
            ramp_size = len(self.shader.ramp)
            boosted = char_indices + edge_boost * (ramp_size - 1 - char_indices)
            char_indices = np.where(
                edge_mask, np.minimum(boosted.astype(int), ramp_size - 1), char_indices
            )
            intensities = np.where(
                edge_mask, np.maximum(0.0, intensities - edge_boost * 0.25), intensities
            )

        ramp = self.shader.ramp
        rst = reset_color()
        lines = []
        for y in range(self.height):
            parts = []
            for x in range(self.width):
                if hit_mask[y, x]:
                    feature = features[y, x]
                    intensity = float(intensities[y, x])

                    if use_emojis and feature in emoji_chars:
                        char = emoji_chars[feature]
                    elif feature == FacialFeature.PUPIL:
                        char = "@" if ramp == " .,:;i1tfLCG08@" else ramp[-1]
                    else:
                        char = ramp[char_indices[y, x]]

                    if feature == FacialFeature.PUPIL:
                        color = color_scheme.pupil_color
                    elif feature == FacialFeature.EYE:
                        color = color_scheme.eye_color
                    elif feature == FacialFeature.MOUTH:
                        color = color_scheme.mouth_color
                    elif feature == FacialFeature.ACCENT:
                        color = color_scheme.highlight
                    else:
                        color = color_scheme.get_surface_color(intensity)

                    parts.append(f"{rgb_to_ansi_escape(color.r, color.g, color.b)}{char}{rst}")
                else:
                    parts.append(background)
            lines.append("".join(parts))

        return "\n".join(lines)

    def _compute_normal_for_feature(
        self, point: np.ndarray, sdf_with_features: FeatureSDFFunc
    ) -> np.ndarray:
        """Compute normal using feature SDF (extract just distance)."""
        eps = 0.001
        px, _ = sdf_with_features(tuple(point + np.array([eps, 0, 0])))
        nx, _ = sdf_with_features(tuple(point - np.array([eps, 0, 0])))
        py, _ = sdf_with_features(tuple(point + np.array([0, eps, 0])))
        ny, _ = sdf_with_features(tuple(point - np.array([0, eps, 0])))
        pz, _ = sdf_with_features(tuple(point + np.array([0, 0, eps])))
        nz, _ = sdf_with_features(tuple(point - np.array([0, 0, eps])))

        normal = np.array([px - nx, py - ny, pz - nz], dtype=np.float64)
        norm = float(np.linalg.norm(normal))
        if norm > 0:
            return normal / norm
        return np.array([0.0, 1.0, 0.0])

    def render_frame_wireframe(
        self,
        sdf: SDFFunc,
        edge_char: str = "#",
        background: str = " ",
        normal_threshold: float = 0.5,
        depth_threshold: float = 0.15,
        edge_thickness: int = 1,
    ) -> str:
        """Render frame showing only edges (wireframe mode)."""
        hit_mask, hit_points, _, normals, _, _ = self._trace_scene(sdf)
        edge_mask = self._detect_edges(
            hit_mask, normals, hit_points, normal_threshold, depth_threshold
        )

        if edge_thickness > 1:
            edge_mask = self._thicken_edges(edge_mask, edge_thickness)

        lines = [
            "".join(edge_char if edge_mask[y, x] else background for x in range(self.width))
            for y in range(self.height)
        ]
        return "\n".join(lines)

    def _thicken_edges(self, edge_mask: np.ndarray, thickness: int) -> np.ndarray:
        """Thicken edges by vector-dilating the edge mask (8-connected)."""
        if thickness <= 1:
            return edge_mask

        thickened = edge_mask.copy()
        for _ in range(thickness - 1):
            padded = np.pad(thickened, 1, mode="constant", constant_values=False)
            expanded = thickened.copy()
            for dy in range(3):
                for dx in range(3):
                    expanded |= padded[dy : dy + thickened.shape[0], dx : dx + thickened.shape[1]]
            thickened = expanded

        return thickened


class AdaptiveRaymarcher(Raymarcher):
    """
    Raymarcher with safe over-relaxation for speed.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.relaxation_factor = 1.5

    def raymarch_single(
        self, origin: np.ndarray, direction: np.ndarray, sdf: SDFFunc
    ) -> tuple[float | None, np.ndarray | None]:
        """Adaptive raymarching with overshoot-checked over-relaxation."""
        t = 0.0
        prev_radius = 0.0
        step_length = 0.0

        for _ in range(self.max_steps):
            point = origin + t * direction
            dist = sdf(tuple(point))

            # Check if previous relaxed step overshot the surface
            if step_length > prev_radius + abs(dist):
                t -= step_length - prev_radius
                point = origin + t * direction
                dist = sdf(tuple(point))
                step_length = dist
            else:
                step_length = dist * self.relaxation_factor if dist > self.epsilon * 4 else dist

            if dist < self.epsilon:
                return t, point

            prev_radius = abs(dist)
            t += step_length

            if t > self.max_distance:
                break

        return None, None
