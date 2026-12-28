"""Geometría y coordenadas de la grilla hexagonal (pointy-top, offset odd-r).

Convención del mapa en WOM:
- Hexágonos *pointy-top* (vértices arriba/abajo, lados planos a izquierda/derecha).
- Coordenadas offset ``odd-r`` como ``(col, row)``: las filas impares
  (``row & 1 == 1``) están desplazadas hacia la derecha medio ancho de hex
  (``+0.5 * hex_w``).
- Las 6 direcciones canónicas (`HEX_DIRS`) siguen orden antihorario en
  matemática / horario-inverso en pantalla (+Y hacia abajo) empezando por el
  Este: ``("e", "ne", "nw", "w", "sw", "se")``.

Módulo puro (solo ``math``): no importa pygame; lo comparten core, AI, LLM y UI
para garantizar que vecinos, distancias, píxeles y vértices usen exactamente
las mismas fórmulas.
"""

from __future__ import annotations

import math

Coord = tuple[int, int]  # (col, row) en coordenadas offset odd-r

SQRT3: float = math.sqrt(3.0)

HEX_DIRS: tuple[str, ...] = ("e", "ne", "nw", "w", "sw", "se")

OPPOSITE_DIR: dict[str, str] = {
    "e": "w",
    "w": "e",
    "ne": "sw",
    "sw": "ne",
    "nw": "se",
    "se": "nw",
}

OPPOSITE_AXES: tuple[tuple[str, str], ...] = (
    ("e", "w"),
    ("ne", "sw"),
    ("nw", "se"),
)

# Desplazamientos (dcol, drow) en odd-r según paridad de la fila (row & 1).
_ODD_R_DELTAS: tuple[dict[str, Coord], dict[str, Coord]] = (
    # Fila par (row % 2 == 0)
    {
        "e": (1, 0),
        "ne": (0, -1),
        "nw": (-1, -1),
        "w": (-1, 0),
        "sw": (-1, 1),
        "se": (0, 1),
    },
    # Fila impar (row % 2 == 1)
    {
        "e": (1, 0),
        "ne": (1, -1),
        "nw": (0, -1),
        "w": (-1, 0),
        "sw": (0, 1),
        "se": (1, 1),
    },
)

# Tabla inversa (dcol, drow) -> dirección, por paridad de fila origen.
_ODD_R_REVERSE: tuple[dict[Coord, str], dict[Coord, str]] = (
    {delta: name for name, delta in _ODD_R_DELTAS[0].items()},
    {delta: name for name, delta in _ODD_R_DELTAS[1].items()},
)

# Ángulos (en radianes) de los 6 vértices de un hex pointy-top en coordenadas
# de pantalla (+X derecha, +Y abajo): vértice i en 30° - 60°*i.
# Así, el lado (verts[i], verts[(i + 1) % 6]) mira exactamente hacia HEX_DIRS[i]:
#   i=0 (+30° a -30°)   -> "e"  (0°)
#   i=1 (-30° a -90°)   -> "ne" (-60°)
#   i=2 (-90° a -150°)  -> "nw" (-120°)
#   i=3 (-150° a +150°) -> "w"  (180°)
#   i=4 (+150° a +90°)  -> "sw" (+120°)
#   i=5 (+90° a +30°)   -> "se" (+60°)
_VERTEX_COS_SIN: tuple[tuple[float, float], ...] = tuple(
    (math.cos(math.radians(30.0 - 60.0 * i)), math.sin(math.radians(30.0 - 60.0 * i)))
    for i in range(6)
)


# --- topología discreta -----------------------------------------------------


def hex_neighbor(pos: Coord, direction: str) -> Coord:
    """Devuelve el hex vecino a `pos` en la dirección indicada (`HEX_DIRS`)."""
    col, row = pos
    dc, dr = _ODD_R_DELTAS[row & 1][direction]
    return (col + dc, row + dr)


def hex_neighbors(pos: Coord) -> list[Coord]:
    """Los 6 vecinos de `pos` en el orden canónico de `HEX_DIRS`."""
    col, row = pos
    deltas = _ODD_R_DELTAS[row & 1]
    return [(col + deltas[d][0], row + deltas[d][1]) for d in HEX_DIRS]


def hex_direction(origin: Coord, dest: Coord) -> str | None:
    """Nombre de la dirección de `origin` a `dest` si son adyacentes, o None."""
    ox, oy = origin
    dx, dy = dest[0] - ox, dest[1] - oy
    return _ODD_R_REVERSE[oy & 1].get((dx, dy))


def offset_to_cube(pos: Coord) -> tuple[int, int, int]:
    """Convierte coordenadas offset odd-r `(col, row)` a cúbicas `(q, r, s)`."""
    col, row = pos
    q = col - (row - (row & 1)) // 2
    r = row
    s = -q - r
    return (q, r, s)


def cube_to_offset(q: int, r: int) -> Coord:
    """Convierte coordenadas cúbicas/axiales `(q, r)` a offset odd-r `(col, row)`."""
    col = q + (r - (r & 1)) // 2
    return (col, r)


def hex_distance(a: Coord, b: Coord) -> int:
    """Distancia en pasos sobre la grilla hexagonal entre `a` y `b`."""
    aq, ar, as_ = offset_to_cube(a)
    bq, br, bs = offset_to_cube(b)
    return (abs(aq - bq) + abs(ar - br) + abs(as_ - bs)) // 2


def are_adjacent(a: Coord, b: Coord) -> bool:
    """True si `a` y `b` comparten un lado del hexágono."""
    return hex_distance(a, b) == 1


def hex_opposite_pairs(pos: Coord) -> list[tuple[Coord, Coord]]:
    """Los 3 pares de vecinos opuestos de `pos`: (E, O), (NE, SO), (NO, SE)."""
    return [
        (hex_neighbor(pos, d1), hex_neighbor(pos, d2))
        for d1, d2 in OPPOSITE_AXES
    ]


def hex_disk(center: Coord, radius: int) -> list[Coord]:
    """Todos los hexes con `hex_distance(center, h) <= radius` (incluye `center`).

    Devuelve lista vacía si `radius < 0`.
    """
    if radius < 0:
        return []
    cq, cr, _ = offset_to_cube(center)
    result: list[Coord] = []
    for dq in range(-radius, radius + 1):
        r_min = max(-radius, -dq - radius)
        r_max = min(radius, -dq + radius)
        for dr in range(r_min, r_max + 1):
            result.append(cube_to_offset(cq + dq, cr + dr))
    return result


# --- geometría continua (mundo y píxeles) -----------------------------------


def hex_world_pos(pos: Coord) -> tuple[float, float]:
    """Centro del hex en unidades de mundo (distancia entre vecinos = 1.0)."""
    col, row = pos
    wx = col + (0.5 if (row & 1) else 0.0)
    wy = row * (SQRT3 / 2.0)
    return (wx, wy)


def hex_radius(hex_w: float) -> float:
    """Circunradio R del hex pointy-top dado su ancho `hex_w`."""
    return hex_w / SQRT3


def hex_height(hex_w: float) -> float:
    """Altura total (vértice superior a inferior) dado su ancho `hex_w`."""
    return 2.0 * hex_w / SQRT3


def hex_map_pixel_size(width: int, height: int, hex_w: float) -> tuple[float, float]:
    """Ancho y alto en píxeles que ocupa un mapa `width x height` de ancho `hex_w`."""
    if width <= 0 or height <= 0:
        return (0.0, 0.0)
    pw = (width + (0.5 if height > 1 else 0.0)) * hex_w
    ph = (1.5 * height + 0.5) * (hex_w / SQRT3)
    return (pw, ph)


def fit_hex_width(area_w: float, area_h: float, width: int, height: int) -> int:
    """Mayor entero `hex_w >= 1` tal que el mapa entra en `(area_w, area_h)`."""
    if width <= 0 or height <= 0 or area_w <= 0 or area_h <= 0:
        return 1
    w_factor = width + (0.5 if height > 1 else 0.0)
    h_factor = (1.5 * height + 0.5) / SQRT3
    cand = max(1, int(math.floor(min(area_w / w_factor, area_h / h_factor))))
    while cand > 1:
        pw, ph = hex_map_pixel_size(width, height, cand)
        if pw <= area_w and ph <= area_h:
            break
        cand -= 1
    while True:
        pw, ph = hex_map_pixel_size(width, height, cand + 1)
        if pw <= area_w and ph <= area_h:
            cand += 1
        else:
            break
    return cand


def world_to_pixel(
    wx: float, wy: float, origin: tuple[float, float], hex_w: float
) -> tuple[float, float]:
    """Proyecta coordenadas continuas de mundo `(wx, wy)` a píxeles de pantalla."""
    px = origin[0] + (wx + 0.5) * hex_w
    py = origin[1] + (hex_w / SQRT3) + wy * hex_w
    return (px, py)


def hex_to_pixel(
    pos: Coord, origin: tuple[float, float], hex_w: float
) -> tuple[float, float]:
    """Centro en píxeles del hex `pos`."""
    wx, wy = hex_world_pos(pos)
    return world_to_pixel(wx, wy, origin, hex_w)


def pixel_to_hex(
    px: float, py: float, origin: tuple[float, float], hex_w: float
) -> Coord:
    """Hexágono `(col, row)` que contiene el píxel `(px, py)` (redondeo cúbico exacto)."""
    x_rel = (px - origin[0]) / hex_w - 0.5
    y_rel = (py - origin[1] - (hex_w / SQRT3)) / hex_w
    rf = y_rel * (2.0 / SQRT3)
    qf = x_rel - rf / 2.0
    sf = -qf - rf

    rq = round(qf)
    rr = round(rf)
    rs = round(sf)
    dq = abs(rq - qf)
    dr = abs(rr - rf)
    ds = abs(rs - sf)
    if dq > dr and dq > ds:
        rq = -rr - rs
    elif dr > ds:
        rr = -rq - rs
    else:
        rs = -rq - rr
    return cube_to_offset(rq, rr)


def hex_vertices(cx: float, cy: float, radius: float) -> list[tuple[float, float]]:
    """Los 6 vértices del hex pointy-top centrado en `(cx, cy)` con radio `radius`.

    El vértice ``i`` está en el ángulo ``30° - 60° * i`` (en pantalla, +Y abajo):
    0: +30° (inf-der), 1: -30° (sup-der), 2: -90° (arriba),
    3: -150° (sup-izq), 4: +150° (inf-izq), 5: +90° (abajo).
    Así, la arista entre ``verts[i]`` y ``verts[(i + 1) % 6]`` mira exactamente
    hacia ``HEX_DIRS[i]`` (``e``, ``ne``, ``nw``, ``w``, ``sw``, ``se``).
    """
    return [(cx + radius * c, cy + radius * s) for c, s in _VERTEX_COS_SIN]
