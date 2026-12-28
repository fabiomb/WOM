"""Ejércitos: composición por clases, XP, alimentación, posturas y movimiento."""

from __future__ import annotations

from dataclasses import dataclass, field

from wom.core.config import UnitClass
from wom.core.worldmap import Coord

# Posturas tácticas válidas de un ejército.
STANCES: tuple[str, ...] = ("normal", "entrench", "forced_march", "ambush")
STANCE_LABELS: dict[str, str] = {
    "normal": "Normal",
    "entrench": "Atrincherar",
    "forced_march": "Marcha forzada",
    "ambush": "Emboscada",
}
# Valores de terreno (Terrain.value) aptos para preparar una emboscada.
AMBUSH_TERRAINS: frozenset[str] = frozenset({"forest", "forest-less", "marshes"})


@dataclass
class Army:
    id: int
    owner: int  # player_id
    position: Coord
    composition: dict[str, int]  # {clase_id: cantidad}, suma <= max_army_size
    xp: int = 100
    food: int = 100  # 0..100, escala la eficiencia en combate
    path: list[Coord] = field(default_factory=list)  # camino pendiente (órdenes)
    stance: str = "normal"  # postura táctica activa (ver STANCES)

    @property
    def total_troops(self) -> int:
        return sum(self.composition.values())

    @property
    def is_destroyed(self) -> bool:
        """XP en cero o sin tropas elimina el ejército (cruz en el mapa)."""
        return self.xp <= 0 or self.total_troops <= 0

    def speed(self, classes: dict[str, UnitClass]) -> int:
        """La velocidad del ejército es la de su clase más lenta presente,
        modulada por la postura activa."""
        if self.stance in ("entrench", "ambush"):
            return 0
        present = [classes[c].velocidad for c, n in self.composition.items() if n > 0]
        base = min(present) if present else 0
        if base > 0 and self.stance == "forced_march":
            return base + 1
        return base

    def apply_losses(self, losses: dict[str, int]) -> int:
        """Descuenta bajas por clase tras una batalla, sin ir debajo de cero.

        Devuelve las bajas efectivas (para el contador de tropas perdidas
        del jugador).
        """
        removed = 0
        for class_id, n in losses.items():
            current = self.composition.get(class_id, 0)
            self.composition[class_id] = max(0, current - n)
            removed += current - self.composition[class_id]
        return removed

    def to_dict(self) -> dict:
        """Serialización a dict (savegames)."""
        return {
            "id": self.id,
            "owner": self.owner,
            "position": list(self.position),
            "composition": dict(self.composition),
            "xp": self.xp,
            "food": self.food,
            "path": [list(step) for step in self.path],
            "stance": self.stance,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Army":
        return cls(
            id=data["id"],
            owner=data["owner"],
            position=tuple(data["position"]),
            composition=dict(data["composition"]),
            xp=data["xp"],
            food=data["food"],
            path=[tuple(step) for step in data["path"]],
            stance=data.get("stance", "normal"),
        )
