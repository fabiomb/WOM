"""Dibujo del mapa hexagonal: terreno, sitios, ejércitos, cruces, paths y selección."""

from __future__ import annotations

import math

import pygame

from wom.core.army import Army
from wom.core.combat_preview import BattlePreview, path_turn_markers
from wom.core.game import Game
from wom.core.hexgrid import (
    hex_map_pixel_size,
    hex_neighbor,
    hex_radius,
    hex_to_pixel,
    hex_vertices,
    hex_world_pos,
    pixel_to_hex,
    world_to_pixel,
)
from wom.core.vision import is_army_visible, visible_hexes
from wom.core.worldmap import BRIDGE_TERRAINS, Coord, Terrain
from wom.ui import chrome, fonts, texture, theme
from wom.ui.animation import loop_frame
from wom.ui.assets import Assets, has_unit_animation, load_image, unit_frames
from wom.ui.atmosphere import draw_additive_glow, mood_overlay
from wom.ui.camera import Camera
from wom.ui.pathline import arrow_head, smooth_path, trim_tail
from wom.ui.tiling import WATERLIKE, dry_edges, ink_group, water_edges
from wom.ui.vfx import (
    VfxSystem,
    brazier_flicker,
    flag_wave_offset,
    unit_idle_bob,
    water_shimmer_phase,
)

# Las 3 aristas "hacia adelante" de cada hex (índices en HEX_DIRS): recorren
# cada arista compartida del mapa exactamente una vez.
_FORWARD_EDGES: tuple[tuple[int, str], ...] = ((0, "e"), (5, "se"), (4, "sw"))

# Colores de la micro-barra de composición por clase bajo cada ejército.
CLASS_BAR_COLORS: dict[str, tuple[int, int, int]] = {
    "soldado": (185, 194, 210),
    "caballero": (226, 86, 62),
    "arquero": (92, 198, 118),
    "partisano": (214, 152, 68),
}
_CLASS_BAR_ORDER: tuple[str, ...] = ("soldado", "caballero", "arquero", "partisano")

# Colores por nivel de previsión de combate (badge táctico al apuntar a un rival).
_PREVIEW_TIER_COLORS: dict[str, tuple[int, int, int]] = {
    "win": (95, 224, 130),
    "advantage": (148, 220, 120),
    "even": (242, 202, 92),
    "risky": (235, 138, 66),
    "danger": (226, 72, 66),
}

_TERRAIN_LABELS: dict[str, str] = {
    "plains": "Llanura",
    "forest": "Bosque",
    "forest_light": "Bosque ralo",
    "mountain": "Montaña",
    "mountain_light": "Colina",
    "marsh": "Pantano",
    "water": "Agua",
    "bridge": "Puente",
    "bridge_v": "Puente",
}


class MapRenderer:
    """Convierte coordenadas hexagonales (odd-r pointy-top) a pantalla y dibuja
    el estado del juego.

    La cámara (zoom con la rueda + paneo por bordes) decide `tile_size` (=
    `hex_w`, ancho horizontal del hex) y `origin`; los assets y la fuente de
    contadores se cachean por nivel de zoom.
    """

    def __init__(self, game: Game, assets: Assets, area: pygame.Rect):
        self.area = area
        world = game.world
        self.camera = Camera(
            (area.x, area.y, area.width, area.height),
            (world.width, world.height),
            assets.tile_size,
        )
        self._assets_by_size: dict[int, Assets] = {assets.tile_size: assets}
        self._fonts_by_size: dict[int, pygame.font.Font] = {}
        # Caches del estilo vintage y la grilla hexagonal (por zoom / tamaño):
        self._edge_overlays: dict[tuple[Terrain, str, int], pygame.Surface] = {}
        self._grid_outline_cache: dict[int, pygame.Surface] = {}
        self._paper_cache: dict[tuple[int, int], pygame.Surface | None] = {}
        self._vignette_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._compass_cache: dict[int, pygame.Surface] = {}
        self._ink_overlay_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._ambient_overlay_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._vfx_overlay_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._shadow_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._fog_hex_cache: dict[int, tuple[pygame.Surface, pygame.Surface]] = {}
        self._shake_offset: tuple[int, int] = (0, 0)
        self._paper_src = load_image("paper")
        self._compass_src = load_image("compass")
        self._world = world
        self.refresh_terrain()

    def refresh_terrain(self) -> None:
        """Recalcula las costas de agua/puentes, los bordes de terreno seco y
        los contornos de tinta.

        En la partida el terreno es fijo y corre una sola vez; el editor lo
        invoca tras cada pincelada para re-autotilear en vivo.
        """
        world = self._world
        self._water_tiles: dict[Coord, frozenset[str]] = {}
        self._dry_edges: dict[Coord, list[tuple[str, Terrain]]] = {}
        for y in range(world.height):
            for x in range(world.width):
                if world.tiles[y][x] in WATERLIKE:
                    self._water_tiles[(x, y)] = water_edges(world, (x, y))
                    continue
                edges = dry_edges(world, (x, y))
                if edges:
                    self._dry_edges[(x, y)] = edges
        self._ink_segments = self._compute_ink_segments(world)

    def _compute_ink_segments(self, world) -> list[list[tuple[float, float]]]:
        """Segmentos de contorno (en coords continuas de mundo) entre grupos
        cartográficos distintos: costas, lindes de bosque, pie de montaña,
        borde de pantano. Cada arista compartida se emite una sola vez (ejes
        `e`, `se`, `sw`) con un punto medio levemente ondulado."""
        segments: list[list[tuple[float, float]]] = []
        r_world = hex_radius(1.0)
        for y in range(world.height):
            for x in range(world.width):
                group = ink_group(world.tiles[y][x])
                wx, wy = hex_world_pos((x, y))
                verts = hex_vertices(wx, wy, r_world)
                for dir_idx, side in _FORWARD_EDGES:
                    npos = hex_neighbor((x, y), side)
                    if not world.in_bounds(npos):
                        continue
                    if ink_group(world.terrain_at(npos)) == group:
                        continue
                    p0 = verts[dir_idx]
                    p1 = verts[(dir_idx + 1) % 6]
                    segments.append(self._ink_edge(p0, p1, x, y, dir_idx))
        return segments

    @staticmethod
    def _ink_edge(
        p0: tuple[float, float],
        p1: tuple[float, float],
        x: int,
        y: int,
        dir_idx: int,
    ) -> list[tuple[float, float]]:
        """Polilínea de 3 puntos para una arista hexagonal, con el punto medio
        desplazado perpendicularmente por hash determinista (trazo a mano)."""
        mx = (p0[0] + p1[0]) / 2.0
        my = (p0[1] + p1[1]) / 2.0
        dx = p1[0] - p0[0]
        dy = p1[1] - p0[1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length, dx / length
        frac = (texture.tile_hash(x, y, salt=5 + dir_idx) % 1000) / 999.0
        offset = (frac - 0.5) * 0.14  # meandro sutil en unidades de mundo
        mid = (mx + nx * offset, my + ny * offset)
        return [p0, mid, p1]

    @property
    def tile_size(self) -> int:
        return self.camera.tile_size

    @property
    def origin(self) -> tuple[int, int]:
        return self.camera.origin

    @property
    def assets(self) -> Assets:
        size = self.tile_size
        if size not in self._assets_by_size:
            self._assets_by_size[size] = Assets(size)
        return self._assets_by_size[size]

    @property
    def count_font(self) -> pygame.font.Font:
        size = self.tile_size
        if size not in self._fonts_by_size:
            self._fonts_by_size[size] = fonts.ui(
                max(13, int(size * 0.42)), bold=True
            )
        return self._fonts_by_size[size]

    def zoom(self, direction: int, anchor: tuple[int, int]) -> bool:
        """Zoom con la rueda, anclado a la posición del mouse en el canvas."""
        if not self.area.collidepoint(anchor):
            return False
        return self.camera.zoom(direction, anchor)

    def center_on(self, pos: Coord) -> None:
        """Centra la cámara sobre el hex `pos` (con efecto cuando hay zoom)."""
        self.camera.center_on(pos)

    # --- coordenadas --------------------------------------------------------

    def tile_center(self, pos: Coord) -> tuple[int, int]:
        """Centro en píxeles de pantalla del hex `pos`."""
        px, py = hex_to_pixel(pos, self.origin, self.tile_size)
        sx, sy = self._shake_offset
        return (round(px) + sx, round(py) + sy)

    def world_point(self, wx: float, wy: float) -> tuple[int, int]:
        """Proyecta una posición continua de mundo `(wx, wy)` a píxeles."""
        px, py = world_to_pixel(wx, wy, self.origin, self.tile_size)
        sx, sy = self._shake_offset
        return (round(px) + sx, round(py) + sy)

    def tile_rect(self, pos: Coord) -> pygame.Rect:
        """Rectángulo cuadrado `(tile_size, tile_size)` centrado en el hex."""
        cx, cy = self.tile_center(pos)
        ts = self.tile_size
        return pygame.Rect(cx - ts // 2, cy - ts // 2, ts, ts)

    def hex_poly(self, pos: Coord, inset: float = 0.0) -> list[tuple[int, int]]:
        """Los 6 vértices en pantalla del hex `pos` (con recorte `inset` opcional)."""
        cx, cy = hex_to_pixel(pos, self.origin, self.tile_size)
        sx, sy = self._shake_offset
        cx += sx
        cy += sy
        radius = max(2.0, hex_radius(self.tile_size) - inset)
        return [(round(x), round(y)) for x, y in hex_vertices(cx, cy, radius)]

    def screen_to_tile(self, point: tuple[int, int], game: Game) -> Coord | None:
        """Hex `(col, row)` bajo el píxel `point`, o None si está fuera del mapa."""
        if not self.area.collidepoint(point):
            return None  # con zoom, un punto del HUD podría mapear a un hex
        coord = pixel_to_hex(point[0], point[1], self.origin, self.tile_size)
        return coord if game.world.in_bounds(coord) else None

    def visible_tiles(self, game: Game) -> tuple[range, range]:
        """Rangos ajustados de columnas y filas hexagonales visibles en `area`."""
        ts = self.tile_size
        ox, oy = self.origin
        row_step = 1.5 * hex_radius(ts)
        x0 = max(0, math.floor((self.area.left - ox) / ts) - 1)
        x1 = min(game.world.width, math.ceil((self.area.right - ox) / ts) + 1)
        y0 = max(0, math.floor((self.area.top - oy) / row_step) - 1)
        y1 = min(game.world.height, math.ceil((self.area.bottom - oy) / row_step) + 1)
        return range(x0, x1), range(y0, y1)

    # --- dibujo -------------------------------------------------------------

    def draw(
        self,
        surface: pygame.Surface,
        game: Game,
        selected_id: int | None,
        pending_paths: dict[int, list[Coord]],
        selected_fort: Coord | None = None,
        pending_creations: set[Coord] = frozenset(),
        hide_armies: bool = False,
        hide_new_crosses: bool = False,
        anim_time: float = 0.0,
        vfx: VfxSystem | None = None,
        hover_tile: Coord | None = None,
        combat_preview: BattlePreview | None = None,
        preview_target: Coord | None = None,
        viewer_id: int | None = None,
        atmosphere: bool = True,
    ) -> None:
        """Dibuja el estado del juego. Con `hide_armies` omite los ejércitos:
        durante la animación de fin de turno los dibuja GameScreen en sus
        posiciones interpoladas (draw_army_at). Con `hide_new_crosses` omite
        las cruces del turno recién jugado: la animación de batalla todavía
        no reveló esas muertes."""
        self._shake_offset = vfx.shake.offset() if vfx is not None else (0, 0)
        use_fog = game.fog_of_war and viewer_id is not None
        vis: set[Coord] | None = (
            visible_hexes(game, viewer_id) if use_fog and viewer_id is not None else None
        )
        exp: set[Coord] = (
            game.explored.get(viewer_id, set()) if use_fog and viewer_id is not None else set()
        )
        known: set[Coord] | None = (exp | vis) if (use_fog and vis is not None) else None
        try:
            self._draw_terrain(surface, game, anim_time=anim_time)
            self._draw_vintage(surface, game, atmosphere=atmosphere)
            self._draw_sites(
                surface, game, anim_time=anim_time, known=known, atmosphere=atmosphere
            )
            self._draw_hover(surface, game, hover_tile)
            self._draw_crosses(surface, game, hide_new=hide_new_crosses, known=known)
            if use_fog and vis is not None:
                self._draw_fog_of_war(surface, game, vis, exp)
            self._draw_paths(
                surface, game, selected_id, pending_paths, viewer_id=viewer_id, vis=vis
            )
            if not hide_armies:
                for army in game.armies:
                    if (
                        use_fog
                        and viewer_id is not None
                        and not is_army_visible(game, viewer_id, army, vis)
                    ):
                        continue
                    self._draw_army(
                        surface,
                        game,
                        army,
                        selected=army.id == selected_id,
                        anim_time=anim_time,
                    )
            self._draw_path_markers(
                surface, game, selected_id, pending_paths, viewer_id=viewer_id, vis=vis
            )
            if selected_fort is not None:
                pygame.draw.polygon(
                    surface, theme.SELECTION, self.hex_poly(selected_fort, inset=1.5), 3
                )
            for pos in pending_creations:
                marker = self.count_font.render("+", True, theme.SELECTION)
                rect = self.tile_rect(pos)
                surface.blit(marker, (rect.x + 3, rect.bottom - marker.get_height()))
            if combat_preview is not None and preview_target is not None:
                self._draw_combat_preview(surface, game, combat_preview, preview_target)
        finally:
            self._shake_offset = (0, 0)

    def _fog_hex_surfaces(self) -> tuple[pygame.Surface, pygame.Surface]:
        """Cache por `tile_size` de los dos polígonos de niebla de guerra:
        `(inexplorado, explorado_fuera_de_vision)` sin asignaciones por frame."""
        size = self.tile_size
        cached = self._fog_hex_cache.get(size)
        if cached is not None:
            return cached
        assets = self.assets
        w, h = assets.hex_surf_w, assets.hex_surf_h
        verts = hex_vertices(w / 2.0, h / 2.0, assets.hex_radius + 0.6)
        unexplored = pygame.Surface((w, h), pygame.SRCALPHA)
        pygame.draw.polygon(unexplored, (8, 9, 13, 238), verts)
        dimmed = pygame.Surface((w, h), pygame.SRCALPHA)
        pygame.draw.polygon(dimmed, (10, 12, 18, 132), verts)
        pair = (unexplored, dimmed)
        self._fog_hex_cache[size] = pair
        return pair

    def _draw_fog_of_war(
        self,
        surface: pygame.Surface,
        game: Game,
        vis: set[Coord],
        exp: set[Coord],
    ) -> None:
        """Cubre con velo de obsidiana los hexes inexplorados y atenúa los
        explorados fuera de visión actual."""
        unexplored_hex, dimmed_hex = self._fog_hex_surfaces()
        assets = self.assets
        half_w = assets.hex_surf_w // 2
        half_h = assets.hex_surf_h // 2
        xs, ys = self.visible_tiles(game)
        for y in ys:
            for x in xs:
                pos = (x, y)
                if pos in vis:
                    continue
                cx, cy = self.tile_center(pos)
                blit_pos = (cx - half_w, cy - half_h)
                if pos in exp:
                    surface.blit(dimmed_hex, blit_pos)
                else:
                    surface.blit(unexplored_hex, blit_pos)

    def _ambient_overlay(self) -> pygame.Surface:
        """Overlay reutilizable con canal alfa para efectos ambientales livianos
        (reflejos de agua, bruma de pantano, braseros y resaltado de hover)."""
        key = (self.area.width, self.area.height)
        surf = self._ambient_overlay_cache.get(key)
        if surf is None:
            surf = pygame.Surface(key, pygame.SRCALPHA)
            self._ambient_overlay_cache[key] = surf
        else:
            surf.fill((0, 0, 0, 0))
        return surf

    def _vfx_overlay(self, size: tuple[int, int]) -> pygame.Surface:
        """Overlay reutilizable para partículas translúcidas sin asignar por frame."""
        surf = self._vfx_overlay_cache.get(size)
        if surf is None:
            surf = pygame.Surface(size, pygame.SRCALPHA)
            self._vfx_overlay_cache[size] = surf
        else:
            surf.fill((0, 0, 0, 0))
        return surf

    def _draw_terrain(
        self, surface: pygame.Surface, game: Game, *, anim_time: float = 0.0
    ) -> None:
        assets = self.assets
        ts = self.tile_size
        grid_outline = self._hex_grid_outline()
        half_w = assets.hex_surf_w // 2
        half_h = assets.hex_surf_h // 2
        xs, ys = self.visible_tiles(game)
        water_styles = assets.terrain_styles[Terrain.WATER]
        ox, oy = self.area.topleft
        ambient: pygame.Surface | None = None
        shimmer_ok = ts >= 24
        glint_w = max(1, ts // 36)

        for y in ys:
            for x in xs:
                cx, cy = self.tile_center((x, y))
                blit_pos = (cx - half_w, cy - half_h)
                terrain = game.world.tiles[y][x]
                land_sides = self._water_tiles.get((x, y))
                if land_sides is None:  # hex seco
                    styles = assets.terrain_styles[terrain]
                    idx = texture.style_index(x, y, len(styles))
                    surface.blit(styles[idx], blit_pos)
                    for side, neighbor in self._dry_edges.get((x, y), ()):
                        surface.blit(self._edge_overlay(neighbor, side), blit_pos)
                    if terrain is Terrain.MARSH and ts >= 18:
                        if ambient is None:
                            ambient = self._ambient_overlay()
                        lx = cx - ox
                        ly = cy - oy
                        drift = math.sin(anim_time * 0.72 + x * 1.13 + y * 0.87) * (ts * 0.11)
                        mw = max(10, int(ts * 0.62))
                        mh = max(4, int(ts * 0.22))
                        mist_rect = pygame.Rect(
                            round(lx + drift - mw / 2),
                            round(ly + ts * 0.06 - mh / 2),
                            mw,
                            mh,
                        )
                        pygame.draw.ellipse(ambient, (155, 195, 185, 26), mist_rect)
                        mw2 = max(8, int(ts * 0.42))
                        mh2 = max(3, int(ts * 0.15))
                        mist_rect2 = pygame.Rect(
                            round(lx - drift * 0.7 - mw2 / 2),
                            round(ly - ts * 0.10 - mh2 / 2),
                            mw2,
                            mh2,
                        )
                        pygame.draw.ellipse(ambient, (155, 195, 185, 18), mist_rect2)
                else:  # agua o puente
                    widx = texture.style_index(x, y, len(water_styles))
                    surface.blit(water_styles[widx], blit_pos)
                    for side in land_sides:
                        surface.blit(assets.water_shore_overlays[side], blit_pos)
                    if shimmer_ok:
                        if ambient is None:
                            ambient = self._ambient_overlay()
                        lx = cx - ox
                        ly = cy - oy
                        p = water_shimmer_phase(x, y, anim_time)
                        shift = (p - 0.5) * ts * 0.22
                        alpha1 = int(26 + 52 * p)
                        x1 = round(lx - ts * 0.20 + shift)
                        y1 = round(ly - ts * 0.10)
                        len1 = max(4, round(ts * 0.24))
                        pygame.draw.lines(
                            ambient,
                            (175, 210, 235, alpha1),
                            False,
                            [(x1, y1 + 1), (x1 + len1 // 2, y1 - 1), (x1 + len1, y1)],
                            glint_w,
                        )
                        p2 = 1.0 - p
                        alpha2 = int(22 + 44 * p2)
                        x2 = round(lx - ts * 0.04 - shift * 0.8)
                        y2 = round(ly + ts * 0.12)
                        len2 = max(3, round(ts * 0.18))
                        pygame.draw.lines(
                            ambient,
                            (175, 210, 235, alpha2),
                            False,
                            [(x2, y2), (x2 + len2 // 2, y2 + 1), (x2 + len2, y2 - 1)],
                            glint_w,
                        )
                    if terrain in BRIDGE_TERRAINS:
                        surface.blit(assets.terrain[terrain], blit_pos)
                surface.blit(grid_outline, blit_pos)

        if ambient is not None:
            surface.blit(ambient, self.area.topleft)

    def _hex_grid_outline(self) -> pygame.Surface:
        """Contorno hexagonal muy tenue (cartográfico) cacheado por zoom, para
        leer la grilla sin ensuciar el estilo pergamino."""
        size = self.tile_size
        cached = self._grid_outline_cache.get(size)
        if cached is None:
            assets = self.assets
            surf = pygame.Surface(
                (assets.hex_surf_w, assets.hex_surf_h), pygame.SRCALPHA
            )
            verts = hex_vertices(
                assets.hex_surf_w / 2.0, assets.hex_surf_h / 2.0, assets.hex_radius
            )
            pygame.draw.polygon(surf, (18, 22, 28, 38), verts, 1)
            self._grid_outline_cache[size] = surf
            cached = surf
        return cached

    def _edge_overlay(self, neighbor: Terrain, side: str) -> pygame.Surface:
        """Textura del terreno vecino recortada por la máscara del lado `side`
        del hex. Cacheado por (terreno, lado, zoom)."""
        key = (neighbor, side, self.tile_size)
        cached = self._edge_overlays.get(key)
        if cached is None:
            assets = self.assets
            src = assets.terrain[neighbor]
            comp = pygame.Surface(src.get_size(), pygame.SRCALPHA)
            comp.blit(src, (0, 0))
            comp.blit(
                assets.hex_edge_masks[side],
                (0, 0),
                special_flags=pygame.BLEND_RGBA_MULT,
            )
            self._edge_overlays[key] = comp
            cached = comp
        return cached

    def _draw_vintage(
        self, surface: pygame.Surface, game: Game, *, atmosphere: bool = True
    ) -> None:
        """Capa de estilo "pergamino": contornos de tinta sobre los límites de
        terreno + textura de papel + viñeta. Se pinta sobre el terreno y antes
        de sitios/ejércitos, para que esos queden nítidos por encima."""
        self._draw_ink_contours(surface)
        world = self._world
        map_px_w, map_px_h = hex_map_pixel_size(
            world.width, world.height, self.tile_size
        )
        map_rect = pygame.Rect(
            self.origin[0],
            self.origin[1],
            math.ceil(map_px_w),
            math.ceil(map_px_h),
        ).clip(self.area)
        if map_rect.width <= 0 or map_rect.height <= 0:
            return
        prev_clip = surface.get_clip()
        surface.set_clip(map_rect)  # papel/viñeta solo sobre el mapa, no el margen
        paper = self._paper_overlay()
        if paper is not None:
            surface.blit(paper, self.area.topleft)
        surface.blit(self._vignette(), self.area.topleft)
        if atmosphere:
            surface.blit(mood_overlay(self.area.size), self.area.topleft)
        self._draw_chrome(surface, map_rect)
        surface.set_clip(prev_clip)

    def _draw_chrome(self, surface: pygame.Surface, map_rect: pygame.Rect) -> None:
        """Adornos cartográficos sobre el mapa: marco de tinta y rosa de los
        vientos (ambos reemplazables por arte propio vía theme/compass.png)."""
        if theme.MAP_FRAME:
            inset = max(3, self.tile_size // 12)
            pygame.draw.rect(
                surface, theme.BORDER_IRON, map_rect.inflate(-2 * inset, -2 * inset), 2
            )
            pygame.draw.rect(
                surface,
                theme.BORDER_BRONZE,
                map_rect.inflate(-2 * inset - 6, -2 * inset - 6),
                1,
            )
        if self._compass_src is not None:
            size = int(min(map_rect.width, map_rect.height) * theme.COMPASS_SIZE_FRAC)
            size = max(48, min(size, 220))
            compass = self._compass_cache.get(size)
            if compass is None:
                compass = pygame.transform.smoothscale(self._compass_src, (size, size))
                compass.fill((255, 255, 255, 145), special_flags=pygame.BLEND_RGBA_MULT)
                self._compass_cache[size] = compass
            margin = max(8, size // 6)
            pos = (map_rect.right - size - margin, map_rect.top + margin)
            surface.blit(compass, pos)

    def _draw_ink_contours(self, surface: pygame.Surface) -> None:
        alpha = int(255 * theme.INK_STRENGTH)
        if alpha <= 0 or not self._ink_segments:  # contornos apagados
            return
        width = max(1, self.tile_size // 32)
        if alpha >= 255:  # tinta plena: dibujar directo (sin overlay)
            for seg in self._ink_segments:
                points = [self.world_point(wx, wy) for wx, wy in seg]
                pygame.draw.lines(surface, theme.INK, False, points, width)
            return
        ox, oy = self.area.topleft
        overlay = self._ink_overlay()
        color = (*theme.INK, alpha)
        for seg in self._ink_segments:
            points = []
            for wx, wy in seg:
                px, py = self.world_point(wx, wy)
                points.append((px - ox, py - oy))
            pygame.draw.lines(overlay, color, False, points, width)
        surface.blit(overlay, self.area.topleft)

    def _ink_overlay(self) -> pygame.Surface:
        """Overlay transparente del tamaño del área para los contornos con
        opacidad parcial. Se reutiliza (limpiándolo) entre frames."""
        key = (self.area.width, self.area.height)
        surf = self._ink_overlay_cache.get(key)
        if surf is None:
            surf = pygame.Surface((self.area.width, self.area.height), pygame.SRCALPHA)
            self._ink_overlay_cache[key] = surf
        else:
            surf.fill((0, 0, 0, 0))
        return surf

    def _paper_overlay(self) -> pygame.Surface | None:
        """Textura de papel escalada al área, con su intensidad ya aplicada
        (alfa × PAPER_STRENGTH). Cacheada por tamaño de área."""
        if self._paper_src is None or theme.PAPER_STRENGTH <= 0:
            return None
        key = (self.area.width, self.area.height)
        cached = self._paper_cache.get(key)
        if cached is None:
            scaled = pygame.transform.smoothscale(
                self._paper_src, (self.area.width, self.area.height)
            ).convert_alpha()
            alpha = int(255 * theme.PAPER_STRENGTH)
            scaled.fill((255, 255, 255, alpha), special_flags=pygame.BLEND_RGBA_MULT)
            self._paper_cache[key] = scaled
            cached = scaled
        return cached

    def _vignette(self) -> pygame.Surface:
        """Oscurecimiento cálido de los bordes (scroll quemado), cacheado por
        tamaño de área. Anillos de borde con alfa creciente hacia el margen."""
        key = (self.area.width, self.area.height)
        cached = self._vignette_cache.get(key)
        if cached is not None:
            return cached
        w, h = self.area.width, self.area.height
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        margin = max(8, min(w, h) // 5)
        max_alpha = int(255 * theme.VIGNETTE_STRENGTH)
        for i in range(margin):
            alpha = int(max_alpha * (1 - i / margin) ** 2)
            if alpha <= 0:
                continue
            pygame.draw.rect(surf, (10, 10, 14, alpha), (i, i, w - 2 * i, h - 2 * i), 1)
        self._vignette_cache[key] = surf
        return surf

    def _ground_shadow(self, width: int, height: int) -> pygame.Surface:
        """Sombra elíptica suave bajo ejércitos y sitios (cacheada por tamaño)."""
        w = max(6, int(width))
        h = max(4, int(height))
        key = (w, h)
        cached = self._shadow_cache.get(key)
        if cached is None:
            surf = pygame.Surface((w, h), pygame.SRCALPHA)
            pygame.draw.ellipse(surf, (0, 0, 0, 72), pygame.Rect(0, 0, w, h))
            inner = pygame.Rect(w // 6, h // 5, max(2, w - w // 3), max(2, h - 2 * (h // 5)))
            pygame.draw.ellipse(surf, (0, 0, 0, 82), inner)
            self._shadow_cache[key] = surf
            cached = surf
        return cached

    def _draw_count_badge(
        self,
        surface: pygame.Surface,
        text_str: str,
        anchor: tuple[int, int],
        *,
        align: str = "bottomright",
        accent: tuple[int, int, int] = theme.BORDER_IRON,
    ) -> None:
        """Dibuja un número de tropas/reserva sobre una cápsula oscura nítida."""
        text = self.count_font.render(text_str, True, theme.TEXT)
        shadow = self.count_font.render(text_str, True, (0, 0, 0))
        pad_x = 4
        pad_y = 1
        bw = text.get_width() + pad_x * 2
        bh = text.get_height() + pad_y * 2
        pill = pygame.Rect(0, 0, bw, bh)
        if align == "topright":
            pill.topright = anchor
        else:
            pill.bottomright = anchor
        bg = pygame.Surface(pill.size, pygame.SRCALPHA)
        pygame.draw.rect(bg, (10, 11, 16, 218), bg.get_rect(), border_radius=4)
        surface.blit(bg, pill.topleft)
        pygame.draw.rect(surface, accent, pill, 1, border_radius=4)
        tx = pill.x + pad_x
        ty = pill.y + pad_y
        surface.blit(shadow, (tx + 1, ty + 1))
        surface.blit(text, (tx, ty))

    def _draw_sites(
        self,
        surface: pygame.Surface,
        game: Game,
        *,
        anim_time: float = 0.0,
        known: set[Coord] | None = None,
        atmosphere: bool = True,
    ) -> None:
        ts = self.tile_size
        shadow = self._ground_shadow(ts * 0.74, ts * 0.24)
        ox, oy = self.area.topleft
        vis_bounds = self.area.inflate(ts, ts)
        glow_overlay: pygame.Surface | None = None
        for kind, sites in (("fort", game.world.forts), ("town", game.world.towns)):
            icon = self.assets.icons[kind]
            for site in sites:
                if known is not None and site.position not in known:
                    continue
                center = self.tile_center(site.position)
                rect = self.tile_rect(site.position)
                surface.blit(
                    shadow,
                    shadow.get_rect(center=(center[0], center[1] + int(ts * 0.24))),
                )
                surface.blit(
                    icon,
                    icon.get_rect(center=(center[0], center[1] - int(ts * 0.04))),
                )
                if kind == "fort" and ts >= 20:
                    if glow_overlay is None:
                        glow_overlay = self._ambient_overlay()
                    sx, sy = site.position
                    flicker = brazier_flicker(sx, sy, anim_time)
                    halo_r = max(4, round(ts * 0.16 * flicker))
                    core_r = max(2, round(ts * 0.06))
                    brazier_pts = (
                        (center[0] - ox - round(ts * 0.16), center[1] - oy - round(ts * 0.15)),
                        (center[0] - ox + round(ts * 0.16), center[1] - oy - round(ts * 0.13)),
                    )
                    for bx, by in brazier_pts:
                        pygame.draw.circle(
                            glow_overlay,
                            (255, 162, 54, int(52 * flicker)),
                            (bx, by),
                            halo_r,
                        )
                        pygame.draw.circle(
                            glow_overlay,
                            (255, 224, 134, int(135 * flicker)),
                            (bx, by),
                            core_r,
                        )
                if atmosphere and ts >= 16 and vis_bounds.collidepoint(center):
                    sx, sy = site.position
                    if kind == "fort":
                        flicker = brazier_flicker(sx, sy, anim_time)
                        bloom_r = max(8, round(ts * 0.62 * (0.92 + 0.08 * flicker)))
                        draw_additive_glow(
                            surface,
                            (center[0], center[1] - int(ts * 0.12)),
                            bloom_r,
                            (255, 148, 52),
                            0.30 * flicker,
                        )
                    else:
                        hearth = 0.88 + 0.12 * math.sin(
                            anim_time * 2.1 + sx * 1.7 + sy * 2.3
                        )
                        bloom_r = max(7, round(ts * 0.48))
                        draw_additive_glow(
                            surface,
                            center,
                            bloom_r,
                            (248, 178, 86),
                            0.18 * hearth,
                        )
                pygame.draw.polygon(
                    surface,
                    theme.player_color(site.owner),
                    self.hex_poly(site.position, inset=1.5),
                    3,
                )
                if site.has_flag:
                    flag = self.assets.icons[theme.flag_icon(site.owner)]
                    fx, fy = flag_wave_offset(
                        site.position[0], site.position[1], anim_time
                    )
                    surface.blit(flag, (rect.x + 2 + round(fx), rect.y + 1 + round(fy)))
                if kind == "fort" and site.reserve_total > 0:
                    self._draw_count_badge(
                        surface,
                        str(site.reserve_total),
                        (rect.right - 2, rect.y + 2),
                        align="topright",
                        accent=theme.BORDER_BRONZE,
                    )
        if glow_overlay is not None:
            surface.blit(glow_overlay, self.area.topleft)

    def _draw_hover(
        self, surface: pygame.Surface, game: Game, hover_tile: Coord | None
    ) -> None:
        """Resalta suavemente el hexágono bajo el cursor para respuesta táctil."""
        if hover_tile is None or not game.world.in_bounds(hover_tile):
            return
        poly = self.hex_poly(hover_tile, inset=1.0)
        ox, oy = self.area.topleft
        local_poly = [(px - ox, py - oy) for px, py in poly]
        overlay = self._ambient_overlay()
        pygame.draw.polygon(overlay, (246, 216, 128, 28), local_poly)
        pygame.draw.polygon(overlay, (246, 216, 128, 128), local_poly, 2)
        surface.blit(overlay, self.area.topleft)

    def _draw_crosses(
        self,
        surface: pygame.Surface,
        game: Game,
        hide_new: bool = False,
        known: set[Coord] | None = None,
    ) -> None:
        """Las cruces se desvanecen con la edad hasta que el core las purga
        (turnos_cruz): opacidad plena el turno siguiente a la muerte y un
        quinto por turno desde ahí. Con `hide_new` se omiten las del último
        run_turn (died_turn == turn - 1)."""
        cross = self.assets.icons["cross"]
        lifetime = game.config["turnos_cruz"]
        for x, y, died_turn in game.crosses:
            if known is not None and (x, y) not in known:
                continue
            if hide_new and died_turn >= game.turn - 1:
                continue
            age = game.turn - died_turn
            opacity = max(0.0, min(1.0, (lifetime - age + 1) / lifetime))
            cross.set_alpha(round(255 * opacity))
            surface.blit(cross, cross.get_rect(center=self.tile_center((x, y))))
        cross.set_alpha(255)

    def _draw_paths(
        self,
        surface: pygame.Surface,
        game: Game,
        selected_id: int | None,
        pending_paths: dict[int, list[Coord]],
        *,
        viewer_id: int | None = None,
        vis: set[Coord] | None = None,
    ) -> None:
        use_fog = game.fog_of_war and viewer_id is not None
        # Órdenes de turnos anteriores todavía en curso.
        for army in game.armies:
            if army.path and army.id not in pending_paths:
                if (
                    use_fog
                    and viewer_id is not None
                    and not is_army_visible(game, viewer_id, army, vis)
                ):
                    continue
                self._draw_path(surface, army.position, army.path, theme.PATH_ONGOING)
        # Paths nuevos trazados este turno.
        for army_id, path in pending_paths.items():
            army = game.army_by_id(army_id)
            if army is None or not path:
                continue
            color = theme.PATH_PENDING if army_id == selected_id else theme.PATH_OTHERS
            self._draw_path(surface, army.position, path, color)

    def _draw_path_markers(
        self,
        surface: pygame.Surface,
        game: Game,
        selected_id: int | None,
        pending_paths: dict[int, list[Coord]],
        *,
        viewer_id: int | None = None,
        vis: set[Coord] | None = None,
    ) -> None:
        """Dibuja las insignias de fin de turno sobre rutas activas y pendientes
        (después de los ejércitos para que no queden tapadas en el blanco)."""
        use_fog = game.fog_of_war and viewer_id is not None
        for army in game.armies:
            if army.path and army.id not in pending_paths:
                if (
                    use_fog
                    and viewer_id is not None
                    and not is_army_visible(game, viewer_id, army, vis)
                ):
                    continue
                self._draw_turn_markers(
                    surface, army, army.path, game, active=army.id == selected_id
                )
        if selected_id is not None and selected_id in pending_paths:
            army = game.army_by_id(selected_id)
            path = pending_paths[selected_id]
            if army is not None and path:
                self._draw_turn_markers(surface, army, path, game, active=True)

    def _draw_turn_markers(
        self,
        surface: pygame.Surface,
        army: Army,
        path: list[Coord],
        game: Game,
        *,
        active: bool,
    ) -> None:
        """Pinta insignias compactas (`T1`, `T2`, …) en cada parada de fin de
        turno a lo largo de la ruta trazada."""
        markers = path_turn_markers(army, path, game.world, game.classes, game.config)
        if not markers:
            return
        ts = self.tile_size
        font_size = max(11, min(15, int(ts * 0.25)))
        badge_font = fonts.ui(font_size, bold=True)
        radius = max(9, min(13, int(ts * 0.21)))
        border = theme.GOLD_BRIGHT if active else theme.BORDER_BRONZE
        text_color = theme.GOLD_BRIGHT if active else theme.TEXT
        bg_color = (14, 15, 22) if active else (18, 19, 25)
        last_idx = len(markers) - 1

        for idx, (coord, turn_num) in enumerate(markers):
            cx, cy = self.tile_center(coord)
            # En el destino final se eleva sobre el borde superior del hex para
            # no tapar la punta de la flecha ni el sprite enemigo.
            if idx == last_idx:
                cy -= max(14, int(ts * 0.38))
            label = f"T{turn_num}" if ts >= 32 else str(turn_num)
            txt = badge_font.render(label, True, text_color)
            r = max(radius, txt.get_width() // 2 + 4)
            cy = max(self.area.top + r + 2, cy)
            pygame.draw.circle(surface, bg_color, (cx, cy), r)
            pygame.draw.circle(surface, border, (cx, cy), r, 2 if active else 1)
            surface.blit(txt, txt.get_rect(center=(cx, cy)))

    def _draw_path(
        self, surface: pygame.Surface, start: Coord, path: list[Coord], color
    ) -> None:
        """Trazo "a mano alzada" sobre el mapa: curva suave (esquinas
        redondeadas) rematada con una punta de flecha."""
        points = [self.tile_center(start)] + [self.tile_center(p) for p in path]
        curve = smooth_path(points)
        head = arrow_head(curve, max(6.0, self.tile_size * 0.4))
        if head:
            # el trazo termina en la base de la flecha, no debajo de ella
            curve = trim_tail(curve, max(6.0, self.tile_size * 0.4) * 0.7)
        width = max(2, self.tile_size // 14)
        if len(curve) >= 2:
            pygame.draw.lines(surface, color, False, curve, width)
        if head:
            pygame.draw.polygon(surface, color, head)

    def _draw_army(
        self,
        surface: pygame.Surface,
        game: Game,
        army: Army,
        *,
        selected: bool,
        anim_time: float = 0.0,
    ) -> None:
        dominant = max(army.composition, key=lambda c: army.composition[c])
        self.draw_army_at(
            surface,
            army.owner,
            dominant,
            army.total_troops,
            hex_world_pos(army.position),
            anim_time=anim_time,
            anim_seed=army.id,
            selected=selected,
            composition=army.composition,
            idle_bob=unit_idle_bob(army.id, anim_time),
            stance=army.stance,
        )

    def draw_tile_rings(
        self,
        surface: pygame.Surface,
        pos: Coord,
        rings: list[tuple[float, float]],
        color: tuple[int, int, int],
    ) -> None:
        """Anillos esfumados alrededor de un hex (señala el ejército inicial).

        `rings` son pares (radio en anchos de hex, opacidad 0..1), como los
        devuelve animation.spawn_highlight_rings.
        """
        if not rings:
            return
        ts = self.tile_size
        width = max(2, ts // 16)
        extent = int(max(radius for radius, _ in rings) * ts) + width + 1
        overlay = pygame.Surface((2 * extent, 2 * extent), pygame.SRCALPHA)
        for radius_tiles, opacity in rings:
            pygame.draw.circle(
                overlay,
                (*color, round(255 * opacity)),
                (extent, extent),
                round(radius_tiles * ts),
                width,
            )
        surface.blit(overlay, overlay.get_rect(center=self.tile_center(pos)))

    def draw_clash(
        self,
        surface: pygame.Surface,
        world_pos: tuple[float, float],
        intensity: float,
        *,
        atmosphere: bool = True,
    ) -> None:
        """Destello y tajos cruzados de acero en el punto de contacto de una
        batalla (fase de choque).

        `world_pos` está en espacio continuo de hexes (punto medio entre ambos
        bandos); `intensity` 0..1 modula tamaño, opacidad y longitud del tajo.
        """
        ts = self.tile_size
        center = self.world_point(world_pos[0], world_pos[1])
        radius = max(2, int(ts * (0.25 + 0.35 * intensity)))
        slash_reach = max(radius + 2, int(ts * (0.34 + 0.40 * intensity)))
        half = slash_reach + 3
        overlay = pygame.Surface((half * 2, half * 2), pygame.SRCALPHA)
        alpha = round(90 + 130 * intensity)
        pygame.draw.circle(
            overlay, (*theme.CLASH_FLASH, alpha), (half, half), radius
        )
        pygame.draw.circle(
            overlay,
            (*theme.CLASH_CORE, min(255, alpha + 60)),
            (half, half),
            max(2, radius // 2),
        )
        # Tajos cruzados de acero brillante modulados por intensidad.
        slash_alpha = max(0, min(255, round(130 + 125 * intensity)))
        slash_w = max(2, ts // 18)
        arm = max(4, round(slash_reach * (0.55 + 0.45 * intensity)))
        diag = round(arm * 0.74)
        steel = (242, 248, 255, slash_alpha)
        warm = (255, 224, 148, max(0, slash_alpha - 45))
        pygame.draw.line(
            overlay, warm, (half - diag, half - diag), (half + diag, half + diag), slash_w + 2
        )
        pygame.draw.line(
            overlay, warm, (half - diag, half + diag), (half + diag, half - diag), slash_w + 2
        )
        pygame.draw.line(
            overlay, steel, (half - diag, half - diag), (half + diag, half + diag), slash_w
        )
        pygame.draw.line(
            overlay, steel, (half - diag, half + diag), (half + diag, half - diag), slash_w
        )
        surface.blit(overlay, overlay.get_rect(center=center))
        if atmosphere:
            glow_r = max(10, int(ts * (0.55 + 0.50 * intensity)))
            draw_additive_glow(
                surface, center, glow_r, (255, 196, 84), 0.35 + 0.30 * intensity
            )

    def _draw_composition_bar(
        self,
        surface: pygame.Surface,
        composition: dict[str, int],
        cx: int,
        top_y: int,
        ts: int,
    ) -> None:
        """Micro-barra horizontal de 4 px con marco oscuro mostrando la
        proporción de clases del ejército."""
        total = sum(v for v in composition.values() if v > 0)
        if total <= 0:
            return
        bar_w = max(18, int(ts * 0.62))
        bar_h = 4
        left = cx - bar_w // 2
        frame = pygame.Rect(left - 1, top_y - 1, bar_w + 2, bar_h + 2)
        pygame.draw.rect(surface, (10, 11, 16), frame)
        ordered = [c for c in _CLASS_BAR_ORDER if composition.get(c, 0) > 0]
        ordered += [c for c in composition if c not in _CLASS_BAR_ORDER and composition[c] > 0]
        cursor = left
        right_end = left + bar_w
        for idx, cid in enumerate(ordered):
            count = composition[cid]
            if idx == len(ordered) - 1:
                seg_w = max(0, right_end - cursor)
            else:
                seg_w = max(1, round(bar_w * (count / total)))
                seg_w = min(seg_w, max(0, right_end - cursor))
            if seg_w <= 0:
                continue
            color = CLASS_BAR_COLORS.get(cid, (190, 190, 190))
            pygame.draw.rect(surface, color, pygame.Rect(cursor, top_y, seg_w, bar_h))
            cursor += seg_w

    def draw_army_at(
        self,
        surface: pygame.Surface,
        owner: int,
        class_id: str,
        troops: int,
        world_pos: tuple[float, float],
        *,
        moving: bool = False,
        anim_time: float = 0.0,
        anim_seed: int = 0,
        face_left: bool = False,
        selected: bool = False,
        composition: dict[str, int] | None = None,
        idle_bob: float = 0.0,
        stance: str = "normal",
    ) -> pygame.Rect:
        """Dibuja un ejército en `world_pos` (espacio continuo de hexes).

        Si la clase dominante tiene animación, usa la **pose** quieto y el
        **ciclo de caminata** mientras se mueve (`moving`, durante el recap de
        fin de turno); `anim_seed` desfasa el ciclo por ejército y `face_left`
        espeja el sprite cuando marcha hacia la izquierda.
        """
        ts = self.tile_size
        cx, cy = self.world_point(world_pos[0], world_pos[1])
        rect = pygame.Rect(cx - ts // 2, cy - ts // 2, ts, ts)
        shadow = self._ground_shadow(ts * 0.62, ts * 0.22)
        surface.blit(shadow, shadow.get_rect(center=(cx, cy + int(ts * 0.24))))
        sprite = self._army_sprite(class_id, moving, anim_time, anim_seed, face_left)
        bob_px = 0 if moving else round(idle_bob)
        sprite_pos = sprite.get_rect(center=(cx, cy - int(ts * 0.04) - bob_px))
        if stance == "ambush":
            prev_alpha = sprite.get_alpha()
            sprite.set_alpha(180)
            surface.blit(sprite, sprite_pos)
            sprite.set_alpha(prev_alpha)
        else:
            surface.blit(sprite, sprite_pos)

        # Marco hexagonal del color del dueño (y dorado si está seleccionado).
        frame_r = max(3.0, hex_radius(ts) * 0.86)
        frame_poly = [(round(x), round(y)) for x, y in hex_vertices(cx, cy, frame_r)]
        pygame.draw.polygon(surface, theme.player_color(owner), frame_poly, 2)
        if selected:
            sel_r = max(4.0, hex_radius(ts) - 1.5)
            sel_poly = [(round(x), round(y)) for x, y in hex_vertices(cx, cy, sel_r)]
            pygame.draw.polygon(surface, theme.SELECTION, sel_poly, 3)

        if stance != "normal":
            self._draw_stance_badge(surface, rect, stance, ts)

        self._draw_count_badge(
            surface,
            str(troops),
            (rect.right - 2, rect.bottom - 2),
            align="bottomright",
            accent=theme.GOLD_BRIGHT if selected else theme.player_color(owner),
        )
        if composition and ts >= 26:
            self._draw_composition_bar(surface, composition, cx, rect.bottom - 1, ts)
        return rect

    @staticmethod
    def _draw_stance_badge(
        surface: pygame.Surface, rect: pygame.Rect, stance: str, ts: int
    ) -> None:
        """Insignia de postura táctica en la esquina superior izquierda del hex."""
        r = max(6, min(11, int(ts * 0.20)))
        bx = rect.x + r + 2
        by = rect.y + r + 2
        if stance == "entrench":
            # Escudo de acero forjado.
            pts = [
                (bx - r + 1, by - r + 2),
                (bx + r - 1, by - r + 2),
                (bx + r - 1, by + 1),
                (bx, by + r),
                (bx - r + 1, by + 1),
            ]
            pygame.draw.polygon(surface, (112, 134, 162), pts)
            pygame.draw.polygon(surface, (218, 232, 246), pts, 2)
            pygame.draw.line(
                surface, (218, 232, 246), (bx, by - r + 4), (bx, by + r - 2), 1
            )
        elif stance == "forced_march":
            # Doble chevrón dorado (») sobre disco oscuro.
            pygame.draw.circle(surface, (22, 18, 12), (bx, by), r)
            pygame.draw.circle(surface, theme.GOLD_BRIGHT, (bx, by), r, 1)
            span = max(3, r // 2)
            for dx in (-span // 2 - 1, span // 2):
                pygame.draw.lines(
                    surface,
                    theme.GOLD_BRIGHT,
                    False,
                    [
                        (bx + dx - 2, by - span + 1),
                        (bx + dx + 2, by),
                        (bx + dx - 2, by + span - 1),
                    ],
                    2,
                )
        elif stance == "ambush":
            # Insignia verde-esmeralda de sigilo (ojo / capucha).
            pygame.draw.circle(surface, (12, 28, 26), (bx, by), r)
            pygame.draw.circle(surface, (72, 214, 172), (bx, by), r, 1)
            ew = max(4, r - 2)
            eh = max(3, r // 2)
            eye = [
                (bx - ew, by),
                (bx, by - eh),
                (bx + ew, by),
                (bx, by + eh),
            ]
            pygame.draw.polygon(surface, (96, 236, 192), eye, 1)
            pygame.draw.circle(surface, (96, 236, 192), (bx, by), max(1, r // 4))

    def _draw_combat_preview(
        self,
        surface: pygame.Surface,
        game: Game,
        preview: BattlePreview,
        target: Coord,
    ) -> None:
        """Insignia flotante de previsión de combate cerca del blanco enemigo."""
        tier_color = _PREVIEW_TIER_COLORS.get(preview.tier, theme.GOLD_BRIGHT)
        header_font = fonts.ui(16, bold=True)
        sub_font = fonts.ui(13, bold=False)

        header_text = f"{preview.label} (×{preview.ratio:.1f})"
        battle_cfg = game.config["batalla"]
        mods: list[str] = []
        if preview.defender_fort:
            mods.append(f"Fuerte ×{battle_cfg['bonus_defensa_fort']:.1f}")
        elif preview.defender_town:
            mods.append(f"Pueblo ×{battle_cfg['bonus_defensa_town']:.1f}")
        if preview.archers_ignore_fort:
            mods.append("Arqueros ignoran muralla")
        atk_t = _TERRAIN_LABELS.get(preview.attacker_terrain, preview.attacker_terrain)
        def_t = _TERRAIN_LABELS.get(preview.defender_terrain, preview.defender_terrain)
        if preview.attacker_terrain != preview.defender_terrain:
            mods.append(f"{atk_t} → {def_t}")
        elif not mods:
            mods.append(f"Terreno: {def_t}")
        sub_text = " · ".join(mods)

        hw, hh = header_font.size(header_text)
        sw, sh = sub_font.size(sub_text)
        pad_x = 12
        pad_y = 8
        box_w = max(hw, sw) + pad_x * 2 + 6
        box_h = hh + sh + pad_y * 2 + 3

        tx, ty = self.tile_center(target)
        ts = self.tile_size
        box = pygame.Rect(0, 0, box_w, box_h)
        box.midbottom = (tx, ty - max(18, int(ts * 0.62)))
        bounds = self.area.inflate(-16, -16)
        if box.top < bounds.top:
            box.midtop = (tx, ty + max(18, int(ts * 0.62)))
        box.clamp_ip(bounds)

        chrome.draw_panel(
            surface,
            box,
            border=tier_color,
            accent=theme.BORDER_BRONZE,
            radius=6,
            rivets=False,
        )
        accent_bar = pygame.Rect(box.x + 3, box.y + 6, 3, max(4, box.h - 12))
        pygame.draw.rect(surface, tier_color, accent_bar, border_radius=2)

        text_x = box.x + pad_x + 4
        chrome.draw_text_shadow(
            surface, header_text, header_font, (text_x, box.y + pad_y - 1), tier_color
        )
        chrome.draw_text_shadow(
            surface, sub_text, sub_font, (text_x, box.y + pad_y + hh + 2), theme.TEXT
        )

    def draw_vfx(self, surface: pygame.Surface, vfx: VfxSystem) -> None:
        """Dibuja las partículas y textos flotantes activos de `VfxSystem`."""
        if vfx.particles:
            overlay = self._vfx_overlay(surface.get_size())
            ring_span = max(20.0, self.tile_size * 0.78)
            for p in vfx.particles:
                alpha = p.alpha
                if alpha <= 0:
                    continue
                px, py = round(p.x), round(p.y)
                if p.kind == "ring":
                    rad = max(2, round(p.size + p.progress * ring_span))
                    width = max(1, round(3.0 - p.progress * 2.0))
                    pygame.draw.circle(overlay, (*p.color, alpha), (px, py), rad, width)
                elif p.kind == "spark":
                    tx = round(p.x - p.vx * 0.032)
                    ty = round(p.y - p.vy * 0.032)
                    pygame.draw.line(
                        overlay, (*p.color, alpha), (tx, ty), (px, py), max(1, round(p.size * 0.75))
                    )
                    pygame.draw.circle(
                        overlay, (*p.color, alpha), (px, py), max(1, round(p.size * 0.55))
                    )
                elif p.kind == "ember":
                    pygame.draw.circle(
                        overlay,
                        (*p.color, max(0, alpha // 2)),
                        (px, py),
                        max(2, round(p.size * 1.45)),
                    )
                    pygame.draw.circle(
                        overlay, (*p.color, alpha), (px, py), max(1, round(p.size * 0.75))
                    )
                else:  # "dust" | "smoke"
                    rad = max(2, round(p.size * (1.0 + 0.45 * p.progress)))
                    pygame.draw.circle(overlay, (*p.color, alpha), (px, py), rad)
            surface.blit(overlay, (0, 0))

        if vfx.texts:
            bold_font = fonts.ui(18, bold=True)
            reg_font = fonts.ui(18, bold=False)
            for txt in vfx.texts:
                alpha = txt.alpha
                if alpha <= 0:
                    continue
                font = bold_font if txt.bold else reg_font
                rendered = font.render(txt.text, True, txt.color)
                shadow = font.render(txt.text, True, (8, 6, 6))
                rendered.set_alpha(alpha)
                shadow.set_alpha(alpha)
                pos = (round(txt.x), round(txt.current_y))
                rect = rendered.get_rect(center=pos)
                rect.clamp_ip(self.area.inflate(-8, -8))
                surface.blit(shadow, (rect.x + 1, rect.y + 1))
                surface.blit(rendered, rect)

    def _army_sprite(
        self,
        class_id: str,
        moving: bool,
        anim_time: float,
        anim_seed: int,
        face_left: bool = False,
    ) -> pygame.Surface:
        """Sprite del ejército: pose/caminata si la clase anima, si no el estático."""
        if has_unit_animation(class_id):
            state = "walk" if moving else "idle"
            # Solo se espeja mientras marcha (quieto no tiene orientación).
            flip = face_left and moving
            frames = unit_frames(class_id, state, self.assets.unit_size, flip=flip)
            if frames:
                if state == "walk":
                    idx = loop_frame(anim_time, len(frames), phase=(anim_seed % 7) * 0.13)
                else:
                    idx = 0
                return frames[idx]
        return self.assets.units[class_id]
