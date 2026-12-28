"""Componentes gráficos reutilizables del estilo Dark Fantasy / Warriors of Metal.

Provee paneles forjados en obsidiana y bronce, botones metálicos con bisel y
brillo al pasar el mouse, barras de estado (Moral/XP, Suministros/Comida),
divisores ornamentales y escudos heráldicos de facción. Todos los helpers
trabajan con superficies estándar de pygame-ce (compatibles con SDL dummy).
"""

from __future__ import annotations

import pygame

from wom.ui import theme


def draw_panel(
    surface: pygame.Surface,
    rect: pygame.Rect,
    *,
    bg: tuple[int, int, int, int] = theme.PANEL_BG,
    border: tuple[int, int, int] = theme.BORDER_IRON,
    accent: tuple[int, int, int] = theme.BORDER_BRONZE,
    radius: int = 8,
    rivets: bool = True,
) -> None:
    """Panel oscuro translúcido con doble borde metálico (hierro + filigrana
    bronce), franja superior sutil y remaches en las esquinas."""
    if rect.width <= 0 or rect.height <= 0:
        return
    panel = pygame.Surface(rect.size, pygame.SRCALPHA)
    local = panel.get_rect()
    pygame.draw.rect(panel, bg, local, border_radius=radius)
    # Luz cenital muy sutil en el tercio superior (sensación de placa forjada).
    top_h = max(4, min(28, rect.height // 3))
    pygame.draw.rect(
        panel, (255, 240, 215, 14),
        pygame.Rect(2, 2, max(0, rect.width - 4), top_h),
        border_top_left_radius=max(1, radius - 1),
        border_top_right_radius=max(1, radius - 1),
    )
    surface.blit(panel, rect.topleft)
    # Doble marco: hierro exterior + línea interior en bronce.
    pygame.draw.rect(surface, border, rect, 2, border_radius=radius)
    if rect.width > 12 and rect.height > 12:
        pygame.draw.rect(
            surface, accent, rect.inflate(-6, -6), 1, border_radius=max(2, radius - 2)
        )
    if rivets and rect.width >= 40 and rect.height >= 40:
        off = 8
        for cx, cy in (
            (rect.left + off, rect.top + off),
            (rect.right - off, rect.top + off),
            (rect.left + off, rect.bottom - off),
            (rect.right - off, rect.bottom - off),
        ):
            pygame.draw.circle(surface, theme.BORDER_IRON, (cx, cy), 3)
            pygame.draw.circle(surface, accent, (cx, cy), 2)
            pygame.draw.circle(surface, theme.GOLD_BRIGHT, (cx - 1, cy - 1), 1)


def draw_button(
    surface: pygame.Surface,
    rect: pygame.Rect,
    text: str,
    font: pygame.font.Font,
    *,
    hovered: bool = False,
    primary: bool = False,
    danger: bool = False,
    disabled: bool = False,
    badge: str | None = None,
) -> None:
    """Botón metálico forjado con gradiente vertical, bisel y texto con sombra."""
    if disabled:
        top_c, bot_c, border_c, text_c = (44, 44, 48), (32, 32, 36), (72, 72, 78), theme.TEXT_DIM
    elif danger:
        top_c = (155, 48, 42) if hovered else (120, 36, 32)
        bot_c = (96, 26, 22) if hovered else (74, 20, 18)
        border_c = theme.GOLD_BRIGHT if hovered else (180, 92, 72)
        text_c = theme.TEXT
    elif primary:
        top_c = (176, 128, 52) if hovered else (142, 98, 38)
        bot_c = (112, 74, 24) if hovered else (86, 56, 18)
        border_c = theme.GOLD_BRIGHT if hovered else theme.BORDER_BRONZE
        text_c = (252, 244, 226)
    else:
        top_c = (66, 70, 78) if hovered else (48, 52, 58)
        bot_c = (42, 46, 52) if hovered else (30, 34, 40)
        border_c = theme.GOLD_BRIGHT if hovered else theme.BORDER_BRONZE
        text_c = theme.TEXT

    # Gradiente en dos bandas limpias (rápido y nítido).
    pygame.draw.rect(surface, top_c, rect, border_radius=6)
    lower = pygame.Rect(rect.x, rect.centery, rect.w, rect.bottom - rect.centery)
    pygame.draw.rect(
        surface, bot_c, lower,
        border_bottom_left_radius=6, border_bottom_right_radius=6,
    )
    # Brillo superior fino del bisel.
    pygame.draw.line(
        surface,
        (255, 240, 210) if (hovered or primary) else (120, 124, 132),
        (rect.left + 6, rect.top + 2),
        (rect.right - 6, rect.top + 2),
        1,
    )
    pygame.draw.rect(surface, border_c, rect, 2, border_radius=6)

    label = font.render(text, True, text_c)
    shadow = font.render(text, True, (10, 8, 8))
    lrect = label.get_rect(center=rect.center)
    surface.blit(shadow, (lrect.x + 1, lrect.y + 1))
    surface.blit(label, lrect)

    if badge:
        bx, by = rect.right - 14, rect.top + 10
        pygame.draw.circle(surface, theme.CRIMSON_BRIGHT, (bx, by), 9)
        pygame.draw.circle(surface, theme.GOLD_BRIGHT, (bx, by), 9, 1)


def draw_bar(
    surface: pygame.Surface,
    rect: pygame.Rect,
    frac: float,
    fill_color: tuple[int, int, int],
    *,
    label: str | None = None,
    font: pygame.font.Font | None = None,
) -> None:
    """Barra de progreso metálica (Moral/XP, Suministros/Comida)."""
    frac = max(0.0, min(1.0, frac))
    pygame.draw.rect(surface, (18, 18, 22), rect, border_radius=4)
    fill_w = int((rect.width - 2) * frac)
    if fill_w > 0:
        inner = pygame.Rect(rect.x + 1, rect.y + 1, fill_w, max(1, rect.height - 2))
        pygame.draw.rect(surface, fill_color, inner, border_radius=3)
        hi = tuple(min(255, c + 45) for c in fill_color)
        pygame.draw.line(
            surface, hi, (inner.left + 2, inner.top + 1), (inner.right - 2, inner.top + 1), 1
        )
    pygame.draw.rect(surface, theme.BORDER_IRON, rect, 1, border_radius=4)
    if label and font is not None:
        txt = font.render(label, True, theme.TEXT)
        sh = font.render(label, True, (0, 0, 0))
        tr = txt.get_rect(center=rect.center)
        surface.blit(sh, (tr.x + 1, tr.y + 1))
        surface.blit(txt, tr)


def draw_divider(
    surface: pygame.Surface, x1: int, x2: int, y: int,
    color: tuple[int, int, int] = theme.BORDER_BRONZE,
) -> None:
    """Línea divisoria metálica con rombo central."""
    pygame.draw.line(surface, color, (x1, y), (x2, y), 1)
    mx = (x1 + x2) // 2
    pts = [(mx, y - 3), (mx + 4, y), (mx, y + 3), (mx - 4, y)]
    pygame.draw.polygon(surface, theme.GOLD_BRIGHT, pts)


def draw_crest(
    surface: pygame.Surface, center: tuple[int, int], radius: int, owner: int
) -> None:
    """Escudo heráldico metálico coloreado según el dueño (0..3 o neutral)."""
    cx, cy = center
    r = max(5, radius)
    color = theme.player_color(owner)
    dark = tuple(max(0, int(c * 0.58)) for c in color)
    pts = [
        (cx - r, cy - int(r * 0.85)),
        (cx + r, cy - int(r * 0.85)),
        (cx + r, cy + int(r * 0.1)),
        (cx, cy + int(r * 1.05)),
        (cx - r, cy + int(r * 0.1)),
    ]
    pygame.draw.polygon(surface, color, pts)
    # Mitad derecha sombreada para volumen heráldico.
    right_half = [
        (cx, cy - int(r * 0.85)),
        (cx + r, cy - int(r * 0.85)),
        (cx + r, cy + int(r * 0.1)),
        (cx, cy + int(r * 1.05)),
    ]
    pygame.draw.polygon(surface, dark, right_half)
    pygame.draw.polygon(surface, theme.GOLD_BRIGHT if owner >= 0 else theme.BORDER_IRON, pts, 2)


def draw_text_shadow(
    surface: pygame.Surface,
    text: str,
    font: pygame.font.Font,
    pos: tuple[int, int],
    color: tuple[int, int, int] = theme.TEXT,
    *,
    center: bool = False,
    midright: bool = False,
) -> pygame.Rect:
    """Renderiza texto con sombra de 1 px para máxima legibilidad sobre fondos."""
    rendered = font.render(text, True, color)
    shadow = font.render(text, True, (8, 6, 6))
    if center:
        rect = rendered.get_rect(center=pos)
    elif midright:
        rect = rendered.get_rect(midright=pos)
    else:
        rect = rendered.get_rect(topleft=pos)
    surface.blit(shadow, (rect.x + 1, rect.y + 1))
    surface.blit(rendered, rect)
    return rect
