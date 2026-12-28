"""Tests del autotiling hexagonal (wom/ui/tiling.py, puro sin pygame)."""

from wom.core.hexgrid import HEX_DIRS, hex_neighbor
from wom.core.worldmap import CHAR_TO_TERRAIN, Terrain, WorldMap
from wom.ui.tiling import (
    WATERLIKE,
    auto_bridge_terrain,
    dry_edges,
    ink_group,
    next_bridge_terrain,
    water_edges,
)


def _world(rows: list[str]) -> WorldMap:
    """Mapa desde strings ('w' agua, 'p' llanura, 'h'/'d'/'u' puentes)."""
    tiles = [[CHAR_TO_TERRAIN[c] for c in row] for row in rows]
    return WorldMap(width=len(rows[0]), height=len(rows), tiles=tiles)


def test_charco_aislado_tiene_las_seis_orillas():
    world = _world([
        "ppp",
        "pwp",
        "ppp",
    ])
    assert water_edges(world, (1, 1)) == frozenset(HEX_DIRS)


def test_agua_interior_no_tiene_orillas():
    world = _world([
        "wwwww",
        "wwwww",
        "wwwww",
        "wwwww",
        "wwwww",
    ])
    assert water_edges(world, (2, 2)) == frozenset()


def test_el_borde_del_mapa_cuenta_como_agua():
    # (0, 0) en fila par: vecinos dentro del mapa son 'e'=(1,0) y 'se'=(0,1).
    world = _world([
        "wp",
        "pp",
    ])
    assert water_edges(world, (0, 0)) == frozenset({"e", "se"})


def test_puentes_cuentan_como_agua():
    # Un puente en cualquiera de los 3 ejes cuenta como agua para la costa.
    assert Terrain.BRIDGE_H in WATERLIKE
    assert Terrain.BRIDGE_NE in WATERLIKE
    assert Terrain.BRIDGE_NW in WATERLIKE

    world = _world([
        "ppp",
        "whw",
        "ppp",
    ])
    # (0, 1) en fila impar: 'e' es el puente (1,1) -> no genera costa al este.
    edges = water_edges(world, (0, 1))
    assert "e" not in edges
    assert {"ne", "nw", "sw", "se"} <= edges


def test_water_edges_respeta_paridad_odd_r():
    # Fila par (y=2) vs fila impar (y=1): verificamos que coincida exactamente
    # con `hex_neighbor` para cada dirección.
    world = _world([
        "ppppp",
        "ppwpp",
        "ppwpp",
        "ppppp",
    ])
    for pos in ((2, 1), (2, 2)):
        expected = frozenset(
            d
            for d in HEX_DIRS
            if world.in_bounds(hex_neighbor(pos, d))
            and world.terrain_at(hex_neighbor(pos, d)) not in WATERLIKE
        )
        assert water_edges(world, pos) == expected


def test_dry_edges_el_terreno_dominante_derrama_sobre_el_menor():
    # En fila par (0, 0): 'e' es (1, 0) y 'se' es (0, 1).
    # En la grilla hex, (1, 0) también es vecino 'ne' de (0, 1) (montaña > bosque).
    world = _world([
        "pf",
        "mp",
    ])
    assert dry_edges(world, (0, 0)) == [("e", Terrain.FOREST), ("se", Terrain.MOUNTAIN)]
    assert dry_edges(world, (1, 0)) == [("sw", Terrain.MOUNTAIN)]
    # La montaña (prioridad máxima) no recibe bordes de nadie.
    assert dry_edges(world, (0, 1)) == []


def test_dry_edges_ignora_el_agua_y_los_puentes():
    world = _world([
        "pw",
        "hp",
    ])
    assert dry_edges(world, (0, 0)) == []
    assert dry_edges(world, (1, 0)) == []
    assert dry_edges(world, (0, 1)) == []


def test_ink_group_agrupa_variantes_y_puentes():
    assert ink_group(Terrain.FOREST) == ink_group(Terrain.FOREST_LIGHT)
    assert ink_group(Terrain.MOUNTAIN) == ink_group(Terrain.MOUNTAIN_LIGHT)
    assert ink_group(Terrain.WATER) == ink_group(Terrain.BRIDGE_H)
    assert ink_group(Terrain.WATER) == ink_group(Terrain.BRIDGE_NE)
    assert ink_group(Terrain.WATER) == ink_group(Terrain.BRIDGE_NW)
    assert ink_group(Terrain.PLAINS) != ink_group(Terrain.FOREST)
    assert ink_group(Terrain.MARSH) != ink_group(Terrain.PLAINS)


def test_auto_bridge_terrain_elige_eje_con_tierra_opuesta():
    # Río vertical (agua arriba/abajo, tierra en E y O): elige BRIDGE_H.
    ew = _world([
        "wwwww",
        "ppwpp",
        "wwwww",
    ])
    assert auto_bridge_terrain(ew, (2, 1)) is Terrain.BRIDGE_H

    # Solo NE y SO son tierra respecto de (2, 2) (fila par: ne=(2,1), sw=(1,3)).
    ne_sw = _world([
        "wwwww",
        "wwpww",
        "wwwww",
        "wpwww",
    ])
    assert auto_bridge_terrain(ne_sw, (2, 2)) is Terrain.BRIDGE_NE

    # Solo NO y SE son tierra respecto de (2, 2) (fila par: nw=(1,1), se=(2,3)).
    nw_se = _world([
        "wwwww",
        "wpwww",
        "wwwww",
        "wwpww",
    ])
    assert auto_bridge_terrain(nw_se, (2, 2)) is Terrain.BRIDGE_NW


def test_auto_bridge_terrain_fallbacks():
    # Solo un vecino tierra (NO de (2,2) = (1,1)): cae al eje de ese vecino.
    one_land = _world([
        "wwwww",
        "wpwww",
        "wwwww",
        "wwwww",
    ])
    assert auto_bridge_terrain(one_land, (2, 2)) is Terrain.BRIDGE_NW

    # Todo agua alrededor: fallback por defecto a BRIDGE_H.
    all_water = _world([
        "www",
        "www",
        "www",
    ])
    assert auto_bridge_terrain(all_water, (1, 1)) is Terrain.BRIDGE_H


def test_next_bridge_terrain_cicla_los_tres_ejes():
    assert next_bridge_terrain(Terrain.BRIDGE_H) is Terrain.BRIDGE_NE
    assert next_bridge_terrain(Terrain.BRIDGE_NE) is Terrain.BRIDGE_NW
    assert next_bridge_terrain(Terrain.BRIDGE_NW) is Terrain.BRIDGE_H
    assert next_bridge_terrain(Terrain.WATER) is Terrain.BRIDGE_H
