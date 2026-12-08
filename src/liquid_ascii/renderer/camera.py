"""
Camera system for 3D to 2D projection.

Handles view transformation and ray generation for raymarching.
Uses a right-handed coordinate system where the face looks toward +Z
and the default camera sits on the +Z axis looking toward the origin.
"""

import numpy as np

from .sdf import Vec3, _to_array, normalize


class Camera:
    """
    Perspective camera for raymarching.

    Generates rays from a viewpoint through a virtual screen.
    """

    def __init__(
        self,
        position: Vec3 = (0, 0, 3.5),
        target: Vec3 = (0, 0, 0),
        up: Vec3 = (0, 1, 0),
        fov: float = 48.0,
        aspect_ratio: float | None = None,
        char_aspect: float = 0.5,  # Terminal chars are ~2x taller than wide (width/height = 0.5)
    ):
        """
        Initialize camera.

        Args:
            position: Camera position in world space (default: front of face on +Z)
            target: Point the camera is looking at
            up: Up direction vector
            fov: Vertical field of view in degrees
            aspect_ratio: Explicit horizontal/vertical projection scale. If None,
                computed dynamically from (width / height) * char_aspect in get_rays_batch().
            char_aspect: Physical width-to-height ratio of one terminal character cell (~0.5)
        """
        self.position = _to_array(position).astype(np.float64)
        self.target = _to_array(target).astype(np.float64)
        self.up = _to_array(up).astype(np.float64)
        self.fov = fov
        self.aspect_ratio = aspect_ratio
        self.char_aspect = char_aspect

        self._update_basis()

    def _update_basis(self):
        """Compute orthonormal camera basis vectors."""
        # Forward direction from camera toward target
        self.forward = normalize(self.target - self.position)

        # Right vector (perpendicular to forward and up)
        right = np.cross(self.forward, self.up)
        if np.linalg.norm(right) < 1e-8:
            # Fallback if looking straight up/down
            right = np.cross(self.forward, np.array([0.0, 0.0, 1.0]))
        self.right = normalize(right)

        # Recompute up to ensure orthogonality
        self.true_up = normalize(np.cross(self.right, self.forward))

        # FOV in radians
        self.fov_rad = np.radians(self.fov)
        self.tan_half_fov = float(np.tan(self.fov_rad / 2.0))

    def set_position(self, position: Vec3):
        """Update camera position."""
        self.position = _to_array(position).astype(np.float64)
        self._update_basis()

    def set_target(self, target: Vec3):
        """Update camera target."""
        self.target = _to_array(target).astype(np.float64)
        self._update_basis()

    def orbit(self, angle_x: float, angle_y: float, radius: float | None = None):
        """
        Orbit camera around target.

        Args:
            angle_x: Horizontal angle (radians, 0 = front +Z)
            angle_y: Vertical angle (radians)
            radius: Distance from target (None = keep current)
        """
        if radius is None:
            radius = float(np.linalg.norm(self.position - self.target))

        # Clamp vertical angle to avoid gimbal lock
        angle_y = float(np.clip(angle_y, -np.pi / 2 + 0.01, np.pi / 2 - 0.01))

        # Spherical to Cartesian (angle_x=0 -> +Z)
        x = radius * np.cos(angle_y) * np.sin(angle_x)
        y = radius * np.sin(angle_y)
        z = radius * np.cos(angle_y) * np.cos(angle_x)

        self.position = self.target + np.array([x, y, z], dtype=np.float64)
        self._update_basis()

    def get_ray(self, u: float, v: float) -> tuple[np.ndarray, np.ndarray]:
        """
        Generate a ray for normalized screen coordinates.

        Args:
            u: Horizontal coordinate (-1 to 1, left to right)
            v: Vertical coordinate (-1 to 1, bottom to top)

        Returns:
            (origin, direction) tuple
        """
        aspect = self.aspect_ratio if self.aspect_ratio is not None else 1.0
        x = u * self.tan_half_fov * aspect
        y = v * self.tan_half_fov

        direction = normalize(self.forward + x * self.right + y * self.true_up)
        return self.position.copy(), direction

    def get_rays_batch(self, width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
        """
        Generate rays for all pixels in a grid.

        Automatically accounts for both grid aspect ratio (width/height) and
        terminal character cell aspect ratio (~0.5) so spheres appear truly
        round on any terminal size.

        Args:
            width: Screen width in characters
            height: Screen height in characters

        Returns:
            (origins, directions) arrays of shape (height, width, 3)
        """
        if self.aspect_ratio is not None:
            effective_aspect = self.aspect_ratio
        else:
            effective_aspect = (width / max(height, 1)) * self.char_aspect

        # Normalized coordinate grids (-1..1), pixel-centered
        u = np.linspace(-1.0, 1.0, width)
        v = np.linspace(1.0, -1.0, height)  # Top of screen is +Y
        uu, vv = np.meshgrid(u, v)

        xx = uu * self.tan_half_fov * effective_aspect
        yy = vv * self.tan_half_fov

        directions = (
            self.forward[None, None, :]
            + xx[:, :, None] * self.right[None, None, :]
            + yy[:, :, None] * self.true_up[None, None, :]
        )

        lengths = np.sqrt(np.sum(directions * directions, axis=2, keepdims=True))
        directions = directions / np.maximum(lengths, 1e-10)

        origins = np.broadcast_to(self.position, (height, width, 3)).copy()
        return origins, directions


def project_point(
    point: Vec3, camera_pos: Vec3 = (0, 0, 3.5), k1: float = 30, k2: float = 5
) -> tuple[float, float]:
    """Simple perspective projection (donut.c style)."""
    point = _to_array(point)
    camera_pos = _to_array(camera_pos)

    p = point - camera_pos
    z = p[2] if p[2] != 0 else 0.001

    ooz = 1.0 / (k2 + abs(z))
    xp = float(k1 * p[0] * ooz)
    yp = float(k1 * p[1] * ooz)

    return xp, yp
