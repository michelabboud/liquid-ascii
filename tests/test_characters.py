"""Parity tests ensuring Python and WebGL character presets stay synchronized."""

import re
from pathlib import Path
from typing import Any

import pytest

from liquid_ascii.model.head import CharacterHead

REPO_ROOT = Path(__file__).resolve().parent.parent
WEBGL_CHARACTERS_JS = REPO_ROOT / "webgl" / "js" / "characters.js"


def _parse_js_value(raw: str) -> Any:
    raw = raw.strip().rstrip(",")
    if raw.startswith("'") and raw.endswith("'"):
        return raw[1:-1]
    if raw.startswith('"') and raw.endswith('"'):
        return raw[1:-1]
    if raw.startswith("[") and raw.endswith("]"):
        return tuple(float(x.strip()) for x in raw[1:-1].split(",") if x.strip())
    if raw.startswith("STYLE_IDS."):
        return raw
    return float(raw)


def _parse_webgl_presets(js_text: str) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Parse DEFAULT_GEOMETRY and CHARACTER_PRESETS from webgl/js/characters.js."""
    default_match = re.search(
        r"const\s+DEFAULT_GEOMETRY\s*=\s*\{(?P<body>.*?)\};",
        js_text,
        re.DOTALL,
    )
    assert default_match is not None, "DEFAULT_GEOMETRY not found in webgl/js/characters.js"

    defaults: dict[str, Any] = {}
    for line in default_match.group("body").splitlines():
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        m = re.match(r"([a-zA-Z0-9_]+)\s*:\s*(.+?)(?:,)?$", line)
        if m:
            defaults[m.group(1)] = _parse_js_value(m.group(2))

    presets_match = re.search(
        r"export\s+const\s+CHARACTER_PRESETS\s*=\s*\{(?P<body>.*?)\n\};",
        js_text,
        re.DOTALL,
    )
    assert presets_match is not None, "CHARACTER_PRESETS not found in webgl/js/characters.js"

    presets: dict[str, dict[str, Any]] = {}
    body = presets_match.group("body")
    for match in re.finditer(
        r"^\s+([a-zA-Z0-9_]+)\s*:\s*\{(.*?)\n?\s*\},", body, re.MULTILINE | re.DOTALL
    ):
        name = match.group(1)
        block = match.group(2)
        entry = dict(defaults) if "...DEFAULT_GEOMETRY" in block else {}
        for line in block.splitlines():
            line = line.strip()
            if not line or line.startswith("//") or line.startswith("..."):
                continue
            m = re.match(r"([a-zA-Z0-9_]+)\s*:\s*(.+?)(?:,)?$", line)
            if m:
                entry[m.group(1)] = _parse_js_value(m.group(2))
        presets[name] = entry

    return defaults, presets


def test_python_and_webgl_character_preset_names_match():
    """All 16 character names in CharacterHead.VOICE_MAP must match webgl/js/characters.js."""
    js_text = WEBGL_CHARACTERS_JS.read_text(encoding="utf-8")
    _, webgl_presets = _parse_webgl_presets(js_text)

    python_names = set(CharacterHead.VOICE_MAP.keys())
    webgl_names = set(webgl_presets.keys())

    assert len(python_names) == 16
    assert python_names == webgl_names


@pytest.mark.parametrize("character_name", sorted(CharacterHead.VOICE_MAP.keys()))
def test_character_geometry_matches_webgl(character_name: str):
    """Key geometry parameters for every character must stay in sync across Python and WebGL."""
    js_text = WEBGL_CHARACTERS_JS.read_text(encoding="utf-8")
    _, webgl_presets = _parse_webgl_presets(js_text)

    py_geom = CharacterHead(character_name=character_name).geometry
    js_geom = webgl_presets[character_name]

    assert py_geom.style == js_geom["style"]
    assert py_geom.head_radii == pytest.approx(js_geom["head_radii"], abs=1e-6)
    assert py_geom.eye_socket_radius == pytest.approx(js_geom["eye_socket_radius"], abs=1e-6)
    assert py_geom.eyeball_radius == pytest.approx(js_geom["eyeball_radius"], abs=1e-6)
    assert py_geom.eye_separation == pytest.approx(js_geom["eye_separation"], abs=1e-6)
    assert py_geom.eye_height == pytest.approx(js_geom["eye_height"], abs=1e-6)
    assert py_geom.eye_depth == pytest.approx(js_geom["eye_depth"], abs=1e-6)
    assert py_geom.pupil_radius == pytest.approx(js_geom["pupil_radius"], abs=1e-6)
    assert py_geom.mouth_y == pytest.approx(js_geom["mouth_y"], abs=1e-6)
    assert py_geom.mouth_width_base == pytest.approx(js_geom["mouth_width"], abs=1e-6)
    assert py_geom.nose_length == pytest.approx(js_geom["nose_length"], abs=1e-6)
    assert py_geom.eye_socket_smooth == pytest.approx(js_geom["eye_socket_smooth"], abs=1e-6)
    assert py_geom.eyeball_smooth == pytest.approx(js_geom["eyeball_smooth"], abs=1e-6)
    assert py_geom.mouth_smooth == pytest.approx(js_geom["mouth_smooth"], abs=1e-6)
    assert py_geom.nose_smooth == pytest.approx(js_geom["nose_smooth"], abs=1e-6)
