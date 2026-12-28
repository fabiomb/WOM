"""Tests del modelo de combate táctico en tiempo real (wom/core/tactical.py)."""

import random

from wom.core.army import Army
from wom.core.battle import BattleOutcome
from wom.core.config import load_game_config, load_unit_classes
from wom.core.tactical import (
    ABILITY_ORDER,
    ABILITY_SPECS,
    FieldFeature,
    TacticalBattle,
    Unit,
    build_tactical_battle,
)
from wom.core.worldmap import Fort, Terrain, WorldMap


def _world(width=10, height=8) -> WorldMap:
    tiles = [[Terrain.PLAINS] * width for _ in range(height)]
    return WorldMap(width=width, height=height, tiles=tiles)


def _classes():
    return load_unit_classes()


def _cfg():
    return load_game_config()["batalla"]


def _run(battle, dt=1 / 30, max_steps=10000):
    steps = 0
    while not battle.finished and steps < max_steps:
        battle.step(dt)
        steps += 1
    return battle


def test_atacante_superior_gana_en_campo_abierto():
    world = _world()
    attacker = Army(id=0, owner=0, position=(2, 2), composition={"soldado": 100})
    defender = Army(id=1, owner=1, position=(5, 2), composition={"soldado": 15})
    battle = build_tactical_battle(
        attacker, defender, world, _classes(), _cfg(), random.Random(1)
    )
    _run(battle)
    assert battle.finished
    assert battle.outcome() in (
        BattleOutcome.ATTACKER_WINS,
        BattleOutcome.DEFENDER_RETREATS,
    )
    result = battle.to_battle_result()
    # El defensor inferior sufre más bajas que el atacante.
    assert sum(result.defender_losses.values()) > sum(result.attacker_losses.values())


def test_set_formation_reordena_dentro_de_la_zona():
    world = _world()
    attacker = Army(id=0, owner=0, position=(2, 2),
                    composition={"soldado": 40, "arquero": 20, "caballero": 20})
    defender = Army(id=1, owner=1, position=(7, 2), composition={"soldado": 30})
    battle = build_tactical_battle(
        attacker, defender, world, _classes(), _cfg(), random.Random(1)
    )
    antes = {u.id: (u.x, u.y) for u in battle.units if u.owner == 0}
    battle.set_formation(0, "clasica")
    assert battle.formation_of(0) == "clasica"
    x0, x1, y0, y1 = battle.attacker_zone
    movio = False
    for u in battle.units:
        if u.owner != 0:
            continue
        assert x0 - 1e-6 <= u.x <= x1 + 1e-6 and y0 - 1e-6 <= u.y <= y1 + 1e-6
        if antes[u.id] != (u.x, u.y):
            movio = True
    assert movio  # cambiar de formación reubica las fichas


def test_resultado_determinista_con_mismo_seed():
    world = _world()

    def jugar():
        a = Army(id=0, owner=0, position=(2, 2), composition={"soldado": 40, "arquero": 20})
        d = Army(id=1, owner=1, position=(5, 2), composition={"caballero": 30, "soldado": 20})
        b = build_tactical_battle(a, d, world, _classes(), _cfg(), random.Random(7))
        _run(b)
        r = b.to_battle_result()
        return (r.outcome, r.attacker_losses, r.defender_losses)

    assert jugar() == jugar()


def test_bajas_no_superan_la_composicion():
    world = _world()
    attacker = Army(id=0, owner=0, position=(2, 2), composition={"caballero": 60})
    defender = Army(id=1, owner=1, position=(5, 2), composition={"arquero": 50})
    battle = build_tactical_battle(
        attacker, defender, world, _classes(), _cfg(), random.Random(3)
    )
    _run(battle)
    result = battle.to_battle_result()
    for cid, lost in result.attacker_losses.items():
        assert lost <= attacker.composition[cid]
    for cid, lost in result.defender_losses.items():
        assert lost <= defender.composition[cid]


def test_escenario_fuerte_arma_muralla_y_puerta():
    world = _world()
    world.forts.append(Fort(position=(5, 2), owner=1))
    attacker = Army(id=0, owner=0, position=(4, 2), composition={"soldado": 50})
    defender = Army(id=1, owner=1, position=(5, 2), composition={"soldado": 30})
    battle = build_tactical_battle(
        attacker, defender, world, _classes(), _cfg(), random.Random(5)
    )
    assert battle.defender_in_fort
    assert battle.walls  # hay muralla
    assert battle.gate_cells  # y una puerta
    # El defensor atrincherado nunca se marca como quebrado (pelea hasta morir).
    _run(battle)
    assert battle.defender_owner not in battle._broken


def test_defensor_en_fuerte_no_se_retira_en_el_resultado():
    world = _world()
    world.forts.append(Fort(position=(5, 2), owner=1))
    attacker = Army(id=0, owner=0, position=(4, 2), composition={"soldado": 100, "arquero": 40})
    defender = Army(id=1, owner=1, position=(5, 2), composition={"soldado": 10})
    battle = build_tactical_battle(
        attacker, defender, world, _classes(), _cfg(), random.Random(9)
    )
    _run(battle)
    # Atrincherado: o aguanta o lo destruyen, pero no figura como retirado.
    assert battle.outcome() != BattleOutcome.DEFENDER_RETREATS


def test_ordenes_de_grupo_se_asignan():
    world = _world()
    attacker = Army(id=0, owner=0, position=(2, 2), composition={"soldado": 20})
    defender = Army(id=1, owner=1, position=(5, 2), composition={"soldado": 20})
    battle = build_tactical_battle(
        attacker, defender, world, _classes(), _cfg(), random.Random(2)
    )
    mine = [u.id for u in battle.units if u.owner == 0]
    battle.command(mine, "hold")
    assert all(battle.unit_by_id(uid).order == ("hold",) for uid in mine)
    battle.command(mine, "move", (8.0, 4.0))
    assert all(battle.unit_by_id(uid).order[0] == "move" for uid in mine)


# --- obstáculos y rasgos del campo ----------------------------------------


def _direct_battle(units, *, obstacles=(), defender_in_fort=False, terrain="plains"):
    return TacticalBattle(
        attacker_owner=0,
        defender_owner=1,
        units=units,
        classes=_classes(),
        battle_config=_cfg(),
        attacker_terrain=terrain,
        defender_terrain=terrain,
        defender_in_fort=defender_in_fort,
        defender_in_town=False,
        field_w=24,
        field_h=12,
        obstacles=tuple(obstacles),
        rng=random.Random(1),
    )


def test_generacion_de_obstaculos_por_terreno():
    cases = [
        (Terrain.FOREST, "tree_grove", 5, 1.1, 1.5),
        (Terrain.FOREST_LIGHT, "tree_grove", 3, 1.1, 1.5),
        (Terrain.MOUNTAIN, "rock_ridge", 4, 0.95, 1.3),
        (Terrain.MOUNTAIN_LIGHT, "rock_ridge", 2, 0.95, 1.3),
        (Terrain.MARSH, "bog_pool", 5, 1.2, 1.6),
    ]
    for terr, expected_kind, expected_count, rmin, rmax in cases:
        world = _world()
        world.tiles[2][5] = terr
        a = Army(id=0, owner=0, position=(2, 2), composition={"soldado": 20})
        d = Army(id=1, owner=1, position=(5, 2), composition={"soldado": 20})
        b1 = build_tactical_battle(a, d, world, _classes(), _cfg(), random.Random(42))
        b2 = build_tactical_battle(a, d, world, _classes(), _cfg(), random.Random(42))
        assert b1.obstacles == b2.obstacles
        assert len(b1.obstacles) == expected_count
        for feat in b1.obstacles:
            assert feat.kind == expected_kind
            assert 0.30 * b1.field_w <= feat.x <= 0.70 * b1.field_w
            assert 1.5 <= feat.y <= b1.field_h - 1.5
            assert rmin <= feat.radius <= rmax

    # Llanura despejada y fuerte sin obstáculos.
    plain_world = _world()
    a = Army(id=0, owner=0, position=(2, 2), composition={"soldado": 20})
    d = Army(id=1, owner=1, position=(5, 2), composition={"soldado": 20})
    assert build_tactical_battle(a, d, plain_world, _classes(), _cfg(), random.Random(1)).obstacles == ()

    # Fallback al terreno del atacante si el defensor está en llanura.
    plain_world.tiles[2][2] = Terrain.FOREST_LIGHT
    b_fb = build_tactical_battle(a, d, plain_world, _classes(), _cfg(), random.Random(1))
    assert len(b_fb.obstacles) == 3 and all(f.kind == "tree_grove" for f in b_fb.obstacles)

    # En fuerte nunca se generan obstáculos de campo abierto.
    fort_world = _world()
    fort_world.tiles[2][5] = Terrain.MOUNTAIN
    fort_world.forts.append(Fort(position=(5, 2), owner=1))
    b_fort = build_tactical_battle(a, d, fort_world, _classes(), _cfg(), random.Random(1))
    assert b_fort.obstacles == ()


def test_rock_ridge_impide_paso_y_da_altura_a_arqueros():
    import math

    rock = FieldFeature("rock_ridge", 10.0, 6.0, 1.2)
    u_atk = Unit(id=0, owner=0, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=8.0, y=6.0)
    u_def = Unit(id=1, owner=1, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=13.0, y=6.0)
    battle = _direct_battle([u_atk, u_def], obstacles=(rock,))
    battle.command([1], "hold")
    for _ in range(90):
        battle.step(1 / 30)
        assert math.hypot(u_atk.x - rock.x, u_atk.y - rock.y) >= rock.radius - 1e-2
    # Logró bordear el risco y acercarse hacia la derecha.
    assert u_atk.x > rock.x

    # Arquero cerca de rock_ridge dispara por encima con +15% de daño.
    a_base = Unit(id=0, owner=0, class_id="arquero", troops0=20, hp=20.0, max_hp=20.0, x=8.2, y=6.0)
    t_base = Unit(id=1, owner=1, class_id="soldado", troops0=50, hp=50.0, max_hp=50.0, x=12.0, y=6.0)
    b_open = _direct_battle([a_base, t_base], obstacles=())
    b_open.command([1], "hold")
    b_open.step(1 / 30)
    dmg_open = 50.0 - t_base.hp

    a_high = Unit(id=0, owner=0, class_id="arquero", troops0=20, hp=20.0, max_hp=20.0, x=8.2, y=6.0)
    t_high = Unit(id=1, owner=1, class_id="soldado", troops0=50, hp=50.0, max_hp=50.0, x=12.0, y=6.0)
    b_high = _direct_battle([a_high, t_high], obstacles=(rock,))
    b_high.command([1], "hold")
    b_high.step(1 / 30)
    dmg_high = 50.0 - t_high.hp
    assert dmg_open > 0
    assert abs(dmg_high / dmg_open - 1.15) < 1e-4


def test_bog_pool_ralentiza_salvo_partisanos_y_tree_grove_frena_caballeros():
    bog = FieldFeature("bog_pool", 10.0, 6.0, 2.0)
    s_plain = Unit(id=0, owner=0, class_id="soldado", troops0=10, hp=10.0, max_hp=10.0, x=9.5, y=6.0)
    s_bog = Unit(id=0, owner=0, class_id="soldado", troops0=10, hp=10.0, max_hp=10.0, x=9.5, y=6.0)
    p_plain = Unit(id=0, owner=0, class_id="partisano", troops0=10, hp=10.0, max_hp=10.0, x=9.5, y=6.0)
    p_bog = Unit(id=0, owner=0, class_id="partisano", troops0=10, hp=10.0, max_hp=10.0, x=9.5, y=6.0)
    dummy = lambda: Unit(id=1, owner=1, class_id="soldado", troops0=10, hp=10.0, max_hp=10.0, x=20.0, y=6.0)

    for u, obs in ((s_plain, ()), (s_bog, (bog,)), (p_plain, ()), (p_bog, (bog,))):
        b = _direct_battle([u, dummy()], obstacles=obs)
        b.step(0.1)

    assert abs((s_bog.x - 9.5) / (s_plain.x - 9.5) - 0.60) < 1e-4
    assert abs((p_bog.x - 9.5) / (p_plain.x - 9.5) - 1.0) < 1e-4

    # Arboleda: frena caballeros (* 0.65) y cubre a partisanos/arqueros (* 0.85 daño).
    grove = FieldFeature("tree_grove", 10.0, 6.0, 2.0)
    c_plain = Unit(id=0, owner=0, class_id="caballero", troops0=10, hp=10.0, max_hp=10.0, x=9.5, y=6.0)
    c_grove = Unit(id=0, owner=0, class_id="caballero", troops0=10, hp=10.0, max_hp=10.0, x=9.5, y=6.0)
    _direct_battle([c_plain, dummy()], obstacles=()).step(0.1)
    _direct_battle([c_grove, dummy()], obstacles=(grove,)).step(0.1)
    assert abs((c_grove.x - 9.5) / (c_plain.x - 9.5) - 0.65) < 1e-4
    assert c_plain.charge_meter > 0.0 and c_grove.charge_meter == 0.0

    atk1 = Unit(id=0, owner=0, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=9.5, y=6.0)
    def1 = Unit(id=1, owner=1, class_id="partisano", troops0=40, hp=40.0, max_hp=40.0, x=10.0, y=6.0)
    _direct_battle([atk1, def1], obstacles=()).step(1 / 30)
    dmg_no_cover = 40.0 - def1.hp

    atk2 = Unit(id=0, owner=0, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=9.5, y=6.0)
    def2 = Unit(id=1, owner=1, class_id="partisano", troops0=40, hp=40.0, max_hp=40.0, x=10.0, y=6.0)
    _direct_battle([atk2, def2], obstacles=(grove,)).step(1 / 30)
    dmg_cover = 40.0 - def2.hp
    assert abs(dmg_cover / dmg_no_cover - 0.85) < 1e-4


# --- carga de caballería, flanqueo y moral --------------------------------


def test_carga_de_caballeria_multiplica_dano_y_emite_evento():
    # Sin carga
    c0 = Unit(id=0, owner=0, class_id="caballero", troops0=20, hp=20.0, max_hp=20.0, x=9.4, y=6.0)
    d0 = Unit(id=1, owner=1, class_id="soldado", troops0=50, hp=50.0, max_hp=50.0, x=10.0, y=6.0)
    b0 = _direct_battle([c0, d0])
    b0.command([1], "hold")
    b0.step(1 / 30)
    dmg_normal = 50.0 - d0.hp
    assert (0, 1, "") in b0.hit_events

    # Con carga acumulada (>= 0.7)
    c1 = Unit(id=0, owner=0, class_id="caballero", troops0=20, hp=20.0, max_hp=20.0, x=9.4, y=6.0)
    d1 = Unit(id=1, owner=1, class_id="soldado", troops0=50, hp=50.0, max_hp=50.0, x=10.0, y=6.0)
    b1 = _direct_battle([c1, d1])
    c1.charge_meter = 0.85
    b1.command([1], "hold")
    b1.step(1 / 30)
    dmg_charge = 50.0 - d1.hp
    assert abs(dmg_charge / dmg_normal - 1.45) < 1e-4
    assert c1.charge_meter == 0.0
    assert (0, 1, "charge") in b1.hit_events
    assert b1._morale_bonus[1] <= -2.0


def test_flanqueo_multiplica_dano_y_baja_moral():
    # Ataque frontal: atacante a la izquierda del defensor que mira a la izquierda (facing_x = -1).
    a_front = Unit(id=0, owner=0, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=9.4, y=6.0)
    d_front = Unit(id=1, owner=1, class_id="soldado", troops0=50, hp=50.0, max_hp=50.0, x=10.0, y=6.0)
    b_front = _direct_battle([a_front, d_front])
    b_front.command([1], "hold")
    b_front.step(1 / 30)
    dmg_front = 50.0 - d_front.hp

    # Ataque por la espalda: atacante en x=10.6 detrás del defensor en x=10.0 mirando a -1.
    a_back = Unit(id=0, owner=0, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=10.6, y=6.0)
    d_back = Unit(id=1, owner=1, class_id="soldado", troops0=50, hp=50.0, max_hp=50.0, x=10.0, y=6.0)
    b_back = _direct_battle([a_back, d_back])
    b_back.command([1], "hold")
    b_back.step(1 / 30)
    dmg_back = 50.0 - d_back.hp
    assert abs(dmg_back / dmg_front - 1.25) < 1e-4
    assert (0, 1, "flank") in b_back.hit_events
    assert b_back._morale_bonus[1] <= -1.2


def test_moral_y_quiebre_respetan_fuerte():
    # Campo abierto: cuando la moral cae al umbral, el bando se quiebra.
    a = Unit(id=0, owner=0, class_id="soldado", troops0=40, hp=40.0, max_hp=40.0, x=5.0, y=6.0)
    d = Unit(id=1, owner=1, class_id="soldado", troops0=40, hp=40.0, max_hp=40.0, x=15.0, y=6.0)
    b = _direct_battle([a, d])
    assert b.morale[0] == 100.0 and b.morale[1] == 100.0
    d.hp = 10.0  # 25% = umbral_quiebre
    b.step(1 / 30)
    assert b.morale[1] <= 25.0
    assert 1 in b._broken

    # Defensor en fuerte: nunca se quiebra aunque su moral caiga a 0.
    a2 = Unit(id=0, owner=0, class_id="soldado", troops0=40, hp=40.0, max_hp=40.0, x=5.0, y=6.0)
    d2 = Unit(id=1, owner=1, class_id="soldado", troops0=40, hp=5.0, max_hp=40.0, x=15.0, y=6.0)
    b_fort = _direct_battle([a2, d2], defender_in_fort=True)
    b_fort._morale_bonus[1] = -30.0
    b_fort.step(1 / 30)
    assert b_fort.morale[1] == 0.0
    assert 1 not in b_fort._broken


# --- habilidades de comandante --------------------------------------------


def test_habilidades_activacion_cooldown_y_decaimiento():
    a = Unit(id=0, owner=0, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=5.0, y=6.0)
    d = Unit(id=1, owner=1, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=15.0, y=6.0)
    b = _direct_battle([a, d])

    assert ABILITY_ORDER == ("shield_wall", "arrow_volley", "war_cry")
    assert not b.use_ability(0, "inexistente")
    assert not b.use_ability(99, "war_cry")

    assert b.use_ability(0, "shield_wall") is True
    assert (0, "shield_wall") in b.ability_events
    assert b.use_ability(0, "shield_wall") is False  # en cooldown

    act, cd = b.ability_state(0)["shield_wall"]
    assert act == ABILITY_SPECS["shield_wall"]["duration"]
    assert cd == ABILITY_SPECS["shield_wall"]["cooldown"]

    # Avanza el tiempo: decae activo y cooldown; el evento se mantiene en el
    # primer step y se limpia en el siguiente.
    b.command([0, 1], "hold")
    b.step(2.0)
    assert (0, "shield_wall") in b.ability_events
    act2, cd2 = b.ability_state(0)["shield_wall"]
    assert abs(act2 - (act - 2.0)) < 1e-6
    assert abs(cd2 - (cd - 2.0)) < 1e-6

    b.step(17.0)
    assert b.ability_events == []
    assert b.ability_state(0)["shield_wall"] == (0.0, 0.0)
    assert b.use_ability(0, "shield_wall") is True  # disponible de nuevo


def test_efectos_de_shield_wall_arrow_volley_y_war_cry():
    # shield_wall: reduce daño recibido por soldado/partisano a 0.65x.
    a1 = Unit(id=0, owner=0, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=9.4, y=6.0)
    d1 = Unit(id=1, owner=1, class_id="soldado", troops0=50, hp=50.0, max_hp=50.0, x=10.0, y=6.0)
    b1 = _direct_battle([a1, d1])
    b1.command([1], "hold")
    b1.step(1 / 30)
    dmg_base = 50.0 - d1.hp

    a2 = Unit(id=0, owner=0, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=9.4, y=6.0)
    d2 = Unit(id=1, owner=1, class_id="soldado", troops0=50, hp=50.0, max_hp=50.0, x=10.0, y=6.0)
    b2 = _direct_battle([a2, d2])
    b2.command([1], "hold")
    assert b2.use_ability(1, "shield_wall")
    b2.step(1 / 30)
    dmg_shield = 50.0 - d2.hp
    assert abs(dmg_shield / dmg_base - 0.65) < 1e-4

    # arrow_volley: reduce cooldown de ataque de arquero a 0.62x.
    ar = Unit(id=0, owner=0, class_id="arquero", troops0=20, hp=20.0, max_hp=20.0, x=5.0, y=6.0)
    tg = Unit(id=1, owner=1, class_id="soldado", troops0=50, hp=50.0, max_hp=50.0, x=9.0, y=6.0)
    b_av = _direct_battle([ar, tg])
    b_av.command([1], "hold")
    assert b_av.use_ability(0, "arrow_volley")
    b_av.step(1 / 30)
    assert abs(ar.cooldown - _cfg()["tactico"]["cooldown_ataque"] * 0.62) < 1e-4

    # war_cry: +25% velocidad, +20% daño y +12 moral inmediata (tope 100).
    w_a = Unit(id=0, owner=0, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=9.4, y=6.0)
    w_d = Unit(id=1, owner=1, class_id="soldado", troops0=50, hp=50.0, max_hp=50.0, x=10.0, y=6.0)
    b_wc = _direct_battle([w_a, w_d])
    b_wc.command([1], "hold")
    w_a.hp = 12.0  # moral base = 60
    b_wc._recompute_morale()
    assert abs(b_wc.morale[0] - 60.0) < 1e-4
    assert b_wc.use_ability(0, "war_cry")
    assert abs(b_wc.morale[0] - 72.0) < 1e-4
    b_wc.step(1 / 30)
    # Daño escalado por 1.20 * (12/20 tropas) respecto de dmg_base.
    dmg_wc = 50.0 - w_d.hp
    assert abs(dmg_wc / (dmg_base * (12 / 20)) - 1.20) < 1e-4

    # Velocidad con war_cry: 1.25x.
    m_base = Unit(id=0, owner=0, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=5.0, y=6.0)
    m_wc = Unit(id=0, owner=0, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=5.0, y=6.0)
    _direct_battle([m_base, Unit(id=1, owner=1, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=20.0, y=6.0)]).step(0.1)
    bw = _direct_battle([m_wc, Unit(id=1, owner=1, class_id="soldado", troops0=20, hp=20.0, max_hp=20.0, x=20.0, y=6.0)])
    bw.use_ability(0, "war_cry")
    bw.step(0.1)
    assert abs((m_wc.x - 5.0) / (m_base.x - 5.0) - 1.25) < 1e-4
