"""Motor liviano de efectos visuales (VFX) y ambientación en Python puro.

Módulo sin pygame a propósito: maneja partículas, texto flotante, sacudón de
pantalla y ondas ambientales con matemática pura y determinista, reutilizable
tanto desde `MapRenderer` (mapa estratégico) como desde `BattleScreen`
(combate táctico) y 100 % testeable en modo headless.

Usa un `random.Random` propio de presentación que nunca toca `Game.rng`, así
el determinismo de la simulación y del multijugador en red permanece intacto.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass


MAX_PARTICLES = 320


@dataclass
class Particle:
    """Partícula visual genérica (polvo, chispas, humo, brasas o anillo)."""

    x: float
    y: float
    vx: float
    vy: float
    age: float = 0.0
    life: float = 0.6
    size: float = 3.0
    color: tuple[int, int, int] = (220, 200, 160)
    kind: str = "dust"  # "dust" | "spark" | "smoke" | "ember" | "ring"
    gravity: float = 0.0
    alpha_max: int = 210

    @property
    def alive(self) -> bool:
        return self.age < self.life

    @property
    def progress(self) -> float:
        if self.life <= 0.0:
            return 1.0
        return max(0.0, min(1.0, self.age / self.life))

    @property
    def alpha(self) -> int:
        """Opacidad con desvanecimiento suave hacia el final de la vida."""
        if not self.alive:
            return 0
        fade = (1.0 - self.progress) ** 1.5
        return max(0, min(255, int(round(self.alpha_max * fade))))


@dataclass
class FloatingText:
    """Texto flotante que asciende con desaceleración y se desvanece al final."""

    x: float
    y: float
    text: str
    color: tuple[int, int, int]
    age: float = 0.0
    life: float = 1.4
    rise_speed: float = 28.0
    bold: bool = True

    @property
    def alive(self) -> bool:
        return self.age < self.life

    @property
    def progress(self) -> float:
        if self.life <= 0.0:
            return 1.0
        return max(0.0, min(1.0, self.age / self.life))

    @property
    def alpha(self) -> int:
        """Mantiene opacidad plena el primer 55 % y luego se desvanece suave."""
        if not self.alive:
            return 0
        p = self.progress
        if p <= 0.55:
            return 255
        t = (p - 0.55) / 0.45
        fade = max(0.0, 1.0 - t)
        return max(0, min(255, int(round(255 * fade * fade))))

    @property
    def current_y(self) -> float:
        """Posición Y actual con subida desacelerada."""
        return self.y - self.age * self.rise_speed * (1.0 - 0.35 * self.progress)


@dataclass
class ScreenShake:
    """Sacudón de cámara amortiguado y determinista (sin RNG)."""

    amplitude: float = 0.0
    duration: float = 0.0
    elapsed: float = 0.0

    def trigger(self, amplitude: float, duration: float) -> None:
        """Dispara un sacudón, conservando el más intenso si ya hay uno activo."""
        if amplitude <= 0.0 or duration <= 0.0:
            return
        if self.duration > 0.0 and self.elapsed < self.duration:
            remaining_ratio = 1.0 - (self.elapsed / self.duration)
            current_effective = self.amplitude * remaining_ratio
            remaining_time = self.duration - self.elapsed
            if amplitude < current_effective:
                return
            if amplitude == current_effective and duration <= remaining_time:
                return
        self.amplitude = float(amplitude)
        self.duration = float(duration)
        self.elapsed = 0.0

    def update(self, dt: float) -> None:
        """Avanza el tiempo del sacudón y lo apaga al expirar."""
        if dt <= 0.0 or self.duration <= 0.0:
            return
        self.elapsed += dt
        if self.elapsed >= self.duration:
            self.amplitude = 0.0
            self.duration = 0.0
            self.elapsed = 0.0

    def offset(self) -> tuple[int, int]:
        """Desplazamiento `(dx, dy)` en píxeles; `(0, 0)` si terminó."""
        if self.duration <= 0.0 or self.elapsed >= self.duration or self.amplitude <= 0.0:
            return (0, 0)
        decay = (1.0 - self.elapsed / self.duration) ** 1.5
        amp = self.amplitude * decay
        t = self.elapsed
        ox = math.sin(t * 58.0 + 0.7) * amp
        oy = math.cos(t * 47.0 + 1.9) * amp * 0.85
        return (int(round(ox)), int(round(oy)))


class VfxSystem:
    """Contenedor de partículas, textos flotantes y sacudón de pantalla."""

    MAX_PARTICLES = MAX_PARTICLES

    def __init__(self, seed: int = 1337) -> None:
        self.particles: list[Particle] = []
        self.texts: list[FloatingText] = []
        self.shake: ScreenShake = ScreenShake()
        self.time: float = 0.0
        self.rng: random.Random = random.Random(seed)

    def _add_particle(self, particle: Particle) -> None:
        self.particles.append(particle)
        overflow = len(self.particles) - self.MAX_PARTICLES
        if overflow > 0:
            del self.particles[:overflow]

    def update(self, dt: float) -> None:
        """Actualiza partículas, textos flotantes y sacudón; purga expirados."""
        if dt <= 0.0:
            return
        self.time += dt

        alive_particles: list[Particle] = []
        for p in self.particles:
            p.x += p.vx * dt
            p.y += p.vy * dt
            p.vy += p.gravity * dt
            p.age += dt
            if p.alive:
                alive_particles.append(p)
        self.particles = alive_particles

        alive_texts: list[FloatingText] = []
        for txt in self.texts:
            txt.age += dt
            if txt.alive:
                alive_texts.append(txt)
        self.texts = alive_texts

        self.shake.update(dt)

    def clear(self) -> None:
        """Limpia todos los efectos activos y reinicia el sacudón."""
        self.particles.clear()
        self.texts.clear()
        self.shake = ScreenShake()

    # --- emisores ----------------------------------------------------------

    def emit_dust(
        self,
        x: float,
        y: float,
        count: int = 4,
        spread: float = 14.0,
    ) -> None:
        """Emite motas cálidas de polvo que se elevan suave al marchar."""
        palette = (
            (196, 174, 138),
            (178, 155, 118),
            (214, 194, 158),
        )
        for _ in range(max(0, count)):
            ox = self.rng.uniform(-spread * 0.5, spread * 0.5)
            oy = self.rng.uniform(-spread * 0.25, spread * 0.25)
            vx = self.rng.uniform(-spread * 0.8, spread * 0.8)
            vy = self.rng.uniform(-20.0, -7.0)
            self._add_particle(
                Particle(
                    x=x + ox,
                    y=y + oy,
                    vx=vx,
                    vy=vy,
                    life=self.rng.uniform(0.45, 0.78),
                    size=self.rng.uniform(2.5, 4.8),
                    color=self.rng.choice(palette),
                    kind="dust",
                    gravity=-3.0,
                    alpha_max=self.rng.randint(145, 185),
                )
            )

    def emit_clash_sparks(self, x: float, y: float, count: int = 14) -> None:
        """Chispas doradas/naranjas + anillo expansivo + sacudón de choque."""
        palette = (
            (255, 246, 212),
            (255, 210, 96),
            (245, 148, 56),
        )
        for _ in range(max(0, count)):
            angle = self.rng.uniform(0.0, math.tau)
            speed = self.rng.uniform(48.0, 132.0)
            self._add_particle(
                Particle(
                    x=x,
                    y=y,
                    vx=math.cos(angle) * speed,
                    vy=math.sin(angle) * speed - 18.0,
                    life=self.rng.uniform(0.28, 0.54),
                    size=self.rng.uniform(2.0, 3.6),
                    color=self.rng.choice(palette),
                    kind="spark",
                    gravity=130.0,
                    alpha_max=245,
                )
            )
        self._add_particle(
            Particle(
                x=x,
                y=y,
                vx=0.0,
                vy=0.0,
                life=0.38,
                size=6.0,
                color=(255, 224, 145),
                kind="ring",
                gravity=0.0,
                alpha_max=220,
            )
        )
        self.shake.trigger(5.5, 0.24)

    def emit_capture_burst(
        self,
        x: float,
        y: float,
        color: tuple[int, int, int],
        count: int = 18,
    ) -> None:
        """Brasas del color de la facción + oro + anillo celebratorio."""
        palette = (
            color,
            color,
            (245, 206, 102),
            (255, 234, 165),
        )
        for _ in range(max(0, count)):
            angle = self.rng.uniform(0.0, math.tau)
            speed = self.rng.uniform(28.0, 96.0)
            self._add_particle(
                Particle(
                    x=x,
                    y=y,
                    vx=math.cos(angle) * speed,
                    vy=math.sin(angle) * speed - 26.0,
                    life=self.rng.uniform(0.55, 1.05),
                    size=self.rng.uniform(2.4, 4.4),
                    color=self.rng.choice(palette),
                    kind="ember",
                    gravity=38.0,
                    alpha_max=235,
                )
            )
        self._add_particle(
            Particle(
                x=x,
                y=y,
                vx=0.0,
                vy=0.0,
                life=0.55,
                size=8.0,
                color=color,
                kind="ring",
                gravity=0.0,
                alpha_max=225,
            )
        )

    def emit_death_smoke(self, x: float, y: float, count: int = 14) -> None:
        """Humo carbón oscuro y brasas carmesí ascendiendo al caer una unidad."""
        n = max(0, count)
        if n == 0:
            return
        ember_count = max(1, n // 3) if n >= 3 else 0
        smoke_count = n - ember_count

        smoke_palette = (
            (46, 42, 40),
            (64, 58, 54),
            (34, 31, 30),
        )
        ember_palette = (
            (198, 48, 42),
            (228, 86, 46),
            (168, 32, 32),
        )

        for _ in range(smoke_count):
            self._add_particle(
                Particle(
                    x=x + self.rng.uniform(-8.0, 8.0),
                    y=y + self.rng.uniform(-5.0, 5.0),
                    vx=self.rng.uniform(-16.0, 16.0),
                    vy=self.rng.uniform(-32.0, -12.0),
                    life=self.rng.uniform(0.70, 1.25),
                    size=self.rng.uniform(4.5, 8.5),
                    color=self.rng.choice(smoke_palette),
                    kind="smoke",
                    gravity=-6.0,
                    alpha_max=self.rng.randint(165, 200),
                )
            )

        for _ in range(ember_count):
            self._add_particle(
                Particle(
                    x=x + self.rng.uniform(-6.0, 6.0),
                    y=y + self.rng.uniform(-4.0, 4.0),
                    vx=self.rng.uniform(-24.0, 24.0),
                    vy=self.rng.uniform(-48.0, -20.0),
                    life=self.rng.uniform(0.55, 0.95),
                    size=self.rng.uniform(2.0, 3.5),
                    color=self.rng.choice(ember_palette),
                    kind="ember",
                    gravity=14.0,
                    alpha_max=235,
                )
            )

    def emit_embers(self, x: float, y: float, count: int = 2) -> None:
        """Brasas suaves de antorcha/fragua elevándose (ideal para fuertes)."""
        palette = (
            (255, 186, 74),
            (242, 128, 44),
            (255, 222, 132),
        )
        for _ in range(max(0, count)):
            self._add_particle(
                Particle(
                    x=x + self.rng.uniform(-5.0, 5.0),
                    y=y + self.rng.uniform(-3.0, 3.0),
                    vx=self.rng.uniform(-10.0, 10.0),
                    vy=self.rng.uniform(-32.0, -14.0),
                    life=self.rng.uniform(0.60, 1.15),
                    size=self.rng.uniform(1.8, 3.2),
                    color=self.rng.choice(palette),
                    kind="ember",
                    gravity=-5.0,
                    alpha_max=215,
                )
            )

    def add_text(
        self,
        x: float,
        y: float,
        text: str,
        color: tuple[int, int, int],
        *,
        life: float = 1.45,
        rise_speed: float = 30.0,
        bold: bool = True,
    ) -> FloatingText:
        """Agrega un texto flotante sobre la posición indicada."""
        ft = FloatingText(
            x=x,
            y=y,
            text=text,
            color=color,
            life=life,
            rise_speed=rise_speed,
            bold=bold,
        )
        self.texts.append(ft)
        return ft


# --- ondas ambientales puras (sin asignaciones por tile) ------------------


def water_shimmer_phase(x: int, y: int, t: float) -> float:
    """Fase suave en [0.0, 1.0] para reflejos de agua por hexágono."""
    phase = t * 1.85 + x * 0.73 + y * 1.19
    wave = 0.5 + 0.5 * math.sin(phase) * math.cos(phase * 0.43 + x * 0.31 - y * 0.27)
    return max(0.0, min(1.0, wave))


def flag_wave_offset(x: int, y: int, t: float) -> tuple[float, float]:
    """Desplazamiento suave `(dx, dy)` en píxeles para ondeo de estandartes."""
    phase = t * 3.4 + x * 0.91 + y * 1.37
    dx = math.sin(phase) * 1.6 + math.sin(phase * 2.1) * 0.45
    dy = math.cos(phase * 1.35 + 0.5) * 0.8
    return (dx, dy)


def unit_idle_bob(seed: int, t: float) -> float:
    """Sutil vaivén de respiración en [0.0, 1.5] px para tropas quietas."""
    phase = t * 2.6 + seed * 1.6180339887
    return 0.75 * (1.0 + math.sin(phase))


def brazier_flicker(x: int, y: int, t: float) -> float:
    """Parpadeo cálido en [0.65, 1.0] para antorchas y braseros de fuertes."""
    h = x * 1.73 + y * 2.41
    v = (
        0.55 * math.sin(t * 7.3 + h)
        + 0.30 * math.sin(t * 13.7 + h * 1.7)
        + 0.15 * math.cos(t * 21.1 + h * 0.6)
    )
    norm = 0.5 * (v + 1.0)
    return 0.65 + 0.35 * max(0.0, min(1.0, norm))
