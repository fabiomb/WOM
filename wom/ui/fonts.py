"""Cargador cacheado de tipografías temáticas Dark Fantasy (Google Fonts OFL).

Usa Cinzel (display medieval/metal con serifas afiladas) para títulos,
encabezados y números destacados, y Alegreya Sans (humanista ultra legible)
para el HUD, tooltips y listas. Si falta algún TTF o el archivo no es una
fuente válida, degrada limpiamente a una fuente de sistema acorde (serif para
display, sans para UI) y recarga automáticamente la cache si `pygame.font` se
reinicializó entre tests.
"""

from __future__ import annotations

from pathlib import Path

import pygame

from wom.paths import resource_root

FONTS_DIR = resource_root() / "data" / "fonts"

_FONT_FILES = {
    ("display", False): "Cinzel-Regular.ttf",
    ("display", True): "Cinzel-Bold.ttf",
    ("ui", False): "AlegreyaSans-Regular.ttf",
    ("ui", True): "AlegreyaSans-Bold.ttf",
}

_TTF_MAGICS = (b"\x00\x01\x00\x00", b"OTTO", b"true", b"ttcf")

_cache: dict[tuple[str, int, bool], pygame.font.Font] = {}
_broken_paths: set[Path] = set()


def _is_valid_font_file(path: Path) -> bool:
    """Verifica que `path` exista y tenga cabecera TrueType/OpenType real."""
    if path in _broken_paths or not path.exists():
        return False
    try:
        header = path.read_bytes()[:4]
    except OSError:
        _broken_paths.add(path)
        return False
    if header not in _TTF_MAGICS:
        _broken_paths.add(path)
        return False
    return True


def _load(family: str, size: int, bold: bool) -> pygame.font.Font:
    size = max(8, int(size))
    key = (family, size, bold)
    cached = _cache.get(key)
    if cached is not None:
        try:
            cached.get_height()
            return cached
        except pygame.error:
            # pygame.font se reinicializó (p. ej. entre módulos de tests).
            _cache.clear()

    filename = _FONT_FILES.get((family, bold))
    if filename is not None:
        path = FONTS_DIR / filename
        if _is_valid_font_file(path):
            try:
                font = pygame.font.Font(str(path), size)
                font.render("A", True, (255, 255, 255))
                _cache[key] = font
                return font
            except pygame.error:
                _broken_paths.add(path)

    if family == "display":
        font = pygame.font.SysFont(
            "georgia,palatinolinotype,timesnewroman,dejavuserif,serif",
            size,
            bold=bold,
        )
    else:
        font = pygame.font.SysFont(None, size, bold=bold)
    _cache[key] = font
    return font


def display(size: int, *, bold: bool = True) -> pygame.font.Font:
    """Tipografía display (Cinzel) para títulos, turnos y encabezados."""
    return _load("display", size, bold)


def ui(size: int, *, bold: bool = False) -> pygame.font.Font:
    """Tipografía de interfaz (Alegreya Sans) para textos y números del HUD."""
    return _load("ui", size, bold)


def clear_cache() -> None:
    """Limpia la cache de fuentes (útil si pygame se reinicializa en tests)."""
    _cache.clear()
    _broken_paths.clear()
