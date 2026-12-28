"""Capa liviana de atmósfera Dark Fantasy y brillo aditivo en pygame-ce puro.

Provee efectos atmosféricos de bajo costo (60 FPS sin dependencias externas y
100 % compatibles con `SDL_VIDEODRIVER=dummy` y builds de PyInstaller):

- `AmbientEmbers`: motas/brasas cálidas en flotación ascendente suave con
  vaivén sinusoidal, sin asignaciones de superficies por frame.
- `glow_sprite` / `draw_additive_glow`: halos radiales cacheados pintados con
  `pygame.BLEND_RGB_ADD` para braseros, hogares de pueblos, choques y cargas.
- `mood_overlay`: veladura cinematográfica sutil (luz lunar fría arriba,
  profundidad cálida oscura abajo), cacheada una vez por tamaño de lienzo.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pygame

_GLOW_CACHE_MAX = 512
_GLOW_CACHE: dict[tuple[int, tuple[int, int, int], float], pygame.Surface] = {}
_MOOD_CACHE: dict[tuple[int, int], pygame.Surface] = {}

_EMBER_PALETTE: tuple[tuple[int, int, int], ...] = (
    (255, 198, 92),   # oro cálido
    (248, 152, 62),   # brasa ámbar
    (255, 224, 138),  # chispa dorada
    (232, 112, 46),   # rescoldo rojizo
)


def _clamp_byte(value: int | float) -> int:
    return max(0, min(255, int(round(value))))


def glow_sprite(
    radius: int,
    color: tuple[int, int, int],
    strength: float = 0.45,
) -> pygame.Surface:
    """Devuelve un sprite radial cacheado para brillo aditivo (`BLEND_RGB_ADD`).

    Se cachea por `(radius, color, round(strength, 2))` sobre una superficie RGB
    con fondo negro (identidad en suma aditiva).
    """
    r = max(1, int(radius))
    col = (_clamp_byte(color[0]), _clamp_byte(color[1]), _clamp_byte(color[2]))
    s = round(max(0.0, min(1.0, float(strength))), 2)
    key = (r, col, s)
    cached = _GLOW_CACHE.get(key)
    if cached is not None:
        return cached

    if len(_GLOW_CACHE) >= _GLOW_CACHE_MAX:
        _GLOW_CACHE.clear()

    diameter = r * 2
    surf = pygame.Surface((diameter, diameter))
    surf.fill((0, 0, 0))
    if s > 0.0:
        steps = max(4, min(r, 18))
        for i in range(steps):
            # De afuera hacia adentro: intensidad crece con caída cuadrática suave.
            t_outer = 1.0 - (i / steps)
            rad = max(1, int(round(r * t_outer)))
            inner_frac = (i + 1) / steps
            intensity = (inner_frac ** 2.15) * s
            ring_color = (
                _clamp_byte(col[0] * intensity),
                _clamp_byte(col[1] * intensity),
                _clamp_byte(col[2] * intensity),
            )
            if ring_color != (0, 0, 0):
                pygame.draw.circle(surf, ring_color, (r, r), rad)
    _GLOW_CACHE[key] = surf
    return surf


def draw_additive_glow(
    surface: pygame.Surface,
    center: tuple[int, int],
    radius: int,
    color: tuple[int, int, int],
    strength: float = 0.45,
) -> None:
    """Blitea `glow_sprite` centrado en `center` usando `pygame.BLEND_RGB_ADD`.

    Es un no-op si `radius < 4` o `strength <= 0`.
    """
    r = int(radius)
    if r < 4 or strength <= 0.0:
        return
    spr = glow_sprite(r, color, strength)
    surface.blit(
        spr,
        (int(center[0]) - r, int(center[1]) - r),
        special_flags=pygame.BLEND_RGB_ADD,
    )


def mood_overlay(size: tuple[int, int]) -> pygame.Surface:
    """Veladura cinematográfica sutil de arriba hacia abajo, cacheada por tamaño.

    Tinte lunar frío muy tenue en la parte superior y profundidad cálida oscura
    en el borde inferior para reforzar la atmósfera Dark Fantasy.
    """
    w = max(1, int(size[0]))
    h = max(1, int(size[1]))
    key = (w, h)
    cached = _MOOD_CACHE.get(key)
    if cached is not None:
        return cached

    if len(_MOOD_CACHE) >= 32:
        _MOOD_CACHE.clear()

    strip_h = 64
    strip = pygame.Surface((1, strip_h), pygame.SRCALPHA)
    for y in range(strip_h):
        frac = y / (strip_h - 1)
        if frac < 0.40:
            t = 1.0 - (frac / 0.40)
            alpha = int(round(18 * t * t))
            if alpha > 0:
                strip.set_at((0, y), (112, 146, 206, alpha))
        elif frac > 0.62:
            t = (frac - 0.62) / 0.38
            alpha = int(round(30 * t * t))
            if alpha > 0:
                strip.set_at((0, y), (22, 12, 8, alpha))

    try:
        surf = pygame.transform.smoothscale(strip, (w, h))
    except (ValueError, pygame.error):
        surf = pygame.transform.scale(strip, (w, h))
    _MOOD_CACHE[key] = surf
    return surf


@dataclass(slots=True)
class _EmberMote:
    """Mota/brasa individual en coordenadas normalizadas [0.0, 1.0) del área."""

    x: float
    y: float
    vx: float
    vy: float
    size: float
    phase: float
    alpha: int
    color_idx: int


class AmbientEmbers:
    """Sistema liviano de ~24 brasas/motas doradas flotantes sin asignaciones por frame."""

    def __init__(self, count: int = 24, seed: int = 4099) -> None:
        self.time: float = 0.0
        rng = random.Random(seed)
        self.motes: list[_EmberMote] = []
        for i in range(max(0, int(count))):
            self.motes.append(
                _EmberMote(
                    x=rng.random(),
                    y=rng.random(),
                    vx=rng.uniform(-0.008, 0.010),
                    vy=-rng.uniform(0.022, 0.058),
                    size=rng.uniform(1.6, 3.2),
                    phase=rng.uniform(0.0, math.tau),
                    alpha=rng.randint(95, 195),
                    color_idx=i % len(_EMBER_PALETTE),
                )
            )

    def update(self, dt: float) -> None:
        """Avanza las brasas con ascenso suave, vaivén sinusoidal y wrap continuo."""
        if dt <= 0.0:
            return
        self.time += dt
        t = self.time
        for m in self.motes:
            sway = math.sin(t * 1.15 + m.phase) * 0.012
            m.x = (m.x + (m.vx + sway) * dt) % 1.0
            m.y = (m.y + m.vy * dt) % 1.0

    def draw(
        self,
        surface: pygame.Surface,
        area: pygame.Rect,
        *,
        enabled: bool = True,
    ) -> None:
        """Dibuja las brasas dentro de `area` usando sprites aditivos cacheados."""
        if not enabled or not self.motes or area.width <= 0 or area.height <= 0:
            return
        prev_clip = surface.get_clip()
        clip_rect = prev_clip.clip(area) if prev_clip.width > 0 and prev_clip.height > 0 else area
        if clip_rect.width <= 0 or clip_rect.height <= 0:
            return
        surface.set_clip(clip_rect)
        try:
            ax, ay, aw, ah = area.x, area.y, area.width, area.height
            t = self.time
            for m in self.motes:
                px = ax + int(m.x * aw)
                py = ay + int(m.y * ah)
                pulse = 0.68 + 0.32 * math.sin(t * 2.5 + m.phase)
                # Cuantiza strength a pasos de 0.05 para maximizar hits del caché
                # de `glow_sprite` y garantizar cero asignaciones por frame.
                raw_strength = (m.alpha / 255.0) * 0.65 * pulse
                strength = round(raw_strength * 20.0) / 20.0
                if strength <= 0.0:
                    continue
                radius = max(4, int(round(m.size * 2.4)))
                color = _EMBER_PALETTE[m.color_idx]
                draw_additive_glow(surface, (px, py), radius, color, strength)
        finally:
            surface.set_clip(prev_clip)
