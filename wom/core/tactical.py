"""Combate táctico en tiempo real (campo abierto y asalto a fuerte).

Es una **capa de UI**: NO interviene en el camino determinista de
`Game.run_turn` (red/headless/IA siguen usando `resolve_battle`). En partida
individual el jugador puede elegir dirigir la batalla acá; cuando termina,
`to_battle_result()` traduce las bajas a un `BattleResult` que el core aplica
con su maquinaria habitual (`resolve_one_battle`), así el core sigue siendo la
autoridad y el zoom solo *elige el resultado* en lugar del RNG.

Modelo: cada ejército se descompone en **fichas** (cada una representa varias
tropas de una clase, con `troops` exactos para que el mapeo de bajas sea
preciso). Las fichas se mueven y atacan en tiempo real sobre un campo propio
(grilla flotante). Los stats salen de `classes.json` (velocidad → velocidad de
desplazamiento, ataque → daño, defensa → resistencia, `bonus_vs`/`bonus_terreno`
→ multiplicadores) y se modulan por la comida/XP del ejército igual que la
fórmula de `battle.py`. En el escenario de **fuerte** el defensor está
amurallado y el atacante debe cruzar la puerta; los arqueros (`ignora_bonus_fort`)
disparan por encima de la muralla y anulan su bonus defensivo.

`step(dt)` avanza la simulación; cuando un bando muere o se quiebra (cae por
debajo de `umbral_quiebre`) la batalla termina. El defensor dentro de un fuerte
no se quiebra: aguanta hasta morir (igual que la retirada del core).

Sin pygame a propósito (`test_smoke`): es matemática pura, con RNG seedeado
para reproducibilidad y tests. El render y el input viven en `wom/ui`.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from wom.core.army import Army
from wom.core.battle import (
    BattleOutcome,
    BattleResult,
    _classify,
    _xp_deltas,
)
from wom.core import formations
from wom.core.config import Faction, UnitClass
from wom.core.worldmap import WorldMap


# --- órdenes del jugador para un grupo de fichas -------------------------
# None ⇒ comportamiento automático (buscar al enemigo más cercano).
OrderKind = str  # "move" | "attack" | "hold"

# --- habilidades de comandante -------------------------------------------
ABILITY_ORDER: tuple[str, ...] = ("shield_wall", "arrow_volley", "war_cry")
ABILITY_SPECS: dict[str, dict] = {
    "shield_wall": {
        "name": "Muro de Escudos",
        "key": "Q",
        "duration": 5.0,
        "cooldown": 18.0,
    },
    "arrow_volley": {
        "name": "Salva de Flechas",
        "key": "W",
        "duration": 4.5,
        "cooldown": 20.0,
    },
    "war_cry": {
        "name": "Grito de Guerra",
        "key": "E",
        "duration": 5.0,
        "cooldown": 22.0,
    },
}

# Rasgos del campo abierto según el terreno dominante del combate:
# terreno → (kind, cantidad, (radio_min, radio_max)).
_TERRAIN_FEATURES: dict[str, tuple[str, int, tuple[float, float]]] = {
    "forest": ("tree_grove", 5, (1.1, 1.5)),
    "forest-less": ("tree_grove", 3, (1.1, 1.5)),
    "mountain": ("rock_ridge", 4, (0.95, 1.3)),
    "mountain-less": ("rock_ridge", 2, (0.95, 1.3)),
    "marshes": ("bog_pool", 5, (1.2, 1.6)),
}


@dataclass(frozen=True)
class FieldFeature:
    """Rasgo u obstáculo del campo táctico (arboleda, risco o ciénaga)."""

    kind: str       # "tree_grove" | "rock_ridge" | "bog_pool"
    x: float
    y: float
    radius: float


@dataclass
class Unit:
    """Una ficha del combate: representa `troops` tropas de una clase."""

    id: int
    owner: int
    class_id: str
    troops0: int          # tropas iniciales que representa (para mapear bajas)
    hp: float             # vida actual; 1 hp = 1 tropa
    max_hp: float
    x: float
    y: float
    cooldown: float = 0.0
    target_id: int | None = None
    fled: bool = False     # abandonó el campo al quebrarse su bando
    order: tuple | None = None  # ("move", x, y) | ("attack", id) | ("hold",)
    facing_x: float = 1.0       # orientación horizontal (+1 derecha, -1 izquierda)
    charge_meter: float = 0.0   # impulso de carga de caballería (0.0..1.0)

    @property
    def troops(self) -> int:
        """Tropas vivas que representa (la vida redondeada)."""
        return max(0, round(self.hp))

    @property
    def dead(self) -> bool:
        return self.hp <= 0

    @property
    def active(self) -> bool:
        """Sigue peleando en el campo (ni muerta ni huida)."""
        return self.hp > 0 and not self.fled


class TacticalBattle:
    """Simulación en tiempo real de una batalla entre dos ejércitos."""

    def __init__(
        self,
        *,
        attacker_owner: int,
        defender_owner: int,
        units: list[Unit],
        classes: dict[str, UnitClass],
        battle_config: dict,
        attacker_terrain: str,
        defender_terrain: str,
        defender_in_fort: bool,
        defender_in_town: bool,
        field_w: int,
        field_h: int,
        walls: frozenset[tuple[int, int]] = frozenset(),
        gate_cells: tuple[tuple[int, int], ...] = (),
        obstacles: tuple[FieldFeature, ...] = (),
        attacker_zone: tuple[float, float, float, float] | None = None,
        defender_zone: tuple[float, float, float, float] | None = None,
        rng: random.Random | None = None,
        attacker_faction: Faction | None = None,
        defender_faction: Faction | None = None,
        defender_stance: str = "normal",
    ):
        self.attacker_owner = attacker_owner
        self.defender_owner = defender_owner
        self.units = units
        self.classes = classes
        self.cfg = battle_config
        self.tcfg = battle_config["tactico"]
        self.attacker_terrain = attacker_terrain
        self.defender_terrain = defender_terrain
        self.defender_in_fort = defender_in_fort
        self.defender_in_town = defender_in_town
        self.factions: dict[int, Faction | None] = {
            attacker_owner: attacker_faction,
            defender_owner: defender_faction,
        }
        self.defender_stance = defender_stance
        self.field_w = field_w
        self.field_h = field_h
        self.walls = walls
        self.gate_cells = gate_cells
        self.obstacles: tuple[FieldFeature, ...] = tuple(obstacles)
        self.rng = rng or random.Random()
        # Orientación inicial de cada ficha hacia el bando rival.
        for u in self.units:
            u.facing_x = 1.0 if u.owner == attacker_owner else -1.0
        # Zonas de despliegue de cada bando (para reordenar por formación) y la
        # formación activa de cada uno. Por defecto, mitades opuestas del campo.
        self.attacker_zone = attacker_zone or (1.0, field_w * 0.4, 1.0, field_h - 1.0)
        self.defender_zone = defender_zone or (
            field_w * 0.6, field_w - 1.0, 1.0, field_h - 1.0
        )
        self.formation = {attacker_owner: formations.LINE, defender_owner: formations.LINE}

        self.elapsed = 0.0
        self.over = False
        self.attack_events: list[tuple[int, int]] = []  # (atacante, objetivo) este step
        self.hit_events: list[tuple[int, int, str]] = []  # (atacante, objetivo, tag)

        # Factores de daño por bando (comida/XP, igual que _army_power de
        # battle.py): los setea build_tactical_battle desde los Army reales;
        # 1.0 (neutro) por defecto para construcción directa en tests.
        self._dmg_factor = {attacker_owner: 1.0, defender_owner: 1.0}
        self._troops0 = {
            attacker_owner: self._side_troops(attacker_owner, initial=True),
            defender_owner: self._side_troops(defender_owner, initial=True),
        }
        self._broken: set[int] = set()

        # Moral visible por bando (0..100) y modulador acumulado (grito/flanco/carga).
        self.morale: dict[int, float] = {attacker_owner: 100.0, defender_owner: 100.0}
        self._morale_bonus: dict[int, float] = {attacker_owner: 0.0, defender_owner: 0.0}
        self._recompute_morale()

        # Habilidades de comandante: tiempo activo restante y cooldown por bando.
        self.ability_active: dict[int, dict[str, float]] = {
            attacker_owner: {aid: 0.0 for aid in ABILITY_ORDER},
            defender_owner: {aid: 0.0 for aid in ABILITY_ORDER},
        }
        self.ability_cooldown: dict[int, dict[str, float]] = {
            attacker_owner: {aid: 0.0 for aid in ABILITY_ORDER},
            defender_owner: {aid: 0.0 for aid in ABILITY_ORDER},
        }
        self.ability_events: list[tuple[int, str]] = []
        self._pending_ability_events: list[tuple[int, str]] = []

    # --- consultas -------------------------------------------------------
    def _side_troops(self, owner: int, *, initial: bool = False) -> int:
        total = 0
        for u in self.units:
            if u.owner != owner:
                continue
            total += u.troops0 if initial else (u.troops if not u.fled else u.troops)
        return total

    def side_troops(self, owner: int) -> int:
        """Tropas vivas de un bando (incluye las que huyeron: sobreviven)."""
        return sum(u.troops for u in self.units if u.owner == owner and not u.dead)

    def is_attacker(self, owner: int) -> bool:
        return owner == self.attacker_owner

    def unit_by_id(self, uid: int) -> Unit | None:
        for u in self.units:
            if u.id == uid:
                return u
        return None

    # --- formaciones (fase de preparación) -------------------------------
    def set_formation(self, owner: int, formation: str) -> None:
        """Reordena las fichas de `owner` en su zona según `formation`.

        Pensado para la fase de preparación (antes de que arranque el combate):
        reubica las fichas, no mueve nada en pleno combate."""
        zone = self.attacker_zone if owner == self.attacker_owner else self.defender_zone
        facing = 1 if owner == self.attacker_owner else -1
        mine = [u for u in self.units if u.owner == owner]
        formations.arrange(
            mine, zone, facing=facing, formation=formation, classes=self.classes
        )
        self.formation[owner] = formation

    def formation_of(self, owner: int) -> str:
        return self.formation.get(owner, formations.LINE)

    # --- órdenes del jugador / IA ----------------------------------------
    def command(self, unit_ids, kind: OrderKind, target=None) -> None:
        """Asigna una orden a un grupo de fichas (las del jugador o la IA)."""
        for uid in unit_ids:
            u = self.unit_by_id(uid)
            if u is None or not u.active:
                continue
            if kind == "move":
                u.order = ("move", float(target[0]), float(target[1]))
            elif kind == "attack":
                u.order = ("attack", int(target))
            elif kind == "hold":
                u.order = ("hold",)
            else:
                u.order = None

    # --- habilidades de comandante ---------------------------------------
    def use_ability(self, owner: int, ability_id: str) -> bool:
        """Activa una habilidad de comandante si es válida y no está en cooldown."""
        if self.over or ability_id not in ABILITY_SPECS:
            return False
        if owner not in (self.attacker_owner, self.defender_owner):
            return False
        if self.ability_cooldown[owner][ability_id] > 0.0:
            return False
        spec = ABILITY_SPECS[ability_id]
        self.ability_active[owner][ability_id] = float(spec["duration"])
        self.ability_cooldown[owner][ability_id] = float(spec["cooldown"])
        if ability_id == "war_cry":
            self._morale_bonus[owner] = self._morale_bonus.get(owner, 0.0) + 12.0
            self._recompute_morale()
        ev = (owner, ability_id)
        self.ability_events.append(ev)
        self._pending_ability_events.append(ev)
        return True

    def ability_state(self, owner: int) -> dict[str, tuple[float, float]]:
        """Devuelve `{ability_id: (activo_restante, cooldown_restante)}`."""
        active = self.ability_active.get(owner)
        cooldown = self.ability_cooldown.get(owner)
        if active is None or cooldown is None:
            return {aid: (0.0, 0.0) for aid in ABILITY_ORDER}
        return {aid: (active[aid], cooldown[aid]) for aid in ABILITY_ORDER}

    def _ability_active(self, owner: int, ability_id: str) -> bool:
        return self.ability_active.get(owner, {}).get(ability_id, 0.0) > 0.0

    # --- paso de simulación ----------------------------------------------
    def step(self, dt: float) -> None:
        if self.over:
            return
        self._last_dt = dt
        self.attack_events.clear()
        self.hit_events.clear()
        self.ability_events = self._pending_ability_events
        self._pending_ability_events = []
        self.elapsed += dt
        self._update_break_state()
        for u in self.units:
            if not u.active:
                continue
            u.cooldown = max(0.0, u.cooldown - dt)
            self._update_unit(u, dt)
        self._tick_abilities(dt)
        self._recompute_morale()
        self._check_over()

    def _tick_abilities(self, dt: float) -> None:
        for owner in (self.attacker_owner, self.defender_owner):
            for aid in ABILITY_ORDER:
                self.ability_active[owner][aid] = max(
                    0.0, self.ability_active[owner][aid] - dt
                )
                self.ability_cooldown[owner][aid] = max(
                    0.0, self.ability_cooldown[owner][aid] - dt
                )

    def _recompute_morale(self) -> None:
        for owner in (self.attacker_owner, self.defender_owner):
            init = max(1, self._troops0[owner])
            base = 100.0 * (self.side_troops(owner) / init)
            self.morale[owner] = max(
                0.0, min(100.0, base + self._morale_bonus.get(owner, 0.0))
            )

    def _update_break_state(self) -> None:
        """Marca bandos quebrados (el defensor en fuerte nunca se quiebra)."""
        self._recompute_morale()
        umbral = self.tcfg["umbral_quiebre"]
        for owner in (self.attacker_owner, self.defender_owner):
            if owner in self._broken:
                continue
            if owner == self.defender_owner and self.defender_in_fort:
                continue  # atrincherado: pelea hasta morir
            init = max(1, self._troops0[owner])
            ratio_broke = (
                self._morale_bonus.get(owner, 0.0) <= 0.0
                and (self.side_troops(owner) / init) <= umbral
            )
            if self.morale[owner] <= umbral * 100.0 or ratio_broke:
                self._broken.add(owner)

    def _update_unit(self, u: Unit, dt: float) -> None:
        broken = u.owner in self._broken
        if broken:
            self._flee(u, dt)
            return
        target = self._resolve_target(u)
        if target is None:
            if u.order is None or u.order[0] != "move":
                u.charge_meter = max(0.0, u.charge_meter - dt * 0.25)
            return
        rng_atk = self._attack_range(u)
        dist = math.hypot(target.x - u.x, target.y - u.y)
        if dist <= rng_atk and self._can_hit(u, target):
            self._attack(u, target)
            u.charge_meter = max(0.0, u.charge_meter - dt * 0.25)
        else:
            self._advance_toward(u, target.x, target.y, dt)

    def _resolve_target(self, u: Unit) -> Unit | None:
        order = u.order
        if order is not None:
            if order[0] == "hold":
                return self._nearest_enemy(u, only_in_range=True)
            if order[0] == "attack":
                t = self.unit_by_id(order[1])
                if t is not None and t.active:
                    return t
                u.order = None  # objetivo muerto: vuelve a automático
            if order is not None and order[0] == "move":
                # En tránsito hacia un punto; pelea sólo si tiene a tiro.
                return self._move_or_fight(u)
        return self._nearest_enemy(u)

    def _move_or_fight(self, u: Unit) -> Unit | None:
        _, tx, ty = u.order
        if math.hypot(tx - u.x, ty - u.y) <= 0.4:
            u.order = None  # llegó: retoma automático
            return self._nearest_enemy(u)
        enemy = self._nearest_enemy(u, only_in_range=True)
        if enemy is not None:
            return enemy
        self._advance_toward(u, tx, ty, _MOVE_DT_SENTINEL)
        return None

    def _nearest_enemy(self, u: Unit, *, only_in_range: bool = False) -> Unit | None:
        best, best_d = None, math.inf
        rng_atk = self._attack_range(u)
        for other in self.units:
            if other.owner == u.owner or not other.active:
                continue
            d = math.hypot(other.x - u.x, other.y - u.y)
            if only_in_range and d > rng_atk:
                continue
            if d < best_d:
                best, best_d = other, d
        return best

    def _attack_range(self, u: Unit) -> float:
        if self.classes[u.class_id].ignora_bonus_fort:  # arquero: a distancia
            return self.tcfg["alcance_arquero"]
        return self.tcfg["alcance_cuerpo"]

    def _can_hit(self, u: Unit, target: Unit) -> bool:
        """El cuerpo a cuerpo no atraviesa muros; el arquero dispara por encima."""
        if self.classes[u.class_id].ignora_bonus_fort:
            return True
        return not self._segment_blocked(u.x, u.y, target.x, target.y)

    def _attack(self, u: Unit, target: Unit) -> None:
        if u.cooldown > 0:
            return
        base_cd = self.tcfg["cooldown_ataque"]
        cd = base_cd
        if u.class_id == "arquero" and self._ability_active(u.owner, "arrow_volley"):
            cd *= 0.62
        u.cooldown = cd
        unit = self.classes[u.class_id]
        terrain = (
            self.attacker_terrain if self.is_attacker(u.owner) else self.defender_terrain
        )
        bonus_terr = unit.bonus_terreno.get(terrain, 1.0)
        bonus_vs = unit.bonus_vs.get(target.class_id, 1.0)
        atk_faction = self.factions.get(u.owner)
        atk_fac_bonus = (
            atk_faction.bonus_ataque_clase.get(u.class_id, 1.0)
            if atk_faction is not None
            else 1.0
        )
        dps = (
            u.troops
            * unit.ataque
            * bonus_vs
            * bonus_terr
            * atk_fac_bonus
            * self._dmg_factor.get(u.owner, 1.0)
            * self.tcfg["escala_dano"]
        )
        if u.owner == self.defender_owner and self.defender_stance == "ambush":
            dps *= 1.20
        # Resistencia del objetivo: defensa * terreno * facción * fuerte/pueblo/postura.
        tgt_unit = self.classes[target.class_id]
        tgt_terrain = (
            self.attacker_terrain if self.is_attacker(target.owner) else self.defender_terrain
        )
        tgt_faction = self.factions.get(target.owner)
        tgt_fac_bonus = (
            tgt_faction.bonus_defensa_clase.get(target.class_id, 1.0)
            if tgt_faction is not None
            else 1.0
        )
        resist = (
            max(1.0, tgt_unit.defensa)
            * tgt_unit.bonus_terreno.get(tgt_terrain, 1.0)
            * tgt_fac_bonus
        )
        if target.owner == self.defender_owner and not unit.ignora_bonus_fort:
            if self.defender_in_fort:
                resist *= self.cfg["bonus_defensa_fort"]
            elif self.defender_in_town:
                resist *= self.cfg["bonus_defensa_town"]
        if (
            target.owner == self.defender_owner
            and not self.defender_in_fort
            and self.defender_stance == "entrench"
        ):
            resist *= 1.25
        damage = dps * base_cd / resist

        # Ventaja de altura para arqueros cerca de un risco.
        if unit.ignora_bonus_fort and self._near_feature(u.x, u.y, "rock_ridge", extra=1.2):
            damage *= 1.15
        # Grito de guerra: +20% daño de todas las fichas propias.
        if self._ability_active(u.owner, "war_cry"):
            damage *= 1.20
        # Carga de caballería y flanqueo cuerpo a cuerpo.
        is_charge = u.class_id == "caballero" and u.charge_meter >= 0.7
        if is_charge:
            damage *= 1.45
            u.charge_meter = 0.0
        is_flank = (
            not unit.ignora_bonus_fort
            and (u.x - target.x) * target.facing_x < -0.35
        )
        if is_flank:
            damage *= 1.25
        # Cobertura en arboleda para partisanos y arqueros.
        if target.class_id in ("partisano", "arquero") and self._in_feature(
            target.x, target.y, "tree_grove"
        ):
            damage *= 0.85
        # Muro de escudos: infantería y partisanos reciben menos daño.
        if target.class_id in ("soldado", "partisano") and self._ability_active(
            target.owner, "shield_wall"
        ):
            damage *= 0.65

        target.hp -= damage
        tag = "charge" if is_charge else ("flank" if is_flank else "")
        if is_charge:
            self._morale_bonus[target.owner] = self._morale_bonus.get(target.owner, 0.0) - 2.0
        if is_flank:
            self._morale_bonus[target.owner] = self._morale_bonus.get(target.owner, 0.0) - 1.2
        self.attack_events.append((u.id, target.id))
        self.hit_events.append((u.id, target.id, tag))
        if target.hp <= 0 and target.target_id == u.id:
            target.target_id = None

    def _flee(self, u: Unit, dt: float) -> None:
        """Bando quebrado: corre hacia su borde y abandona el campo."""
        edge_x = -2.0 if self.is_attacker(u.owner) else self.field_w + 2.0
        self._advance_toward(u, edge_x, u.y, dt, avoid_walls=False)
        if not (0.0 <= u.x <= self.field_w):
            u.fled = True

    def _in_feature(self, x: float, y: float, kind: str) -> bool:
        for feat in self.obstacles:
            if feat.kind == kind and math.hypot(x - feat.x, y - feat.y) <= feat.radius:
                return True
        return False

    def _near_feature(self, x: float, y: float, kind: str, *, extra: float = 0.0) -> bool:
        for feat in self.obstacles:
            if feat.kind == kind and math.hypot(x - feat.x, y - feat.y) <= feat.radius + extra:
                return True
        return False

    def _terrain_speed_mult(self, u: Unit) -> float:
        mult = 1.0
        if u.class_id != "partisano" and self._in_feature(u.x, u.y, "bog_pool"):
            mult *= 0.60
        if u.class_id == "caballero" and self._in_feature(u.x, u.y, "tree_grove"):
            mult *= 0.65
        return mult

    def _advance_toward(
        self, u: Unit, tx: float, ty: float, dt: float, *, avoid_walls: bool = True
    ) -> None:
        if dt is _MOVE_DT_SENTINEL:
            dt = self._last_dt
        terr_mult = self._terrain_speed_mult(u)
        speed = self.classes[u.class_id].velocidad * self.tcfg["escala_velocidad"] * terr_mult
        if self._ability_active(u.owner, "war_cry"):
            speed *= 1.25
        dx, dy = tx - u.x, ty - u.y
        norm = math.hypot(dx, dy) or 1.0
        vx, vy = dx / norm, dy / norm
        # Si hay muralla y el destino está del otro lado, encaminar por la puerta.
        if avoid_walls and self.walls and self._needs_gate(u, tx, ty):
            gx, gy = self._nearest_gate(u)
            gdx, gdy = gx - u.x, gy - u.y
            gnorm = math.hypot(gdx, gdy) or 1.0
            vx, vy = gdx / gnorm, gdy / gnorm
        sx, sy = self._separation(u)
        vx += sx
        vy += sy
        step = speed * dt
        ox, oy = u.x, u.y
        nx, ny = ox + vx * step, oy + vy * step
        nx, ny = self._slide(ox, oy, nx, ny, avoid_walls)
        nx, ny = self._slide_obstacles(ox, oy, nx, ny, avoid_walls)
        u.x = min(max(nx, -2.0), self.field_w + 2.0)
        u.y = min(max(ny, 0.0), self.field_h)
        dx_moved = u.x - ox
        dy_moved = u.y - oy
        moved = math.hypot(dx_moved, dy_moved)
        if abs(dx_moved) > 0.01:
            target_dir = 1.0 if dx_moved > 0 else -1.0
            u.facing_x += (target_dir - u.facing_x) * min(1.0, dt * 10.0)
        if u.class_id == "caballero":
            if terr_mult >= 1.0 and moved > 0.01:
                u.charge_meter = min(1.0, u.charge_meter + moved / 3.0)
            else:
                u.charge_meter = max(0.0, u.charge_meter - dt * 0.35)

    def _separation(self, u: Unit) -> tuple[float, float]:
        radius = self.tcfg["separacion_radio"]
        force = self.tcfg["separacion_fuerza"]
        px = py = 0.0
        for other in self.units:
            if other is u or not other.active or other.owner != u.owner:
                continue
            dx, dy = u.x - other.x, u.y - other.y
            d = math.hypot(dx, dy)
            if 0 < d < radius:
                push = (radius - d) / radius
                px += (dx / d) * push
                py += (dy / d) * push
        return px * force, py * force

    # --- muros / puerta ---------------------------------------------------
    def _is_wall(self, x: float, y: float) -> bool:
        return (int(x), int(y)) in self.walls

    def _slide(self, ox, oy, nx, ny, avoid_walls):
        if not avoid_walls or not self.walls:
            return nx, ny
        if not self._is_wall(nx, ny):
            return nx, ny
        if not self._is_wall(nx, oy):  # desliza en X
            return nx, oy
        if not self._is_wall(ox, ny):  # desliza en Y
            return ox, ny
        return ox, oy  # trabado

    def _slide_obstacles(
        self, ox: float, oy: float, nx: float, ny: float, avoid_walls: bool
    ) -> tuple[float, float]:
        """Desliza suavemente alrededor de los riscos infranqueables (`rock_ridge`)."""
        if not avoid_walls or not self.obstacles:
            return nx, ny
        step_len = math.hypot(nx - ox, ny - oy)
        cx, cy = nx, ny
        for _ in range(2):
            adjusted = False
            for feat in self.obstacles:
                if feat.kind != "rock_ridge":
                    continue
                dx, dy = cx - feat.x, cy - feat.y
                dist = math.hypot(dx, dy)
                if dist >= feat.radius:
                    continue
                adjusted = True
                if dist < 1e-6:
                    dx, dy = ox - feat.x, oy - feat.y
                    dist = math.hypot(dx, dy)
                    if dist < 1e-6:
                        dx, dy, dist = 1.0, 0.0, 1.0
                ux, uy = dx / dist, dy / dist
                if step_len > 1e-6:
                    mvx, mvy = (nx - ox) / step_len, (ny - oy) / step_len
                    t1x, t1y = -uy, ux
                    t2x, t2y = uy, -ux
                    dot1 = mvx * t1x + mvy * t1y
                    dot2 = mvx * t2x + mvy * t2y
                    if abs(dot1 - dot2) < 1e-4:
                        mid_y = self.field_h * 0.5
                        tx, ty = (
                            (t1x, t1y)
                            if abs((feat.y + t1y) - mid_y) <= abs((feat.y + t2y) - mid_y)
                            else (t2x, t2y)
                        )
                    elif dot1 > dot2:
                        tx, ty = t1x, t1y
                    else:
                        tx, ty = t2x, t2y
                    cx = ox + tx * step_len
                    cy = oy + ty * step_len
                    dx, dy = cx - feat.x, cy - feat.y
                    dist = math.hypot(dx, dy) or 1.0
                    if dist < feat.radius:
                        cx = feat.x + (dx / dist) * (feat.radius + 1e-3)
                        cy = feat.y + (dy / dist) * (feat.radius + 1e-3)
                else:
                    cx = feat.x + ux * (feat.radius + 1e-3)
                    cy = feat.y + uy * (feat.radius + 1e-3)
            if not adjusted:
                break
        return cx, cy

    def _inside_walls(self, x: float, y: float) -> bool:
        if not self.walls:
            return False
        xs = [c[0] for c in self.walls]
        ys = [c[1] for c in self.walls]
        return min(xs) < x < max(xs) and min(ys) < y < max(ys)

    def _needs_gate(self, u: Unit, tx: float, ty: float) -> bool:
        # Encaminar por la puerta sólo si cruzar de afuera hacia adentro.
        return self._inside_walls(tx, ty) and not self._inside_walls(u.x, u.y)

    def _nearest_gate(self, u: Unit) -> tuple[float, float]:
        best, best_d = (self.field_w / 2, self.field_h / 2), math.inf
        for gx, gy in self.gate_cells:
            d = math.hypot(gx + 0.5 - u.x, gy + 0.5 - u.y)
            if d < best_d:
                best, best_d = (gx + 0.5, gy + 0.5), d
        return best

    def _segment_blocked(self, x0, y0, x1, y1) -> bool:
        if not self.walls:
            return False
        steps = int(math.hypot(x1 - x0, y1 - y0) * 2) + 1
        for i in range(1, steps):
            t = i / steps
            if self._is_wall(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t):
                return True
        return False

    # --- fin de la batalla -----------------------------------------------
    def _check_over(self) -> None:
        atk = self.side_active(self.attacker_owner)
        dfn = self.side_active(self.defender_owner)
        if atk == 0 or dfn == 0 or self.elapsed >= self.tcfg["duracion_max"]:
            self.over = True

    def side_active(self, owner: int) -> int:
        """Tropas que siguen en el campo peleando (sin muertas ni huidas)."""
        return sum(u.troops for u in self.units if u.owner == owner and u.active)

    @property
    def finished(self) -> bool:
        return self.over

    def outcome(self) -> BattleOutcome:
        atk_alive = self.side_troops(self.attacker_owner)
        def_alive = self.side_troops(self.defender_owner)
        atk_broke = self.attacker_owner in self._broken
        def_broke = self.defender_owner in self._broken
        if def_alive == 0 and atk_alive > 0:
            return BattleOutcome.ATTACKER_WINS
        if atk_alive == 0 and def_alive > 0:
            return BattleOutcome.DEFENDER_WINS
        if atk_alive == 0 and def_alive == 0:
            return BattleOutcome.DRAW
        if atk_broke:
            return BattleOutcome.ATTACKER_RETREATS
        if def_broke:
            return BattleOutcome.DEFENDER_RETREATS
        # Corte por tiempo con ambos vivos: clasifica por ratio de tropas.
        ratio = atk_alive / max(def_alive, 1e-9)
        return _classify(ratio, self.cfg)

    def to_battle_result(self) -> BattleResult:
        """Traduce el estado final a un BattleResult que el core aplica."""
        outcome = self.outcome()
        attacker_losses = self._losses(self.attacker_owner)
        defender_losses = self._losses(self.defender_owner)
        attacker_xp, defender_xp = _xp_deltas(outcome, self.cfg)
        return BattleResult(
            outcome=outcome,
            attacker_losses=attacker_losses,
            defender_losses=defender_losses,
            attacker_xp_delta=attacker_xp,
            defender_xp_delta=defender_xp,
        )

    def _losses(self, owner: int) -> dict[str, int]:
        initial: dict[str, int] = {}
        survivors: dict[str, int] = {}
        for u in self.units:
            if u.owner != owner:
                continue
            initial[u.class_id] = initial.get(u.class_id, 0) + u.troops0
            survivors[u.class_id] = survivors.get(u.class_id, 0) + u.troops
        return {
            cid: max(0, initial[cid] - survivors.get(cid, 0))
            for cid in initial
            if initial[cid] - survivors.get(cid, 0) > 0
        }


# Centinela para reutilizar el último dt dentro de _move_or_fight.
_MOVE_DT_SENTINEL = object()
# Atributo de instancia con el dt del paso actual (lo setea step indirectamente).
TacticalBattle._last_dt = 1 / 60  # type: ignore[attr-defined]


def build_tactical_battle(
    attacker: Army,
    defender: Army,
    world: WorldMap,
    classes: dict[str, UnitClass],
    battle_config: dict,
    rng: random.Random,
    *,
    attacker_faction: Faction | None = None,
    defender_faction: Faction | None = None,
) -> TacticalBattle:
    """Arma una TacticalBattle a partir de los dos ejércitos del core.

    Lee el terreno de cada bando, si el defensor está en fuerte/pueblo y, en
    ese caso, monta una muralla rectangular con una puerta del lado del
    atacante. Despliega las fichas (cada una con tropas exactas para mapear
    bajas) en zonas opuestas del campo.
    """
    tcfg = battle_config["tactico"]
    w, h = tcfg["campo_ancho"], tcfg["campo_alto"]
    defender_in_fort = world.fort_at(defender.position) is not None
    defender_in_town = world.town_at(defender.position) is not None

    attacker_terrain = world.terrain_at(attacker.position).value
    defender_terrain = world.terrain_at(defender.position).value
    walls: set[tuple[int, int]] = set()
    gate: list[tuple[int, int]] = []
    obstacles: tuple[FieldFeature, ...] = ()
    if defender_in_fort:
        walls, gate = _castle_layout(w, h)
    else:
        obstacles = _generate_obstacles(
            w, h, defender_terrain, attacker_terrain, rng
        )

    units: list[Unit] = []
    next_id = 0
    # Atacante en el campo de la izquierda; defensor enfrente (o en el patio
    # del fuerte, a la derecha, detrás de la muralla).
    if defender_in_fort:
        fx0 = min(c[0] for c in walls)
        fx1 = max(c[0] for c in walls)
        fy0 = min(c[1] for c in walls)
        fy1 = max(c[1] for c in walls)
        attacker_zone = (1.0, max(2.0, fx0 - 2.5), 2.0, h - 2.0)
        defender_zone = (fx0 + 1.5, fx1 - 0.5, fy0 + 1.5, fy1 - 0.5)
    else:
        attacker_zone = (2.0, w * 0.28, 1.5, h - 1.5)
        defender_zone = (w * 0.72, w - 2.0, 1.5, h - 1.5)
    next_id = _deploy(attacker, classes, tcfg, units, next_id, zone=attacker_zone)
    _deploy(defender, classes, tcfg, units, next_id, zone=defender_zone)

    battle = TacticalBattle(
        attacker_owner=attacker.owner,
        defender_owner=defender.owner,
        units=units,
        classes=classes,
        battle_config=battle_config,
        attacker_terrain=attacker_terrain,
        defender_terrain=defender_terrain,
        defender_in_fort=defender_in_fort,
        defender_in_town=defender_in_town,
        field_w=w,
        field_h=h,
        walls=frozenset(walls),
        gate_cells=tuple(gate),
        obstacles=obstacles,
        attacker_zone=attacker_zone,
        defender_zone=defender_zone,
        rng=rng,
        attacker_faction=attacker_faction,
        defender_faction=defender_faction,
        defender_stance=defender.stance,
    )
    # Factores de daño comida/XP reales de cada Army (igual que _army_power).
    battle._dmg_factor = {
        attacker.owner: _supply(attacker, battle_config),
        defender.owner: _supply(defender, battle_config),
    }
    # Formación inicial: línea para ambos bandos (la IA del rival puede cambiar
    # la suya en la preparación; el humano elige con 1/2/3/4).
    battle.set_formation(attacker.owner, formations.LINE)
    battle.set_formation(defender.owner, formations.LINE)
    return battle


def _supply(army: Army, cfg: dict) -> float:
    food_min = cfg["factor_comida_min"]
    xp_min = cfg["factor_xp_min"]
    f = food_min + (1.0 - food_min) * min(army.food, 100) / 100
    x = xp_min + (1.0 - xp_min) * min(army.xp, 100) / 100
    return f * x


def _deploy(army, classes, tcfg, units, next_id, *, zone) -> int:
    """Crea las fichas de un ejército dentro de `zone` (x0,x1,y0,y1).

    Las coloca en el centro de la zona; la formación (línea por defecto) las
    reordena después, así el despliegue es determinista (sin RNG)."""
    x0, x1, y0, y1 = zone
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    total = army.total_troops
    if total <= 0:
        return next_id
    per_token = max(
        tcfg["tropas_por_ficha"],
        math.ceil(total / max(1, tcfg["max_fichas_por_bando"])),
    )
    for class_id, count in army.composition.items():
        if count <= 0:
            continue
        n_tokens = max(1, math.ceil(count / per_token))
        base = count // n_tokens
        extra = count - base * n_tokens
        for i in range(n_tokens):
            troops = base + (1 if i < extra else 0)
            if troops <= 0:
                continue
            x, y = cx, cy
            units.append(
                Unit(
                    id=next_id,
                    owner=army.owner,
                    class_id=class_id,
                    troops0=troops,
                    hp=float(troops),
                    max_hp=float(troops),
                    x=x,
                    y=y,
                )
            )
            next_id += 1
    return next_id


def _generate_obstacles(
    w: int,
    h: int,
    defender_terrain: str,
    attacker_terrain: str,
    rng: random.Random,
) -> tuple[FieldFeature, ...]:
    """Genera rasgos deterministas en la franja central del campo abierto.

    Usa el terreno del defensor (con fallback al del atacante). Llanura y
    puentes dejan el campo completamente despejado."""
    spec = _TERRAIN_FEATURES.get(defender_terrain) or _TERRAIN_FEATURES.get(attacker_terrain)
    if spec is None:
        return ()
    kind, count, (r_min, r_max) = spec
    x_min, x_max = 0.30 * w, 0.70 * w
    y_min = min(1.5, h * 0.25)
    y_max = max(h - 1.5, h * 0.75)
    placed: list[FieldFeature] = []
    for _ in range(count):
        radius = round(rng.uniform(r_min, r_max), 3)
        best_pos: tuple[float, float] | None = None
        best_clearance = -math.inf
        for _attempt in range(20):
            x = round(rng.uniform(x_min, x_max), 3)
            y = round(rng.uniform(y_min, y_max), 3)
            if not placed:
                best_pos = (x, y)
                break
            clearance = min(
                math.hypot(x - other.x, y - other.y) - (radius + other.radius)
                for other in placed
            )
            if clearance >= 0.0:
                best_pos = (x, y)
                break
            if clearance > best_clearance:
                best_clearance = clearance
                best_pos = (x, y)
        px, py = best_pos if best_pos is not None else (
            round((x_min + x_max) * 0.5, 3),
            round((y_min + y_max) * 0.5, 3),
        )
        placed.append(FieldFeature(kind=kind, x=px, y=py, radius=radius))
    return tuple(placed)


def _castle_layout(w: int, h: int) -> tuple[set[tuple[int, int]], list[tuple[int, int]]]:
    """Muralla rectangular alineada con el dibujo del fuerte.

    Frente (con la **puerta principal**) hacia la izquierda, por donde llega el
    atacante; interior (patio del defensor) a la derecha. Las fracciones están
    calibradas al asset `fondo-batalla-fuerte.png` (fuerte a la derecha-centro,
    puerta mirando a la izquierda).
    """
    x0, x1 = max(2, int(w * 0.46)), w - 2   # muro frontal (puerta) .. muro trasero
    y0, y1 = 1, h - 2
    walls: set[tuple[int, int]] = set()
    for x in range(x0, x1 + 1):
        walls.add((x, y0))
        walls.add((x, y1))
    for y in range(y0, y1 + 1):
        walls.add((x0, y))
        walls.add((x1, y))
    # Puerta: dos celdas en el centro del muro frontal (lado atacante).
    gate_y = (y0 + y1) // 2
    gate = [(x0, gate_y), (x0, gate_y + 1)]
    for cell in gate:
        walls.discard(cell)
    return walls, gate
