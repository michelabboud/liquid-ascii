"""
3D Head model composed from SDF primitives.

Creates expressive, unmistakably recognizable talking-head characters using
vectorized Signed Distance Functions (SDFs) with smooth liquid blending,
distinct per-character silhouettes (ears, horns, antenna, snout, fins, boxy
robot cranium, skull cavities, etc.), and live facial expressions.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

import numpy as np

from ..renderer.sdf import (
    Vec3,
    _to_array,
    sdf_capsule_vec,
    sdf_ellipsoid_vec,
    sdf_round_cone_vec,
    sdf_rounded_box_vec,
    sdf_smooth_subtraction_vec,
    sdf_smooth_union_vec,
    sdf_sphere_vec,
    sdf_torus_vec,
    sdf_union_vec,
)
from .animation import blink_pattern, breathing_motion, organic_noise
from .expressions import Expression, ExpressionManager


class FacialFeature(Enum):
    """Types of facial features for color coding."""

    SKIN = "skin"
    EYE = "eye"
    PUPIL = "pupil"
    MOUTH = "mouth"
    ACCENT = "accent"


@dataclass
class HeadState:
    """Current animation state of the head."""

    # Mouth animation
    mouth_openness: float = 0.05
    mouth_width: float = 0.5
    lip_pucker: float = 0.0

    # Eye animation
    blink_amount: float = 0.0  # 0 = open, 1 = closed
    eye_asymmetry: float = 0.0  # -1 = left wink, +1 = right wink
    eye_squint: float = 0.0  # 0 = normal, 1 = squinting
    eye_look_x: float = 0.0  # -1 = left, 1 = right
    eye_look_y: float = 0.0  # -1 = down, 1 = up

    # Expression modifiers
    eyebrow_raise: float = 0.0  # -1 = furrowed/angry, 1 = raised
    eyebrow_asymmetry: float = 0.0  # -1 = left raised, 1 = right raised
    smile_amount: float = 0.0  # -1 = frown, 0 = neutral, 1 = smile
    mouth_width_mod: float = 0.0  # -1 = narrow, 1 = wide

    # Head orientation (radians)
    head_tilt_x: float = 0.0  # nod
    head_tilt_y: float = 0.0  # turn
    head_tilt_z: float = 0.0  # lean

    # Organic movement offset
    idle_offset: tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass
class HeadGeometry:
    """Geometric parameters for head shape and character style."""

    # Main head radii (rx, ry, rz)
    head_radii: tuple[float, float, float] = (1.0, 1.3, 1.0)

    # Character archetype controlling distinctive 3D silhouette/features
    style: str = "human"

    # Eyes
    eye_socket_radius: float = 0.18
    eyeball_radius: float = 0.12
    eye_separation: float = 0.35
    eye_height: float = 0.25
    eye_depth: float = 0.85
    pupil_radius: float = 0.06

    # Mouth
    mouth_y: float = -0.35
    mouth_depth: float = 0.9
    mouth_width_base: float = 0.28
    mouth_height_base: float = 0.08

    # Nose
    nose_length: float = 0.15
    nose_width: float = 0.12
    nose_height: float = -0.02

    # Smoothing factors for liquid blending
    eye_socket_smooth: float = 0.1
    eyeball_smooth: float = 0.05
    mouth_smooth: float = 0.12
    nose_smooth: float = 0.08


class VectorizedSDF:
    """
    Callable SDF wrapper exposing both scalar `sdf(point) -> float`
    and vectorized `sdf.eval_vec(points_Nx3) -> ndarray(N,)` interfaces.
    """

    def __init__(
        self,
        eval_vec_fn: Callable[[np.ndarray], np.ndarray],
        bounding_sphere: tuple[tuple[float, float, float], float] | None = ((0.0, 0.0, 0.0), 2.35),
    ):
        self.eval_vec = eval_vec_fn
        self.bounding_sphere = bounding_sphere

    def __call__(self, point: Vec3) -> float:
        p = _to_array(point).reshape(1, 3)
        return float(self.eval_vec(p)[0])


class VectorizedFeatureSDF:
    """
    Callable feature-aware SDF exposing:
    - scalar `sdf(point) -> (float, FacialFeature)`
    - vectorized `eval_vec(points_Nx3) -> ndarray(N,)`
    - vectorized `classify_vec(points_Nx3) -> ndarray(N,) of FacialFeature`
    """

    def __init__(
        self,
        eval_vec_fn: Callable[[np.ndarray], np.ndarray],
        classify_vec_fn: Callable[[np.ndarray], np.ndarray],
        bounding_sphere: tuple[tuple[float, float, float], float] | None = ((0.0, 0.0, 0.0), 2.35),
    ):
        self.eval_vec = eval_vec_fn
        self.classify_vec = classify_vec_fn
        self.bounding_sphere = bounding_sphere

    def __call__(self, point: Vec3) -> tuple[float, FacialFeature]:
        p = _to_array(point).reshape(1, 3)
        dist = float(self.eval_vec(p)[0])
        if dist < 0.06:
            feat = self.classify_vec(p)[0]
            return dist, feat
        return dist, FacialFeature.SKIN


def _ellipsoid_surface_z(x: float, y: float, radii: tuple[float, float, float]) -> float:
    """Compute front (+Z) surface coordinate on an ellipsoid at (x, y)."""
    rx, ry, rz = radii
    u = (x / max(rx, 1e-4)) ** 2 + (y / max(ry, 1e-4)) ** 2
    inside = max(0.08, 1.0 - min(u, 0.92))
    return rz * math.sqrt(inside)


def _build_rotation_matrix(tx: float, ty: float, tz: float) -> np.ndarray | None:
    """
    Build 3x3 rotation matrix matching sequential X -> Y -> Z rotations.

    Returns None when all angles are zero for a fast identity path.
    """
    if tx == 0.0 and ty == 0.0 and tz == 0.0:
        return None

    m = np.eye(3, dtype=np.float64)
    if tx != 0.0:
        c, s = math.cos(tx), math.sin(tx)
        rx = np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=np.float64)
        m = rx @ m
    if ty != 0.0:
        c, s = math.cos(ty), math.sin(ty)
        ry = np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=np.float64)
        m = ry @ m
    if tz != 0.0:
        c, s = math.cos(tz), math.sin(tz)
        rz = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
        m = rz @ m
    return m


class Head:
    """
    Animated 3D head model using vectorized SDF composition.
    """

    def __init__(
        self,
        geometry: HeadGeometry | None = None,
        enable_idle_animation: bool = True,
        enable_expressions: bool = True,
        enable_gestures: bool = False,
    ):
        self.geometry = geometry or HeadGeometry()
        self.state = HeadState()
        self.enable_idle_animation = enable_idle_animation
        self.enable_expressions = enable_expressions
        self.enable_gestures = enable_gestures
        self._time = 0.0
        self._manual_mouth = False
        self._manual_tilt = False
        self._manual_eye_look = False
        self._idle_sway_tilt: tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._idle_eye_look: tuple[float, float] = (0.0, 0.0)

        self.expression_manager = ExpressionManager() if enable_expressions else None

        from .gestures import GestureController

        self.gesture_controller = GestureController() if enable_gestures else None

    def update(self, dt: float):
        """Update head animation state."""
        self._time += dt

        if self.enable_expressions and self.expression_manager:
            current_expr = self.expression_manager.update()
            self._apply_expression(current_expr)

        if self.enable_gestures and self.gesture_controller:
            tilt_x, tilt_y, tilt_z, eye_x, eye_y = self.gesture_controller.update(dt)
            if self.gesture_controller.current_gesture is not None:
                self.state.head_tilt_x = tilt_x
                self.state.head_tilt_y = tilt_y
                self.state.head_tilt_z = tilt_z
                self.state.eye_look_x = eye_x
                self.state.eye_look_y = eye_y

        if self.enable_idle_animation:
            t = self._time
            # Organic micro-float
            self.state.idle_offset = organic_noise(t)

            # Lively 3D head sway (pitch/yaw/roll) clearly visible in ASCII
            sway_x = math.sin(t * 0.65) * 0.075 + math.sin(t * 1.45) * 0.025
            sway_y = math.sin(t * 0.52) * 0.24 + math.sin(t * 1.15) * 0.06
            sway_z = math.sin(t * 0.43 + 0.7) * 0.065
            self._idle_sway_tilt = (sway_x, sway_y, sway_z)

            # Natural saccadic eye glances (eyes dart smoothly left/right/up/down)
            glance_x = math.tanh(math.sin(t * 0.75) * 2.2) * 0.55
            glance_y = math.tanh(math.sin(t * 0.48 + 1.4) * 1.8) * 0.35
            self._idle_eye_look = (glance_x, glance_y)

            # Auto-blink when expression does not specify a forced blink
            expr_blink = (
                self.expression_manager.current_expression.blink_amount
                if (self.enable_expressions and self.expression_manager)
                else 0.0
            )
            if expr_blink <= 0.0 and not (
                self.enable_expressions
                and self.expression_manager
                and self.expression_manager.is_transitioning
            ):
                self.state.blink_amount = blink_pattern(t, interval=3.2, duration=0.16)
        else:
            self._idle_sway_tilt = (0.0, 0.0, 0.0)
            self._idle_eye_look = (0.0, 0.0)

    def set_mouth(self, openness: float, width: float = 0.5, pucker: float = 0.0):
        """Set mouth shape parameters (takes priority over neutral expression mouth)."""
        self.state.mouth_openness = max(0.0, min(1.0, openness))
        self.state.mouth_width = max(0.0, min(1.0, width))
        self.state.lip_pucker = max(0.0, min(1.0, pucker))
        self._manual_mouth = True

    def set_blink(self, amount: float):
        """Set blink amount (overrides auto-blink)."""
        self.state.blink_amount = max(0.0, min(1.0, amount))

    def set_eye_look(self, x: float, y: float):
        """Set eye look direction."""
        self.state.eye_look_x = max(-1.0, min(1.0, x))
        self.state.eye_look_y = max(-1.0, min(1.0, y))
        self._manual_eye_look = True

    def set_head_tilt(self, x: float = 0.0, y: float = 0.0, z: float = 0.0):
        """Set head orientation."""
        self.state.head_tilt_x = x
        self.state.head_tilt_y = y
        self.state.head_tilt_z = z
        self._manual_tilt = True

    def set_expression(self, expression_name: str, duration: float | None = None):
        """Set facial expression."""
        if not self.enable_expressions or not self.expression_manager:
            return
        self._manual_mouth = False
        self.expression_manager.set_expression(expression_name, duration)

    def _apply_expression(self, expression: Expression):
        """Apply expression parameters onto head state."""
        self.state.eyebrow_raise = expression.eyebrow_raise
        self.state.eyebrow_asymmetry = expression.eyebrow_asymmetry
        self.state.smile_amount = expression.smile_amount
        self.state.mouth_width_mod = expression.mouth_width_mod

        if not self._manual_mouth:
            self.state.mouth_openness = expression.mouth_openness
            self.state.lip_pucker = expression.lip_pucker

        if expression.blink_amount > 0:
            self.state.blink_amount = expression.blink_amount
        self.state.eye_asymmetry = expression.eye_asymmetry
        self.state.eye_squint = expression.eye_squint
        self.state.eye_look_x = expression.eye_look_x
        self.state.eye_look_y = expression.eye_look_y

        self.state.head_tilt_x = expression.head_tilt[0]
        self.state.head_tilt_y = expression.head_tilt[1]
        self.state.head_tilt_z = expression.head_tilt[2]

    def get_current_expression(self) -> str | None:
        """Get name of current expression."""
        if self.expression_manager:
            return self.expression_manager.get_current_expression_name()
        return None

    def list_expressions(self) -> list[str]:
        """Get list of available expressions."""
        if self.expression_manager:
            return self.expression_manager.list_expressions()
        return []

    def _rotate_point(self, p: np.ndarray) -> np.ndarray:
        """Apply head rotation to a single point (used by tests and scalar code)."""
        rot = _build_rotation_matrix(
            self.state.head_tilt_x, self.state.head_tilt_y, self.state.head_tilt_z
        )
        if rot is None:
            return np.asarray(p, dtype=np.float64).copy()
        return rot @ np.asarray(p, dtype=np.float64)

    def _build_transform_and_params(self) -> dict:
        """Pre-compute per-frame transformation and surface-anchored facial coordinates."""
        g = self.geometry
        s = self.state
        style = g.style

        # Combine explicit/expression tilt with gentle idle 3D sway (unless manually locked)
        sway_x, sway_y, sway_z = (0.0, 0.0, 0.0) if self._manual_tilt else self._idle_sway_tilt
        rot = _build_rotation_matrix(
            s.head_tilt_x + sway_x,
            s.head_tilt_y + sway_y,
            s.head_tilt_z + sway_z,
        )
        breath = breathing_motion(self._time) * 2.2 if self.enable_idle_animation else 0.0
        idle = (
            np.array(s.idle_offset, dtype=np.float64) if self.enable_idle_animation else np.zeros(3)
        )

        rx, ry, rz = g.head_radii

        # Scale normalization so extreme characters (e.g. alien height 1.85) fit cleanly in frame
        max_dim = max(rx, ry, rz)
        overall_scale = 1.32 / max_dim if max_dim > 1.35 else 1.0

        # Effective eye separation and vertical placement
        sep = g.eye_separation
        eye_y = g.eye_height

        # Compute exact surface-anchored Z coordinates for each style so features never bury/float
        if style in ("robot", "square"):
            front_z = rz * 0.88
            eye_z = front_z - 0.03
            mouth_z = front_z - 0.02
            nose_z = front_z + 0.02
        elif style == "alien":
            # Alien head uses a wide forehead cranium tapering to a narrow chin
            cranium_rx, cranium_ry, cranium_rz = rx * 1.15, ry * 0.72, rz * 1.05
            eye_z = (
                _ellipsoid_surface_z(sep * 0.78, eye_y - 0.18, (cranium_rx, cranium_ry, cranium_rz))
                - 0.04
            )
            mouth_z = rz * 0.72
            nose_z = rz * 0.85
        elif style == "fish":
            # Fish eyes sit on the wide flanks, mouth right at the protruding +Z snout
            eye_z = _ellipsoid_surface_z(sep * 0.75, eye_y, (rx, ry, rz)) * 0.75
            mouth_z = rz * 0.96
            nose_z = rz * 0.95
        elif style == "dog":
            # Dog has a protruding snout; eyes sit above it on the upper cranium
            eye_z = _ellipsoid_surface_z(sep, eye_y, (rx, ry, rz)) - 0.02
            mouth_z = rz * 1.18
            nose_z = rz * 1.30
        else:
            eye_z = _ellipsoid_surface_z(sep, eye_y, (rx, ry, rz)) - 0.03
            mouth_z = _ellipsoid_surface_z(0.0, g.mouth_y, (rx, ry, rz)) - 0.02
            nose_z = _ellipsoid_surface_z(0.0, g.nose_height, (rx, ry, rz))

        # Per-eye blink/wink/squint factors
        blink_l = float(
            np.clip(
                s.blink_amount + max(0.0, -s.eye_asymmetry) + max(0.0, s.eye_squint) * 0.45,
                0.0,
                1.0,
            )
        )
        blink_r = float(
            np.clip(
                s.blink_amount + max(0.0, s.eye_asymmetry) + max(0.0, s.eye_squint) * 0.45, 0.0, 1.0
            )
        )

        # Combine expression/manual eye look with idle saccades
        idle_lx, idle_ly = (
            (0.0, 0.0)
            if (self._manual_eye_look or s.eye_look_x != 0.0 or s.eye_look_y != 0.0)
            else self._idle_eye_look
        )
        eye_look_x = float(np.clip(s.eye_look_x + idle_lx, -1.0, 1.0)) * 0.055
        eye_look_y = float(np.clip(s.eye_look_y + idle_ly, -1.0, 1.0)) * 0.045

        # Mouth parameters
        mouth_h = g.mouth_height_base + s.mouth_openness * 0.24
        mouth_w = g.mouth_width_base * (0.78 + s.mouth_width * 0.44 + s.mouth_width_mod * 0.25)
        mouth_w = max(0.08, mouth_w * (1.0 - s.lip_pucker * 0.35))

        return {
            "g": g,
            "s": s,
            "style": style,
            "time": self._time if self.enable_idle_animation else 0.0,
            "rot": rot,
            "breath": breath,
            "idle": idle,
            "scale": overall_scale,
            "rx": rx,
            "ry": ry,
            "rz": rz,
            "sep": sep,
            "eye_y": eye_y,
            "eye_z": eye_z,
            "mouth_z": mouth_z,
            "nose_z": nose_z,
            "blink_l": blink_l,
            "blink_r": blink_r,
            "eye_look_x": eye_look_x,
            "eye_look_y": eye_look_y,
            "mouth_h": mouth_h,
            "mouth_w": mouth_w,
        }

    def _transform_points(self, points: np.ndarray, ctx: dict) -> np.ndarray:
        """Transform world points (N, 3) into local head space."""
        p: np.ndarray = points - ctx["idle"]
        if ctx["rot"] is not None:
            p = p @ ctx["rot"].T
        if ctx["breath"] != 0.0:
            p = p - np.array([0.0, ctx["breath"], 0.0], dtype=np.float64)
        if ctx["scale"] != 1.0:
            p = p / ctx["scale"]
        return p

    def _evaluate_components(self, p: np.ndarray, ctx: dict) -> dict[str, np.ndarray]:
        """
        Evaluate head SDF and its semantic sub-components on local points `p` (N, 3).

        Returns a dict with:
            - "total": combined SDF distance (already scaled back to world units)
            - "eyeball": distance to eyeballs (inf if none)
            - "pupil": distance to pupil regions
            - "mouth": distance to mouth cavity/lips
            - "accent": distance to distinctive extras (antenna, visor, horns, ears, fins, beard)
        """
        g: HeadGeometry = ctx["g"]
        s: HeadState = ctx["s"]
        style: str = ctx["style"]
        rx, ry, rz = ctx["rx"], ctx["ry"], ctx["rz"]
        sep = ctx["sep"]
        eye_y = ctx["eye_y"]
        eye_z = ctx["eye_z"]
        mouth_z = ctx["mouth_z"]
        nose_z = ctx["nose_z"]
        blink_l, blink_r = ctx["blink_l"], ctx["blink_r"]
        look_x, look_y = ctx["eye_look_x"], ctx["eye_look_y"]
        mouth_h, mouth_w = ctx["mouth_h"], ctx["mouth_w"]

        n = len(p)
        inf_arr = np.full(n, 1e6, dtype=np.float64)
        accent_d = inf_arr.copy()

        # =====================================================================
        # 1. BASE CRANIUM / HEAD SHAPE (Style-specific silhouettes + live motion!)
        # =====================================================================
        t_anim = ctx["time"]

        if style == "robot":
            # Rounded mechanical box head
            head = sdf_rounded_box_vec(p, (0.0, 0.0, 0.0), (rx * 0.92, ry * 0.92, rz * 0.88), 0.16)

            # Cylindrical ear bolts on left and right
            ear_l = sdf_capsule_vec(p, (-rx * 1.06, 0.05, 0.0), (-rx * 0.86, 0.05, 0.0), 0.16)
            ear_r = sdf_capsule_vec(p, (rx * 0.86, 0.05, 0.0), (rx * 1.06, 0.05, 0.0), 0.16)
            ears = sdf_union_vec(ear_l, ear_r)
            head = sdf_smooth_union_vec(head, ears, 0.04)

            # Springy bobbing antenna stalk + glowing tip bulb
            ant_sway = math.sin(t_anim * 3.2) * 0.10 if t_anim > 0 else 0.0
            stalk = sdf_capsule_vec(p, (0.0, ry * 0.90, 0.0), (ant_sway, ry * 1.32, 0.0), 0.045)
            bulb = sdf_sphere_vec(p, (ant_sway * 1.15, ry * 1.38, 0.0), 0.11)
            antenna = sdf_smooth_union_vec(stalk, bulb, 0.03)
            head = sdf_smooth_union_vec(head, antenna, 0.04)
            accent_d = sdf_union_vec(ears, antenna)

        elif style == "square":
            # Crisp blocky chamfered cube head
            head = sdf_rounded_box_vec(p, (0.0, 0.0, 0.0), (rx * 0.92, ry * 0.92, rz * 0.88), 0.06)
            # Blocky square ears
            ear_l = sdf_rounded_box_vec(p, (-rx * 0.96, 0.0, 0.0), (0.10, 0.22, 0.14), 0.02)
            ear_r = sdf_rounded_box_vec(p, (rx * 0.96, 0.0, 0.0), (0.10, 0.22, 0.14), 0.02)
            head = sdf_smooth_union_vec(head, sdf_union_vec(ear_l, ear_r), 0.02)

        elif style == "alien":
            # Iconic Grey alien: bulbous upper cranium tapering cleanly to a narrow chin
            cranium = sdf_ellipsoid_vec(p, (0.0, 0.35, 0.0), (rx * 1.20, ry * 0.62, rz * 1.05))
            jaw = sdf_round_cone_vec(p, (0.0, -ry * 0.62, 0.05), (0.0, 0.25, 0.0), 0.24, rx * 0.92)
            head = sdf_smooth_union_vec(cranium, jaw, 0.32)

        elif style == "cat":
            # Rounded feline head with slightly wider cheeks
            head = sdf_ellipsoid_vec(p, (0.0, -0.05, 0.0), (rx * 1.04, ry * 0.92, rz * 0.96))
            # Cute periodic right-ear twitch!
            twitch = (
                (max(0.0, math.sin(t_anim * 2.1) - 0.88) / 0.12) * math.sin(t_anim * 28.0) * 0.12
                if t_anim > 0
                else 0.0
            )
            ear_l = sdf_round_cone_vec(p, (-0.56, 0.68, -0.02), (-0.84, 1.48, 0.02), 0.34, 0.05)
            ear_r = sdf_round_cone_vec(
                p, (0.56, 0.68, -0.02), (0.84 + twitch, 1.48 - abs(twitch) * 0.5, 0.02), 0.34, 0.05
            )
            # Inner ear hollows (carved slightly on front of ears)
            ear_in_l = sdf_round_cone_vec(p, (-0.56, 0.78, 0.20), (-0.78, 1.32, 0.16), 0.16, 0.03)
            ear_in_r = sdf_round_cone_vec(
                p,
                (0.56, 0.78, 0.20),
                (0.78 + twitch * 0.8, 1.32 - abs(twitch) * 0.4, 0.16),
                0.16,
                0.03,
            )
            ears = sdf_smooth_subtraction_vec(
                sdf_union_vec(ear_in_l, ear_in_r), sdf_union_vec(ear_l, ear_r), 0.04
            )
            head = sdf_smooth_union_vec(head, ears, 0.14)

            # Cute cheek puffs + 3 gently wiggling whiskers on each side
            w_wig = math.sin(t_anim * 4.0) * 0.035 if t_anim > 0 else 0.0
            w_d = inf_arr.copy()
            for wy, wz, dy in ((0.0, 0.68, 0.08), (-0.12, 0.72, 0.0), (-0.24, 0.68, -0.08)):
                wl = sdf_capsule_vec(p, (-0.52, wy, wz), (-1.28, wy + dy + w_wig, wz - 0.10), 0.028)
                wr = sdf_capsule_vec(p, (0.52, wy, wz), (1.28, wy + dy + w_wig, wz - 0.10), 0.028)
                w_d = sdf_union_vec(w_d, sdf_union_vec(wl, wr))
            head = sdf_smooth_union_vec(head, w_d, 0.02)
            accent_d = sdf_union_vec(ears, w_d)

        elif style == "dog":
            # Friendly canine cranium + protruding muzzle + bouncy floppy ears
            cranium = sdf_ellipsoid_vec(p, (0.0, 0.05, -0.05), (rx * 0.94, ry * 0.92, rz * 0.94))
            muzzle = sdf_ellipsoid_vec(p, (0.0, -0.22, rz * 0.78), (0.44, 0.30, 0.46))
            head = sdf_smooth_union_vec(cranium, muzzle, 0.18)

            ear_flop = math.sin(t_anim * 2.4) * 0.10 if t_anim > 0 else 0.0
            ear_l = sdf_round_cone_vec(
                p,
                (-0.78, 0.42, 0.05),
                (-1.08 - ear_flop, -0.62 + abs(ear_flop) * 0.4, 0.12),
                0.28,
                0.18,
            )
            ear_r = sdf_round_cone_vec(
                p,
                (0.78, 0.42, 0.05),
                (1.08 + ear_flop, -0.62 + abs(ear_flop) * 0.4, 0.12),
                0.28,
                0.18,
            )
            ears = sdf_union_vec(ear_l, ear_r)
            head = sdf_smooth_union_vec(head, ears, 0.12)
            accent_d = ears

        elif style == "skull":
            # Anatomical stylized skull: rounded cranium + narrower bony jaw + sunken cheeks
            cranium = sdf_ellipsoid_vec(p, (0.0, 0.22, -0.04), (rx * 0.98, ry * 0.72, rz * 1.02))
            jaw = sdf_rounded_box_vec(p, (0.0, -0.58, 0.12), (0.52, 0.46, 0.62), 0.18)
            head = sdf_smooth_union_vec(cranium, jaw, 0.16)
            # Hollow out cheekbones under the zygomatic arch
            cheek_l = sdf_sphere_vec(p, (-0.78, -0.34, 0.42), 0.34)
            cheek_r = sdf_sphere_vec(p, (0.78, -0.34, 0.42), 0.34)
            head = sdf_smooth_subtraction_vec(sdf_union_vec(cheek_l, cheek_r), head, 0.10)

        elif style == "monster":
            # Wide squat head with heavy brow and curved horns on top!
            head = sdf_ellipsoid_vec(p, (0.0, -0.05, 0.0), (rx, ry, rz))
            # Curved horns (two-segment round cones)
            horn_l1 = sdf_round_cone_vec(p, (-0.62, 0.70, 0.05), (-1.04, 1.25, 0.12), 0.24, 0.12)
            horn_l2 = sdf_round_cone_vec(p, (-1.04, 1.25, 0.12), (-0.88, 1.62, 0.22), 0.12, 0.03)
            horn_r1 = sdf_round_cone_vec(p, (0.62, 0.70, 0.05), (1.04, 1.25, 0.12), 0.24, 0.12)
            horn_r2 = sdf_round_cone_vec(p, (1.04, 1.25, 0.12), (0.88, 1.62, 0.22), 0.12, 0.03)
            horns = sdf_union_vec(
                sdf_smooth_union_vec(horn_l1, horn_l2, 0.06),
                sdf_smooth_union_vec(horn_r1, horn_r2, 0.06),
            )
            head = sdf_smooth_union_vec(head, horns, 0.10)
            accent_d = horns

        elif style == "fish":
            # Streamlined oval fish head + gently swimming dorsal & pectoral fins!
            head = sdf_ellipsoid_vec(p, (0.0, 0.0, 0.0), (rx, ry, rz))
            swim = math.sin(t_anim * 4.5) * 0.14 if t_anim > 0 else 0.0
            fin_top1 = sdf_round_cone_vec(
                p, (0.0, ry * 0.85, 0.15), (swim * 0.7, ry * 1.48, -0.32), 0.16, 0.05
            )
            fin_top2 = sdf_round_cone_vec(
                p, (0.0, ry * 0.75, -0.15), (-swim * 0.5, ry * 1.30, -0.58), 0.14, 0.04
            )
            fin_l = sdf_round_cone_vec(
                p,
                (-rx * 0.86, -0.15, -0.05),
                (-rx * 1.58, -0.45 + swim, -0.25 + swim * 0.6),
                0.20,
                0.05,
            )
            fin_r = sdf_round_cone_vec(
                p,
                (rx * 0.86, -0.15, -0.05),
                (rx * 1.58, -0.45 - swim, -0.25 - swim * 0.6),
                0.20,
                0.05,
            )
            fins = sdf_union_vec(
                sdf_smooth_union_vec(fin_top1, fin_top2, 0.08), sdf_union_vec(fin_l, fin_r)
            )
            head = sdf_smooth_union_vec(head, fins, 0.10)
            accent_d = fins

        elif style == "baby":
            # Plump spherical toddler head + chubby cheeks + bouncy curly hair tuft
            head = sdf_ellipsoid_vec(p, (0.0, 0.0, 0.0), (rx, ry, rz))
            cheek_l = sdf_sphere_vec(p, (-0.56, -0.22, rz * 0.65), 0.42)
            cheek_r = sdf_sphere_vec(p, (0.56, -0.22, rz * 0.65), 0.42)
            head = sdf_smooth_union_vec(head, sdf_union_vec(cheek_l, cheek_r), 0.25)
            bob = math.sin(t_anim * 3.0) * 0.07 if t_anim > 0 else 0.0
            curl1 = sdf_round_cone_vec(
                p,
                (0.0, ry * 0.94, 0.12),
                (0.24 + bob, ry * 1.24 + abs(bob) * 0.3, 0.16),
                0.13,
                0.06,
            )
            curl2 = sdf_round_cone_vec(
                p,
                (0.24 + bob, ry * 1.24 + abs(bob) * 0.3, 0.16),
                (0.04 + bob * 1.2, ry * 1.34, 0.20),
                0.06,
                0.04,
            )
            curl = sdf_smooth_union_vec(curl1, curl2, 0.04)
            head = sdf_smooth_union_vec(head, curl, 0.06)
            accent_d = curl

        elif style == "elder":
            # Narrower weathered face + beard/mustache silhouette
            head = sdf_ellipsoid_vec(p, (0.0, 0.05, 0.0), (rx, ry * 0.92, rz))
            # Sculpted beard along lower jaw
            beard = sdf_round_cone_vec(p, (0.0, -ry * 0.88, 0.22), (0.0, -0.35, 0.26), 0.28, 0.62)
            head = sdf_smooth_union_vec(head, beard, 0.18)
            # Mustache under nose
            must_l = sdf_capsule_vec(
                p, (-0.05, -0.22, mouth_z + 0.08), (-0.34, -0.28, mouth_z - 0.02), 0.07
            )
            must_r = sdf_capsule_vec(
                p, (0.05, -0.22, mouth_z + 0.08), (0.34, -0.28, mouth_z - 0.02), 0.07
            )
            mustache = sdf_union_vec(must_l, must_r)
            head = sdf_smooth_union_vec(head, mustache, 0.05)
            accent_d = sdf_union_vec(beard, mustache)

        elif style == "cute":
            # Chibi kawaii head: wide soft cheeks + small ears
            head = sdf_ellipsoid_vec(p, (0.0, 0.0, 0.0), (rx, ry, rz))
            cheek_l = sdf_sphere_vec(p, (-0.52, -0.18, rz * 0.56), 0.38)
            cheek_r = sdf_sphere_vec(p, (0.52, -0.18, rz * 0.56), 0.38)
            head = sdf_smooth_union_vec(head, sdf_union_vec(cheek_l, cheek_r), 0.24)
            ear_l = sdf_sphere_vec(p, (-rx * 0.95, 0.02, -0.05), 0.18)
            ear_r = sdf_sphere_vec(p, (rx * 0.95, 0.02, -0.05), 0.18)
            head = sdf_smooth_union_vec(head, sdf_union_vec(ear_l, ear_r), 0.08)

        else:
            # Classic organic human head (default, round, tall, wide, cyclops)
            # Subtle jawline sculpting + side ears
            head = sdf_ellipsoid_vec(p, (0.0, 0.0, 0.0), (rx, ry, rz))
            ear_l = sdf_ellipsoid_vec(p, (-rx * 0.96, 0.02, -0.06), (0.12, 0.24, 0.16))
            ear_r = sdf_ellipsoid_vec(p, (rx * 0.96, 0.02, -0.06), (0.12, 0.24, 0.16))
            head = sdf_smooth_union_vec(head, sdf_union_vec(ear_l, ear_r), 0.07)

        result = head

        # =====================================================================
        # 2. EYES (Sockets + Eyeballs + Recessed Pupil Dimples + Blinking)
        # =====================================================================
        eyeball_d = inf_arr.copy()
        pupil_d = inf_arr.copy()

        if style == "cyclops" or sep == 0.0:
            # Single giant centered eye
            eye_pos = (0.0, eye_y, eye_z)
            socket = sdf_sphere_vec(p, eye_pos, g.eye_socket_radius)
            result = sdf_smooth_subtraction_vec(socket, result, g.eye_socket_smooth)

            open_scale = 1.0 - max(blink_l, blink_r) * 0.85
            if open_scale > 0.12:
                eb_r = g.eyeball_radius * open_scale
                eb_pos = (look_x * 1.4, eye_y + look_y * 1.4, eye_z + 0.04)
                eb = sdf_sphere_vec(p, eb_pos, eb_r)
                # Carve crisp iris/pupil dimple on front of eyeball so monochrome ASCII shows pupil!
                p_pos = (
                    eb_pos[0] + look_x * 0.8,
                    eb_pos[1] + look_y * 0.8,
                    eb_pos[2] + eb_r * 0.92,
                )
                pupil_d = sdf_sphere_vec(p, p_pos, g.pupil_radius * 1.15)
                eb = sdf_smooth_subtraction_vec(
                    sdf_sphere_vec(p, p_pos, g.pupil_radius * 0.85), eb, 0.02
                )
                eyeball_d = eb
                result = sdf_smooth_union_vec(eb, result, g.eyeball_smooth)

        elif style == "robot":
            # Recessed rectangular glowing visor across the forehead!
            visor_pos = (0.0, eye_y, eye_z + 0.02)
            visor = sdf_rounded_box_vec(p, visor_pos, (rx * 0.72, 0.20, 0.16), 0.04)
            result = sdf_smooth_subtraction_vec(visor, result, 0.02)

            # Twin mechanical optic lenses inside the visor
            for sign, b_amt in ((-1.0, blink_l), (1.0, blink_r)):
                open_scale = 1.0 - b_amt * 0.85
                if open_scale > 0.12:
                    cx = sign * min(sep * 0.72, rx * 0.45) + look_x
                    cy = eye_y + look_y
                    cz = eye_z - 0.02
                    lens = sdf_rounded_box_vec(
                        p, (cx, cy, cz), (0.14, 0.11 * open_scale, 0.10), 0.03
                    )
                    p_pos = (cx + look_x * 0.4, cy + look_y * 0.4, cz + 0.10)
                    p_sph = sdf_sphere_vec(p, p_pos, g.pupil_radius)
                    pupil_d = sdf_union_vec(pupil_d, p_sph)
                    lens = sdf_smooth_subtraction_vec(
                        sdf_sphere_vec(p, p_pos, g.pupil_radius * 0.7), lens, 0.01
                    )
                    eyeball_d = sdf_union_vec(eyeball_d, lens)
                    result = sdf_smooth_union_vec(lens, result, 0.015)

        elif style == "square":
            # Crisp square sockets & square eyes
            for sign, b_amt in ((-1.0, blink_l), (1.0, blink_r)):
                ex = sign * sep
                sock = sdf_rounded_box_vec(
                    p,
                    (ex, eye_y, eye_z + 0.02),
                    (g.eye_socket_radius, g.eye_socket_radius, 0.16),
                    0.02,
                )
                result = sdf_smooth_subtraction_vec(sock, result, g.eye_socket_smooth)

                open_scale = 1.0 - b_amt * 0.85
                if open_scale > 0.12:
                    eb = sdf_rounded_box_vec(
                        p,
                        (ex + look_x, eye_y + look_y, eye_z - 0.02),
                        (g.eyeball_radius, g.eyeball_radius * open_scale, 0.10),
                        0.02,
                    )
                    p_pos = (ex + look_x * 1.4, eye_y + look_y * 1.4, eye_z + 0.09)
                    pupil_d = sdf_union_vec(pupil_d, sdf_sphere_vec(p, p_pos, g.pupil_radius * 1.2))
                    eb = sdf_smooth_subtraction_vec(
                        sdf_sphere_vec(p, p_pos, g.pupil_radius * 0.85), eb, 0.01
                    )
                    eyeball_d = sdf_union_vec(eyeball_d, eb)
                    result = sdf_smooth_union_vec(eb, result, g.eyeball_smooth)

        elif style == "alien":
            # Huge tilted almond eyes angled outward
            tilt = 0.36  # ~21 degrees
            ct, st = math.cos(tilt), math.sin(tilt)
            for sign, b_amt in ((-1.0, blink_l), (1.0, blink_r)):
                ex = sign * 0.42
                ey = eye_y - 0.10
                ez = eye_z
                q = p - np.array([ex, ey, ez], dtype=np.float64)
                # Rotate in XY plane (mirror for left/right)
                qx = ct * q[:, 0] - sign * st * q[:, 1]
                qy = sign * st * q[:, 0] + ct * q[:, 1]
                q_rot = np.stack([qx, qy, q[:, 2]], axis=-1)

                almond_sock = sdf_ellipsoid_vec(q_rot, (0.0, 0.0, 0.0), (0.34, 0.20, 0.22))
                result = sdf_smooth_subtraction_vec(almond_sock, result, 0.08)

                open_scale = 1.0 - b_amt * 0.85
                if open_scale > 0.12:
                    almond_eye = sdf_ellipsoid_vec(
                        q_rot, (look_x * 0.5, look_y * 0.5, 0.01), (0.28, 0.16 * open_scale, 0.16)
                    )
                    # Dark alien eye center dimple
                    p_pos = (ex + look_x, ey + look_y, ez + 0.16)
                    pupil_d = sdf_union_vec(pupil_d, sdf_sphere_vec(p, p_pos, g.pupil_radius * 1.1))
                    almond_eye = sdf_smooth_subtraction_vec(
                        sdf_sphere_vec(p, p_pos, g.pupil_radius * 0.7), almond_eye, 0.02
                    )
                    eyeball_d = sdf_union_vec(eyeball_d, almond_eye)
                    result = sdf_smooth_union_vec(almond_eye, result, 0.03)

        elif style == "skull":
            # Huge deep EMPTY eye sockets (no eyeballs!)
            sock_l = sdf_ellipsoid_vec(
                p,
                (-sep, eye_y, eye_z),
                (g.eye_socket_radius * 1.05, g.eye_socket_radius * 0.95, 0.34),
            )
            sock_r = sdf_ellipsoid_vec(
                p,
                (sep, eye_y, eye_z),
                (g.eye_socket_radius * 1.05, g.eye_socket_radius * 0.95, 0.34),
            )
            result = sdf_smooth_subtraction_vec(sock_l, result, g.eye_socket_smooth)
            result = sdf_smooth_subtraction_vec(sock_r, result, g.eye_socket_smooth)

        elif style == "fish":
            # Bulging side-mounted eyes that protrude cleanly on the flanks
            for sign, b_amt in ((-1.0, blink_l), (1.0, blink_r)):
                ex = sign * (rx * 0.82)
                ey = eye_y
                ez = eye_z
                ridge = sdf_sphere_vec(p, (ex, ey, ez), g.eye_socket_radius * 1.15)
                result = sdf_smooth_union_vec(ridge, result, 0.08)

                open_scale = 1.0 - b_amt * 0.85
                if open_scale > 0.12:
                    eb_pos = (ex + sign * 0.08, ey + look_y, ez + 0.08)
                    eb = sdf_sphere_vec(p, eb_pos, g.eyeball_radius * 1.1 * open_scale)
                    p_pos = (
                        eb_pos[0] + sign * 0.06,
                        eb_pos[1] + look_y * 0.5,
                        eb_pos[2] + g.eyeball_radius * 0.85,
                    )
                    pupil_d = sdf_union_vec(
                        pupil_d, sdf_sphere_vec(p, p_pos, g.pupil_radius * 1.15)
                    )
                    eb = sdf_smooth_subtraction_vec(
                        sdf_sphere_vec(p, p_pos, g.pupil_radius * 0.8), eb, 0.015
                    )
                    eyeball_d = sdf_union_vec(eyeball_d, eb)
                    result = sdf_smooth_union_vec(eb, result, 0.03)

        else:
            # Standard sculpted eye sockets + eyeballs + pupil dimples (human, cat, dog, baby, monster, cute, elder)
            # Clamp separation so sockets stay cleanly on the face
            eff_sep = min(sep, rx * 0.52)
            for sign, b_amt in ((-1.0, blink_l), (1.0, blink_r)):
                ex = sign * eff_sep
                ez = _ellipsoid_surface_z(ex, eye_y, (rx, ry, rz)) - 0.03
                sock_r_x = g.eye_socket_radius * (1.12 if style == "cat" else 1.0)
                sock_r_y = g.eye_socket_radius * (0.88 if style == "cat" else 1.0)
                sock = sdf_ellipsoid_vec(
                    p, (ex, eye_y, ez + 0.03), (sock_r_x, sock_r_y, g.eye_socket_radius * 1.1)
                )
                result = sdf_smooth_subtraction_vec(sock, result, g.eye_socket_smooth)

                open_scale = 1.0 - b_amt * 0.85
                if open_scale > 0.12:
                    eb_r = g.eyeball_radius * open_scale
                    eb_pos = (ex + look_x, eye_y + look_y, ez + 0.02)
                    eb = sdf_sphere_vec(p, eb_pos, eb_r)

                    # Pupil dimple (vertical slit for cat, round for everyone else)
                    p_pos = (
                        eb_pos[0] + look_x * 0.6,
                        eb_pos[1] + look_y * 0.6,
                        eb_pos[2] + eb_r * 0.88,
                    )
                    if style == "cat":
                        p_shape = sdf_ellipsoid_vec(
                            p, p_pos, (g.pupil_radius * 0.45, g.pupil_radius * 1.45, 0.07)
                        )
                    else:
                        p_shape = sdf_sphere_vec(p, p_pos, g.pupil_radius * 1.1)
                    pupil_d = sdf_union_vec(pupil_d, p_shape)
                    eb = sdf_smooth_subtraction_vec(
                        sdf_ellipsoid_vec(
                            p,
                            p_pos,
                            (
                                g.pupil_radius * (0.38 if style == "cat" else 0.82),
                                g.pupil_radius * (1.30 if style == "cat" else 0.82),
                                0.055,
                            ),
                        ),
                        eb,
                        0.015,
                    )
                    eyeball_d = sdf_union_vec(eyeball_d, eb)
                    result = sdf_smooth_union_vec(eb, result, g.eyeball_smooth)

        # =====================================================================
        # 3. EYEBROWS (Driven by eyebrow_raise & eyebrow_asymmetry!)
        # =====================================================================
        if style not in ("alien", "fish", "skull", "robot"):
            brow_base_y = eye_y + g.eye_socket_radius + 0.08 + s.eyebrow_raise * 0.09
            brow_thick = 0.065 if style in ("monster", "elder") else 0.042
            if style == "cyclops" or sep == 0.0:
                bz = _ellipsoid_surface_z(0.0, brow_base_y, (rx, ry, rz)) + 0.02
                brow = sdf_capsule_vec(
                    p,
                    (-0.36, brow_base_y - 0.04, bz - 0.04),
                    (0.36, brow_base_y - 0.04, bz - 0.04),
                    brow_thick,
                )
                result = sdf_smooth_union_vec(brow, result, 0.04)
            else:
                eff_sep = min(sep, rx * 0.52)
                for sign in (-1.0, 1.0):
                    # Asymmetry lifts one brow relative to the other
                    asym_lift = sign * s.eyebrow_asymmetry * 0.07
                    # Furrowed angle when angry (eyebrow_raise < 0)
                    inner_drop = max(0.0, -s.eyebrow_raise) * 0.08 + (
                        0.07 if style == "monster" else 0.0
                    )
                    outer_y = brow_base_y + asym_lift
                    inner_y = brow_base_y + asym_lift - inner_drop

                    ix = sign * max(0.08, eff_sep - 0.16)
                    ox = sign * (eff_sep + 0.18)
                    iz = _ellipsoid_surface_z(ix, inner_y, (rx, ry, rz)) + 0.02
                    oz = _ellipsoid_surface_z(ox, outer_y, (rx, ry, rz)) - 0.02
                    brow = sdf_capsule_vec(p, (ix, inner_y, iz), (ox, outer_y, oz), brow_thick)
                    result = sdf_smooth_union_vec(brow, result, 0.04)

        # =====================================================================
        # 4. NOSE (Style-specific: sculpted bridge, snout tip, carved skull cavity, etc.)
        # =====================================================================
        if style == "skull":
            # Inverted-triangle / heart-shaped CARVED nasal cavity!
            cavity_l = sdf_round_cone_vec(
                p, (-0.06, -0.10, nose_z + 0.04), (0.0, 0.12, nose_z + 0.04), 0.085, 0.03
            )
            cavity_r = sdf_round_cone_vec(
                p, (0.06, -0.10, nose_z + 0.04), (0.0, 0.12, nose_z + 0.04), 0.085, 0.03
            )
            result = sdf_smooth_subtraction_vec(sdf_union_vec(cavity_l, cavity_r), result, 0.03)

        elif style == "dog":
            # Shiny dark button dog nose right on tip of muzzle!
            dog_nose = sdf_ellipsoid_vec(p, (0.0, -0.10, rz * 1.24), (0.17, 0.12, 0.12))
            result = sdf_smooth_union_vec(dog_nose, result, 0.04)
            pupil_d = sdf_union_vec(pupil_d, dog_nose)

        elif style == "cat":
            # Cute small triangular cat nose
            cat_nose = sdf_round_cone_vec(
                p, (0.0, -0.09, nose_z + 0.04), (0.0, 0.01, nose_z + 0.02), 0.04, 0.09
            )
            result = sdf_smooth_union_vec(cat_nose, result, 0.03)

        elif style == "alien":
            # Two tiny carved nostril slits
            n_l = sdf_sphere_vec(p, (-0.055, -0.26, nose_z), 0.035)
            n_r = sdf_sphere_vec(p, (0.055, -0.26, nose_z), 0.035)
            result = sdf_smooth_subtraction_vec(sdf_union_vec(n_l, n_r), result, 0.02)

        elif style == "square":
            # Angular blocky nose
            nose = sdf_rounded_box_vec(
                p, (0.0, g.nose_height, nose_z + 0.04), (0.08, 0.14, 0.10), 0.02
            )
            result = sdf_smooth_union_vec(nose, result, g.nose_smooth)

        elif style not in ("robot", "fish") and g.nose_length > 0.03:
            # Sculpted nose bridge + tip (tapered round cone looks WAY better than a sphere!)
            top_y = g.nose_height + g.nose_length * 0.85
            tip_y = g.nose_height - g.nose_length * 0.35
            top_z = _ellipsoid_surface_z(0.0, top_y, (rx, ry, rz)) - 0.02
            tip_z = _ellipsoid_surface_z(0.0, tip_y, (rx, ry, rz)) + g.nose_length * 0.65
            nose = sdf_round_cone_vec(
                p,
                (0.0, top_y, top_z),
                (0.0, tip_y, tip_z),
                g.nose_width * 0.45,
                g.nose_width * 0.85,
            )
            result = sdf_smooth_union_vec(nose, result, g.nose_smooth)

        # =====================================================================
        # 5. MOUTH (Driven by openness, width, pucker, AND smile_amount!)
        # =====================================================================
        # Curve mouth Y quadratically with X for smiles (+1) and frowns (-1)
        smile_curve = s.smile_amount * 0.16 * np.clip((p[:, 0] / max(mouth_w, 0.15)) ** 2, 0.0, 1.4)
        p_mouth = p.copy()
        p_mouth[:, 1] = p[:, 1] - smile_curve

        if style == "robot":
            # Rectangular speaker grille mouth with vertical bar indentations
            mouth_box = sdf_rounded_box_vec(
                p_mouth,
                (0.0, g.mouth_y, mouth_z + 0.02),
                (mouth_w * 1.15, max(0.06, mouth_h), 0.16),
                0.02,
            )
            mouth_d = mouth_box
            result = sdf_smooth_subtraction_vec(mouth_box, result, 0.015)

        elif style == "fish":
            # Prominent puckered 3D fish lips (torus oriented along +Z)!
            lip_r = 0.14 + s.mouth_openness * 0.10
            lips = sdf_torus_vec(
                p_mouth, (0.0, g.mouth_y, mouth_z + 0.04), R=lip_r, r=0.075, axis="z"
            )
            mouth_hole = sdf_ellipsoid_vec(
                p_mouth, (0.0, g.mouth_y, mouth_z + 0.02), (lip_r * 0.85, lip_r * 0.75, 0.24)
            )
            result = sdf_smooth_union_vec(lips, result, 0.06)
            result = sdf_smooth_subtraction_vec(mouth_hole, result, 0.04)
            mouth_d = sdf_union_vec(lips, mouth_hole)

        elif style == "skull":
            # Wide grinning jaw cavity with sculpted bone teeth!
            mouth_cav = sdf_rounded_box_vec(
                p_mouth,
                (0.0, g.mouth_y - 0.10, mouth_z + 0.04),
                (mouth_w * 1.25, max(0.11, mouth_h * 1.1), 0.22),
                0.04,
            )
            result = sdf_smooth_subtraction_vec(mouth_cav, result, 0.04)
            # Teeth rows inside the jaw cavity
            teeth = inf_arr.copy()
            for tx in (-0.24, -0.12, 0.0, 0.12, 0.24):
                tooth = sdf_rounded_box_vec(
                    p_mouth, (tx, g.mouth_y - 0.10, mouth_z - 0.02), (0.042, 0.13, 0.06), 0.01
                )
                teeth = sdf_union_vec(teeth, tooth)
            result = sdf_smooth_union_vec(teeth, result, 0.01)
            mouth_d = mouth_cav

        elif style == "monster":
            # Wide roaring maw with sharp fangs!
            mouth_cav = sdf_ellipsoid_vec(
                p_mouth,
                (0.0, g.mouth_y, mouth_z + 0.02),
                (mouth_w * 1.15, max(0.14, mouth_h * 1.1), 0.26),
            )
            result = sdf_smooth_subtraction_vec(mouth_cav, result, g.mouth_smooth)
            # Two upper fangs + two lower fangs
            fang_ul = sdf_round_cone_vec(
                p,
                (-0.22, g.mouth_y + mouth_h * 0.85, mouth_z - 0.02),
                (-0.19, g.mouth_y + 0.01, mouth_z + 0.02),
                0.055,
                0.012,
            )
            fang_ur = sdf_round_cone_vec(
                p,
                (0.22, g.mouth_y + mouth_h * 0.85, mouth_z - 0.02),
                (0.19, g.mouth_y + 0.01, mouth_z + 0.02),
                0.055,
                0.012,
            )
            fangs = sdf_union_vec(fang_ul, fang_ur)
            result = sdf_smooth_union_vec(fangs, result, 0.015)
            mouth_d = mouth_cav

        else:
            # Smooth liquid mouth cavity (carved deeper so AO makes it clearly dark!)
            m_y = g.mouth_y - (0.06 if style == "dog" else 0.0)
            mouth_cav = sdf_ellipsoid_vec(
                p_mouth, (0.0, m_y, mouth_z + 0.04), (mouth_w, mouth_h, 0.24)
            )
            result = sdf_smooth_subtraction_vec(mouth_cav, result, g.mouth_smooth)
            mouth_d = mouth_cav

        scale = ctx["scale"]
        return {
            "total": result * scale,
            "eyeball": eyeball_d * scale,
            "pupil": pupil_d * scale,
            "mouth": mouth_d * scale,
            "accent": accent_d * scale,
        }

    def get_sdf(self) -> VectorizedSDF:
        """Get a vectorized-capable SDF callable for the current head state."""
        ctx = self._build_transform_and_params()

        def eval_vec(points: np.ndarray) -> np.ndarray:
            p = self._transform_points(points, ctx)
            return self._evaluate_components(p, ctx)["total"]

        return VectorizedSDF(eval_vec)

    def get_sdf_with_pupils(self) -> Callable[[Vec3], tuple[float, bool]]:
        """Get SDF function returning (distance, is_pupil) in synchronized local space."""
        ctx = self._build_transform_and_params()

        def sdf_with_pupils(point: Vec3) -> tuple[float, bool]:
            p = self._transform_points(_to_array(point).reshape(1, 3), ctx)
            comps = self._evaluate_components(p, ctx)
            dist = float(comps["total"][0])
            is_pupil = bool(dist < 0.06 and comps["pupil"][0] < 0.04)
            return dist, is_pupil

        return sdf_with_pupils

    def get_sdf_with_features(self) -> VectorizedFeatureSDF:
        """
        Get vectorized-capable SDF returning (distance, FacialFeature).

        Transforms points identically to the SDF geometry so feature colors stay
        locked to pupils, eyes, mouth, and accents during any head movement.
        """
        ctx = self._build_transform_and_params()

        def eval_vec(points: np.ndarray) -> np.ndarray:
            p = self._transform_points(points, ctx)
            return self._evaluate_components(p, ctx)["total"]

        def classify_vec(points: np.ndarray) -> np.ndarray:
            p = self._transform_points(points, ctx)
            comps = self._evaluate_components(p, ctx)
            out = np.full(len(points), FacialFeature.SKIN, dtype=object)

            # Priority order: accent < mouth < eye < pupil
            out[comps["accent"] < 0.03] = FacialFeature.ACCENT
            out[comps["mouth"] < 0.05] = FacialFeature.MOUTH
            out[comps["eyeball"] < 0.035] = FacialFeature.EYE
            out[comps["pupil"] < 0.035] = FacialFeature.PUPIL
            return out

        return VectorizedFeatureSDF(eval_vec, classify_vec)


class CharacterHead(Head):
    """
    Extended head with 16 distinct character presets and voice mappings.
    """

    VOICE_MAP: dict[str, str] = {
        "default": "en-US-AriaNeural",
        "round": "en-AU-NatashaNeural",
        "tall": "en-GB-RyanNeural",
        "wide": "en-US-DavisNeural",
        "robot": "en-US-GuyNeural",
        "cute": "en-US-JennyNeural",
        "alien": "en-US-TonyNeural",
        "cat": "en-US-SaraNeural",
        "dog": "en-US-ChristopherNeural",
        "baby": "en-US-AnaNeural",
        "elder": "en-GB-LibbyNeural",
        "skull": "en-US-EricNeural",
        "monster": "en-US-SteffanNeural",
        "cyclops": "en-US-RogerNeural",
        "fish": "en-US-MichelleNeural",
        "square": "en-US-AndrewNeural",
    }

    def __init__(self, character_name: str = "default", **kwargs):
        geometry = self._get_character_geometry(character_name)
        super().__init__(geometry=geometry, **kwargs)
        self.character_name = character_name

    @property
    def default_voice(self) -> str:
        """Get recommended default Edge TTS voice for this character."""
        return self._get_character_voice(self.character_name)

    @staticmethod
    def _get_character_voice(name: str) -> str:
        return CharacterHead.VOICE_MAP.get(name, "en-US-AriaNeural")

    @staticmethod
    def get_all_character_voices() -> dict[str, str]:
        """Get all character-to-voice mappings."""
        return dict(CharacterHead.VOICE_MAP)

    def _get_character_geometry(self, name: str) -> HeadGeometry:
        """Get geometry preset for a character."""
        presets = {
            "default": HeadGeometry(
                style="human",
                head_radii=(1.0, 1.3, 1.0),
                eye_socket_radius=0.18,
                eyeball_radius=0.13,
                eye_separation=0.35,
                eye_height=0.25,
                mouth_y=-0.38,
                mouth_width_base=0.30,
                mouth_height_base=0.07,
            ),
            "round": HeadGeometry(
                style="human",
                head_radii=(1.15, 1.12, 1.0),
                eye_socket_radius=0.20,
                eyeball_radius=0.14,
                eye_separation=0.34,
                eye_height=0.20,
                mouth_y=-0.34,
                mouth_width_base=0.32,
            ),
            "tall": HeadGeometry(
                style="human",
                head_radii=(0.88, 1.52, 0.90),
                eye_socket_radius=0.18,
                eyeball_radius=0.12,
                eye_separation=0.30,
                eye_height=0.38,
                mouth_y=-0.50,
                nose_length=0.22,
            ),
            "wide": HeadGeometry(
                style="human",
                head_radii=(1.24, 1.08, 0.94),
                eye_socket_radius=0.19,
                eyeball_radius=0.13,
                eye_separation=0.45,
                eye_height=0.20,
                mouth_y=-0.34,
                mouth_width_base=0.38,
            ),
            "robot": HeadGeometry(
                style="robot",
                head_radii=(1.0, 1.0, 1.0),
                eye_socket_radius=0.20,
                eyeball_radius=0.15,
                pupil_radius=0.055,
                eye_separation=0.50,
                eye_height=0.20,
                mouth_y=-0.38,
                mouth_width_base=0.36,
                mouth_height_base=0.06,
                nose_length=0.02,
                eye_socket_smooth=0.01,
                mouth_smooth=0.01,
                nose_smooth=0.01,
                eyeball_smooth=0.02,
            ),
            "cute": HeadGeometry(
                style="cute",
                head_radii=(1.12, 1.02, 1.0),
                eye_socket_radius=0.26,
                eyeball_radius=0.20,
                pupil_radius=0.08,
                eye_separation=0.34,
                eye_height=0.16,
                mouth_y=-0.28,
                mouth_width_base=0.22,
                mouth_height_base=0.05,
                nose_length=0.06,
            ),
            "alien": HeadGeometry(
                style="alien",
                head_radii=(0.90, 1.85, 0.85),
                eye_socket_radius=0.42,
                eyeball_radius=0.36,
                pupil_radius=0.12,
                eye_separation=0.50,
                eye_height=0.36,
                eye_depth=0.80,
                mouth_y=-0.72,
                mouth_height_base=0.035,
                mouth_width_base=0.18,
                nose_length=0.02,
                nose_width=0.06,
                eye_socket_smooth=0.14,
            ),
            "cat": HeadGeometry(
                style="cat",
                head_radii=(1.02, 1.08, 0.98),
                eye_socket_radius=0.22,
                eyeball_radius=0.16,
                pupil_radius=0.065,
                eye_separation=0.36,
                eye_height=0.20,
                mouth_y=-0.26,
                mouth_width_base=0.24,
                mouth_height_base=0.045,
                nose_length=0.08,
            ),
            "dog": HeadGeometry(
                style="dog",
                head_radii=(1.05, 1.15, 1.02),
                eye_socket_radius=0.21,
                eyeball_radius=0.15,
                pupil_radius=0.065,
                eye_separation=0.36,
                eye_height=0.26,
                mouth_y=-0.36,
                mouth_width_base=0.26,
                mouth_height_base=0.08,
                nose_length=0.18,
            ),
            "baby": HeadGeometry(
                style="baby",
                head_radii=(1.25, 1.25, 1.25),
                eye_socket_radius=0.32,
                eyeball_radius=0.26,
                pupil_radius=0.095,
                eye_separation=0.29,
                eye_height=0.36,
                eye_depth=0.90,
                mouth_y=-0.28,
                mouth_height_base=0.055,
                mouth_width_base=0.16,
                nose_length=0.06,
                nose_width=0.10,
                eye_socket_smooth=0.12,
                mouth_smooth=0.10,
                nose_smooth=0.10,
            ),
            "elder": HeadGeometry(
                style="elder",
                head_radii=(0.92, 1.38, 0.92),
                eye_socket_radius=0.18,
                eyeball_radius=0.12,
                eye_separation=0.33,
                eye_height=0.24,
                mouth_y=-0.42,
                mouth_height_base=0.06,
                mouth_width_base=0.26,
                nose_length=0.22,
                nose_width=0.14,
            ),
            "skull": HeadGeometry(
                style="skull",
                head_radii=(1.0, 1.28, 0.92),
                eye_socket_radius=0.28,
                eyeball_radius=0.01,
                eye_separation=0.35,
                eye_height=0.24,
                mouth_y=-0.34,
                mouth_height_base=0.11,
                mouth_width_base=0.30,
                nose_length=0.10,
                eye_socket_smooth=0.06,
                mouth_smooth=0.04,
            ),
            "monster": HeadGeometry(
                style="monster",
                head_radii=(1.26, 1.02, 1.05),
                eye_socket_radius=0.22,
                eyeball_radius=0.16,
                pupil_radius=0.05,
                eye_separation=0.52,
                eye_height=0.18,
                eye_depth=0.80,
                mouth_y=-0.36,
                mouth_height_base=0.15,
                mouth_width_base=0.40,
                nose_length=0.16,
                nose_width=0.16,
                eye_socket_smooth=0.07,
                mouth_smooth=0.08,
            ),
            "cyclops": HeadGeometry(
                style="cyclops",
                head_radii=(1.08, 1.22, 1.0),
                eye_socket_radius=0.40,
                eyeball_radius=0.34,
                pupil_radius=0.11,
                eye_separation=0.0,
                eye_height=0.28,
                eye_depth=0.90,
                mouth_y=-0.42,
                mouth_height_base=0.08,
                mouth_width_base=0.28,
                nose_length=0.12,
                nose_width=0.11,
                eye_socket_smooth=0.10,
            ),
            "fish": HeadGeometry(
                style="fish",
                head_radii=(0.86, 1.0, 1.22),
                eye_socket_radius=0.19,
                eyeball_radius=0.15,
                pupil_radius=0.065,
                eye_separation=0.58,
                eye_height=0.26,
                eye_depth=0.60,
                mouth_y=-0.20,
                mouth_height_base=0.12,
                mouth_width_base=0.32,
                nose_length=0.03,
                nose_width=0.06,
                eye_socket_smooth=0.08,
                mouth_smooth=0.12,
            ),
            "square": HeadGeometry(
                style="square",
                head_radii=(1.0, 1.0, 1.0),
                eye_socket_radius=0.17,
                eyeball_radius=0.12,
                pupil_radius=0.045,
                eye_separation=0.38,
                eye_height=0.24,
                mouth_y=-0.36,
                mouth_height_base=0.06,
                mouth_width_base=0.32,
                nose_length=0.09,
                nose_width=0.08,
                eye_socket_smooth=0.025,
                mouth_smooth=0.025,
                nose_smooth=0.025,
                eyeball_smooth=0.025,
            ),
        }
        return presets.get(name, presets["default"])


def create_simple_head_sdf(
    mouth_openness: float = 0.0,
    blink: float = 0.0,
    time: float = 0.0,
) -> Callable[[Vec3], float]:
    """
    Create a simple vectorized head SDF without instantiating the full Head class.
    """
    head = CharacterHead(
        character_name="default", enable_idle_animation=False, enable_expressions=False
    )
    head._time = time
    head.state.idle_offset = organic_noise(time)
    head.set_mouth(mouth_openness)
    head.set_blink(blink)
    return head.get_sdf()


DEFAULT_MORPH_SEQUENCE: list[str] = [
    "default",
    "cat",
    "robot",
    "alien",
    "skull",
    "monster",
    "fish",
    "dog",
    "cyclops",
    "baby",
]


class MorphingHead:
    """
    Liquid-morphing 3D head that smoothly transforms between character presets
    by interpolating their Signed Distance Functions (SDFs) in real time.
    """

    def __init__(
        self,
        characters: list[str] | None = None,
        hold_duration: float = 2.2,
        morph_duration: float = 1.4,
        enable_idle_animation: bool = True,
    ):
        self.characters = list(characters or DEFAULT_MORPH_SEQUENCE)
        if len(self.characters) < 2:
            self.characters = list(DEFAULT_MORPH_SEQUENCE)
        self.hold_duration = max(0.2, hold_duration)
        self.morph_duration = max(0.2, morph_duration)
        self._index = 0
        self._phase_time = 0.0
        self._morph_alpha = 0.0

        self.head_a = CharacterHead(self.characters[0], enable_idle_animation=enable_idle_animation)
        self.head_b = CharacterHead(self.characters[1], enable_idle_animation=enable_idle_animation)

    @property
    def status_label(self) -> str:
        """Human-readable status string showing current character or active morph."""
        name_a = self.characters[self._index]
        name_b = self.characters[(self._index + 1) % len(self.characters)]
        if self._morph_alpha <= 0.01:
            return f"Character: {name_a}"
        pct = int(self._morph_alpha * 100)
        return f"Liquid Morph: {name_a} -> {name_b} ({pct}%)"

    def update(self, dt: float):
        """Advance both heads and the liquid morph timeline."""
        self.head_a.update(dt)
        self.head_b.update(dt)

        self._phase_time += dt
        cycle = self.hold_duration + self.morph_duration

        if self._phase_time >= cycle:
            self._phase_time -= cycle
            self._index = (self._index + 1) % len(self.characters)
            next_idx = (self._index + 1) % len(self.characters)
            # Promote head_b to head_a preserving seamless animation time
            self.head_a = self.head_b
            self.head_b = CharacterHead(
                self.characters[next_idx],
                enable_idle_animation=self.head_a.enable_idle_animation,
            )
            self.head_b._time = self.head_a._time

        if self._phase_time <= self.hold_duration:
            self._morph_alpha = 0.0
        else:
            raw = (self._phase_time - self.hold_duration) / self.morph_duration
            raw = max(0.0, min(1.0, raw))
            # Smootherstep easing for silky liquid morphing
            self._morph_alpha = raw * raw * raw * (raw * (raw * 6.0 - 15.0) + 10.0)

    def set_expression(self, expression_name: str, duration: float | None = None):
        self.head_a.set_expression(expression_name, duration)
        self.head_b.set_expression(expression_name, duration)

    def set_head_tilt(self, x: float = 0.0, y: float = 0.0, z: float = 0.0):
        self.head_a.set_head_tilt(x, y, z)
        self.head_b.set_head_tilt(x, y, z)

    def set_mouth(self, openness: float, width: float = 0.5, pucker: float = 0.0):
        self.head_a.set_mouth(openness, width, pucker)
        self.head_b.set_mouth(openness, width, pucker)

    def get_sdf(self) -> VectorizedSDF:
        """Return the liquid-blended SDF for the current morph alpha."""
        alpha = self._morph_alpha
        if alpha <= 0.001:
            return self.head_a.get_sdf()
        if alpha >= 0.999:
            return self.head_b.get_sdf()

        sdf_a = self.head_a.get_sdf()
        sdf_b = self.head_b.get_sdf()
        one_minus = 1.0 - alpha

        def eval_vec(points: np.ndarray) -> np.ndarray:
            return one_minus * sdf_a.eval_vec(points) + alpha * sdf_b.eval_vec(points)

        return VectorizedSDF(eval_vec)

    def get_sdf_with_features(self) -> VectorizedFeatureSDF:
        """Return feature-classified liquid-blended SDF."""
        alpha = self._morph_alpha
        if alpha <= 0.001:
            return self.head_a.get_sdf_with_features()
        if alpha >= 0.999:
            return self.head_b.get_sdf_with_features()

        feat_a = self.head_a.get_sdf_with_features()
        feat_b = self.head_b.get_sdf_with_features()
        one_minus = 1.0 - alpha
        classifier = feat_a.classify_vec if alpha < 0.5 else feat_b.classify_vec

        def eval_vec(points: np.ndarray) -> np.ndarray:
            return one_minus * feat_a.eval_vec(points) + alpha * feat_b.eval_vec(points)

        return VectorizedFeatureSDF(eval_vec, classifier)
