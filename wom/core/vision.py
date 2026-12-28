"""Visión y niebla de guerra opcional (módulo puro, sin pygame).

Calcula los hexes visibles para cada jugador a partir de sus fuertes, pueblos y
ejércitos (con bonificaciones por partisanos exploradores, terreno elevado y
facción) y determina si un ejército enemigo es detectable (incluyendo el sigilo
de la postura ``ambush`` bajo niebla de guerra).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from wom.core.army import Army
from wom.core.config import Faction
from wom.core.hexgrid import Coord, hex_disk, hex_distance
from wom.core.worldmap import Terrain, WorldMap

if TYPE_CHECKING:
    from wom.core.game import Game

FORT_VISION = 3
TOWN_VISION = 2
ARMY_VISION = 2
PARTISAN_VISION_BONUS = 1
HIGHGROUND_VISION_BONUS = 1
HIGHGROUND_TERRAINS: frozenset[Terrain] = frozenset(
    {Terrain.MOUNTAIN, Terrain.MOUNTAIN_LIGHT}
)


def army_vision_radius(
    army: Army, world: WorldMap, faction: Faction | None = None
) -> int:
    """Radio de visión en hexes de un ejército según composición, terreno y facción."""
    radius = ARMY_VISION
    if army.composition.get("partisano", 0) > 0:
        radius += PARTISAN_VISION_BONUS
    if world.terrain_at(army.position) in HIGHGROUND_TERRAINS:
        radius += HIGHGROUND_VISION_BONUS
    if faction is not None:
        radius += faction.vision_extra
    return radius


def visible_hexes(game: "Game", player_id: int) -> set[Coord]:
    """Conjunto de hexes actualmente visibles para `player_id`."""
    world = game.world
    faction = game.faction_of(player_id)
    vision_extra = faction.vision_extra if faction is not None else 0
    seen: set[Coord] = set()

    for fort in world.forts:
        if fort.owner == player_id:
            for pos in hex_disk(fort.position, FORT_VISION + vision_extra):
                if world.in_bounds(pos):
                    seen.add(pos)

    for town in world.towns:
        if town.owner == player_id:
            for pos in hex_disk(town.position, TOWN_VISION):
                if world.in_bounds(pos):
                    seen.add(pos)

    for army in game.armies_of(player_id):
        radius = army_vision_radius(army, world, faction)
        for pos in hex_disk(army.position, radius):
            if world.in_bounds(pos):
                seen.add(pos)

    return seen


def is_army_visible(
    game: "Game",
    viewer_id: int,
    army: Army,
    visible: set[Coord] | None = None,
) -> bool:
    """Indica si `viewer_id` puede ver al ejército `army`.

    - Los ejércitos propios siempre son visibles.
    - Con ``fog_of_war=False`` todos los ejércitos son visibles (modo clásico).
    - Con ``fog_of_war=True`` el enemigo debe estar en `visible`; si está en
      ``ambush``, además debe encontrarse a distancia hexagonal <= 1 de algún
      ejército, fuerte o pueblo propio para ser descubierto.
    """
    if army.owner == viewer_id:
        return True
    if not game.fog_of_war:
        return True
    vis = visible if visible is not None else visible_hexes(game, viewer_id)
    if army.position not in vis:
        return False
    if army.stance == "ambush":
        pos = army.position
        if any(hex_distance(a.position, pos) <= 1 for a in game.armies_of(viewer_id)):
            return True
        if any(
            hex_distance(f.position, pos) <= 1
            for f in game.world.forts
            if f.owner == viewer_id
        ):
            return True
        if any(
            hex_distance(t.position, pos) <= 1
            for t in game.world.towns
            if t.owner == viewer_id
        ):
            return True
        return False
    return True
