"""Estado de la partida y motor de turnos.

Fases de un turno (orden fijo, determinista dada la seed):

1. Órdenes      — cada jugador asigna paths a sus ejércitos y/o crea
                  ejércitos desde la reserva de sus fuertes (UI o AI).
2. Movimiento   — avance según velocidad y costo de terreno, en orden de id
                  de ejército. Intentar entrar al tile de un enemigo detiene
                  a ambos y encola una batalla. Un aliado en el paso detiene
                  la marcha pero NO cancela la ruta: el ejército espera y
                  sigue cuando el tile se libera (turnos siguientes).
3. Batallas     — se resuelven todas las encoladas (core.battle). El bando
                  que pierde o se retira abandona su tile si sobrevive,
                  salvo que esté en un fuerte: la retirada solo ocurre en
                  campo abierto.
4. Captura      — fort/town con un ejército encima pasa a su dueño; la
                  reserva de un fuerte capturado se pierde.
5. Producción   — towns: +comida al stock del dueño; forts: producen tropas
                  según comida disponible que se ACUMULAN en la reserva del
                  fuerte (no salen al mapa solas). El orden entre los fuertes
                  de un jugador rota por turno, así los capturados también
                  producen cuando la comida escasea.
6. Recuperación — XP según ubicación, comida de los ejércitos; un ejército
                  en fuerte propio se reabastece de la reserva hasta
                  max_army_size y come del stock; en pueblo propio come
                  directo del pueblo (sin stock); los ejércitos con XP <= 0
                  o sin tropas se eliminan (cruz en el mapa).
7. Victoria     — se evalúa la condición activa (core.victory).

Dos ejércitos nunca comparten tile (ni aliados, v1): un tile ocupado
detiene el movimiento.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from wom.core.army import AMBUSH_TERRAINS, STANCES, Army
from wom.core.battle import (
    ATTACKER_FALLS_BACK,
    DEFENDER_FALLS_BACK,
    BattleResult,
    resolve_battle,
)
from wom.core.config import (
    Faction,
    UnitClass,
    load_factions,
    load_game_config,
    load_unit_classes,
)
from wom.core.hexgrid import are_adjacent, hex_distance, hex_opposite_pairs
from wom.core.mapgen import MapParams, generate_map
from wom.core.pathfind import army_terrain_costs
from wom.core.orders import (
    CreateArmyOrder,
    MergeArmyOrder,
    Order,
    SetStanceOrder,
    SplitArmyOrder,
    TransferTroopsOrder,
)
from wom.core.victory import VictoryMode, VictoryResult, check_victory
from wom.core.vision import visible_hexes
from wom.core.worldmap import Coord, Fort, WorldMap


@dataclass
class Player:
    id: int
    name: str
    is_ai: bool = False
    food: int = 0  # stock de comida (producido por towns, consumido por forts)
    # Nivel de la AI (facil/medio/dificil) si is_ai; lo persiste el savegame
    # para reconstruir el AIPlayer al cargar la partida.
    ai_level: str | None = None
    # Tropas propias perdidas en toda la partida (bajas en batalla y
    # ejércitos disueltos); lo muestra el HUD.
    troops_lost: int = 0
    # Facción elegida (id en factions.json; "" ⇒ sin facción / clásico).
    faction: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "is_ai": self.is_ai,
            "food": self.food,
            "ai_level": self.ai_level,
            "troops_lost": self.troops_lost,
            "faction": self.faction,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Player":
        return cls(
            id=data["id"],
            name=data["name"],
            is_ai=data.get("is_ai", False),
            food=data.get("food", 0),
            ai_level=data.get("ai_level"),
            troops_lost=data.get("troops_lost", 0),
            faction=data.get("faction", ""),
        )


@dataclass
class Game:
    """Estado completo de una partida. Serializable a savegame JSON."""

    world: WorldMap
    players: list[Player]
    armies: list[Army]
    classes: dict[str, UnitClass]
    config: dict
    victory_mode: VictoryMode
    rng: random.Random
    seed: int
    turn: int = 0
    # Tope de turnos configurable (lo fija el host en una partida en red). Si
    # se alcanza, la partida termina con un desempate por territorio/tropas, en
    # cualquier modo de victoria. None ⇒ sin tope explícito (en modo TIME se usa
    # el default de config; en otros modos no hay límite, como un jugador).
    turn_limit: int | None = None
    # Batallas libradas en toda la partida (acumulado, todas las facciones).
    # Se serializa para mostrarlo en la pantalla de fin de partida.
    battles_fought: int = 0
    # Cruces de ejércitos muertos: (x, y, turno de la muerte). La UI las
    # desvanece con la edad y el core las purga tras `turnos_cruz` turnos.
    crosses: list[tuple[int, int, int]] = field(default_factory=list)
    next_army_id: int = 0
    # Batallas del último turno: (posición del defensor, nombre del resultado).
    # Lo consumen la UI (feedback al jugador) y el debug de la AI.
    last_battles: list[tuple[Coord, str]] = field(default_factory=list)
    # Choques del último turno: (id atacante, id defensor) por batalla, y
    # quiénes se retiraron tras pelear. Los consume la animación de batalla
    # de la UI; transitorios como last_battles, no se serializan.
    last_clashes: list[tuple[int, int]] = field(default_factory=list)
    last_retreats: set[int] = field(default_factory=set)
    # Recorrido del último turno: army_id → tiles pisados en orden (posición
    # inicial primero, retirada incluida). Lo consume la UI para animar el
    # movimiento; transitorio como last_battles, no se serializa.
    last_moves: dict[int, list[Coord]] = field(default_factory=dict)
    # Telemetría transitoria del último turno para feedback visual en la UI
    # (capturas, bajas efectivas y producción); no se serializa.
    last_captures: list[tuple[Coord, int, str]] = field(default_factory=list)
    last_casualties: list[tuple[Coord, int, int]] = field(default_factory=list)
    last_production: list[tuple[Coord, int, str]] = field(default_factory=list)
    _battle_queue: list[tuple[int, int]] = field(default_factory=list)
    # Facciones cargadas desde data/config/factions.json (no se serializan).
    factions: dict[str, Faction] = field(default_factory=load_factions)
    # Niebla de guerra opcional y hexes explorados por jugador.
    fog_of_war: bool = False
    explored: dict[int, set[Coord]] = field(default_factory=dict)

    @classmethod
    def new(
        cls,
        map_params: MapParams,
        players: list[Player],
        victory_mode: VictoryMode = VictoryMode.TOTAL,
        *,
        fog_of_war: bool = False,
    ) -> "Game":
        """Crea una partida nueva: genera el mapa y los ejércitos iniciales."""
        seed = map_params.seed if map_params.seed is not None else random.randrange(2**32)
        rng = random.Random(seed)
        world = generate_map(map_params, rng)
        game = cls(
            world=world,
            players=players,
            armies=[],
            classes=load_unit_classes(),
            config=load_game_config(),
            victory_mode=victory_mode,
            rng=rng,
            seed=seed,
            fog_of_war=fog_of_war,
        )
        for player in game.players:
            faction = game.factions.get(player.faction)
            extra = faction.comida_extra if faction is not None else 0
            player.food = game.config["comida_inicial"] + extra
        game._spawn_initial_armies()
        if game.fog_of_war:
            game.update_vision()
        return game

    @classmethod
    def from_setup(
        cls,
        world: WorldMap,
        players: list[Player],
        army_specs: list[dict],
        victory_mode: VictoryMode = VictoryMode.TOTAL,
        seed: int | None = None,
        *,
        fog_of_war: bool = False,
    ) -> "Game":
        """Crea una partida nueva (turno 0) a partir de un mapa ya armado.

        Lo usan los escenarios y los mapas del editor: el mundo, los sitios y
        las tropas vienen dados (no se generan al azar). Cada `army_specs` es
        un dict con `owner`, `position` y `composition` (y `xp`/`food`/`stance`
        opcionales); a cada ejército se le asigna un id fresco. El RNG arranca
        sembrado (seed aleatoria si no se da una) como cualquier partida nueva.
        """
        seed = seed if seed is not None else random.randrange(2**32)
        rng = random.Random(seed)
        game = cls(
            world=world,
            players=players,
            armies=[],
            classes=load_unit_classes(),
            config=load_game_config(),
            victory_mode=victory_mode,
            rng=rng,
            seed=seed,
            fog_of_war=fog_of_war,
        )
        for player in game.players:
            faction = game.factions.get(player.faction)
            extra = faction.comida_extra if faction is not None else 0
            player.food = game.config["comida_inicial"] + extra
        for spec in army_specs:
            composition = {c: n for c, n in dict(spec["composition"]).items() if n > 0}
            if not composition:
                continue
            army = game.spawn_army(spec["owner"], tuple(spec["position"]), composition)
            if "xp" in spec:
                army.xp = spec["xp"]
            if "food" in spec:
                army.food = spec["food"]
            stance = spec.get("stance")
            if stance in STANCES:
                army.stance = stance
        if game.fog_of_war:
            game.update_vision()
        return game

    # --- fases del turno -------------------------------------------------

    def run_turn(self, orders: list[Order]) -> VictoryResult:
        """Ejecuta un turno completo y devuelve el estado de victoria.

        Es la suma de `begin_turn` + resolver cada batalla con `resolve_battle`
        (determinista) + `finish_turn`. La UI single-player conduce esas piezas
        por separado para intercalar el combate táctico, pero red/headless/IA
        usan este camino monolítico, que es el invariante determinista.
        """
        pending = self.begin_turn(orders)
        for attacker_id, defender_id in pending:
            self.resolve_one_battle(attacker_id, defender_id)
        return self.finish_turn()

    def begin_turn(self, orders: list[Order]) -> list[tuple[int, int]]:
        """Primera mitad del turno: aplica órdenes y mueve los ejércitos.

        Deja `_battle_queue` armado y devuelve sus pares (atacante, defensor)
        como lista. La UI los consume uno a uno con `resolve_one_battle` para
        poder abrir el combate táctico entre medio.
        """
        self.last_battles.clear()
        self.last_clashes.clear()
        self.last_retreats.clear()
        self.last_moves.clear()
        self.last_captures.clear()
        self.last_casualties.clear()
        self.last_production.clear()
        self._battle_queue.clear()
        self._apply_orders(orders)
        self._move_armies()
        return list(self._battle_queue)

    def finish_turn(self) -> VictoryResult:
        """Segunda mitad del turno: captura, producción, recuperación,
        avance del contador de turno y chequeo de victoria."""
        self._battle_queue.clear()
        self._capture()
        self._produce()
        self._recover()
        self.turn += 1
        self._fade_crosses()
        if self.fog_of_war:
            self.update_vision()
        return check_victory(self, self.victory_mode)

    def _spawn_initial_armies(self) -> None:
        """Un ejército inicial (de config) en el fuerte de cada jugador."""
        initial = self.config["ejercito_inicial"]
        for fort in self.world.forts:
            if fort.owner >= 0:
                self.spawn_army(fort.owner, fort.position, dict(initial))

    def _apply_orders(self, orders: list[Order]) -> None:
        # Las reorganizaciones (crear/fusionar/dividir) se aplican antes que
        # las posturas y los paths: cambian qué ejércitos existen, y las
        # SetStanceOrder/MoveOrder restantes actúan sobre el estado final.
        stances: list[SetStanceOrder] = []
        moves = []
        for order in orders:
            if isinstance(order, CreateArmyOrder):
                self._create_army_from_fort(order.position)
            elif isinstance(order, MergeArmyOrder):
                self.merge_armies(order.source_id, order.target_id)
            elif isinstance(order, SplitArmyOrder):
                self.split_army(order.source_id, dict(order.composition))
            elif isinstance(order, TransferTroopsOrder):
                self.transfer_troops(
                    order.source_id, order.target_id, dict(order.composition)
                )
            elif isinstance(order, SetStanceOrder):
                stances.append(order)
            else:
                moves.append(order)
        for order in stances:
            self.set_stance(order.army_id, order.stance)
        for order in moves:
            army = self.army_by_id(order.army_id)
            if army is not None and not army.is_destroyed:
                if order.path and army.stance in ("entrench", "ambush"):
                    army.stance = "normal"
                army.path = list(order.path)

    def _create_army_from_fort(self, position: Coord) -> None:
        """Ejecuta una CreateArmyOrder si sigue siendo válida."""
        fort = self.world.fort_at(position)
        if (
            fort is None
            or fort.owner < 0
            or fort.reserve_total <= 0
            or self.army_at(position) is not None
        ):
            return
        army = self.spawn_army(fort.owner, position, {})
        self._resupply(fort, army)

    def _move_armies(self) -> None:
        base_costs = self.config["costo_terreno"]
        class_costs = self.config.get("costo_terreno_clase")
        for army in sorted(self.armies, key=lambda a: a.id):
            if army.is_destroyed or not army.path:
                continue
            terrain_costs = army_terrain_costs(base_costs, army.composition, class_costs)
            points = army.speed(self.classes)
            while army.path and points > 0:
                step = army.path[0]
                if not self.world.can_step(army.position, step):
                    army.path.clear()  # path inválido (incluye salir de un
                    break               # puente por el lateral): se descarta
                cost = terrain_costs[self.world.terrain_at(step).value]
                if cost > points:
                    break  # sin puntos para este tile; sigue el próximo turno
                occupant = self.army_at(step)
                if occupant is not None:
                    if occupant.owner != army.owner:
                        # Enemigo: batalla; las rutas de ambos se cancelan
                        # (lo que siga lo decide el resultado del combate).
                        self._battle_queue.append((army.id, occupant.id))
                        occupant.path.clear()
                        army.path.clear()
                    # Aliado: espera sin perder la ruta; si el otro se corre
                    # (este turno o el próximo) la marcha continúa sola.
                    break
                if self._is_pinned(army):
                    # Trabado por enemigos en lados opuestos: no puede escapar
                    # a un tile libre. Solo le queda atacar a quienes lo
                    # rodean (rama de arriba) o pasar el turno.
                    army.path.clear()
                    break
                self._record_move(army.id, army.position, step)
                army.position = step
                army.path.pop(0)
                points -= cost

    def resolve_one_battle(
        self,
        attacker_id: int,
        defender_id: int,
        result: BattleResult | None = None,
    ) -> None:
        """Resuelve una batalla de la cola y aplica sus efectos.

        Si `result` es None la resuelve con `resolve_battle` (camino
        determinista por seed). Si se le pasa un `BattleResult` ya armado —el
        que produce el combate táctico de la UI— lo aplica igual: bajas, XP,
        retiradas y muertes pasan por la misma maquinaria, así el core sigue
        siendo la autoridad y el zoom solo elige el resultado.
        """
        attacker = self.army_by_id(attacker_id)
        defender = self.army_by_id(defender_id)
        if attacker is None or defender is None:
            return  # destruido en una batalla previa de este turno
        if result is None:
            result = resolve_battle(
                attacker, defender, self.world, self.classes,
                self.config["batalla"], self.rng,
                attacker_faction=self.faction_of(attacker.owner),
                defender_faction=self.faction_of(defender.owner),
            )
        # La emboscada se revela al entrar en combate (solo aplica en ese choque).
        if defender.stance == "ambush":
            defender.stance = "normal"
        self.last_battles.append((defender.position, result.outcome.name))
        self.last_clashes.append((attacker.id, defender.id))
        self.battles_fought += 1
        atk_pos = attacker.position
        def_pos = defender.position
        atk_lost = attacker.apply_losses(result.attacker_losses)
        def_lost = defender.apply_losses(result.defender_losses)
        self.players[attacker.owner].troops_lost += atk_lost
        self.players[defender.owner].troops_lost += def_lost
        if atk_lost > 0:
            self.last_casualties.append((atk_pos, attacker.owner, atk_lost))
        if def_lost > 0:
            self.last_casualties.append((def_pos, defender.owner, def_lost))
        attacker.xp += result.attacker_xp_delta
        defender.xp += result.defender_xp_delta
        if result.outcome in ATTACKER_FALLS_BACK:
            self._retreat(attacker, defender.position)
        if result.outcome in DEFENDER_FALLS_BACK:
            self._retreat(defender, attacker.position)
        for army in (attacker, defender):
            if army.is_destroyed:
                self._kill(army)

    def _retreat(self, army: Army, enemy_pos: Coord) -> None:
        """Mueve al ejército al tile vecino libre más alejado del enemigo.

        La retirada solo ocurre en campo abierto: un ejército dentro de un
        fuerte mantiene la posición aunque pierda (defiende hasta el final).
        """
        if army.is_destroyed:
            return
        if self.world.fort_at(army.position) is not None:
            return  # atrincherado: no abandona el fuerte
        options = [
            pos for pos in self.world.neighbors(army.position) if self.army_at(pos) is None
        ]
        if not options:
            return  # rodeado: se queda y probablemente vuelva a pelear
        far = max(hex_distance(pos, enemy_pos) for pos in options)
        destination = self.rng.choice(
            [pos for pos in options if hex_distance(pos, enemy_pos) == far]
        )
        self.last_retreats.add(army.id)
        self._record_move(army.id, army.position, destination)
        army.position = destination

    def _record_move(self, army_id: int, origin: Coord, dest: Coord) -> None:
        """Acumula el recorrido del turno (para la animación de la UI)."""
        self.last_moves.setdefault(army_id, [origin]).append(dest)

    def _capture(self) -> None:
        for site in (*self.world.forts, *self.world.towns):
            occupant = self.army_at(site.position)
            if occupant is not None and occupant.owner != site.owner:
                site.owner = occupant.owner
                if isinstance(site, Fort):
                    site.reserve = {}  # la guarnición en reserva se dispersa
                    kind = "fort"
                else:
                    kind = "town"
                self.last_captures.append((site.position, occupant.owner, kind))

    def _produce(self) -> None:
        food_gain = self.config["comida_por_town"]
        for town in self.world.towns:
            if town.owner >= 0 and food_gain > 0:
                self.players[town.owner].food += food_gain
                self.last_production.append((town.position, food_gain, "food"))
        base_rate = self.config["tasa_produccion_fort"]
        max_reserve = self.config["max_reserva_fort"]
        for player in self.players:
            faction = self.factions.get(player.faction)
            rate = base_rate * (faction.mult_produccion if faction is not None else 1.0)
            forts = [
                f for f in self.world.forts
                if f.owner == player.id and not self._enemy_on(f.position, player.id)
            ]
            if not forts:
                continue
            # El orden rota por turno: si la comida no alcanza para todos,
            # cada fuerte (incluidos los capturados) produce a su turno en
            # vez de que el primero de la lista acapare todo el stock.
            start = self.turn % len(forts)
            for fort in forts[start:] + forts[:start]:
                troops = min(int(player.food * rate), max_reserve - fort.reserve_total)
                if troops <= 0:
                    continue
                self._add_to_reserve(fort, troops)
                self.last_production.append((fort.position, troops, "troops"))
                player.food = max(0, player.food - math.ceil(troops / rate))

    def _enemy_on(self, pos: Coord, player_id: int) -> bool:
        """True si un ejército enemigo está pisando el tile (bloquea producción)."""
        occupant = self.army_at(pos)
        return occupant is not None and occupant.owner != player_id

    def _is_pinned(self, army: Army) -> bool:
        """¿Está el ejército 'trabado' por enemigos en lados opuestos?

        Tener enemigos en extremos opuestos de cualquiera de los 3 ejes
        hexagonales (E/O, NE/SO o NO/SE) —caso particular de estar rodeado—
        le impide escapar a un tile libre: solo puede atacar a quienes lo
        rodean o pasar el turno. Enemigos en lados no opuestos (p. ej. E y
        NE) NO lo traban.
        """
        return any(
            self._enemy_on(a, army.owner) and self._enemy_on(b, army.owner)
            for a, b in hex_opposite_pairs(army.position)
        )

    def _add_to_reserve(self, fort: Fort, total: int) -> None:
        """Acumula tropas nuevas en la reserva, en partes iguales por clase."""
        class_ids = sorted(self.classes)
        per_class, remainder = divmod(total, len(class_ids))
        for i, class_id in enumerate(class_ids):
            extra = 1 if i < remainder else 0
            fort.reserve[class_id] = fort.reserve.get(class_id, 0) + per_class + extra

    def _resupply(self, fort: Fort, army: Army) -> None:
        """Transfiere tropas de la reserva al ejército hasta max_army_size.

        Reparte de a una por clase (round-robin) para mantener la
        composición balanceada.
        """
        deficit = self.config["max_army_size"] - army.total_troops
        class_ids = sorted(self.classes)
        while deficit > 0:
            transferred = False
            for class_id in class_ids:
                if deficit <= 0:
                    break
                if fort.reserve.get(class_id, 0) > 0:
                    fort.reserve[class_id] -= 1
                    army.composition[class_id] = army.composition.get(class_id, 0) + 1
                    deficit -= 1
                    transferred = True
            if not transferred:
                break  # reserva agotada

    def _recover(self) -> None:
        xp_cfg = self.config["xp_recuperacion"]
        food_cfg = self.config["comida_ejercito"]
        xp_max = self.config["xp_inicial"]
        for army in list(self.armies):
            if army.is_destroyed:  # XP en cero no se recupera: el ejército muere
                self._kill(army)
                continue
            site = self.world.fort_at(army.position) or self.world.town_at(army.position)
            own_site = site is not None and site.owner == army.owner
            if own_site:
                fort = self.world.fort_at(army.position)
                kind = "fort" if fort else "town"
                xp_gain = xp_cfg[kind]
                if fort is not None:
                    faction = self.faction_of(army.owner)
                    if faction is not None and faction.mult_xp_fort != 1.0:
                        xp_gain = round(xp_gain * faction.mult_xp_fort)
                army.xp = min(xp_max, army.xp + xp_gain)
                if fort is not None:
                    self._resupply(fort, army)  # recarga tropas de la reserva
                    player = self.players[army.owner]
                    if player.food >= food_cfg["costo_stock_refuerzo"]:
                        player.food -= food_cfg["costo_stock_refuerzo"]
                        army.food = min(100, army.food + food_cfg["refuerzo_en_base"])
                else:
                    # Un pueblo propio alimenta al ejército directamente, sin
                    # depender del stock (que los fuertes suelen agotar).
                    army.food = min(100, army.food + food_cfg["refuerzo_en_base"])
            else:
                army.xp = min(xp_max, army.xp + xp_cfg["campo"])
                army.food = max(0, army.food - food_cfg["decaimiento_por_turno"])

            # Efectos y mantenimiento de postura al cierre del turno.
            if army.stance == "entrench":
                army.xp = min(xp_max, army.xp + 2)
            elif army.stance == "forced_march":
                army.food = max(0, army.food - 8)
                army.xp = max(0, army.xp - 4)
                if army.food < 20 or army.xp < 25:
                    army.stance = "normal"
            elif army.stance == "ambush":
                if (
                    self.world.terrain_at(army.position).value not in AMBUSH_TERRAINS
                    or self.world.fort_at(army.position) is not None
                    or self.world.town_at(army.position) is not None
                ):
                    army.stance = "normal"

    def _kill(self, army: Army) -> None:
        """Elimina un ejército derrotado y deja una cruz en el mapa."""
        # Las tropas que quedaban (p. ej. al morir por XP) también cuentan
        # como perdidas.
        self.players[army.owner].troops_lost += army.total_troops
        self.crosses.append((*army.position, self.turn))
        self.armies.remove(army)

    def _fade_crosses(self) -> None:
        """Purga las cruces que ya cumplieron su vida útil (turnos_cruz)."""
        lifetime = self.config["turnos_cruz"]
        self.crosses = [c for c in self.crosses if self.turn - c[2] <= lifetime]

    # --- consultas y helpers usados por UI, AI y persistencia -------------

    def faction_of(self, player_id: int) -> Faction | None:
        """Facción del jugador (o None si juega sin facción / id inválido)."""
        if not (0 <= player_id < len(self.players)):
            return None
        fid = self.players[player_id].faction
        return self.factions.get(fid) if fid else None

    def update_vision(self) -> None:
        """Actualiza los hexes explorados de cada jugador cuando hay niebla de guerra."""
        if not self.fog_of_war:
            return
        for player in self.players:
            seen = visible_hexes(self, player.id)
            self.explored.setdefault(player.id, set()).update(seen)

    def can_set_stance(self, army: Army, stance: str) -> tuple[bool, str]:
        """Valida si `army` puede adoptar la postura `stance`."""
        if stance not in STANCES:
            return False, f"Postura desconocida: {stance}"
        if stance == "forced_march":
            if army.food < 20 or army.xp < 25:
                return False, "Marcha forzada requiere comida >= 20 y XP >= 25"
            return True, ""
        if stance == "ambush":
            terrain_val = self.world.terrain_at(army.position).value
            on_site = (
                self.world.fort_at(army.position) is not None
                or self.world.town_at(army.position) is not None
            )
            if terrain_val not in AMBUSH_TERRAINS or on_site:
                return (
                    False,
                    "Emboscada solo es válida en bosque o pantano (fuera de fuertes y pueblos)",
                )
            return True, ""
        return True, ""

    def set_stance(self, army_id: int, stance: str) -> bool:
        """Aplica la postura al ejército si cumple sus requisitos."""
        army = self.army_by_id(army_id)
        if army is None or army.is_destroyed:
            return False
        ok, _ = self.can_set_stance(army, stance)
        if not ok:
            return False
        army.stance = stance
        if stance in ("entrench", "ambush"):
            army.path.clear()
        return True

    def merge_armies(self, source_id: int, target_id: int) -> bool:
        """Fusiona el ejército `source` entero dentro de `target` (acción del
        jugador, fuera de las fases del turno). Caso total de transfer_troops.
        """
        source = self.army_by_id(source_id)
        if source is None:
            return False
        return self.transfer_troops(source_id, target_id, dict(source.composition))

    def transfer_troops(
        self, source_id: int, target_id: int, composition: dict[str, int]
    ) -> bool:
        """Pasa las tropas indicadas de `source` a `target` (acción del
        jugador, fuera de las fases del turno).

        Requiere mismo dueño, tiles aledaños, que `source` tenga esas tropas
        y que `target` no supere max_army_size. XP y comida del target quedan
        como promedio ponderado por tropas. Si el source queda vacío
        desaparece sin dejar cruz (no murió: se integró). Devuelve False si
        no se pudo.
        """
        source = self.army_by_id(source_id)
        target = self.army_by_id(target_id)
        if source is None or target is None or source is target:
            return False
        if source.owner != target.owner:
            return False
        if not are_adjacent(source.position, target.position):
            return False
        moved = {c: n for c, n in composition.items() if n > 0}
        total_moved = sum(moved.values())
        if total_moved == 0:
            return False
        if any(source.composition.get(c, 0) < n for c, n in moved.items()):
            return False
        new_total = target.total_troops + total_moved
        if new_total > self.config["max_army_size"]:
            return False
        target.xp = round(
            (target.xp * target.total_troops + source.xp * total_moved) / new_total
        )
        target.food = round(
            (target.food * target.total_troops + source.food * total_moved) / new_total
        )
        for class_id, count in moved.items():
            source.composition[class_id] -= count
            target.composition[class_id] = target.composition.get(class_id, 0) + count
        if source.total_troops == 0:
            self.armies.remove(source)
        return True

    def split_army(self, source_id: int, composition: dict[str, int]) -> Army | None:
        """Divide un ejército: las tropas indicadas forman uno nuevo en un
        tile aledaño libre (acción del jugador, fuera de las fases del turno).

        El destino debe ser transitable y no tener ejército ni fuerte/pueblo
        (entrar a un sitio debe seguir siendo una decisión de movimiento).
        Ambas partes deben quedar con al menos una tropa. El nuevo ejército
        hereda XP y comida del original. Devuelve el ejército creado o None
        si no se pudo.
        """
        source = self.army_by_id(source_id)
        if source is None:
            return None
        moved = {c: n for c, n in composition.items() if n > 0}
        total_moved = sum(moved.values())
        if total_moved == 0 or total_moved >= source.total_troops:
            return None
        if any(source.composition.get(c, 0) < n for c, n in moved.items()):
            return None
        dest = next(
            (
                pos for pos in self.world.neighbors(source.position)
                if self.army_at(pos) is None
                and self.world.fort_at(pos) is None
                and self.world.town_at(pos) is None
            ),
            None,
        )
        if dest is None:
            return None
        for class_id, count in moved.items():
            source.composition[class_id] -= count
        army = self.spawn_army(source.owner, dest, moved)
        army.xp = source.xp
        army.food = source.food
        return army

    def spawn_army(self, owner: int, position: Coord, composition: dict[str, int]) -> Army:
        army = Army(
            id=self.next_army_id,
            owner=owner,
            position=position,
            composition=composition,
            xp=self.config["xp_inicial"],
        )
        self.next_army_id += 1
        self.armies.append(army)
        return army

    def to_dict(self) -> dict:
        """Estado completo serializable a JSON (savegames).

        Incluye el estado interno del RNG: una partida cargada continúa
        exactamente igual que la original (mismo mapa, mismas batallas).
        `last_battles` y `_battle_queue` son transitorios y no se guardan.
        """
        return {
            "seed": self.seed,
            "turn": self.turn,
            "turn_limit": self.turn_limit,
            "battles_fought": self.battles_fought,
            "victory_mode": self.victory_mode.value,
            "world": self.world.to_dict(),
            "players": [p.to_dict() for p in self.players],
            "armies": [a.to_dict() for a in self.armies],
            "crosses": [list(c) for c in self.crosses],
            "next_army_id": self.next_army_id,
            "rng_state": _encode_rng_state(self.rng.getstate()),
            "fog_of_war": self.fog_of_war,
            "explored": {
                str(pid): [list(c) for c in sorted(coords)]
                for pid, coords in sorted(self.explored.items())
            },
        }

    def load_state(self, data: dict) -> None:
        """Adopta un estado externo *in-place* (mismo objeto Game).

        Lo usa la resincronización del multiplayer: el cliente reemplaza su
        estado por el autoritativo del host sin recrear el objeto, así las
        referencias que mantienen el renderer y la UI siguen siendo válidas.
        Config, clases, modo de victoria y seed no cambian (son los mismos).
        """
        fresh = Game.from_dict(data)
        self.world = fresh.world
        self.players = fresh.players
        self.armies = fresh.armies
        self.turn = fresh.turn
        self.turn_limit = fresh.turn_limit
        self.battles_fought = fresh.battles_fought
        self.crosses = fresh.crosses
        self.next_army_id = fresh.next_army_id
        self.fog_of_war = fresh.fog_of_war
        self.explored = fresh.explored
        self.rng.setstate(fresh.rng.getstate())
        for transient in (
            self.last_battles,
            self.last_clashes,
            self.last_moves,
            self.last_captures,
            self.last_casualties,
            self.last_production,
            self._battle_queue,
        ):
            transient.clear()
        self.last_retreats.clear()

    @classmethod
    def from_dict(cls, data: dict) -> "Game":
        """Reconstruye una partida guardada; la config se relee de data/."""
        rng = random.Random()
        rng.setstate(_decode_rng_state(data["rng_state"]))
        return cls(
            world=WorldMap.from_dict(data["world"]),
            players=[Player.from_dict(p) for p in data["players"]],
            armies=[Army.from_dict(a) for a in data["armies"]],
            classes=load_unit_classes(),
            config=load_game_config(),
            victory_mode=VictoryMode(data["victory_mode"]),
            rng=rng,
            seed=data["seed"],
            turn=data["turn"],
            turn_limit=data.get("turn_limit"),  # compat con saves sin tope
            # Compat con saves previos sin contador de batallas.
            battles_fought=data.get("battles_fought", 0),
            # Compat con saves previos a las cruces con edad ([x, y]): se les
            # asigna el turno actual y empiezan a desvanecerse desde ahora.
            crosses=[
                tuple(c) if len(c) == 3 else (c[0], c[1], data["turn"])
                for c in data["crosses"]
            ],
            next_army_id=data["next_army_id"],
            fog_of_war=bool(data.get("fog_of_war", False)),
            explored={
                int(pid): {tuple(c) for c in coords}
                for pid, coords in data.get("explored", {}).items()
            },
        )

    def armies_of(self, player_id: int) -> list[Army]:
        return [a for a in self.armies if a.owner == player_id]

    def army_by_id(self, army_id: int) -> Army | None:
        return next((a for a in self.armies if a.id == army_id), None)

    def army_at(self, pos: Coord) -> Army | None:
        return next((a for a in self.armies if a.position == pos), None)


def _encode_rng_state(state: tuple) -> list:
    """random.Random.getstate() → estructura JSON: (versión, ints, gauss)."""
    version, internal, gauss_next = state
    return [version, list(internal), gauss_next]


def _decode_rng_state(data: list) -> tuple:
    version, internal, gauss_next = data
    return (version, tuple(internal), gauss_next)
