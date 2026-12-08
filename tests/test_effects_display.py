"""Tests for terminal visual effects and display controllers."""

from contextlib import nullcontext
from unittest.mock import MagicMock

from liquid_ascii.terminal.colors import ColorMode
from liquid_ascii.terminal.display import Display, SimpleDisplay, detect_terminal_color_support
from liquid_ascii.terminal.effects import (
    DepthOfFieldEffect,
    EffectsCompositor,
    GlitchEffect,
    MatrixRainEffect,
    MotionTrail,
    Particle,
    ParticleSystem,
    ScanlineEffect,
)


def _blank_frame(w: int = 12, h: int = 8) -> list[list[str]]:
    return [[" " for _ in range(w)] for _ in range(h)]


class TestVisualEffects:
    def test_particle_system_spawns_moves_renders_and_expires(self):
        ps = ParticleSystem(12, 8, max_particles=5)
        ps.last_spawn = 0.0
        ps.update(0.1)
        assert len(ps.particles) >= 1

        # Add a deterministic visible particle and an expiring particle
        ps.particles = [
            Particle(x=3.0, y=3.0, vx=0.0, vy=0.0, char="*", life=2.0, age=0.1),
            Particle(x=1.0, y=1.0, vx=0.0, vy=0.0, char=".", life=0.1, age=0.09),
        ]
        ps.update(0.05)
        assert len(ps.particles) == 1

        frame = _blank_frame(12, 8)
        frame[3][3] = " "
        rendered = ps.render(frame)
        assert rendered[3][3] == "*"

    def test_motion_trail_fades_previous_frames(self):
        trail = MotionTrail(trail_length=3)
        f1 = _blank_frame(6, 4)
        f1[1][1] = "@"
        trail.add_frame(f1)

        f2 = _blank_frame(6, 4)
        f2[1][2] = "@"
        trail.add_frame(f2)

        f3 = _blank_frame(6, 4)
        f3[1][3] = "@"
        out = trail.render(f3)
        assert out[1][3] == "@"
        assert out[1][1] != " "

    def test_glitch_effect_all_variants(self, monkeypatch):
        for kind in ["horizontal", "vertical", "random", "invert"]:
            monkeypatch.setattr("liquid_ascii.terminal.effects.random.random", lambda: 0.0)
            monkeypatch.setattr(
                "liquid_ascii.terminal.effects.random.choice",
                lambda seq, k=kind: k if "horizontal" in seq else seq[0],
            )
            glitch = GlitchEffect(intensity=1.0)
            frame = [["@" for _ in range(10)] for _ in range(10)]
            out = glitch.render(frame)
            assert len(out) == 10
            assert len(out[0]) == 10

    def test_scanline_matrix_and_depth_of_field(self, monkeypatch):
        monkeypatch.setattr("liquid_ascii.terminal.effects.random.random", lambda: 0.0)

        scan = ScanlineEffect(intensity=1.0, speed=1.0)
        scan.update(1.0)
        frame = [["@" for _ in range(6)] for _ in range(6)]
        out = scan.render(frame)
        assert any("%" in row for row in out)

        rain = MatrixRainEffect(width=6, height=6, density=1.0)
        rain.update(0.1)
        rain.columns[0] = 3
        rain_out = rain.render(_blank_frame(6, 6))
        assert rain_out[3][0] != " "

        dof = DepthOfFieldEffect(focus_distance=3.0, blur_strength=1.0)
        # Without depth buffer (radial blur)
        radial_frame = [["@" for _ in range(10)] for _ in range(10)]
        dof.render(radial_frame)
        assert radial_frame[0][0] == "#"

        # With explicit depth buffer
        depth_frame = [["@" for _ in range(4)] for _ in range(4)]
        depth_buf = [[5.0 for _ in range(4)] for _ in range(4)]
        dof.render(depth_frame, depth_buffer=depth_buf)
        assert depth_frame[0][0] == "#"

    def test_effects_compositor_combines_all_effects(self):
        comp = EffectsCompositor(12, 8)
        comp.enable_particles(max_particles=5)
        comp.enable_trails(length=3)
        comp.enable_glitch(intensity=0.0)
        comp.enable_scanlines(intensity=0.5)
        comp.enable_matrix_rain(density=0.5)
        comp.enable_depth_of_field(focus=3.5, strength=0.5)

        comp.update(0.1)
        raw = "\n".join(["   @@@", "  @@@@@"] + [" " * 12] * 6)
        out1 = comp.render(raw)
        out2 = comp.render(raw)
        lines = out2.split("\n")
        assert len(lines) == 8
        assert len({len(line) for line in lines}) == 1
        assert isinstance(out1, str)


class TestDisplay:
    def _make_mock_term(self):
        term = MagicMock()
        term.width = 40
        term.height = 12
        term.home = ""
        term.clear = ""
        term.clear_eol = ""
        term.hide_cursor = ""
        term.normal_cursor = ""
        term.move_xy = MagicMock(return_value="")
        term.cbreak = MagicMock(return_value=nullcontext())
        term.inkey = MagicMock(return_value="")
        return term

    def test_display_render_modes_and_fps(self, capsys):
        disp = Display(width=10, height=5, target_fps=1000.0, color_mode=ColorMode.TRUECOLOR)
        disp._term = self._make_mock_term()

        assert disp.get_size() == (10, 5)
        disp.clear()
        disp.hide_cursor()
        disp.show_cursor()
        disp.move_to(1, 2)

        # Plain ASCII colored via scheme + intensities
        disp.render_frame("@#", intensities=[[0.8, 0.2]], status_text="OK")
        out = capsys.readouterr().out
        assert "\033[38;2;" in out
        assert "OK" in out

        # Rainbow mode
        disp.set_rainbow(mode="horizontal")
        disp.render_frame("@#")
        assert "\033[38;2;" in capsys.readouterr().out

        # Color scheme resets rainbow
        disp.set_color_scheme("neon")
        assert disp.rainbow is None

        # Pre-colored ANSI frame passes through directly
        disp.render_frame("\033[31mX\033[0m")
        assert "\033[31mX\033[0m" in capsys.readouterr().out

        # Monochrome mode
        disp.disable_colors()
        disp.render_frame("@")
        assert "\033[38;2;" not in capsys.readouterr().out

        dt1 = disp.wait_for_frame()
        dt2 = disp.wait_for_frame()
        assert dt1 > 0 and dt2 >= 0
        assert disp.get_fps() > 0

    def test_display_run_loop_stops_on_none_and_quit_key(self):
        disp = Display(width=10, height=5, target_fps=1000.0, color_mode=ColorMode.NONE)
        disp._term = self._make_mock_term()

        frames = ["frame1", ("frame2", [[0.5]], "extra"), None]
        it = iter(frames)
        disp.run_loop(lambda _dt: next(it), show_fps=True, handle_keys=True)
        assert disp._frame_count == 3

        # Stop on 'q' key
        q_key = MagicMock()
        q_key.name = None
        q_key.__eq__ = lambda self, other: other == "q"
        disp._term.inkey = MagicMock(return_value=q_key)
        disp.run_loop(lambda _dt: "frame", show_fps=False, handle_keys=True)

    def test_simple_display_and_color_detection(self, capsys, monkeypatch):
        sd = SimpleDisplay(20, 10)
        sd.clear()
        sd.hide_cursor()
        sd.show_cursor()
        sd.render_frame("hi", status_text="status")
        assert sd.wait_for_frame(target_fps=1000.0) > 0
        out = capsys.readouterr().out
        assert "hi" in out and "status" in out

        monkeypatch.setenv("COLORTERM", "truecolor")
        assert detect_terminal_color_support() == ColorMode.TRUECOLOR

        monkeypatch.delenv("COLORTERM", raising=False)
        monkeypatch.setenv("TERM", "xterm-256color")
        assert detect_terminal_color_support() == ColorMode.ANSI_256

        monkeypatch.setenv("TERM", "vt100")
        assert detect_terminal_color_support() == ColorMode.ANSI_16

        monkeypatch.setenv("TERM", "dumb")
        assert detect_terminal_color_support() == ColorMode.ANSI_256
