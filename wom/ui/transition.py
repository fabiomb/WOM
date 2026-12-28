"""Transición liviana de fundido oscuro entre pantallas de la aplicación.

Un fundido rápido (~0.22 s) desde obsidiana oscura al entrar en una pantalla
nueva suaviza los cortes entre Menú, Partida, Multijugador y Editor sin
bloquear nunca el input ni romper en modo headless (`SDL_VIDEODRIVER=dummy`).
"""

from __future__ import annotations

import pygame

_FADE_COLOR = (10, 11, 15)


class ScreenFade:
    """Fundido de entrada no bloqueante sobre el canvas lógico."""

    def __init__(self, duration: float = 0.22) -> None:
        self.duration = max(0.01, float(duration))
        self._elapsed = self.duration
        self._active = False
        self._overlay: pygame.Surface | None = None

    @property
    def active(self) -> bool:
        return self._active

    def trigger(self) -> None:
        """Inicia un fundido desde negro obsidiana hacia la nueva pantalla."""
        self._elapsed = 0.0
        self._active = True

    def draw(self, surface: pygame.Surface, dt: float) -> None:
        """Avanza el temporizador y pinta el velo restante sobre `surface`."""
        if not self._active:
            return
        self._elapsed += max(0.0, dt)
        if self._elapsed >= self.duration:
            self._active = False
            return
        frac = 1.0 - (self._elapsed / self.duration)
        alpha = max(0, min(255, int(round(255.0 * frac * frac))))
        if alpha <= 0:
            self._active = False
            return
        size = surface.get_size()
        if self._overlay is None or self._overlay.get_size() != size:
            self._overlay = pygame.Surface(size)
            self._overlay.fill(_FADE_COLOR)
        self._overlay.set_alpha(alpha)
        surface.blit(self._overlay, (0, 0))
