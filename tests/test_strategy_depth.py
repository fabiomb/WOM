"""Tests de profundidad estratégica (Fase 5A): facciones, posturas y niebla de guerra."""

from __future__ import annotations

import random

import pytest

from wom.ai.ai_player import AIPlayer
from wom.core.army import AMBUSH_TERRAINS, STANCE_LABELS, STANCES, Army
from wom.core.battle import _army_power, resolve_battle
from wom.core.combat_preview import predict_battle
from wom.core.config import (
    Faction,
    load_factions,
    load_game_config,
    load_unit_classes,
)
from wom.core.game import Game, Player
from wom.core.hexgrid import hex_distance
from wom.core.mapgen import MapParams
from wom.core.orders import MoveOrder, SetStanceOrder
from wom.core.tactical import TacticalBattle, Unit, build_tactical_battle
from wom.core.victory import VictoryMode
from wom.core.vision import (
    ARMY_VISION,
    FORT_VISION,
    HIGHGROUND_VISION_BONUS,
    PARTISAN_VISION_BONUS,
    TOWN_VISION,
    army_vision_radius,
    is_army_visible,
    visible_hexes,
)
from wom.core.worldmap import Fort, Terrain, Town, WorldMap
from wom.llm.observation import build_observation, render_text
from wom.net import config_fingerprint as cf
from wom.net.lockstep import canonical_order
from wom.net.orders_codec import decode_order, encode_order
from wom.net.rules import MatchRules
from wom.persistence.scenario import ScenarioDoc, build_game, load_scenario, save_scenario

CLASSES = load_unit_classes()
CONFIG = load_game_config()
BATTLE_CFG = CONFIG["batalla"]


def _flat_world(width: int = 12, height: int = 8) -> WorldMap:
    tiles = [[Terrain.PLAINS] * width for _ in range(height)]
    return WorldMap(width=width, height=height, tiles=tiles)


def _make_game(
    width: int = 12,
    height: int = 8,
    factions: tuple[str, str] = ("", ""),
    fog_of_war: bool = False,
) -> Game:
    world = _flat_world(width, height)
    world.forts.append(Fort(position=(0, 3), owner=0))
    world.forts.append(Fort(position=(width - 1, 3), owner=1))
    players = [
        Player(0, "P0", faction=factions[0]),
        Player(1, "P1", faction=factions[1]),
    ]
    game = Game.from_setup(
        world, players, [], VictoryMode.TOTAL, seed=42, fog_of_war=fog_of_war
    )
    return game


# --- Facciones ------------------------------------------------------------


def test_load_factions_defines_four_balanced_factions():
    factions = load_factions()
    assert set(factions) == {
        "guardia_hierro",
        "horda_carmesi",
        "cazadores_sombra",
        "hijos_pantano",
    }
    gh = factions["guardia_hierro"]
    assert isinstance(gh, Faction)
    assert gh.nombre == "Guardia de Hierro"
    assert gh.bonus_defensa_clase == {"soldado": 1.10}
    assert gh.mult_xp_fort == pytest.approx(1.15)

    hc = factions["horda_carmesi"]
    assert hc.bonus_ataque_clase == {"caballero": 1.12}
    assert hc.comida_extra == 2

    cs = factions["cazadores_sombra"]
    assert cs.bonus_ataque_clase == {"arquero": 1.12}
    assert cs.vision_extra == 1

    hp = factions["hijos_pantano"]
    assert hp.bonus_ataque_clase == {"partisano": 1.15}
    assert hp.bonus_defensa_clase == {"partisano": 1.15}
    assert hp.mult_produccion == pytest.approx(1.15)


def test_faction_initial_food_bonus():
    # Game.new y Game.from_setup aplican comida_extra (+2 para horda_carmesi).
    p_new = [Player(0, "Horda", faction="horda_carmesi"), Player(1, "Normal")]
    g_new = Game.new(MapParams(width=14, height=10, n_forts=3, n_towns=2, seed=5), p_new)
    assert g_new.players[0].food == g_new.config["comida_inicial"] + 2
    assert g_new.players[1].food == g_new.config["comida_inicial"]

    g_setup = _make_game(factions=("horda_carmesi", "guardia_hierro"))
    assert g_setup.players[0].food == g_setup.config["comida_inicial"] + 2
    assert g_setup.players[1].food == g_setup.config["comida_inicial"]


def test_faction_fort_xp_and_production_bonuses():
    # Guardia de Hierro: +15% recuperación de XP en fuerte (10 * 1.15 -> 12).
    g_xp = _make_game(factions=("guardia_hierro", ""))
    a_gh = g_xp.spawn_army(0, (0, 3), {"soldado": 20})
    a_plain = g_xp.spawn_army(1, (11, 3), {"soldado": 20})
    a_gh.xp = a_plain.xp = 50
    g_xp.run_turn([])
    base_fort_xp = g_xp.config["xp_recuperacion"]["fort"]
    assert a_gh.xp == 50 + round(base_fort_xp * 1.15)
    assert a_plain.xp == 50 + base_fort_xp

    # Hijos del Pantano: +15% producción en fuertes.
    g_prod = _make_game(factions=("hijos_pantano", ""))
    g_prod.players[0].food = 20
    g_prod.players[1].food = 20
    g_prod.run_turn([])
    fort_hp = g_prod.world.fort_at((0, 3))
    fort_base = g_prod.world.fort_at((11, 3))
    assert fort_hp.reserve_total == int(20 * g_prod.config["tasa_produccion_fort"] * 1.15)
    assert fort_base.reserve_total == int(20 * g_prod.config["tasa_produccion_fort"])
    assert fort_hp.reserve_total > fort_base.reserve_total


def test_faction_combat_bonuses_battle_preview_and_tactical():
    factions = load_factions()
    world = _flat_world()
    cfg_det = dict(BATTLE_CFG, sigma_aleatoriedad=0.0)

    # Horda Carmesí: +12% ataque de Caballeros.
    atk = Army(id=0, owner=0, position=(2, 2), composition={"caballero": 40})
    dfn = Army(id=1, owner=1, position=(3, 2), composition={"soldado": 40})
    p_base = _army_power(atk, dfn, world, CLASSES, cfg_det, random.Random(1), is_defender=False)
    p_horda = _army_power(
        atk, dfn, world, CLASSES, cfg_det, random.Random(1),
        is_defender=False, faction=factions["horda_carmesi"],
    )
    assert p_horda / p_base == pytest.approx(1.12)

    # Guardia de Hierro: +10% defensa de Soldados.
    d_base = _army_power(dfn, atk, world, CLASSES, cfg_det, random.Random(1), is_defender=True)
    d_gh = _army_power(
        dfn, atk, world, CLASSES, cfg_det, random.Random(1),
        is_defender=True, faction=factions["guardia_hierro"],
    )
    assert d_gh / d_base == pytest.approx(1.10)

    # Cazadores del Bosque (+12% ataque Arqueros) & Hijos del Pantano (+15% atq/def Partisanos)
    # reflejados en predict_battle exactamente igual que en battle.py.
    arch = Army(id=2, owner=0, position=(2, 2), composition={"arquero": 30})
    part = Army(id=3, owner=1, position=(3, 2), composition={"partisano": 30})
    prev_plain = predict_battle(arch, part, world, CLASSES, BATTLE_CFG)
    prev_fac = predict_battle(
        arch, part, world, CLASSES, BATTLE_CFG,
        attacker_faction=factions["cazadores_sombra"],
        defender_faction=factions["hijos_pantano"],
    )
    assert prev_fac.ratio == pytest.approx(prev_plain.ratio * (1.12 / 1.15))

    # En combate táctico: daño de ataque y resistencia de defensa respetan facciones.
    u_a1 = Unit(id=0, owner=0, class_id="caballero", troops0=20, hp=20.0, max_hp=20.0, x=9.4, y=6.0)
    u_d1 = Unit(id=1, owner=1, class_id="soldado", troops0=50, hp=50.0, max_hp=50.0, x=10.0, y=6.0)
    b1 = TacticalBattle(
        attacker_owner=0, defender_owner=1, units=[u_a1, u_d1], classes=CLASSES,
        battle_config=BATTLE_CFG, attacker_terrain="plains", defender_terrain="plains",
        defender_in_fort=False, defender_in_town=False, field_w=24, field_h=12,
        rng=random.Random(1),
    )
    b1.command([1], "hold")
    b1.step(1 / 30)
    dmg_plain = 50.0 - u_d1.hp

    u_a2 = Unit(id=0, owner=0, class_id="caballero", troops0=20, hp=20.0, max_hp=20.0, x=9.4, y=6.0)
    u_d2 = Unit(id=1, owner=1, class_id="soldado", troops0=50, hp=50.0, max_hp=50.0, x=10.0, y=6.0)
    b2 = TacticalBattle(
        attacker_owner=0, defender_owner=1, units=[u_a2, u_d2], classes=CLASSES,
        battle_config=BATTLE_CFG, attacker_terrain="plains", defender_terrain="plains",
        defender_in_fort=False, defender_in_town=False, field_w=24, field_h=12,
        rng=random.Random(1),
        attacker_faction=factions["horda_carmesi"],
        defender_faction=factions["guardia_hierro"],
    )
    b2.command([1], "hold")
    b2.step(1 / 30)
    dmg_fac = 50.0 - u_d2.hp
    assert dmg_fac / dmg_plain == pytest.approx(1.12 / 1.10, rel=1e-4)


def test_config_fingerprint_changes_with_factions_json(tmp_path):
    """Modificar factions.json altera la huella de configuración de red."""
    for sub, content in (("a", b'{"f": 1}\n'), ("b", b'{"f": 2}\n')):
        d = tmp_path / sub
        d.mkdir()
        (d / "classes.json").write_bytes(b"{}\n")
        (d / "game.json").write_bytes(b"{}\n")
        (d / "factions.json").write_bytes(content)
    orig = cf.CONFIG_DIR
    try:
        cf.CONFIG_DIR = tmp_path / "a"
        h_a = cf.config_fingerprint()
        cf.CONFIG_DIR = tmp_path / "b"
        h_b = cf.config_fingerprint()
    finally:
        cf.CONFIG_DIR = orig
    assert h_a != h_b


# --- Posturas de ejércitos (Stances) --------------------------------------


def test_stance_constants_and_speed_modifiers():
    assert STANCES == ("normal", "entrench", "forced_march", "ambush")
    assert set(STANCE_LABELS) == set(STANCES)
    assert AMBUSH_TERRAINS == frozenset({"forest", "forest-less", "marshes"})

    army = Army(id=0, owner=0, position=(2, 2), composition={"soldado": 20})
    assert army.speed(CLASSES) == 3
    army.stance = "forced_march"
    assert army.speed(CLASSES) == 4
    army.stance = "entrench"
    assert army.speed(CLASSES) == 0
    army.stance = "ambush"
    assert army.speed(CLASSES) == 0


def test_stance_validation_and_set_stance_order():
    game = _make_game()
    game.world.tiles[2][3] = Terrain.FOREST
    game.world.tiles[2][4] = Terrain.PLAINS
    game.world.forts.append(Fort(position=(5, 2), owner=0))
    game.world.tiles[2][5] = Terrain.FOREST  # fuerte sobre bosque: no permite ambush

    a_forest = game.spawn_army(0, (3, 2), {"partisano": 20})
    a_plains = game.spawn_army(0, (4, 2), {"soldado": 20})
    a_fort = game.spawn_army(0, (5, 2), {"partisano": 20})

    # Emboscada: válida en bosque sin sitio, inválida en llanura o sobre fuerte.
    assert game.can_set_stance(a_forest, "ambush")[0] is True
    assert game.can_set_stance(a_plains, "ambush")[0] is False
    assert game.can_set_stance(a_fort, "ambush")[0] is False
    assert game.can_set_stance(a_plains, "invalida")[0] is False

    # Marcha forzada: requiere food >= 20 y xp >= 25.
    a_plains.food = 19
    assert game.can_set_stance(a_plains, "forced_march")[0] is False
    a_plains.food = 20
    a_plains.xp = 24
    assert game.can_set_stance(a_plains, "forced_march")[0] is False
    a_plains.xp = 25
    assert game.can_set_stance(a_plains, "forced_march")[0] is True

    # SetStanceOrder borra path previo al atrincherar/emboscar.
    a_forest.path = [(4, 2)]
    assert game.set_stance(a_forest.id, "ambush") is True
    assert a_forest.stance == "ambush"
    assert a_forest.path == []


def test_stance_orders_codec_and_canonical_order():
    order = SetStanceOrder(army_id=7, stance="entrench")
    encoded = encode_order(order)
    assert encoded == {"kind": "stance", "army_id": 7, "stance": "entrench"}
    decoded = decode_order(encoded)
    assert decoded == order
    hash(decoded)

    # En orden canónico, SetStanceOrder va antes que MoveOrder.
    seq = canonical_order([MoveOrder(army_id=1, path=((2, 2),)), order])
    assert seq == [order, MoveOrder(army_id=1, path=((2, 2),))]


def test_stance_turn_mechanics_and_auto_reverts():
    # 1) Marcha forzada da +1 velocidad, gasta -8 comida y -4 XP extra, y revierte si cae bajo el mínimo.
    game = _make_game(width=12, height=6)
    runner = game.spawn_army(0, (1, 1), {"soldado": 20})  # vel base 3
    runner.food = 30
    runner.xp = 30
    path = ((2, 1), (3, 1), (4, 1), (5, 1))
    game.run_turn([
        SetStanceOrder(runner.id, "forced_march"),
        MoveOrder(runner.id, path),
    ])
    assert runner.position == (5, 1)  # avanzó 4 hexes en 1 turno (3 + 1)
    # Comida: 30 - 5 (campo) - 8 (forced_march) = 17 < 20 -> revierte a normal.
    assert runner.food == 17
    # XP: 30 + 1 (campo) - 4 (forced_march) = 27
    assert runner.xp == 27
    assert runner.stance == "normal"

    # 2) Atrincherar suma +2 XP extra al final del turno, y un MoveOrder no vacío lo cancela.
    holder = game.spawn_army(0, (2, 4), {"soldado": 20})
    holder.xp = 60
    game.run_turn([SetStanceOrder(holder.id, "entrench")])
    assert holder.stance == "entrench"
    assert holder.xp == 60 + game.config["xp_recuperacion"]["campo"] + 2

    game.run_turn([MoveOrder(holder.id, ((3, 4),))])
    assert holder.stance == "normal"
    assert holder.position == (3, 4)

    # 3) Emboscada se revierte si el terreno ya no es apto o tras librar batalla.
    game.world.tiles[4][6] = Terrain.FOREST
    amb = game.spawn_army(1, (6, 4), {"partisano": 30})
    assert game.set_stance(amb.id, "ambush")
    game.world.tiles[4][6] = Terrain.PLAINS
    game.run_turn([])
    assert amb.stance == "normal"


def test_stance_combat_bonuses_and_ambush_springs_after_battle():
    world = _flat_world()
    world.tiles[2][3] = Terrain.FOREST
    cfg_det = dict(BATTLE_CFG, sigma_aleatoriedad=0.0)

    atk = Army(id=0, owner=0, position=(2, 2), composition={"soldado": 40})
    dfn = Army(id=1, owner=1, position=(3, 2), composition={"soldado": 40})

    p_normal = _army_power(dfn, atk, world, CLASSES, cfg_det, random.Random(1), is_defender=True)
    dfn.stance = "entrench"
    p_entrench = _army_power(dfn, atk, world, CLASSES, cfg_det, random.Random(1), is_defender=True)
    assert p_entrench / p_normal == pytest.approx(1.25)
    prev_ent = predict_battle(atk, dfn, world, CLASSES, BATTLE_CFG)
    dfn.stance = "normal"
    prev_norm = predict_battle(atk, dfn, world, CLASSES, BATTLE_CFG)
    assert prev_ent.ratio == pytest.approx(prev_norm.ratio / 1.25)

    # En fuerte, entrench NO duplica bonus defensivo.
    world_fort = _flat_world()
    world_fort.forts.append(Fort(position=(3, 2), owner=1))
    dfn.stance = "normal"
    p_fort_norm = _army_power(dfn, atk, world_fort, CLASSES, cfg_det, random.Random(1), is_defender=True)
    dfn.stance = "entrench"
    p_fort_ent = _army_power(dfn, atk, world_fort, CLASSES, cfg_det, random.Random(1), is_defender=True)
    assert p_fort_ent == pytest.approx(p_fort_norm)

    # Emboscada: x1.20 poder defensivo y al resolverse en Game se disipa ("normal").
    dfn.stance = "ambush"
    p_ambush = _army_power(dfn, atk, world, CLASSES, cfg_det, random.Random(1), is_defender=True)
    assert p_ambush / p_normal == pytest.approx(1.20)
    prev_amb = predict_battle(atk, dfn, world, CLASSES, BATTLE_CFG)
    assert prev_amb.ratio == pytest.approx(prev_norm.ratio / 1.20)

    # En combate táctico: entrench da x1.25 resistencia; ambush da x1.20 daño defensor.
    a_t = Army(id=0, owner=0, position=(2, 2), composition={"soldado": 20})
    d_t = Army(id=1, owner=1, position=(3, 2), composition={"soldado": 20}, stance="entrench")
    bt = build_tactical_battle(a_t, d_t, world, CLASSES, BATTLE_CFG, random.Random(1))
    assert bt.defender_stance == "entrench"

    # Emboscada se levanta tras resolve_one_battle.
    game = _make_game()
    game.config["batalla"]["sigma_aleatoriedad"] = 0.0
    game.world.tiles[2][5] = Terrain.FOREST
    a_g = game.spawn_army(0, (4, 2), {"soldado": 40})
    d_g = game.spawn_army(1, (5, 2), {"soldado": 60})
    assert game.set_stance(d_g.id, "ambush")
    game.run_turn([MoveOrder(a_g.id, ((5, 2),))])
    assert d_g in game.armies
    assert d_g.stance == "normal"


# --- Niebla de guerra (Vision) --------------------------------------------


def test_vision_radii_and_modifiers():
    factions = load_factions()
    world = _flat_world(width=14, height=10)
    world.tiles[4][4] = Terrain.MOUNTAIN
    world.tiles[4][6] = Terrain.MOUNTAIN_LIGHT

    plain_soldiers = Army(id=0, owner=0, position=(2, 2), composition={"soldado": 10})
    assert army_vision_radius(plain_soldiers, world) == ARMY_VISION

    # Partisano suma +1; montaña/colina suma +1; cazadores_sombra suma +1.
    scouts = Army(id=1, owner=0, position=(4, 4), composition={"soldado": 10, "partisano": 5})
    assert army_vision_radius(scouts, world) == (
        ARMY_VISION + PARTISAN_VISION_BONUS + HIGHGROUND_VISION_BONUS
    )
    assert army_vision_radius(scouts, world, factions["cazadores_sombra"]) == (
        ARMY_VISION + PARTISAN_VISION_BONUS + HIGHGROUND_VISION_BONUS + 1
    )

    on_hill = Army(id=2, owner=0, position=(6, 4), composition={"soldado": 10})
    assert army_vision_radius(on_hill, world) == ARMY_VISION + HIGHGROUND_VISION_BONUS

    # Fuertes (FORT_VISION + vision_extra) y pueblos (TOWN_VISION).
    game = _make_game(width=16, height=12, factions=("cazadores_sombra", ""), fog_of_war=True)
    game.world.towns.append(Town(position=(8, 6), owner=0))
    vis = visible_hexes(game, 0)
    assert (0 + FORT_VISION + 1, 3) in vis
    assert (0 + FORT_VISION + 2, 3) not in vis
    assert (8 + TOWN_VISION, 6) in vis
    assert (8 + TOWN_VISION + 1, 6) not in vis


def test_fog_of_war_ambush_stealth_and_explored_accumulation():
    game = _make_game(width=16, height=10, fog_of_war=True)
    game.world.tiles[3][8] = Terrain.FOREST
    scout = game.spawn_army(0, (6, 3), {"partisano": 10})  # radio 3 (ve hasta (9, 3))
    ambusher = game.spawn_army(1, (8, 3), {"partisano": 15})
    far_enemy = game.spawn_army(1, (14, 3), {"soldado": 15})
    assert game.set_stance(ambusher.id, "ambush")
    game.update_vision()

    vis0 = visible_hexes(game, 0)
    assert ambusher.position in vis0
    assert hex_distance(scout.position, ambusher.position) == 2
    # Enemigo lejano fuera de visión: oculto.
    assert is_army_visible(game, 0, far_enemy, vis0) is False
    # Enemigo emboscado a distancia 2: oculto aunque el hex sea visible.
    assert is_army_visible(game, 0, ambusher, vis0) is False
    # Propio siempre visible.
    assert is_army_visible(game, 0, scout, vis0) is True

    # Acercarse a distancia 1 descubre la emboscada.
    scout.position = (7, 3)
    vis0_close = visible_hexes(game, 0)
    assert is_army_visible(game, 0, ambusher, vis0_close) is True

    # Sin niebla de guerra (modo clásico), todos los enemigos son visibles.
    game.fog_of_war = False
    assert is_army_visible(game, 0, far_enemy) is True
    assert is_army_visible(game, 0, ambusher) is True

    # Acumulación de hexes explorados al avanzar un ejército.
    game.fog_of_war = True
    game.explored.clear()
    game.update_vision()
    before_explored = set(game.explored[0])
    game.run_turn([MoveOrder(scout.id, ((6, 3), (5, 3), (4, 3)))])
    assert before_explored.issubset(game.explored[0])
    assert len(game.explored[0]) >= len(before_explored)


# --- Serialización, reglas, escenarios, AI y LLM --------------------------


def test_serialization_roundtrip_and_backward_compat(tmp_path):
    game = _make_game(
        width=14, height=10,
        factions=("guardia_hierro", "cazadores_sombra"),
        fog_of_war=True,
    )
    game.world.tiles[3][3] = Terrain.FOREST
    a0 = game.spawn_army(0, (3, 3), {"partisano": 20})
    assert game.set_stance(a0.id, "ambush")
    game.update_vision()

    raw = game.to_dict()
    loaded = Game.from_dict(raw)
    assert loaded.to_dict() == raw
    assert loaded.fog_of_war is True
    assert loaded.explored == game.explored
    assert loaded.players[0].faction == "guardia_hierro"
    assert loaded.players[1].faction == "cazadores_sombra"
    assert loaded.army_by_id(a0.id).stance == "ambush"

    # load_state adopta fog_of_war y explored in-place.
    target = _make_game(width=14, height=10, fog_of_war=False)
    target.load_state(raw)
    assert target.fog_of_war is True
    assert target.explored == game.explored

    # Compatibilidad con saves viejos sin fog_of_war / explored / faction / stance.
    legacy = dict(raw)
    legacy.pop("fog_of_war")
    legacy.pop("explored")
    legacy["players"] = [
        {k: v for k, v in p.items() if k != "faction"} for p in raw["players"]
    ]
    legacy["armies"] = [
        {k: v for k, v in a.items() if k != "stance"} for a in raw["armies"]
    ]
    restored = Game.from_dict(legacy)
    assert restored.fog_of_war is False
    assert restored.explored == {}
    assert restored.players[0].faction == ""
    assert restored.army_by_id(a0.id).stance == "normal"

    # MatchRules roundtrip con fog_of_war.
    rules = MatchRules(turn_seconds=30, max_turns=40, fog_of_war=True)
    assert MatchRules.from_dict(rules.to_dict()) == rules
    assert MatchRules.from_dict({}).fog_of_war is False

    # ScenarioDoc roundtrip y build_game con fog_of_war.
    doc = ScenarioDoc(
        world=game.world,
        players=game.players,
        army_specs=[{"owner": 0, "position": [3, 3], "composition": {"soldado": 15}}],
        title="Niebla de prueba",
        fog_of_war=True,
    )
    path = save_scenario(doc, name="niebla_test", directory=tmp_path)
    loaded_doc = load_scenario(path)
    assert loaded_doc.fog_of_war is True
    built = build_game(loaded_doc)
    assert built.fog_of_war is True
    assert built.explored.get(0)


def test_ai_dificil_uses_ambush_and_entrench_stances():
    # 1) Ejército rico en partisanos en bosque cerca de enemigo más fuerte -> emboscada.
    game = _make_game(width=16, height=6)
    game.world.tiles[3][6] = Terrain.FOREST
    a_part = game.spawn_army(0, (6, 3), {"partisano": 40, "soldado": 20})
    game.spawn_army(1, (9, 3), {"soldado": 80})  # más fuerte, a distancia 3
    orders = AIPlayer(0, "dificil").decide_orders(game)
    assert SetStanceOrder(a_part.id, "ambush") in orders

    # 2) Ejército defendiendo un puente (cuello de botella) cerca de enemigo -> atrincherar.
    game2 = _make_game(width=16, height=6)
    for y in range(6):
        game2.world.tiles[y][6] = Terrain.WATER
    game2.world.tiles[3][6] = Terrain.BRIDGE_H
    a_bridge = game2.spawn_army(0, (6, 3), {"soldado": 60})
    game2.spawn_army(1, (9, 3), {"soldado": 80})
    orders2 = AIPlayer(0, "dificil").decide_orders(game2)
    assert SetStanceOrder(a_bridge.id, "entrench") in orders2


def test_llm_observation_respects_fog_of_war_and_shows_stance():
    game = _make_game(width=16, height=8, fog_of_war=True)
    own = game.spawn_army(0, (2, 3), {"soldado": 20})
    game.set_stance(own.id, "entrench")
    far_enemy = game.spawn_army(1, (14, 3), {"soldado": 20})
    near_enemy = game.spawn_army(1, (4, 3), {"soldado": 20})
    game.update_vision()

    obs = build_observation(game, 0)
    assert obs["my_armies"][0]["stance"] == "entrench"
    enemy_ids = {e["id"] for e in obs["enemy_armies"]}
    assert near_enemy.id in enemy_ids
    assert far_enemy.id not in enemy_ids

    text = render_text(game, 0)
    assert "postura entrench" in text
