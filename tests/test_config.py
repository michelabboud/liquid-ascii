"""Tests for configuration schema, YAML/JSON loader, and preset manager."""

from pathlib import Path

import pytest

import liquid_ascii.config.presets as presets_mod
from liquid_ascii.config import (
    AppConfig,
    CharacterConfig,
    ChatConfig,
    ConfigLoader,
    EffectsConfig,
    PresetManager,
    RenderConfig,
    find_config_file,
    list_presets,
    load_config,
    load_preset,
    save_preset,
)
from liquid_ascii.config.presets import delete_preset, preset_exists


class TestConfigSchema:
    def test_from_dict_ignores_unknown_keys(self):
        cfg = AppConfig.from_dict(
            {
                "render": {"quality": "low", "fps": 25.0, "unknown_field": 123},
                "character": {"character": "robot", "extra": "ignored"},
                "effects": {"particles": True, "max_particles": 15, "bogus": True},
                "chat": {"llm_backend": "openai", "enable_voice": True, "nope": 0},
            }
        )
        assert cfg.render.quality == "low"
        assert cfg.render.fps == 25.0
        assert cfg.character.character == "robot"
        assert cfg.effects.particles is True
        assert cfg.effects.max_particles == 15
        assert cfg.chat.llm_backend == "openai"
        assert cfg.chat.enable_voice is True

    def test_roundtrip_and_merge_preserves_non_none_values(self):
        base = AppConfig(
            render=RenderConfig(quality="high", fps=30.0, rainbow_mode="wave"),
            character=CharacterConfig(
                character="cat", expression="happy", voice="en-US-SaraNeural"
            ),
            effects=EffectsConfig(glitch=True, glitch_intensity=0.2),
            chat=ChatConfig(llm_backend="ollama", llm_model="llama3.2"),
        )
        override = AppConfig(
            render=RenderConfig(quality="low", fps=15.0, rainbow_mode=None),
            character=CharacterConfig(character="robot", expression=None, voice=None),
        )
        merged = base.merge(override)
        assert merged.render.quality == "low"
        assert merged.render.rainbow_mode == "wave"  # None in override does not wipe base
        assert merged.character.character == "robot"
        assert merged.character.expression == "happy"
        assert merged.character.voice == "en-US-SaraNeural"
        assert AppConfig.from_dict(merged.to_dict()) == merged


class TestConfigLoader:
    def test_save_and_load_json(self, tmp_path: Path):
        cfg = AppConfig(
            render=RenderConfig(quality="ultra", fps=24.0),
            character=CharacterConfig(character="alien"),
        )
        path = tmp_path / "config.json"
        ConfigLoader.save(cfg, path)
        loaded = ConfigLoader.load(path)
        assert loaded == cfg

    def test_save_and_load_yaml(self, tmp_path: Path):
        cfg = AppConfig(
            render=RenderConfig(quality="medium", color_scheme="neon"),
            effects=EffectsConfig(matrix_rain=True, matrix_density=0.5),
        )
        path = tmp_path / "config.yaml"
        ConfigLoader.save(cfg, path)
        loaded = ConfigLoader.load(path)
        assert loaded == cfg

    def test_load_missing_file_raises(self, tmp_path: Path):
        with pytest.raises(FileNotFoundError):
            ConfigLoader.load(tmp_path / "does_not_exist.json")

    def test_unsupported_format_raises(self, tmp_path: Path):
        bad = tmp_path / "config.toml"
        bad.write_text("a = 1", encoding="utf-8")
        with pytest.raises(ValueError, match="Unsupported config format"):
            ConfigLoader.load(bad)
        with pytest.raises(ValueError, match="Unsupported config format"):
            ConfigLoader.save(AppConfig(), bad)

    def test_non_dict_content_raises(self, tmp_path: Path):
        bad_json = tmp_path / "list.json"
        bad_json.write_text("[1, 2, 3]", encoding="utf-8")
        with pytest.raises(ValueError, match="JSON object"):
            ConfigLoader.load(bad_json)

        bad_yaml = tmp_path / "list.yaml"
        bad_yaml.write_text("- item1\n- item2\n", encoding="utf-8")
        with pytest.raises(ValueError, match="YAML object"):
            ConfigLoader.load(bad_yaml)

    def test_find_config_file_explicit_and_cwd(self, tmp_path: Path, monkeypatch):
        explicit = tmp_path / "custom.json"
        explicit.write_text("{}", encoding="utf-8")
        assert find_config_file(str(explicit)) == explicit
        assert find_config_file(str(tmp_path / "missing.json")) is None

        cwd_cfg = tmp_path / ".liquid-ascii.yaml"
        cwd_cfg.write_text("render:\n  quality: low\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        assert find_config_file() == cwd_cfg

        loaded = load_config()
        assert loaded is not None
        assert loaded.render.quality == "low"

    def test_load_config_returns_none_when_absent(self, tmp_path: Path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        assert find_config_file() is None
        assert load_config() is None


class TestPresetManager:
    def test_crud_lifecycle_and_corrupted_file_skip(self, tmp_path: Path):
        mgr = PresetManager(presets_dir=tmp_path)
        cfg = AppConfig(character=CharacterConfig(character="skull"))

        assert not mgr.exists("spooky_1")
        mgr.save("spooky_1", cfg, description="Spooky skull preset")
        assert mgr.exists("spooky_1")

        loaded = mgr.load("spooky_1")
        assert loaded.character.character == "skull"

        # Add a corrupted preset file; list() should skip it cleanly
        (tmp_path / "corrupt.json").write_text("{not-json", encoding="utf-8")
        listed = mgr.list()
        assert listed == [{"name": "spooky_1", "description": "Spooky skull preset"}]

        mgr.delete("spooky_1")
        assert not mgr.exists("spooky_1")

    def test_missing_preset_errors(self, tmp_path: Path):
        mgr = PresetManager(presets_dir=tmp_path)
        with pytest.raises(FileNotFoundError):
            mgr.load("missing")
        with pytest.raises(FileNotFoundError):
            mgr.delete("missing")

    def test_module_level_preset_helpers(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(presets_mod, "_default_manager", PresetManager(presets_dir=tmp_path))
        cfg = AppConfig(render=RenderConfig(color_scheme="ocean"))
        save_preset("ocean-vibe", cfg, "Ocean theme")
        assert preset_exists("ocean-vibe")
        assert load_preset("ocean-vibe").render.color_scheme == "ocean"
        assert any(p["name"] == "ocean-vibe" for p in list_presets())
        delete_preset("ocean-vibe")
        assert not preset_exists("ocean-vibe")
