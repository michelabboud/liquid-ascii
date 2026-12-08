"""Demo and static frame rendering modes."""

from ..model import DEFAULT_MORPH_SEQUENCE, MorphingHead
from ..model.visemes import VisemeController, simple_text_to_visemes
from ..terminal import Display, EffectsCompositor
from .common import calculate_optimal_resolution, create_head_renderer


def run_demo_mode(
    character: str = "default",
    color_scheme: str = "default",
    rainbow_mode: str | None = None,
    fps: float = 20.0,
    expression: str | None = None,
    interactive: bool = False,
    quality: str = "medium",
    compositor: EffectsCompositor | None = None,
    duration: float | None = None,
    wireframe: bool = False,
    edge_char: str = "#",
    edge_threshold: float = 0.5,
    edge_thickness: int = 1,
    lighting: str = "default",
    ramp: str = "standard",
    cel_shading: bool = False,
    cel_bands: int = 3,
    use_opencl: bool = False,
    opencl_device_index: int | None = None,
    animate_mode: str = "idle",
    use_emojis: bool = False,
):
    """
    Run the live animated demo mode.

    Supported `animate_mode` values:
        - "idle": 3D sway, eye glances, blinking, breathing, and character motion
        - "expressions": smoothly cycles through facial expressions
        - "talk": live viseme lip-sync talking showcase (no audio required)
        - "morph": real-time liquid SDF morphing between character presets
    """
    from ..terminal import (
        PRESET_SCHEMES,
        InputCommand,
        InteractiveController,
        InteractiveInputHandler,
    )

    display = Display(target_fps=fps)
    terminal_width, terminal_height = display.get_size()

    width, height = calculate_optimal_resolution(
        terminal_width, terminal_height, max_width=96, max_height=48
    )

    head, raymarcher = create_head_renderer(
        width,
        height,
        character,
        quality,
        ramp=ramp,
        lighting=lighting,
        cel_shading=cel_shading,
        cel_bands=cel_bands,
        use_opencl=use_opencl,
        opencl_device_index=opencl_device_index,
    )

    morph_head: MorphingHead | None = None
    if animate_mode == "morph":
        seq = [character] + [c for c in DEFAULT_MORPH_SEQUENCE if c != character]
        morph_head = MorphingHead(characters=seq, hold_duration=2.0, morph_duration=1.4)
        active_head = morph_head
    else:
        active_head = head

    if expression:
        active_head.set_expression(expression)

    if rainbow_mode:
        display.set_rainbow(mode=rainbow_mode)
    else:
        display.set_color_scheme(color_scheme)

    expr_cycle = [
        "happy",
        "surprised",
        "angry",
        "wink",
        "thinking",
        "sad",
        "excited",
        "confused",
        "skeptical",
        "neutral",
    ]
    expr_idx = 0
    expr_timer = 0.0
    expr_interval = 2.4
    if animate_mode == "expressions":
        active_head.set_expression(expr_cycle[0], duration=0.5)

    talk_viseme: VisemeController | None = None
    talk_cycle_len = 6.0
    if animate_mode == "talk":
        sample_phrase = (
            "Hello! Watch my liquid three-D ASCII face come alive with smooth "
            "visemes, blinking eyes, and expressive motion!"
        )
        talk_viseme = VisemeController()
        talk_viseme.load_cues(simple_text_to_visemes(sample_phrase, duration=talk_cycle_len))

    input_handler = None
    controller = None
    color_schemes = list(PRESET_SCHEMES.keys())
    rainbow_modes = ["horizontal", "vertical", "radial", "diagonal", "wave", "time"]
    current_scheme_idx = color_schemes.index(color_scheme) if color_scheme in color_schemes else 0
    current_rainbow_idx = rainbow_modes.index(rainbow_mode) if rainbow_mode in rainbow_modes else 0
    current_fps = fps
    elapsed_time = 0.0

    if interactive:
        input_handler = InteractiveInputHandler(display.term)
        controller = InteractiveController(input_handler)

    def _render_current() -> tuple[str, object]:
        use_feature_colors = (
            not wireframe and rainbow_mode is None and not use_opencl and compositor is None
        )
        scheme_obj = PRESET_SCHEMES.get(
            color_schemes[current_scheme_idx], PRESET_SCHEMES["default"]
        )
        frame = raymarcher.render_head(
            active_head,
            color_scheme=scheme_obj if use_feature_colors else None,
            use_emojis=use_emojis,
            use_edges=False,
            wireframe=wireframe,
            edge_char=edge_char,
            edge_threshold=edge_threshold,
            edge_thickness=edge_thickness,
        )
        intensities = (
            None if (wireframe or use_feature_colors) else raymarcher.get_last_intensities()
        )
        return frame, intensities

    def _status_text() -> str:
        if morph_head is not None:
            return morph_head.status_label
        if animate_mode == "expressions":
            return f"{character} | expr: {expr_cycle[expr_idx]}"
        if animate_mode == "talk":
            return f"{character} | talking animation"
        expr_cur = (
            head.get_current_expression() if hasattr(head, "get_current_expression") else None
        )
        if expr_cur and expr_cur != "neutral":
            return f"{character} | expr: {expr_cur}"
        return f"{character} | {animate_mode}"

    def update(dt: float):
        nonlocal current_scheme_idx, current_rainbow_idx, current_fps, rainbow_mode
        nonlocal elapsed_time, expr_idx, expr_timer

        elapsed_time += dt
        if duration is not None and elapsed_time >= duration:
            return None

        if interactive and controller and input_handler:
            event = input_handler.poll_input(timeout=0.0)
            if event:
                if event.command == InputCommand.QUIT:
                    return None
                elif event.command == InputCommand.PAUSE:
                    controller.paused = not controller.paused
                elif event.command == InputCommand.HELP:
                    input_handler.toggle_help()
                elif event.command == InputCommand.TILT_UP:
                    controller.head_tilt_x = max(
                        -controller.max_tilt, controller.head_tilt_x - controller.tilt_speed
                    )
                elif event.command == InputCommand.TILT_DOWN:
                    controller.head_tilt_x = min(
                        controller.max_tilt, controller.head_tilt_x + controller.tilt_speed
                    )
                elif event.command == InputCommand.TURN_LEFT:
                    controller.head_tilt_y = max(
                        -controller.max_tilt, controller.head_tilt_y - controller.tilt_speed
                    )
                elif event.command == InputCommand.TURN_RIGHT:
                    controller.head_tilt_y = min(
                        controller.max_tilt, controller.head_tilt_y + controller.tilt_speed
                    )
                elif event.command == InputCommand.LEAN_LEFT:
                    controller.head_tilt_z = max(
                        -controller.max_tilt, controller.head_tilt_z - controller.tilt_speed
                    )
                elif event.command == InputCommand.LEAN_RIGHT:
                    controller.head_tilt_z = min(
                        controller.max_tilt, controller.head_tilt_z + controller.tilt_speed
                    )
                elif event.command == InputCommand.CYCLE_COLOR_SCHEME:
                    current_scheme_idx = (current_scheme_idx + 1) % len(color_schemes)
                    display.set_color_scheme(color_schemes[current_scheme_idx])
                    rainbow_mode = None
                elif event.command == InputCommand.CYCLE_RAINBOW:
                    current_rainbow_idx = (current_rainbow_idx + 1) % len(rainbow_modes)
                    rainbow_mode = rainbow_modes[current_rainbow_idx]
                    display.set_rainbow(mode=rainbow_mode)
                elif event.command == InputCommand.FPS_INCREASE:
                    current_fps = min(60.0, current_fps + 2.0)
                    display.target_fps = current_fps
                    display._frame_time = 1.0 / current_fps
                elif event.command == InputCommand.FPS_DECREASE:
                    current_fps = max(5.0, current_fps - 2.0)
                    display.target_fps = current_fps
                    display._frame_time = 1.0 / current_fps
                else:
                    expr_name = input_handler.get_expression_name(event.command)
                    if expr_name:
                        active_head.set_expression(expr_name)

            tilt_x, tilt_y, tilt_z = controller.get_head_tilt()
            if tilt_x != 0.0 or tilt_y != 0.0 or tilt_z != 0.0:
                active_head.set_head_tilt(tilt_x, tilt_y, tilt_z)

            if controller.is_paused():
                frame, intensities = _render_current()
                if compositor:
                    frame = compositor.render(frame)
                if input_handler.is_help_visible():
                    return input_handler.get_help_text()
                return frame + "\n[PAUSED] Press SPACE to resume, H for help", intensities, "PAUSED"

        if animate_mode == "expressions":
            expr_timer += dt
            if expr_timer >= expr_interval:
                expr_timer = 0.0
                expr_idx = (expr_idx + 1) % len(expr_cycle)
                active_head.set_expression(expr_cycle[expr_idx], duration=0.55)

        if animate_mode == "talk" and talk_viseme is not None:
            shape = talk_viseme.update(elapsed_time % talk_cycle_len, dt)
            active_head.set_mouth(shape.mouth_openness, shape.mouth_width, shape.lip_pucker)

        active_head.update(dt)
        frame, intensities = _render_current()

        if compositor:
            compositor.update(dt)
            frame = compositor.render(frame)

        if interactive and input_handler and input_handler.is_help_visible():
            return input_handler.get_help_text()

        return frame, intensities, _status_text()

    expr_info = f" with expression '{expression}'" if expression else ""
    interactive_info = " (interactive mode)" if interactive else ""
    print(
        f"Starting {animate_mode} animation with character '{character}'{expr_info}{interactive_info}..."
    )
    if interactive:
        print("Press 'H' for help, ESC or 'Q' to quit")
    else:
        print("Press 'q' to quit")

    display.run_loop(update, show_fps=True, handle_keys=not interactive)


def run_static_mode(
    character: str = "default",
    expression: str | None = None,
    quality: str = "high",
    color_scheme_name: str = "default",
    ramp: str = "standard",
    use_emojis: bool = False,
    use_edges: bool = True,
    edge_boost: float = 0.6,
    lighting: str = "default",
    cel_shading: bool = False,
    cel_bands: int = 3,
    wireframe: bool = False,
    edge_char: str = "#",
    edge_threshold: float = 0.5,
    edge_thickness: int = 1,
    use_opencl: bool = False,
    opencl_device_index: int | None = None,
):
    """Render a single static frame with feature-based coloring."""
    from blessed import Terminal

    from ..terminal.colors import PRESET_SCHEMES

    term = Terminal()
    terminal_width = term.width or 80
    terminal_height = term.height or 40
    width, height = calculate_optimal_resolution(terminal_width, terminal_height)

    head, raymarcher = create_head_renderer(
        width,
        height,
        character,
        quality,
        ramp=ramp,
        lighting=lighting,
        cel_shading=cel_shading,
        cel_bands=cel_bands,
        use_opencl=use_opencl,
        opencl_device_index=opencl_device_index,
    )
    color_scheme = PRESET_SCHEMES.get(color_scheme_name, PRESET_SCHEMES["default"])

    if expression:
        head.set_expression(expression, duration=0.0)
        head.update(0.01)

    frame = raymarcher.render_head(
        head,
        color_scheme=None if wireframe else color_scheme,
        use_emojis=use_emojis,
        use_edges=use_edges,
        edge_boost=edge_boost,
        wireframe=wireframe,
        edge_char=edge_char,
        edge_threshold=edge_threshold,
        edge_thickness=edge_thickness,
    )
    print(frame)
