"""Carga, recorte hexagonal, spritesheets, retratos y escalado de data/assets/.

Si falta un archivo se genera un cuadrado de color como fallback, así la UI
nunca rompe por un asset ausente (correr tools/gen_placeholders.py los crea).

Sobre los tiles de terreno/agua se aplica el grading Dark Fantasy, se recortan
al hexágono pointy-top (`wom/core/hexgrid.py`) con un ligero overscan (+0.8 px)
para evitar costuras de 1 px entre celdas, y se hornean:
- variantes con espejo horizontal (`terrain_styles`, simétrico en hex pointy-top),
- 6 máscaras de degradado por lado (`hex_edge_masks`) para fundir terrenos secos,
- 6 overlays de costa oscura (`water_shore_overlays`) para ríos y lagos,
- los 3 puentes de madera (`BRIDGE_H`, `BRIDGE_NE`, `BRIDGE_NW`) en sus ejes
  exactos (`0°`, `-60°`, `+60°`).

Las animaciones de unidades priorizan spritesheets (`data/assets/sheets/` con
`<clase>.png` + `<clase>.json`) y degradan sin fricción a PNGs sueltos en
`UNIT_ANIMATIONS` si falta la hoja.
"""

from __future__ import annotations

import json
import math

import pygame

from wom.core.hexgrid import HEX_DIRS, SQRT3, hex_height, hex_radius, hex_vertices
from wom.core.worldmap import BRIDGE_TERRAINS, Terrain
from wom.paths import resource_root
from wom.ui import theme
from wom.ui.texture import FLIP_COMBOS

ASSETS_DIR = resource_root() / "data" / "assets"
SHEETS_DIR = ASSETS_DIR / "sheets"
PORTRAITS_DIR = ASSETS_DIR / "portraits"

UNIT_IDS = ("partisano", "soldado", "caballero", "arquero")
ICON_IDS = (
    "fort", "town", "flag", "flag_red", "flag_blue", "flag_green", "flag_yellow", "cross"
)
_FLAG_ICON_IDS = frozenset({"flag", "flag_red", "flag_blue", "flag_green", "flag_yellow"})
FALLBACK_COLOR = (200, 0, 200)

# Overscan del polígono de recorte para evitar rendijas de 1 px por redondeo.
_HEX_CLIP_OVERSCAN = 0.8
# Profundidad del degradado hacia adentro en las máscaras de borde (fracción de R).
_EDGE_FADE_FRAC = 0.28

# Ángulo en pantalla (+X derecha, +Y abajo) de cada eje de puente hexagonal.
_BRIDGE_ANGLES: dict[Terrain, float] = {
    Terrain.BRIDGE_H: 0.0,     # e - w
    Terrain.BRIDGE_NE: -60.0,  # ne - sw
    Terrain.BRIDGE_NW: 60.0,   # nw - se
}

# Sprites de animación por clase (subcarpetas de data/assets/) usados como
# fallback si falta el spritesheet en data/assets/sheets/.
UNIT_ANIMATIONS: dict[str, dict[str, list[str]]] = {
    "soldado": {
        "idle": ["soldado/soldado"],
        "walk": ["soldado/soldado-caminando-1", "soldado/soldado-caminando-2"],
        "attack": [
            "soldado/soldado-atacando-1",
            "soldado/soldado-atacando-2",
            "soldado/soldado-atacando-3",
        ],
        "death": ["soldado/soldado-muerto-1", "soldado/soldado-muerto-2"],
    },
    "caballero": {
        "idle": ["caballero/caballero"],
        "walk": ["caballero/caballero-caminando-1", "caballero/caballero-caminando-2"],
        "attack": [
            "caballero/caballero-atacando-1",
            "caballero/caballero-atacando-2",
            "caballero/caballero-atacando-3",
        ],
        "death": ["caballero/caballero-muerto-1", "caballero/caballero-muerto-2"],
    },
    "partisano": {
        "idle": ["partisano/partisano"],
        "walk": ["partisano/partisano-caminando-1", "partisano/partisano-caminando-2"],
        "attack": [
            "partisano/partisano-atacando-1",
            "partisano/partisano-atacando-2",
            "partisano/partisano-atacando-3",
        ],
        "death": ["partisano/partisano-muerto-1", "partisano/partisano-muerto-2"],
    },
    "arquero": {
        "idle": ["arquero/arquero"],
        "walk": ["arquero/arquero-caminando-1", "arquero/arquero-caminando-2"],
        "attack": [
            "arquero/arquero-atacando-1",
            "arquero/arquero-atacando-2",
            "arquero/arquero-atacando-3",
        ],
        "death": ["arquero/arquero-muerto-1", "arquero/arquero-muerto-2"],
    },
}


class Assets:
    """Sprites escalados al ancho hexagonal `tile_size` (= `hex_w`) en pantalla."""

    def __init__(self, tile_size: int):
        self.tile_size = tile_size
        self.hex_radius = hex_radius(tile_size)
        self.hex_surf_w = max(4, math.ceil(tile_size) + 2)
        self.hex_surf_h = max(4, math.ceil(hex_height(tile_size)) + 2)
        unit_size = max(10, int(tile_size * 0.80))
        self.unit_size = unit_size  # tamaño de los sprites de unidad (para animar)
        icon_size = max(10, int(tile_size * 0.94))
        flag_size = max(12, int(tile_size * 0.48))
        cross_size = max(10, int(tile_size * 0.72))

        hex_mask = _build_hex_mask(
            self.hex_surf_w, self.hex_surf_h, self.hex_radius + _HEX_CLIP_OVERSCAN
        )

        # Terrenos opacos (incluida agua): escalados con smoothscale al bounding
        # box del hex, con grading Dark Fantasy y recorte hexagonal.
        self.terrain: dict[Terrain, pygame.Surface] = {}
        self.terrain_styles: dict[Terrain, list[pygame.Surface]] = {}
        plains_aged: pygame.Surface | None = None
        for t in Terrain:
            if t in BRIDGE_TERRAINS:
                bridge = _make_hex_bridge(
                    self.hex_surf_w, self.hex_surf_h, tile_size, _BRIDGE_ANGLES[t]
                )
                self.terrain[t] = bridge
                self.terrain_styles[t] = [bridge]
                continue
            raw = _load_rect(t.value, self.hex_surf_w, self.hex_surf_h, smooth=True)
            aged = _age(raw)
            if t is Terrain.PLAINS:
                plains_aged = aged
            clipped = _clip_hex(aged, hex_mask)
            self.terrain[t] = clipped
            self.terrain_styles[t] = _style_variants(clipped)

        # 6 máscaras de degradado por arista (para bordes entre terrenos secos
        # y costas de agua), recortadas al hexágono.
        self.hex_edge_masks: dict[str, pygame.Surface] = {
            side: _build_hex_edge_mask(
                self.hex_surf_w, self.hex_surf_h, self.hex_radius, hex_mask, i
            )
            for i, side in enumerate(HEX_DIRS)
        }
        # 6 overlays de costa del agua: textura terrosa oscura a partir de la
        # pradera, enmascarada por lado + ribete piedra oscura/espuma sutil.
        shore_base = _make_shore_base(
            plains_aged
            if plains_aged is not None
            else _age(
                _load_rect(
                    Terrain.PLAINS.value, self.hex_surf_w, self.hex_surf_h, smooth=True
                )
            )
        )
        self.water_shore_overlays: dict[str, pygame.Surface] = {
            side: _build_water_shore_overlay(
                shore_base,
                self.hex_edge_masks[side],
                hex_mask,
                self.hex_radius,
                i,
            )
            for i, side in enumerate(HEX_DIRS)
        }

        self.units = {u: _load(u, unit_size, smooth=True) for u in UNIT_IDS}
        self.icons: dict[str, pygame.Surface] = {}
        for icon_id in ICON_IDS:
            if icon_id in _FLAG_ICON_IDS:
                sz = flag_size
            elif icon_id == "cross":
                sz = cross_size
            else:
                sz = icon_size
            self.icons[icon_id] = _load(icon_id, sz, smooth=True)


def _sepia_color(strength: float) -> tuple[int, int, int]:
    """Color de multiply = lerp(blanco, SEPIA_TINT, strength)."""
    return tuple(int(255 + (c - 255) * strength) for c in theme.SEPIA_TINT)


def _age(surface: pygame.Surface) -> pygame.Surface:
    """Aplica el grading atmosférico a un tile opaco (desaturación + tinte).

    Se hornea una vez por tamaño de zoom (sin costo por frame). Trabaja sobre
    una copia opaca (`convert`) para poder mezclar el gris con `set_alpha`.
    """
    out = surface.convert() if pygame.display.get_surface() else surface.copy()
    desat = theme.SEPIA_DESAT
    if desat > 0:
        gray = pygame.transform.grayscale(out)
        gray.set_alpha(int(255 * desat))
        out.blit(gray, (0, 0))
    if theme.SEPIA_STRENGTH > 0:
        out.fill(_sepia_color(theme.SEPIA_STRENGTH), special_flags=pygame.BLEND_RGB_MULT)
    return out


def _tint(surface: pygame.Surface) -> pygame.Surface:
    """Aplica tinte atmosférico a un sprite transparente preservando el alfa."""
    if theme.SEPIA_STRENGTH <= 0:
        return surface
    out = surface.copy()
    out.fill(
        (*_sepia_color(theme.SEPIA_STRENGTH), 255),
        special_flags=pygame.BLEND_RGBA_MULT,
    )
    return out


def _adjust_brightness(surface: pygame.Surface, factor: float) -> pygame.Surface:
    """Oscurece (factor<1, multiply) o aclara (factor>1, add) un sprite."""
    if factor == 1.0:
        return surface
    out = surface.copy()
    if factor < 1.0:
        g = max(0, min(255, int(255 * factor)))
        out.fill((g, g, g, 255), special_flags=pygame.BLEND_RGBA_MULT)
    else:
        a = max(0, min(255, int(255 * (factor - 1.0))))
        out.fill((a, a, a, 0), special_flags=pygame.BLEND_RGBA_ADD)
    return out


def _style_variants(base: pygame.Surface) -> list[pygame.Surface]:
    """Hornea N variantes de un hex: cada una con su espejo horizontal (simétrico
    para hexes pointy-top) y un brillo levemente distinto."""
    count = max(1, theme.TILE_STYLE_VARIANTS)
    jitter = theme.TILE_BRIGHTNESS_JITTER
    if count == 1:
        factors = [1.0]
    else:
        factors = [
            1.0 - jitter + 2 * jitter * (i / (count - 1)) for i in range(count)
        ]
    variants = []
    for i in range(count):
        flip_x, flip_y = FLIP_COMBOS[i % len(FLIP_COMBOS)]
        surf = pygame.transform.flip(base, flip_x, flip_y)
        variants.append(_adjust_brightness(surf, factors[i]))
    return variants


def _build_hex_mask(surf_w: int, surf_h: int, radius: float) -> pygame.Surface:
    """Máscara alfa blanca con la forma del hexágono pointy-top centrado."""
    mask = pygame.Surface((surf_w, surf_h), pygame.SRCALPHA)
    verts = hex_vertices(surf_w / 2.0, surf_h / 2.0, radius)
    pygame.draw.polygon(mask, (255, 255, 255, 255), verts)
    return mask


def _clip_hex(surface: pygame.Surface, hex_mask: pygame.Surface) -> pygame.Surface:
    """Recorta `surface` a la silueta del hexágono (`SRCALPHA`)."""
    out = pygame.Surface(hex_mask.get_size(), pygame.SRCALPHA)
    out.blit(surface, (0, 0))
    out.blit(hex_mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    return out


def _build_hex_edge_mask(
    surf_w: int,
    surf_h: int,
    radius: float,
    hex_mask: pygame.Surface,
    side_idx: int,
) -> pygame.Surface:
    """Máscara alfa (RGBA) con degradado suave desde la arista `HEX_DIRS[side_idx]`
    hacia el interior del hex (~28% del radio), recortada al hexágono."""
    cx, cy = surf_w / 2.0, surf_h / 2.0
    ang = math.radians(-60.0 * side_idx)
    nx, ny = math.cos(ang), math.sin(ang)
    tx, ty = -ny, nx

    a_clip = (radius + _HEX_CLIP_OVERSCAN) * (SQRT3 / 2.0)
    depth = max(2.0, radius * _EDGE_FADE_FRAC)
    steps = max(4, int(math.ceil(depth * 1.5)))
    span = radius + 4.0

    surf = pygame.Surface((surf_w, surf_h), pygame.SRCALPHA)
    outer = a_clip + 3.0
    for k in range(steps - 1, -1, -1):
        frac = k / steps
        alpha = max(1, min(255, int(255 * ((1.0 - frac) ** 1.35))))
        inner = a_clip - depth * ((k + 1) / steps)
        quad = [
            (cx + nx * inner - tx * span, cy + ny * inner - ty * span),
            (cx + nx * inner + tx * span, cy + ny * inner + ty * span),
            (cx + nx * outer + tx * span, cy + ny * outer + ty * span),
            (cx + nx * outer - tx * span, cy + ny * outer - ty * span),
        ]
        pygame.draw.polygon(surf, (255, 255, 255, alpha), quad)

    surf.blit(hex_mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    return surf


def _make_shore_base(plains_aged: pygame.Surface) -> pygame.Surface:
    """Textura terrosa oscura de ribera a partir de la pradera Dark Fantasy,
    para fundir suavemente la costa con el agua azul acero profunda."""
    shore = plains_aged.copy()
    shore.fill((172, 158, 136), special_flags=pygame.BLEND_RGB_MULT)
    wash = pygame.Surface(shore.get_size(), pygame.SRCALPHA)
    wash.fill((40, 36, 30, 72))
    shore.blit(wash, (0, 0))
    return shore


def _build_water_shore_overlay(
    shore_base: pygame.Surface,
    edge_mask: pygame.Surface,
    hex_mask: pygame.Surface,
    radius: float,
    side_idx: int,
) -> pygame.Surface:
    """Overlay transparente de costa en una arista de agua: franja de tierra
    húmeda + ribete de piedra oscura y sutil bruma/espuma en el agua."""
    surf_w, surf_h = hex_mask.get_size()
    out = pygame.Surface((surf_w, surf_h), pygame.SRCALPHA)
    out.blit(shore_base, (0, 0))
    out.blit(edge_mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)

    cx, cy = surf_w / 2.0, surf_h / 2.0
    ang = math.radians(-60.0 * side_idx)
    nx, ny = math.cos(ang), math.sin(ang)
    tx, ty = -ny, nx
    a_clip = (radius + _HEX_CLIP_OVERSCAN) * (SQRT3 / 2.0)
    depth = max(2.0, radius * _EDGE_FADE_FRAC)
    rim_dist = a_clip - depth * 0.68
    foam_dist = a_clip - depth * 0.84
    span = radius + 4.0

    rim = pygame.Surface((surf_w, surf_h), pygame.SRCALPHA)
    p0 = (cx + nx * rim_dist - tx * span, cy + ny * rim_dist - ty * span)
    p1 = (cx + nx * rim_dist + tx * span, cy + ny * rim_dist + ty * span)
    pygame.draw.line(rim, (20, 24, 32, 130), p0, p1, max(1, round(radius * 0.065)))
    f0 = (cx + nx * foam_dist - tx * span, cy + ny * foam_dist - ty * span)
    f1 = (cx + nx * foam_dist + tx * span, cy + ny * foam_dist + ty * span)
    pygame.draw.line(rim, (158, 178, 198, 52), f0, f1, 1)
    rim.blit(hex_mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    out.blit(rim, (0, 0))
    return out


def _make_hex_bridge(
    surf_w: int, surf_h: int, tile_size: int, angle_deg: float
) -> pygame.Surface:
    """Puente de tablones de madera oscura (SRCALPHA) que cruza el hex de
    arista a arista opuesta según `angle_deg` (`0°`, `-60°`, `+60°`)."""
    surf = pygame.Surface((surf_w, surf_h), pygame.SRCALPHA)
    cx, cy = surf_w / 2.0, surf_h / 2.0
    rad = math.radians(angle_deg)
    ux, uy = math.cos(rad), math.sin(rad)
    vx, vy = -uy, ux

    half_len = tile_size * 0.5 + 1.0
    half_w = max(2.5, tile_size * 0.21)

    def _quad(length: float, width: float, ox: float = 0.0, oy: float = 0.0):
        bx, by = cx + ox, cy + oy
        return [
            (bx - ux * length - vx * width, by - uy * length - vy * width),
            (bx + ux * length - vx * width, by + uy * length - vy * width),
            (bx + ux * length + vx * width, by + uy * length + vy * width),
            (bx - ux * length + vx * width, by - uy * length + vy * width),
        ]

    # Sombra sobre el agua profunda.
    pygame.draw.polygon(
        surf, (10, 12, 16, 130), _quad(half_len, half_w + 1.5, ox=1.0, oy=2.0)
    )
    # Tablero de roble oscuro envejecido.
    pygame.draw.polygon(surf, (124, 88, 52, 255), _quad(half_len, half_w))
    pygame.draw.polygon(surf, (144, 106, 64, 255), _quad(half_len, half_w * 0.76))

    step = max(3.0, tile_size / 8.0)
    pos = -half_len + step * 0.5
    while pos < half_len - 1.0:
        p0 = (cx + ux * pos - vx * half_w, cy + uy * pos - vy * half_w)
        p1 = (cx + ux * pos + vx * half_w, cy + uy * pos + vy * half_w)
        pygame.draw.line(surf, (68, 46, 26, 235), p0, p1, 1)
        pos += step

    rail_w = max(2, round(tile_size * 0.065))
    for sign in (-1.0, 1.0):
        r0 = (cx - ux * half_len + vx * (sign * half_w), cy - uy * half_len + vy * (sign * half_w))
        r1 = (cx + ux * half_len + vx * (sign * half_w), cy + uy * half_len + vy * (sign * half_w))
        pygame.draw.line(surf, (56, 40, 24, 255), r0, r1, rail_w)

    return _tint(surf)


def _scale_rect(image: pygame.Surface, w: int, h: int, smooth: bool) -> pygame.Surface:
    """Escala a `(w, h)`. `smooth` usa smoothscale con caída a scale."""
    if smooth:
        try:
            return pygame.transform.smoothscale(image, (w, h))
        except (ValueError, pygame.error):
            pass
    return pygame.transform.scale(image, (w, h))


def _load_rect(name: str, w: int, h: int, *, smooth: bool = False) -> pygame.Surface:
    path = ASSETS_DIR / f"{name}.png"
    if path.exists():
        image = pygame.image.load(str(path))
        if pygame.display.get_surface() is not None:
            image = image.convert_alpha()
        return _scale_rect(image, w, h, smooth)
    surface = pygame.Surface((w, h))
    surface.fill(FALLBACK_COLOR)
    return surface


def _load(name: str, size: int, *, smooth: bool = False) -> pygame.Surface:
    return _load_rect(name, size, size, smooth=smooth)


# Caches de spritesheets, frames de animación y retratos.
_sheet_cache: dict[str, tuple[pygame.Surface, dict] | None] = {}
_frame_cache: dict[tuple[str, str, int, bool], list[pygame.Surface]] = {}
_portrait_cache: dict[tuple[str, int], pygame.Surface | None] = {}


def _load_sheet(class_id: str) -> tuple[pygame.Surface, dict] | None:
    """Carga y cachea `<class_id>.png` + `<class_id>.json` desde `SHEETS_DIR`.
    Devuelve None si falta alguno de los dos archivos o es inválido."""
    if class_id in _sheet_cache:
        return _sheet_cache[class_id]
    meta_path = SHEETS_DIR / f"{class_id}.json"
    img_path = SHEETS_DIR / f"{class_id}.png"
    if not meta_path.exists() or not img_path.exists():
        _sheet_cache[class_id] = None
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        sheet = pygame.image.load(str(img_path))
        if pygame.display.get_surface() is not None:
            sheet = sheet.convert_alpha()
        result = (sheet, meta)
    except (OSError, ValueError, pygame.error):
        result = None
    _sheet_cache[class_id] = result
    return result


def has_unit_animation(class_id: str) -> bool:
    """La clase tiene spritesheet o sprites sueltos de animación."""
    return _load_sheet(class_id) is not None or class_id in UNIT_ANIMATIONS


def unit_frame_count(class_id: str, state: str) -> int:
    """Cantidad de frames de un estado (sin escalarlos): para elegir una pose."""
    loaded = _load_sheet(class_id)
    if loaded is not None:
        _, meta = loaded
        indices = meta.get("states", {}).get(state)
        if indices:
            return len(indices)
    anim = UNIT_ANIMATIONS.get(class_id)
    return len(anim[state]) if anim is not None and state in anim else 0


def unit_frames(
    class_id: str, state: str, size: int, *, flip: bool = False
) -> list[pygame.Surface]:
    """Frames de un estado de animación (idle/walk/attack/death) escalados a
    `size`. Prioriza spritesheets (`data/assets/sheets/<class>.png`+`.json`) y
    degrada a PNGs sueltos de `UNIT_ANIMATIONS` si falta el sheet. Todo queda
    cacheado por `(clase, estado, tamaño, flip)`."""
    key = (class_id, state, size, flip)
    frames = _frame_cache.get(key)
    if frames is not None:
        return frames
    if flip:
        base = unit_frames(class_id, state, size, flip=False)
        frames = [pygame.transform.flip(f, True, False) for f in base]
        if frames:
            _frame_cache[key] = frames
        return frames

    loaded = _load_sheet(class_id)
    if loaded is not None:
        sheet, meta = loaded
        states = meta.get("states", {})
        if state in states:
            frame_size = int(meta.get("frame_size", 128))
            sw, sh = sheet.get_size()
            cols = max(1, sw // frame_size)
            sliced: list[pygame.Surface] = []
            for idx in states[state]:
                sx = (int(idx) % cols) * frame_size
                sy = (int(idx) // cols) * frame_size
                if sx + frame_size <= sw and sy + frame_size <= sh:
                    sub = sheet.subsurface(pygame.Rect(sx, sy, frame_size, frame_size)).copy()
                    sliced.append(_scale_rect(sub, size, size, smooth=True))
            if sliced:
                _frame_cache[key] = sliced
                return sliced

    anim = UNIT_ANIMATIONS.get(class_id)
    if anim is None or state not in anim:
        return []
    frames = [_load(name, size, smooth=True) for name in anim[state]]
    _frame_cache[key] = frames
    return frames


def load_portrait(class_id: str, size: int) -> pygame.Surface | None:
    """Carga y cachea el retrato `data/assets/portraits/<class_id>.png`
    escalado suavemente a `size`×`size`. Devuelve None si falta."""
    key = (class_id, size)
    if key in _portrait_cache:
        return _portrait_cache[key]
    path = PORTRAITS_DIR / f"{class_id}.png"
    if not path.exists():
        _portrait_cache[key] = None
        return None
    try:
        image = pygame.image.load(str(path))
        if pygame.display.get_surface() is not None:
            image = image.convert_alpha()
        scaled = _scale_rect(image, size, size, smooth=True)
    except pygame.error:
        scaled = None
    _portrait_cache[key] = scaled
    return scaled


def load_scaled(name: str, size: int) -> pygame.Surface:
    """Carga un sprite de data/assets/ escalado a `size`×`size`.

    Igual que el escalado interno de `Assets`, pero a un tamaño arbitrario:
    útil fuera del mapa (p. ej. HUD y ayuda de F1). Si el archivo falta
    devuelve un cuadrado de color (fallback).
    """
    return _load(name, size, smooth=True)


def load_image(name: str) -> pygame.Surface | None:
    """Carga un PNG de data/assets/ a su tamaño original, o None si falta.

    Útil para imágenes que no son sprites de tile (p. ej. la ilustración de
    victoria/derrota de la pantalla de fin de partida).
    """
    path = ASSETS_DIR / f"{name}.png"
    if not path.exists():
        return None
    image = pygame.image.load(str(path))
    if pygame.display.get_surface() is not None:
        image = image.convert_alpha()
    return image
