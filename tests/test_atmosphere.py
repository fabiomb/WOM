"""Tests de la capa atmosférica Dark Fantasy y su integración en UI/Settings."""

import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame
import pytest

import wom.persistence.settings as settings_mod
from wom.core.game import Game, Player
from wom.core.mapgen import MapParams
from wom.core.tactical import build_tactical_battle
from wom.core.victory import VictoryMode
from wom.persistence.settings import Settings, load_settings, save_settings
from wom.ui import theme
from wom.ui.atmosphere import (
    AmbientEmbers,
    draw_additive_glow,
    glow_sprite,
    mood_overlay,
)
from wom.ui.battle_screen import BattleScreen
from wom.ui.game_screen import GameScreen
from wom.ui.menu_screen import MenuScreen
from wom.ui.music import MusicPlayer


@pytest.fixture(scope="module")
def screen():
    pygame.init()
    yield pygame.display.set_mode(theme.WINDOW_SIZE)
    pygame.quit()


# --- AmbientEmbers --------------------------------------------------------


def test_ambient_embers_init_update_and_wrap():
    embers = AmbientEmbers(count=24, seed=42)
    assert len(embers.motes) == 24
    initial_positions = [(m.x, m.y) for m in embers.motes]
    for m in embers.motes:
        assert 0.0 <= m.x < 1.0
        assert 0.0 <= m.y < 1.0
        assert m.vy < 0.0  # ascienden suavemente
        assert m.size > 0.0
        assert 0 < m.alpha <= 255

    # dt <= 0 es no-op
    embers.update(0.0)
    embers.update(-0.5)
    assert [(m.x, m.y) for m in embers.motes] == initial_positions

    # Avance normal: las posiciones cambian y permanecen en [0, 1)
    embers.update(0.5)
    moved = [(m.x, m.y) for m in embers.motes]
    assert moved != initial_positions
    assert all(0.0 <= x < 1.0 and 0.0 <= y < 1.0 for x, y in moved)

    # Avance grande (fuerza múltiples wraps verticales y horizontales)
    embers.update(45.0)
    for m in embers.motes:
        assert 0.0 <= m.x < 1.0
        assert 0.0 <= m.y < 1.0


def test_ambient_embers_draw_respects_enabled_and_area_clip(screen):
    surf = pygame.Surface((240, 180))
    surf.fill((0, 0, 0))
    area = pygame.Rect(40, 30, 140, 100)
    embers = AmbientEmbers(count=24, seed=7)

    # Deshabilitado: no altera ningún píxel
    embers.draw(surf, area, enabled=False)
    assert surf.get_at((0, 0))[:3] == (0, 0, 0)
    assert all(
        surf.get_at((x, y))[:3] == (0, 0, 0)
        for x in range(0, 240, 10)
        for y in range(0, 180, 10)
    )

    # Habilitado: ilumina dentro de `area` sin desbordar afuera
    embers.update(0.25)
    embers.draw(surf, area, enabled=True)
    inside_lit = any(
        surf.get_at((x, y))[:3] != (0, 0, 0)
        for x in range(area.left, area.right, 2)
        for y in range(area.top, area.bottom, 2)
    )
    assert inside_lit
    # Franjas fuera del rect permanecen negras
    for x in range(0, area.left - 1, 4):
        for y in range(0, 180, 4):
            assert surf.get_at((x, y))[:3] == (0, 0, 0)
    for x in range(area.right + 1, 240, 4):
        for y in range(0, 180, 4):
            assert surf.get_at((x, y))[:3] == (0, 0, 0)


# --- glow_sprite / draw_additive_glow / mood_overlay ----------------------


def test_glow_sprite_caching_and_radial_falloff(screen):
    s1 = glow_sprite(24, (255, 160, 60), 0.451)
    s2 = glow_sprite(24, (255, 160, 60), 0.454)
    s3 = glow_sprite(24, (255, 160, 60), 0.70)
    s4 = glow_sprite(32, (255, 160, 60), 0.45)

    assert s1 is s2  # mismo key tras round(strength, 2)
    assert s1 is not s3
    assert s1 is not s4
    assert s1.get_size() == (48, 48)
    assert s1.get_at((0, 0))[:3] == (0, 0, 0)  # esquina negra para BLEND_RGB_ADD
    center_rgb = s1.get_at((24, 24))[:3]
    edge_rgb = s1.get_at((24, 4))[:3]
    assert sum(center_rgb) > sum(edge_rgb) > 0


def test_draw_additive_glow_noop_and_blend(screen):
    surf = pygame.Surface((80, 80))
    surf.fill((20, 20, 20))

    # No-op con radio < 4 o strength <= 0
    draw_additive_glow(surf, (40, 40), 3, (255, 200, 100), 0.5)
    draw_additive_glow(surf, (40, 40), 20, (255, 200, 100), 0.0)
    assert surf.get_at((40, 40))[:3] == (20, 20, 20)

    # Blit aditivo: aumenta luminancia sobre la base existente
    draw_additive_glow(surf, (40, 40), 20, (255, 180, 80), 0.5)
    lit = surf.get_at((40, 40))[:3]
    assert lit[0] > 20 and lit[1] > 20 and lit[2] > 20


def test_mood_overlay_caching_and_size(screen):
    m1 = mood_overlay((320, 200))
    m2 = mood_overlay((320, 200))
    m3 = mood_overlay((400, 200))
    assert m1 is m2
    assert m1 is not m3
    assert m1.get_size() == (320, 200)
    # Tinte sutil arriba y profundidad oscura abajo; centro prácticamente limpio
    assert m1.get_at((160, 0)).a > 0
    assert m1.get_at((160, 100)).a == 0
    assert m1.get_at((160, 199)).a > 0


# --- Settings persistence -------------------------------------------------


def test_settings_video_atmosphere_roundtrip_and_backward_compat(tmp_path):
    assert Settings().video_atmosphere is True

    path = tmp_path / "settings.json"
    save_settings(Settings(video_atmosphere=False), path)
    loaded = load_settings(path)
    assert loaded.video_atmosphere is False

    save_settings(Settings(video_atmosphere=True), path)
    assert load_settings(path).video_atmosphere is True

    # Archivo viejo sin la clave video_atmosphere → default seguro True
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps({"video_resolution": "1280x720"}), encoding="utf-8")
    assert load_settings(legacy).video_atmosphere is True


# --- MenuScreen Video toggle ----------------------------------------------


def _click_menu(menu: MenuScreen, bid: str) -> None:
    pt = menu._buttons[bid].center
    menu.handle_event(
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"pos": pt, "button": 1})
    )


def test_menu_video_atmosphere_toggle_persists_with_music(screen, tmp_path):
    settings_path = tmp_path / "settings.json"
    player = MusicPlayer(
        settings=Settings(music_enabled=False, music_folder=str(tmp_path)),
        settings_path=settings_path,
    )
    menu = MenuScreen(music=player)
    assert menu.settings.video_atmosphere is True

    menu.draw(screen)
    _click_menu(menu, "options")
    menu.draw(screen)
    _click_menu(menu, "video")
    assert menu.mode == "video"
    menu.draw(screen)
    assert "video_atmo" in menu._buttons

    _click_menu(menu, "video_atmo")
    assert player.settings.video_atmosphere is False
    assert load_settings(settings_path).video_atmosphere is False
    menu.draw(screen)  # dibuja en modo desactivado sin fallar

    _click_menu(menu, "video_atmo")
    assert player.settings.video_atmosphere is True
    assert load_settings(settings_path).video_atmosphere is True
    menu.draw(screen)


def test_menu_video_atmosphere_toggle_persists_with_settings_only(
    screen, tmp_path, monkeypatch
):
    settings_path = tmp_path / "settings.json"
    monkeypatch.setattr(settings_mod, "SETTINGS_PATH", settings_path)
    settings = Settings(video_atmosphere=True)
    menu = MenuScreen(settings=settings)

    menu.draw(screen)
    _click_menu(menu, "options")
    menu.draw(screen)
    _click_menu(menu, "video")
    menu.draw(screen)
    _click_menu(menu, "video_atmo")

    assert settings.video_atmosphere is False
    assert load_settings(settings_path).video_atmosphere is False


# --- GameScreen / MapRenderer / BattleScreen integration ------------------


def test_game_screen_and_battle_screen_atmosphere_toggle(screen):
    import random

    players = [Player(0, "Humano"), Player(1, "AI", is_ai=True)]
    game = Game.new(MapParams(seed=91), players, VictoryMode.TIME)
    settings = Settings(video_atmosphere=True)
    gs = GameScreen(game, human_id=0, ai_level="facil", settings=settings)

    # Render con atmósfera activa y desactivada + destello de choque
    gs.draw(screen)
    gs.renderer.draw_clash(screen, (5.0, 5.0), 0.8, atmosphere=True)
    settings.video_atmosphere = False
    gs.draw(screen)
    gs.renderer.draw_clash(screen, (5.0, 5.0), 0.8, atmosphere=False)

    # BattleScreen con carga, flanco y habilidad (atmósfera on y off)
    a = game.armies_of(0)[0]
    b = game.armies_of(1)[0]
    battle = build_tactical_battle(
        a, b, game.world, game.classes, game.config["batalla"], random.Random(12)
    )
    bs = BattleScreen(battle, human_owner=0, enemy_level="facil", atmosphere=True)
    atk_u = next(u for u in battle.units if u.owner == 0)
    def_u = next(u for u in battle.units if u.owner == 1)
    bs._process_hits([(atk_u.id, def_u.id, "charge"), (atk_u.id, def_u.id, "flank")])
    bs._process_ability_events([(0, "war_cry")])
    assert len(bs._glow_bursts) >= 3
    bs.draw(screen)
    bs._age_glow_bursts(1.0)
    assert bs._glow_bursts == []

    bs_off = BattleScreen(battle, human_owner=0, enemy_level="facil", atmosphere=False)
    bs_off._process_hits([(atk_u.id, def_u.id, "charge")])
    bs_off._process_ability_events([(0, "shield_wall")])
    assert bs_off._glow_bursts == []
    bs_off.draw(screen)
