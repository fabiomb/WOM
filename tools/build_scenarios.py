"""Generador determinista de los 4 escenarios oficiales de WOM.

Crea los archivos `.wom` en `data/scenarios/`:
  1. `01_paso_de_hierro.wom`          — El Paso de Hierro (24x16, 2P, Total)
  2. `02_bosque_de_sombras.wom`       — El Bosque de Sombras (26x18, 2P, Banderas, Niebla)
  3. `03_asedio_de_la_ciudadela.wom`  — El Asedio de la Ciudadela (24x16, 2P, Tiempo)
  4. `04_guerra_de_los_cuatro_clanes.wom` — La Guerra de los Cuatro Clanes (32x22, 4P FFA, Banderas, Niebla)

Uso (desde la raíz del repositorio):
    $env:PYTHONPATH='.' ; .venv\\Scripts\\python.exe tools\\build_scenarios.py
"""

from __future__ import annotations

import io
import sys
from collections import deque
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wom.core.army import AMBUSH_TERRAINS
from wom.core.game import Player
from wom.core.hexgrid import Coord, hex_disk, hex_neighbor, hex_neighbors
from wom.core.mapgen import _is_fully_connected
from wom.core.victory import VictoryMode
from wom.core.worldmap import (
    BRIDGE_AXIS,
    BRIDGE_TERRAINS,
    NEUTRAL,
    Fort,
    Terrain,
    Town,
    WorldMap,
)
from wom.persistence.scenario import (
    BUNDLED_SCENARIOS_DIR,
    ScenarioDoc,
    build_game,
    save_scenario,
)

ASSETS_DIR = ROOT / "data" / "assets"
PORTRAITS_DIR = ASSETS_DIR / "portraits"
BANNER_SIZE = (480, 300)
AUTHOR = "WOM Oficial"


# --- helpers de construcción y validación de mapas --------------------------


def _blank_world(width: int, height: int) -> WorldMap:
    return WorldMap(
        width=width,
        height=height,
        tiles=[[Terrain.PLAINS] * width for _ in range(height)],
    )


def _paint_coords(
    world: WorldMap, coords: list[Coord] | set[Coord], terrain: Terrain
) -> None:
    for x, y in coords:
        if world.in_bounds((x, y)):
            world.tiles[y][x] = terrain


def _paint_rect(
    world: WorldMap, x0: int, y0: int, x1: int, y1: int, terrain: Terrain
) -> None:
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            if world.in_bounds((x, y)):
                world.tiles[y][x] = terrain


def _paint_disk(world: WorldMap, center: Coord, radius: int, terrain: Terrain) -> None:
    for pos in hex_disk(center, radius):
        if world.in_bounds(pos):
            world.tiles[pos[1]][pos[0]] = terrain


def _paint_coastal_marshes(world: WorldMap, candidates: list[Coord]) -> None:
    """Pinta pantano solo en candidatos que sean pradera/bosque ralo junto al agua."""
    for pos in candidates:
        if not world.in_bounds(pos):
            continue
        if world.terrain_at(pos) in (Terrain.WATER, *BRIDGE_TERRAINS):
            continue
        if any(
            world.in_bounds(nb) and world.terrain_at(nb) is Terrain.WATER
            for nb in hex_neighbors(pos)
        ):
            world.tiles[pos[1]][pos[0]] = Terrain.MARSH


def _clear_site_tiles(world: WorldMap) -> None:
    """Asegura que cada fuerte y pueblo se asiente sobre pradera."""
    for fort in world.forts:
        x, y = fort.position
        world.tiles[y][x] = Terrain.PLAINS
    for town in world.towns:
        x, y = town.position
        world.tiles[y][x] = Terrain.PLAINS


def _validate_scenario(doc: ScenarioDoc, name: str) -> None:
    """Verifica conectividad total, puentes válidos, cero pantanos huérfanos y tropas."""
    world = doc.world
    assert world.forts, f"{name}: sin fuertes"
    assert _is_fully_connected(world), f"{name}: el mapa no está conectado"

    # Todos los puentes deben conectar tierra transitable (no agua, no puente)
    # en ambos extremos de su eje, con paso válido en cada vecino inmediato.
    for y in range(world.height):
        for x in range(world.width):
            pos = (x, y)
            tile = world.terrain_at(pos)
            if tile in BRIDGE_TERRAINS:
                d1, d2 = BRIDGE_AXIS[tile]
                for direction in (d1, d2):
                    nb = hex_neighbor(pos, direction)
                    assert world.in_bounds(nb), f"{name}: puente {pos} da fuera del mapa hacia {direction}"
                    assert world.can_step(pos, nb), f"{name}: puente {pos} bloqueado hacia {direction} ({nb})"
                    cur = nb
                    while world.in_bounds(cur) and world.terrain_at(cur) is tile:
                        cur = hex_neighbor(cur, direction)
                    assert world.in_bounds(cur), f"{name}: puente {pos} no llega a tierra hacia {direction}"
                    end_tile = world.terrain_at(cur)
                    assert end_tile is not Terrain.WATER and end_tile not in BRIDGE_TERRAINS, (
                        f"{name}: puente {pos} termina en {end_tile} en {cur} hacia {direction}"
                    )
            elif tile is Terrain.MARSH:
                has_water = any(
                    world.in_bounds(nb) and world.terrain_at(nb) is Terrain.WATER
                    for nb in hex_neighbors(pos)
                )
                assert has_water, f"{name}: pantano huérfano en {pos} (sin agua adyacente)"

    # Alcanzabilidad completa desde el primer fuerte hacia sitios y ejércitos.
    start = world.forts[0].position
    seen = {start}
    queue = deque([start])
    while queue:
        cur = queue.popleft()
        for nb in world.neighbors(cur):
            if nb not in seen:
                seen.add(nb)
                queue.append(nb)

    occupied_armies: set[Coord] = set()
    for spec in doc.army_specs:
        pos = tuple(spec["position"])
        assert world.in_bounds(pos), f"{name}: ejército fuera de límites en {pos}"
        assert world.is_passable(pos), f"{name}: ejército en agua {pos}"
        assert pos in seen, f"{name}: ejército aislado en {pos}"
        assert pos not in occupied_armies, f"{name}: dos ejércitos en {pos}"
        occupied_armies.add(pos)
        total = sum(spec["composition"].values())
        assert 1 <= total <= 100, f"{name}: tamaño de ejército inválido ({total}) en {pos}"
        if spec.get("stance") == "ambush":
            assert world.terrain_at(pos).value in AMBUSH_TERRAINS, (
                f"{name}: emboscada en terreno inválido {world.terrain_at(pos)} en {pos}"
            )
            assert world.fort_at(pos) is None and world.town_at(pos) is None, (
                f"{name}: emboscada sobre sitio en {pos}"
            )

    # Verificar que instancia una partida jugable y mantiene las posturas.
    game = build_game(doc)
    assert len(game.armies) == len(doc.army_specs)
    for spec in doc.army_specs:
        army = game.army_at(tuple(spec["position"]))
        assert army is not None
        expected_stance = spec.get("stance", "normal")
        assert army.stance == expected_stance, (
            f"{name}: postura esperada {expected_stance}, obtenida {army.stance} en {army.position}"
        )


# --- composición de ilustraciones 480x300 (Pillow) --------------------------


def _load_rgb(path: Path) -> Image.Image:
    return Image.open(path).convert("RGB")


def _crop_fit(img: Image.Image, box_frac: tuple[float, float, float, float]) -> Image.Image:
    w, h = img.size
    x0, y0, x1, y1 = box_frac
    crop = img.crop((int(w * x0), int(h * y0), int(w * x1), int(h * y1)))
    return ImageOps.fit(crop, BANNER_SIZE, method=Image.Resampling.LANCZOS)


def _apply_tint_and_vignette(
    img: Image.Image,
    tint_rgb: tuple[int, int, int],
    tint_strength: float,
    contrast: float = 1.08,
    brightness: float = 0.88,
) -> Image.Image:
    w, h = img.size
    tinted = Image.blend(img, Image.new("RGB", (w, h), tint_rgb), tint_strength)
    tinted = ImageEnhance.Contrast(tinted).enhance(contrast)
    tinted = ImageEnhance.Brightness(tinted).enhance(brightness)

    # Viñeta radial suave: esquinas oscuras (42) hacia centro luminoso (255).
    vig = Image.new("L", (w, h), 42)
    vdraw = ImageDraw.Draw(vig)
    steps = 28
    for i in range(steps):
        t = i / (steps - 1)  # 0 (exterior) -> 1 (centro)
        inset_x = int(t * w * 0.40) - 18
        inset_y = int(t * h * 0.40) - 14
        val = int(52 + 203 * (t ** 0.7))
        vdraw.ellipse(
            (inset_x, inset_y, w - inset_x, h - inset_y),
            fill=val,
        )
    vig = vig.filter(ImageFilter.GaussianBlur(radius=22))
    base_dark = Image.new("RGB", (w, h), (10, 9, 12))
    out = Image.composite(tinted, base_dark, vig)
    # Sombra suave en la franja inferior para profundidad
    grad = Image.new("L", (w, h), 0)
    gdraw = ImageDraw.Draw(grad)
    for y in range(int(h * 0.65), h):
        alpha = int(105 * ((y - h * 0.65) / (h * 0.35)) ** 1.4)
        gdraw.line([(0, y), (w, y)], fill=alpha)
    out = Image.composite(Image.new("RGB", (w, h), (8, 7, 10)), out, grad)
    return out


def _portrait_image(portrait_key: str) -> Image.Image:
    """Retrato pictórico dark fantasy por clan/unidad."""
    if portrait_key == "swamp_warrior":
        # Recorte pictórico del guerrero salvaje en victory.png (sin texto superior)
        src = _load_rgb(ASSETS_DIR / "victory.png")
        w, h = src.size
        crop = src.crop((int(w * 0.21), int(h * 0.14), int(w * 0.41), int(h * 0.34)))
        crop = Image.blend(crop, Image.new("RGB", crop.size, (32, 56, 38)), 0.28)
        return ImageEnhance.Brightness(crop).enhance(1.18)
    return _load_rgb(PORTRAITS_DIR / portrait_key)


def _paste_medallion(
    canvas: Image.Image,
    portrait_name: str,
    center: tuple[int, int],
    diameter: int,
    rim_color: tuple[int, int, int],
) -> None:
    """Incrusta un retrato circular con aro metálico y sombra sutil."""
    portrait = ImageOps.fit(
        _portrait_image(portrait_name),
        (diameter, diameter),
        method=Image.Resampling.LANCZOS,
    )
    portrait = ImageEnhance.Contrast(portrait).enhance(1.1)

    cx, cy = center
    r = diameter // 2

    # Sombra suave detrás del medallón
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    sdraw.ellipse((cx - r - 5, cy - r - 3, cx + r + 7, cy + r + 9), fill=(0, 0, 0, 150))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=4))
    blended = Image.alpha_composite(canvas.convert("RGBA"), shadow)
    canvas.paste(blended.convert("RGB"))

    # Máscara circular con antialiasing 2x
    mask_hi = Image.new("L", (diameter * 2, diameter * 2), 0)
    ImageDraw.Draw(mask_hi).ellipse(
        (2, 2, diameter * 2 - 3, diameter * 2 - 3), fill=255
    )
    mask = mask_hi.resize((diameter, diameter), Image.Resampling.LANCZOS)
    canvas.paste(portrait, (cx - r, cy - r), mask)

    # Aro exterior de hierro + aro interior del color del clan/bronce
    draw = ImageDraw.Draw(canvas)
    draw.ellipse((cx - r - 3, cy - r - 3, cx + r + 3, cy + r + 3), outline=(24, 22, 26), width=3)
    draw.ellipse((cx - r - 1, cy - r - 1, cx + r + 1, cy + r + 1), outline=rim_color, width=3)
    draw.ellipse((cx - r + 2, cy - r + 2, cx + r - 2, cy + r - 2), outline=(218, 186, 118), width=1)


def _draw_forged_frame(canvas: Image.Image, accent: tuple[int, int, int]) -> None:
    """Marco forjado estilo WOM (hierro exterior, bronce/oro interior y remaches)."""
    w, h = canvas.size
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, w - 1, h - 1), outline=(18, 16, 20), width=4)
    draw.rectangle((4, 4, w - 5, h - 5), outline=(112, 86, 48), width=2)
    draw.rectangle((7, 7, w - 8, h - 8), outline=accent, width=1)
    # Remaches/diamantes en las cuatro esquinas
    for rx, ry in ((12, 12), (w - 13, 12), (12, h - 13), (w - 13, h - 13)):
        draw.polygon(
            [(rx, ry - 4), (rx + 4, ry), (rx, ry + 4), (rx - 4, ry)],
            fill=(212, 178, 108),
            outline=(38, 28, 18),
        )


def _encode_png(canvas: Image.Image) -> bytes:
    """Codifica el banner a PNG RGB de 24 bits (compatible con smoothscale)."""
    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _make_banner_paso_de_hierro() -> bytes:
    bg = _crop_fit(_load_rgb(ASSETS_DIR / "fondo-batalla-terreno.png"), (0.04, 0.04, 0.96, 0.94))
    canvas = _apply_tint_and_vignette(bg, (32, 34, 48), 0.22, contrast=1.14, brightness=0.90)
    _paste_medallion(canvas, "soldado.png", (128, 152), 114, (112, 158, 212))
    _paste_medallion(canvas, "caballero.png", (352, 152), 114, (198, 66, 60))
    # Espadas cruzadas estilizadas / rombo central de choque
    draw = ImageDraw.Draw(canvas)
    draw.line([(216, 128), (264, 176)], fill=(214, 184, 120), width=4)
    draw.line([(264, 128), (216, 176)], fill=(214, 184, 120), width=4)
    draw.polygon(
        [(240, 140), (252, 152), (240, 164), (228, 152)],
        fill=(150, 42, 38),
        outline=(228, 198, 132),
    )
    _draw_forged_frame(canvas, (176, 142, 84))
    return _encode_png(canvas)


def _make_banner_bosque_de_sombras() -> bytes:
    bg = _crop_fit(_load_rgb(ASSETS_DIR / "defeat.png"), (0.02, 0.08, 0.98, 0.78))
    canvas = _apply_tint_and_vignette(bg, (16, 48, 36), 0.36, contrast=1.12, brightness=0.88)
    # Bruma difusa en la base del bosque
    fog = Image.new("RGBA", BANNER_SIZE, (0, 0, 0, 0))
    fdraw = ImageDraw.Draw(fog)
    fdraw.ellipse((40, 195, 440, 325), fill=(158, 194, 176, 56))
    fog = fog.filter(ImageFilter.GaussianBlur(radius=24))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), fog).convert("RGB")
    _paste_medallion(canvas, "arquero.png", (134, 150), 112, (78, 172, 108))
    _paste_medallion(canvas, "swamp_warrior", (346, 150), 112, (168, 152, 74))
    _draw_forged_frame(canvas, (94, 146, 102))
    return _encode_png(canvas)


def _make_banner_asedio_ciudadela() -> bytes:
    bg = _crop_fit(_load_rgb(ASSETS_DIR / "fondo-batalla-fuerte.png"), (0.12, 0.04, 0.98, 0.94))
    canvas = _apply_tint_and_vignette(bg, (72, 24, 20), 0.22, contrast=1.15, brightness=0.92)
    _paste_medallion(canvas, "soldado.png", (240, 138), 110, (214, 176, 98))
    _paste_medallion(canvas, "caballero.png", (100, 176), 86, (196, 58, 52))
    _paste_medallion(canvas, "caballero.png", (380, 176), 86, (196, 58, 52))
    _draw_forged_frame(canvas, (196, 92, 62))
    return _encode_png(canvas)


def _make_banner_cuatro_clanes() -> bytes:
    bg = _crop_fit(_load_rgb(ASSETS_DIR / "victory.png"), (0.04, 0.08, 0.96, 0.78))
    canvas = _apply_tint_and_vignette(bg, (42, 30, 22), 0.24, contrast=1.14, brightness=0.88)
    # Cuatro medallones en arco con los colores de los 4 clanes
    _paste_medallion(canvas, "soldado.png", (84, 168), 88, (186, 62, 58))
    _paste_medallion(canvas, "caballero.png", (188, 136), 92, (74, 132, 206))
    _paste_medallion(canvas, "arquero.png", (292, 136), 92, (76, 166, 98))
    _paste_medallion(canvas, "swamp_warrior", (396, 168), 88, (212, 176, 70))
    _draw_forged_frame(canvas, (206, 170, 92))
    return _encode_png(canvas)


# --- 1. El Paso de Hierro (24x16, 2P, Total) --------------------------------


def build_paso_de_hierro() -> ScenarioDoc:
    world = _blank_world(24, 16)

    # Cordillera central de obsidiana (norte, centro y sur) dejando dos pasos.
    spine_mountains: list[Coord] = [
        # Tramo norte (y=0..2)
        (10, 0), (11, 0), (12, 0),
        (10, 1), (11, 1), (12, 1),
        (11, 2), (12, 2),
        # Macizo central (y=6..9)
        (10, 6), (11, 6), (12, 6),
        (10, 7), (11, 7), (12, 7),
        (10, 8), (11, 8), (12, 8),
        (10, 9), (11, 9),
        # Tramo sur (y=13..15)
        (10, 13), (11, 13), (12, 13),
        (10, 14), (11, 14), (12, 14),
        (10, 15), (11, 15), (12, 15),
    ]
    _paint_coords(world, spine_mountains, Terrain.MOUNTAIN)

    # Colinas (MOUNTAIN_LIGHT) en los dos pasos fortificados y estribaciones.
    foothills: list[Coord] = [
        # Paso Norte (alrededor del fuerte en (11, 4))
        (10, 3), (11, 3), (12, 3),
        (10, 4), (12, 4),
        (10, 5), (11, 5), (12, 5),
        # Paso Sur (alrededor del fuerte en (11, 11))
        (10, 10), (11, 10), (12, 10),
        (10, 11), (12, 11),
        (10, 12), (11, 12), (12, 12),
        # Estribaciones externas
        (9, 1), (9, 7), (9, 8), (9, 14),
        (13, 2), (13, 6), (13, 7), (13, 13),
    ]
    _paint_coords(world, foothills, Terrain.MOUNTAIN_LIGHT)

    # Río Negro en el flanco oriental de la cordillera (x=15..16), con un
    # meandro horizontal en y=11 para cruzarlo con BRIDGE_NE.
    river: list[Coord] = [
        (15, 0), (15, 1), (15, 2), (15, 3),
        (15, 4),  # aquí va BRIDGE_H: (14,4) <-> (15,4) <-> (16,4)
        (15, 5), (15, 6), (15, 7), (15, 8), (15, 9), (15, 10),
        # Meandro en y=11 (impar): (14,11) agua, (15,11) BRIDGE_NE, (16,11) agua
        # En fila impar 11: ne=(16,10) tierra, sw=(15,12) tierra.
        (14, 11), (15, 11), (16, 11),
        (16, 12), (16, 13), (16, 14), (16, 15),
    ]
    _paint_coords(world, river, Terrain.WATER)
    world.tiles[4][15] = Terrain.BRIDGE_H
    world.tiles[11][15] = Terrain.BRIDGE_NE

    # Bosques y claros tácticos en ambos valles.
    _paint_coords(
        world,
        [
            (4, 2), (5, 2), (5, 3), (6, 2),
            (5, 9), (6, 9), (6, 10), (5, 10),
            (18, 2), (19, 2), (19, 3),
            (18, 8), (19, 8), (19, 9),
        ],
        Terrain.FOREST,
    )
    _paint_coords(
        world,
        [
            (4, 3), (6, 3), (7, 2),
            (5, 8), (7, 9), (7, 10),
            (18, 3), (20, 2),
            (18, 9), (20, 9),
        ],
        Terrain.FOREST_LIGHT,
    )
    # Pequeñas zonas pantanosas pegadas a las curvas del río.
    _paint_coastal_marshes(
        world,
        [(14, 2), (14, 7), (14, 8), (16, 6), (16, 7), (15, 14)],
    )

    world.forts = [
        Fort(
            position=(3, 8),
            owner=0,
            has_flag=True,
            reserve={"soldado": 15, "arquero": 10, "partisano": 5},
        ),
        Fort(
            position=(20, 7),
            owner=1,
            has_flag=True,
            reserve={"caballero": 12, "soldado": 12, "arquero": 6},
        ),
        Fort(position=(11, 4), owner=NEUTRAL, has_flag=True),
        Fort(position=(11, 11), owner=NEUTRAL, has_flag=True),
    ]
    world.towns = [
        Town(position=(2, 4), owner=0),
        Town(position=(4, 12), owner=0),
        Town(position=(21, 3), owner=1),
        Town(position=(19, 12), owner=1),
        Town(position=(7, 5), owner=NEUTRAL),
        Town(position=(8, 12), owner=NEUTRAL),
        Town(position=(17, 5), owner=NEUTRAL),
        Town(position=(18, 13), owner=NEUTRAL),
    ]
    _clear_site_tiles(world)

    players = [
        Player(0, "Jugador", is_ai=False, faction="guardia_hierro"),
        Player(1, "Horda Carmesí", is_ai=True, ai_level="medio", faction="horda_carmesi"),
    ]
    army_specs = [
        {
            "owner": 0,
            "position": [3, 8],
            "composition": {"soldado": 35, "arquero": 15, "caballero": 10, "partisano": 10},
        },
        {
            "owner": 0,
            "position": [6, 4],
            "composition": {"soldado": 20, "arquero": 10, "partisano": 10},
        },
        {
            "owner": 1,
            "position": [20, 7],
            "composition": {"caballero": 25, "soldado": 25, "arquero": 10, "partisano": 10},
        },
        {
            "owner": 1,
            "position": [18, 10],
            "composition": {"caballero": 20, "soldado": 10, "arquero": 10},
        },
    ]

    return ScenarioDoc(
        world=world,
        players=players,
        army_specs=army_specs,
        title="El Paso de Hierro",
        description=(
            "La cordillera de obsidiana divide los valles del acero y la sangre. "
            "Dos pasos montañosos y dos puentes sobre el río negro son la única senda hacia el bastión enemigo. "
            "Sostené las forjas y quebrá a la Horda Carmesí."
        ),
        victory_mode=VictoryMode.TOTAL,
        ai_level="medio",
        author=AUTHOR,
        image_bytes=_make_banner_paso_de_hierro(),
        fog_of_war=False,
    )


# --- 2. El Bosque de Sombras (26x18, 2P, Banderas, Niebla de Guerra) --------


def build_bosque_de_sombras() -> ScenarioDoc:
    world = _blank_world(26, 18)

    # Bosques densos en toda la comarca con claros (forest-less) y senderos.
    forest_centers = [
        ((5, 3), 2),
        ((9, 2), 1),
        ((6, 9), 2),
        ((8, 14), 2),
        ((12, 4), 1),
        ((17, 3), 2),
        ((18, 9), 2),
        ((20, 14), 1),
        ((15, 7), 1),
    ]
    for center, rad in forest_centers:
        _paint_disk(world, center, rad, Terrain.FOREST)

    # Claros de bosque ralo bordeando la espesura.
    light_woods: list[Coord] = [
        (3, 5), (4, 6), (5, 6), (6, 6), (7, 6), (8, 6),
        (7, 3), (8, 4), (9, 5), (10, 6), (11, 7),
        (5, 12), (6, 12), (7, 11), (9, 11), (10, 12),
        (16, 5), (17, 6), (19, 6), (20, 7),
        (16, 11), (17, 12), (18, 12), (19, 11),
        (14, 15), (15, 15), (16, 15),
    ]
    _paint_coords(world, light_woods, Terrain.FOREST_LIGHT)

    # Afloramientos rocosos para arqueros en los bordes norte y sur.
    _paint_coords(
        world,
        [(11, 1), (12, 1), (13, 1), (3, 16), (4, 16), (22, 16), (23, 16)],
        Terrain.MOUNTAIN_LIGHT,
    )
    _paint_coords(world, [(12, 0), (13, 0)], Terrain.MOUNTAIN)

    # Río Gris serpenteante de norte a sur (x=14 -> x=11) con lagunas y 3 puentes.
    river_and_ponds: list[Coord] = [
        (14, 0), (14, 1), (14, 2), (14, 3),
        (14, 4),  # puente norte BRIDGE_H: (13,4) <-> (14,4) <-> (15,4)
        (14, 5), (14, 6), (13, 6), (13, 7), (13, 8),
        # Tramo central en y=9 (impar): (13,9) agua, (14,9) BRIDGE_NE -> ne=(15,8) tierra, sw=(14,10) tierra
        (13, 9), (14, 9), (15, 9),
        (13, 10), (12, 10), (12, 11), (12, 12),
        # Laguna sur junto al río
        (11, 12), (11, 13), (12, 13),
        (11, 14),  # puente sur BRIDGE_H: (10,14) <-> (11,14) <-> (12,14)
        (11, 15), (11, 16), (11, 17),
        # Charca oriental de los Hijos del Pantano
        (19, 12), (20, 12), (20, 13),
    ]
    _paint_coords(world, river_and_ponds, Terrain.WATER)
    # Asegurar tierras de apoyo en los extremos de los puentes.
    world.tiles[4][13] = Terrain.FOREST_LIGHT
    world.tiles[4][15] = Terrain.FOREST_LIGHT
    world.tiles[4][14] = Terrain.BRIDGE_H

    world.tiles[8][15] = Terrain.FOREST_LIGHT
    world.tiles[10][14] = Terrain.PLAINS
    world.tiles[9][14] = Terrain.BRIDGE_NE

    world.tiles[14][10] = Terrain.FOREST_LIGHT
    world.tiles[14][12] = Terrain.PLAINS
    world.tiles[14][11] = Terrain.BRIDGE_H

    # Pantanos costeros pegados al Río Gris y la charca oriental.
    _paint_coastal_marshes(
        world,
        [
            (15, 2), (15, 3), (13, 2), (15, 5), (15, 6), (14, 7), (14, 8),
            (12, 8), (12, 9), (11, 10), (11, 11), (13, 11), (13, 12),
            (10, 12), (10, 13), (12, 15), (10, 15), (10, 16),
            (18, 12), (19, 11), (20, 11), (21, 12), (21, 13), (19, 13), (19, 14),
        ],
    )

    # Posición de emboscada garantizada en bosque denso junto al cruce central.
    world.tiles[7][16] = Terrain.FOREST

    world.forts = [
        Fort(
            position=(3, 9),
            owner=0,
            has_flag=True,
            reserve={"arquero": 15, "partisano": 15},
        ),
        Fort(
            position=(22, 8),
            owner=1,
            has_flag=True,
            reserve={"partisano": 20, "soldado": 10},
        ),
        Fort(position=(10, 5), owner=NEUTRAL, has_flag=True),
        Fort(position=(15, 13), owner=NEUTRAL, has_flag=True),
    ]
    world.towns = [
        Town(position=(2, 4), owner=0),
        Town(position=(4, 14), owner=0),
        Town(position=(23, 3), owner=1),
        Town(position=(21, 14), owner=1),
        Town(position=(11, 9), owner=NEUTRAL, has_flag=True),
        Town(position=(7, 13), owner=NEUTRAL),
        Town(position=(18, 5), owner=NEUTRAL),
    ]
    _clear_site_tiles(world)

    players = [
        Player(0, "Jugador", is_ai=False, faction="cazadores_sombra"),
        Player(1, "Hijos del Pantano", is_ai=True, ai_level="medio", faction="hijos_pantano"),
    ]
    army_specs = [
        {
            "owner": 0,
            "position": [3, 9],
            "composition": {"arquero": 25, "partisano": 25, "soldado": 15},
        },
        {
            "owner": 0,
            "position": [6, 6],
            "composition": {"arquero": 15, "partisano": 20},
        },
        {
            "owner": 1,
            "position": [22, 8],
            "composition": {"partisano": 30, "soldado": 20, "arquero": 15},
        },
        {
            "owner": 1,
            "position": [16, 7],
            "composition": {"partisano": 25, "arquero": 10},
            "stance": "ambush",
        },
    ]

    return ScenarioDoc(
        world=world,
        players=players,
        army_specs=army_specs,
        title="El Bosque de Sombras",
        description=(
            "La bruma envuelve el bosque ancestral y los pantanos del río gris. "
            "Los Hijos del Pantano acechan emboscados entre la espesura. "
            "Capturá las banderas sagradas antes de caer en sus trampas."
        ),
        victory_mode=VictoryMode.FLAGS,
        ai_level="medio",
        author=AUTHOR,
        image_bytes=_make_banner_bosque_de_sombras(),
        fog_of_war=True,
    )


# --- 3. El Asedio de la Ciudadela (24x16, 2P, Tiempo, Defensa Asimétrica) ---


def build_asedio_de_la_ciudadela() -> ScenarioDoc:
    world = _blank_world(24, 16)

    # Anillo fluvial alrededor de la isla de la ciudadela (centro en (11..12, 7..8)).
    # Borde superior y=3, inferior y=12, izquierdo x=7, derecho x=16.
    moat: list[Coord] = [
        # Arco norte (y=3)
        (8, 3), (9, 3), (10, 3), (11, 3), (12, 3), (13, 3), (14, 3), (15, 3),
        # Flanco oeste (x=7, y=4..11)
        (7, 4), (7, 5), (7, 6), (7, 7), (7, 8), (7, 9), (7, 10), (7, 11),
        # Flanco este (x=16, y=4..11)
        (16, 4), (16, 5), (16, 6), (16, 7), (16, 8), (16, 9), (16, 10), (16, 11),
        # Arco sur (y=12)
        (8, 12), (9, 12), (10, 12), (11, 12), (12, 12), (13, 12), (14, 12), (15, 12),
        # Cierre diagonal en las 4 esquinas para que no haya pasos diagonales sin puente
        # En hex odd-r: (7,4) even has nw=(6,3), ne=(7,3); (8,3) odd has sw=(8,4), w=(7,3) -> (7,3) cierra NW!
        (7, 3), (16, 3), (7, 12), (16, 12),
    ]
    _paint_coords(world, moat, Terrain.WATER)

    # 3 puentes estratégicos de acceso a la isla:
    # - Oeste: BRIDGE_H en (7, 8) -> conecta (6,8) con (8,8)
    # - Este:  BRIDGE_H en (16, 7) -> conecta (15,7) con (17,7)
    # - Sur:   BRIDGE_NE en (12, 12) (fila par 12 -> ne=(12,11) isla, sw=(11,13) orilla sur)
    world.tiles[8][7] = Terrain.BRIDGE_H
    world.tiles[7][16] = Terrain.BRIDGE_H
    world.tiles[12][12] = Terrain.BRIDGE_NE

    # Colinas defensivas dentro de la isla cubriendo las cabeceras de puente.
    _paint_coords(
        world,
        [(9, 7), (9, 9), (14, 6), (14, 8), (11, 10), (13, 10), (11, 5), (12, 5)],
        Terrain.MOUNTAIN_LIGHT,
    )

    # Terreno exterior: montes al norte, bosques en las esquinas y pantanos en las curvas del foso.
    _paint_coords(
        world,
        [(10, 0), (11, 0), (12, 0), (13, 0), (11, 1), (12, 1)],
        Terrain.MOUNTAIN,
    )
    _paint_coords(
        world,
        [(9, 1), (10, 1), (13, 1), (14, 1), (5, 1), (18, 1)],
        Terrain.MOUNTAIN_LIGHT,
    )
    _paint_coords(
        world,
        [(2, 2), (3, 2), (2, 13), (3, 13), (4, 14), (20, 2), (21, 2), (21, 13), (20, 14)],
        Terrain.FOREST,
    )
    _paint_coords(
        world,
        [(4, 2), (4, 13), (5, 13), (19, 2), (19, 13), (18, 13)],
        Terrain.FOREST_LIGHT,
    )
    _paint_coastal_marshes(
        world,
        [(6, 4), (6, 5), (6, 11), (17, 4), (17, 10), (17, 11), (9, 13), (14, 13)],
    )

    world.forts = [
        Fort(
            position=(12, 7),
            owner=0,
            has_flag=True,
            reserve={"soldado": 25, "arquero": 20, "caballero": 10},
        ),
        Fort(
            position=(2, 7),
            owner=1,
            has_flag=True,
            reserve={"caballero": 15, "soldado": 15, "arquero": 10},
        ),
        Fort(
            position=(21, 8),
            owner=1,
            has_flag=True,
            reserve={"caballero": 15, "soldado": 15, "arquero": 10},
        ),
    ]
    world.towns = [
        # Pueblos de abastecimiento dentro de la isla
        Town(position=(10, 6), owner=0),
        Town(position=(13, 9), owner=0),
        # Pueblos exteriores de la Horda y neutrales
        Town(position=(3, 4), owner=1),
        Town(position=(20, 4), owner=1),
        Town(position=(4, 11), owner=NEUTRAL),
        Town(position=(19, 12), owner=NEUTRAL),
        Town(position=(11, 2), owner=NEUTRAL),
    ]
    _clear_site_tiles(world)

    players = [
        Player(0, "Jugador", is_ai=False, faction="guardia_hierro"),
        Player(1, "Horda Carmesí", is_ai=True, ai_level="dificil", faction="horda_carmesi"),
    ]
    army_specs = [
        # Defensor atrincherado en la ciudadela + guardias en los puentes
        {
            "owner": 0,
            "position": [12, 7],
            "composition": {"soldado": 40, "arquero": 25, "caballero": 10, "partisano": 5},
            "stance": "entrench",
        },
        {
            "owner": 0,
            "position": [9, 8],
            "composition": {"soldado": 25, "arquero": 15},
        },
        {
            "owner": 0,
            "position": [14, 7],
            "composition": {"soldado": 25, "arquero": 15},
        },
        # Dos columnas de asalto de la Horda Carmesí (oeste y este)
        {
            "owner": 1,
            "position": [4, 8],
            "composition": {"caballero": 25, "soldado": 25, "arquero": 15, "partisano": 5},
        },
        {
            "owner": 1,
            "position": [2, 7],
            "composition": {"soldado": 20, "caballero": 15, "arquero": 10},
        },
        {
            "owner": 1,
            "position": [19, 7],
            "composition": {"caballero": 30, "soldado": 20, "arquero": 15, "partisano": 5},
        },
        {
            "owner": 1,
            "position": [16, 13],
            "composition": {"caballero": 20, "partisano": 15, "arquero": 10},
        },
    ]

    return ScenarioDoc(
        world=world,
        players=players,
        army_specs=army_specs,
        title="El Asedio de la Ciudadela",
        description=(
            "La Horda Carmesí sitia la ciudadela fluvial con dos columnas desde el este y el oeste. "
            "Tres puentes sostienen el cerco alrededor de la isla fortificada. "
            "Resistí el asalto hasta el límite de turnos o quebrá sus flancos."
        ),
        victory_mode=VictoryMode.TIME,
        ai_level="dificil",
        author=AUTHOR,
        image_bytes=_make_banner_asedio_ciudadela(),
        fog_of_war=False,
    )


# --- 4. La Guerra de los Cuatro Clanes (32x22, 4P FFA, Banderas, Niebla) ----


def build_guerra_cuatro_clanes() -> ScenarioDoc:
    world = _blank_world(32, 22)

    # --- Cuadrante NO: Montañas de Hierro (Guardia de Hierro) ---
    _paint_coords(
        world,
        [
            (1, 1), (2, 1), (1, 2), (1, 6), (2, 6), (2, 7),
            (6, 1), (7, 1), (8, 1), (10, 2), (11, 2),
            (9, 6), (10, 6), (10, 7), (4, 8), (5, 8),
        ],
        Terrain.MOUNTAIN,
    )
    _paint_coords(
        world,
        [
            (3, 1), (2, 2), (3, 6), (3, 7), (5, 2), (6, 2), (9, 2), (12, 2),
            (8, 6), (9, 7), (11, 6), (11, 7), (6, 8), (3, 8), (7, 5),
        ],
        Terrain.MOUNTAIN_LIGHT,
    )

    # --- Cuadrante NE: Llanuras Carmesíes (Horda Carmesí) ---
    # Pradera abierta para caballería con algunas colinas bajas y bosquecillos al borde.
    _paint_coords(
        world,
        [(20, 2), (21, 2), (25, 6), (26, 6), (29, 7), (30, 7)],
        Terrain.MOUNTAIN_LIGHT,
    )
    _paint_coords(
        world,
        [(21, 5), (22, 5), (22, 6), (28, 2), (29, 2), (20, 8), (21, 8)],
        Terrain.FOREST_LIGHT,
    )

    # --- Cuadrante SO: Bosques Oscuros (Cazadores del Bosque) ---
    for center, rad in [((2, 15), 1), ((6, 14), 2), ((9, 17), 2), ((3, 20), 1), ((11, 19), 1)]:
        _paint_disk(world, center, rad, Terrain.FOREST)
    _paint_coords(
        world,
        [
            (4, 14), (5, 13), (7, 12), (8, 13), (9, 14), (10, 15),
            (5, 17), (6, 18), (7, 19), (8, 20), (11, 16), (12, 17),
        ],
        Terrain.FOREST_LIGHT,
    )

    # --- Cuadrante SE: Pantanos Brumosos (Hijos del Pantano) ---
    se_ponds: list[Coord] = [
        (22, 14), (23, 14), (23, 15),
        (27, 14), (28, 14), (28, 15),
        (21, 18), (22, 18), (22, 19),
        (25, 19), (26, 19), (26, 20),
    ]
    _paint_coords(world, se_ponds, Terrain.WATER)
    _paint_coastal_marshes(
        world,
        [
            (21, 14), (22, 13), (23, 13), (24, 14), (24, 15), (22, 15), (21, 15),
            (26, 14), (27, 13), (28, 13), (29, 14), (29, 15), (27, 15), (26, 15),
            (20, 18), (21, 17), (22, 17), (23, 18), (23, 19), (21, 19), (20, 19),
            (24, 19), (25, 18), (26, 18), (27, 19), (27, 20), (25, 20), (24, 20),
        ],
    )
    _paint_coords(world, [(25, 13), (29, 17), (20, 15)], Terrain.FOREST_LIGHT)

    # --- Isla Central y Anillo de Lagos con 4 Puentes ---
    # Fortaleza central en (16, 10), isla x=14..18, y=9..12 rodeada de lagos en
    # x=13 y x=19 (y=8..13) y arcos y=8, y=13 (x=14..18).
    center_lakes: list[Coord] = [
        # Arco norte y=8
        (13, 8), (14, 8), (15, 8), (16, 8), (17, 8), (18, 8), (19, 8),
        # Flancos oeste x=13 y este x=19
        (13, 9), (13, 10), (13, 11), (13, 12),
        (19, 9), (19, 10), (19, 11), (19, 12),
        # Arco sur y=13
        (13, 13), (14, 13), (15, 13), (16, 13), (17, 13), (18, 13), (19, 13),
    ]
    _paint_coords(world, center_lakes, Terrain.WATER)

    # 4 puentes simétricos hacia la fortaleza central:
    # - Oeste: BRIDGE_H en (13, 10) -> (12,10) <-> (14,10)
    # - Este:  BRIDGE_H en (19, 11) -> (18,11) <-> (20,11)
    # - Norte: BRIDGE_NE en (16, 8) (fila par 8 -> ne=(16,7) tierra, sw=(15,9) isla)
    # - Sur:   BRIDGE_NW en (16, 13) (fila impar 13 -> nw=(16,12) isla, se=(17,14) tierra)
    world.tiles[10][13] = Terrain.BRIDGE_H
    world.tiles[11][19] = Terrain.BRIDGE_H
    world.tiles[8][16] = Terrain.BRIDGE_NE
    world.tiles[13][16] = Terrain.BRIDGE_NW

    # Pantanos en las orillas exteriores de los lagos centrales (hacia el sur/sureste).
    _paint_coastal_marshes(world, [(19, 14), (20, 13), (12, 12), (12, 13)])
    # Colinas defensivas en la isla central.
    _paint_coords(world, [(15, 10), (17, 10), (16, 9), (16, 11)], Terrain.MOUNTAIN_LIGHT)

    world.forts = [
        # 4 fuertes de clan en las esquinas
        Fort(
            position=(4, 3),
            owner=0,
            has_flag=True,
            reserve={"soldado": 15, "arquero": 10, "partisano": 5},
        ),
        Fort(
            position=(27, 3),
            owner=1,
            has_flag=True,
            reserve={"caballero": 15, "soldado": 10, "arquero": 5},
        ),
        Fort(
            position=(4, 18),
            owner=2,
            has_flag=True,
            reserve={"arquero": 15, "partisano": 15},
        ),
        Fort(
            position=(27, 18),
            owner=3,
            has_flag=True,
            reserve={"partisano": 20, "soldado": 10},
        ),
        # Fortaleza central con bandera
        Fort(position=(16, 10), owner=NEUTRAL, has_flag=True),
    ]
    world.towns = [
        # Pueblos iniciales por clan
        Town(position=(8, 4), owner=0),
        Town(position=(23, 4), owner=1),
        Town(position=(8, 17), owner=2),
        Town(position=(23, 17), owner=3),
        # Pueblos fronterizos neutrales entre cuadrantes
        Town(position=(16, 3), owner=NEUTRAL),
        Town(position=(16, 18), owner=NEUTRAL),
        Town(position=(5, 11), owner=NEUTRAL),
        Town(position=(26, 11), owner=NEUTRAL),
    ]
    _clear_site_tiles(world)

    players = [
        Player(0, "Jugador", is_ai=False, faction="guardia_hierro"),
        Player(1, "Horda Carmesí", is_ai=True, ai_level="medio", faction="horda_carmesi"),
        Player(2, "Cazadores del Bosque", is_ai=True, ai_level="medio", faction="cazadores_sombra"),
        Player(3, "Hijos del Pantano", is_ai=True, ai_level="medio", faction="hijos_pantano"),
    ]
    army_specs = [
        # Clan 0: Guardia de Hierro (NO)
        {
            "owner": 0,
            "position": [4, 3],
            "composition": {"soldado": 35, "arquero": 15, "caballero": 10, "partisano": 5},
        },
        {
            "owner": 0,
            "position": [7, 6],
            "composition": {"soldado": 20, "arquero": 10, "partisano": 5},
        },
        # Clan 1: Horda Carmesí (NE)
        {
            "owner": 1,
            "position": [27, 3],
            "composition": {"caballero": 25, "soldado": 20, "arquero": 10, "partisano": 10},
        },
        {
            "owner": 1,
            "position": [24, 6],
            "composition": {"caballero": 20, "soldado": 10, "arquero": 5},
        },
        # Clan 2: Cazadores del Bosque (SO)
        {
            "owner": 2,
            "position": [4, 18],
            "composition": {"arquero": 25, "partisano": 20, "soldado": 15, "caballero": 5},
        },
        {
            "owner": 2,
            "position": [7, 15],
            "composition": {"arquero": 20, "partisano": 15},
        },
        # Clan 3: Hijos del Pantano (SE)
        {
            "owner": 3,
            "position": [27, 18],
            "composition": {"partisano": 30, "soldado": 15, "arquero": 15, "caballero": 5},
        },
        {
            "owner": 3,
            "position": [24, 16],
            "composition": {"partisano": 25, "arquero": 10},
        },
    ]

    return ScenarioDoc(
        world=world,
        players=players,
        army_specs=army_specs,
        title="La Guerra de los Cuatro Clanes",
        description=(
            "Cuatro clanes rivales marchan desde los confines del continente hacia la fortaleza central entre los lagos malditos. "
            "Sin alianzas bajo la niebla de guerra, solo quien alce todas las banderas reinará sobre el metal."
        ),
        victory_mode=VictoryMode.FLAGS,
        ai_level="medio",
        author=AUTHOR,
        image_bytes=_make_banner_cuatro_clanes(),
        fog_of_war=True,
    )


SCENARIOS: list[tuple[str, callable]] = [
    ("01_paso_de_hierro", build_paso_de_hierro),
    ("02_bosque_de_sombras", build_bosque_de_sombras),
    ("03_asedio_de_la_ciudadela", build_asedio_de_la_ciudadela),
    ("04_guerra_de_los_cuatro_clanes", build_guerra_cuatro_clanes),
]


def main(output_dir: Path | None = None) -> list[Path]:
    target = output_dir or BUNDLED_SCENARIOS_DIR
    target.mkdir(parents=True, exist_ok=True)
    generated: list[Path] = []
    for name, builder in SCENARIOS:
        doc = builder()
        _validate_scenario(doc, name)
        path = save_scenario(doc, name=name, directory=target)
        size_kb = path.stat().st_size / 1024.0
        img_kb = len(doc.image_bytes or b"") / 1024.0
        print(
            f"[OK] {path.name:<36} "
            f"{doc.world.width}x{doc.world.height} "
            f"{len(doc.players)}P  {doc.victory_mode.value:<5}  "
            f"fow={str(doc.fog_of_war):<5}  "
            f"total={size_kb:5.1f} KB (img={img_kb:5.1f} KB)"
        )
        generated.append(path)
    return generated


if __name__ == "__main__":
    main()
