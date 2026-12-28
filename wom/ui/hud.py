"""HUD acoplado Dark Fantasy (War Table Console) — Warriors of Metal.

Layout sin solapamiento sobre el mapa hexagonal (1920×1080):
- Barra superior de obsidiana y bronce (56 px, y = 0..56): título, turno, modo
  de victoria, tarjetas de facción con escudo heráldico y botones forjados
  (Ayuda/Guardar/Menú).
- Mapa hexagonal limpio en el área central (1920×848, y = 56..904).
- Barra inferior de mesa de guerra acoplada (176 px, y = 904..1080), dividida
  en 3 secciones forjadas:
  * Zona izquierda (666×156) — Selección contextual:
    - Ejército seleccionado: retrato 112×112, Moral (XP), Suministros, fila
      horizontal de clases presentes con íconos y botón "Dividir (D)".
    - Fuerte seleccionado: ícono gótico 108×108, reserva total, grilla 2×2 de
      clases y botón "Crear ejército" / "Cancelar creación".
    - Sin selección: "TUS EJÉRCITOS" en 2 columnas × 4 filas clicables (hasta 8).
  * Zona central (646×156):
    - En red: consola integrada de Chat & Red (estado/LLM + reloj arriba,
      últimos 4 mensajes al medio, entrada de chat abajo).
    - Individual: Parte de Guerra / Órdenes con atajos contextuales y resumen
      de batallas del turno anterior.
  * Zona derecha (552×156) — Command Deck: minimapa hexagonal enmarcado a la
    izquierda, lectura de estado de órdenes/reservas arriba a la derecha y
    botón primario dorado "FIN DEL TURNO (ENTER)" (260×62) con alerta carmesí.
- Pantalla de fin de partida en lápida de obsidiana y bronce con Cinzel +
  soporte intacto de ilustración y video (`victory.mp4`/`defeat.mp4`).
"""

from __future__ import annotations

import pygame

from wom.core.army import Army
from wom.core.game import Game
from wom.core.victory import VictoryMode, VictoryResult
from wom.core.worldmap import Coord, Fort
from wom.ui import assets, chrome, fonts, scale, theme
from wom.ui.minimap import HexMinimap

MAX_ARMY_ROWS = 8  # filas clicables en el panel "Tus ejércitos" (2 cols × 4)

_VICTORY_BADGES = {
    VictoryMode.TOTAL: "CONQUISTA TOTAL",
    VictoryMode.FLAGS: "BANDERAS",
    VictoryMode.TIME: "LÍMITE DE TURNOS",
}

_STANCE_PILLS: tuple[tuple[str, str], ...] = (
    ("normal", "1 Normal"),
    ("entrench", "2 Atrinch."),
    ("forced_march", "3 M. Forz."),
    ("ambush", "4 Embosc."),
)


class Hud:
    def __init__(self, rect: pygame.Rect, human_id: int = 0, net_mode: bool = False):
        self.rect = rect
        self.human_id = human_id
        self.net_mode = net_mode

        # Tipografías temáticas (Cinzel display + Alegreya Sans UI).
        self.title_font = fonts.display(24, bold=True)
        self.heading_font = fonts.display(18, bold=True)
        self.font = fonts.ui(19, bold=True)
        self.small_font = fonts.ui(16, bold=False)
        self.tiny_font = fonts.ui(14, bold=True)
        self.stance_font = fonts.ui(13, bold=True)
        self.btn_font = fonts.display(15, bold=True)
        self.top_btn_font = fonts.ui(16, bold=True)
        self.result_title_font = fonts.display(72, bold=True)
        self.result_stat_font = fonts.ui(26, bold=False)
        self.result_hint_font = fonts.ui(20, bold=True)

        # Caches locales de íconos, ilustraciones y video de fin de partida.
        self._icon_cache: dict[tuple[str, int], pygame.Surface] = {}
        self._result_images: dict[str, pygame.Surface | None] = {}
        self._result_video: object | None = None
        self._result_video_name: str | None = None

        self.minimap = HexMinimap()
        self._minimap_visible = False
        self._create_button_visible = False
        self._split_button_visible = False
        self._army_row_rects: list[tuple[pygame.Rect, int]] = []
        self._stance_rects: dict[str, pygame.Rect] = {}

        self._compute_layout()

    def _compute_layout(self) -> None:
        """Calcula las regiones acopladas del HUD sobre `self.rect` (1920×1080
        estándar o rectángulo alterno en tests)."""
        r = self.rect
        self.topbar_rect = pygame.Rect(r.x, r.y, r.width, theme.TOPBAR_HEIGHT)
        self.bottombar_rect = pygame.Rect(
            r.x, r.bottom - theme.BOTTOMBAR_HEIGHT, r.width, theme.BOTTOMBAR_HEIGHT
        )

        # Botones de la barra superior (alineados a la derecha).
        btn_y = r.y + (theme.TOPBAR_HEIGHT - 34) // 2
        menu_w = 88
        save_w = 122
        help_w = 112
        gap = 10
        menu_x = r.right - 16 - menu_w
        self.menu_button = pygame.Rect(menu_x, btn_y, menu_w, 34)
        if self.net_mode:
            self.save_button = pygame.Rect(menu_x - gap - save_w, btn_y, save_w, 34)
            self.help_button = pygame.Rect(menu_x - gap - help_w, btn_y, help_w, 34)
        else:
            self.save_button = pygame.Rect(menu_x - gap - save_w, btn_y, save_w, 34)
            self.help_button = pygame.Rect(
                self.save_button.left - gap - help_w, btn_y, help_w, 34
            )

        # 3 secciones forjadas dentro de la barra inferior (176 px → y+10, h=156).
        pad_x = 14
        sec_gap = 14
        sec_y = self.bottombar_rect.y + 10
        sec_h = self.bottombar_rect.height - 20
        if r.width == 1920:
            left_w, center_w, right_w = 666, 646, 552
        else:
            avail = max(300, r.width - 2 * pad_x - 2 * sec_gap)
            left_w = int(avail * 666 / 1864)
            right_w = int(avail * 552 / 1864)
            center_w = avail - left_w - right_w

        self.left_zone_rect = pygame.Rect(r.x + pad_x, sec_y, left_w, sec_h)
        self.center_zone_rect = pygame.Rect(
            self.left_zone_rect.right + sec_gap, sec_y, center_w, sec_h
        )
        self.right_zone_rect = pygame.Rect(
            self.center_zone_rect.right + sec_gap, sec_y, right_w, sec_h
        )

        # Botones contextuales en la columna derecha de la zona izquierda
        # (posición válida incluso antes del primer draw).
        split_w = min(140, max(100, self.left_zone_rect.width // 4))
        self.split_button = pygame.Rect(
            self.left_zone_rect.right - 16 - split_w,
            self.left_zone_rect.y + 38,
            split_w,
            46,
        )
        create_w = min(168, max(116, self.left_zone_rect.width // 3))
        self.create_button = pygame.Rect(
            self.left_zone_rect.right - 16 - create_w,
            self.left_zone_rect.y + 38,
            create_w,
            46,
        )

        # Consola de red/chat acoplada en la zona central.
        self.net_panel_rect = self.center_zone_rect.copy()
        self.chat_input = pygame.Rect(
            self.center_zone_rect.x + 14,
            self.center_zone_rect.bottom - 38,
            self.center_zone_rect.width - 28,
            26,
        )

        # Command Deck (zona derecha): minimapa a la izquierda, estado + Fin del turno a la derecha.
        mm_w = min(264, max(120, self.right_zone_rect.width // 2 - 12))
        mm_h = self.bottombar_rect.height - 32  # 144 en 176 px
        self.minimap_rect = pygame.Rect(
            self.right_zone_rect.x + 8,
            self.bottombar_rect.y + 16,
            mm_w,
            mm_h,
        )
        deck_x = self.minimap_rect.right + 12
        deck_w = max(120, self.right_zone_rect.right - 8 - deck_x)
        btn_h = 62
        self.button = pygame.Rect(
            deck_x,
            self.minimap_rect.bottom - btn_h,
            deck_w,
            btn_h,
        )
        self._readiness_rect = pygame.Rect(
            deck_x,
            self.minimap_rect.top,
            deck_w,
            max(48, self.button.top - 8 - self.minimap_rect.top),
        )

    # --- hit-testing --------------------------------------------------------

    def hit_end_turn(self, point: tuple[int, int]) -> bool:
        return self.button.collidepoint(point)

    def hit_save(self, point: tuple[int, int]) -> bool:
        return not self.net_mode and self.save_button.collidepoint(point)

    def hit_help(self, point: tuple[int, int]) -> bool:
        return self.help_button.collidepoint(point)

    def hit_menu(self, point: tuple[int, int]) -> bool:
        return self.menu_button.collidepoint(point)

    def hit_create_army(self, point: tuple[int, int]) -> bool:
        return self._create_button_visible and self.create_button.collidepoint(point)

    def hit_split(self, point: tuple[int, int]) -> bool:
        return self._split_button_visible and self.split_button.collidepoint(point)

    def hit_stance(self, point: tuple[int, int]) -> str | None:
        """Devuelve el id de postura si `point` cayó sobre una píldora de postura."""
        for stance, rect in self._stance_rects.items():
            if rect.collidepoint(point):
                return stance
        return None

    def hit_chat_input(self, point: tuple[int, int]) -> bool:
        return self.net_mode and self.chat_input.collidepoint(point)

    def hit_army_row(self, point: tuple[int, int]) -> int | None:
        """Devuelve el id del ejército si el clic cayó en una fila del panel
        'Tus ejércitos', o None en caso contrario."""
        for row_rect, army_id in self._army_row_rects:
            if row_rect.collidepoint(point):
                return army_id
        return None

    def hit_minimap(self, point: tuple[int, int], game: Game) -> Coord | None:
        """Devuelve el hex `(col, row)` del minimapa bajo `point`, o None."""
        if not self._minimap_visible:
            return None
        return self.minimap.hit(point, self.minimap_rect, game)

    def hit_ui(self, point: tuple[int, int]) -> bool:
        """True si `point` cae sobre la barra superior o la barra inferior
        acoplada del HUD (ningún panel flota sobre el mapa)."""
        return (
            self.topbar_rect.collidepoint(point)
            or self.bottombar_rect.collidepoint(point)
        )

    # --- dibujo principal ---------------------------------------------------

    def draw(
        self,
        surface: pygame.Surface,
        game: Game,
        selected: Army | None,
        selected_fort: Fort | None = None,
        creation_pending: bool = False,
        result: VictoryResult | None = None,
        notice: str | None = None,
        net_panel: dict | None = None,
        renderer=None,
        pending_paths: dict[int, list[Coord]] | None = None,
    ) -> None:
        mouse = scale.mouse_pos()
        is_over = result is not None and result.is_over

        # 1. Barra superior acoplada (y = 0..56).
        self._draw_top_bar(surface, game, mouse)

        # 2. Fondo de la barra inferior de mesa de guerra (y = 904..1080).
        self._draw_bottom_bar_bg(surface)

        # 3. Zona izquierda: selección contextual (ejército / fuerte / lista).
        self._army_row_rects = []
        self._stance_rects = {}
        if is_over:
            self._create_button_visible = False
            self._split_button_visible = False
            self._draw_army_list_panel(surface, game, mouse, pending_paths)
        elif selected is not None:
            self._create_button_visible = False
            self._split_button_visible = selected.total_troops >= 2
            self._draw_army_panel(surface, game, selected, mouse)
        elif selected_fort is not None:
            self._split_button_visible = False
            self._create_button_visible = selected_fort.reserve_total > 0
            self._draw_fort_panel(surface, game, selected_fort, creation_pending, mouse)
        else:
            self._create_button_visible = False
            self._split_button_visible = False
            self._draw_army_list_panel(surface, game, mouse, pending_paths)

        # 4. Zona central: Chat & Red (si net) o Parte de Guerra / Órdenes.
        if self.net_mode or net_panel is not None:
            self._draw_net_panel(surface, net_panel or {})
        else:
            self._draw_war_report_panel(surface, game, selected, selected_fort)

        # 5. Zona derecha: Command Deck (minimapa + estado + Fin del turno).
        self._minimap_visible = renderer is not None and not is_over
        self._draw_command_deck(
            surface, game, selected, renderer, pending_paths, mouse,
            waiting=bool(net_panel and net_panel.get("waiting")),
        )

        # 6. Aviso temporal centrado cerca del borde superior del mapa.
        if notice and not is_over:
            self._draw_notice_banner(surface, notice)

        # 7. Pantalla de fin de partida.
        if is_over:
            self._draw_game_over(surface, game, result)

    def _draw_bottom_bar_bg(self, surface: pygame.Surface) -> None:
        """Placa de obsidiana oscura con ribete doble hierro + bronce en el
        borde superior de la mesa de guerra acoplada."""
        bar = self.bottombar_rect
        pygame.draw.rect(surface, (13, 14, 19), bar)
        # Sutil brillo metálico superior bajo el ribete.
        sheen = pygame.Surface((bar.width, 18), pygame.SRCALPHA)
        sheen.fill((255, 240, 215, 9))
        surface.blit(sheen, (bar.left, bar.top + 3))
        # Doble línea superior: hierro + bronce envejecido.
        pygame.draw.line(
            surface, theme.BORDER_IRON, (bar.left, bar.top), (bar.right, bar.top), 1
        )
        pygame.draw.line(
            surface, theme.BORDER_BRONZE, (bar.left, bar.top + 1), (bar.right, bar.top + 1), 2
        )
        pygame.draw.line(
            surface, (42, 34, 24), (bar.left, bar.top + 3), (bar.right, bar.top + 3), 1
        )

    def _has_idle_armies(
        self, game: Game, pending_paths: dict[int, list[Coord]] | None
    ) -> bool:
        """True si algún ejército humano no tiene ruta en curso ni pendiente."""
        for army in game.armies_of(self.human_id):
            if army.path:
                continue
            if pending_paths is not None and pending_paths.get(army.id):
                continue
            return True
        return False

    # --- barra superior -----------------------------------------------------

    def _draw_top_bar(
        self, surface: pygame.Surface, game: Game, mouse: tuple[int, int]
    ) -> None:
        bar = self.topbar_rect
        bg = pygame.Surface(bar.size, pygame.SRCALPHA)
        bg.fill((14, 15, 20, 240))
        pygame.draw.rect(bg, (255, 240, 215, 12), pygame.Rect(0, 0, bar.width, 16))
        surface.blit(bg, bar.topleft)
        pygame.draw.line(
            surface, theme.BORDER_BRONZE, (bar.left, bar.bottom - 2), (bar.right, bar.bottom - 2), 2
        )
        pygame.draw.line(
            surface, (46, 38, 26), (bar.left, bar.bottom - 4), (bar.right, bar.bottom - 4), 1
        )

        # Bloque izquierdo: WOM · TURNO N · modo de victoria.
        cy = bar.centery
        x = bar.x + 18
        wom_rect = chrome.draw_text_shadow(
            surface, "WOM", self.title_font, (x, bar.y + 13), theme.GOLD_BRIGHT
        )
        x = wom_rect.right + 14
        pygame.draw.line(surface, theme.BORDER_BRONZE, (x, bar.y + 12), (x, bar.bottom - 14), 1)
        x += 14
        turn_rect = chrome.draw_text_shadow(
            surface, f"TURNO {game.turn + 1}", self.heading_font, (x, bar.y + 16), theme.TEXT
        )
        x = turn_rect.right + 14

        mode_label = self._victory_badge_text(game)
        if mode_label and x + 130 < self.help_button.left:
            badge_surf = self.tiny_font.render(mode_label, True, theme.GOLD_BRIGHT)
            badge_rect = pygame.Rect(x, cy - 12, badge_surf.get_width() + 18, 24)
            pygame.draw.rect(surface, (28, 26, 30), badge_rect, border_radius=4)
            pygame.draw.rect(surface, theme.BORDER_BRONZE, badge_rect, 1, border_radius=4)
            surface.blit(badge_surf, badge_surf.get_rect(center=badge_rect.center))
            x = badge_rect.right + 16

        # Bloque central: tarjetas compactas de facción (hasta 4 jugadores).
        center_left = x + 4
        center_right = self.help_button.left - 16
        avail_w = center_right - center_left
        players = game.players[:4]
        if players and avail_w >= 180:
            gap = 10
            pill_w = min(310, (avail_w - gap * (len(players) - 1)) // len(players))
            if pill_w >= 110:
                total_w = pill_w * len(players) + gap * (len(players) - 1)
                px = center_left + max(0, (avail_w - total_w) // 2)
                for player in players:
                    pill = pygame.Rect(px, bar.y + 6, pill_w, bar.height - 14)
                    self._draw_faction_pill(surface, game, player, pill)
                    px += pill_w + gap

        # Bloque derecho: botones forjados.
        chrome.draw_button(
            surface,
            self.help_button,
            "Ayuda (F1)",
            self.top_btn_font,
            hovered=self.help_button.collidepoint(mouse),
        )
        if not self.net_mode:
            chrome.draw_button(
                surface,
                self.save_button,
                "Guardar (G)",
                self.top_btn_font,
                hovered=self.save_button.collidepoint(mouse),
            )
        chrome.draw_button(
            surface,
            self.menu_button,
            "Menú",
            self.top_btn_font,
            hovered=self.menu_button.collidepoint(mouse),
        )

    def _victory_badge_text(self, game: Game) -> str:
        mode = getattr(game, "victory_mode", None)
        if mode is VictoryMode.TIME:
            limit = getattr(game, "turn_limit", None)
            if limit:
                return f"LÍMITE {limit}T"
            return "LÍMITE"
        return _VICTORY_BADGES.get(mode, "")

    def _draw_faction_pill(
        self, surface: pygame.Surface, game: Game, player, rect: pygame.Rect
    ) -> None:
        is_human = player.id == self.human_id
        bg_col = (26, 27, 34) if is_human else (20, 21, 27)
        border_col = theme.BORDER_BRONZE if is_human else theme.BORDER_IRON
        pygame.draw.rect(surface, bg_col, rect, border_radius=6)
        pygame.draw.rect(surface, border_col, rect, 1, border_radius=6)

        # Escudo heráldico a la izquierda.
        crest_cx = rect.x + 17
        chrome.draw_crest(surface, (crest_cx, rect.centery), 10, player.id)

        armies = game.armies_of(player.id)
        troops = sum(a.total_troops for a in armies)
        forts = sum(1 for f in game.world.forts if f.owner == player.id)
        towns = sum(1 for t in game.world.towns if t.owner == player.id)

        tx = rect.x + 34
        max_w = rect.right - tx - 8
        name_col = theme.player_color(player.id)
        faction_obj = game.factions.get(player.faction) if player.faction else None
        if faction_obj is not None:
            line1 = self._fit(
                f"{player.name} · {faction_obj.nombre}", self.tiny_font, max_w
            )
            line2 = self._fit(
                f"{troops} trp ({len(armies)}) · {forts}F {towns}P · com {player.food}",
                self.tiny_font,
                max_w,
            )
        else:
            line1 = self._fit(
                f"{player.name} · {troops} trp ({len(armies)})", self.tiny_font, max_w
            )
            line2 = self._fit(
                f"{forts}F {towns}P · com {player.food} · -{player.troops_lost}",
                self.tiny_font,
                max_w,
            )
        chrome.draw_text_shadow(surface, line1, self.tiny_font, (tx, rect.y + 4), name_col)
        chrome.draw_text_shadow(surface, line2, self.tiny_font, (tx, rect.y + 21), theme.TEXT_DIM)

    # --- zona izquierda: selección contextual -------------------------------

    def _draw_army_panel(
        self,
        surface: pygame.Surface,
        game: Game,
        army: Army,
        mouse: tuple[int, int],
    ) -> None:
        panel = self.left_zone_rect
        chrome.draw_panel(surface, panel, bg=(18, 19, 25, 245))

        # Retrato 112×112 de la clase dominante con marco de bronce y filigrana oro.
        dominant = max(army.composition, key=lambda c: army.composition[c])
        portrait_rect = pygame.Rect(panel.x + 16, panel.centery - 56, 112, 112)
        pygame.draw.rect(surface, (12, 13, 18), portrait_rect, border_radius=6)
        portrait = assets.load_portrait(dominant, 106)
        if portrait is None:
            portrait = self._icon(dominant, 94)
        surface.blit(portrait, portrait.get_rect(center=portrait_rect.center))
        pygame.draw.rect(surface, theme.BORDER_BRONZE, portrait_rect, 2, border_radius=6)
        pygame.draw.rect(
            surface, theme.GOLD_BRIGHT, portrait_rect.inflate(-4, -4), 1, border_radius=4
        )

        # Columna derecha: botón "Dividir (D)" (cuando total_troops >= 2).
        right_w = min(140, max(100, panel.width // 4))
        right_x = panel.right - 16 - right_w
        self.split_button = pygame.Rect(right_x, panel.y + 38, right_w, 46)
        if self._split_button_visible:
            chrome.draw_button(
                surface,
                self.split_button,
                "Dividir (D)",
                self.top_btn_font,
                hovered=self.split_button.collidepoint(mouse),
            )
            chrome.draw_text_shadow(
                surface,
                "Shift+clic:",
                self.tiny_font,
                (self.split_button.centerx, self.split_button.bottom + 14),
                theme.TEXT_DIM,
                center=True,
            )
            chrome.draw_text_shadow(
                surface,
                "fusionar aliado",
                self.tiny_font,
                (self.split_button.centerx, self.split_button.bottom + 31),
                theme.TEXT_DIM,
                center=True,
            )
        else:
            chrome.draw_text_shadow(
                surface,
                "1 tropa",
                self.small_font,
                (self.split_button.centerx, panel.centery - 10),
                theme.TEXT_DIM,
                center=True,
            )
            chrome.draw_text_shadow(
                surface,
                "(no divisible)",
                self.tiny_font,
                (self.split_button.centerx, panel.centery + 12),
                theme.TEXT_DIM,
                center=True,
            )

        # Columna central: título, barras de Moral y Suministros, fila de clases.
        mid_x = portrait_rect.right + 14
        mid_right = right_x - 14
        mid_w = max(120, mid_right - mid_x)

        chrome.draw_text_shadow(
            surface,
            f"EJÉRCITO #{army.id}",
            self.heading_font,
            (mid_x, panel.y + 8),
            theme.GOLD_BRIGHT,
        )
        speed = army.speed(game.classes)
        chrome.draw_text_shadow(
            surface,
            f"Vel {speed} · {army.total_troops} trp",
            self.tiny_font,
            (mid_right, panel.y + 18),
            theme.TEXT_DIM,
            midright=True,
        )

        # Barras de Moral (XP) y Suministros (Comida) lado a lado.
        bar_gap = 8
        half_w = max(56, (mid_w - bar_gap) // 2)
        xp_bar = pygame.Rect(mid_x, panel.y + 34, half_w, 22)
        xp_col = theme.BAR_LOW if army.xp < 35 else theme.BAR_XP
        chrome.draw_bar(
            surface,
            xp_bar,
            army.xp / 100.0,
            xp_col,
            label=f"Moral (XP) {army.xp}",
            font=self.tiny_font,
        )

        food_bar = pygame.Rect(xp_bar.right + bar_gap, panel.y + 34, mid_right - (xp_bar.right + bar_gap), 22)
        food_col = theme.BAR_LOW if army.food < 30 else theme.BAR_FOOD
        chrome.draw_bar(
            surface,
            food_bar,
            army.food / 100.0,
            food_col,
            label=f"Suministros {army.food}",
            font=self.tiny_font,
        )

        # Fila compacta de 4 píldoras de postura táctica (1..4).
        self._draw_stance_pills(
            surface, game, army, pygame.Rect(mid_x, panel.y + 62, mid_w, 28), mouse
        )

        chrome.draw_divider(surface, mid_x, mid_right, panel.y + 98)

        # Fila horizontal limpia con todas las clases presentes (ícono + conteo).
        self._draw_composition_row(
            surface,
            game,
            army.composition,
            pygame.Rect(mid_x, panel.y + 106, mid_w, 36),
        )

    def _draw_stance_pills(
        self,
        surface: pygame.Surface,
        game: Game,
        army: Army,
        rect: pygame.Rect,
        mouse: tuple[int, int],
    ) -> None:
        """Fila de 4 píldoras de postura táctica dentro del panel izquierdo."""
        gap = 5
        n = len(_STANCE_PILLS)
        pill_w = max(28, (rect.width - gap * (n - 1)) // n)
        for idx, (stance_id, label) in enumerate(_STANCE_PILLS):
            px = rect.x + idx * (pill_w + gap)
            w = (rect.right - px) if idx == n - 1 else pill_w
            pill = pygame.Rect(px, rect.y, max(24, w), rect.height)
            active = army.stance == stance_id
            allowed, _ = game.can_set_stance(army, stance_id)
            hovered = pill.collidepoint(mouse)
            if active:
                bg = (58, 46, 22)
                border = theme.GOLD_BRIGHT
                text_col = theme.GOLD_BRIGHT
                bw = 2
            elif not allowed:
                bg = (16, 17, 22)
                border = (46, 48, 56)
                text_col = (94, 96, 108)
                bw = 1
            elif hovered:
                bg = (38, 40, 50)
                border = theme.BORDER_BRONZE
                text_col = theme.TEXT
                bw = 1
            else:
                bg = (24, 26, 34)
                border = theme.BORDER_IRON
                text_col = theme.TEXT_DIM
                bw = 1
            pygame.draw.rect(surface, bg, pill, border_radius=5)
            pygame.draw.rect(surface, border, pill, bw, border_radius=5)
            shown = self._fit(label, self.stance_font, pill.width - 8)
            chrome.draw_text_shadow(
                surface, shown, self.stance_font, pill.center, text_col, center=True
            )
            self._stance_rects[stance_id] = pill

    def _draw_fort_panel(
        self,
        surface: pygame.Surface,
        game: Game,
        fort: Fort,
        creation_pending: bool,
        mouse: tuple[int, int],
    ) -> None:
        panel = self.left_zone_rect
        chrome.draw_panel(surface, panel, bg=(18, 19, 25, 245))

        # Ícono gótico del fuerte (108×108) a la izquierda.
        icon_box = pygame.Rect(panel.x + 16, panel.centery - 54, 108, 108)
        pygame.draw.rect(surface, (12, 13, 18), icon_box, border_radius=6)
        fort_icon = self._icon("fort", 96)
        surface.blit(fort_icon, fort_icon.get_rect(center=icon_box.center))
        pygame.draw.rect(surface, theme.BORDER_BRONZE, icon_box, 2, border_radius=6)
        pygame.draw.rect(
            surface, theme.GOLD_BRIGHT, icon_box.inflate(-4, -4), 1, border_radius=4
        )

        # Columna derecha: botón "Crear ejército" / "Cancelar creación".
        right_w = min(168, max(116, panel.width // 3))
        right_x = panel.right - 16 - right_w
        self.create_button = pygame.Rect(right_x, panel.y + 38, right_w, 46)
        if self._create_button_visible:
            label = "Cancelar creación" if creation_pending else "Crear ejército"
            chrome.draw_button(
                surface,
                self.create_button,
                label,
                self.top_btn_font,
                hovered=self.create_button.collidepoint(mouse),
                primary=not creation_pending,
                danger=creation_pending,
            )
            note1 = "Reclutamiento" if creation_pending else "Despliegue al"
            note2 = "en cola este turno" if creation_pending else "cerrar el turno"
            note_col = theme.GOLD_BRIGHT if creation_pending else theme.TEXT_DIM
            chrome.draw_text_shadow(
                surface,
                note1,
                self.tiny_font,
                (self.create_button.centerx, self.create_button.bottom + 14),
                note_col,
                center=True,
            )
            chrome.draw_text_shadow(
                surface,
                note2,
                self.tiny_font,
                (self.create_button.centerx, self.create_button.bottom + 31),
                note_col,
                center=True,
            )
        else:
            chrome.draw_text_shadow(
                surface,
                "Sin reservas",
                self.small_font,
                (self.create_button.centerx, panel.centery - 10),
                theme.TEXT_DIM,
                center=True,
            )
            chrome.draw_text_shadow(
                surface,
                "para reclutar",
                self.tiny_font,
                (self.create_button.centerx, panel.centery + 12),
                theme.TEXT_DIM,
                center=True,
            )

        # Columna central: FUERTE ALIADO + Reserva + grilla 2×2 de clases.
        mid_x = icon_box.right + 14
        mid_right = right_x - 14
        mid_w = max(120, mid_right - mid_x)

        chrome.draw_text_shadow(
            surface,
            "FUERTE ALIADO",
            self.heading_font,
            (mid_x, panel.y + 12),
            theme.GOLD_BRIGHT,
        )
        chrome.draw_text_shadow(
            surface,
            f"Reserva: {fort.reserve_total} tropas",
            self.font,
            (mid_x, panel.y + 37),
            theme.TEXT,
        )
        chrome.draw_divider(surface, mid_x, mid_right, panel.y + 66)

        self._draw_composition_grid(
            surface,
            game,
            fort.reserve,
            pygame.Rect(mid_x, panel.y + 74, mid_w, 68),
        )

    def _draw_army_list_panel(
        self,
        surface: pygame.Surface,
        game: Game,
        mouse: tuple[int, int],
        pending_paths: dict[int, list[Coord]] | None = None,
    ) -> None:
        panel = self.left_zone_rect
        chrome.draw_panel(surface, panel, bg=(18, 19, 25, 245))

        armies = game.armies_of(self.human_id)
        chrome.draw_text_shadow(
            surface,
            "TUS EJÉRCITOS",
            self.heading_font,
            (panel.x + 16, panel.y + 10),
            theme.GOLD_BRIGHT,
        )
        count_txt = (
            f"{MAX_ARMY_ROWS} / {len(armies)} activos"
            if len(armies) > MAX_ARMY_ROWS
            else f"{len(armies)} activos"
        )
        chrome.draw_text_shadow(
            surface,
            count_txt,
            self.tiny_font,
            (panel.right - 16, panel.y + 19),
            theme.TEXT_DIM,
            midright=True,
        )
        chrome.draw_divider(surface, panel.x + 16, panel.right - 16, panel.y + 34)

        list_top = panel.y + 40
        list_h = panel.bottom - 10 - list_top
        if not armies:
            chrome.draw_text_shadow(
                surface,
                "Sin ejércitos activos · Clic en un fuerte aliado para reclutar",
                self.small_font,
                (panel.centerx, list_top + list_h // 2),
                theme.TEXT_DIM,
                center=True,
            )
            return

        shown = armies[:MAX_ARMY_ROWS]
        cols = 2
        rows_per_col = 4
        col_gap = 10
        row_gap = 3
        col_w = (panel.width - 32 - col_gap) // cols
        row_h = max(22, (list_h - row_gap * (rows_per_col - 1)) // rows_per_col)

        for idx, army in enumerate(shown):
            c = idx // rows_per_col
            r = idx % rows_per_col
            rx = panel.x + 16 + c * (col_w + col_gap)
            ry = list_top + r * (row_h + row_gap)
            row_rect = pygame.Rect(rx, ry, col_w, row_h)
            hovered = row_rect.collidepoint(mouse)
            bg = (42, 44, 54) if hovered else (24, 26, 33)
            border = theme.GOLD_BRIGHT if hovered else theme.BORDER_IRON
            pygame.draw.rect(surface, bg, row_rect, border_radius=4)
            pygame.draw.rect(surface, border, row_rect, 1, border_radius=4)

            dom = max(army.composition, key=lambda k: army.composition[k])
            icon = self._icon(dom, 20)
            surface.blit(icon, (row_rect.x + 5, row_rect.centery - 10))
            ax, ay = army.position
            has_order = bool(army.path) or bool(
                pending_paths is not None and pending_paths.get(army.id)
            )
            status_txt = "En ruta" if has_order else "Libre"
            status_col = (112, 206, 134) if has_order else theme.TEXT_DIM
            status_rect = chrome.draw_text_shadow(
                surface,
                status_txt,
                self.tiny_font,
                (row_rect.right - 8, row_rect.centery),
                status_col,
                midright=True,
            )
            label = f"Ejército #{army.id} · {army.total_troops} trp · ({ax},{ay})"
            avail_w = max(40, status_rect.left - (row_rect.x + 30) - 8)
            chrome.draw_text_shadow(
                surface,
                self._fit(label, self.tiny_font, avail_w),
                self.tiny_font,
                (row_rect.x + 30, row_rect.centery - self.tiny_font.get_height() // 2),
                theme.GOLD_BRIGHT if hovered else theme.TEXT,
            )
            self._army_row_rects.append((row_rect, army.id))

    def _draw_composition_row(
        self,
        surface: pygame.Surface,
        game: Game,
        composition: dict[str, int],
        rect: pygame.Rect,
    ) -> None:
        """Fila horizontal limpia con todas las clases presentes (ícono + conteo)."""
        entries = [
            (cid, count)
            for cid, count in sorted(composition.items())
            if count > 0 and cid in game.classes
        ]
        if not entries:
            chrome.draw_text_shadow(
                surface, "Sin tropas", self.small_font, rect.center,
                theme.TEXT_DIM, center=True,
            )
            return
        gap = 6
        n = len(entries)
        cell_w = max(56, (rect.width - gap * (n - 1)) // n)
        for idx, (cid, count) in enumerate(entries):
            cell = pygame.Rect(
                rect.x + idx * (cell_w + gap), rect.y, cell_w, rect.height
            )
            pygame.draw.rect(surface, (24, 25, 32), cell, border_radius=5)
            pygame.draw.rect(surface, (58, 60, 72), cell, 1, border_radius=5)
            icon = self._icon(cid, 24)
            surface.blit(icon, (cell.x + 5, cell.centery - 12))
            count_rect = chrome.draw_text_shadow(
                surface,
                str(count),
                self.small_font,
                (cell.right - 8, cell.centery),
                theme.GOLD_BRIGHT,
                midright=True,
            )
            if cell_w >= 112:
                name = game.classes[cid].nombre
                name_w = max(20, count_rect.left - (cell.x + 33) - 6)
                chrome.draw_text_shadow(
                    surface,
                    self._fit(name, self.tiny_font, name_w),
                    self.tiny_font,
                    (cell.x + 33, cell.centery - self.tiny_font.get_height() // 2),
                    theme.TEXT_DIM,
                )

    def _draw_composition_grid(
        self,
        surface: pygame.Surface,
        game: Game,
        composition: dict[str, int],
        rect: pygame.Rect,
    ) -> None:
        """Grilla compacta 2×2 de clases de tropas con sprites reales."""
        entries = [
            (cid, count)
            for cid, count in sorted(composition.items())
            if count > 0 and cid in game.classes
        ]
        if not entries:
            chrome.draw_text_shadow(
                surface, "Sin tropas en reserva", self.small_font, rect.center,
                theme.TEXT_DIM, center=True,
            )
            return
        col_w = (rect.width - 8) // 2
        row_h = max(26, (rect.height - 6) // 2)
        for idx, (cid, count) in enumerate(entries[:4]):
            c = idx % 2
            r = idx // 2
            cell = pygame.Rect(
                rect.x + c * (col_w + 8), rect.y + r * (row_h + 6), col_w, row_h
            )
            pygame.draw.rect(surface, (24, 25, 32), cell, border_radius=4)
            pygame.draw.rect(surface, (52, 54, 64), cell, 1, border_radius=4)
            icon = self._icon(cid, 22)
            surface.blit(icon, (cell.x + 5, cell.centery - 11))
            name = game.classes[cid].nombre
            chrome.draw_text_shadow(
                surface,
                self._fit(name, self.tiny_font, cell.width - 66),
                self.tiny_font,
                (cell.x + 30, cell.centery - self.tiny_font.get_height() // 2),
                theme.TEXT_DIM,
            )
            chrome.draw_text_shadow(
                surface,
                str(count),
                self.small_font,
                (cell.right - 8, cell.centery),
                theme.GOLD_BRIGHT,
                midright=True,
            )

    # --- zona central: Chat & Red / Parte de Guerra -------------------------

    def _draw_war_report_panel(
        self,
        surface: pygame.Surface,
        game: Game,
        selected: Army | None,
        selected_fort: Fort | None,
    ) -> None:
        """Panel central en modo individual: Parte de Guerra / Órdenes con
        atajos contextuales y resumen de batallas del turno anterior."""
        rect = self.center_zone_rect
        chrome.draw_panel(surface, rect, bg=(18, 19, 25, 245))

        x = rect.x + 16
        max_w = rect.width - 32
        chrome.draw_text_shadow(
            surface,
            "PARTE DE GUERRA · ÓRDENES",
            self.heading_font,
            (x, rect.y + 10),
            theme.GOLD_BRIGHT,
        )
        context_tag = (
            "EJÉRCITO"
            if selected is not None
            else ("FUERTE" if selected_fort is not None else "VISTA GENERAL")
        )
        chrome.draw_text_shadow(
            surface,
            context_tag,
            self.tiny_font,
            (rect.right - 16, rect.y + 19),
            theme.TEXT_DIM,
            midright=True,
        )
        chrome.draw_divider(surface, x, rect.right - 16, rect.y + 34)

        if selected is not None:
            hints = [
                ("Clic izq. en mapa", "Trazar ruta mínima o añadir waypoints"),
                ("Doble clic / clic en ejército", "Confirmar ruta · Clic der.: borrar ruta"),
                ("1-4 · D · Shift+clic", "Postura táctica · Dividir · Fusionar aliado"),
            ]
        elif selected_fort is not None:
            hints = [
                ("Crear ejército", "Recluta toda la reserva disponible del fuerte"),
                ("Clic derecho / ESC", "Deseleccionar fuerte y volver a la vista"),
                ("Rueda / botón medio", "Zoom y paneo táctico · F1: Guía rápida"),
            ]
        else:
            hints = [
                ("Clic en ejército propio", "Seleccionar unidad y trazar ruta de marcha"),
                ("Clic en fuerte aliado", "Inspeccionar guarnición y reclutar reservas"),
                ("Rueda / botón medio", "Zoom y paneo · G: Guardar · F1: Ayuda"),
            ]

        ly = rect.y + 42
        row_step = 23
        for key_label, desc in hints:
            badge_surf = self.tiny_font.render(key_label, True, theme.GOLD_BRIGHT)
            badge_w = min(215, badge_surf.get_width() + 14)
            badge_rect = pygame.Rect(x, ly, badge_w, 20)
            pygame.draw.rect(surface, (28, 27, 34), badge_rect, border_radius=4)
            pygame.draw.rect(surface, theme.BORDER_BRONZE, badge_rect, 1, border_radius=4)
            surface.blit(
                self.tiny_font.render(
                    self._fit(key_label, self.tiny_font, badge_w - 10), True, theme.GOLD_BRIGHT
                ),
                (badge_rect.x + 7, badge_rect.y + 1),
            )
            desc_x = badge_rect.right + 10
            chrome.draw_text_shadow(
                surface,
                self._fit(desc, self.tiny_font, rect.right - 16 - desc_x),
                self.tiny_font,
                (desc_x, badge_rect.y + 1),
                theme.TEXT,
            )
            ly += row_step

        # Franja inferior del parte: batallas del turno pasado o estado tranquilo.
        strip = pygame.Rect(x, rect.bottom - 34, max_w, 24)
        n_battles = len(game.last_battles)
        if n_battles > 0:
            pygame.draw.rect(surface, (42, 22, 24), strip, border_radius=4)
            pygame.draw.rect(surface, theme.CRIMSON_BRIGHT, strip, 1, border_radius=4)
            # Rombo carmesí a la izquierda.
            mx, my = strip.x + 12, strip.centery
            pygame.draw.polygon(
                surface,
                theme.GOLD_BRIGHT,
                [(mx, my - 4), (mx + 4, my), (mx, my + 4), (mx - 4, my)],
            )
            chrome.draw_text_shadow(
                surface,
                f"Batallas el turno pasado: {n_battles}",
                self.tiny_font,
                (strip.x + 24, strip.centery - self.tiny_font.get_height() // 2),
                theme.GOLD_BRIGHT,
            )
        else:
            pygame.draw.rect(surface, (22, 23, 30), strip, border_radius=4)
            pygame.draw.rect(surface, (52, 54, 64), strip, 1, border_radius=4)
            chrome.draw_text_shadow(
                surface,
                self._fit(
                    "Sin combates el turno anterior · Clic en el minimapa para centrar cámara",
                    self.tiny_font,
                    strip.width - 16,
                ),
                self.tiny_font,
                (strip.x + 10, strip.centery - self.tiny_font.get_height() // 2),
                theme.TEXT_DIM,
            )

    def _draw_net_panel(self, surface: pygame.Surface, panel_data: dict) -> None:
        """Consola acoplada de red/chat en la zona central: estado de conexión
        o LLM + reloj arriba, últimos 4 mensajes al medio, caja de chat abajo."""
        rect = self.center_zone_rect
        chrome.draw_panel(surface, rect, bg=(18, 19, 25, 245))
        x = rect.x + 14
        max_w = rect.width - 28

        # Fila superior: estado de conexión / LLM + reloj de turno.
        if panel_data.get("disconnected"):
            status, color = "Rival desconectado", theme.CRIMSON_BRIGHT
        elif panel_data.get("llm_status"):
            status, color = panel_data["llm_status"], theme.GOLD_BRIGHT
        elif panel_data.get("waiting"):
            status, color = "Esperando al rival…", theme.GOLD_BRIGHT
        else:
            status = f"En partida: {panel_data.get('peer_name') or 'rival'}"
            color = (112, 206, 134)

        seconds = panel_data.get("seconds_left")
        timer_w = 0
        if seconds is not None:
            timer_str = f"Tiempo: {seconds}s"
            tcolor = theme.CRIMSON_BRIGHT if seconds <= 5 else theme.GOLD_BRIGHT
            trect = chrome.draw_text_shadow(
                surface,
                timer_str,
                self.tiny_font,
                (rect.right - 14, rect.y + 19),
                tcolor,
                midright=True,
            )
            timer_w = trect.width + 12

        pygame.draw.circle(surface, color, (x + 5, rect.y + 19), 4)
        chrome.draw_text_shadow(
            surface,
            self._fit(status, self.tiny_font, max_w - 16 - timer_w),
            self.tiny_font,
            (x + 15, rect.y + 11),
            color,
        )
        chrome.draw_divider(surface, x, rect.right - 14, rect.y + 33)

        # Log de chat: últimos 4 mensajes en la banda media.
        box = self.chat_input
        chat_top = rect.y + 38
        chat_avail = max(18, box.top - 4 - chat_top)
        line_h = min(self.tiny_font.get_height() + 2, chat_avail // 4)
        log = panel_data.get("chat_log", [])[-4:]
        if not log:
            chrome.draw_text_shadow(
                surface,
                "Sin mensajes aún · Pulsá T o hacé clic abajo para chatear",
                self.tiny_font,
                (rect.centerx, chat_top + chat_avail // 2),
                theme.TEXT_DIM,
                center=True,
            )
        else:
            ly = box.top - 4 - len(log) * line_h
            for name, text in log:
                line = self._fit(f"{name}: {text}", self.tiny_font, max_w)
                chrome.draw_text_shadow(surface, line, self.tiny_font, (x, ly), theme.TEXT)
                ly += line_h

        # Caja de entrada de chat estilizada en el borde inferior.
        active = panel_data.get("chat_active")
        pygame.draw.rect(surface, (12, 13, 18), box, border_radius=5)
        border = theme.GOLD_BRIGHT if active else theme.BORDER_IRON
        pygame.draw.rect(surface, border, box, 2 if active else 1, border_radius=5)
        if active:
            shown, col = panel_data.get("chat_buffer", "") + "_", theme.TEXT
        elif panel_data.get("chat_buffer"):
            shown, col = panel_data["chat_buffer"], theme.TEXT
        else:
            shown, col = "T para chatear…", theme.TEXT_DIM
        rendered = self.tiny_font.render(
            self._fit(shown, self.tiny_font, box.width - 16), True, col
        )
        surface.blit(rendered, rendered.get_rect(midleft=(box.x + 8, box.centery)))

    # --- zona derecha: Command Deck -----------------------------------------

    def _draw_command_deck(
        self,
        surface: pygame.Surface,
        game: Game,
        selected: Army | None,
        renderer,
        pending_paths: dict[int, list[Coord]] | None,
        mouse: tuple[int, int],
        *,
        waiting: bool = False,
    ) -> None:
        """Consola de mando: minimapa hexagonal a la izquierda, lectura de
        preparación y botón primario FIN DEL TURNO (ENTER) a la derecha."""
        zone = self.right_zone_rect
        chrome.draw_panel(surface, zone, bg=(18, 19, 25, 245), rivets=False)

        # Mitad izquierda: HexMinimap enmarcado dentro de la barra inferior.
        if renderer is not None:
            self.minimap.draw(
                surface,
                self.minimap_rect,
                game,
                selected_id=selected.id if selected is not None else None,
                renderer=renderer,
                viewer_id=self.human_id,
            )
        else:
            chrome.draw_panel(surface, self.minimap_rect, rivets=False, radius=6)

        # Mitad derecha superior: bloque de estado (órdenes / reservas / pista).
        info = self._readiness_rect
        pygame.draw.rect(surface, (14, 15, 20), info, border_radius=6)
        pygame.draw.rect(surface, theme.BORDER_IRON, info, 1, border_radius=6)

        armies = game.armies_of(self.human_id)
        total_armies = len(armies)
        ordered = sum(
            1
            for a in armies
            if a.path or (pending_paths is not None and pending_paths.get(a.id))
        )
        reserves = sum(
            f.reserve_total for f in game.world.forts if f.owner == self.human_id
        )

        if total_armies > 0:
            order_txt = f"Ejércitos con orden: {ordered} / {total_armies}"
            order_col = (112, 206, 134) if ordered == total_armies else theme.GOLD_BRIGHT
        else:
            order_txt = "Ejércitos activos: 0"
            order_col = theme.TEXT_DIM

        chrome.draw_text_shadow(
            surface,
            self._fit(order_txt, self.tiny_font, info.width - 16),
            self.tiny_font,
            (info.x + 10, info.y + 8),
            order_col,
        )
        reserve_txt = (
            f"Reservas listas: {reserves} trp"
            if reserves > 0
            else "Reservas listas: 0"
        )
        chrome.draw_text_shadow(
            surface,
            self._fit(reserve_txt, self.tiny_font, info.width - 16),
            self.tiny_font,
            (info.x + 10, info.y + 29),
            theme.TEXT if reserves > 0 else theme.TEXT_DIM,
        )
        hint_txt = "Esperando al rival…" if waiting else "Enter: siguiente turno"
        chrome.draw_text_shadow(
            surface,
            self._fit(hint_txt, self.tiny_font, info.width - 16),
            self.tiny_font,
            (info.x + 10, info.y + 50),
            theme.GOLD_BRIGHT if waiting else theme.TEXT_DIM,
        )

        # Mitad derecha inferior: botón dorado primario FIN DEL TURNO (ENTER).
        idle_armies = self._has_idle_armies(game, pending_paths)
        chrome.draw_button(
            surface,
            self.button,
            "FIN DEL TURNO (ENTER)",
            self.btn_font,
            hovered=self.button.collidepoint(mouse),
            primary=True,
            disabled=waiting,
            badge="!" if (idle_armies and not waiting) else None,
        )

    # --- aviso flotante -----------------------------------------------------

    def _draw_notice_banner(self, surface: pygame.Surface, notice: str) -> None:
        text_surf = self.font.render(notice, True, theme.GOLD_BRIGHT)
        w = min(self.rect.width - 80, text_surf.get_width() + 44)
        h = 38
        banner = pygame.Rect(0, 0, w, h)
        banner.midtop = (self.rect.centerx, self.topbar_rect.bottom + 12)
        chrome.draw_panel(surface, banner, rivets=False, radius=6)
        chrome.draw_text_shadow(
            surface,
            self._fit(notice, self.font, w - 24),
            self.font,
            banner.center,
            theme.GOLD_BRIGHT,
            center=True,
        )

    # --- pantalla de fin de partida -----------------------------------------

    _RESULT_PAD = 36
    _RESULT_GAP = 36
    _RESULT_MEDIA = 440
    _RESULT_TEXT_W = 600

    def _draw_game_over(
        self, surface: pygame.Surface, game: Game, result: VictoryResult
    ) -> None:
        overlay = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
        overlay.fill(theme.GAMEOVER_BG)
        surface.blit(overlay, (0, 0))

        if result.winner is None:
            title_text, color, image_name = "EMPATE", theme.TEXT, None
        elif result.winner == self.human_id:
            title_text, color, image_name = "¡VICTORIA!", theme.GOLD_BRIGHT, "victory"
        else:
            title_text, color, image_name = "DERROTA", theme.CRIMSON_BRIGHT, "defeat"

        media_side = self._RESULT_MEDIA if image_name else 0
        image = self._result_image(image_name, media_side) if image_name else None
        if image is None:
            media_side = 0

        human = game.players[self.human_id]
        title = self.result_title_font.render(title_text, True, color)
        reason_lines = self._wrap(
            self._result_reason(result), self.result_stat_font, self._RESULT_TEXT_W
        )
        stats: list[str] = [
            "",
            f"Turnos jugados: {game.turn}",
            f"Batallas libradas: {game.battles_fought}",
            f"Tus bajas: {human.troops_lost}",
        ]
        for player in game.players:
            if player.id != self.human_id:
                stats.append(f"Bajas de {player.name}: {player.troops_lost}")
        total_losses = sum(p.troops_lost for p in game.players)
        stats.append(f"Bajas totales: {total_losses}")

        stat_h = self.result_stat_font.get_height() + 8
        rule_gap = 22
        text_h = title.get_height() + 14 + rule_gap
        text_h += len(reason_lines) * stat_h + 8
        text_h += sum(stat_h if line else stat_h // 2 for line in stats)
        text_h += 22 + self.result_hint_font.get_height()

        pad, gap = self._RESULT_PAD, self._RESULT_GAP
        content_h = max(media_side, text_h)
        box_w = pad * 2 + media_side + (gap if media_side else 0) + self._RESULT_TEXT_W
        box_h = pad * 2 + content_h
        box = pygame.Rect(0, 0, box_w, box_h)
        box.center = surface.get_rect().center

        # Lápida Dark Fantasy en obsidiana, hierro y bronce.
        chrome.draw_panel(
            surface,
            box,
            bg=(16, 17, 22, 246),
            border=theme.BORDER_IRON,
            accent=theme.BORDER_BRONZE,
            radius=12,
            rivets=True,
        )

        # Columna media: ilustración + video por encima (si aplica).
        if image is not None:
            media = pygame.Rect(0, 0, media_side, media_side)
            media.topleft = (box.x + pad, box.centery - media_side // 2)
            surface.blit(image, image.get_rect(center=media.center))
            self._draw_result_video(surface, media, image_name)
            pygame.draw.rect(
                surface, theme.BORDER_BRONZE, media.inflate(8, 8), 3, border_radius=6
            )
            pygame.draw.rect(
                surface, theme.GOLD_BRIGHT, media.inflate(2, 2), 1, border_radius=4
            )

        # Columna de resumen.
        tx = box.x + pad + (media_side + gap if media_side else 0)
        ty = box.centery - text_h // 2
        chrome.draw_text_shadow(surface, title_text, self.result_title_font, (tx, ty), color)
        ty += title.get_height() + 14
        chrome.draw_divider(surface, tx, tx + self._RESULT_TEXT_W, ty)
        ty += rule_gap

        for line in reason_lines:
            chrome.draw_text_shadow(surface, line, self.result_stat_font, (tx, ty), theme.TEXT)
            ty += stat_h
        ty += 8
        for line in stats:
            if not line:
                ty += stat_h // 2
                continue
            chrome.draw_text_shadow(
                surface, line, self.result_stat_font, (tx, ty), theme.TEXT_DIM
            )
            ty += stat_h

        ty += 22
        chrome.draw_text_shadow(
            surface, "ESC para volver al menú", self.result_hint_font, (tx, ty), theme.GOLD_BRIGHT
        )

    # --- utilidades y multimedia de fin de partida --------------------------

    def _icon(self, name: str, size: int) -> pygame.Surface:
        key = (name, size)
        cached = self._icon_cache.get(key)
        if cached is None:
            cached = assets.load_scaled(name, size)
            self._icon_cache[key] = cached
        return cached

    def _fit(self, text: str, font: pygame.font.Font, max_w: int) -> str:
        """Recorta el texto con elipsis para que entre en `max_w` píxeles."""
        if max_w <= 0:
            return ""
        if font.size(text)[0] <= max_w:
            return text
        while text and font.size(text + "…")[0] > max_w:
            text = text[:-1]
        return text + "…"

    @staticmethod
    def _wrap(text: str, font: pygame.font.Font, max_w: int) -> list[str]:
        """Parte `text` en líneas que entren en `max_w` (corte por palabras)."""
        words = text.split()
        lines: list[str] = []
        current = ""
        for word in words:
            probe = f"{current} {word}".strip()
            if font.size(probe)[0] <= max_w or not current:
                current = probe
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines or [""]

    def _draw_result_video(
        self, surface: pygame.Surface, rect: pygame.Rect, name: str
    ) -> None:
        """Reproduce el clip de fin de partida sobre la ilustración (que queda
        de base): arranca el video la primera vez y lo va dibujando. Degrada a
        la imagen fija si no se puede reproducir (headless, sin ffmpeg)."""
        from wom.ui.videoclip import VideoClip, can_play_video

        if not can_play_video():
            return
        if self._result_video_name != name:
            self.close_result_video()
            mp4 = assets.ASSETS_DIR / f"{name}.mp4"
            self._result_video = VideoClip(mp4, (rect.width, rect.height))
            self._result_video_name = name
        clip = self._result_video
        if clip is not None and getattr(clip, "available", False):
            clip.draw(surface, rect)

    def result_video_audible(self) -> bool:
        """True si el clip de fin de partida está sonando ahora mismo (para que
        GameScreen agache la música mientras dure)."""
        clip = self._result_video
        return clip is not None and getattr(clip, "audible", False)

    def close_result_video(self) -> None:
        """Libera el clip de fin de partida (corta ffmpeg/audio). La llama
        GameScreen al salir al menú."""
        if self._result_video is not None:
            close = getattr(self._result_video, "close", None)
            if callable(close):
                close()
        self._result_video = None
        self._result_video_name = None

    def _result_reason(self, result: VictoryResult) -> str:
        """Motivo del fin de partida redactado desde la perspectiva del
        jugador humano."""
        if result.winner is None:
            return "Aniquilación mutua"
        won = result.winner == self.human_id
        if result.mode is VictoryMode.TOTAL:
            return (
                "El rival se quedó sin ejércitos ni fuertes"
                if won else "Te has quedado sin ejércitos ni fuertes"
            )
        if result.mode is VictoryMode.FLAGS:
            return (
                "Controlas todas las banderas"
                if won else "El rival controla todas las banderas"
            )
        if result.mode is VictoryMode.TIME:
            return (
                "Lograste superioridad de territorio y tropas al turno límite"
                if won else "El rival logró superioridad de territorio y tropas al turno límite"
            )
        return result.reason

    def _result_image(self, name: str, side: int) -> pygame.Surface | None:
        """Carga (y cachea) la ilustración de victoria/derrota escalada a un
        cuadrado de `side`×`side` (mismo encuadre que el video). None si falta."""
        key = f"{name}@{side}"
        if key not in self._result_images:
            original = assets.load_image(name)
            self._result_images[key] = (
                pygame.transform.smoothscale(original, (side, side))
                if original is not None else None
            )
        return self._result_images[key]
