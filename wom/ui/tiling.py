"""Autotiling hexagonal: costas del agua, transiciones de terreno seco y puentes.

Módulo puro (sin pygame) para poder testearlo headless. Sobre la grilla
hexagonal pointy-top (`wom/core/hexgrid.py`), cada hex tiene 6 lados en
`HEX_DIRS` (`e`, `ne`, `nw`, `w`, `sw`, `se`):

- `water_edges`: lados de un hex de agua/puente que limitan con tierra.
  Los puentes y el borde del mapa cuentan como agua (el río sigue por debajo
  del puente y continúa fuera del mapa).
- `dry_edges`: lados de un hex seco cuyo vecino seco tiene mayor prioridad
  visual (el terreno dominante derrama su textura suavizada hacia adentro).
- `ink_group`: clase cartográfica para trazar los contornos de tinta entre
  features distintos.
- `auto_bridge_terrain` / `next_bridge_terrain`: elección automática y ciclado
  de los 3 ejes de puente (`BRIDGE_H`, `BRIDGE_NE`, `BRIDGE_NW`).
"""

from __future__ import annotations

from wom.core.hexgrid import HEX_DIRS, OPPOSITE_AXES, hex_neighbor
from wom.core.worldmap import BRIDGE_AXIS, BRIDGE_TERRAINS, Coord, Terrain, WorldMap

WATERLIKE: frozenset[Terrain] = frozenset({Terrain.WATER, *BRIDGE_TERRAINS})

# Orden de ciclado de los 3 ejes de puente (editor).
BRIDGE_ORDER: tuple[Terrain, ...] = (
    Terrain.BRIDGE_H,
    Terrain.BRIDGE_NE,
    Terrain.BRIDGE_NW,
)
_AXIS_TO_BRIDGE: dict[tuple[str, str], Terrain] = {
    axis: terrain for terrain, axis in BRIDGE_AXIS.items()
}


def _is_land(world: WorldMap, pos: Coord) -> bool:
    """Tierra = dentro del mapa y no es agua/puente. El borde del mapa cuenta
    como agua (el río continúa fuera)."""
    return world.in_bounds(pos) and world.terrain_at(pos) not in WATERLIKE


def water_edges(world: WorldMap, pos: Coord) -> frozenset[str]:
    """Subconjunto de `HEX_DIRS` donde el vecino está en el mapa y es tierra.

    Los puentes y el borde del mapa cuentan como agua (no generan orilla).
    """
    return frozenset(
        side
        for side in HEX_DIRS
        if _is_land(world, hex_neighbor(pos, side))
    )


# --- autotiling de terreno seco (bordes fluidos entre terrenos) ------------
# Prioridad de "dominancia" visual: el terreno más alto derrama su textura,
# suavizada, sobre el vecino más bajo. El agua/puentes quedan fuera: ya los
# resuelve `water_edges`.
TERRAIN_PRIORITY: dict[Terrain, int] = {
    Terrain.PLAINS: 0,
    Terrain.MARSH: 1,
    Terrain.FOREST_LIGHT: 2,
    Terrain.MOUNTAIN_LIGHT: 3,
    Terrain.FOREST: 4,
    Terrain.MOUNTAIN: 5,
}


def _dry_priority(world: WorldMap, pos: Coord) -> int | None:
    """Prioridad del terreno seco en `pos`, o None si está fuera del mapa o es
    agua/puente (que no participa del derrame de terreno seco)."""
    if not world.in_bounds(pos):
        return None
    terrain = world.terrain_at(pos)
    if terrain in WATERLIKE:
        return None
    return TERRAIN_PRIORITY.get(terrain, 0)


def dry_edges(world: WorldMap, pos: Coord) -> list[tuple[str, Terrain]]:
    """Bordes a superponer sobre el hex seco `pos`: por cada vecino seco de
    MAYOR prioridad en `HEX_DIRS`, `(lado, terreno_del_vecino)`.

    El renderer pinta la textura del vecino enmascarada por ese lado del hex,
    así el terreno dominante se funde suavemente con el más bajo. Devuelve []
    para agua/puentes.
    """
    base = _dry_priority(world, pos)
    if base is None:
        return []
    edges: list[tuple[str, Terrain]] = []
    for side in HEX_DIRS:
        npos = hex_neighbor(pos, side)
        npri = _dry_priority(world, npos)
        if npri is not None and npri > base:
            edges.append((side, world.terrain_at(npos)))
    return edges


# --- grupos para el contorno de tinta --------------------------------------
# Clases cartográficas: una línea de tinta marca el límite entre dos grupos
# distintos (costa, linde de bosque, pie de montaña, borde de pantano). Los
# hexes dentro del mismo grupo no llevan contorno.
_INK_GROUP: dict[Terrain, str] = {
    Terrain.PLAINS: "plains",
    Terrain.FOREST: "forest",
    Terrain.FOREST_LIGHT: "forest",
    Terrain.MOUNTAIN: "mountain",
    Terrain.MOUNTAIN_LIGHT: "mountain",
    Terrain.MARSH: "marsh",
    Terrain.WATER: "water",
    Terrain.BRIDGE_H: "water",
    Terrain.BRIDGE_NE: "water",
    Terrain.BRIDGE_NW: "water",
}


def ink_group(terrain: Terrain) -> str:
    """Clase cartográfica de un terreno (para decidir dónde va el contorno)."""
    return _INK_GROUP.get(terrain, "plains")


# --- orientación automática de puentes -------------------------------------


def auto_bridge_terrain(world: WorldMap, pos: Coord) -> Terrain:
    """Elige el eje de puente (`BRIDGE_H`, `BRIDGE_NE`, `BRIDGE_NW`) más acorde
    a los vecinos de `pos`.

    1. Eje cuyos dos vecinos opuestos son tierra seca.
    2. Eje cuyos dos vecinos opuestos son transitables (tierra o puente).
    3. Eje con al menos un vecino tierra seca (o transitable).
    4. Fallback: `Terrain.BRIDGE_H`.
    """
    for d1, d2 in OPPOSITE_AXES:
        if _is_land(world, hex_neighbor(pos, d1)) and _is_land(
            world, hex_neighbor(pos, d2)
        ):
            return _AXIS_TO_BRIDGE[(d1, d2)]
    for d1, d2 in OPPOSITE_AXES:
        if world.is_passable(hex_neighbor(pos, d1)) and world.is_passable(
            hex_neighbor(pos, d2)
        ):
            return _AXIS_TO_BRIDGE[(d1, d2)]
    for d1, d2 in OPPOSITE_AXES:
        if _is_land(world, hex_neighbor(pos, d1)) or _is_land(
            world, hex_neighbor(pos, d2)
        ):
            return _AXIS_TO_BRIDGE[(d1, d2)]
    for d1, d2 in OPPOSITE_AXES:
        if world.is_passable(hex_neighbor(pos, d1)) or world.is_passable(
            hex_neighbor(pos, d2)
        ):
            return _AXIS_TO_BRIDGE[(d1, d2)]
    return Terrain.BRIDGE_H


def next_bridge_terrain(current: Terrain) -> Terrain:
    """Cicla `BRIDGE_H -> BRIDGE_NE -> BRIDGE_NW -> BRIDGE_H`."""
    if current in BRIDGE_ORDER:
        idx = BRIDGE_ORDER.index(current)
        return BRIDGE_ORDER[(idx + 1) % len(BRIDGE_ORDER)]
    return Terrain.BRIDGE_H
