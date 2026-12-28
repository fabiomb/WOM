"""Smoke tests de la pantalla de combate táctico (driver dummy de SDL)."""

import os
import random

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame
import pytest

from wom.core.army import Army
from wom.core.config import load_game_config, load_unit_classes
from wom.core.tactical import build_tactical_battle
from wom.core.worldmap import Fort, Terrain, WorldMap
from wom.ui import theme
from wom.ui.battle_screen import HORIZON_FORT, HORIZON_OPEN, BattleScreen


@pytest.fixture(scope="module")
def screen():
    pygame.init()
    yield pygame.display.set_mode(theme.WINDOW_SIZE)
    pygame.quit()


def _battle():
    tiles = [[Terrain.PLAINS] * 10 for _ in range(8)]
    world = WorldMap(width=10, height=8, tiles=tiles)
    a = Army(id=0, owner=0, position=(2, 2), composition={"soldado": 30, "arquero": 10})
    d = Army(id=1, owner=1, position=(6, 2), composition={"soldado": 25, "caballero": 10})
    return build_tactical_battle(
        a, d, world, load_unit_classes(), load_game_config()["batalla"], random.Random(4)
    )


def _fort_battle():
    tiles = [[Terrain.PLAINS] * 10 for _ in range(8)]
    world = WorldMap(width=10, height=8, tiles=tiles)
    world.forts.append(Fort(position=(6, 2), owner=1))
    a = Army(id=0, owner=0, position=(5, 2), composition={"soldado": 30})
    d = Army(id=1, owner=1, position=(6, 2), composition={"soldado": 25})
    return build_tactical_battle(
        a, d, world, load_unit_classes(), load_game_config()["batalla"], random.Random(4)
    )


class _RecSound:
    """Doble del SoundPlayer que registra los disparos (para los tests)."""

    def __init__(self):
        self.events: list = []
        self.loop: str | None = None
        self.stops = 0

    def play(self, event):
        self.events.append(event)

    def play_throttled(self, event, cooldown_ms=350):
        self.events.append(event)

    def play_attack(self, class_id):
        self.events.append(("attack", class_id))

    def start_loop(self, event):
        self.loop = event

    def stop_loop(self):
        self.stops += 1
        self.loop = None


def test_ambientacion_marcha_luego_fragor(screen):
    snd = _RecSound()
    bs = BattleScreen(_battle(), human_owner=0, sound=snd)
    bs.phase = "fighting"
    bs._update_sounds()                 # sin contacto aún → marcha
    assert snd.loop == "march"
    bs.battle.elapsed = 3.0             # pasado el umbral → fragor de batalla
    bs._update_sounds()
    assert snd.loop == "battle"


def test_muerte_dispara_quejido(screen):
    snd = _RecSound()
    bs = BattleScreen(_battle(), human_owner=0, sound=snd)
    bs.phase = "fighting"
    bs.battle.elapsed = 3.0
    bs._update_sounds()                 # fija el conteo de fichas activas
    snd.events.clear()
    bs.battle.units[0].hp = 0           # una ficha cae
    bs._update_sounds()
    assert "death" in snd.events


def test_planificacion_no_hace_ruido(screen):
    snd = _RecSound()
    bs = BattleScreen(_battle(), human_owner=0, sound=snd)
    assert bs.phase == "planning"
    bs._update_sounds()                 # en preparación no suena nada
    assert snd.loop is None and snd.events == []


def test_campo_abierto_usa_fondo_y_profundidad(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    assert bs.has_bg  # campo abierto: carga el fondo de pradera
    assert bs._horizon == HORIZON_OPEN
    # Profundidad: las de arriba (lejos) más chicas que las de abajo (cerca).
    assert bs._depth(0) < bs._depth(bs.battle.field_h)
    assert abs(bs._depth(0) - 0.8) < 1e-6
    bs.draw(screen)  # render con fondo sin lanzar


def test_castillo_usa_fondo_de_fuerte(screen):
    bs = BattleScreen(_fort_battle(), human_owner=0)
    assert bs.has_bg                     # el fuerte tiene su propio fondo
    assert bs._horizon == HORIZON_FORT   # terreno arranca ~1/3 (cielo arriba)
    assert bs.battle.walls and bs.battle.gate_cells  # muralla+puerta (colisión)
    bs.draw(screen)  # render con fondo de fuerte sin lanzar


def test_fuerte_inclina_la_grilla_y_to_cell_invierte_to_px(screen):
    bs = BattleScreen(_fort_battle(), human_owner=0)
    assert bs._shear > 0  # el fuerte inclina la grilla (perspectiva del patio)
    # Los clics siguen siendo correctos: to_cell deshace el shear de to_px.
    for cx, cy in [(3.0, 2.0), (8.0, 6.0), (5.5, 5.5)]:
        px, py = bs.to_px(cx, cy)
        rx, ry = bs.to_cell(px, py)
        assert abs(rx - cx) < 0.1 and abs(ry - cy) < 0.1
    # El campo abierto no se inclina.
    assert BattleScreen(_battle(), human_owner=0)._shear == 0.0


def test_render_y_pasos(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    bs.update()  # primer frame: fija el reloj
    for _ in range(5):
        bs.update()
        bs.draw(screen)  # no debe lanzar


def test_arranca_en_preparacion_con_tropas_en_aguantar(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    assert bs.phase == "planning"
    # Las fichas del humano arrancan aguantando (no atacan hasta que se ordena).
    mine = [u for u in bs.battle.units if u.owner == 0]
    assert mine and all(u.order == ("hold",) for u in mine)
    # En preparación, update no avanza la simulación.
    bs.update()
    t0 = bs.battle.elapsed
    for _ in range(5):
        bs.update()
    assert bs.battle.elapsed == t0 == 0.0
    # Espacio arranca el combate.
    bs.handle_event(pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_SPACE}))
    assert bs.phase == "fighting"


def test_contador_arranca_el_combate_al_llegar_a_cero(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    assert bs.phase == "planning"
    bs._countdown = 0.05
    bs.update()  # fija el reloj base
    bs._last_ticks -= 1000  # simula que pasó ~1s
    bs.update()  # el contador llega a 0 → empieza el combate
    assert bs.phase == "fighting"


def test_clic_simple_selecciona_una_unidad(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    unit = next(u for u in bs.battle.units if u.owner == 0)
    pos = bs.to_px(unit.x, unit.y)
    bs.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"pos": pos, "button": 1}))
    bs.handle_event(pygame.event.Event(pygame.MOUSEBUTTONUP, {"pos": pos, "button": 1}))
    assert bs.selected == {unit.id}


def test_teclas_1_4_cambian_la_formacion_en_preparacion(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    assert bs.phase == "planning"
    assert bs.formation == "linea"  # arranca en línea por defecto
    antes = {u.id: (u.x, u.y) for u in bs.battle.units if u.owner == 0}
    bs.handle_event(pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_2}))
    assert bs.formation == "clasica"
    assert bs.battle.formation_of(0) == "clasica"
    # reordenó al menos una ficha del humano
    assert any(
        antes[u.id] != (u.x, u.y) for u in bs.battle.units if u.owner == 0
    )
    bs.draw(screen)  # el panel de cuenta regresiva con el selector no lanza


def test_clic_en_etiqueta_de_formacion_la_aplica(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    rect, _text = bs._formation_rects["v"]
    bs.handle_event(
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"pos": rect.center, "button": 1})
    )
    assert bs.formation == "v"
    assert bs.battle.formation_of(0) == "v"
    assert bs._drag_start is None  # tomó el clic, no inició caja de selección


def test_no_se_cambia_formacion_una_vez_en_combate(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    bs.phase = "fighting"
    bs.handle_event(pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_3}))
    assert bs.formation == "linea"  # ya no se reordena en pleno combate


def test_boton_comenzar_arranca_el_combate(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    bs.handle_event(
        pygame.event.Event(
            pygame.MOUSEBUTTONDOWN, {"pos": bs._start_btn.center, "button": 1}
        )
    )
    assert bs.phase == "fighting"


def test_los_arqueros_generan_flechas(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    bs.phase = "fighting"
    bs.update()  # fija el reloj
    # Avanza el combate hasta que algún arquero dispare (genera flechas).
    saw_arrow = False
    for _ in range(600):
        bs.ai.update(bs.battle, 1 / 30)
        bs.battle.step(1 / 30)
        bs._spawn_arrows()
        bs._age_arrows(1 / 30)
        if bs._arrows:
            saw_arrow = True
            break
        if bs.battle.finished:
            break
    assert saw_arrow
    bs.draw(screen)  # dibuja flechas sin lanzar


def test_seleccion_y_orden(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    # Selecciona todas mis fichas con A y les da orden de aguantar con H.
    bs.handle_event(pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_a}))
    assert bs.selected
    bs.handle_event(pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_h}))
    assert all(
        bs.battle.unit_by_id(uid).order == ("hold",) for uid in bs.selected
    )


def test_boton_auto_resolver(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    bs.handle_event(
        pygame.event.Event(
            pygame.MOUSEBUTTONDOWN, {"pos": bs._auto_btn.center, "button": 1}
        )
    )
    assert bs.auto_resolve and bs.done


def test_batalla_corre_hasta_terminar_y_da_resultado(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    bs.update()
    # Simula muchos frames con dt fijo conduciendo el modelo directamente.
    for _ in range(20000):
        bs.ai.update(bs.battle, 1 / 30)
        bs.battle.step(1 / 30)
        if bs.battle.finished:
            break
    bs.result = bs.battle.to_battle_result()
    bs.draw(screen)  # dibuja el cartel de resultado sin lanzar
    assert bs.result is not None
    # Un clic cierra el resumen.
    bs.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"pos": (10, 10), "button": 1}))
    assert bs.done


def test_unit_frames_flip_espeja_y_cachea(screen):
    """`unit_frames(..., flip=True)` devuelve los frames espejados y cachea por
    orientación (el sprite base mira a la derecha)."""
    from wom.ui.assets import unit_frames

    normal = unit_frames("soldado", "walk", 48, flip=False)
    flipped = unit_frames("soldado", "walk", 48, flip=True)
    assert normal and len(flipped) == len(normal)
    # Espejo real: al menos un frame difiere de su versión sin espejar.
    assert any(
        pygame.image.tobytes(f, "RGBA") != pygame.image.tobytes(n, "RGBA")
        for f, n in zip(flipped, normal)
    )
    # Cacheado: segunda llamada devuelve exactamente las mismas superficies.
    assert unit_frames("soldado", "walk", 48, flip=True) is flipped


def test_soldado_encara_al_rival(screen):
    """El atacante (izquierda) mira a la derecha; el defensor (derecha) a la izq."""
    battle = _battle()
    bs = BattleScreen(battle, human_owner=0)
    bs.phase = "fighting"
    bs._update_anim(0.05)
    facings = {u.owner: bs._unit_anim[u.id]["facing"]
               for u in battle.units if u.class_id == "soldado" and u.id in bs._unit_anim}
    assert facings[battle.attacker_owner] == 1
    assert facings[battle.defender_owner] == -1


def test_encare_por_bando_en_la_formacion_inicial(screen):
    """En preparación (sin simular aún) el defensor ya se dibuja espejado: la
    orientación por bando aplica antes de que arranque `_update_anim`."""
    battle = _battle()
    bs = BattleScreen(battle, human_owner=0)  # fase de preparación, sin pasos
    assert not bs._unit_anim  # todavía no hay estado de animación
    assert bs._default_facing(battle.attacker_owner) == 1
    assert bs._default_facing(battle.defender_owner) == -1


def _terrain_battle(terrain: Terrain):
    tiles = [[terrain] * 10 for _ in range(8)]
    world = WorldMap(width=10, height=8, tiles=tiles)
    a = Army(
        id=0, owner=0, position=(2, 2),
        composition={"soldado": 25, "arquero": 15, "caballero": 10},
    )
    d = Army(
        id=1, owner=1, position=(6, 2),
        composition={"soldado": 25, "arquero": 10, "partisano": 15},
    )
    return build_tactical_battle(
        a, d, world, load_unit_classes(), load_game_config()["batalla"], random.Random(9)
    )


class _FakeNet:
    """Doble mínimo de NetGame para verificar el ruteo de habilidades y VFX en red."""

    def __init__(self, *, is_host: bool = False):
        self.is_host = is_host
        self.phase = "fighting"
        self.countdown = 0.0
        self.abilities_sent: list[str] = []
        self._hits: list[tuple[int, int, str]] = []
        self._ability_evs: list[tuple[int, str]] = []
        self._arrows: list[list[float]] = []

    def battle_phase(self) -> str:
        return self.phase

    def battle_countdown(self) -> float:
        return self.countdown

    def battle_interpolate(self, dt: float) -> None:
        pass

    def battle_arrows(self):
        out, self._arrows = self._arrows, []
        return out

    def battle_hits(self):
        out, self._hits = self._hits, []
        return out

    def battle_ability_events(self):
        out, self._ability_evs = self._ability_evs, []
        return out

    def battle_use_ability(self, ability_id: str) -> None:
        self.abilities_sent.append(ability_id)


def test_habilidades_teclas_qwe_y_clic_single_player(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    # En preparación, Q no dispara ni el clic en el dock abre caja de arrastre.
    bs.handle_event(pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_q}))
    assert bs.battle.ability_state(0)["shield_wall"][0] == 0.0
    sw_rect = bs._ability_rects["shield_wall"]
    bs.handle_event(
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"pos": sw_rect.center, "button": 1})
    )
    assert bs._drag_start is None
    assert bs.battle.ability_state(0)["shield_wall"][0] == 0.0

    # En combate, Q / W / E y clic en botones activan las habilidades.
    bs.phase = "fighting"
    bs.handle_event(pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_q}))
    assert bs.battle.ability_state(0)["shield_wall"][0] > 0.0

    av_rect = bs._ability_rects["arrow_volley"]
    bs.handle_event(
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"pos": av_rect.center, "button": 1})
    )
    assert bs._drag_start is None  # consumió el clic
    assert bs.battle.ability_state(0)["arrow_volley"][0] > 0.0

    bs.handle_event(pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_e}))
    assert bs.battle.ability_state(0)["war_cry"][0] > 0.0
    bs.draw(screen)


def test_habilidades_en_red_enrutan_por_net(screen):
    net = _FakeNet(is_host=False)
    snd = _RecSound()
    battle = _battle()
    bs = BattleScreen(battle, human_owner=0, net=net, participant=True, sound=snd)
    bs.phase = "fighting"

    bs.handle_event(pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_q}))
    wc_rect = bs._ability_rects["war_cry"]
    bs.handle_event(
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"pos": wc_rect.center, "button": 1})
    )
    assert net.abilities_sent == ["shield_wall", "war_cry"]
    assert bs._drag_start is None

    # El cliente también procesa hits + ability_events recibidos por red.
    atk = next(u for u in battle.units if u.owner == 0 and u.class_id == "soldado")
    tgt = next(u for u in battle.units if u.owner == 1)
    net._hits.append((atk.id, tgt.id, "flank"))
    net._ability_evs.append((0, "war_cry"))
    bs._update_net(0.03)
    assert tgt.id in bs._unit_hit
    assert bs._unit_anim[atk.id]["attack_t"] is not None
    assert ("attack", atk.class_id) in snd.events
    assert "turn_horn" in snd.events
    assert any(t.text == "¡FLANCO!" for t in bs.vfx.texts)
    assert any(t.text == "¡GRITO DE GUERRA!" for t in bs.vfx.texts)


def test_flechas_parabolicas_y_flechas_clavadas(screen):
    bs = BattleScreen(_battle(), human_owner=0)
    bs.phase = "fighting"
    arrow = bs._make_arrow(2.0, 4.0, 12.0, 4.0)
    assert 0.8 <= arrow["arc"] <= 3.2
    assert 0.24 <= arrow["dur"] <= 0.45
    bs._arrows.append(arrow)
    bs.draw(screen)  # dibuja en vuelo parabólico con sombra

    # Al completar dur, desaparece del aire y se clava en el suelo.
    bs._age_arrows(arrow["dur"] + 0.01)
    assert not bs._arrows
    assert len(bs._stuck_arrows) == 1
    bs.draw(screen)  # dibuja flecha clavada

    # Expira tras STUCK_ARROW_LIFE (4.5s).
    bs._age_arrows(5.0)
    assert not bs._stuck_arrows


@pytest.mark.parametrize("terrain", [Terrain.FOREST, Terrain.MOUNTAIN, Terrain.MARSH])
def test_render_obstaculos_terreno_y_fuerte(screen, terrain):
    battle = _terrain_battle(terrain)
    assert battle.obstacles  # forest/mountain/marsh generan obstáculos reales
    bs = BattleScreen(battle, human_owner=0)
    bs.phase = "fighting"
    bs.battle.use_ability(0, "shield_wall")
    bs.battle.use_ability(0, "arrow_volley")
    bs.battle.use_ability(0, "war_cry")
    bs.battle.step(0.05)
    bs._process_ability_events(list(bs.battle.ability_events))
    bs.vfx.update(0.05)
    bs.draw(screen)  # atmósfera + obstáculos ordenados + auras sin errores

    # También renderiza fuerte con insignia de defensa atrincherada.
    fort_bs = BattleScreen(_fort_battle(), human_owner=0)
    fort_bs.phase = "fighting"
    fort_bs.draw(screen)


def test_hit_flash_y_vfx_en_carga_y_flanco(screen):
    battle = _battle()
    bs = BattleScreen(battle, human_owner=0)
    bs.phase = "fighting"
    atk = next(u for u in battle.units if u.owner == 0)
    tgt = next(u for u in battle.units if u.owner == 1)

    bs._process_hits([(atk.id, tgt.id, "charge")])
    assert tgt.id in bs._unit_hit
    assert bs._unit_hit[tgt.id]["timer"] > 0.0
    assert bs.vfx.shake.amplitude >= 6.5
    assert len(bs.vfx.particles) >= 16
    assert any(t.text == "¡CARGA!" for t in bs.vfx.texts)
    bs.draw(screen)  # renderiza sprite con flash blanco + partículas + texto

    bs.vfx.clear()
    bs._process_hits([(atk.id, tgt.id, "flank")])
    assert bs.vfx.shake.amplitude == pytest.approx(4.0)
    assert any(t.text == "¡FLANCO!" for t in bs.vfx.texts)

    # El hit-flash expira después de 0.12s.
    bs._age_hits(0.20)
    assert tgt.id not in bs._unit_hit
