"""Shared rendering, resolution, and effects helpers for CLI execution modes."""

from typing import Any

from ..model import CharacterHead
from ..renderer import ASCIIShader, Camera, QualityLevel, Raymarcher
from ..terminal import EffectsCompositor

# Effect Presets
EFFECT_PRESETS: dict[str, dict[str, Any]] = {
    "cyberpunk": {
        "description": "Cyberpunk aesthetic with glitch and scanlines",
        "effects": {
            "glitch": True,
            "glitch_intensity": 0.15,
            "scanlines": True,
            "scanline_intensity": 0.6,
            "particles": True,
            "max_particles": 30,
        },
    },
    "matrix": {
        "description": "Matrix-style falling digital rain",
        "effects": {
            "matrix_rain": True,
            "matrix_density": 0.4,
            "scanlines": True,
            "scanline_intensity": 0.3,
            "glitch": True,
            "glitch_intensity": 0.05,
        },
    },
    "retro": {
        "description": "Retro CRT monitor simulation",
        "effects": {
            "scanlines": True,
            "scanline_intensity": 0.7,
            "depth_of_field": True,
            "dof_focus": 3.5,
            "dof_strength": 0.3,
        },
    },
    "glitchy": {
        "description": "Heavy glitch and distortion effects",
        "effects": {
            "glitch": True,
            "glitch_intensity": 0.25,
            "trails": True,
            "trail_length": 8,
            "particles": True,
            "max_particles": 40,
        },
    },
    "minimal": {
        "description": "Minimal effects - just particles",
        "effects": {
            "particles": True,
            "max_particles": 20,
        },
    },
    "showcase": {
        "description": "All effects enabled for demonstration",
        "effects": {
            "particles": True,
            "max_particles": 50,
            "trails": True,
            "trail_length": 5,
            "glitch": True,
            "glitch_intensity": 0.08,
            "scanlines": True,
            "scanline_intensity": 0.4,
            "matrix_rain": True,
            "matrix_density": 0.2,
            "depth_of_field": True,
            "dof_focus": 3.5,
            "dof_strength": 0.4,
        },
    },
}


def calculate_optimal_resolution(
    terminal_width: int,
    terminal_height: int,
    margin: int = 2,
    target_ratio: float = 2.0,
    max_width: int = 200,
    max_height: int = 100,
    min_width: int = 40,
    min_height: int = 20,
) -> tuple[int, int]:
    """
    Calculate optimal render resolution based on terminal size.

    ASCII characters are typically taller than they are wide (roughly 2:1 ratio),
    so we aim for width:height ratio of ~2:1 for proper proportions.

    Args:
        terminal_width: Terminal width in columns
        terminal_height: Terminal height in lines
        margin: Margin to leave on edges (characters)
        target_ratio: Target width:height ratio (default 2.0 for ASCII)
        max_width: Maximum render width
        max_height: Maximum render height
        min_width: Minimum render width
        min_height: Minimum render height

    Returns:
        (width, height) tuple for rendering
    """
    usable_width = max(terminal_width - margin * 2, min_width)
    usable_height = max(terminal_height - margin * 2, min_height)

    width_from_height = int(usable_height * target_ratio)
    height_from_width = int(usable_width / target_ratio)

    if width_from_height <= usable_width:
        width = width_from_height
        height = usable_height
    else:
        width = usable_width
        height = height_from_width

    width = max(min_width, min(width, max_width))
    height = max(min_height, min(height, max_height))

    return width, height


def create_head_renderer(
    width: int = 80,
    height: int = 40,
    character: str = "default",
    quality: str = "high",
    ramp: str = "standard",
    lighting: str = "default",
    cel_shading: bool = False,
    cel_bands: int = 3,
    use_opencl: bool = False,
    opencl_device_index: int | None = None,
) -> tuple:
    """
    Create a head model with renderer.

    Args:
        width: Render width in characters
        height: Render height in characters
        character: Character preset name
        quality: Quality level (low/medium/high/ultra/auto)
        ramp: ASCII ramp style (standard, unicode, stars, faces, etc.)
        lighting: Lighting preset (default, dramatic, soft, metallic, etc.)
        cel_shading: Enable cel-shading/toon style
        cel_bands: Number of lighting bands for cel-shading (2-8)
        use_opencl: Use OpenCL GPU acceleration
        opencl_device_index: OpenCL device index (None for auto-select)

    Returns:
        (head, raymarcher) tuple or (head, opencl_renderer) tuple
    """
    head = CharacterHead(character_name=character)
    camera = Camera(position=(0, 0, 3.8), target=(0, 0, 0), fov=48.0)
    shader = ASCIIShader(
        ramp=ramp,
        lighting_preset=lighting,
        cel_shading=cel_shading,
        cel_bands=cel_bands,
    )

    if use_opencl:
        from ..renderer.opencl.cl_renderer import OpenCLRenderer, get_best_opencl_device

        if opencl_device_index is None:
            device = get_best_opencl_device()
            if device is None:
                print("WARNING: No OpenCL devices found, falling back to CPU rendering")
                use_opencl = False
            else:
                platform_idx, device_idx = device
        else:
            if ":" in str(opencl_device_index):
                platform_idx, device_idx = map(int, str(opencl_device_index).split(":"))
            else:
                platform_idx = 0
                device_idx = opencl_device_index

        if use_opencl:
            try:
                renderer = OpenCLRenderer(
                    width=width,
                    height=height,
                    camera=camera,
                    shader=shader,
                    platform_index=platform_idx,
                    device_index=device_idx,
                )
                return head, renderer
            except Exception as e:
                print(f"WARNING: OpenCL initialization failed: {e}")
                print("Falling back to CPU rendering")
                use_opencl = False

    quality_level = QualityLevel(quality)

    raymarcher = Raymarcher(
        width=width,
        height=height,
        camera=camera,
        shader=shader,
        quality=quality_level,
    )
    return head, raymarcher


def setup_effects_from_args(args: Any, width: int, height: int) -> EffectsCompositor | None:
    """
    Create and configure EffectsCompositor from CLI arguments.

    Args:
        args: Parsed command-line arguments
        width: Display width in characters
        height: Display height in characters

    Returns:
        Configured EffectsCompositor or None if no effects enabled
    """
    effect_config: dict[str, Any] = {}
    if args.effect_preset:
        if args.effect_preset in EFFECT_PRESETS:
            effect_config = EFFECT_PRESETS[args.effect_preset]["effects"].copy()

    if args.particles:
        effect_config["particles"] = True
        effect_config["max_particles"] = args.max_particles

    if args.trails:
        effect_config["trails"] = True
        effect_config["trail_length"] = args.trail_length

    if args.glitch:
        effect_config["glitch"] = True
        effect_config["glitch_intensity"] = args.glitch_intensity

    if args.scanlines:
        effect_config["scanlines"] = True
        effect_config["scanline_intensity"] = args.scanline_intensity

    if args.matrix_rain:
        effect_config["matrix_rain"] = True
        effect_config["matrix_density"] = args.matrix_density

    if args.depth_of_field:
        effect_config["depth_of_field"] = True
        effect_config["dof_focus"] = args.dof_focus
        effect_config["dof_strength"] = args.dof_strength

    if not effect_config:
        return None

    compositor = EffectsCompositor(width, height)

    if effect_config.get("particles"):
        compositor.enable_particles(max_particles=effect_config.get("max_particles", 50))

    if effect_config.get("trails"):
        compositor.enable_trails(length=effect_config.get("trail_length", 5))

    if effect_config.get("glitch"):
        compositor.enable_glitch(intensity=effect_config.get("glitch_intensity", 0.1))

    if effect_config.get("scanlines"):
        compositor.enable_scanlines(intensity=effect_config.get("scanline_intensity", 0.5))

    if effect_config.get("matrix_rain"):
        compositor.enable_matrix_rain(density=effect_config.get("matrix_density", 0.3))

    if effect_config.get("depth_of_field"):
        compositor.enable_depth_of_field(
            focus=effect_config.get("dof_focus", 3.5),
            strength=effect_config.get("dof_strength", 0.5),
        )

    return compositor
