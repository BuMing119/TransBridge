# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections import OrderedDict

from transbridge.infra.markdown_renderer import MarkdownRenderTheme

from ..theme_service import ThemeSnapshot
from .colors import required_color


class RichTextThemeAdapter:
    """Compile immutable Markdown render themes once per theme fingerprint."""

    def __init__(self, *, max_fingerprints: int = 8) -> None:
        if max_fingerprints < 1:
            raise ValueError("max_fingerprints must be positive")
        self._max_fingerprints = max_fingerprints
        self._cache: OrderedDict[str, MarkdownRenderTheme] = OrderedDict()
        self._compile_count = 0

    @property
    def compile_count(self) -> int:
        return self._compile_count

    def theme(self, snapshot: ThemeSnapshot) -> MarkdownRenderTheme:
        cached = self._cache.get(snapshot.fingerprint)
        if cached is not None:
            self._cache.move_to_end(snapshot.fingerprint)
            return cached
        compiled = self._compile(snapshot)
        self._cache[snapshot.fingerprint] = compiled
        self._cache.move_to_end(snapshot.fingerprint)
        while len(self._cache) > self._max_fingerprints:
            self._cache.popitem(last=False)
        self._compile_count += 1
        return compiled

    def stylesheet(self, snapshot: ThemeSnapshot) -> str:
        return self.theme(snapshot).stylesheet

    @staticmethod
    def _compile(snapshot: ThemeSnapshot) -> MarkdownRenderTheme:
        semantic = snapshot.tokens.semantic
        foreground = _css_color(semantic.text_primary)
        surface = _css_color(semantic.surface)
        surface_alt = _css_color(semantic.surface_alt)
        border = _css_color(semantic.border)
        link = _css_color(semantic.link)
        stylesheet = (
            f"color: {foreground}; background-color: {surface}; "
            f"selection-color: {_css_color(semantic.selection_text)}; "
            f"selection-background-color: {_css_color(semantic.selection_background)};"
        )
        return MarkdownRenderTheme(
            fingerprint=snapshot.fingerprint,
            stylesheet=stylesheet,
            inline_code_style=(
                f"background-color:{surface_alt}; color:{foreground}; padding:1px 4px; "
                "border-radius:3px; font-family:Consolas,monospace; font-size:12px;"
            ),
            code_block_stylesheet=(
                "QTextEdit {"
                f"background-color: {surface_alt}; color: {foreground}; border: 1px solid {border};"
                "border-radius: 6px; padding: 8px;"
                "}"
            ),
            horizontal_rule_stylesheet=f"QFrame {{ border-color: {border}; margin: 8px 0; }}",
            link_color=link,
        )


def _css_color(value: object) -> str:
    color = required_color(value)
    if color.alpha == 255:
        return f"#{color.red:02X}{color.green:02X}{color.blue:02X}"
    alpha = color.alpha / 255
    return f"rgba({color.red}, {color.green}, {color.blue}, {alpha:.3f})"
