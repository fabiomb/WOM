"""Tests de previsión determinista de combate, marcadores de ruta y telemetría."""

import random

import pytest

from wom.core.army import Army
from wom.core.battle import _army_power
from wom.core.combat_preview import BattlePreview, path_turn_markers, predict_battle
from wom.core.config import load_game_config, load_unit_classes
from wom.core.game import Game, Player
from wom.core.orders import MoveOrder
from wom.core.victory import VictoryMode
from wom.core.worldmap import Fort, Terrain, Town, WorldMap
from wom.net.state_hash import state_digest

CLASSES = load_unit_classes()
CONFIG = load_game_config()
BATTLE_CFG = CONFIG["batalla"]


def _flat_world(width: int = 8, height: int = 5) -> WorldMap:
    tiles = [[Terrain.PLAINS] * width for _ in range(height)]
    return WorldMap(width=width, height=height, tiles=tiles)


def _make_game(width: int = 8, height: int = 5) -> Game:
    world = _flat_world(width, height)
    world.forts.append(Fort(position=(0, 2), owner=0))
    world.forts.append(Fort(position=(width - 1, 2), owner=1))
    return Game(
        world=world,
        players=[Player(0, "P0", food=10), Player(1, "P1", food=10)],
        armies=[],
        classes=load_unit_classes(),
        config=load_game_config(),
        victory_mode=VictoryMode.TOTAL,
        rng=random.Random(123),
        seed=123,
    )


# --- predict_battle ----------------------------------------------------------


@pytest.mark.parametrize(
    ("atk_count", "def_count", "expected_tier", "expected_label"),
    [
        (80, 50, "win", "Victoria probable"),        # ratio 1.60
        (60, 50, "advantage", "Ventaja"),            # ratio 1.20
        (50, 50, "even", "Parejo"),                  # ratio 1.00
        (35, 50, "risky", "Arriesgado"),             # ratio 0.70
        (25, 50, "danger", "Desfavorable"),          # ratio 0.50
    ],
)
def test_predict_battle_tiers(atk_count, def_count, expected_tier, expected_label):
    world = _flat_world()
    attacker = Army(id=0, owner=0, position=(1, 1), composition={"soldado": atk_count})
    defender = Army(id=1, owner=1, position=(2, 1), composition={"soldado": def_count})

    preview = predict_battle(attacker, defender, world, CLASSES, BATTLE_CFG)

    assert isinstance(preview, BattlePreview)
    assert preview.ratio == pytest.approx(atk_count / def_count)
    assert preview.tier == expected_tier
    assert preview.label == expected_label
    assert preview.attacker_terrain == Terrain.PLAINS.value
    assert preview.defender_terrain == Terrain.PLAINS.value
    assert not preview.defender_fort
    assert not preview.defender_town
    assert not preview.archers_ignore_fort


def test_predict_battle_matches_battle_formula_with_zero_sigma():
    """El ratio previsto debe coincidir exactamente con battle._army_power (sigma=0)."""
    world = _flat_world()
    world.tiles[1][1] = Terrain.FOREST
    world.tiles[1][2] = Terrain.MOUNTAIN
    world.forts.append(Fort(position=(2, 1), owner=1))

    attacker = Army(
        id=0, owner=0, position=(1, 1),
        composition={"partisano": 15, "arquero": 20, "caballero": 10},
        xp=80, food=70,
    )
    defender = Army(
        id=1, owner=1, position=(2, 1),
        composition={"soldado": 30, "arquero": 10},
        xp=90, food=60,
    )

    zero_sigma_cfg = dict(BATTLE_CFG, sigma_aleatoriedad=0.0)
    rng = random.Random(999)
    expected_atk = _army_power(attacker, defender, world, CLASSES, zero_sigma_cfg, rng, is_defender=False)
    expected_def = _army_power(defender, attacker, world, CLASSES, zero_sigma_cfg, rng, is_defender=True)

    preview = predict_battle(attacker, defender, world, CLASSES, BATTLE_CFG)
    assert preview.ratio == pytest.approx(expected_atk / expected_def)


def test_predict_battle_attack_from_overrides_attacker_terrain():
    """`attack_from` evalúa el bonus de terreno desde el tile de llegada, no el actual."""
    world = _flat_world()
    world.tiles[1][1] = Terrain.PLAINS
    world.tiles[1][3] = Terrain.FOREST  # el atacante entrará al bosque antes de atacar
    world.tiles[1][4] = Terrain.PLAINS

    # Caballeros brillan en llanura (1.4) y sufren en bosque (0.6).
    attacker = Army(id=0, owner=0, position=(1, 1), composition={"caballero": 40})
    defender = Army(id=1, owner=1, position=(4, 1), composition={"soldado": 40})

    from_current = predict_battle(attacker, defender, world, CLASSES, BATTLE_CFG)
    from_forest = predict_battle(
        attacker, defender, world, CLASSES, BATTLE_CFG, attack_from=(3, 1)
    )

    assert from_current.attacker_terrain == Terrain.PLAINS.value
    assert from_forest.attacker_terrain == Terrain.FOREST.value
    assert from_forest.ratio < from_current.ratio
    assert from_forest.ratio == pytest.approx(from_current.ratio * (0.6 / 1.4))


def test_predict_battle_fort_town_and_archers_ignore_fort():
    world = _flat_world()
    world.forts.append(Fort(position=(2, 1), owner=1))
    world.towns.append(Town(position=(4, 1), owner=1))

    soldiers = Army(id=0, owner=0, position=(1, 1), composition={"soldado": 50})
    archers = Army(id=1, owner=0, position=(1, 1), composition={"arquero": 50})
    def_fort = Army(id=2, owner=1, position=(2, 1), composition={"soldado": 50})
    def_town = Army(id=3, owner=1, position=(4, 1), composition={"soldado": 50})

    # Sin arqueros contra fuerte: aplica el bonus defensivo del fuerte (1.5).
    prev_fort_soldiers = predict_battle(soldiers, def_fort, world, CLASSES, BATTLE_CFG)
    assert prev_fort_soldiers.defender_fort is True
    assert prev_fort_soldiers.defender_town is False
    assert prev_fort_soldiers.archers_ignore_fort is False
    assert prev_fort_soldiers.ratio == pytest.approx(1.0 / BATTLE_CFG["bonus_defensa_fort"])

    # Con arqueros contra fuerte: marca `archers_ignore_fort` y neutraliza el fuerte.
    prev_fort_archers = predict_battle(archers, def_fort, world, CLASSES, BATTLE_CFG)
    assert prev_fort_archers.defender_fort is True
    assert prev_fort_archers.archers_ignore_fort is True

    # Comparar arqueros contra mismo defensor en campo abierto: ratio idéntico.
    open_world = _flat_world()
    prev_open_archers = predict_battle(archers, def_fort, open_world, CLASSES, BATTLE_CFG)
    assert prev_fort_archers.ratio == pytest.approx(prev_open_archers.ratio)

    # Contra pueblo: marca `defender_town`, `archers_ignore_fort` sigue False.
    prev_town = predict_battle(archers, def_town, world, CLASSES, BATTLE_CFG)
    assert prev_town.defender_fort is False
    assert prev_town.defender_town is True
    assert prev_town.archers_ignore_fort is False


def test_predict_battle_does_not_touch_game_rng():
    game = _make_game()
    atk = game.spawn_army(0, (1, 1), {"soldado": 40, "arquero": 10})
    dfn = game.spawn_army(1, (2, 1), {"soldado": 45})

    rng_before = game.rng.getstate()
    digest_before = state_digest(game)

    preview = predict_battle(atk, dfn, game.world, game.classes, game.config["batalla"])

    assert preview.ratio > 0
    assert game.rng.getstate() == rng_before
    assert state_digest(game) == digest_before


# --- path_turn_markers -------------------------------------------------------


def test_path_turn_markers_empty_and_zero_speed():
    world = _flat_world()
    army = Army(id=0, owner=0, position=(0, 0), composition={"soldado": 10})
    empty_army = Army(id=1, owner=0, position=(0, 0), composition={})

    assert path_turn_markers(army, [], world, CLASSES, CONFIG) == []
    assert path_turn_markers(empty_army, [(1, 0), (2, 0)], world, CLASSES, CONFIG) == []


def test_path_turn_markers_plains_single_and_multi_turn():
    world = _flat_world(width=10, height=3)
    # Soldado: velocidad 3; llanura cuesta 1.
    soldiers = Army(id=0, owner=0, position=(0, 1), composition={"soldado": 20})

    short_path = [(1, 1), (2, 1), (3, 1)]
    assert path_turn_markers(soldiers, short_path, world, CLASSES, CONFIG) == [
        ((3, 1), 1),
    ]

    long_path = [(1, 1), (2, 1), (3, 1), (4, 1), (5, 1), (6, 1), (7, 1)]
    assert path_turn_markers(soldiers, long_path, world, CLASSES, CONFIG) == [
        ((3, 1), 1),
        ((6, 1), 2),
        ((7, 1), 3),
    ]


def test_path_turn_markers_forest_and_mountain_slowdowns():
    world = _flat_world(width=8, height=3)
    # (1,1)=llanura(1), (2,1)=bosque(2), (3,1)=bosque(2), (4,1)=montaña(3), (5,1)=llanura(1)
    world.tiles[1][2] = Terrain.FOREST
    world.tiles[1][3] = Terrain.FOREST
    world.tiles[1][4] = Terrain.MOUNTAIN

    soldiers = Army(id=0, owner=0, position=(0, 1), composition={"soldado": 20})  # vel 3
    path = [(1, 1), (2, 1), (3, 1), (4, 1), (5, 1)]

    # T1: (1,1)[1] + (2,1)[2] = 3 -> termina en (2,1)
    # T2: (3,1)[2], luego (4,1) cuesta 3 (2+3 > 3) -> termina en (3,1)
    # T3: (4,1)[3], luego (5,1) cuesta 1 (3+1 > 3) -> termina en (4,1)
    # T4: (5,1)[1] -> termina en (5,1)
    assert path_turn_markers(soldiers, path, world, CLASSES, CONFIG) == [
        ((2, 1), 1),
        ((3, 1), 2),
        ((4, 1), 3),
        ((5, 1), 4),
    ]


def test_path_turn_markers_respects_class_terrain_override_and_first_step_rule():
    world = _flat_world(width=6, height=3)
    for x in (1, 2, 3, 4):
        world.tiles[1][x] = Terrain.MARSH

    # Partisanos puros: vel 4 y pantano les cuesta 1 => 4 tiles en 1 turno.
    partisans = Army(id=0, owner=0, position=(0, 1), composition={"partisano": 15})
    path = [(1, 1), (2, 1), (3, 1), (4, 1)]
    assert path_turn_markers(partisans, path, world, CLASSES, CONFIG) == [((4, 1), 1)]

    # Ejército mixto (partisano + soldado): vel 3 y pantano cuesta 3 => 1 tile/turno.
    mixed = Army(
        id=1, owner=0, position=(0, 1), composition={"partisano": 10, "soldado": 10}
    )
    assert path_turn_markers(mixed, path, world, CLASSES, CONFIG) == [
        ((1, 1), 1),
        ((2, 1), 2),
        ((3, 1), 3),
        ((4, 1), 4),
    ]

    # Primer paso siempre permitido aunque el costo supere la velocidad.
    slow_cfg = dict(CONFIG, costo_terreno=dict(CONFIG["costo_terreno"], mountain=5))
    world.tiles[1][1] = Terrain.MOUNTAIN
    world.tiles[1][2] = Terrain.PLAINS
    assert path_turn_markers(mixed, [(1, 1), (2, 1)], world, CLASSES, slow_cfg) == [
        ((1, 1), 1),
        ((2, 1), 2),
    ]


# --- Telemetría transitoria en Game ------------------------------------------


def test_turn_telemetry_populated_cleared_and_not_serialized():
    game = _make_game()
    # Pueblo neutral en (2, 1) para capturar; fuerte propio en (0, 2) produce tropas.
    town_pos = (2, 1)
    game.world.towns.append(Town(position=town_pos, owner=-1))
    # Fuerte neutral en (1, 3) para capturar también.
    fort_pos = (1, 3)
    game.world.forts.append(Fort(position=fort_pos, owner=-1))

    # Ejército que captura el pueblo.
    capturer_town = game.spawn_army(0, (1, 1), {"soldado": 10})
    # Ejército que captura el fuerte neutral.
    capturer_fort = game.spawn_army(0, (1, 2), {"soldado": 10})
    # Dos ejércitos que chocan en combate (bajas en ambas posiciones pre-retirada).
    atk = game.spawn_army(0, (4, 1), {"soldado": 50})
    dfn = game.spawn_army(1, (5, 1), {"soldado": 45})

    game.run_turn(
        [
            MoveOrder(army_id=capturer_town.id, path=(town_pos,)),
            MoveOrder(army_id=capturer_fort.id, path=(fort_pos,)),
            MoveOrder(army_id=atk.id, path=((5, 1),)),
        ]
    )

    # Capturas registradas con tipo correcto.
    assert (town_pos, 0, "town") in game.last_captures
    assert (fort_pos, 0, "fort") in game.last_captures

    # Bajas registradas en las posiciones previas a cualquier retirada.
    casualty_by_owner = {owner: (pos, count) for pos, owner, count in game.last_casualties}
    assert 0 in casualty_by_owner and 1 in casualty_by_owner
    assert casualty_by_owner[0][0] == (4, 1) and casualty_by_owner[0][1] > 0
    assert casualty_by_owner[1][0] == (5, 1) and casualty_by_owner[1][1] > 0

    # Producción registrada: comida del pueblo capturado y tropas en los fuertes.
    assert (town_pos, game.config["comida_por_town"], "food") in game.last_production
    troop_prod = [entry for entry in game.last_production if entry[2] == "troops"]
    assert troop_prod
    assert all(amount > 0 for _, amount, _ in troop_prod)

    # Telemetría NO se serializa y NO altera el state_digest.
    raw = game.to_dict()
    assert "last_captures" not in raw
    assert "last_casualties" not in raw
    assert "last_production" not in raw

    digest_with_telemetry = state_digest(game)
    restored = Game.from_dict(raw)
    assert restored.last_captures == []
    assert restored.last_casualties == []
    assert restored.last_production == []
    assert state_digest(restored) == digest_with_telemetry

    # Al iniciar el siguiente turno sin combates ni capturas, se limpia lo previo.
    game.run_turn([])
    assert game.last_captures == []
    assert game.last_casualties == []
    # En este turno sigue produciendo comida el pueblo de J0.
    assert (town_pos, game.config["comida_por_town"], "food") in game.last_production
