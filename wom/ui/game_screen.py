"""Pantalla de partida: input del jugador humano y orquestación del turno.

Interacción:
- Click izquierdo en un ejército propio: lo selecciona.
- Con un ejército seleccionado, click izquierdo en el mapa: traza el camino
  mínimo hasta ese tile (clicks sucesivos agregan waypoints). Otro click en
  el mismo ejército (o ESC) confirma la ruta y deselecciona; doble click en
  el destino hace lo mismo en un solo gesto (fija la ruta y libera el foco).
- Rueda del mouse: zoom in/out anclado al cursor; con zoom, llevar el mouse
  a los bordes de la ventana panea la vista (ver wom/ui/camera.py), y
  arrastrar con el botón del medio agarra el mapa y lo desplaza.
- Shift+click en un ejército propio: lo elige para fusionar; shift+click en
  otro propio aledaño abre el modal de transferencia, donde se elige "Todo"
  o la cantidad por clase que pasa al destino (Game.transfer_troops).
- Con un ejército seleccionado, botón "Dividir ejército" o tecla D: modal
  para elegir qué tropas por clase forman un ejército nuevo en un tile
  aledaño libre (Game.split_army).
- Sin ejército seleccionado, click en un fuerte propio: lo selecciona y el
  HUD ofrece "Crear ejército" (toma tropas de la reserva del fuerte).
- Click derecho: borra el camino trazado y deselecciona.
- Botón "Fin del turno" o Enter (también el del pad numérico): ejecuta el
  turno (humano + AI). El
  movimiento resultante se anima de forma fluida y las batallas muestran
  ambos bandos chocando con un destello (Enter/Espacio/click saltea la
  animación); el resto del input queda bloqueado mientras tanto.

Al empezar una partida nueva, anillos esfumados señalan durante unos
segundos dónde está el ejército inicial del jugador (se apagan solos, al
seleccionarlo o al terminar el primer turno).
- Botón "Guardar" o tecla G: guarda la partida en saves/ con timestamp.
- ESC: pide confirmación antes de volver al menú (la partida no guardada se
  pierde); con la partida ya terminada sale directo.
"""

from __future__ import annotations

import random

import pygame

from wom.ai.ai_player import AIPlayer, choose_personality
from wom.core.army import STANCE_LABELS
from wom.core.combat_preview import BattlePreview, predict_battle
from wom.core.config import load_ai_personalities
from wom.core.game import Game
from wom.core.hexgrid import are_adjacent, fit_hex_width, hex_world_pos
from wom.core.tactical import build_tactical_battle
from wom.core.orders import (
    CreateArmyOrder,
    MoveOrder,
    Order,
    SetStanceOrder,
    SplitArmyOrder,
    TransferTroopsOrder,
)
from wom.core.pathfind import army_terrain_costs, shortest_path
from wom.core.victory import VictoryResult
from wom.core.vision import is_army_visible, visible_hexes
from wom.core.worldmap import Coord
from wom.persistence.savegame import save_game
from wom.ui import chrome, fonts, scale, theme
from wom.ui.animation import (
    TurnAnimation,
    build_turn_animation,
    spawn_highlight_rings,
)
from wom.ui.assets import Assets
from wom.ui.atmosphere import AmbientEmbers
from wom.ui.battle_screen import BattleScreen
from wom.ui.console_overlay import ConsoleOverlay
from wom.ui.dialogs import TroopPicker
from wom.ui.help_overlay import HelpOverlay
from wom.ui.hud import Hud
from wom.ui.renderer import MapRenderer
from wom.ui.scenario_intro_overlay import ScenarioIntroOverlay
from wom.ui.vfx import VfxSystem

DOUBLE_CLICK_MS = 400  # ventana del doble click que fija la ruta

_STANCE_KEYS: dict[int, str] = {
    pygame.K_1: "normal",
    pygame.K_2: "entrench",
    pygame.K_3: "forced_march",
    pygame.K_4: "ambush",
}


class GameScreen:
    def __init__(
        self,
        game: Game,
        human_id: int = 0,
        ai_level: str = "facil",
        net=None,
        turn_seconds: int = 0,
        intro: ScenarioIntroOverlay | None = None,
        music=None,
        sound=None,
        llm_runner=None,
        settings=None,
    ):
        self.game = game
        self.human_id = human_id
        self.ai_level = ai_level  # fallback de nivel para el zoom de batalla
        self.settings = settings
        self._embers = AmbientEmbers(count=24, seed=2027)
        # Reproductor de música (opcional): se agacha mientras suena el clip de
        # fin de partida y se restaura cuando termina.
        self.music = music
        # Efectos de sonido (opcional): fragor de la batalla (zoom) y marcha de
        # tropas durante la animación de recap. Independiente de la música.
        self.sound = sound
        self._map_march_on = False  # loop de marcha del recap sonando
        self._clash_sound_on = False  # fragor del choque del recap sonando
        # Intro del escenario: modal con título/descripción/imagen sobre el
        # mapa al empezar (None en partidas normales). Se cierra con un clic.
        self.scenario_intro = intro
        # Modo red (humano vs humano): el par aporta sus órdenes por la red en
        # vez de la AI, y el turno se resuelve cuando llegan las dos listas.
        self.net = net
        # Rival LLM embebido (partida vs LLM en loopback): solo para mostrar
        # "está pensando… Xs" en el HUD y apagar el hilo al salir.
        self.llm_runner = llm_runner
        # Reloj de turno (0 = sin límite): al vencer, se envían las órdenes que
        # haya. Estado del chat del sidebar (modo red).
        self.turn_seconds = turn_seconds
        self._turn_deadline: int | None = None
        self.chat_active = False
        self.chat_buffer = ""
        # El nivel viaja en Player.ai_level (savegames); el parámetro es fallback.
        # La personalidad se deriva de la seed: misma partida => misma
        # personalidad, también al recargar un savegame. En red no hay AI.
        personalities = list(load_ai_personalities())
        self.ais = (
            []
            if net is not None
            else [
                AIPlayer(
                    p.id,
                    p.ai_level or ai_level,
                    personality=choose_personality(game.seed, p.id, personalities),
                )
                for p in game.players
                if p.is_ai
            ]
        )
        # Órdenes de reorganización (fusión/transferencia/división) que el
        # humano encola en modo red: no se aplican al instante (rompería el
        # lockstep), van con las órdenes del turno y se aplican al resolverlo.
        self.pending_reorg: list[Order] = []
        self._net_disconnect_shown = False
        self._net_desync_shown = False
        self.selected_id: int | None = None
        self.selected_fort: Coord | None = None
        self.pending_paths: dict[int, list[Coord]] = {}
        self.pending_creations: set[Coord] = set()
        self.result: VictoryResult | None = None
        self.wants_menu = False  # lo activa ESC; lo consume el loop de app
        self.wants_lobby = False  # red por servidor: volver al lobby, no al menú
        self.notice: str | None = None  # aviso temporal del HUD ("guardada...")
        self.notice_until = 0
        self.animation: TurnAnimation | None = None
        self.animation_start = 0  # ticks de pygame al iniciar la animación
        # Resaltado del ejército inicial: solo en partidas nuevas (turno 0),
        # para que el jugador encuentre rápido por dónde empieza.
        self.spawn_highlights: list[Coord] = (
            [a.position for a in game.armies_of(human_id)] if game.turn == 0 else []
        )
        self.spawn_highlight_start = pygame.time.get_ticks()
        # Fusión pendiente de confirmar: (source_id, target_id). Mientras
        # exista se muestra el modal de transferencia (merge_picker) y se
        # bloquea el resto del input.
        self.pending_merge: tuple[int, int] | None = None
        self.merge_picker: TroopPicker | None = None
        # División pendiente: id del ejército a dividir + su modal.
        self.pending_split: int | None = None
        self.split_picker: TroopPicker | None = None
        # Salida al menú pendiente de confirmar (ESC en plena partida).
        self.pending_quit = False
        # Zoom de batalla (solo partida individual): tras begin_turn, las
        # batallas del humano se resuelven una a una preguntando "¿zoom o
        # auto-resolver?". `_tactical_queue` son las batallas que faltan
        # procesar este turno; `_tactical_prompt` la que espera la elección;
        # `_tactical_battle` la pantalla de combate activa; `_tactical_active`
        # el par (atacante, defensor) que se está dirigiendo; y `_tactical_pre`
        # el snapshot pre-turno para armar la animación de recap al terminar.
        self._tactical_queue: list[tuple[int, int]] = []
        self._tactical_prompt: tuple[int, int] | None = None
        self._tactical_battle: BattleScreen | None = None
        self._tactical_active: tuple[int, int] | None = None
        self._tactical_pre: list[dict] | None = None
        # Red: id de la batalla que el humano ya votó (para no repetir el modal).
        self._net_battle_id: int | None = None
        # Ayuda visual rápida (F1): modal por encima de todo, no toca el juego.
        self.help = HelpOverlay()
        # Consola del rival LLM (F2): log en vivo de sus respuestas/decisiones.
        # Solo existe con un runner embebido; no bloquea el input del juego.
        self.console = ConsoleOverlay() if llm_runner is not None else None
        if llm_runner is not None:
            self.notice = "F2 abre la consola del LLM"
            self.notice_until = pygame.time.get_ticks() + 6000
        self._dialog_buttons: dict[str, pygame.Rect] = {}
        # Doble click que fija la ruta: (ticks, tile) del último click de path.
        self._last_path_click: tuple[int, Coord] | None = None
        self._last_frame_ticks = pygame.time.get_ticks()  # para el dt de cámara y VFX
        # Grab con el botón del medio: última posición del mouse mientras
        # se arrastra el mapa, o None si no hay arrastre en curso.
        self._grab_anchor: tuple[int, int] | None = None
        # Motor de partículas, textos flotantes, sacudón y estado visual del mapa.
        self.vfx = VfxSystem()
        self._last_clash_pulse = -1
        self._reveal_vfx_fired = False
        self._dust_accum = 0.0
        self._ember_accum = 0.0
        self._hover_tile: Coord | None = None
        self._preview_cache: tuple | None = None

        # Layout acoplado sobre la resolución lógica: barra superior (56 px),
        # mapa hexagonal limpio en el centro (848 px) y barra inferior de mesa
        # de guerra (176 px) sin solapar ningún hexágono.
        window = pygame.Rect((0, 0), theme.WINDOW_SIZE)
        map_area = pygame.Rect(
            0,
            theme.TOPBAR_HEIGHT,
            window.width,
            window.height - theme.TOPBAR_HEIGHT - theme.BOTTOMBAR_HEIGHT,
        )
        tile_size = fit_hex_width(
            map_area.width, map_area.height, game.world.width, game.world.height
        )
        self.renderer = MapRenderer(game, Assets(tile_size), map_area)
        self.hud = Hud(window, human_id=human_id, net_mode=net is not None)

    @property
    def game_over(self) -> bool:
        return self.result is not None and self.result.is_over

    @property
    def animating(self) -> bool:
        return self.animation is not None and not self.animation.finished(
            self._animation_elapsed()
        )

    @property
    def waiting_peer(self) -> bool:
        """En red: las órdenes locales ya se enviaron y falta el rival."""
        return self.net is not None and self.net.waiting

    @property
    def net_disconnected(self) -> bool:
        return self.net is not None and self.net.disconnected

    @property
    def capturing_text(self) -> bool:
        """True mientras se escribe en el chat: el loop suspende los atajos
        globales (p. ej. la M del reproductor) para que las teclas vayan acá."""
        return self.chat_active

    def _atmosphere_enabled(self) -> bool:
        """True si los efectos atmosféricos están habilitados (default True)."""
        return True if self.settings is None else bool(self.settings.video_atmosphere)

    def _animation_elapsed(self) -> float:
        return (pygame.time.get_ticks() - self.animation_start) / 1000.0

    # --- input -------------------------------------------------------------

    def handle_event(self, event: pygame.event.Event) -> None:
        # Intro del escenario: modal dominante al empezar; mientras esté visible
        # traga todo el input (un clic/Enter/ESC la cierran).
        if self.scenario_intro is not None and self.scenario_intro.handle_event(event):
            return
        # Ayuda (F1): modal por encima de todo. Si está visible, traga el input;
        # si no, F1 la abre desde cualquier estado (salvo escribiendo en chat).
        if self.help.handle_event(event):
            return
        if (
            event.type == pygame.KEYDOWN
            and event.key == pygame.K_F1
            and not self.chat_active
        ):
            self.help.toggle()
            return
        # Consola del LLM (F2): panel no-modal — el juego sigue recibiendo el
        # input; la consola solo consume sus teclas (scroll, P, Ctrl+C), y
        # nunca mientras se escribe en el chat.
        if self.console is not None:
            if not self.chat_active and self.console.handle_event(event):
                return
            if (
                event.type == pygame.KEYDOWN
                and event.key == pygame.K_F2
                and not self.chat_active
            ):
                self.console.toggle()
                return
        # Combate táctico activo: la pantalla de batalla domina todo el input.
        if self._tactical_battle is not None:
            self._tactical_battle.handle_event(event)
            return
        # Red: hay una batalla en curso (votación). El chat sigue disponible; el
        # modal de voto se atiende acá y el resto del input se traga (esperar).
        if self.net is not None and self.net.battle_present():
            if self._handle_chat(event):
                return
            if self._net_voting() and event.type == pygame.KEYDOWN:
                if event.key in (pygame.K_z, pygame.K_RETURN, pygame.K_KP_ENTER):
                    self._resolve_net_vote(True)
                elif event.key in (pygame.K_a, pygame.K_ESCAPE):
                    self._resolve_net_vote(False)
            elif self._net_voting() and event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                yes = self._dialog_buttons.get("yes")
                no = self._dialog_buttons.get("no")
                if yes is not None and yes.collidepoint(event.pos):
                    self._resolve_net_vote(True)
                elif no is not None and no.collidepoint(event.pos):
                    self._resolve_net_vote(False)
            return
        # Modal "¿zoom o auto-resolver?": Z/Enter abre el zoom, A/ESC auto.
        if self._tactical_prompt is not None:
            if event.type == pygame.KEYDOWN:
                if event.key in (pygame.K_z, pygame.K_RETURN, pygame.K_KP_ENTER):
                    self._resolve_tactical_prompt(zoom=True)
                elif event.key in (pygame.K_a, pygame.K_ESCAPE):
                    self._resolve_tactical_prompt(zoom=False)
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                yes = self._dialog_buttons.get("yes")
                no = self._dialog_buttons.get("no")
                if yes is not None and yes.collidepoint(event.pos):
                    self._resolve_tactical_prompt(zoom=True)
                elif no is not None and no.collidepoint(event.pos):
                    self._resolve_tactical_prompt(zoom=False)
            return
        if self.pending_merge is not None:
            choice = self.merge_picker.handle_event(event)
            if choice == "accept":
                self._confirm_merge()
            elif choice == "cancel":
                self.pending_merge = None
                self.merge_picker = None
            return
        if self.pending_split is not None:
            choice = self.split_picker.handle_event(event)
            if choice == "accept":
                self._confirm_split()
            elif choice == "cancel":
                self.pending_split = None
                self.split_picker = None
            return
        if self.pending_quit:
            choice = self._confirm_choice(event)
            if choice is True:
                self._leave_to_menu()
                self.pending_quit = False
            elif choice is False:
                self.pending_quit = False
            return
        # El chat (modo red) se atiende antes que los bloqueos de animación o
        # de espera: se puede escribir en cualquier momento.
        if self.net is not None and self._handle_chat(event):
            return
        if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            if self.game_over or self.net_disconnected:
                self._leave_to_menu()  # terminada o rival caído: sale directo
            elif self.selected_id is not None or self.selected_fort is not None:
                # Primero deselecciona (la ruta trazada queda confirmada);
                # otro ESC recién abre el diálogo de salida.
                self.selected_id = None
                self.selected_fort = None
            else:
                self.pending_quit = True  # en juego: pide confirmación
            return
        if event.type == pygame.MOUSEWHEEL:
            # El zoom no toca el estado del juego: vale aún durante la
            # animación o con la partida terminada. Si el cursor cae sobre la
            # barra superior (o en (0,0) en tests headless), se ancla al centro.
            if event.y:
                anchor = scale.mouse_pos()
                if not self.renderer.area.collidepoint(anchor):
                    anchor = self.renderer.area.center
                self.renderer.zoom(event.y, anchor)
            return
        # Grab con el botón del medio: como el zoom, solo mueve la vista,
        # así que también vale durante la animación o con la partida lista.
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 2:
            self._grab_anchor = event.pos
            return
        if event.type == pygame.MOUSEBUTTONUP and event.button == 2:
            self._grab_anchor = None
            return
        if event.type == pygame.MOUSEMOTION and self._grab_anchor is not None:
            if not event.buttons[1]:  # se soltó fuera de foco: corta el grab
                self._grab_anchor = None
                return
            dx = event.pos[0] - self._grab_anchor[0]
            dy = event.pos[1] - self._grab_anchor[1]
            self.renderer.camera.pan(-dx, -dy)  # el mapa sigue al mouse
            self._grab_anchor = event.pos
            return
        if self.animating:
            # Mientras anima solo se acepta saltearla; el estado ya es el final.
            if (
                event.type == pygame.MOUSEBUTTONDOWN
                or (event.type == pygame.KEYDOWN
                    and event.key in (
                        pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE
                    ))
            ):
                self.animation.skip()
            return
        if self.net_disconnected:
            return  # rival caído: no se aceptan más órdenes
        if self.waiting_peer:
            return  # órdenes enviadas: no se editan ni se reenvían hasta el rival
        if self.game_over:
            return
        if event.type == pygame.KEYDOWN and event.key in (
            pygame.K_RETURN, pygame.K_KP_ENTER
        ):
            self.end_turn()
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_g:
            self.save()
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_d:
            self._open_split()
        elif event.type == pygame.KEYDOWN and event.key in _STANCE_KEYS:
            if self.selected_id is not None:
                army = self.game.army_by_id(self.selected_id)
                if army is not None and army.owner == self.human_id:
                    self._apply_stance(army, _STANCE_KEYS[event.key])
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if pygame.key.get_mods() & pygame.KMOD_SHIFT:
                self._shift_click(event.pos)
            elif self.hud.hit_end_turn(event.pos):
                self.end_turn()
            elif self.hud.hit_save(event.pos):
                if self.sound is not None:
                    self.sound.play("ui_click")
                self.save()
            elif self.selected_fort is not None and self.hud.hit_create_army(event.pos):
                if self.sound is not None:
                    self.sound.play("ui_click")
                self._toggle_creation(self.selected_fort)
            elif self.selected_id is not None and self.hud.hit_split(event.pos):
                if self.sound is not None:
                    self.sound.play("ui_click")
                self._open_split()
            else:
                self._left_click(event.pos)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
            if self.selected_id is not None:
                self.pending_paths.pop(self.selected_id, None)
                self.selected_id = None
            self.selected_fort = None

    def _left_click(self, point: tuple[int, int]) -> None:
        if self.hud.hit_help(point):
            if self.sound is not None:
                self.sound.play("ui_click")
            self.help.toggle()
            return
        if self.hud.hit_menu(point):
            if self.sound is not None:
                self.sound.play("ui_click")
            if self.game_over or self.net_disconnected:
                self._leave_to_menu()
            else:
                self.pending_quit = True
            return
        row_army_id = self.hud.hit_army_row(point)
        if row_army_id is not None:
            army = self.game.army_by_id(row_army_id)
            if army is not None and army.owner == self.human_id:
                self.selected_id = army.id
                self.selected_fort = None
                self.spawn_highlights = []
                self._last_path_click = None
                if self.sound is not None:
                    self.sound.play("ui_select")
                if self.renderer.camera.zoomed:
                    self.renderer.center_on(army.position)
            return
        mm_coord = self.hud.hit_minimap(point, self.game)
        if mm_coord is not None:
            if self.renderer.camera.zoomed:
                self.renderer.center_on(mm_coord)
            return
        if self.selected_id is not None:
            stance = self.hud.hit_stance(point)
            if stance is not None:
                army = self.game.army_by_id(self.selected_id)
                if army is not None and army.owner == self.human_id:
                    self._apply_stance(army, stance)
                return
        if self.hud.hit_ui(point):
            return
        tile = self.renderer.screen_to_tile(point, self.game)
        if tile is None:
            return
        occupant = self.game.army_at(tile)
        if occupant is not None and occupant.owner == self.human_id:
            if occupant.id == self.selected_id:
                # Click en el ya seleccionado: confirma la ruta y deselecciona
                # (permite después clickear un fuerte sin agregar waypoints).
                self.selected_id = None
                if self.sound is not None:
                    self.sound.play("ui_click")
            else:
                self.selected_id = occupant.id
                self.selected_fort = None
                self.spawn_highlights = []  # ya encontró su ejército
                self._last_path_click = None
                if self.sound is not None:
                    self.sound.play("ui_select")
            return
        if self.selected_id is not None:
            army = self.game.army_by_id(self.selected_id)
            if army is None:
                self.selected_id = None
                return
            now = pygame.time.get_ticks()
            if (
                self._last_path_click is not None
                and self._last_path_click[1] == tile
                and now - self._last_path_click[0] <= DOUBLE_CLICK_MS
            ):
                # Doble click en el destino: la ruta queda fijada y se libera
                # el foco (se puede clickear otra tropa sin sumar waypoints).
                self._last_path_click = None
                self.selected_id = None
                if self.sound is not None:
                    self.sound.play("ui_order")
                return
            self._extend_path(army.id, army.position, tile)
            self._last_path_click = (now, tile)
            return
        fort = self.game.world.fort_at(tile)
        if fort is not None and fort.owner == self.human_id:
            self.selected_fort = tile
            if self.sound is not None:
                self.sound.play("ui_click")

    def _shift_click(self, point: tuple[int, int]) -> None:
        """Shift+click: elegir ejércitos propios para fusionar."""
        tile = self.renderer.screen_to_tile(point, self.game)
        if tile is None:
            return
        occupant = self.game.army_at(tile)
        if occupant is None or occupant.owner != self.human_id:
            return
        selected = (
            self.game.army_by_id(self.selected_id)
            if self.selected_id is not None else None
        )
        if selected is None or selected.id == occupant.id:
            self.selected_id = occupant.id  # primer shift+click: selecciona
            self.selected_fort = None
            if self.sound is not None:
                self.sound.play("ui_select")
            return
        if not are_adjacent(selected.position, occupant.position):
            self._notify("Para fusionar deben estar en tiles aledaños")
            return
        max_size = self.game.config["max_army_size"]
        room = max_size - occupant.total_troops
        if room <= 0:
            self._notify(f"El ejército destino ya tiene {max_size} tropas")
            return
        rows = [
            (cid, self.game.classes[cid].nombre, count)
            for cid, count in sorted(selected.composition.items())
            if count > 0
        ]
        self.pending_merge = (selected.id, occupant.id)
        # Arranca con "Todo" (la fusión clásica); el jugador puede bajar
        # cantidades por clase para transferir solo una parte.
        self.merge_picker = TroopPicker(
            "Fusionar ejércitos",
            f"#{selected.id} ({selected.total_troops} tropas) » "
            f"#{occupant.id} ({occupant.total_troops} tropas) · máx {max_size}",
            rows,
            cap=room,
            initial=dict(selected.composition),
            accept_label="Fusionar (S)",
        )

    def _confirm_choice(self, event: pygame.event.Event) -> bool | None:
        """Input común de los diálogos de confirmación (modales).

        True = aceptó (S/Enter o botón sí), False = canceló (N/ESC o botón
        no), None = el evento no decide nada.
        """
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_s, pygame.K_RETURN, pygame.K_KP_ENTER):
                return True
            if event.key in (pygame.K_n, pygame.K_ESCAPE):
                return False
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            yes = self._dialog_buttons.get("yes")
            no = self._dialog_buttons.get("no")
            if yes is not None and yes.collidepoint(event.pos):
                return True
            if no is not None and no.collidepoint(event.pos):
                return False
        return None

    def _leave_to_menu(self) -> None:
        """Pide salir de la partida.

        - En **servidor dedicado** (con la sesión viva): no cierra la conexión —
          deja la partida (`leave_match`) y vuelve al **lobby** (`wants_lobby`).
        - En LAN o un jugador: avisa al rival (Bye), cierra la sesión y vuelve
          al **menú**, para que el rival no quede esperando órdenes."""
        from wom.net.server_session import ServerSession

        self.hud.close_result_video()  # corta el clip de fin de partida (ffmpeg/audio)
        if self.music is not None:
            self.music.unduck()  # restaura el volumen si se salió durante el clip
        if self.sound is not None:
            self.sound.stop_loop()  # corta cualquier ambientación (marcha/batalla)
            self.sound.fade_ambient(0)  # y el fragor del choque, si sonaba
            self._map_march_on = False
            self._clash_sound_on = False
        if self.llm_runner is not None:
            self.llm_runner.stop()  # el hilo también termina al ver el Bye
        if self.net is not None:
            if isinstance(self.net.session, ServerSession) and not self.net.disconnected:
                self.net.session.leave_match()
                self.wants_lobby = True
                return
            self.net.session.cancel("el rival salió de la partida")
        self.wants_menu = True

    def _confirm_merge(self) -> None:
        source_id, target_id = self.pending_merge
        amounts = {c: n for c, n in self.merge_picker.amounts.items() if n > 0}
        self.pending_merge = None
        self.merge_picker = None
        if not amounts:
            self._notify("No se pudo fusionar")
            return
        if self.net is not None:
            # En red la reorganización es diferida: viaja como orden y se aplica
            # al resolver el turno (igual que la AI), para no romper el lockstep.
            self.pending_reorg.append(
                TransferTroopsOrder(source_id, target_id, tuple(amounts.items()))
            )
            self._notify("Fusión encolada (se aplica al fin del turno)")
            return
        if self.game.transfer_troops(source_id, target_id, amounts):
            self.selected_id = target_id  # el destino queda seleccionado
            if self.game.army_by_id(source_id) is None:
                self.pending_paths.pop(source_id, None)
                self._notify("Ejércitos fusionados")
            else:
                self._notify("Tropas transferidas")
        else:
            self._notify("No se pudo fusionar")

    def _open_split(self) -> None:
        """Abre el modal para dividir el ejército seleccionado en dos."""
        army = (
            self.game.army_by_id(self.selected_id)
            if self.selected_id is not None else None
        )
        if army is None or army.total_troops < 2:
            return
        rows = [
            (cid, self.game.classes[cid].nombre, count)
            for cid, count in sorted(army.composition.items())
            if count > 0
        ]
        self.pending_split = army.id
        self.split_picker = TroopPicker(
            "Dividir el ejército",
            f"Elegí qué tropas de #{army.id} ({army.total_troops}) forman el nuevo",
            rows,
            cap=army.total_troops - 1,  # siempre queda al menos una en el original
            accept_label="Dividir (S)",
        )

    def _confirm_split(self) -> None:
        army_id = self.pending_split
        amounts = {c: n for c, n in self.split_picker.amounts.items() if n > 0}
        self.pending_split = None
        self.split_picker = None
        if not amounts:
            return
        if self.net is not None:
            self.pending_reorg.append(
                SplitArmyOrder(army_id, tuple(amounts.items()))
            )
            self._notify("División encolada (se aplica al fin del turno)")
            return
        created = self.game.split_army(army_id, amounts)
        if created is None:
            self._notify("No se pudo dividir: no hay tile libre aledaño")
        else:
            self.selected_id = created.id  # el nuevo queda seleccionado
            self._notify(
                f"Ejército dividido: #{created.id} con {created.total_troops} tropas"
            )

    def _toggle_creation(self, fort_pos: Coord) -> None:
        """Encola (o desencola) la creación de un ejército en el fuerte."""
        if fort_pos in self.pending_creations:
            self.pending_creations.discard(fort_pos)
        else:
            fort = self.game.world.fort_at(fort_pos)
            if fort is not None and fort.reserve_total > 0:
                self.pending_creations.add(fort_pos)

    def _extend_path(self, army_id: int, army_pos: Coord, target: Coord) -> None:
        """Agrega al path pendiente el camino mínimo desde el último waypoint."""
        current = self.pending_paths.get(army_id, [])
        start = current[-1] if current else army_pos
        if target == start:
            return
        army = self.game.army_by_id(army_id)
        terrain_costs = army_terrain_costs(
            self.game.config["costo_terreno"],
            army.composition if army else {},
            self.game.config.get("costo_terreno_clase"),
        )
        segment = shortest_path(self.game.world, start, target, terrain_costs)
        if segment:
            self.pending_paths[army_id] = current + segment
            if self.sound is not None:
                self.sound.play("ui_order")

    # --- guardado --------------------------------------------------------------

    def save(self) -> None:
        """Guarda la partida con timestamp y muestra un aviso unos segundos."""
        if self.net is not None:
            self._notify("No se puede guardar una partida en red")
            return
        path = save_game(self.game)
        self._notify(f"Partida guardada: {path.name}")

    def _notify(self, text: str) -> None:
        """Muestra un aviso temporal en el HUD."""
        self.notice = text
        self.notice_until = pygame.time.get_ticks() + 3000

    def _show_notice(self, text: str) -> None:
        """Alias de `_notify` para avisos de validación al jugador."""
        self._notify(text)

    def _apply_stance(self, army, stance: str) -> None:
        """Valida y aplica (o encola en red) una postura táctica para `army`."""
        ok, reason = self.game.can_set_stance(army, stance)
        if not ok:
            self._show_notice(reason)
            return
        if self.sound is not None:
            self.sound.play("ui_click")
        label = STANCE_LABELS.get(stance, stance)
        if self.net is not None:
            self.pending_reorg = [
                o
                for o in self.pending_reorg
                if not (isinstance(o, SetStanceOrder) and o.army_id == army.id)
            ]
            self.pending_reorg.append(SetStanceOrder(army.id, stance))
            if stance in ("entrench", "ambush"):
                self.pending_paths.pop(army.id, None)
            self._show_notice(f"Postura encolada: {label}")
            return
        self.game.set_stance(army.id, stance)
        if stance in ("entrench", "ambush"):
            self.pending_paths.pop(army.id, None)
        self._show_notice(f"Postura: {label}")

    # --- chat (modo red) -------------------------------------------------------

    def _handle_chat(self, event: pygame.event.Event) -> bool:
        """Maneja la entrada de chat. Devuelve True si consumió el evento."""
        if self.chat_active:
            if event.type == pygame.KEYDOWN:
                if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    text = self.chat_buffer.strip()
                    if text:
                        self.net.send_chat(text)
                    self.chat_buffer = ""
                    self.chat_active = False
                elif event.key == pygame.K_ESCAPE:
                    self.chat_buffer = ""
                    self.chat_active = False
                elif event.key == pygame.K_BACKSPACE:
                    self.chat_buffer = self.chat_buffer[:-1]
                elif event.unicode and event.unicode.isprintable():
                    if len(self.chat_buffer) < 120:
                        self.chat_buffer += event.unicode
                return True
            if event.type == pygame.MOUSEBUTTONDOWN:
                self.chat_active = False  # click afuera: cierra el chat
                return True
            return False
        # Inactivo: T o click en la caja lo abren.
        if event.type == pygame.KEYDOWN and event.key == pygame.K_t:
            self.chat_active = True
            return True
        if (
            event.type == pygame.MOUSEBUTTONDOWN
            and event.button == 1
            and self.hud.hit_chat_input(event.pos)
        ):
            self.chat_active = True
            return True
        return False

    # --- turno ---------------------------------------------------------------

    def _local_orders(self) -> list[Order]:
        """Órdenes del jugador humano para este turno (paths, creaciones y la
        reorganización encolada en modo red)."""
        orders: list[Order] = [
            CreateArmyOrder(position=pos) for pos in self.pending_creations
        ]
        orders += [
            MoveOrder(army_id=army_id, path=tuple(path))
            for army_id, path in self.pending_paths.items()
            if path
        ]
        orders += self.pending_reorg
        return orders

    def end_turn(self) -> None:
        if self.sound is not None:
            self.sound.play("turn_horn")
        self.animation = None  # descarta una animación anterior si la hubiera
        self.pending_merge = None
        self.merge_picker = None
        self.pending_split = None
        self.split_picker = None
        self.spawn_highlights = []  # con el juego en marcha ya no hace falta
        if self.net is not None:
            self._end_turn_net()
            return
        orders = self._local_orders()
        for ai in self.ais:
            orders.extend(ai.decide_orders(self.game))
        # Snapshot pre-turno: conserva sprite/posición de los que mueran.
        pre_turn = [army.to_dict() for army in self.game.armies]
        self.pending_paths.clear()
        self.pending_creations.clear()
        self.selected_id = None
        self.selected_fort = None
        # Mueve los ejércitos y deja la cola de batallas. Si alguna involucra
        # al humano, se resuelven con el flujo de zoom (pregunta por batalla);
        # si no, es el camino de siempre (resolver todo + animar).
        pending = self.game.begin_turn(orders)
        if any(self._involves_human(a, d) for a, d in pending):
            self._tactical_queue = list(pending)
            self._tactical_pre = pre_turn
            self._advance_tactical_queue()
        else:
            for attacker_id, defender_id in pending:
                self.game.resolve_one_battle(attacker_id, defender_id)
            self._finish_turn_animation(pre_turn)

    def _finish_turn_animation(self, pre_turn: list[dict]) -> None:
        """Cierra el turno (finish_turn) y arma la animación de recap."""
        self.result = self.game.finish_turn()
        self._start_turn_animation(pre_turn)

    def _start_turn_animation(self, pre_turn: list[dict]) -> None:
        """Inicializa la animación del recap y reinicia los disparadores VFX."""
        self.animation = build_turn_animation(self.game, pre_turn)
        self.animation_start = pygame.time.get_ticks()
        self._last_clash_pulse = -1
        self._reveal_vfx_fired = False
        self._dust_accum = 0.0
        if self.animation is None:
            # Turno sin marcha ni batallas: mostrar igual la producción propia.
            self._emit_production_vfx()

    def _involves_human(self, attacker_id: int, defender_id: int) -> bool:
        for army_id in (attacker_id, defender_id):
            army = self.game.army_by_id(army_id)
            if army is not None and army.owner == self.human_id:
                return True
        return False

    def _advance_tactical_queue(self) -> None:
        """Procesa la próxima batalla de la cola del turno.

        Las del humano abren el modal "¿zoom o auto-resolver?"; las de IA
        contra IA se auto-resuelven sin preguntar. Al vaciarse la cola, cierra
        el turno y dispara la animación de recap (marcha + choque + retirada).
        """
        while self._tactical_queue:
            attacker_id, defender_id = self._tactical_queue.pop(0)
            attacker = self.game.army_by_id(attacker_id)
            defender = self.game.army_by_id(defender_id)
            if attacker is None or defender is None:
                continue  # destruido en una batalla previa: resolve la ignora
            if self._involves_human(attacker_id, defender_id):
                self._tactical_prompt = (attacker_id, defender_id)
                return  # espera la elección del jugador (modal)
            self.game.resolve_one_battle(attacker_id, defender_id)
        pre_turn, self._tactical_pre = self._tactical_pre, None
        self._finish_turn_animation(pre_turn or [])

    def _resolve_tactical_prompt(self, zoom: bool) -> None:
        """El jugador eligió zoom (combate dirigido) o auto-resolver."""
        attacker_id, defender_id = self._tactical_prompt
        self._tactical_prompt = None
        if not zoom:
            self.game.resolve_one_battle(attacker_id, defender_id)
            self._advance_tactical_queue()
            return
        attacker = self.game.army_by_id(attacker_id)
        defender = self.game.army_by_id(defender_id)
        # RNG propia: no toca game.rng, así el flujo determinista del core
        # (producción, futuras batallas auto) queda intacto elija lo que elija.
        battle = build_tactical_battle(
            attacker, defender, self.game.world, self.game.classes,
            self.game.config["batalla"], random.Random(),
            attacker_faction=self.game.faction_of(attacker.owner),
            defender_faction=self.game.faction_of(defender.owner),
        )
        enemy_owner = (
            defender.owner if attacker.owner == self.human_id else attacker.owner
        )
        self._tactical_battle = BattleScreen(
            battle, human_owner=self.human_id,
            enemy_level=self._enemy_ai_level(enemy_owner),
            sound=self.sound,
            atmosphere=self._atmosphere_enabled(),
        )
        self._tactical_active = (attacker_id, defender_id)

    def _enemy_ai_level(self, owner: int) -> str:
        """Nivel de IA del rival en una batalla (el de su jugador, o el fallback)."""
        for ai in self.ais:
            if ai.player_id == owner:
                return ai.level
        return self.ai_level

    def _finish_tactical_battle(self) -> None:
        """La pantalla de combate terminó: aplica su resultado al core."""
        attacker_id, defender_id = self._tactical_active
        bs = self._tactical_battle
        result = None if bs.auto_resolve else bs.result
        self.game.resolve_one_battle(attacker_id, defender_id, result=result)
        self._tactical_battle = None
        self._tactical_active = None
        self._advance_tactical_queue()

    def _sync_net_battle(self) -> None:
        """Red: abre/cierra la pantalla de batalla según el estado del NetGame.

        La autoridad simula; esta pantalla solo refleja. Durante la votación
        (modo acordado) no se abre la pantalla completa: el modal de voto se
        dibuja sobre el mapa. La batalla se cierra cuando la autoridad la
        resolvió (`battle_present()` pasa a False) y la animación de recap del
        turno sigue como siempre cuando se consume el resultado del turno."""
        present = self.net.battle_present()
        if not present:
            if self._tactical_battle is not None:
                self._tactical_battle = None
                if self.sound is not None:
                    self.sound.stop_loop()  # se cerró la batalla: corta el fragor
            self._net_battle_id = None
            return
        phase = self.net.battle_phase()
        if phase in ("prep", "fighting") and self._tactical_battle is None:
            target = self.net.battle_render_target()
            if target is not None:
                self._tactical_battle = BattleScreen(
                    target, human_owner=self.human_id, net=self.net,
                    participant=self.net.battle_is_participant(),
                    sound=self.sound,
                    atmosphere=self._atmosphere_enabled(),
                )

    def _net_voting(self) -> bool:
        """Hay una votación de batalla pendiente para el humano local."""
        return (
            self.net is not None
            and self.net.battle_present()
            and self.net.battle_phase() == "voting"
            and self.net.battle_is_participant()
            and self._net_battle_id != self.net._current_battle_id()
        )

    def _resolve_net_vote(self, zoom: bool) -> None:
        self._net_battle_id = self.net._current_battle_id()  # no volver a preguntar
        self.net.battle_vote(zoom)

    def _end_turn_net(self) -> None:
        """Modo red: envía las órdenes locales y espera al rival; el turno se
        ejecuta en `update()` cuando llegan las dos listas."""
        self.net.submit_local_orders(self._local_orders())
        self.pending_paths.clear()
        self.pending_creations.clear()
        self.pending_reorg = []
        self.selected_id = None
        self.selected_fort = None
        # Aviso persistente mientras se espera (lo limpia update() al resolver).
        self.notice = "Esperando al rival…"
        self.notice_until = pygame.time.get_ticks() + 10**9

    def update(self) -> None:
        """Una vez por frame (la llama el loop de la app). Conduce el combate
        táctico si hay uno activo; en red conduce el lockstep y dispara la
        animación de cada turno; sin red ni batalla, no hace nada."""
        self._update_result_audio()  # agacha la música mientras suena el clip de fin
        self._update_map_march_sound()  # marcha de tropas durante la animación de recap
        if self.net is None:
            # Single-player: la pantalla de batalla conduce su propia simulación.
            if self._tactical_battle is not None:
                self._tactical_battle.update()
                if self._tactical_battle.done:
                    self._finish_tactical_battle()
            return
        # En red el lockstep (y la batalla dirigida por la autoridad) deben
        # avanzar SIEMPRE, aunque haya una pantalla de batalla abierta.
        self.net.update()
        self._sync_net_battle()
        if self._tactical_battle is not None:
            self._tactical_battle.update()
        resolved = self.net.consume_resolved()
        if resolved is not None:
            self.result, pre_turn = resolved
            self._start_turn_animation(pre_turn)
            self.notice = None  # se acabó la espera
        if self.net.resynced:
            self.net.resynced = False
            # El estado se reemplazó por el del host: descarto las órdenes en
            # curso (referían al estado viejo) y deselecciono.
            self.pending_paths.clear()
            self.pending_creations.clear()
            self.pending_reorg = []
            self.selected_id = None
            self.selected_fort = None
            self.animation = None
            self._notify("Resincronizado con el host")
        if self.net.desync and not self._net_desync_shown:
            self._net_desync_shown = True  # host: avisa que resincroniza al rival
            self._notify("Divergencia detectada: resincronizando al rival")
        if self.net.disconnected and not self._net_disconnect_shown:
            self._net_disconnect_shown = True
            self._notify(f"Rival desconectado: {self.net.disconnect_reason}")
        self._update_turn_timer()

    def _update_result_audio(self) -> None:
        """Baja la música mientras el clip de victoria/derrota está sonando y la
        restaura al terminar (no-op si no hay reproductor)."""
        if self.music is None:
            return
        if self.game_over and self.hud.result_video_audible():
            self.music.duck()
        else:
            self.music.unduck()

    def _update_map_march_sound(self) -> None:
        """Marcha de tropas (loop) mientras corre la fase de marcha del recap.

        Arranca al empezar la animación del turno y se corta al llegar al choque
        (o al terminar); si hubo batallas, suelta un golpe de fragor al chocar.
        No-op sin reproductor o durante el zoom de batalla (que tiene su audio)."""
        if self.sound is None or self._tactical_battle is not None:
            return
        anim = self.animation
        animating = self.animating
        in_march = (
            anim is not None
            and animating
            and anim.move_duration > 0.0
            and self._animation_elapsed() < anim.move_duration
        )
        if in_march and not self._map_march_on:
            self.sound.start_loop("map_march")
            self._map_march_on = True
        elif not in_march and self._map_march_on:
            # Fundido de ~1 s: el avance de tropas no se corta de golpe (además
            # cubre el retardo natural hasta la próxima orden del jugador).
            self.sound.stop_loop(fade_ms=1000)
            self._map_march_on = False
            if anim is not None and anim.clash_points and animating:
                self.sound.play_ambient("battle")  # el choque del recap
                self._clash_sound_on = True
        # El fragor del choque (mp3 más largo que la animación) se desvanece
        # unos instantes después de terminar el recap, en vez de sonar de más.
        if self._clash_sound_on and not animating:
            self.sound.fade_ambient(1500)
            self._clash_sound_on = False

    def _update_turn_timer(self) -> None:
        """Reloj de turno: cuenta solo mientras el humano puede dar órdenes; al
        vencer envía el turno con lo que haya (como el humano apurado)."""
        if self.turn_seconds <= 0 or self.game_over:
            return
        if self.waiting_peer or self.animating:
            self._turn_deadline = None  # no corre mientras espera o anima
            return
        now = pygame.time.get_ticks()
        if self._turn_deadline is None:
            self._turn_deadline = now + self.turn_seconds * 1000
        elif now >= self._turn_deadline:
            self._turn_deadline = None
            self.end_turn()

    # --- dibujo ----------------------------------------------------------------

    def _emit_fort_embers(self) -> None:
        """Emite brasas sutiles sobre los fuertes visibles para dar vida al mapa."""
        xs, ys = self.renderer.visible_tiles(self.game)
        ts = self.renderer.tile_size
        for fort in self.game.world.forts:
            fx, fy = fort.position
            if fx in xs and fy in ys and self.vfx.rng.random() < 0.45:
                cx, cy = self.renderer.tile_center(fort.position)
                self.vfx.emit_embers(cx, cy - int(ts * 0.22), count=1)

    def _emit_production_vfx(self, occupied_tiles: set[Coord] = frozenset()) -> None:
        """Textos flotantes de producción económica para los sitios del humano."""
        for pos, amt, kind in self.game.last_production:
            if amt <= 0:
                continue
            if kind == "food":
                site = self.game.world.town_at(pos)
                if site is None or site.owner != self.human_id:
                    continue
                label = f"+{amt} com"
                color = theme.GOLD_BRIGHT
            elif kind == "troops":
                site = self.game.world.fort_at(pos)
                if site is None or site.owner != self.human_id:
                    continue
                label = f"+{amt} trp"
                color = (162, 206, 245)
            else:
                continue
            px, py = self.renderer.tile_center(pos)
            y_off = 30 if pos in occupied_tiles else 10
            self.vfx.add_text(px, py - y_off, label, color, life=1.35, rise_speed=22.0)

    def _emit_reveal_vfx(self) -> None:
        """Dispara los VFX del resultado del turno al terminar la fase de choque:
        bajas, humo de ejércitos destruidos, capturas y producción propia."""
        offset_by_pos: dict[Coord, int] = {}
        for pos, _owner, lost in self.game.last_casualties:
            if lost <= 0:
                continue
            px, py = self.renderer.tile_center(pos)
            step = offset_by_pos.get(pos, 0)
            offset_by_pos[pos] = step + 1
            self.vfx.add_text(
                px, py - 12 - step * 18, f"-{lost}", (235, 78, 72)
            )

        if self.animation is not None:
            for motion in self.animation.motions:
                if not motion.alive:
                    wx, wy = hex_world_pos(motion.waypoints[-1])
                    px, py = self.renderer.world_point(wx, wy)
                    self.vfx.emit_death_smoke(px, py)

        captured_tiles: set[Coord] = set()
        for pos, owner, _kind in self.game.last_captures:
            captured_tiles.add(pos)
            px, py = self.renderer.tile_center(pos)
            color = theme.player_color(owner)
            self.vfx.emit_capture_burst(px, py, color)
            self.vfx.add_text(px, py - 18, "¡Capturado!", color)
            if self.sound is not None:
                self.sound.play_throttled("capture", 200)

        self._emit_production_vfx(captured_tiles)

    def _compute_combat_preview(
        self, animating: bool
    ) -> tuple[BattlePreview | None, Coord | None]:
        """Calcula la previsión de combate si el ejército seleccionado apunta a
        un rival (por hover o porque su ruta pendiente termina sobre él)."""
        if self.selected_id is None or animating:
            self._preview_cache = None
            return (None, None)
        attacker = self.game.army_by_id(self.selected_id)
        if attacker is None or attacker.owner != self.human_id:
            self._preview_cache = None
            return (None, None)

        pending = self.pending_paths.get(attacker.id, [])
        defender = None
        target: Coord | None = None
        from_hover = False

        vis = (
            visible_hexes(self.game, self.human_id) if self.game.fog_of_war else None
        )

        if self._hover_tile is not None:
            occ = self.game.army_at(self._hover_tile)
            if occ is not None and occ.owner != self.human_id:
                if not self.game.fog_of_war or is_army_visible(
                    self.game, self.human_id, occ, vis
                ):
                    defender = occ
                    target = occ.position
                    from_hover = True

        if defender is None and pending:
            occ = self.game.army_at(pending[-1])
            if occ is not None and occ.owner != self.human_id:
                if not self.game.fog_of_war or is_army_visible(
                    self.game, self.human_id, occ, vis
                ):
                    defender = occ
                    target = pending[-1]

        if defender is None or target is None:
            self._preview_cache = None
            return (None, None)

        cache_key = (
            self.game.turn,
            attacker.id,
            attacker.position,
            attacker.total_troops,
            attacker.stance,
            defender.id,
            defender.position,
            defender.total_troops,
            defender.stance,
            tuple(pending),
            target,
            from_hover,
        )
        if self._preview_cache is not None and self._preview_cache[0] == cache_key:
            return self._preview_cache[1]

        if from_hover:
            if are_adjacent(attacker.position, target):
                attack_from = attacker.position
            elif pending and pending[-1] == target:
                attack_from = pending[-2] if len(pending) >= 2 else attacker.position
            else:
                start = pending[-1] if pending else attacker.position
                terrain_costs = army_terrain_costs(
                    self.game.config["costo_terreno"],
                    attacker.composition,
                    self.game.config.get("costo_terreno_clase"),
                )
                segment = shortest_path(self.game.world, start, target, terrain_costs)
                full_path = pending + segment
                attack_from = (
                    full_path[-2] if len(full_path) >= 2 else attacker.position
                )
        else:
            attack_from = pending[-2] if len(pending) >= 2 else attacker.position

        preview = predict_battle(
            attacker,
            defender,
            self.game.world,
            self.game.classes,
            self.game.config["batalla"],
            attack_from=attack_from,
            attacker_faction=self.game.faction_of(attacker.owner),
            defender_faction=self.game.faction_of(defender.owner),
        )
        result = (preview, target)
        self._preview_cache = (cache_key, result)
        return result

    def draw(self, surface: pygame.Surface) -> None:
        # Combate táctico: ocupa toda la pantalla por encima del mapa.
        if self._tactical_battle is not None:
            self._tactical_battle.draw(surface)
            return
        surface.fill(theme.BACKGROUND)
        dt = self._update_camera()  # paneo por bordes + delta de tiempo
        self.vfx.update(dt)
        self._ember_accum += dt
        if self._ember_accum >= 0.45:
            self._ember_accum %= 0.45
            self._emit_fort_embers()

        mouse = scale.mouse_pos()
        if self.hud.hit_ui(mouse):
            self._hover_tile = None
        else:
            self._hover_tile = self.renderer.screen_to_tile(mouse, self.game)

        animating = self.animating  # una sola lectura del reloj por frame
        elapsed = self._animation_elapsed() if animating else 0.0
        anim_time = pygame.time.get_ticks() / 1000.0
        # Hasta que el choque de batalla revela el resultado, las cruces de
        # los muertos del turno no se muestran.
        revealed = not animating or self.animation.result_revealed(elapsed)
        combat_preview, preview_target = self._compute_combat_preview(animating)

        # Con zoom el mapa excede su área: nada debe pisar el HUD.
        atmo = self._atmosphere_enabled()
        surface.set_clip(self.renderer.area)
        self.renderer.draw(
            surface, self.game, self.selected_id, self.pending_paths,
            self.selected_fort, self.pending_creations, hide_armies=animating,
            hide_new_crosses=not revealed,
            anim_time=anim_time,
            vfx=self.vfx,
            hover_tile=self._hover_tile,
            combat_preview=combat_preview,
            preview_target=preview_target,
            viewer_id=self.human_id,
            atmosphere=atmo,
        )
        if animating:
            self._dust_accum += dt
            emit_dust_now = self._dust_accum >= 0.12
            if emit_dust_now:
                self._dust_accum %= 0.12

            pulse = self.animation.clash_pulse_index(elapsed)
            if pulse >= 0 and pulse != self._last_clash_pulse:
                self._last_clash_pulse = pulse
                for point in self.animation.clash_points:
                    px, py = self.renderer.world_point(point[0], point[1])
                    self.vfx.emit_clash_sparks(px, py)
                if self.sound is not None:
                    self.sound.play_throttled("clash_steel", 140)

            if revealed and not self._reveal_vfx_fired:
                self._reveal_vfx_fired = True
                self._emit_reveal_vfx()

            clash_end = self.animation.move_duration + self.animation.clash_duration
            anim_vis = (
                visible_hexes(self.game, self.human_id) if self.game.fog_of_war else None
            )
            self.renderer._shake_offset = self.vfx.shake.offset()
            try:
                for motion, pos in self.animation.positions(elapsed):
                    live = self.game.army_by_id(motion.army_id)
                    if anim_vis is not None and motion.owner != self.human_id:
                        if live is not None:
                            if not is_army_visible(self.game, self.human_id, live, anim_vis):
                                continue
                        elif motion.waypoints[-1] not in anim_vis:
                            continue
                    # `moving` activa el ciclo de caminata mientras el ejército
                    # avanza (pos difiere de su origen en espacio continuo);
                    # `face_left` espeja el sprite si el recorrido va hacia la izq.
                    start_w = hex_world_pos(motion.waypoints[0])
                    end_w = hex_world_pos(motion.waypoints[-1])
                    moving = (
                        abs(pos[0] - start_w[0]) > 1e-4
                        or abs(pos[1] - start_w[1]) > 1e-4
                    )
                    face_left = end_w[0] < start_w[0]
                    retreat = self.animation._retreats.get(motion.army_id)
                    actively_marching = (
                        (motion.duration > 0.0 and elapsed < motion.duration)
                        or (
                            retreat is not None
                            and revealed
                            and elapsed < clash_end + retreat.duration
                        )
                    )
                    if emit_dust_now and actively_marching:
                        px, py = self.renderer.world_point(pos[0], pos[1])
                        self.vfx.emit_dust(
                            px, py + int(self.renderer.tile_size * 0.24), count=2
                        )
                    comp = (
                        motion.composition
                        if not revealed or live is None
                        else live.composition
                    )
                    self.renderer.draw_army_at(
                        surface, motion.owner, motion.class_id, motion.troops, pos,
                        moving=moving, anim_time=elapsed, anim_seed=motion.army_id,
                        face_left=face_left, composition=comp,
                        stance=live.stance if live is not None else "normal",
                    )
                for point, intensity in self.animation.clash_effects(elapsed):
                    self.renderer.draw_clash(
                        surface, point, intensity, atmosphere=atmo
                    )
            finally:
                self.renderer._shake_offset = (0, 0)
        elif self.animation is not None:
            if not self._reveal_vfx_fired:
                self._reveal_vfx_fired = True
                self._emit_reveal_vfx()
            self.animation = None  # terminó: vuelve el dibujo normal
        if self.spawn_highlights:
            rings = spawn_highlight_rings(
                (pygame.time.get_ticks() - self.spawn_highlight_start) / 1000.0
            )
            if rings:
                for pos in self.spawn_highlights:
                    self.renderer.draw_tile_rings(
                        surface, pos, rings, theme.SPAWN_HIGHLIGHT
                    )
            else:
                self.spawn_highlights = []  # cumplió su tiempo
        self.renderer.draw_vfx(surface, self.vfx)
        if atmo:
            self._embers.update(dt)
            self._embers.draw(surface, self.renderer.area, enabled=True)
        surface.set_clip(None)
        selected = (
            self.game.army_by_id(self.selected_id) if self.selected_id is not None else None
        )
        fort = (
            self.game.world.fort_at(self.selected_fort)
            if self.selected_fort is not None else None
        )
        notice = self.notice if pygame.time.get_ticks() < self.notice_until else None
        # El overlay de fin de partida espera a que termine la animación
        # del último turno (que se vea el movimiento que la definió).
        result = None if animating else self.result
        self.hud.draw(
            surface, self.game, selected, fort,
            self.selected_fort in self.pending_creations, result, notice,
            net_panel=self._net_panel(animating),
            renderer=self.renderer,
            pending_paths=self.pending_paths,
        )
        if self.pending_merge is not None:
            self.merge_picker.draw(surface)
        elif self.pending_split is not None:
            self.split_picker.draw(surface)
        elif self.pending_quit:
            self._draw_confirm_dialog(
                surface, "¿Salir al menú?",
                "La partida no guardada se pierde", "Salir (S)",
            )
        elif self._tactical_prompt is not None:
            self._draw_tactical_prompt(surface)
        elif self.net is not None and self.net.battle_present() and self.net.battle_phase() == "voting":
            self._draw_net_battle_prompt(surface)
        # Consola del LLM: sobre el mapa y los modales, debajo de la ayuda.
        if self.console is not None:
            self.console.draw(surface, self.llm_runner)
        # La ayuda va arriba de todo (incluidos los modales).
        self.help.draw(surface, self.game)
        # La intro del escenario, si sigue abierta, manda sobre todo lo demás.
        if self.scenario_intro is not None:
            self.scenario_intro.draw(surface)

    def _net_panel(self, animating: bool) -> dict | None:
        """Datos para el panel de red del HUD (chat, estado, reloj de turno)."""
        if self.net is None:
            return None
        seconds_left = None
        if (
            self.turn_seconds > 0
            and self._turn_deadline is not None
            and not self.waiting_peer
            and not animating
            and not self.game_over
        ):
            remaining = self._turn_deadline - pygame.time.get_ticks()
            seconds_left = max(0, (remaining + 999) // 1000)
        return {
            "chat_log": self.net.chat_log,
            "chat_active": self.chat_active,
            "chat_buffer": self.chat_buffer,
            "seconds_left": seconds_left,
            "peer_name": self.net.peer_name,
            "waiting": self.waiting_peer,
            "disconnected": self.net.disconnected,
            "llm_status": self._llm_status(),
        }

    def _llm_status(self) -> str | None:
        """Línea de estado del rival LLM para el HUD: mientras el modelo genera
        su movida muestra el tiempo transcurrido, para que quede claro que la
        partida no se colgó (según el modelo puede tardar bastante)."""
        runner = self.llm_runner
        if runner is None:
            return None
        if runner.thinking:
            return f"{runner.name} está pensando… {runner.thinking_seconds():.0f}s"
        if runner.error:
            return f"{runner.name}: {runner.error}"
        return None

    def _update_camera(self) -> float:
        """Paneo por bordes: con el mouse pegado al borde de la ventana la
        vista se desplaza (solo tiene efecto con zoom; sin zoom el clamp de
        la cámara mantiene el mapa centrado). Se pasa la ventana entera como
        bounds para que a la derecha active el borde real de la pantalla y
        no el límite del mapa con el HUD. Devuelve el `dt` del frame."""
        now = pygame.time.get_ticks()
        dt = min(max(0.0, (now - self._last_frame_ticks) / 1000.0), 0.1)
        self._last_frame_ticks = now
        blocked = (
            self.pending_merge is not None
            or self.pending_split is not None
            or self.pending_quit
            or self.game_over
            or self._grab_anchor is not None  # el grab manda mientras dure
            or (self.scenario_intro is not None and self.scenario_intro.visible)
        )
        if not blocked:
            self.renderer.camera.edge_pan(
                scale.mouse_pos(), dt, (0, 0, *theme.WINDOW_SIZE)
            )
        return dt

    def _draw_tactical_prompt(self, surface: pygame.Surface) -> None:
        """Modal por batalla: dirigir el combate (zoom) o que lo resuelva el
        motor. Muestra quién pelea y dónde."""
        attacker_id, defender_id = self._tactical_prompt
        attacker = self.game.army_by_id(attacker_id)
        defender = self.game.army_by_id(defender_id)
        en_fuerte = (
            defender is not None
            and self.game.world.fort_at(defender.position) is not None
        )
        lugar = "Asalto a fuerte" if en_fuerte else "Batalla en campo abierto"
        atk_n = attacker.total_troops if attacker else 0
        def_n = defender.total_troops if defender else 0

        overlay = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
        overlay.fill(theme.GAMEOVER_BG)
        surface.blit(overlay, (0, 0))
        box = pygame.Rect(0, 0, 540, 196)
        box.center = surface.get_rect().center
        chrome.draw_panel(surface, box)

        title_font = fonts.display(22, bold=True)
        detail_font = fonts.ui(18, bold=False)
        btn_font = fonts.ui(17, bold=True)

        chrome.draw_text_shadow(
            surface, f"¡{lugar}!", title_font, (box.centerx, box.y + 30),
            theme.GOLD_BRIGHT, center=True,
        )
        chrome.draw_divider(surface, box.x + 28, box.right - 28, box.y + 54)
        mine = atk_n if attacker and attacker.owner == self.human_id else def_n
        theirs = def_n if attacker and attacker.owner == self.human_id else atk_n
        chrome.draw_text_shadow(
            surface,
            f"Tus tropas: {mine}   ·   Enemigo: {theirs}",
            detail_font,
            (box.centerx, box.y + 82),
            theme.TEXT,
            center=True,
        )

        yes = pygame.Rect(box.x + 28, box.bottom - 62, 232, 42)
        no = pygame.Rect(box.right - 260, box.bottom - 62, 232, 42)
        mouse = scale.mouse_pos()
        chrome.draw_button(
            surface, yes, "Dirigir batalla (Z)", btn_font,
            hovered=yes.collidepoint(mouse), primary=True,
        )
        chrome.draw_button(
            surface, no, "Auto-resolver (A)", btn_font,
            hovered=no.collidepoint(mouse),
        )
        self._dialog_buttons = {"yes": yes, "no": no}

    def _draw_net_battle_prompt(self, surface: pygame.Surface) -> None:
        """Modal de votación (modo acordado): cada humano del combate decide
        dirigir o auto. El zoom se abre solo si todos aceptan. El espectador (o
        quien ya votó) solo ve un aviso de espera."""
        ids = self.net.battle_army_ids()
        attacker = self.game.army_by_id(ids[0]) if ids else None
        defender = self.game.army_by_id(ids[1]) if ids else None
        en_fuerte = (
            defender is not None
            and self.game.world.fort_at(defender.position) is not None
        )
        lugar = "Asalto a fuerte" if en_fuerte else "Batalla en campo abierto"

        overlay = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
        overlay.fill(theme.GAMEOVER_BG)
        surface.blit(overlay, (0, 0))
        box = pygame.Rect(0, 0, 560, 196)
        box.center = surface.get_rect().center
        chrome.draw_panel(surface, box)
        self._dialog_buttons = {}

        title_font = fonts.display(22, bold=True)
        detail_font = fonts.ui(18, bold=False)
        btn_font = fonts.ui(17, bold=True)

        if not self._net_voting():
            chrome.draw_text_shadow(
                surface, f"¡{lugar}!", title_font, (box.centerx, box.y + 42),
                theme.GOLD_BRIGHT, center=True,
            )
            chrome.draw_divider(surface, box.x + 28, box.right - 28, box.y + 68)
            wait = (
                "Esperando la decisión de los demás…"
                if self.net.battle_is_participant()
                else "Los jugadores deciden si dirigen la batalla…"
            )
            chrome.draw_text_shadow(
                surface, wait, detail_font, (box.centerx, box.y + 108),
                theme.TEXT_DIM, center=True,
            )
            return

        atk_n = attacker.total_troops if attacker else 0
        def_n = defender.total_troops if defender else 0
        mine = atk_n if attacker and attacker.owner == self.human_id else def_n
        theirs = def_n if attacker and attacker.owner == self.human_id else atk_n
        chrome.draw_text_shadow(
            surface, f"¡{lugar}!", title_font, (box.centerx, box.y + 30),
            theme.GOLD_BRIGHT, center=True,
        )
        chrome.draw_divider(surface, box.x + 28, box.right - 28, box.y + 54)
        chrome.draw_text_shadow(
            surface,
            f"Tus tropas: {mine}   ·   Enemigo: {theirs}   ·   ambos deben aceptar",
            detail_font,
            (box.centerx, box.y + 82),
            theme.TEXT,
            center=True,
        )
        yes = pygame.Rect(box.x + 28, box.bottom - 62, 240, 42)
        no = pygame.Rect(box.right - 268, box.bottom - 62, 240, 42)
        mouse = scale.mouse_pos()
        chrome.draw_button(
            surface, yes, "Dirigir batalla (Z)", btn_font,
            hovered=yes.collidepoint(mouse), primary=True,
        )
        chrome.draw_button(
            surface, no, "Auto-resolver (A)", btn_font,
            hovered=no.collidepoint(mouse),
        )
        self._dialog_buttons = {"yes": yes, "no": no}

    def _draw_confirm_dialog(
        self, surface: pygame.Surface, title: str, detail: str, yes_label: str
    ) -> None:
        """Diálogo modal centrado de confirmación (sí/no)."""
        overlay = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
        overlay.fill(theme.GAMEOVER_BG)
        surface.blit(overlay, (0, 0))

        box = pygame.Rect(0, 0, 460, 174)
        box.center = surface.get_rect().center
        chrome.draw_panel(surface, box)

        title_font = fonts.display(22, bold=True)
        detail_font = fonts.ui(17, bold=False)
        btn_font = fonts.ui(17, bold=True)

        chrome.draw_text_shadow(
            surface, title, title_font, (box.centerx, box.y + 30),
            theme.GOLD_BRIGHT, center=True,
        )
        chrome.draw_divider(surface, box.x + 28, box.right - 28, box.y + 54)
        chrome.draw_text_shadow(
            surface, detail, detail_font, (box.centerx, box.y + 78),
            theme.TEXT_DIM, center=True,
        )

        yes = pygame.Rect(box.x + 28, box.bottom - 58, 190, 40)
        no = pygame.Rect(box.right - 218, box.bottom - 58, 190, 40)
        mouse = scale.mouse_pos()
        chrome.draw_button(
            surface, yes, yes_label, btn_font,
            hovered=yes.collidepoint(mouse), danger=True,
        )
        chrome.draw_button(
            surface, no, "Cancelar (N)", btn_font,
            hovered=no.collidepoint(mouse),
        )
        self._dialog_buttons = {"yes": yes, "no": no}
