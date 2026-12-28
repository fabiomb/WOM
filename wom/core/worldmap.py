"""Mapa del mundo: grilla de tiles, terrenos, fuertes y pueblos."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from wom.core.hexgrid import Coord, hex_direction, hex_neighbors

NEUTRAL = -1  # owner de forts/towns sin dueño
MAX_PLAYERS = 4  # tope de jugadores por partida (free-for-all, v1: humano + IAs)


class Terrain(str, Enum):
    PLAINS = "plains"
    FOREST = "forest"
    MOUNTAIN = "mountain"
    WATER = "water"  # intransitable
    BRIDGE_H = "bridge_h"  # puente sobre el agua, eje E-O
    BRIDGE_NE = "bridge_ne"  # puente sobre el agua, eje NE-SO
    BRIDGE_NW = "bridge_nw"  # puente sobre el agua, eje NO-SE
    # Variantes "livianas" y pantano. El value coincide con el nombre del PNG
    # (forest-less/mountain-less/marshes) y con la clave en los configs
    # (costo_terreno, bonus_terreno).
    FOREST_LIGHT = "forest-less"  # bosque ralo: sin penalidad de movimiento
    MOUNTAIN_LIGHT = "mountain-less"  # colina: leve costo de movimiento
    MARSH = "marshes"  # pantano: costoso salvo para partisanos, solo junto al agua


@dataclass
class Fort:
    position: Coord
    owner: int = NEUTRAL
    has_flag: bool = True
    # Tropas producidas que esperan en el fuerte. Solo salen al mapa cuando
    # el jugador crea un ejército (CreateArmyOrder) o reabastece uno propio
    # estacionado en el fuerte. Se pierde al ser capturado.
    reserve: dict[str, int] = field(default_factory=dict)

    @property
    def reserve_total(self) -> int:
        return sum(self.reserve.values())


@dataclass
class Town:
    position: Coord
    owner: int = NEUTRAL
    has_flag: bool = False


@dataclass
class WorldMap:
    width: int
    height: int
    tiles: list[list[Terrain]]  # tiles[y][x]
    forts: list[Fort] = field(default_factory=list)
    towns: list[Town] = field(default_factory=list)

    def in_bounds(self, pos: Coord) -> bool:
        x, y = pos
        return 0 <= x < self.width and 0 <= y < self.height

    def terrain_at(self, pos: Coord) -> Terrain:
        x, y = pos
        return self.tiles[y][x]

    def is_passable(self, pos: Coord) -> bool:
        return self.in_bounds(pos) and self.terrain_at(pos) != Terrain.WATER

    def fort_at(self, pos: Coord) -> Fort | None:
        return next((f for f in self.forts if f.position == pos), None)

    def town_at(self, pos: Coord) -> Town | None:
        return next((t for t in self.towns if t.position == pos), None)

    def can_step(self, origin: Coord, dest: Coord) -> bool:
        """¿Es válido un paso de `origin` a `dest` (hexes adyacentes)?

        Los puentes son túneles de un solo eje: cada tipo de puente conecta
        únicamente las dos direcciones opuestas de su `BRIDGE_AXIS` (E-O,
        NE-SO o NO-SE), tanto para entrar como para salir — no se puede salir
        por un lateral aunque haya tierra u otro puente en el casillero contiguo.
        """
        if not (self.is_passable(origin) and self.is_passable(dest)):
            return False
        direction = hex_direction(origin, dest)
        if direction is None:
            return False
        for tile in (self.terrain_at(origin), self.terrain_at(dest)):
            axis = BRIDGE_AXIS.get(tile)
            if axis is not None and direction not in axis:
                return False
        return True

    def neighbors(self, pos: Coord) -> list[Coord]:
        """Vecinos alcanzables en un paso (transitables y, en puentes,
        respetando el eje del túnel)."""
        return [c for c in hex_neighbors(pos) if self.can_step(pos, c)]

    def to_dict(self) -> dict:
        """Serialización a dict (para savegames y futuro editor de mapas).

        Los tiles se codifican como una string por fila ('p', 'f', 'm', 'w'):
        compacto y editable a mano en JSON.
        """
        return {
            "width": self.width,
            "height": self.height,
            "tiles": ["".join(TERRAIN_TO_CHAR[t] for t in row) for row in self.tiles],
            "forts": [
                {
                    "position": list(f.position),
                    "owner": f.owner,
                    "has_flag": f.has_flag,
                    "reserve": dict(f.reserve),
                }
                for f in self.forts
            ],
            "towns": [
                {"position": list(t.position), "owner": t.owner, "has_flag": t.has_flag}
                for t in self.towns
            ],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "WorldMap":
        return cls(
            width=data["width"],
            height=data["height"],
            tiles=[[CHAR_TO_TERRAIN[c] for c in row] for row in data["tiles"]],
            forts=[
                Fort(
                    position=tuple(f["position"]),
                    owner=f["owner"],
                    has_flag=f["has_flag"],
                    reserve=dict(f.get("reserve", {})),
                )
                for f in data["forts"]
            ],
            towns=[
                Town(position=tuple(t["position"]), owner=t["owner"], has_flag=t["has_flag"])
                for t in data["towns"]
            ],
        )


BRIDGE_TERRAINS: frozenset[Terrain] = frozenset(
    {Terrain.BRIDGE_H, Terrain.BRIDGE_NE, Terrain.BRIDGE_NW}
)
BRIDGE_AXIS: dict[Terrain, tuple[str, str]] = {
    Terrain.BRIDGE_H: ("e", "w"),
    Terrain.BRIDGE_NE: ("ne", "sw"),
    Terrain.BRIDGE_NW: ("nw", "se"),
}

TERRAIN_TO_CHAR = {
    Terrain.PLAINS: "p",
    Terrain.FOREST: "f",
    Terrain.MOUNTAIN: "m",
    Terrain.WATER: "w",
    Terrain.BRIDGE_H: "h",
    Terrain.BRIDGE_NE: "d",
    Terrain.BRIDGE_NW: "u",
    Terrain.FOREST_LIGHT: "l",
    Terrain.MOUNTAIN_LIGHT: "n",
    Terrain.MARSH: "s",
}
CHAR_TO_TERRAIN = {c: t for t, c in TERRAIN_TO_CHAR.items()}
