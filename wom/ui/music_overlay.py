"""Ventana modal del reproductor de música (tecla M, en menú y en partida).

El loop de la app le ofrece cada evento antes que a la pantalla activa:
la M lo abre/cierra y, mientras está visible, consume todo el input (modal).
Controles: anterior / play-pausa / stop / siguiente, volumen -/+; también
por teclado (flechas, espacio, +/-).
"""

from __future__ import annotations

import pygame

from wom.ui import chrome, fonts, scale, theme
from wom.ui.music import MusicPlayer

BOX_SIZE = (500, 256)


class MusicOverlay:
    def __init__(self, player: MusicPlayer):
        self.player = player
        self.visible = False
        self.title_font = fonts.display(20, bold=True)
        self.font = fonts.ui(19, bold=True)
        self.small_font = fonts.ui(16, bold=False)
        self._buttons: dict[str, pygame.Rect] = {}

    # --- input ---------------------------------------------------------------

    def handle_event(self, event: pygame.event.Event) -> bool:
        """Devuelve True si consumió el evento (M, o cualquiera si está abierto)."""
        if event.type == pygame.KEYDOWN and event.key == pygame.K_m:
            self.visible = not self.visible
            return True
        if not self.visible:
            return False
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.visible = False
            elif event.key == pygame.K_SPACE:
                self.player.toggle_pause()
            elif event.key == pygame.K_RIGHT:
                self.player.next()
            elif event.key == pygame.K_LEFT:
                self.player.prev()
            elif event.key in (pygame.K_PLUS, pygame.K_KP_PLUS, pygame.K_UP):
                self.player.set_volume(self.player.settings.music_volume + 0.1)
            elif event.key in (pygame.K_MINUS, pygame.K_KP_MINUS, pygame.K_DOWN):
                self.player.set_volume(self.player.settings.music_volume - 0.1)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self._click(event.pos)
        return True  # modal: nada pasa a la pantalla de abajo

    def _click(self, point: tuple[int, int]) -> None:
        actions = {
            "prev": self.player.prev,
            "play": self.player.toggle_pause,
            "stop": self.player.stop,
            "next": self.player.next,
            "vol_down": lambda: self.player.set_volume(
                self.player.settings.music_volume - 0.1
            ),
            "vol_up": lambda: self.player.set_volume(
                self.player.settings.music_volume + 0.1
            ),
            "close": lambda: setattr(self, "visible", False),
        }
        for bid, rect in self._buttons.items():
            if rect.collidepoint(point):
                actions[bid]()
                return

    # --- dibujo ----------------------------------------------------------------

    def draw(self, surface: pygame.Surface) -> None:
        if not self.visible:
            return
        overlay = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
        overlay.fill(theme.GAMEOVER_BG)
        surface.blit(overlay, (0, 0))

        box = pygame.Rect(0, 0, *BOX_SIZE)
        box.center = surface.get_rect().center
        chrome.draw_panel(
            surface, box,
            bg=(16, 17, 22, 244),
            border=theme.BORDER_IRON,
            accent=theme.BORDER_BRONZE,
            radius=10,
            rivets=True,
        )
        self._buttons.clear()

        chrome.draw_text_shadow(
            surface, "REPRODUCTOR DE MÚSICA", self.title_font,
            (box.centerx, box.y + 28), theme.GOLD_BRIGHT, center=True,
        )
        chrome.draw_divider(surface, box.x + 28, box.right - 28, box.y + 48)

        player = self.player
        if player.current is not None:
            track = player.current.stem
            counter = f"{player.position + 1}/{len(player.order)}"
            if player.playing and not player.paused:
                state = "Reproduciendo"
            elif player.paused:
                state = "En pausa"
            else:
                state = "Detenido"
            info = f"{counter}  ·  {state}"
        else:
            track = "(no hay archivos en la carpeta)"
            info = str(player.folder_path())
        chrome.draw_text_shadow(
            surface, _shorten(track, 34), self.font,
            (box.centerx, box.y + 72), theme.TEXT, center=True,
        )
        detail = self.small_font.render(_shorten(info, 52), True, theme.TEXT_DIM)
        surface.blit(detail, detail.get_rect(midtop=(box.centerx, box.y + 88)))

        playing = player.playing and not player.paused
        controls = (
            ("prev", "|<<"),
            ("play", "||" if playing else ">"),
            ("stop", "[ ]"),
            ("next", ">>|"),
        )
        button_w, gap = 74, 14
        x = box.centerx - (len(controls) * button_w + (len(controls) - 1) * gap) // 2
        for bid, label in controls:
            rect = pygame.Rect(x, box.y + 118, button_w, 40)
            self._draw_button(surface, bid, label, rect, primary=(bid == "play"))
            x = rect.right + gap

        volume = round(player.settings.music_volume * 100)
        vol_label = self.font.render(f"Volumen {volume}%", True, theme.TEXT)
        vol_rect = vol_label.get_rect(center=(box.centerx, box.y + 190))
        surface.blit(vol_label, vol_rect)
        self._draw_button(
            surface, "vol_down", "-", pygame.Rect(vol_rect.left - 50, box.y + 174, 34, 32)
        )
        self._draw_button(
            surface, "vol_up", "+", pygame.Rect(vol_rect.right + 16, box.y + 174, 34, 32)
        )

        hint = self.small_font.render(
            "M / ESC cierra · espacio pausa · flechas cambian tema", True, theme.TEXT_DIM
        )
        surface.blit(hint, hint.get_rect(midbottom=(box.centerx, box.bottom - 14)))
        self._buttons["close"] = pygame.Rect(box.right - 34, box.y + 12, 24, 24)
        close_color = (
            theme.GOLD_BRIGHT
            if self._buttons["close"].collidepoint(scale.mouse_pos())
            else theme.TEXT_DIM
        )
        close = self.font.render("x", True, close_color)
        surface.blit(close, close.get_rect(center=self._buttons["close"].center))

    def _draw_button(
        self,
        surface: pygame.Surface,
        bid: str,
        label: str,
        rect: pygame.Rect,
        *,
        primary: bool = False,
    ) -> None:
        chrome.draw_button(
            surface, rect, label, self.font,
            hovered=rect.collidepoint(scale.mouse_pos()),
            primary=primary,
        )
        self._buttons[bid] = rect


def _shorten(text: str, max_chars: int) -> str:
    return text if len(text) <= max_chars else text[: max_chars - 1] + "…"
