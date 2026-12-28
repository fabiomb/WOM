"""Constantes visuales de la UI: colores, tamaños, layout.

Paleta Dark Fantasy — Warriors of Metal: obsidiana, hierro forjado, bronce
envejecido, oro brillante y carmesí heráldico, manteniendo compatibilidad con
todas las constantes previas del proyecto.
"""

WINDOW_SIZE = (1920, 1080)
SIDEBAR_WIDTH = 480
TOPBAR_HEIGHT = 56
BOTTOMBAR_HEIGHT = 176
FPS = 60

PLAYER_COLORS = {
    0: (218, 56, 52),    # jugador 1: carmesí heráldico
    1: (66, 128, 224),   # jugador 2: azul acero
    2: (62, 184, 94),    # jugador 3: verde esmeralda
    3: (234, 188, 56),   # jugador 4: oro imperial
}
NEUTRAL_COLOR = (140, 140, 140)

BACKGROUND = (12, 13, 16)
SIDEBAR_BG = (18, 19, 24)
PANEL_BG = (16, 16, 21, 228)
PANEL_BG_SOLID = (20, 21, 27)
BORDER_IRON = (76, 80, 90)
BORDER_BRONZE = (162, 126, 70)
GOLD_BRIGHT = (242, 202, 92)
CRIMSON_BRIGHT = (206, 52, 46)
BAR_XP = (88, 164, 226)
BAR_FOOD = (204, 154, 58)
BAR_LOW = (208, 62, 54)
TEXT = (234, 228, 216)
TEXT_DIM = (156, 150, 140)

# --- estilo cartográfico Dark Fantasy del mapa ----------------------------
# Grading sutil que unifica los terrenos en atmósfera sombría sin lavar el
# color (lejos del sepia pálido).
SEPIA_TINT = (224, 204, 178)
SEPIA_STRENGTH = 0.10  # tinte cálido leve (0 = sin tinte)
SEPIA_DESAT = 0.08     # desaturación muy sutil (0 = color pleno)
# Contornos de tinta oscura sobre los límites de terreno (costas, bosques, montañas).
INK = (14, 12, 12)
INK_STRENGTH = 0.22
# Overlay de papel: grano sutil sobre el mapa (0..1).
PAPER_STRENGTH = 0.08
# Viñeta: oscurecimiento de los bordes del mapa.
VIGNETTE_STRENGTH = 0.62
# Variación por tile para romper la repetición (espejo horizontal).
TILE_STYLE_VARIANTS = 2
TILE_BRIGHTNESS_JITTER = 0

# Chrome cartográfico: rosa de los vientos y marco decorativo del mapa.
COMPASS_SIZE_FRAC = 0.13
MAP_FRAME = True

SELECTION = (246, 208, 76)
PATH_PENDING = (246, 208, 76)    # path nuevo del ejército seleccionado
PATH_OTHERS = (224, 218, 204)    # paths nuevos de otros ejércitos propios
PATH_ONGOING = (132, 128, 120)   # órdenes de turnos anteriores en curso
BUTTON_BG = (118, 82, 34)
BUTTON_BG_OVER = (152, 108, 44)
GAMEOVER_BG = (6, 6, 10, 205)

# Constantes heredadas de paneles tipo pergamino (mantenidas por compatibilidad
# con pantallas que aún las referencian).
PARCHMENT_BG = (224, 201, 154)
PARCHMENT_BG_DARK = (205, 180, 132)
PARCHMENT_BORDER = (120, 92, 52)
PARCHMENT_INK = (62, 40, 18)
PARCHMENT_INK_DIM = (108, 82, 50)
VICTORY_INK = (150, 92, 16)
DEFEAT_INK = (140, 38, 30)

SPAWN_HIGHLIGHT = (246, 208, 76)  # anillos que señalan el ejército inicial
CLASH_FLASH = (255, 200, 90)      # destello exterior del choque de batalla
CLASH_CORE = (255, 245, 210)      # núcleo del destello


FLAG_ICONS = {  # asset de bandera por dueño (gris si neutral / desconocido)
    0: "flag_red",
    1: "flag_blue",
    2: "flag_green",
    3: "flag_yellow",
}


def player_color(owner: int) -> tuple[int, int, int]:
    return PLAYER_COLORS.get(owner, NEUTRAL_COLOR)


def flag_icon(owner: int) -> str:
    """Nombre del asset de bandera según el dueño del sitio (gris si neutral)."""
    return FLAG_ICONS.get(owner, "flag")
