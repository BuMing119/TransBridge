# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read translation and review prompt resources with their built-in fallback policy."""

from pathlib import Path
import tomllib
import warnings

from transbridge.config.language_profiles import get_prompts_dir, load_language_profile


def load_prompt_toml(path: Path) -> dict:
    try:
        with path.open("rb") as stream:
            return tomllib.load(stream)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        warnings.warn(f"加载 {path.name} 失败，使用内置默认提示词：{exc}")
        return {}


def load_review_prompts(stage: str, *, game_profile: str, target_lang: str) -> tuple[dict, dict[str, str]]:
    root = get_prompts_dir()
    game = load_prompt_toml(root / "games" / f"{game_profile}.toml").get("game", {})
    language = load_language_profile(target_lang, prompts_dir=root)
    templates = load_prompt_toml(root / stage / "default.toml")
    return templates, {
        "game_name": game.get("name", "The Elder Scrolls V: Skyrim Special Edition (SSE)"),
        "source_lang": language.source_language,
        "target_lang": language.target_language,
    }
