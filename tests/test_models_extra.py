"""Additional coverage tests for MorphingHead, GestureController, AdaptiveQualityController, Camera, and all character SDF styles."""

import time

import numpy as np
import pytest

from liquid_ascii.model.gestures import GestureController, GestureState
from liquid_ascii.model.head import CharacterHead, FacialFeature, MorphingHead
from liquid_ascii.renderer.camera import Camera, project_point
from liquid_ascii.renderer.quality import (
    AdaptiveQualityController,
    QualityLevel,
    get_quality_preset,
)


class TestMorphingHead:
    def test_morph_lifecycle_and_blended_sdf(self):
        mh = MorphingHead(characters=["cat", "robot"], hold_duration=0.3, morph_duration=0.4)
        assert "Character: cat" in mh.status_label

        # During hold phase
        mh.update(0.2)
        assert mh._morph_alpha == 0.0
        sdf_hold = mh.get_sdf()
        assert isinstance(sdf_hold((0.0, 0.0, 0.0)), float)

        # Mid-morph phase
        mh.update(0.3)  # total 0.5 -> 50% through morph
        assert 0.0 < mh._morph_alpha < 1.0
        assert "Liquid Morph: cat -> robot" in mh.status_label

        mh.set_expression("happy")
        mh.set_head_tilt(0.1, 0.2, 0.0)
        mh.set_mouth(0.5, 0.6, 0.1)

        blended_sdf = mh.get_sdf()
        blended_feat = mh.get_sdf_with_features()
        pts = np.array([[0.0, 0.0, 1.0], [0.0, 0.0, 0.0]], dtype=np.float64)
        dists = blended_sdf.eval_vec(pts)
        assert dists.shape == (2,)
        dist_f, feat = blended_feat((0.0, 0.0, 1.0))
        assert isinstance(dist_f, float)
        assert isinstance(feat, FacialFeature)

        # Advance past full cycle to wrap to next character
        mh.update(0.3)
        assert mh.characters[mh._index] == "robot"

        # Single-character list falls back to DEFAULT_MORPH_SEQUENCE
        mh_fallback = MorphingHead(characters=["cat"])
        assert len(mh_fallback.characters) >= 2


class TestAllCharacterStylesEvaluation:
    @pytest.mark.parametrize("character_name", sorted(CharacterHead.VOICE_MAP.keys()))
    def test_every_character_evaluates_sdf_and_features(self, character_name: str):
        head = CharacterHead(character_name=character_name, enable_idle_animation=True)
        head.update(0.5)
        head.set_mouth(0.4, 0.6, 0.2)
        feat_sdf = head.get_sdf_with_features()
        pts = np.array(
            [
                [0.0, 0.0, 0.0],
                [0.0, 0.25, 1.0],
                [0.0, -0.35, 1.0],
                [0.8, 0.8, 0.0],
                [0.0, 1.3, 0.0],
            ],
            dtype=np.float64,
        )
        dists = feat_sdf.eval_vec(pts)
        feats = feat_sdf.classify_vec(pts)
        assert dists.shape == (5,)
        assert np.all(np.isfinite(dists))
        assert len(feats) == 5


class TestGestureController:
    def test_gestures_nod_shake_tilt_look_at_and_idle(self):
        gc = GestureController()

        gc.nod(duration=1.0, intensity=1.0)
        tx, ty, tz, ex, ey = gc.update(0.05)
        assert ty == 0.0 and tz == 0.0 and ex == 0.0
        assert isinstance(tx, float) and isinstance(ey, float)

        gc.shake(duration=1.0, intensity=1.0)
        vals = gc.update(0.05)
        assert len(vals) == 5

        gc.tilt(duration=1.0, direction="left", intensity=1.0)
        assert gc._evaluate_tilt(gc.current_gesture, 0.5)[2] < 0.0
        gc.tilt(duration=1.0, direction="right", intensity=1.0)
        assert gc._evaluate_tilt(gc.current_gesture, 0.15)[2] > 0.0
        assert gc._evaluate_tilt(gc.current_gesture, 0.5)[2] > 0.0
        assert gc._evaluate_tilt(gc.current_gesture, 0.9)[2] >= 0.0

        gc.look_at(0.5, -0.5, duration=1.0)
        _, _, _, lx, ly = gc._evaluate_look_at(gc.current_gesture, 1.0)
        assert lx == pytest.approx(0.5)
        assert ly == pytest.approx(-0.5)

        # Completed gesture clears itself
        gc.current_gesture = GestureState(
            name="unknown", start_time=time.time() - 5.0, duration=1.0, params={}
        )
        gc.update(0.1)
        assert gc.current_gesture is None

        # Idle behavior triggers an action once next_idle_action elapsed
        gc.enable_idle_behavior(True)
        gc.next_idle_action = 0.1
        gc.update(0.2)
        assert gc.current_gesture is not None

        gc.stop_gesture()
        assert gc.current_gesture is None


class TestQualityAndCamera:
    def test_adaptive_quality_downgrade_and_upgrade(self):
        ctrl = AdaptiveQualityController(target_fps=20.0, initial_quality=QualityLevel.ULTRA)
        assert "Ultra" in str(ctrl.get_current_preset())
        assert get_quality_preset(QualityLevel.AUTO).name == "High"

        # 10 low FPS samples trigger downgrade ULTRA -> HIGH
        result = None
        for _ in range(10):
            result = ctrl.update(5.0)
        assert result == QualityLevel.HIGH

        # Downgrade to MEDIUM then LOW
        for expected in (QualityLevel.MEDIUM, QualityLevel.LOW):
            for _ in range(10):
                result = ctrl.update(5.0)
            assert result == expected

        # Upgrade LOW -> MEDIUM -> HIGH -> ULTRA
        for expected in (QualityLevel.MEDIUM, QualityLevel.HIGH, QualityLevel.ULTRA):
            for _ in range(10):
                result = ctrl.update(40.0)
            assert result == expected

    def test_camera_transforms_rays_and_projection(self):
        cam = Camera(position=(0, 0, 4.0), target=(0, 0, 0), fov=50.0)
        cam.set_position((0, 4.0, 0))  # Triggers parallel-up fallback in _update_basis
        assert np.isclose(np.linalg.norm(cam.right), 1.0)

        cam.set_target((0, 0, 0))
        cam.orbit(0.5, 0.2, radius=3.5)
        assert np.isclose(np.linalg.norm(cam.position), 3.5)

        origin, direction = cam.get_ray(0.0, 0.0)
        assert origin.shape == (3,)
        assert np.isclose(np.linalg.norm(direction), 1.0)

        origins, dirs = cam.get_rays_batch(8, 4)
        assert origins.shape == (4, 8, 3)
        assert dirs.shape == (4, 8, 3)

        xp, yp = project_point((1.0, 2.0, 0.0))
        assert isinstance(xp, float) and isinstance(yp, float)
