r"""Pipeline de optimización y empaquetado de assets de WOM (Warriors of Metal).

Tareas que automatiza con Pillow:
1. **Spritesheets de animación** (`data/assets/sheets/<clase>.png` + `.json`):
   recorta márgenes transparentes, alinea por los pies sobre cuadros de
   128×128 px y empaqueta los 4 estados (idle/walk/attack/death) de cada clase.
   Reduce ~40 MB de PNGs sueltos a ~1 MB y acelera la carga en pantalla.
2. **Estandartes heráldicos** (`flag*.png`) y **cruz de caídos** estilizados:
   reemplaza los placeholders diminutos de 200 bytes por banderines nítidos
   de 64×64 px con asta de hierro, sombreado de tela y ribete metálico.
3. **Instalación de arte generado** (terrenos 256×256, edificios con remoción
   limpia de fondo negro por flood-fill desde los bordes, y retratos 256×256
   en `data/assets/portraits/`).

Uso:
    $env:PYTHONPATH='D:\dev\WOM'
    .venv\Scripts\python.exe tools\build_assets.py
"""

from __future__ import annotations

import json
import math
from collections import deque
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "data" / "assets"
SHEETS_DIR = ASSETS_DIR / "sheets"
PORTRAITS_DIR = ASSETS_DIR / "portraits"

FRAME_SIZE = 128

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


def _normalize_frame(path: Path, size: int = FRAME_SIZE) -> Image.Image:
    """Recorta márgenes transparentes y encuadra el sprite alineado abajo."""
    img = Image.open(path).convert("RGBA")
    bbox = img.getbbox()
    if bbox is not None:
        img = img.crop(bbox)
    pad = max(4, size // 16)
    avail = size - 2 * pad
    scale = min(avail / max(1, img.width), avail / max(1, img.height))
    nw = max(1, round(img.width * scale))
    nh = max(1, round(img.height * scale))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    cell = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ox = (size - nw) // 2
    oy = size - pad - nh  # alineado por los pies
    cell.paste(resized, (ox, oy), resized)
    return cell


def build_spritesheets() -> None:
    """Empaqueta las animaciones de las 4 clases en data/assets/sheets/."""
    SHEETS_DIR.mkdir(parents=True, exist_ok=True)
    for class_id, states in UNIT_ANIMATIONS.items():
        frames: list[Image.Image] = []
        meta_states: dict[str, list[int]] = {}
        for state, names in states.items():
            indices: list[int] = []
            for name in names:
                src = ASSETS_DIR / f"{name}.png"
                if not src.exists():
                    continue
                indices.append(len(frames))
                frames.append(_normalize_frame(src, FRAME_SIZE))
            if indices:
                meta_states[state] = indices
        if not frames:
            continue
        sheet = Image.new("RGBA", (FRAME_SIZE * len(frames), FRAME_SIZE), (0, 0, 0, 0))
        for i, frame in enumerate(frames):
            sheet.paste(frame, (i * FRAME_SIZE, 0), frame)
        png_path = SHEETS_DIR / f"{class_id}.png"
        json_path = SHEETS_DIR / f"{class_id}.json"
        sheet.save(png_path, optimize=True)
        meta = {
            "frame_size": FRAME_SIZE,
            "count": len(frames),
            "states": meta_states,
        }
        json_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        print(f"[sheet] {class_id}: {len(frames)} frames -> {png_path.stat().st_size // 1024} KB")


def build_heraldic_flags() -> None:
    """Genera banderines heráldicos nítidos (64×64) con asta de hierro y borde
    dorado, reemplazando los placeholders planos de ~200 bytes."""
    palette = {
        "flag": ((120, 122, 128), (74, 76, 82), (176, 178, 184)),
        "flag_red": ((210, 48, 44), (132, 22, 22), (235, 196, 98)),
        "flag_blue": ((54, 114, 212), (26, 62, 134), (220, 200, 138)),
        "flag_green": ((48, 166, 84), (24, 96, 46), (226, 194, 108)),
        "flag_yellow": ((226, 176, 46), (144, 102, 18), (246, 224, 148)),
    }
    size = 64
    for name, (main, dark, trim) in palette.items():
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        # Sombra suave en la base del asta.
        d.ellipse((10, 52, 26, 60), fill=(0, 0, 0, 110))
        # Asta de hierro forjado + punta de lanza metálica.
        d.rectangle((15, 10, 19, 56), fill=(68, 70, 76, 255))
        d.line((16, 10, 16, 56), fill=(158, 162, 170, 255), width=1)
        d.polygon([(17, 3), (22, 11), (12, 11)], fill=(195, 200, 208, 255))
        # Pendón bifurcado (swallowtail) con pliegue sombreado.
        banner = [(19, 12), (56, 15), (46, 24), (56, 33), (19, 36)]
        lower = [(19, 24), (46, 24), (56, 33), (19, 36)]
        d.polygon(banner, fill=(*main, 255))
        d.polygon(lower, fill=(*dark, 255))
        # Ribete dorado/metálico y rombo central.
        d.line(banner + [banner[0]], fill=(*trim, 255), width=2)
        d.polygon([(31, 19), (37, 24), (31, 29), (25, 24)], fill=(*trim, 240))
        out = ASSETS_DIR / f"{name}.png"
        img.save(out, optimize=True)
        print(f"[flag]  {name}.png -> {out.stat().st_size} B")


def remove_black_bg_flood(src: Path, dest: Path, size: int = 256, threshold: int = 28) -> None:
    """Aísla un edificio pintado sobre fondo negro puro (#000) usando flood-fill
    desde los 4 bordes: las piedras oscuras del interior quedan intactas."""
    img = Image.open(src).convert("RGBA")
    w, h = img.size
    pix = img.load()
    visited = bytearray(w * h)
    q: deque[tuple[int, int]] = deque()

    def is_bg(r: int, g: int, b: int) -> bool:
        return r <= threshold and g <= threshold and b <= threshold

    for x in range(w):
        for y in (0, h - 1):
            r, g, b, _ = pix[x, y]
            if is_bg(r, g, b):
                visited[y * w + x] = 1
                q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            idx = y * w + x
            if not visited[idx]:
                r, g, b, _ = pix[x, y]
                if is_bg(r, g, b):
                    visited[idx] = 1
                    q.append((x, y))

    while q:
        cx, cy = q.popleft()
        pix[cx, cy] = (0, 0, 0, 0)
        for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
            if 0 <= nx < w and 0 <= ny < h:
                idx = ny * w + nx
                if not visited[idx]:
                    r, g, b, _ = pix[nx, ny]
                    if is_bg(r, g, b):
                        visited[idx] = 1
                        q.append((nx, ny))

    # Suavizar 1 paso el halo negro en el borde exterior.
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            r, g, b, a = pix[x, y]
            if a > 0 and max(r, g, b) < threshold + 22:
                if any(pix[x + dx, y + dy][3] == 0 for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                    lum = max(r, g, b)
                    na = int(255 * max(0.0, (lum - threshold) / 22.0))
                    pix[x, y] = (r, g, b, na)

    bbox = img.getbbox()
    if bbox is not None:
        img = img.crop(bbox)
    # Reencuadrar en cuadrado con margen de 6%.
    pad = max(6, size // 16)
    avail = size - 2 * pad
    scale = min(avail / max(1, img.width), avail / max(1, img.height))
    nw, nh = max(1, round(img.width * scale)), max(1, round(img.height * scale))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(resized, ((size - nw) // 2, (size - nh) // 2), resized)
    canvas.save(dest, optimize=True)
    print(f"[site]  {dest.name} -> {dest.stat().st_size // 1024} KB")


def install_terrain(src: Path, dest: Path, size: int = 256) -> None:
    """Escala una textura de terreno a 256×256 PNG optimizado."""
    img = Image.open(src).convert("RGB")
    img = img.resize((size, size), Image.Resampling.LANCZOS)
    img.save(dest, optimize=True)
    print(f"[tile]  {dest.name} -> {dest.stat().st_size // 1024} KB")


def derive_light_terrain(base_plains: Path, feature: Path, dest: Path, ratio: float = 0.48) -> None:
    """Deriva una variante liviana (forest-less / mountain-less) mezclando
    orgánicamente la textura de la feature sobre pradera con máscara suave."""
    p = Image.open(base_plains).convert("RGB").resize((256, 256), Image.Resampling.LANCZOS)
    f = Image.open(feature).convert("RGB").resize((256, 256), Image.Resampling.LANCZOS)
    # Máscara con grupos irregulares suaves para que se note menos denso.
    mask = Image.new("L", (256, 256), 0)
    d = ImageDraw.Draw(mask)
    blobs = [
        (52, 58, 44), (186, 62, 40), (124, 134, 48),
        (58, 192, 42), (194, 188, 44), (128, 34, 28),
    ]
    for bx, by, br in blobs:
        d.ellipse((bx - br, by - br, bx + br, by + br), fill=int(255 * min(1.0, ratio + 0.35)))
    mask = mask.filter(ImageFilter.GaussianBlur(radius=18))
    out = Image.composite(f, p, mask)
    out.save(dest, optimize=True)
    print(f"[light] {dest.name} -> {dest.stat().st_size // 1024} KB")


def install_portrait(src: Path, dest: Path, size: int = 256) -> None:
    """Instala un retrato cuadrado de clase en data/assets/portraits/."""
    PORTRAITS_DIR.mkdir(parents=True, exist_ok=True)
    img = Image.open(src).convert("RGB")
    side = min(img.width, img.height)
    left = (img.width - side) // 2
    top = (img.height - side) // 2
    img = img.crop((left, top, left + side, top + side))
    img = img.resize((size, size), Image.Resampling.LANCZOS)
    img.save(dest, optimize=True)
    print(f"[port]  {dest.name} -> {dest.stat().st_size // 1024} KB")


def main() -> None:
    build_spritesheets()
    build_heraldic_flags()


if __name__ == "__main__":
    main()
