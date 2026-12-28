"""Pantalla del combate táctico en tiempo real (el "zoom" de batalla).

La conduce `GameScreen` como un modal de pantalla completa: mientras hay una
batalla activa le delega `handle_event`/`update`/`draw`. Renderiza la
`TacticalBattle` (modelo puro de `wom/core/tactical.py`) en perspectiva 2.5D
Dark Fantasy: unidades asentadas sobre el terreno con sombra de contacto,
anillo de facción en perspectiva, obstáculos ordenados por profundidad
(arboledas, riscos y ciénagas), flechas parabólicas que se clavan en el suelo,
efectos de impacto (`VfxSystem`: chispas, polvo, humo de muerte, sacudón de
pantalla y textos flotantes), barras de moral por bando y habilidades de
comandante (Q/W/E).

Arranca en una **fase de preparación** (pausada): las fichas del humano
empiezan en "aguantar" (no atacan hasta que se les ordena) para que el general
decida la táctica. Durante la cuenta regresiva el jugador puede elegir una
**formación de despliegue** con 1/2/3/4 (línea/clásica/compacta/en V), que
reordena sus tropas; la IA del rival elige la suya según su composición. Con
Espacio (o el botón "Comenzar") arranca el combate.

Cuando la batalla termina (o el jugador toca "Auto-resolver") expone:
- `done`: la pantalla terminó y `GameScreen` debe cerrarla.
- `auto_resolve`: el jugador pidió que el motor resuelva (resultado determinista).
- `result`: el `BattleResult` del combate dirigido (si no fue auto-resuelto).

Es la única capa con pygame de todo el feature; el modelo y la IA son puros.
"""

from __future__ import annotations

import math
import random

import pygame

from wom.ai.tactical_ai import TacticalAI
from wom.core import formations
from wom.core.battle import BattleOutcome, BattleResult
from wom.core.tactical import (
    ABILITY_ORDER,
    ABILITY_SPECS,
    FieldFeature,
    TacticalBattle,
    Unit,
)
from wom.ui import chrome, fonts, scale, theme
from wom.ui.animation import (
    ATTACK_SECONDS,
    DEATH_SECONDS,
    loop_frame,
    oneshot_frame,
    pick_frame,
)
from wom.ui.assets import (
    has_unit_animation,
    load_image,
    load_scaled,
    unit_frame_count,
    unit_frames,
)
from wom.ui.atmosphere import AmbientEmbers, draw_additive_glow, mood_overlay
from wom.ui.vfx import VfxSystem

# Fondo del campo abierto (cielo+montañas arriba, pradera abajo) y del fuerte.
OPEN_FIELD_BG = "fondo-batalla-terreno"   # fondo de campo abierto (pradera)
FORT_BG = "fondo-batalla-fuerte"          # fondo del asalto a fuerte (muralla+puerta)
HORIZON_OPEN = 0.40   # campo abierto: el horizonte termina ~40% (pradera abajo)
HORIZON_FORT = 0.33   # fuerte: el terreno arranca ~1/3 (cielo arriba)
SHEAR_FORT = 0.32     # inclinación por perspectiva del patio del fuerte (0 = sin)
DEPTH_FAR = 0.8       # escala de las tropas más lejanas (arriba, cerca del horizonte)
DEPTH_NEAR = 1.0      # escala de las más cercanas al observador (abajo)
SPRITE_SCALE = 1.0    # tamaño del sprite respecto de la celda

FIELD_BG = {
    "plains": (64, 86, 52),
    "forest": (38, 64, 40),
    "forest-less": (48, 74, 46),
    "mountain": (72, 74, 82),
    "mountain-less": (82, 82, 86),
    "marshes": (42, 66, 58),
    "water": (52, 78, 112),
    "bridge_h": (106, 86, 58),
    "bridge_ne": (106, 86, 58),
    "bridge_nw": (106, 86, 58),
}
# Tinte atmosférico cacheado para el fondo de campo abierto según el terreno.
_TERRAIN_MOOD: dict[str, tuple[int, int, int, int]] = {
    "forest": (14, 48, 28, 60),
    "forest-less": (18, 52, 30, 40),
    "mountain": (32, 42, 64, 66),
    "mountain-less": (36, 46, 66, 44),
    "marshes": (24, 54, 46, 72),
    "plains": (22, 16, 12, 24),
}

WALL_COLOR = (110, 108, 100)
WALL_TOP = (140, 138, 128)
GATE_COLOR = (90, 70, 45)
HUD_H = 74
SELECT_COLOR = (250, 220, 60)
ATTACK_LINE = (242, 116, 82)
PREP_SECONDS = 10.0  # cuenta regresiva de preparación antes del combate
HIT_FLASH_SECONDS = 0.12
MAX_STUCK_ARROWS = 48
STUCK_ARROW_LIFE = 4.5
STUCK_ARROW_FADE = 1.5

# Teclas 1..4 (fila superior y teclado numérico) → formación de despliegue.
_FORMATION_KEYS = {
    pygame.K_1: formations.LINE, pygame.K_KP1: formations.LINE,
    pygame.K_2: formations.CLASSIC, pygame.K_KP2: formations.CLASSIC,
    pygame.K_3: formations.COMPACT, pygame.K_KP3: formations.COMPACT,
    pygame.K_4: formations.VEE, pygame.K_KP4: formations.VEE,
}

# Teclas Q/W/E → habilidades de comandante.
_ABILITY_KEYS = {
    pygame.K_q: "shield_wall",
    pygame.K_w: "arrow_volley",
    pygame.K_e: "war_cry",
}

# Texto flotante y color temático de cada habilidad de comandante.
_ABILITY_VISUALS: dict[str, tuple[str, tuple[int, int, int]]] = {
    "shield_wall": ("¡MURO DE ESCUDOS!", (105, 185, 245)),
    "arrow_volley": ("¡SALVA DE FLECHAS!", (120, 232, 130)),
    "war_cry": ("¡GRITO DE GUERRA!", (245, 165, 65)),
}

OUTCOME_TEXT = {
    BattleOutcome.ATTACKER_WINS: "Victoria del atacante",
    BattleOutcome.DEFENDER_WINS: "Victoria del defensor",
    BattleOutcome.ATTACKER_RETREATS: "El atacante se retira",
    BattleOutcome.DEFENDER_RETREATS: "El defensor se retira",
    BattleOutcome.DRAW: "Empate",
}


class BattleScreen:
    """Render + input del combate táctico. La conduce GameScreen."""

    def __init__(
        self, battle: TacticalBattle, human_owner: int, enemy_level: str | None = None,
        *, net=None, participant: bool = True, sound=None, atmosphere: bool = True,
    ):
        self.battle = battle
        self.human_owner = human_owner
        self.atmosphere = bool(atmosphere)
        self._embers = AmbientEmbers(count=24, seed=3031)
        self._glow_bursts: list[dict] = []
        # Efectos de sonido (opcional): fragor de batalla + golpes + muertes.
        self.sound = sound
        # Fichas activas el frame anterior (para detectar muertes puntuales) y
        # si ya hubo contacto (marcha → fragor de batalla).
        self._sfx_prev_active = {u.id for u in battle.units if u.active}
        self._sfx_contact = False
        # En red el modelo lo simula la autoridad (NetGame/MatchRunner): esta
        # pantalla solo renderiza y enruta el input. `participant` distingue al
        # jugador que da órdenes del espectador (mira, sin input).
        self.net = net
        self.participant = participant if net is not None else True
        self.enemy_owner = (
            battle.defender_owner
            if human_owner == battle.attacker_owner
            else battle.attacker_owner
        )
        # La IA del rival solo corre en single-player; en red la conduce la
        # autoridad junto con la simulación.
        if net is None:
            self.ai = TacticalAI.for_level(self.enemy_owner, enemy_level)
            self.ai.plan_formation(battle)
        else:
            self.ai = None
        # Formación activa del humano (arranca en línea); el jugador la cambia
        # con 1/2/3/4 durante la preparación.
        self.formation = battle.formation_of(human_owner)
        self.selected: set[int] = set()
        self._drag_start: tuple[int, int] | None = None
        self._drag_now: tuple[int, int] | None = None
        self.paused = False
        self.done = False
        self.auto_resolve = False
        self.result: BattleResult | None = None
        self._last_ticks: int | None = None
        self._sprite_cache: dict[tuple[str, int], pygame.Surface] = {}
        self._shadow_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._obstacle_cache: dict[tuple[int, int], tuple[pygame.Surface, tuple[int, int]]] = {}
        self._vfx_overlay_cache: dict[tuple[int, int], pygame.Surface] = {}
        # Estado de animación por ficha (marcha/ataque/muerte), polvo de carrera
        # y feedback de impacto (destello blanco + retroceso breve).
        self._unit_anim: dict[int, dict] = {}
        self._unit_hit: dict[int, dict] = {}
        self._dust_cd: dict[int, float] = {}
        self._prev_alive_units: dict[int, tuple[float, float]] = {
            u.id: (u.x, u.y) for u in battle.units if u.active
        }
        self._dying: list[dict] = []
        # Sistema de efectos visuales (partículas, textos flotantes, sacudón).
        self.vfx = VfxSystem()
        self._shake: tuple[int, int] = (0, 0)

        # Fondo según el escenario: pradera (campo abierto) o fuerte (con
        # muralla+puerta dibujadas). Se carga una vez y se escala al área en
        # _layout; con fondo, el campo se ubica en el terreno (debajo del
        # horizonte) y las tropas escalan por profundidad. Si falta el asset,
        # degrada al render por celdas.
        is_fort = bool(battle.walls)
        self._bg_src = load_image(FORT_BG if is_fort else OPEN_FIELD_BG)
        self.has_bg = self._bg_src is not None
        self._horizon = HORIZON_FORT if is_fort else HORIZON_OPEN
        # Shear de perspectiva: inclina la grilla del fuerte para alinear patio
        # y muralla con el dibujo (0 en campo abierto / sin fondo).
        self._shear = SHEAR_FORT if (is_fort and self.has_bg) else 0.0
        self._bg_scaled: pygame.Surface | None = None
        # Flechas en vuelo parabólico y flechas clavadas en el terreno.
        self._arrows: list[dict] = []
        self._stuck_arrows: list[dict] = []

        # Fase: "planning" da unos segundos (cuenta regresiva) para que el
        # general ordene a sus tropas; "fighting" corre la simulación.
        self.phase = "planning"
        self._countdown = PREP_SECONDS
        if net is None:
            # Las fichas del humano arrancan en "aguantar" (en red ya lo hizo la
            # autoridad sobre el modelo compartido).
            self.battle.command([u.id for u in self._my_units()], "hold")

        self.title_font = fonts.display(38, bold=True)
        self.heading_font = fonts.display(18, bold=True)
        self.font = fonts.ui(20, bold=True)
        self.small_font = fonts.ui(15, bold=False)
        self.micro_font = fonts.ui(13, bold=True)
        self.btn_font = fonts.display(16, bold=True)
        self.count_font = fonts.ui(14, bold=True)
        self._ability_dock = pygame.Rect(0, 0, 0, 0)
        self._ability_rects: dict[str, pygame.Rect] = {}
        self._layout(theme.WINDOW_SIZE)

    # --- layout / transformación de coordenadas --------------------------
    def _dominant_terrain(self) -> str:
        """Terreno principal del campo abierto para elegir la atmósfera visual."""
        for terr in (self.battle.defender_terrain, self.battle.attacker_terrain):
            if terr in ("forest", "forest-less", "mountain", "mountain-less", "marshes"):
                return terr
        return "plains"

    def _build_bg_surface(self, w: int, area_h: int) -> pygame.Surface:
        """Escala el fondo del campo y aplica el tinte atmosférico + viñeta."""
        try:
            scaled = pygame.transform.smoothscale(self._bg_src, (w, area_h)).convert_alpha()
        except (ValueError, pygame.error):
            scaled = pygame.transform.scale(self._bg_src, (w, area_h)).convert_alpha()
        if not self.battle.walls:
            terr = self._dominant_terrain()
            tint = _TERRAIN_MOOD.get(terr, _TERRAIN_MOOD["plains"])
            mood = pygame.Surface((w, area_h), pygame.SRCALPHA)
            mood.fill(tint)
            # Bruma atmosférica baja cerca del horizonte para montañas y ciénagas.
            if terr in ("marshes", "mountain", "mountain-less"):
                hz = int(area_h * self._horizon)
                haze_col = (52, 92, 82) if terr == "marshes" else (90, 108, 136)
                band_h = max(24, int(area_h * 0.14))
                for i in range(band_h):
                    frac = 1.0 - abs((i / band_h) * 2.0 - 1.0)
                    alpha = int(38 * frac * frac)
                    if alpha > 0:
                        pygame.draw.line(
                            mood, (*haze_col, alpha),
                            (0, max(0, hz - band_h // 2 + i)),
                            (w, max(0, hz - band_h // 2 + i)),
                        )
            scaled.blit(mood, (0, 0))
            # Viñeta sutil Dark Fantasy en los bordes del campo.
            scaled.blit(self._make_vignette(w, area_h), (0, 0))
        return scaled

    @staticmethod
    def _make_vignette(w: int, h: int) -> pygame.Surface:
        """Viñeta suave Dark Fantasy escalada desde una grilla compacta."""
        gw, gh = 64, 36
        small = pygame.Surface((gw, gh), pygame.SRCALPHA)
        cx, cy = (gw - 1) * 0.5, (gh - 1) * 0.5
        for y in range(gh):
            ny = (y - cy) / max(1.0, cy)
            for x in range(gw):
                nx = (x - cx) / max(1.0, cx)
                d = math.hypot(nx, ny * 0.92)
                edge = max(0.0, (d - 0.62) / 0.75)
                alpha = min(135, int(135 * edge * edge))
                if alpha > 0:
                    small.set_at((x, y), (8, 8, 12, alpha))
        try:
            return pygame.transform.smoothscale(small, (w, h))
        except (ValueError, pygame.error):
            return pygame.transform.scale(small, (w, h))

    def _layout(self, window: tuple[int, int]) -> None:
        w, h = window
        self.win_w, self.win_h = w, h
        area_h = h - HUD_H
        self._area_rect = pygame.Rect(0, HUD_H, w, area_h)
        if self.has_bg:
            # Campo en la pradera (debajo del horizonte): banda inferior.
            band_top = HUD_H + area_h * self._horizon
            band_h = area_h * (1.0 - self._horizon)
            self._bg_scaled = self._build_bg_surface(w, area_h)
        else:
            band_top = HUD_H
            band_h = area_h
        fh = self.battle.field_h
        # Inclinación por perspectiva (solo fuerte): la grilla se ensancha
        # `_shear * fh` celdas (arriba a la derecha), así que la celda y el
        # centrado horizontal la contemplan.
        eff_w = self.battle.field_w + self._shear * fh
        self.cell = min(w / eff_w, band_h / fh)
        self.ox = (w - self.cell * eff_w) / 2
        self.oy = band_top + (band_h - self.cell * fh) / 2
        self._auto_btn = pygame.Rect(w - 226, 13, 208, HUD_H - 26)
        # Botón "Comenzar" (solo en preparación), a la izquierda del de auto.
        self._start_btn = pygame.Rect(w - 460, 13, 220, HUD_H - 26)
        self._obstacle_cache.clear()
        self._layout_formation_chooser(w)
        self._layout_ability_bar(w, h)

    def _layout_formation_chooser(self, w: int) -> None:
        """Rects clickeables de cada opción de formación (panel de la cuenta).

        Se calculan acá (no en el dibujo) para que el clic use la misma
        geometría. El panel va centrado arriba; esta fila, cerca de su base."""
        cx = w // 2
        cy = HUD_H + 12 + 148 - 24  # base del panel de cuenta regresiva
        texts = [
            f"{i + 1} {formations.FORMATION_NAMES[key]}"
            for i, key in enumerate(formations.FORMATIONS)
        ]
        widths = [self.small_font.size(t)[0] for t in texts]
        gap = 24
        x = cx - (sum(widths) + gap * (len(texts) - 1)) // 2
        self._formation_rects: dict[str, tuple[pygame.Rect, str]] = {}
        for key, text, width in zip(formations.FORMATIONS, texts, widths):
            rect = pygame.Rect(0, 0, width, self.small_font.get_height())
            rect.midleft = (x, cy)
            self._formation_rects[key] = (rect, text)
            x += width + gap

    def _layout_ability_bar(self, w: int, h: int) -> None:
        """Dock inferior centrado con las 3 habilidades de comandante (Q/W/E)."""
        btn_w = min(216, max(168, (w - 96) // 3))
        btn_h = 54
        gap = 12
        pad_x = 14
        pad_y = 10
        n = len(ABILITY_ORDER)
        dock_w = n * btn_w + (n - 1) * gap + pad_x * 2
        dock_h = btn_h + pad_y * 2
        self._ability_dock = pygame.Rect(0, 0, dock_w, dock_h)
        self._ability_dock.midbottom = (w // 2, h - 12)
        self._ability_rects = {}
        x = self._ability_dock.x + pad_x
        y = self._ability_dock.y + pad_y
        for aid in ABILITY_ORDER:
            self._ability_rects[aid] = pygame.Rect(x, y, btn_w, btn_h)
            x += btn_w + gap

    def to_px(self, x: float, y: float) -> tuple[int, int]:
        # Shear por profundidad (fuerte): arriba/lejos corre a la derecha para
        # seguir la perspectiva del patio; 0 en campo abierto.
        sx = x + self._shear * (self.battle.field_h - y)
        return int(self.ox + sx * self.cell), int(self.oy + y * self.cell)

    def _to_screen(self, x: float, y: float) -> tuple[int, int]:
        """Coordenada en pantalla aplicando el sacudón activo del campo."""
        px, py = self.to_px(x, y)
        return px + self._shake[0], py + self._shake[1]

    def to_cell(self, px: float, py: float) -> tuple[float, float]:
        # Inversa de to_px: primero la fila (y), luego deshace el shear en x.
        cy = (py - self.oy) / self.cell
        cx = (px - self.ox) / self.cell - self._shear * (self.battle.field_h - cy)
        return cx, cy

    def _depth(self, cell_y: float) -> float:
        """Escala por profundidad: 0.8 arriba (lejos) → 1.0 abajo (cerca).

        Da un pseudo-3D barato sobre el fondo con horizonte. Sin fondo (campo
        por celdas / castillo) no se aplica."""
        if not self.has_bg:
            return 1.0
        frac = max(0.0, min(1.0, cell_y / max(1, self.battle.field_h)))
        return DEPTH_FAR + (DEPTH_NEAR - DEPTH_FAR) * frac

    def _sprite(self, class_id: str, depth: float = 1.0) -> pygame.Surface:
        size = max(10, int(self.cell * SPRITE_SCALE * depth))
        key = (class_id, size)
        if key not in self._sprite_cache:
            self._sprite_cache[key] = load_scaled(class_id, size)
        return self._sprite_cache[key]

    def _unit_sprite(self, u: Unit, depth: float) -> pygame.Surface:
        """Sprite de una ficha: frame de animación (pose/marcha/ataque) si su
        clase anima, o el sprite estático de siempre para el resto."""
        if not has_unit_animation(u.class_id):
            return self._sprite(u.class_id, depth)
        size = max(10, int(self.cell * SPRITE_SCALE * depth))
        st = self._unit_anim.get(u.id)
        facing = st.get("facing", 1) if st is not None else self._default_facing(u.owner)
        flip = facing < 0
        if st is not None:
            if st.get("attack_t") is not None:
                frames = unit_frames(u.class_id, "attack", size, flip=flip)
                if frames:
                    return frames[oneshot_frame(st["attack_t"], len(frames), ATTACK_SECONDS)]
            if st.get("moving"):
                frames = unit_frames(u.class_id, "walk", size, flip=flip)
                if frames:
                    return frames[loop_frame(
                        self.battle.elapsed, len(frames), phase=st.get("phase", 0.0)
                    )]
        frames = unit_frames(u.class_id, "idle", size, flip=flip)
        return frames[0] if frames else self._sprite(u.class_id, depth)

    def _ground_shadow(self, w: int, h: int) -> pygame.Surface:
        """Sombra de contacto ovalada en tierra, cacheada por tamaño."""
        w = max(8, w)
        h = max(4, h)
        key = (w, h)
        surf = self._shadow_cache.get(key)
        if surf is None:
            surf = pygame.Surface((w, h), pygame.SRCALPHA)
            pygame.draw.ellipse(surf, (0, 0, 0, 62), (0, 0, w, h))
            inner = pygame.Rect(w // 6, h // 6, max(4, w - w // 3), max(2, h - h // 3))
            pygame.draw.ellipse(surf, (0, 0, 0, 125), inner)
            self._shadow_cache[key] = surf
        return surf

    def _vfx_overlay(self, size: tuple[int, int]) -> pygame.Surface:
        surf = self._vfx_overlay_cache.get(size)
        if surf is None:
            surf = pygame.Surface(size, pygame.SRCALPHA)
            self._vfx_overlay_cache[size] = surf
        else:
            surf.fill((0, 0, 0, 0))
        return surf

    def _draw_dying(self, surface: pygame.Surface) -> None:
        """Fichas reproduciendo su pose de muerte (ya fuera del modelo), que se
        desvanecen en el último tramo."""
        for d in self._dying:
            depth = self._depth(d["y"])
            size = max(10, int(self.cell * SPRITE_SCALE * depth))
            frames = unit_frames(d["class_id"], "death", size, flip=d.get("flip", False))
            if not frames:
                continue
            sprite = frames[min(d["frame"], len(frames) - 1)]
            frac = max(0.0, 1.0 - d["t"] / DEATH_SECONDS)
            sprite = sprite.copy()
            sprite.set_alpha(int(255 * frac))
            px, py = self._to_screen(d["x"], d["y"])
            surface.blit(sprite, sprite.get_rect(center=(px, py)))

    # --- input -----------------------------------------------------------
    def handle_event(self, event: pygame.event.Event) -> None:
        if self.done:
            return
        if event.type == pygame.VIDEORESIZE:
            self._layout((event.w, event.h))
            return
        if self.result is not None:
            # Batalla terminada: cualquier clic/Enter cierra el resumen.
            if event.type == pygame.MOUSEBUTTONDOWN or (
                event.type == pygame.KEYDOWN
                and event.key in (pygame.K_RETURN, pygame.K_ESCAPE, pygame.K_SPACE)
            ):
                self.done = True
            return
        if event.type == pygame.KEYDOWN:
            self._on_key(event.key)
        elif event.type == pygame.MOUSEBUTTONDOWN:
            self._on_mouse_down(event)
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self._on_mouse_up(event)
        elif event.type == pygame.MOUSEMOTION and self._drag_start is not None:
            self._drag_now = event.pos

    def _on_key(self, key: int) -> None:
        if key in (pygame.K_SPACE, pygame.K_RETURN, pygame.K_KP_ENTER):
            if self.phase == "planning":
                self._begin_fight()  # arranca el combate / marca "listo"
            return
        if self.phase == "planning" and key in _FORMATION_KEYS:
            self._apply_formation(_FORMATION_KEYS[key])
            return
        if self.phase == "fighting" and key in _ABILITY_KEYS:
            self._use_ability(_ABILITY_KEYS[key])
            return
        if key == pygame.K_ESCAPE:
            if self.net is None:  # en red no se puede pausar la simulación remota
                self.paused = not self.paused
        elif key in (pygame.K_h,):
            self._cmd(self.selected, "hold")
        elif key in (pygame.K_a,):  # seleccionar todas mis fichas
            self.selected = {u.id for u in self._my_units()}

    def _on_mouse_down(self, event: pygame.event.Event) -> None:
        if event.button == 1:
            # El botón de auto-resolver solo existe en single-player (en red la
            # batalla la resuelve la autoridad por modo/voto/desconexión).
            if self.net is None and self._auto_btn.collidepoint(event.pos):
                self.auto_resolve = True
                self.done = True
                return
            if self.phase == "planning" and self._start_btn.collidepoint(event.pos):
                self._begin_fight()
                return
            if self.phase == "planning" and self._click_formation(event.pos):
                return
            if self._click_ability(event.pos):
                return
            self._drag_start = event.pos
            self._drag_now = event.pos
        elif event.button == 3 and self.selected:
            self._issue_order(event.pos)

    def _click_formation(self, pos: tuple[int, int]) -> bool:
        """Clic en una etiqueta de formación del panel: la aplica. Devuelve True
        si tomó el clic (para no iniciar una caja de selección)."""
        for key, (rect, _text) in self._formation_rects.items():
            if rect.inflate(10, 6).collidepoint(pos):
                self._apply_formation(key)
                return True
        return False

    def _click_ability(self, pos: tuple[int, int]) -> bool:
        """Clic sobre la barra de habilidades: dispara en combate y consume el clic."""
        spectator = self.net is not None and not self.participant
        if spectator or not self._ability_dock.collidepoint(pos):
            return False
        if self.phase == "fighting":
            for aid, rect in self._ability_rects.items():
                if rect.collidepoint(pos):
                    self._use_ability(aid)
                    return True
        return True

    # --- ruteo de input (single-player muta el modelo; red lo envía) ------
    def _cmd(self, unit_ids, kind: str, target=None) -> None:
        ids = list(unit_ids)
        if not ids:
            return
        if self.net is None:
            self.battle.command(ids, kind, target)
        elif self.participant:
            self.net.battle_command(ids, kind, target)

    def _apply_formation(self, formation: str) -> None:
        self.formation = formation
        if self.net is None:
            self.battle.set_formation(self.human_owner, formation)
        elif self.participant:
            self.net.battle_set_formation(formation)

    def _use_ability(self, ability_id: str) -> bool:
        if self.phase != "fighting" or self.paused:
            return False
        if self.net is None:
            return self.battle.use_ability(self.human_owner, ability_id)
        if self.participant:
            fn = getattr(self.net, "battle_use_ability", None)
            if fn is not None:
                fn(ability_id)
                return True
        return False

    def _begin_fight(self) -> None:
        if self.net is None:
            self.phase = "fighting"
        elif self.participant:
            self.net.battle_ready()

    def _on_mouse_up(self, event: pygame.event.Event) -> None:
        if self._drag_start is None:
            return
        x0, y0 = self._drag_start
        x1, y1 = event.pos
        box = pygame.Rect(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
        if box.width < 10 and box.height < 10:
            self._select_at(event.pos)  # clic: selecciona una sola unidad
        else:
            sel = {
                u.id for u in self._my_units() if box.collidepoint(self.to_px(u.x, u.y))
            }
            # Arrastre que no tomó a nadie: tratarlo como clic en el punto final.
            if sel:
                self.selected = sel
            else:
                self._select_at(event.pos)
        self._drag_start = self._drag_now = None

    def _select_at(self, pos: tuple[int, int]) -> None:
        unit = self._unit_at(pos, owner=self.human_owner)
        self.selected = {unit.id} if unit is not None else set()

    def _issue_order(self, pos: tuple[int, int]) -> None:
        enemy = self._unit_at(pos, owner=self.enemy_owner)
        if enemy is not None:
            self._cmd(self.selected, "attack", enemy.id)
        else:
            cx, cy = self.to_cell(*pos)
            self._cmd(self.selected, "move", (cx, cy))

    def _unit_at(self, pos: tuple[int, int], *, owner: int) -> Unit | None:
        best, best_d = None, (self.cell * 0.7) ** 2
        for u in self.battle.units:
            if u.owner != owner or not u.active:
                continue
            px, py = self.to_px(u.x, u.y)
            d = (px - pos[0]) ** 2 + (py - pos[1]) ** 2
            if d < best_d:
                best, best_d = u, d
        return best

    def _my_units(self) -> list[Unit]:
        return [u for u in self.battle.units if u.owner == self.human_owner and u.active]

    # --- simulación ------------------------------------------------------
    def update(self) -> None:
        ticks = pygame.time.get_ticks()
        if self._last_ticks is None:
            self._last_ticks = ticks
            return
        dt = (ticks - self._last_ticks) / 1000.0
        self._last_ticks = ticks
        if self.net is not None:
            self._update_net(dt)
            return
        if self.done or self.paused or self.result is not None:
            return
        if self.phase == "planning":
            # Cuenta regresiva en tiempo real; al llegar a 0 empieza el combate.
            self._countdown = max(0.0, self._countdown - min(dt, 0.2))
            step_dt = min(dt, 0.05)
            self.vfx.update(step_dt)
            if self.atmosphere:
                self._embers.update(step_dt)
            if self._countdown <= 0.0:
                self.phase = "fighting"
            return
        dt = min(dt, 0.05)  # acota saltos grandes (ventana arrastrada, lag)
        self.ai.update(self.battle, dt)
        self.battle.step(dt)
        hits = list(self.battle.hit_events)
        ability_evs = list(self.battle.ability_events)
        self._spawn_arrows()
        self._age_arrows(dt)
        self._process_hits(hits)
        self._process_ability_events(ability_evs)
        self._age_hits(dt)
        self._update_anim(dt, extra_attackers={a for a, _, _ in hits})
        self.vfx.update(dt)
        if self.atmosphere:
            self._embers.update(dt)
            self._age_glow_bursts(dt)
        self._update_sounds(hits=hits)
        self.selected = {uid for uid in self.selected if self._alive(uid)}
        if self.battle.finished and self.result is None:
            self.result = self.battle.to_battle_result()
            if self.sound is not None:
                self.sound.stop_loop()  # se acabó el combate: corta el fragor

    def _update_net(self, dt: float) -> None:
        """En red la autoridad simula: solo seguimos su fase/cuenta y animamos.

        El modelo (`self.battle`) lo actualiza `NetGame` (host: el sim vivo;
        cliente: el espejo de snapshots). Acá no se llama a `step`/`ai`."""
        step_dt = min(max(dt, 0.0), 0.05)
        phase = self.net.battle_phase()
        self.phase = "fighting" if phase == "fighting" else "planning"
        self._countdown = self.net.battle_countdown()
        # Interpola el espejo del cliente hacia la última posición autoritativa
        # (no-op en el host, que ya tiene el sim vivo a ritmo de frame).
        self.net.battle_interpolate(step_dt)
        if self.net.is_host:
            self._spawn_arrows()  # del sim vivo (attack_events del último step)
        else:
            for seg in self.net.battle_arrows():
                self._arrows.append(self._make_arrow(seg[0], seg[1], seg[2], seg[3]))
        hits = list(getattr(self.net, "battle_hits", lambda: [])())
        ability_evs = list(getattr(self.net, "battle_ability_events", lambda: [])())
        self._age_arrows(step_dt)
        self._process_hits(hits)
        self._process_ability_events(ability_evs)
        self._age_hits(step_dt)
        self._update_anim(step_dt, extra_attackers={a for a, _, _ in hits})
        self.vfx.update(step_dt)
        if self.atmosphere:
            self._embers.update(step_dt)
            self._age_glow_bursts(step_dt)
        self._update_sounds(hits=hits)
        self.selected = {uid for uid in self.selected if self._alive(uid)}

    def _update_sounds(self, *, hits: list[tuple[int, int, str]] | None = None) -> None:
        """Coordina los efectos con lo que pasa en la batalla (solo presentación).

        Marcha mientras las tropas se acercan; fragor de batalla desde el primer
        contacto; un golpe por clase que ataca (tanto en single-player como en
        clientes en red vía `hits`) y un quejido por cada ficha que cae."""
        if self.sound is None or self.phase != "fighting":
            return
        b = self.battle
        hit_list = hits or []
        if not self._sfx_contact and (b.attack_events or hit_list or b.elapsed > 2.0):
            self._sfx_contact = True
        self.sound.start_loop("battle" if self._sfx_contact else "march")
        # Golpes: recolecta atacantes de attack_events + hits (incluye red).
        attacker_ids = {a for a, _ in b.attack_events} | {a for a, _, _ in hit_list}
        for attacker_id in attacker_ids:
            atk = b.unit_by_id(attacker_id)
            if atk is not None:
                self.sound.play_attack(atk.class_id)
        # Muertes: fichas que estaban activas y ya no lo están.
        active = {u.id for u in b.units if u.active}
        if len(active) < len(self._sfx_prev_active):
            self.sound.play_throttled("death", 250)
        self._sfx_prev_active = active

    @staticmethod
    def _make_arrow(fx: float, fy: float, tx: float, ty: float) -> dict:
        """Crea el estado visual de una flecha en vuelo parabólico."""
        dist = math.hypot(tx - fx, ty - fy)
        arc = min(3.2, max(0.8, dist * 0.32))
        dur = max(0.24, min(0.45, dist * 0.055))
        return {"from": (fx, fy), "to": (tx, ty), "t": 0.0, "dur": dur, "arc": arc}

    def _spawn_arrows(self) -> None:
        """Crea una flecha parabólica por cada ataque de arquero de este step."""
        classes = self.battle.classes
        for attacker_id, target_id in self.battle.attack_events:
            atk = self.battle.unit_by_id(attacker_id)
            tgt = self.battle.unit_by_id(target_id)
            if atk is None or tgt is None:
                continue
            if not classes[atk.class_id].ignora_bonus_fort:
                continue  # solo los arqueros disparan flechas
            self._arrows.append(self._make_arrow(atk.x, atk.y, tgt.x, tgt.y))

    def _age_arrows(self, dt: float) -> None:
        """Avanza las flechas en vuelo y clava en el suelo las que aterrizan."""
        flying: list[dict] = []
        for arrow in self._arrows:
            arrow["t"] += dt
            if arrow["t"] >= arrow["dur"]:
                fx, fy = arrow["from"]
                tx, ty = arrow["to"]
                self._stuck_arrows.append({
                    "x": tx, "y": ty,
                    "dx": tx - fx, "dy": ty - fy,
                    "age": 0.0, "life": STUCK_ARROW_LIFE,
                })
            else:
                flying.append(arrow)
        self._arrows = flying
        if len(self._stuck_arrows) > MAX_STUCK_ARROWS:
            self._stuck_arrows = self._stuck_arrows[-MAX_STUCK_ARROWS:]
        for stuck in self._stuck_arrows:
            stuck["age"] += dt
        self._stuck_arrows = [s for s in self._stuck_arrows if s["age"] < s["life"]]

    def _process_hits(self, hits: list[tuple[int, int, str]]) -> None:
        """Aplica destello de golpe, retroceso breve, chispas y carteles tácticos."""
        for atk_id, tgt_id, tag in hits:
            tgt = self.battle.unit_by_id(tgt_id)
            if tgt is None:
                continue
            atk = self.battle.unit_by_id(atk_id)
            tx, ty = self.to_px(tgt.x, tgt.y)
            if atk is not None:
                dx = tgt.x - atk.x
                dy = tgt.y - atk.y
                dist = math.hypot(dx, dy) or 1.0
                mag = 8.5 if tag == "charge" else (6.5 if tag == "flank" else 4.2)
                kx, ky = (dx / dist) * mag, (dy / dist) * mag
            else:
                kx, ky = 0.0, -3.5
            self._unit_hit[tgt_id] = {"timer": HIT_FLASH_SECONDS, "kx": kx, "ky": ky}

            # Chispas de acero + sacudón escalonado según el tipo de impacto.
            prev_amp = self.vfx.shake.amplitude
            prev_dur = self.vfx.shake.duration
            prev_el = self.vfx.shake.elapsed
            if tag == "charge":
                self.vfx.emit_clash_sparks(tx, ty, count=16)
                self.vfx.shake.trigger(6.5, 0.24)
                self.vfx.add_text(
                    tx, ty - 26, "¡CARGA!", theme.GOLD_BRIGHT,
                    life=1.25, rise_speed=36.0, bold=True,
                )
                if self.atmosphere:
                    self._add_glow_burst(
                        tx, ty, max(34, int(self.cell * 1.45)),
                        (255, 204, 92), strength=0.62, life=0.45,
                    )
            elif tag == "flank":
                self.vfx.emit_clash_sparks(tx, ty, count=11)
                self.vfx.shake.amplitude = prev_amp
                self.vfx.shake.duration = prev_dur
                self.vfx.shake.elapsed = prev_el
                self.vfx.shake.trigger(4.0, 0.18)
                self.vfx.add_text(
                    tx, ty - 24, "¡FLANCO!", (248, 148, 62),
                    life=1.15, rise_speed=32.0, bold=True,
                )
                if self.atmosphere:
                    self._add_glow_burst(
                        tx, ty, max(28, int(self.cell * 1.25)),
                        (255, 146, 60), strength=0.54, life=0.40,
                    )
            else:
                self.vfx.emit_clash_sparks(tx, ty, count=5)
                # Los golpes comunes no deben sacudir toda la cámara en cada swing.
                self.vfx.shake.amplitude = prev_amp
                self.vfx.shake.duration = prev_dur
                self.vfx.shake.elapsed = prev_el

    def _age_hits(self, dt: float) -> None:
        if dt <= 0.0 or not self._unit_hit:
            return
        expired = []
        for uid, info in self._unit_hit.items():
            info["timer"] -= dt
            if info["timer"] <= 0.0:
                expired.append(uid)
        for uid in expired:
            del self._unit_hit[uid]

    def _add_glow_burst(
        self,
        x: float,
        y: float,
        radius: int,
        color: tuple[int, int, int],
        *,
        strength: float = 0.55,
        life: float = 0.45,
    ) -> None:
        """Agrega un destello aditivo breve en el campo táctico."""
        self._glow_bursts.append({
            "x": float(x),
            "y": float(y),
            "radius": max(8, int(radius)),
            "color": color,
            "strength": float(strength),
            "t": 0.0,
            "life": max(0.05, float(life)),
        })
        if len(self._glow_bursts) > 24:
            del self._glow_bursts[:-24]

    def _age_glow_bursts(self, dt: float) -> None:
        if dt <= 0.0 or not self._glow_bursts:
            return
        alive: list[dict] = []
        for burst in self._glow_bursts:
            burst["t"] += dt
            if burst["t"] < burst["life"]:
                alive.append(burst)
        self._glow_bursts = alive

    def _draw_atmosphere(self, surface: pygame.Surface) -> None:
        """Destellos aditivos de cargas/flancos/habilidades y brasas flotantes."""
        if not self.atmosphere:
            return
        sx, sy = self._shake
        for burst in self._glow_bursts:
            frac = max(0.0, 1.0 - burst["t"] / burst["life"])
            strength = burst["strength"] * frac * frac
            if strength <= 0.01:
                continue
            rad = max(6, int(burst["radius"] * (0.75 + 0.45 * (1.0 - frac))))
            draw_additive_glow(
                surface,
                (round(burst["x"]) + sx, round(burst["y"]) + sy),
                rad,
                burst["color"],
                strength,
            )
        self._embers.draw(surface, self._area_rect, enabled=True)

    def _process_ability_events(self, events: list[tuple[int, str]]) -> None:
        """Dispara estallido visual, texto flotante y cuerno al activar una habilidad."""
        for owner, aid in events:
            label, color = _ABILITY_VISUALS.get(aid, ("¡HABILIDAD!", theme.GOLD_BRIGHT))
            units = [u for u in self.battle.units if u.owner == owner and u.active]
            if aid == "shield_wall":
                focused = [u for u in units if u.class_id in ("soldado", "partisano")]
            elif aid == "arrow_volley":
                focused = [u for u in units if u.class_id == "arquero"]
            else:
                focused = units
            anchor_units = focused or units
            if anchor_units:
                ax = sum(u.x for u in anchor_units) / len(anchor_units)
                ay = sum(u.y for u in anchor_units) / len(anchor_units)
                cx, cy = self.to_px(ax, ay)
                for sample in anchor_units[:3]:
                    sx, sy = self.to_px(sample.x, sample.y)
                    self.vfx.emit_capture_burst(sx, sy, color, count=8)
                    if self.atmosphere:
                        self._add_glow_burst(
                            sx, sy, max(26, int(self.cell * 1.15)),
                            color, strength=0.45, life=0.55,
                        )
            else:
                cx, cy = self._area_rect.centerx, self._area_rect.centery
            self.vfx.emit_capture_burst(cx, cy, color, count=18)
            if self.atmosphere:
                self._add_glow_burst(
                    cx, cy - 12, max(48, int(self.cell * 1.95)),
                    color, strength=0.60, life=0.75,
                )
            self.vfx.add_text(
                cx, cy - 34, label, color, life=1.6, rise_speed=26.0, bold=True
            )
            if aid == "war_cry":
                self.vfx.shake.trigger(3.5, 0.22)
            if self.sound is not None:
                self.sound.play_throttled("turn_horn", 250)

    def _default_facing(self, owner: int) -> int:
        """Orientación inicial de un bando: el atacante (desplegado a la
        izquierda) mira a la derecha (+1, sin espejar); el defensor (derecha)
        mira a la izquierda (-1, espejado)."""
        return 1 if owner == self.battle.attacker_owner else -1

    def _update_anim(
        self, dt: float, *, extra_attackers: set[int] | None = None
    ) -> None:
        """Deriva el estado de animación de cada ficha (marcha/ataque/muerte)
        y emite polvo al correr y humo de muerte al caer."""
        dt = max(dt, 1e-3)
        attackers = {a for a, _ in self.battle.attack_events}
        if extra_attackers:
            attackers |= extra_attackers
        live_ids: set[int] = set()
        for u in self.battle.units:
            if not u.active:
                continue
            live_ids.add(u.id)
            prev_pos = self._prev_alive_units.get(u.id, (u.x, u.y))
            moved = math.hypot(u.x - prev_pos[0], u.y - prev_pos[1])
            speed = moved / dt
            self._prev_alive_units[u.id] = (u.x, u.y)

            # Polvo sutil bajo unidades en carrera (más frecuente en caballería).
            cd = max(0.0, self._dust_cd.get(u.id, 0.0) - dt)
            if speed > 0.65 and cd <= 0.0:
                px, py = self.to_px(u.x, u.y)
                depth = self._depth(u.y)
                foot_y = py + int(self.cell * SPRITE_SCALE * depth * 0.36)
                if u.class_id == "caballero":
                    self.vfx.emit_dust(px, foot_y, count=2, spread=12.0)
                    cd = 0.16
                else:
                    self.vfx.emit_dust(px, foot_y, count=1, spread=8.0)
                    cd = 0.38
            self._dust_cd[u.id] = cd

            if not has_unit_animation(u.class_id):
                continue
            st = self._unit_anim.get(u.id)
            if st is None:
                st = self._unit_anim[u.id] = {
                    "attack_t": None, "prev": (u.x, u.y),
                    "phase": (u.id % 11) * 0.11, "moving": False,
                    "facing": self._default_facing(u.owner),
                }
            if u.id in attackers:
                st["attack_t"] = 0.0  # (re)arranca la secuencia de ataque
            elif st["attack_t"] is not None:
                st["attack_t"] += dt
                if st["attack_t"] >= ATTACK_SECONDS:
                    st["attack_t"] = None
            px, py = st["prev"]
            dx = u.x - px
            st["moving"] = math.hypot(dx, u.y - py) / dt > 0.4
            if dx > 0.02:
                st["facing"] = 1
            elif dx < -0.02:
                st["facing"] = -1
            st["prev"] = (u.x, u.y)

        # Humo de muerte para cualquier unidad que haya muerto este frame.
        for uid in list(self._prev_alive_units):
            if uid in live_ids:
                continue
            last_x, last_y = self._prev_alive_units.pop(uid)
            self._dust_cd.pop(uid, None)
            u = self.battle.unit_by_id(uid)
            if u is not None and u.hp <= 0:
                px, py = self.to_px(u.x, u.y)
                self.vfx.emit_death_smoke(px, py, count=12)

        # Poses de muerte de clases animadas.
        for uid in list(self._unit_anim):
            if uid in live_ids:
                continue
            st = self._unit_anim.pop(uid)
            if st.get("dead_spawned"):
                continue
            u = self.battle.unit_by_id(uid)
            if u is not None and u.hp <= 0:
                n = unit_frame_count(u.class_id, "death")
                if n > 0:
                    self._dying.append({
                        "class_id": u.class_id, "x": u.x, "y": u.y,
                        "t": 0.0, "frame": pick_frame(uid, n),
                        "flip": st.get("facing", 1) < 0,
                    })
        for d in self._dying:
            d["t"] += dt
        self._dying = [d for d in self._dying if d["t"] < DEATH_SECONDS]

    def _alive(self, uid: int) -> bool:
        u = self.battle.unit_by_id(uid)
        return u is not None and u.active

    # --- render ----------------------------------------------------------
    def draw(self, surface: pygame.Surface) -> None:
        if (surface.get_width(), surface.get_height()) != (self.win_w, self.win_h):
            self._layout(surface.get_size())

        self._shake = self.vfx.shake.offset()
        prev_clip = surface.get_clip()
        surface.set_clip(self._area_rect)
        try:
            self._draw_field(surface)
            if self.atmosphere:
                surface.blit(mood_overlay(self._area_rect.size), self._area_rect.topleft)
            self._draw_walls(surface)
            self._draw_bog_pools(surface)
            self._draw_dying(surface)        # cadáveres debajo de las fichas vivas
            self._draw_stuck_arrows(surface)  # flechas clavadas en tierra
            self._draw_order_lines(surface)
            self._draw_depth_sorted(surface)  # unidades + árboles/riscos por Y
            self._draw_arrows(surface)        # flechas parabólicas en vuelo
            self._draw_vfx(surface)           # chispas, humo, polvo y carteles
            self._draw_atmosphere(surface)    # brillos aditivos y brasas flotantes
        finally:
            surface.set_clip(prev_clip)
            self._shake = (0, 0)

        self._draw_drag_box(surface)
        self._draw_hud(surface)
        self._draw_ability_bar(surface)
        if self.result is not None:
            self._draw_result(surface)
        elif self.phase == "planning":
            self._draw_countdown(surface)  # contador, sin tapar el campo
        elif self.paused:
            self._draw_center_banner(surface, "Pausa (ESC para seguir)")

    def _draw_field(self, surface: pygame.Surface) -> None:
        surface.fill((14, 15, 18))
        sx, sy = self._shake
        if self.has_bg and self._bg_scaled is not None:
            surface.blit(
                self._bg_scaled,
                (self._area_rect.x + sx, self._area_rect.y + sy),
            )
            return
        b = self.battle
        mid = self.ox + self.cell * b.field_w / 2
        atk_col = FIELD_BG.get(b.attacker_terrain, FIELD_BG["plains"])
        def_col = FIELD_BG.get(b.defender_terrain, FIELD_BG["plains"])
        pygame.draw.rect(
            surface, atk_col,
            (self.ox + sx, self.oy + sy, mid - self.ox, self.cell * b.field_h),
        )
        pygame.draw.rect(
            surface, def_col,
            (mid + sx, self.oy + sy, self.ox + self.cell * b.field_w - mid, self.cell * b.field_h),
        )

    def _draw_walls(self, surface: pygame.Surface) -> None:
        if self.has_bg:
            return  # la muralla y la puerta ya están en el dibujo de fondo
        for (cx, cy) in self.battle.walls:
            px, py = self._to_screen(cx, cy)
            rect = pygame.Rect(px, py, int(self.cell) + 1, int(self.cell) + 1)
            pygame.draw.rect(surface, WALL_COLOR, rect)
            pygame.draw.rect(surface, WALL_TOP, rect, 2)
        for (cx, cy) in self.battle.gate_cells:
            px, py = self._to_screen(cx, cy)
            pygame.draw.rect(
                surface, GATE_COLOR, (px, py, int(self.cell) + 1, int(self.cell) + 1)
            )

    # --- obstáculos del terreno (`battle.obstacles`) ---------------------
    def _obstacle_sprite(
        self, idx: int, obs: FieldFeature
    ) -> tuple[pygame.Surface, tuple[int, int]]:
        """Construye y cachea el sprite procedural de un rasgo del terreno."""
        key = (idx, int(round(self.cell * 10)))
        cached = self._obstacle_cache.get(key)
        if cached is not None:
            return cached
        depth = self._depth(obs.y)
        seed = (int(obs.x * 1000) * 73856093) ^ (int(obs.y * 1000) * 19349663) ^ (idx * 83492791)
        rng = random.Random(seed)
        if obs.kind == "bog_pool":
            built = self._render_bog_pool(obs, depth, rng)
        elif obs.kind == "tree_grove":
            built = self._render_tree_grove(obs, depth, rng)
        else:
            built = self._render_rock_ridge(obs, depth, rng)
        self._obstacle_cache[key] = built
        return built

    def _render_bog_pool(
        self, obs: FieldFeature, depth: float, rng: random.Random
    ) -> tuple[pygame.Surface, tuple[int, int]]:
        rx = max(22, int(obs.radius * self.cell * depth * 1.05))
        ry = max(11, int(rx * 0.46))
        w, h = rx * 2 + 16, ry * 2 + 16
        cx, cy = w // 2, h // 2
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        # Orilla fangosa exterior.
        pygame.draw.ellipse(surf, (56, 46, 32, 165), (cx - rx, cy - ry, rx * 2, ry * 2))
        # Agua turbia verde-oliva oscura.
        irx, iry = max(10, int(rx * 0.88)), max(6, int(ry * 0.84))
        pygame.draw.ellipse(surf, (24, 52, 46, 205), (cx - irx, cy - iry, irx * 2, iry * 2))
        # Núcleo profundo descentrado.
        crx, cry = max(6, int(rx * 0.56)), max(4, int(ry * 0.52))
        pygame.draw.ellipse(
            surf, (14, 32, 30, 215),
            (cx - crx + 3, cy - cry + 1, crx * 2, cry * 2),
        )
        # Reflejos sutiles en la superficie.
        for _ in range(3):
            sx = cx + rng.randint(-irx // 2, irx // 2)
            sy = cy + rng.randint(-iry // 2, iry // 2)
            sw = max(8, rng.randint(rx // 4, rx // 2))
            sh = max(3, sw // 4)
            pygame.draw.ellipse(surf, (96, 146, 130, 58), (sx - sw // 2, sy - sh // 2, sw, sh))
        # Matas de juncos / musgo en el borde.
        for _ in range(7):
            ang = rng.uniform(0.0, math.tau)
            tx = int(cx + math.cos(ang) * rx * rng.uniform(0.80, 0.96))
            ty = int(cy + math.sin(ang) * ry * rng.uniform(0.80, 0.96))
            pygame.draw.circle(surf, (52, 78, 46, 185), (tx, ty), max(2, int(3 * depth)))
        return surf, (cx, cy)

    def _render_tree_grove(
        self, obs: FieldFeature, depth: float, rng: random.Random
    ) -> tuple[pygame.Surface, tuple[int, int]]:
        rad_px = max(24, int(obs.radius * self.cell * depth))
        tree_h = max(38, int(self.cell * 1.45 * depth))
        w = rad_px * 2 + int(tree_h * 0.9)
        h = int(rad_px * 1.2) + tree_h + 24
        ax, ay = w // 2, h - int(rad_px * 0.55) - 8
        surf = pygame.Surface((w, h), pygame.SRCALPHA)

        # Sombra de contacto en el suelo bajo la arboleda.
        sh_w, sh_h = int(rad_px * 1.85), max(12, int(rad_px * 0.72))
        pygame.draw.ellipse(
            surf, (6, 10, 8, 128), (ax - sh_w // 2, ay - sh_h // 2 + 4, sh_w, sh_h)
        )

        # 4 a 5 pinos oscuros ordenados de atrás hacia adelante dentro del claro.
        count = 4 if obs.radius < 1.32 else 5
        trees: list[tuple[float, float, float]] = []
        for i in range(count):
            ang = (i / count) * math.tau + rng.uniform(-0.35, 0.35)
            dist = rad_px * (0.18 if i == 0 else rng.uniform(0.35, 0.72))
            tx = ax + math.cos(ang) * dist
            ty = ay + math.sin(ang) * dist * 0.42
            scale_t = rng.uniform(0.82, 1.12) * (1.06 if i == 0 else 1.0)
            trees.append((ty, tx, scale_t))
        trees.sort(key=lambda t: t[0])

        for ty, tx, st in trees:
            itx, ity = int(tx), int(ty)
            th = max(26, int(tree_h * st))
            tw = max(16, int(th * 0.56))
            # Tronco nudoso oscuro.
            trunk_w = max(3, int(tw * 0.20))
            trunk_h = max(7, int(th * 0.24))
            trunk = pygame.Rect(itx - trunk_w // 2, ity - trunk_h, trunk_w, trunk_h + 2)
            pygame.draw.rect(surf, (44, 30, 22), trunk)
            pygame.draw.rect(
                surf, (24, 16, 12),
                pygame.Rect(itx, ity - trunk_h, max(1, trunk_w // 2), trunk_h + 2),
            )
            # 3 copas triangulares irregulares superpuestas de pino oscuro.
            tiers = (
                (0.20, 0.62, 1.00, (16, 36, 24), (24, 52, 34)),
                (0.44, 0.82, 0.80, (22, 48, 32), (32, 64, 42)),
                (0.66, 1.02, 0.56, (28, 60, 40), (42, 78, 54)),
            )
            for b_frac, t_frac, w_frac, dark_c, lit_c in tiers:
                base_y = ity - int(th * b_frac)
                top_y = ity - int(th * t_frac)
                hw = max(5, int((tw * 0.5) * w_frac))
                poly = [
                    (itx, top_y),
                    (itx - hw, base_y),
                    (itx - hw // 3, base_y - 3),
                    (itx, base_y + 2),
                    (itx + hw // 3, base_y - 3),
                    (itx + hw, base_y),
                ]
                pygame.draw.polygon(surf, dark_c, poly)
                left_lit = [(itx, top_y), (itx - hw, base_y), (itx - 1, base_y - 2)]
                pygame.draw.polygon(surf, lit_c, left_lit)
                # Brillo lunar frío en la arista izquierda.
                pygame.draw.line(
                    surf, (96, 144, 114, 175), (itx, top_y), (itx - hw + 1, base_y - 1), 1
                )
        return surf, (ax, ay)

    def _render_rock_ridge(
        self, obs: FieldFeature, depth: float, rng: random.Random
    ) -> tuple[pygame.Surface, tuple[int, int]]:
        rad_px = max(22, int(obs.radius * self.cell * depth))
        peak_h = max(32, int(self.cell * 1.25 * depth))
        w = rad_px * 2 + 24
        h = peak_h + int(rad_px * 0.9) + 18
        ax, ay = w // 2, h - int(rad_px * 0.45) - 6
        surf = pygame.Surface((w, h), pygame.SRCALPHA)

        # Sombra proyectada oscura bajo el risco.
        sh_w, sh_h = int(rad_px * 1.95), max(12, int(rad_px * 0.72))
        pygame.draw.ellipse(
            surf, (6, 8, 12, 145), (ax - sh_w // 2, ay - sh_h // 2 + 4, sh_w, sh_h)
        )

        # Perfil dentado principal + crestas laterales de obsidiana/pizarra.
        jitter_l = rng.randint(-4, 4)
        jitter_r = rng.randint(-4, 4)
        p_main = (ax + rng.randint(-5, 5), ay - peak_h)
        p_left = (ax - int(rad_px * 0.56) + jitter_l, ay - int(peak_h * 0.62))
        p_right = (ax + int(rad_px * 0.52) + jitter_r, ay - int(peak_h * 0.54))
        b_left = (ax - rad_px, ay + int(rad_px * 0.14))
        b_right = (ax + rad_px, ay + int(rad_px * 0.12))
        b_mid = (ax + rng.randint(-6, 6), ay + int(rad_px * 0.24))

        crag = [
            b_left,
            p_left,
            (ax - int(rad_px * 0.22), ay - int(peak_h * 0.46)),
            p_main,
            (ax + int(rad_px * 0.22), ay - int(peak_h * 0.42)),
            p_right,
            b_right,
            b_mid,
        ]
        pygame.draw.polygon(surf, (34, 38, 48), crag)

        # Caras facetadas: izquierda iluminada, derecha en sombra profunda.
        left_face = [b_left, p_left, p_main, b_mid]
        pygame.draw.polygon(surf, (62, 70, 86), left_face)
        mid_facet = [p_left, (ax - int(rad_px * 0.14), ay - int(peak_h * 0.30)), b_mid, b_left]
        pygame.draw.polygon(surf, (48, 55, 68), mid_facet)
        right_face = [p_main, p_right, b_right, b_mid]
        pygame.draw.polygon(surf, (22, 25, 34), right_face)

        # Arista de escarcha / luz lunar fría sobre los filos superiores.
        pygame.draw.line(surf, (172, 194, 218), p_left, p_main, 2)
        pygame.draw.line(surf, (132, 152, 178), b_left, p_left, 1)
        pygame.draw.line(surf, (124, 140, 166), p_main, b_mid, 1)
        pygame.draw.polygon(surf, (14, 16, 22), crag, 2)
        return surf, (ax, ay)

    def _draw_bog_pools(self, surface: pygame.Surface) -> None:
        """Ciénagas dibujadas sobre el terreno antes de las unidades, con bruma."""
        t = self.vfx.time
        for idx, obs in enumerate(self.battle.obstacles):
            if obs.kind != "bog_pool":
                continue
            px, py = self._to_screen(obs.x, obs.y)
            surf, (ax, ay) = self._obstacle_sprite(idx, obs)
            surface.blit(surf, (px - ax, py - ay))
            # Volutas sutiles de bruma flotando sobre la ciénaga.
            depth = self._depth(obs.y)
            rx = max(18, int(obs.radius * self.cell * depth * 0.72))
            mw, mh = max(14, int(rx * 0.65)), max(6, int(rx * 0.20))
            mist = pygame.Surface((mw, mh), pygame.SRCALPHA)
            pygame.draw.ellipse(mist, (168, 202, 188, 34), (0, 0, mw, mh))
            drift = int(math.sin(t * 1.1 + idx * 2.1) * rx * 0.28)
            bob = int(math.cos(t * 0.8 + idx * 1.3) * 3)
            surface.blit(mist, (px - mw // 2 + drift, py - mh // 2 - 4 + bob))

    def _draw_order_lines(self, surface: pygame.Surface) -> None:
        """Líneas de orden de ataque para las fichas seleccionadas."""
        for uid in self.selected:
            u = self.battle.unit_by_id(uid)
            if u is None or not u.active or u.order is None:
                continue
            if u.order[0] == "attack":
                t = self.battle.unit_by_id(u.order[1])
                if t is not None and t.active:
                    p0 = self._to_screen(u.x, u.y)
                    p1 = self._to_screen(t.x, t.y)
                    pygame.draw.line(surface, ATTACK_LINE, p0, p1, 1)
                    pygame.draw.circle(surface, ATTACK_LINE, p1, 4, 1)

    def _draw_depth_sorted(self, surface: pygame.Surface) -> None:
        """Ordena por profundidad (eje Y) unidades vivas, arboledas y riscos."""
        items: list[tuple[float, int, str, object]] = []
        for idx, obs in enumerate(self.battle.obstacles):
            if obs.kind in ("tree_grove", "rock_ridge"):
                items.append((obs.y, 0, "obs", (idx, obs)))
        for u in self.battle.units:
            if u.active:
                items.append((u.y, 1, "unit", u))
        items.sort(key=lambda item: (item[0], item[1]))
        for _y, _prio, kind, payload in items:
            if kind == "obs":
                idx, obs = payload
                px, py = self._to_screen(obs.x, obs.y)
                surf, (ax, ay) = self._obstacle_sprite(idx, obs)
                surface.blit(surf, (px - ax, py - ay))
            else:
                self._draw_unit(surface, payload)

    def _draw_unit(self, surface: pygame.Surface, u: Unit) -> None:
        """Unidad 2.5D asentada en tierra: sombra, anillo, auras, sprite y HUD compacto."""
        depth = self._depth(u.y)
        px, py = self._to_screen(u.x, u.y)
        sprite = self._unit_sprite(u, depth)
        _sw, sh = sprite.get_size()
        foot_y = py + int(sh * 0.36)
        color = theme.player_color(u.owner)

        # 1. Sombra de contacto en el suelo.
        sh_w = max(14, int(self.cell * 0.78 * depth))
        sh_h = max(6, int(sh_w * 0.38))
        shadow = self._ground_shadow(sh_w, sh_h)
        surface.blit(shadow, shadow.get_rect(center=(px, foot_y)))

        # 2. Auras de habilidades activas bajo los pies.
        ring_w = max(14, int(self.cell * 0.85 * depth))
        ring_h = max(6, int(ring_w * 0.40))
        ring_rect = pygame.Rect(0, 0, ring_w, ring_h)
        ring_rect.center = (px, foot_y)
        self._draw_unit_auras(surface, u, ring_rect)

        # 3. Selección: brillo dorado interior + doble elipse dorada en perspectiva.
        if u.id in self.selected:
            glow_r = ring_rect.inflate(10, 6)
            glow = pygame.Surface(glow_r.size, pygame.SRCALPHA)
            pygame.draw.ellipse(glow, (*theme.GOLD_BRIGHT, 56), glow.get_rect())
            surface.blit(glow, glow_r.topleft)
            pygame.draw.ellipse(surface, theme.GOLD_BRIGHT, ring_rect.inflate(8, 4), 2)
            pygame.draw.ellipse(surface, (255, 244, 185), ring_rect.inflate(3, 2), 1)

        # 4. Anillo de facción en perspectiva a la altura de los pies.
        pygame.draw.ellipse(surface, color, ring_rect, 2)

        # 5. Sprite limpio (con destello blanco + micro retroceso si recibió golpe).
        kx = ky = 0
        draw_sprite = sprite
        hit = self._unit_hit.get(u.id)
        if hit is not None and hit["timer"] > 0.0:
            frac = max(0.0, min(1.0, hit["timer"] / HIT_FLASH_SECONDS))
            kx = int(round(hit["kx"] * frac))
            ky = int(round(hit["ky"] * frac))
            draw_sprite = sprite.copy()
            draw_sprite.fill((110, 95, 80, 0), special_flags=pygame.BLEND_RGB_ADD)
        surface.blit(draw_sprite, draw_sprite.get_rect(center=(px + kx, py + ky)))

        # 6. Barra de vida compacta sobre la cabeza + píldora de tropas en el pie.
        self._draw_health(surface, u, px, py - int(sh * 0.50) - 6, depth)
        self._draw_count(surface, u, px + ring_w // 2, foot_y + 1)

    def _draw_unit_auras(
        self, surface: pygame.Surface, u: Unit, ring_rect: pygame.Rect
    ) -> None:
        """Dibuja anillos/arcos luminosos de habilidades activas bajo la ficha."""
        ab = self.battle.ability_active.get(u.owner, {})
        if not ab:
            return
        pulse = 0.5 + 0.5 * math.sin(self.vfx.time * 7.5 + u.id * 0.4)
        # Muro de Escudos (soldado / partisano): arco/elipse azul acero.
        if ab.get("shield_wall", 0.0) > 0.0 and u.class_id in ("soldado", "partisano"):
            aura_r = ring_rect.inflate(12, 6)
            aura = pygame.Surface(aura_r.size, pygame.SRCALPHA)
            pygame.draw.ellipse(
                aura, (105, 185, 245, int(48 + 26 * pulse)), aura.get_rect()
            )
            pygame.draw.ellipse(aura, (105, 185, 245, 225), aura.get_rect(), 2)
            surface.blit(aura, aura_r.topleft)
        # Salva de Flechas (arquero): anillo verde esmeralda-oro.
        if ab.get("arrow_volley", 0.0) > 0.0 and u.class_id == "arquero":
            aura_r = ring_rect.inflate(10, 5)
            aura = pygame.Surface(aura_r.size, pygame.SRCALPHA)
            pygame.draw.ellipse(
                aura, (120, 232, 130, int(44 + 28 * pulse)), aura.get_rect()
            )
            pygame.draw.ellipse(aura, (120, 232, 130, 230), aura.get_rect(), 2)
            surface.blit(aura, aura_r.topleft)
        # Grito de Guerra (todas las unidades del dueño): pulso ígneo carmesí-oro.
        if ab.get("war_cry", 0.0) > 0.0:
            pad = int(6 + 6 * pulse)
            aura_r = ring_rect.inflate(pad * 2, max(4, pad))
            aura = pygame.Surface(aura_r.size, pygame.SRCALPHA)
            pygame.draw.ellipse(
                aura, (245, 165, 65, int(42 + 34 * pulse)), aura.get_rect()
            )
            pygame.draw.ellipse(aura, (245, 165, 65, 230), aura.get_rect(), 2)
            surface.blit(aura, aura_r.topleft)

    def _draw_count(self, surface: pygame.Surface, u: Unit, x: int, y: int) -> None:
        """Píldora oscura compacta con el conteo de tropas junto al pie."""
        txt = self.count_font.render(str(u.troops), True, theme.TEXT)
        pad_x, pad_y = 5, 1
        pill_w = txt.get_width() + pad_x * 2
        pill_h = txt.get_height() + pad_y * 2
        pill = pygame.Surface((pill_w, pill_h), pygame.SRCALPHA)
        pygame.draw.rect(pill, (12, 13, 18, 215), pill.get_rect(), border_radius=4)
        border = theme.GOLD_BRIGHT if u.id in self.selected else theme.player_color(u.owner)
        pygame.draw.rect(pill, (*border, 220), pill.get_rect(), 1, border_radius=4)
        pill.blit(txt, (pad_x, pad_y))
        rect = pill.get_rect(center=(x, y))
        surface.blit(pill, rect.topleft)

    def _draw_health(
        self, surface: pygame.Surface, u: Unit, px: int, top_y: int, depth: float
    ) -> None:
        """Barra de vida compacta de 4 px con marco oscuro (verde → ámbar → carmesí)."""
        frac = max(0.0, min(1.0, u.hp / u.max_hp)) if u.max_hp else 0.0
        w = max(24, int(self.cell * 0.72 * depth))
        frame = pygame.Rect(px - w // 2 - 1, top_y - 1, w + 2, 6)
        bar = pygame.Rect(px - w // 2, top_y, w, 4)
        pygame.draw.rect(surface, (12, 12, 16), frame, border_radius=2)
        pygame.draw.rect(surface, (34, 28, 28), bar)
        fill_w = int(round(w * frac))
        if fill_w > 0:
            if frac > 0.60:
                col = (84, 206, 98)
            elif frac > 0.30:
                col = (236, 178, 56)
            else:
                col = (220, 58, 52)
            pygame.draw.rect(surface, col, (bar.x, bar.y, fill_w, 4))
            hi = tuple(min(255, c + 40) for c in col)
            pygame.draw.line(surface, hi, (bar.x, bar.y), (bar.x + fill_w - 1, bar.y), 1)

    def _draw_stuck_arrows(self, surface: pygame.Surface) -> None:
        """Flechas clavadas en el suelo tras aterrizar, con desvanecimiento final."""
        if not self._stuck_arrows:
            return
        overlay = self._vfx_overlay(surface.get_size())
        for s in self._stuck_arrows:
            rem = s["life"] - s["age"]
            if rem <= 0.0:
                continue
            fade = min(1.0, rem / STUCK_ARROW_FADE)
            alpha = int(210 * fade)
            px, py = self._to_screen(s["x"], s["y"])
            depth = self._depth(s["y"])
            length = max(7, int(self.cell * 0.22 * depth))
            # Inclinada hacia atrás en la dirección de donde vino el disparo.
            sign = -1 if s["dx"] >= 0 else 1
            tx = px + int(sign * length * 0.45)
            ty = py - int(length * 0.88)
            pygame.draw.line(overlay, (176, 146, 102, alpha), (px, py), (tx, ty), 2)
            pygame.draw.circle(overlay, (235, 224, 190, alpha), (tx, ty), 1)
        surface.blit(overlay, (0, 0))

    def _draw_arrows(self, surface: pygame.Surface) -> None:
        """Flechas parabólicas con sombra terrestre, asta, punta y plumas."""
        if not self._arrows:
            return
        shadow_layer = self._vfx_overlay(surface.get_size())
        arc_px_scale = self.cell * 0.65
        for arrow in self._arrows:
            u = max(0.0, min(1.0, arrow["t"] / arrow["dur"]))
            fx, fy = arrow["from"]
            tx, ty = arrow["to"]
            arc = arrow.get("arc", 1.2)
            # Sombra lineal en el suelo.
            gx = fx + (tx - fx) * u
            gy = fy + (ty - fy) * u
            gpx, gpy = self._to_screen(gx, gy)
            pygame.draw.ellipse(shadow_layer, (0, 0, 0, 88), (gpx - 5, gpy - 2, 10, 4))

            # Posición en el arco parabólico h(u) = arc * 4 * u * (1 - u).
            h_px = arc * 4.0 * u * (1.0 - u) * arc_px_scale
            hx, hy = gpx, gpy - h_px

            # Vector tangente para orientar el asta a lo largo de la parábola.
            u0 = max(0.0, u - 0.04)
            u1 = min(1.0, u + 0.04)
            if u1 <= u0:
                u0, u1 = 0.0, 1.0
            p0x, p0y = self._to_screen(fx + (tx - fx) * u0, fy + (ty - fy) * u0)
            p1x, p1y = self._to_screen(fx + (tx - fx) * u1, fy + (ty - fy) * u1)
            h0 = arc * 4.0 * u0 * (1.0 - u0) * arc_px_scale
            h1 = arc * 4.0 * u1 * (1.0 - u1) * arc_px_scale
            vx = p1x - p0x
            vy = (p1y - h1) - (p0y - h0)
            vlen = math.hypot(vx, vy) or 1.0
            ux, uy = vx / vlen, vy / vlen

            depth = self._depth(gy)
            shaft = max(10.0, self.cell * 0.34 * depth)
            bx = hx - ux * shaft
            by = hy - uy * shaft
            ihx, ihy = int(round(hx)), int(round(hy))
            ibx, iby = int(round(bx)), int(round(by))

            # Asta de madera + punta de hierro + plumas cálidas.
            pygame.draw.line(surface, (218, 188, 134), (ibx, iby), (ihx, ihy), 2)
            tip_x = int(round(hx + ux * 3.5))
            tip_y = int(round(hy + uy * 3.5))
            pygame.draw.line(surface, (236, 242, 250), (ihx, ihy), (tip_x, tip_y), 2)
            nx, ny = -uy, ux
            f1 = (int(round(bx - ux * 3 + nx * 3)), int(round(by - uy * 3 + ny * 3)))
            f2 = (int(round(bx - ux * 3 - nx * 3)), int(round(by - uy * 3 - ny * 3)))
            pygame.draw.line(surface, (245, 224, 180), (ibx, iby), f1, 1)
            pygame.draw.line(surface, (245, 224, 180), (ibx, iby), f2, 1)
        surface.blit(shadow_layer, (0, 0))

    def _draw_vfx(self, surface: pygame.Surface) -> None:
        """Dibuja partículas y textos flotantes de `self.vfx` sobre el campo."""
        sx, sy = self._shake
        if self.vfx.particles:
            overlay = self._vfx_overlay(surface.get_size())
            ring_span = max(24.0, self.cell * 0.9)
            for p in self.vfx.particles:
                alpha = p.alpha
                if alpha <= 0:
                    continue
                px, py = round(p.x) + sx, round(p.y) + sy
                if p.kind == "ring":
                    rad = max(2, round(p.size + p.progress * ring_span))
                    width = max(1, round(3.0 - p.progress * 2.0))
                    pygame.draw.circle(overlay, (*p.color, alpha), (px, py), rad, width)
                elif p.kind == "spark":
                    tx = round(p.x - p.vx * 0.032) + sx
                    ty = round(p.y - p.vy * 0.032) + sy
                    pygame.draw.line(
                        overlay, (*p.color, alpha), (tx, ty), (px, py),
                        max(1, round(p.size * 0.75)),
                    )
                    pygame.draw.circle(
                        overlay, (*p.color, alpha), (px, py), max(1, round(p.size * 0.55))
                    )
                elif p.kind == "ember":
                    pygame.draw.circle(
                        overlay, (*p.color, max(0, alpha // 2)),
                        (px, py), max(2, round(p.size * 1.45)),
                    )
                    pygame.draw.circle(
                        overlay, (*p.color, alpha), (px, py), max(1, round(p.size * 0.75))
                    )
                else:  # "dust" | "smoke"
                    rad = max(2, round(p.size * (1.0 + 0.45 * p.progress)))
                    pygame.draw.circle(overlay, (*p.color, alpha), (px, py), rad)
            surface.blit(overlay, (0, 0))

        if self.vfx.texts:
            bounds = self._area_rect.inflate(-12, -12)
            for txt in self.vfx.texts:
                alpha = txt.alpha
                if alpha <= 0:
                    continue
                font = self.heading_font if txt.bold else self.small_font
                rendered = font.render(txt.text, True, txt.color)
                shadow = font.render(txt.text, True, (8, 6, 6))
                rendered.set_alpha(alpha)
                shadow.set_alpha(alpha)
                pos = (round(txt.x) + sx, round(txt.current_y) + sy)
                rect = rendered.get_rect(center=pos)
                rect.clamp_ip(bounds)
                surface.blit(shadow, (rect.x + 1, rect.y + 1))
                surface.blit(rendered, rect)

    def _draw_drag_box(self, surface: pygame.Surface) -> None:
        if self._drag_start is None or self._drag_now is None:
            return
        x0, y0 = self._drag_start
        x1, y1 = self._drag_now
        box = pygame.Rect(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
        pygame.draw.rect(surface, SELECT_COLOR, box, 1)

    def _draw_hud(self, surface: pygame.Surface) -> None:
        pygame.draw.rect(surface, theme.SIDEBAR_BG, (0, 0, self.win_w, HUD_H))
        pygame.draw.line(
            surface, theme.BORDER_IRON, (0, HUD_H - 3), (self.win_w, HUD_H - 3), 1
        )
        pygame.draw.line(
            surface, theme.BORDER_BRONZE, (0, HUD_H - 1), (self.win_w, HUD_H - 1), 2
        )
        b = self.battle
        atk = b.side_troops(b.attacker_owner)
        dfn = b.side_troops(b.defender_owner)
        mine = atk if self.human_owner == b.attacker_owner else dfn
        theirs = dfn if self.human_owner == b.attacker_owner else atk
        spectator = self.net is not None and not self.participant

        if spectator:
            left_owner, left_txt = b.attacker_owner, f"Atacante: {atk}"
            right_owner, right_txt = b.defender_owner, f"Defensor: {dfn}"
        else:
            left_owner, left_txt = self.human_owner, f"Tus tropas: {mine}"
            right_owner, right_txt = self.enemy_owner, f"Enemigo: {theirs}"

        # Bloques de ambos bandos: escudo + conteo + barra de moral (+ insignia Fuerte).
        x = 20
        x = self._draw_side_hud(surface, x, left_owner, left_txt)
        x = self._draw_side_hud(surface, x + 22, right_owner, right_txt)
        chrome.draw_text_shadow(
            surface, f"Tiempo: {int(b.elapsed)}s", self.heading_font,
            (x + 24, 14), theme.GOLD_BRIGHT,
        )

        ready_word = "listo" if self.net is not None else "comenzar"
        if spectator:
            hint_text = "Mirando la batalla — la dirigen los jugadores en combate"
        elif self.phase == "planning":
            hint_text = (
                "1-4: formación · clic: seleccionar · clic der.: mover"
                f" · Espacio: {ready_word}"
            )
        else:
            hint_text = (
                "Clic/arrastrar: seleccionar · clic der.: mover/atacar"
                " · Q/W/E: habilidades · H: aguantar · A: todas"
            )
            if self.net is None:
                hint_text += " · ESC: pausa"
        hint = self.small_font.render(hint_text, True, theme.TEXT_DIM)
        surface.blit(hint, (20, HUD_H - hint.get_height() - 4))
        mouse = scale.mouse_pos()
        if self.phase == "planning" and not spectator:
            start_label = "Listo (Espacio)" if self.net is not None else "Comenzar (Espacio)"
            self._draw_button(surface, self._start_btn, start_label, mouse, primary=True)
        if self.net is None:  # auto-resolver solo en single-player
            self._draw_button(surface, self._auto_btn, "Auto-resolver", mouse)

    def _draw_side_hud(
        self, surface: pygame.Surface, x: int, owner: int, label: str
    ) -> int:
        """Dibuja escudo, tropas y barra de moral de un bando; devuelve el borde X derecho."""
        b = self.battle
        chrome.draw_crest(surface, (x + 11, 20), 10, owner)
        txt_rect = chrome.draw_text_shadow(
            surface, label, self.font, (x + 28, 7), theme.TEXT
        )
        morale = float(b.morale.get(owner, 100.0))
        morale_frac = max(0.0, min(1.0, morale / 100.0))
        if morale < 35.0:
            bar_col = theme.BAR_LOW
        elif morale < 60.0:
            bar_col = (228, 168, 56)
        else:
            bar_col = (94, 188, 114)
        bar_w = 166
        bar_rect = pygame.Rect(x + 28, 34, bar_w, 15)
        chrome.draw_bar(
            surface, bar_rect, morale_frac, bar_col,
            label=f"Moral {int(round(morale))}%", font=self.micro_font,
        )
        right = max(txt_rect.right, bar_rect.right)
        # Insignia "Fuerte" si es el defensor atrincherado (no se quiebra).
        if owner == b.defender_owner and b.defender_in_fort:
            badge_txt = self.micro_font.render("Fuerte", True, theme.GOLD_BRIGHT)
            badge = pygame.Rect(bar_rect.right + 6, bar_rect.y - 1, badge_txt.get_width() + 14, 17)
            pygame.draw.rect(surface, (34, 30, 26), badge, border_radius=4)
            pygame.draw.rect(surface, theme.BORDER_BRONZE, badge, 1, border_radius=4)
            surface.blit(badge_txt, badge_txt.get_rect(center=badge.center))
            right = max(right, badge.right)
        return right

    def _draw_ability_bar(self, surface: pygame.Surface) -> None:
        """Dock inferior forjado con las 3 habilidades de comandante (Q/W/E)."""
        spectator = self.net is not None and not self.participant
        if spectator or self.result is not None:
            return
        chrome.draw_panel(
            surface, self._ability_dock,
            bg=(14, 15, 20, 224),
            border=theme.BORDER_IRON,
            accent=theme.BORDER_BRONZE,
            radius=10,
            rivets=True,
        )
        mouse = scale.mouse_pos()
        ab_state = self.battle.ability_state(self.human_owner)
        fighting = self.phase == "fighting"
        for aid in ABILITY_ORDER:
            rect = self._ability_rects[aid]
            spec = ABILITY_SPECS[aid]
            active_rem, cd_rem = ab_state.get(aid, (0.0, 0.0))
            _callout, accent = _ABILITY_VISUALS.get(aid, ("", theme.GOLD_BRIGHT))
            hovered = fighting and rect.collidepoint(mouse)

            is_active = fighting and active_rem > 0.0
            is_cooling = fighting and not is_active and cd_rem > 0.0
            is_ready = fighting and not is_active and not is_cooling

            if not fighting:
                top_c, bot_c = (38, 40, 46), (26, 28, 34)
                border_c = theme.BORDER_IRON
                name_c = theme.TEXT_DIM
                sub_text, sub_c = "Preparación", theme.TEXT_DIM
            elif is_active:
                top_c, bot_c = (118, 86, 34), (72, 48, 20)
                border_c = theme.GOLD_BRIGHT
                name_c = (254, 246, 226)
                sub_text, sub_c = f"Activo {active_rem:.1f}s", theme.GOLD_BRIGHT
            elif is_cooling:
                top_c, bot_c = (36, 38, 44), (24, 26, 32)
                border_c = theme.BORDER_IRON
                name_c = theme.TEXT_DIM
                sub_text, sub_c = f"{int(math.ceil(cd_rem))}s", (196, 172, 132)
            else:
                top_c = (94, 72, 40) if hovered else (66, 54, 36)
                bot_c = (62, 44, 24) if hovered else (40, 34, 26)
                border_c = theme.GOLD_BRIGHT if hovered else theme.BORDER_BRONZE
                name_c = theme.TEXT
                sub_text, sub_c = "Lista", accent

            pygame.draw.rect(surface, top_c, rect, border_radius=6)
            lower = pygame.Rect(rect.x, rect.centery, rect.w, rect.bottom - rect.centery)
            pygame.draw.rect(
                surface, bot_c, lower,
                border_bottom_left_radius=6, border_bottom_right_radius=6,
            )

            # Barra de progreso activa o de recarga en el borde inferior del botón.
            if is_active:
                frac = max(0.0, min(1.0, active_rem / max(0.1, spec["duration"])))
                bar_w = int((rect.w - 8) * frac)
                if bar_w > 0:
                    pygame.draw.rect(
                        surface, theme.GOLD_BRIGHT,
                        (rect.x + 4, rect.bottom - 6, bar_w, 3), border_radius=2,
                    )
            elif is_cooling:
                frac = 1.0 - max(0.0, min(1.0, cd_rem / max(0.1, spec["cooldown"])))
                bar_w = int((rect.w - 8) * frac)
                if bar_w > 0:
                    pygame.draw.rect(
                        surface, (112, 118, 132),
                        (rect.x + 4, rect.bottom - 6, bar_w, 3), border_radius=2,
                    )

            pygame.draw.rect(surface, border_c, rect, 2 if (is_active or hovered) else 1, border_radius=6)

            # Píldora de tecla [Q] / [W] / [E].
            pill = pygame.Rect(rect.x + 8, rect.y + 11, 28, 28)
            pill_bg = (146, 102, 38) if (is_ready or is_active) else (32, 34, 40)
            pill_bd = theme.GOLD_BRIGHT if (is_ready or is_active) else theme.BORDER_IRON
            pygame.draw.rect(surface, pill_bg, pill, border_radius=5)
            pygame.draw.rect(surface, pill_bd, pill, 1, border_radius=5)
            key_lbl = self.btn_font.render(spec["key"], True, name_c if not is_ready else (254, 246, 226))
            surface.blit(key_lbl, key_lbl.get_rect(center=pill.center))

            # Nombre y estado.
            tx = pill.right + 9
            chrome.draw_text_shadow(surface, spec["name"], self.small_font, (tx, rect.y + 8), name_c)
            chrome.draw_text_shadow(surface, sub_text, self.micro_font, (tx, rect.y + 28), sub_c)

    def _draw_button(self, surface, rect, text, mouse, *, primary=False) -> None:
        chrome.draw_button(
            surface, rect, text, self.btn_font,
            hovered=rect.collidepoint(mouse), primary=primary,
        )

    def _draw_result(self, surface: pygame.Surface) -> None:
        outcome = self.result.outcome
        won = (
            outcome == BattleOutcome.ATTACKER_WINS
            and self.human_owner == self.battle.attacker_owner
        ) or (
            outcome == BattleOutcome.DEFENDER_WINS
            and self.human_owner == self.battle.defender_owner
        )
        title = OUTCOME_TEXT.get(outcome, "Batalla terminada")
        self._draw_center_banner(
            surface, title, subtitle="Clic para continuar",
            color=theme.GOLD_BRIGHT if won else theme.CRIMSON_BRIGHT,
        )

    def _draw_countdown(self, surface: pygame.Surface) -> None:
        """Cuenta regresiva de preparación: panel forjado arriba al centro, sin
        oscurecer el campo para que se vean bien las tropas. Incluye el selector
        de formación (1-4), con la activa resaltada."""
        secs = max(0, int(math.ceil(self._countdown)))
        panel = pygame.Rect(0, 0, 680, 148)
        panel.midtop = (self.win_w // 2, HUD_H + 12)
        chrome.draw_panel(
            surface, panel,
            bg=(14, 15, 20, 224),
            border=theme.BORDER_IRON,
            accent=theme.BORDER_BRONZE,
            radius=10,
            rivets=True,
        )
        chrome.draw_text_shadow(
            surface, "PREPARACIÓN — ORDENÁ A TUS TROPAS", self.heading_font,
            (panel.centerx, panel.y + 26), theme.TEXT, center=True,
        )
        chrome.draw_text_shadow(
            surface, f"Comienza en {secs}…", self.title_font,
            (panel.centerx, panel.y + 69), theme.GOLD_BRIGHT, center=True,
        )
        chrome.draw_divider(surface, panel.x + 36, panel.right - 36, panel.y + 104)
        self._draw_formation_chooser(surface)

    def _draw_formation_chooser(self, surface) -> None:
        """Fila de opciones de formación (1-4); la activa va resaltada. Cada
        etiqueta es clickeable (rects calculados en `_layout_formation_chooser`)."""
        mouse = scale.mouse_pos()
        for key, (rect, text) in self._formation_rects.items():
            active = key == self.formation
            pill = rect.inflate(14, 8)
            over = pill.collidepoint(mouse)
            if active:
                pygame.draw.rect(surface, (142, 98, 38), pill, border_radius=5)
                pygame.draw.rect(surface, theme.GOLD_BRIGHT, pill, 2, border_radius=5)
                color = (252, 244, 226)
            else:
                if over:
                    pygame.draw.rect(surface, (44, 48, 56), pill, border_radius=5)
                pygame.draw.rect(
                    surface, theme.BORDER_BRONZE if over else theme.BORDER_IRON,
                    pill, 1, border_radius=5,
                )
                color = theme.TEXT if over else theme.TEXT_DIM
            label = self.small_font.render(text, True, color)
            surface.blit(label, rect)

    def _draw_center_banner(self, surface, text, subtitle=None, color=theme.GOLD_BRIGHT) -> None:
        overlay = pygame.Surface((self.win_w, self.win_h), pygame.SRCALPHA)
        overlay.fill((6, 6, 10, 175))
        surface.blit(overlay, (0, 0))
        box = pygame.Rect(0, 0, 720, 168 if subtitle else 120)
        box.center = (self.win_w // 2, self.win_h // 2)
        chrome.draw_panel(
            surface, box,
            bg=(14, 15, 20, 242),
            border=theme.BORDER_IRON,
            accent=theme.BORDER_BRONZE,
            radius=12,
            rivets=True,
        )
        ty = box.centery - (24 if subtitle else 0)
        chrome.draw_text_shadow(
            surface, text, self.title_font, (box.centerx, ty), color, center=True
        )
        if subtitle:
            chrome.draw_divider(surface, box.x + 48, box.right - 48, box.centery + 12)
            chrome.draw_text_shadow(
                surface, subtitle, self.font,
                (box.centerx, box.centery + 40), theme.TEXT_DIM, center=True,
            )
