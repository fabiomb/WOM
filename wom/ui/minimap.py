"""Minimapa hexagonal Dark Fantasy para el HUD de partida.

Renderiza el mapa completo (`WorldMap`) dentro de un marco forjado, cacheando
la capa de terreno por `(dimensiones, tamaño, firma del terreno)` para que no
tenga costo por frame. Superpone fuertes (rombos/cuadrados con borde dorado),
pueblos (puntos), ejércitos (círculos del color del dueño + halo dorado para el
seleccionado) y el rectángulo de viewport cuando la cámara tiene zoom.
"""

from __future__ import annotations

import pygame

from wom.core.game import Game
from wom.core.hexgrid import (
    hex_map_pixel_size,
    hex_radius,
    hex_to_pixel,
    hex_vertices,
    pixel_to_hex,
)
from wom.core.vision import is_army_visible, visible_hexes
from wom.core.worldmap import BRIDGE_TERRAINS, Coord, Terrain, WorldMap
from wom.ui import chrome, theme

# Colores de terreno del minimapa en la paleta Dark Fantasy.
_TERRAIN_COLORS: dict[Terrain, tuple[int, int, int]] = {
    Terrain.PLAINS: (58, 72, 46),          # pradera musgosa oscura
    Terrain.FOREST: (28, 48, 32),          # bosque de pinos profundo
    Terrain.FOREST_LIGHT: (44, 60, 40),    # bosque ralo sombrío
    Terrain.MOUNTAIN: (72, 76, 86),        # montaña pizarra
    Terrain.MOUNTAIN_LIGHT: (92, 92, 94),  # colina pedregosa
    Terrain.MARSH: (40, 68, 64),           # pantano brumoso
    Terrain.WATER: (24, 42, 64),           # agua azul acero profunda
    Terrain.BRIDGE_H: (132, 96, 56),       # puente de madera
    Terrain.BRIDGE_NE: (132, 96, 56),
    Terrain.BRIDGE_NW: (132, 96, 56),
}


class HexMinimap:
    """Minimapa hexagonal enmarcado con cache de terreno y hit-test a hex."""

    def __init__(self) -> None:
        self._cache_key: tuple | None = None
        self._terrain_surf: pygame.Surface | None = None
        self._fog_surf: pygame.Surface | None = None

    @staticmethod
    def _layout(
        rect: pygame.Rect, world: WorldMap
    ) -> tuple[pygame.Rect, float, float, float]:
        """Calcula `(inner, ox, oy, hex_w)` ajustando `world` dentro de `rect`."""
        inner = rect.inflate(-10, -10)
        if inner.width <= 4 or inner.height <= 4:
            inner = rect.copy()
        unit_w, unit_h = hex_map_pixel_size(world.width, world.height, 1.0)
        hex_w = min(inner.width / max(unit_w, 1e-6), inner.height / max(unit_h, 1e-6))
        map_w = unit_w * hex_w
        map_h = unit_h * hex_w
        ox = inner.x + (inner.width - map_w) / 2.0
        oy = inner.y + (inner.height - map_h) / 2.0
        return inner, ox, oy, hex_w

    @staticmethod
    def _terrain_signature(world: WorldMap) -> int:
        return hash(tuple(tuple(row) for row in world.tiles))

    def _get_terrain_surface(
        self, inner: pygame.Rect, ox: float, oy: float, hex_w: float, world: WorldMap
    ) -> pygame.Surface:
        key = (
            world.width,
            world.height,
            inner.width,
            inner.height,
            self._terrain_signature(world),
        )
        if self._cache_key == key and self._terrain_surf is not None:
            return self._terrain_surf

        surf = pygame.Surface(inner.size)
        surf.fill((11, 12, 16))
        local_origin = (ox - inner.x, oy - inner.y)
        r = hex_radius(hex_w)
        draw_poly = hex_w >= 4.0
        for y in range(world.height):
            row = world.tiles[y]
            for x in range(world.width):
                terrain = row[x]
                cx, cy = hex_to_pixel((x, y), local_origin, hex_w)
                base_color = (
                    _TERRAIN_COLORS[Terrain.WATER]
                    if terrain in BRIDGE_TERRAINS
                    else _TERRAIN_COLORS.get(terrain, (58, 72, 46))
                )
                if draw_poly:
                    verts = hex_vertices(cx, cy, r + 0.5)
                    pygame.draw.polygon(surf, base_color, verts)
                else:
                    w = max(2, int(hex_w + 1))
                    pygame.draw.rect(surf, base_color, (int(cx - w / 2), int(cy - w / 2), w, w))
                if terrain in BRIDGE_TERRAINS:
                    bw = max(2, int(hex_w * 0.55))
                    pygame.draw.circle(
                        surf, _TERRAIN_COLORS[terrain], (round(cx), round(cy)), max(1, bw // 2)
                    )

        self._cache_key = key
        self._terrain_surf = surf
        return surf

    def draw(
        self,
        surface: pygame.Surface,
        rect: pygame.Rect,
        game: Game,
        *,
        selected_id: int | None = None,
        renderer=None,
        viewer_id: int | None = None,
    ) -> None:
        """Dibuja el minimapa en `rect` con terreno, sitios, ejércitos y viewport."""
        if rect.width <= 10 or rect.height <= 10:
            return
        chrome.draw_panel(surface, rect, rivets=False, radius=6)
        world = game.world
        inner, ox, oy, hex_w = self._layout(rect, world)
        terrain_surf = self._get_terrain_surface(inner, ox, oy, hex_w, world)
        surface.blit(terrain_surf, inner.topleft)

        use_fog = game.fog_of_war and viewer_id is not None
        vis: set[Coord] | None = (
            visible_hexes(game, viewer_id) if use_fog and viewer_id is not None else None
        )
        exp: set[Coord] = (
            game.explored.get(viewer_id, set()) if use_fog and viewer_id is not None else set()
        )
        known: set[Coord] | None = (exp | vis) if (use_fog and vis is not None) else None

        # Pueblos: puntos discretos con borde oscuro (solo en hexes conocidos).
        town_r = max(2, round(hex_w * 0.28))
        for town in world.towns:
            if known is not None and town.position not in known:
                continue
            cx, cy = hex_to_pixel(town.position, (ox, oy), hex_w)
            center = (round(cx), round(cy))
            pygame.draw.circle(surface, (10, 10, 14), center, town_r + 1)
            pygame.draw.circle(surface, theme.player_color(town.owner), center, town_r)

        # Fuertes: rombos heráldicos con contorno dorado/hierro (solo conocidos).
        fort_r = max(3, round(hex_w * 0.48))
        for fort in world.forts:
            if known is not None and fort.position not in known:
                continue
            cx, cy = hex_to_pixel(fort.position, (ox, oy), hex_w)
            ix, iy = round(cx), round(cy)
            diamond = [
                (ix, iy - fort_r),
                (ix + fort_r, iy),
                (ix, iy + fort_r),
                (ix - fort_r, iy),
            ]
            pygame.draw.polygon(surface, theme.player_color(fort.owner), diamond)
            rim = theme.GOLD_BRIGHT if fort.owner >= 0 else theme.BORDER_IRON
            pygame.draw.polygon(surface, rim, diamond, 1)

        # Velo de niebla de guerra: oculta inexplorados y atenúa explorados sin visión.
        if use_fog and vis is not None:
            if self._fog_surf is None or self._fog_surf.get_size() != inner.size:
                self._fog_surf = pygame.Surface(inner.size, pygame.SRCALPHA)
            else:
                self._fog_surf.fill((0, 0, 0, 0))
            local_origin = (ox - inner.x, oy - inner.y)
            r = hex_radius(hex_w)
            draw_poly = hex_w >= 4.0
            for y in range(world.height):
                for x in range(world.width):
                    pos = (x, y)
                    if pos in vis:
                        continue
                    color = (10, 12, 18, 136) if pos in exp else (8, 9, 13, 245)
                    cx, cy = hex_to_pixel(pos, local_origin, hex_w)
                    if draw_poly:
                        verts = hex_vertices(cx, cy, r + 0.6)
                        pygame.draw.polygon(self._fog_surf, color, verts)
                    else:
                        w = max(2, int(hex_w + 1))
                        pygame.draw.rect(
                            self._fog_surf, color, (int(cx - w / 2), int(cy - w / 2), w, w)
                        )
            surface.blit(self._fog_surf, inner.topleft)

        # Ejércitos: círculos brillantes del color del dueño (+ anillo dorado al seleccionado).
        army_r = max(3, round(hex_w * 0.36))
        for army in game.armies:
            if (
                use_fog
                and viewer_id is not None
                and not is_army_visible(game, viewer_id, army, vis)
            ):
                continue
            cx, cy = hex_to_pixel(army.position, (ox, oy), hex_w)
            center = (round(cx), round(cy))
            pygame.draw.circle(surface, (8, 8, 12), center, army_r + 1)
            pygame.draw.circle(surface, theme.player_color(army.owner), center, army_r)
            if selected_id is not None and army.id == selected_id:
                pygame.draw.circle(surface, theme.GOLD_BRIGHT, center, army_r + 3, 2)

        # Rectángulo dorado del viewport visible cuando la cámara tiene zoom.
        if renderer is not None and renderer.camera.zoomed:
            ts = max(1, renderer.tile_size)
            rx0 = (renderer.area.left - renderer.origin[0]) / ts
            ry0 = (renderer.area.top - renderer.origin[1]) / ts
            rx1 = (renderer.area.right - renderer.origin[0]) / ts
            ry1 = (renderer.area.bottom - renderer.origin[1]) / ts
            vx0 = round(ox + rx0 * hex_w)
            vy0 = round(oy + ry0 * hex_w)
            vx1 = round(ox + rx1 * hex_w)
            vy1 = round(oy + ry1 * hex_w)
            vp = pygame.Rect(vx0, vy0, max(4, vx1 - vx0), max(4, vy1 - vy0)).clip(inner)
            if vp.width > 0 and vp.height > 0:
                tint = pygame.Surface(vp.size, pygame.SRCALPHA)
                tint.fill((*theme.GOLD_BRIGHT, 28))
                surface.blit(tint, vp.topleft)
                pygame.draw.rect(surface, theme.GOLD_BRIGHT, vp, 2)

        pygame.draw.rect(surface, theme.BORDER_IRON, inner, 1)

    def hit(
        self, point: tuple[int, int], rect: pygame.Rect, game: Game
    ) -> Coord | None:
        """Mapea un clic dentro del minimapa al hex `(col, row)` más cercano,
        o None si el punto está fuera de `rect`."""
        if not rect.collidepoint(point):
            return None
        world = game.world
        _, ox, oy, hex_w = self._layout(rect, world)
        col, row = pixel_to_hex(point[0], point[1], (ox, oy), hex_w)
        col = max(0, min(world.width - 1, col))
        row = max(0, min(world.height - 1, row))
        return (col, row)
