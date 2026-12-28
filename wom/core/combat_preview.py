"""Previsión determinista de combate y marcadores de turno en rutas.

Módulo puro (sin pygame ni RNG) pensado para la UI táctica y la planificación
de rutas:

- `predict_battle`: evalúa el ratio esperado atacante/defensor con la misma
  fórmula que `wom.core.battle._army_power` (con factor de aleatoriedad 1.0,
  sin tocar ningún RNG) y lo clasifica en 5 niveles cualitativos.
- `path_turn_markers`: simula el avance multiturno sobre un path con las
  mismas reglas de puntos de movimiento que `Game._move_armies` para marcar
  el último tile alcanzado al final de cada turno (1, 2, ...).
"""

from __future__ import annotations

from dataclasses import dataclass

from wom.core.army import Army
from wom.core.config import Faction, UnitClass
from wom.core.pathfind import army_terrain_costs
from wom.core.worldmap import Coord, WorldMap

# Umbrales descendentes de clasificación cualitativa del ratio esperado.
_TIER_THRESHOLDS: tuple[tuple[float, str, str], ...] = (
    (1.50, "win", "Victoria probable"),
    (1.15, "advantage", "Ventaja"),
    (0.88, "even", "Parejo"),
    (0.65, "risky", "Arriesgado"),
)
_DEFAULT_TIER: tuple[str, str] = ("danger", "Desfavorable")


@dataclass(frozen=True)
class BattlePreview:
    """Resumen determinista de un enfrentamiento antes de librarlo."""

    ratio: float
    tier: str  # "win" | "advantage" | "even" | "risky" | "danger"
    label: str
    attacker_terrain: str
    defender_terrain: str
    defender_fort: bool
    defender_town: bool
    archers_ignore_fort: bool


def predict_battle(
    attacker: Army,
    defender: Army,
    world: WorldMap,
    classes: dict[str, UnitClass],
    battle_config: dict,
    *,
    attack_from: Coord | None = None,
    attacker_faction: Faction | None = None,
    defender_faction: Faction | None = None,
) -> BattlePreview:
    """Calcula la previsión de una batalla sin aleatoriedad ni mutaciones.

    Si se indica `attack_from`, el atacante usa el terreno de ese tile en lugar
    de `attacker.position` (útil cuando el atacante marcha por una ruta y
    peleará desde el último tile previo al defensor).
    """
    atk_pos = attack_from if attack_from is not None else attacker.position
    def_pos = defender.position

    attacker_power = _expected_army_power(
        attacker,
        defender,
        world,
        classes,
        battle_config,
        is_defender=False,
        position=atk_pos,
        faction=attacker_faction,
    )
    defender_power = _expected_army_power(
        defender,
        attacker,
        world,
        classes,
        battle_config,
        is_defender=True,
        position=def_pos,
        faction=defender_faction,
    )
    ratio = attacker_power / max(defender_power, 1e-9)
    tier, label = _classify_tier(ratio)

    defender_fort = world.fort_at(def_pos) is not None
    defender_town = world.town_at(def_pos) is not None
    archers_ignore_fort = defender_fort and any(
        count > 0 and classes[class_id].ignora_bonus_fort
        for class_id, count in attacker.composition.items()
    )

    return BattlePreview(
        ratio=ratio,
        tier=tier,
        label=label,
        attacker_terrain=world.terrain_at(atk_pos).value,
        defender_terrain=world.terrain_at(def_pos).value,
        defender_fort=defender_fort,
        defender_town=defender_town,
        archers_ignore_fort=archers_ignore_fort,
    )


def path_turn_markers(
    army: Army,
    path: list[Coord],
    world: WorldMap,
    classes: dict[str, UnitClass],
    config: dict,
) -> list[tuple[Coord, int]]:
    """Simula el avance multiturno a lo largo de `path` y marca fin de turno.

    Usa los mismos puntos de movimiento y costos de terreno efectivos que
    `Game._move_armies`. El primer paso de cada turno siempre se permite
    (incluso si el costo del terreno supera la velocidad del ejército), y los
    pasos siguientes del mismo turno requieren `spent + cost <= speed`.

    Devuelve pares `(coord, turn_num)` (1-indexados) indicando el último tile
    alcanzado en cada turno hasta el destino final. Devuelve `[]` si `path`
    está vacío o `speed <= 0`.
    """
    speed = army.speed(classes)
    if not path or speed <= 0:
        return []

    costs = army_terrain_costs(
        config["costo_terreno"],
        army.composition,
        config.get("costo_terreno_clase"),
    )

    markers: list[tuple[Coord, int]] = []
    turn_num = 1
    spent = 0
    stepped = False
    idx = 0

    while idx < len(path):
        tile = path[idx]
        cost = costs[world.terrain_at(tile).value]
        if stepped and spent + cost > speed:
            markers.append((path[idx - 1], turn_num))
            turn_num += 1
            spent = 0
            stepped = False
            continue
        spent += cost
        stepped = True
        idx += 1

    if stepped:
        markers.append((path[-1], turn_num))

    return markers


def _classify_tier(ratio: float) -> tuple[str, str]:
    for threshold, tier, label in _TIER_THRESHOLDS:
        if ratio >= threshold:
            return tier, label
    return _DEFAULT_TIER


def _expected_army_power(
    army: Army,
    enemy: Army,
    world: WorldMap,
    classes: dict[str, UnitClass],
    battle_config: dict,
    *,
    is_defender: bool,
    position: Coord,
    faction: Faction | None = None,
) -> float:
    """Poder esperado (factor de aleatoriedad = 1.0), fiel a battle._army_power."""
    cfg = battle_config
    terrain = world.terrain_at(position).value
    enemy_total = max(enemy.total_troops, 1)
    enemy_in_fort = world.fort_at(enemy.position) is not None

    base = 0.0
    for class_id, count in army.composition.items():
        if count <= 0:
            continue
        unit = classes[class_id]
        stat = unit.defensa if is_defender else unit.ataque
        bonus_vs = sum(
            (enemy_count / enemy_total) * unit.bonus_vs.get(enemy_class, 1.0)
            for enemy_class, enemy_count in enemy.composition.items()
            if enemy_count > 0
        ) or 1.0
        bonus_terrain = unit.bonus_terreno.get(terrain, 1.0)
        bonus_faction = 1.0
        if faction is not None:
            f_map = (
                faction.bonus_defensa_clase
                if is_defender
                else faction.bonus_ataque_clase
            )
            bonus_faction = f_map.get(class_id, 1.0)
        contribution = count * stat * bonus_vs * bonus_terrain * bonus_faction
        if not is_defender and unit.ignora_bonus_fort and enemy_in_fort:
            # Cancela el bonus de fuerte del defensor: esta clase pelea 1:1.
            contribution *= cfg["bonus_defensa_fort"]
        base += contribution

    food_min = cfg["factor_comida_min"]
    xp_min = cfg["factor_xp_min"]
    power = base
    power *= food_min + (1.0 - food_min) * min(army.food, 100) / 100
    power *= xp_min + (1.0 - xp_min) * min(army.xp, 100) / 100
    if is_defender:
        in_fort = world.fort_at(position) is not None
        if in_fort:
            power *= cfg["bonus_defensa_fort"]
        elif world.town_at(position):
            power *= cfg["bonus_defensa_town"]
        if army.stance == "entrench" and not in_fort:
            power *= 1.25
        elif army.stance == "ambush":
            power *= 1.20
    return power
