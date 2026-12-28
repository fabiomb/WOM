"""Ayuda visual rápida que se abre con F1 durante la partida.

Versión simplificada de `docs/como_jugar.md`: un panel modal que explica de un
vistazo los elementos del juego (tropas, terreno, sitios, victoria) y por dónde
empezar. Lee los datos en vivo de la partida (`game.classes`, `game.config`,
`game.victory_mode`) para no desincronizarse de la config de balance.

Solo dibuja y maneja el toggle; no toca el estado de la partida. La pantalla de
juego lo abre/cierra con F1 y, mientras está visible, le manda los eventos para
que ESC, F1 o un clic lo cierren y el resto del input no se filtre al mapa.
"""

from __future__ import annotations

import pygame

from wom.core.game import Game
from wom.core.victory import VictoryMode
from wom.core.worldmap import Terrain
from wom.ui import chrome, fonts, theme
from wom.ui.assets import Assets, load_scaled

# Tamaños de los sprites reales (mismos PNG/hexágonos que el mapa) que se
# muestran en la ayuda, para que el jugador identifique cada elemento tal como
# lo ve en juego.
UNIT_SPRITE = 44
TILE_SPRITE = 34
SITE_SPRITE = 40
TERRAIN_NAMES = {
    Terrain.PLAINS: "Llanura",
    Terrain.FOREST: "Bosque",
    Terrain.FOREST_LIGHT: "Bosque ralo",
    Terrain.MOUNTAIN: "Montaña",
    Terrain.MOUNTAIN_LIGHT: "Colina",
    Terrain.MARSH: "Pantano",
    Terrain.WATER: "Agua",
    Terrain.BRIDGE_H: "Puente",
}
# Detalle táctico extra que se muestra junto al costo de movimiento en la
# leyenda del mapa (las variantes livianas y el pantano tienen su gracia).
TERRAIN_DETAIL = {
    Terrain.FOREST_LIGHT: "cubre al partisano; estorba a caballero y arquero",
    Terrain.MOUNTAIN_LIGHT: "favorece a arquero y partisano",
    Terrain.MARSH: "frena a todos salvo al partisano (que además pelea mejor)",
    Terrain.BRIDGE_H: "permite cruzar ríos y lagos (costo 1)",
}
VICTORY_LABELS = {
    VictoryMode.TOTAL: ("Total", "Eliminá todos los ejércitos y fuertes del rival."),
    VictoryMode.FLAGS: ("Banderas", "Controlá todas las banderas (fuertes y pueblos marcados)."),
    VictoryMode.TIME: ("Tiempo", "Al turno límite gana quien tenga más territorio y tropas."),
}

PANEL_BG = (14, 15, 20, 244)
HEADER_BG = (28, 30, 38)
ROW_ALT = (23, 25, 32)
ACCENT = theme.GOLD_BRIGHT


class HelpOverlay:
    """Panel de ayuda modal. `visible` lo controla la pantalla de juego."""

    def __init__(self) -> None:
        self.visible = False
        self.title_font = fonts.display(30, bold=True)
        self.h_font = fonts.display(19, bold=True)
        self.font = fonts.ui(19, bold=True)
        self.small_font = fonts.ui(16, bold=False)
        self.table_head_font = fonts.ui(15, bold=True)
        # Sprites reales (hexágonos Dark Fantasy + PNGs del mapa), cargados
        # perezosamente en el primer dibujo y cacheados.
        self._units: dict[str, pygame.Surface] = {}
        self._terrain: dict[Terrain, pygame.Surface] = {}
        self._sites: dict[str, pygame.Surface] = {}

    def _ensure_sprites(self, game: Game) -> None:
        if self._terrain:
            return
        hex_assets = Assets(TILE_SPRITE)
        self._terrain = {
            t: hex_assets.terrain[t]
            for t in (
                Terrain.PLAINS, Terrain.FOREST, Terrain.FOREST_LIGHT,
                Terrain.MOUNTAIN, Terrain.MOUNTAIN_LIGHT, Terrain.MARSH,
                Terrain.WATER, Terrain.BRIDGE_H,
            )
        }
        self._units = {cid: load_scaled(cid, UNIT_SPRITE) for cid in game.classes}
        self._sites = {name: load_scaled(name, SITE_SPRITE) for name in ("fort", "town")}

    def toggle(self) -> None:
        self.visible = not self.visible

    def handle_event(self, event: pygame.event.Event) -> bool:
        """Mientras está visible consume todo el input. Devuelve True si el
        evento fue para el overlay (la pantalla de juego no debe procesarlo)."""
        if not self.visible:
            return False
        if event.type == pygame.KEYDOWN and event.key in (
            pygame.K_F1, pygame.K_ESCAPE, pygame.K_RETURN, pygame.K_SPACE
        ):
            self.visible = False
        elif event.type == pygame.MOUSEBUTTONDOWN:
            self.visible = False
        return True  # modal: traga el resto (movimientos de mouse, etc.)

    # --- dibujo --------------------------------------------------------------

    def draw(self, surface: pygame.Surface, game: Game) -> None:
        if not self.visible:
            return
        self._ensure_sprites(game)
        w, h = surface.get_size()
        dim = pygame.Surface((w, h), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 200))
        surface.blit(dim, (0, 0))

        panel = pygame.Rect(0, 0, 1580, 940)
        panel.center = (w // 2, h // 2)
        chrome.draw_panel(
            surface, panel,
            bg=PANEL_BG,
            border=theme.BORDER_IRON,
            accent=theme.BORDER_BRONZE,
            radius=12,
            rivets=True,
        )

        chrome.draw_text_shadow(
            surface, "CÓMO JUGAR — AYUDA RÁPIDA", self.title_font,
            (panel.x + 36, panel.y + 22), ACCENT,
        )
        hint = self.small_font.render(
            "F1 / ESC / clic para cerrar", True, theme.TEXT_DIM
        )
        surface.blit(hint, hint.get_rect(topright=(panel.right - 36, panel.y + 34)))
        chrome.draw_divider(surface, panel.x + 36, panel.right - 36, panel.y + 72)

        top = panel.y + 90
        col_gap = 40
        left = pygame.Rect(panel.x + 36, top, 880, 560)
        right = pygame.Rect(left.right + col_gap, top, panel.right - 36 - (left.right + col_gap), 560)

        # Tropas, "Cómo se gana" y "Posturas y Niebla de guerra" comparten la
        # columna izquierda; mapa+sitios quedan en la derecha. "Por dónde
        # empezar" va a lo ancho debajo de ambas sin solaparse.
        bottom_left = self._draw_troops(surface, game, left)
        self._draw_map_and_sites(surface, game, right)
        bottom_victory = self._draw_victory(
            surface, game, pygame.Rect(left.x, bottom_left + 14, left.width, 0)
        )
        self._draw_stances_and_fog(
            surface, pygame.Rect(left.x, bottom_victory + 10, left.width, 0)
        )

        self._draw_start_here(
            surface, pygame.Rect(panel.x + 36, top + 602, panel.width - 72, 0)
        )

    # --- secciones -----------------------------------------------------------

    def _section_title(self, surface, text, x, y, width: int = 360) -> int:
        chrome.draw_text_shadow(surface, text, self.h_font, (x, y), theme.GOLD_BRIGHT)
        chrome.draw_divider(surface, x, x + width, y + 30)
        return y + 40

    @staticmethod
    def _wrap(text: str, font: pygame.font.Font, max_width: int, max_lines: int = 2):
        """Parte `text` en líneas que quepan en `max_width` (por palabras)."""
        lines: list[str] = []
        cur = ""
        for word in text.split():
            trial = f"{cur} {word}".strip()
            if not cur or font.size(trial)[0] <= max_width:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
        return lines[:max_lines]

    def _blit_lines(self, surface, lines, font, color, x, y, lh: int = 18) -> None:
        for j, line in enumerate(lines):
            surface.blit(font.render(line, True, color), (x, y + j * lh))

    @staticmethod
    def _wrap_csv(items, font: pygame.font.Font, max_width: int, max_lines: int = 2):
        """Empaqueta una lista de ítems en líneas separadas por comas, sin partir
        un ítem (p. ej. "Bosque ralo") entre líneas. Devuelve ["—"] si está vacía."""
        if not items:
            return ["—"]
        lines: list[list[str]] = []
        cur: list[str] = []
        for item in items:
            trial = ", ".join(cur + [item]) + ","  # con coma: mide el peor caso
            if not cur or font.size(trial)[0] <= max_width:
                cur.append(item)
            else:
                lines.append(cur)
                cur = [item]
        if cur:
            lines.append(cur)
        lines = lines[:max_lines]
        out = []
        for k, group in enumerate(lines):
            text = ", ".join(group)
            if k < len(lines) - 1:
                text += ","
            out.append(text)
        return out

    def _draw_troops(self, surface, game: Game, rect: pygame.Rect) -> int:
        y = self._section_title(surface, "Tipos de tropa", rect.x, rect.y, rect.width)
        # Cabecera de columnas.
        cols = [
            ("Clase", rect.x + 56),
            ("Vel", rect.x + 265),
            ("Atq", rect.x + 315),
            ("Def", rect.x + 365),
            ("Brilla en", rect.x + 415),
            ("Vence a", rect.x + 690),
        ]
        head = pygame.Rect(rect.x, y, rect.width, 30)
        pygame.draw.rect(surface, HEADER_BG, head, border_radius=4)
        pygame.draw.line(
            surface, theme.BORDER_BRONZE,
            (head.left, head.bottom - 1), (head.right, head.bottom - 1), 1,
        )
        for text, cx in cols:
            surface.blit(
                self.table_head_font.render(text, True, theme.GOLD_BRIGHT), (cx, y + 6)
            )
        y += 34

        # Orden de presentación fijo (de más liviano a más pesado).
        order = ["partisano", "soldado", "caballero", "arquero"]
        ids = [c for c in order if c in game.classes] + [
            c for c in game.classes if c not in order
        ]
        for i, cid in enumerate(ids):
            unit = game.classes[cid]
            row = pygame.Rect(rect.x, y, rect.width, 54)
            if i % 2:
                pygame.draw.rect(surface, ROW_ALT, row)
            # Sprite real de la clase (el mismo del mapa).
            sprite = self._units.get(cid)
            if sprite is not None:
                surface.blit(sprite, (rect.x + 6, y + (56 - UNIT_SPRITE) // 2))

            surface.blit(self.font.render(unit.nombre, True, theme.TEXT), (rect.x + 56, y + 8))
            for value, cx in (
                (unit.velocidad, cols[1][1]),
                (unit.ataque, cols[2][1]),
                (unit.defensa, cols[3][1]),
            ):
                surface.blit(self.font.render(str(value), True, theme.TEXT), (cx + 6, y + 8))

            # "Brilla en" / "Vence a": envueltos a máx. 2 líneas (sin partir un
            # nombre) para que no se desborden a la columna vecina (el partisano
            # brilla en varios terrenos).
            brilla_w = cols[5][1] - cols[4][1] - 8
            vence_w = (rect.x + rect.width) - cols[5][1] - 8
            self._blit_lines(
                surface,
                self._wrap_csv(self._best_terrain(unit), self.small_font, brilla_w),
                self.small_font, (150, 210, 150), cols[4][1], y + 6,
            )
            self._blit_lines(
                surface,
                self._wrap_csv(self._beats(game, unit), self.small_font, vence_w),
                self.small_font, (230, 160, 120), cols[5][1], y + 6,
            )
            # Nota especial (arquero: ignora el bonus de fuerte).
            if unit.ignora_bonus_fort:
                surface.blit(
                    self.small_font.render(
                        "Ignora las murallas: ideal para asaltar fuertes.",
                        True, theme.TEXT_DIM,
                    ),
                    (rect.x + 56, y + 30),
                )
            y += 56

        tip = self.small_font.render(
            "Triángulo: soldado » caballero » arquero » soldado. La caballería"
            " odia bosque y montaña. Armá ejércitos mixtos.",
            True, ACCENT,
        )
        surface.blit(tip, (rect.x, y + 6))
        return y + 30  # borde inferior de la sección (para apilar "Cómo se gana")

    def _draw_map_and_sites(self, surface, game: Game, rect: pygame.Rect) -> int:
        y = self._section_title(surface, "El mapa", rect.x, rect.y, rect.width)
        costs = game.config.get("costo_terreno", {})
        terrains = (
            Terrain.PLAINS, Terrain.FOREST, Terrain.FOREST_LIGHT,
            Terrain.MOUNTAIN, Terrain.MOUNTAIN_LIGHT, Terrain.MARSH,
            Terrain.WATER, Terrain.BRIDGE_H,
        )
        row_h = 44
        for terrain in terrains:
            sprite = self._terrain.get(terrain)
            if sprite is not None:
                srect = sprite.get_rect(center=(rect.x + 20, y + row_h // 2))
                surface.blit(sprite, srect)
            name = TERRAIN_NAMES[terrain]
            if terrain is Terrain.WATER:
                detail = "intransitable (solo por puentes)"
            elif terrain is Terrain.BRIDGE_H:
                detail = TERRAIN_DETAIL[terrain]
            else:
                detail = f"costo de movimiento {costs.get(terrain.value, '?')}"
                extra = TERRAIN_DETAIL.get(terrain)
                if extra:
                    detail += f" — {extra}"
            surface.blit(self.font.render(name, True, theme.TEXT), (rect.x + 48, y + 6))
            # Detalle envuelto a 2 líneas (bosque ralo y pantano son largos).
            self._blit_lines(
                surface,
                self._wrap(detail, self.small_font, (rect.x + rect.width) - (rect.x + 178) - 8),
                self.small_font, theme.TEXT_DIM, rect.x + 178, y + 6,
            )
            y += row_h

        y += 8
        y = self._section_title(surface, "Sitios", rect.x, y, rect.width)
        for icon, name, lines in (
            ("fort", "Fuerte",
             "Produce tropas (reserva) y defiende fuerte (x1.5). Crea ejércitos desde él."),
            ("town", "Pueblo",
             "Da comida y reabastece. Defensa menor (x1.2). No produce tropas."),
        ):
            sprite = self._sites.get(icon)
            if sprite is not None:
                surface.blit(sprite, (rect.x, y))
            surface.blit(self.font.render(name, True, theme.TEXT), (rect.x + 52, y + 2))
            self._blit_lines(
                surface,
                self._wrap(lines, self.small_font, rect.width - 56),
                self.small_font, theme.TEXT_DIM, rect.x + 52, y + 24,
            )
            y += SITE_SPRITE + 16
        return y

    def _draw_victory(self, surface, game: Game, rect: pygame.Rect) -> int:
        y = self._section_title(surface, "Cómo se gana", rect.x, rect.y, rect.width)
        for mode, (name, desc) in VICTORY_LABELS.items():
            active = mode is game.victory_mode
            color = ACCENT if active else theme.TEXT_DIM
            if active:
                # Marcador dibujado (rombo/triángulo heráldico): la fuente no
                # depende de glyphs geométricos Unicode.
                pygame.draw.polygon(
                    surface, ACCENT,
                    [(rect.x, y + 4), (rect.x, y + 18), (rect.x + 12, y + 11)],
                )
            surface.blit(self.font.render(name, True, color), (rect.x + 22, y))
            surface.blit(self.small_font.render(desc, True, theme.TEXT_DIM), (rect.x + 150, y + 3))
            y += 28
        return y

    def _draw_stances_and_fog(self, surface, rect: pygame.Rect) -> int:
        y = self._section_title(
            surface, "Posturas (1–4) y Niebla de guerra", rect.x, rect.y, rect.width
        )
        rows = (
            ("1 Normal:", "estándar   ·   2 Atrincherar: +25% defensa, inmóvil"),
            ("3 Marcha forzada:", "+1 vel (-5 XP / -10 com)   ·   4 Emboscada: +20% en bosque/pantano"),
            ("Niebla de guerra:", "Partisano +1 visión · Montaña/Colina +1 visión · Emboscada oculta hasta dist. 1"),
        )
        for label, desc in rows:
            lbl = self.small_font.render(label, True, ACCENT)
            surface.blit(lbl, (rect.x, y))
            surface.blit(
                self.small_font.render(desc, True, theme.TEXT_DIM),
                (rect.x + lbl.get_width() + 8, y),
            )
            y += 24
        return y

    def _draw_start_here(self, surface, rect: pygame.Rect) -> None:
        y = self._section_title(surface, "Por dónde empezar", rect.x, rect.y, rect.width)
        steps = [
            "1. Hacé clic en tu ejército inicial (los anillos amarillos lo señalan).",
            "2. Clic en un destino para trazar la ruta y apretá Fin del turno (Enter).",
            "3. Parate sobre un fuerte/pueblo neutral para capturarlo.",
            "4. Seleccioná el fuerte y usá «Crear ejército» para sacar tropas de la reserva.",
            "5. Mandá la tropa correcta al terreno correcto y presioná los fuertes del rival.",
            "6. Al chocar, elegí «Dirigir batalla» para pelear en tiempo real, o auto-resolver.",
            "7. Unir: Shift+clic en dos ejércitos propios adyacentes (transferencia por clase).",
            "8. Dividir: botón «Dividir ejército» (tecla D) para destacar tropas a uno nuevo.",
        ]
        # Dos columnas balanceadas: la primera mitad a la izquierda, el resto a
        # la derecha (robusto a cualquier cantidad de pasos).
        col_w = rect.width // 2
        per_col = (len(steps) + 1) // 2
        for i, step in enumerate(steps):
            cx = rect.x + (i // per_col) * col_w
            cy = y + (i % per_col) * 28
            surface.blit(self.font.render(step, True, theme.TEXT), (cx, cy))

    # --- helpers de datos ----------------------------------------------------

    def _best_terrain(self, unit) -> list[str]:
        """Terrenos donde la clase tiene bonus (>1), por nombre legible."""
        return [
            TERRAIN_NAMES.get(Terrain(t), t)
            for t, mult in sorted(unit.bonus_terreno.items(), key=lambda kv: -kv[1])
            if mult > 1.0
        ]

    def _beats(self, game: Game, unit) -> list[str]:
        """Clases contra las que tiene ventaja (bonus_vs > 1), por nombre."""
        return [
            game.classes[c].nombre if c in game.classes else c
            for c, mult in unit.bonus_vs.items()
            if mult > 1.0
        ]
