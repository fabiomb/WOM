"""Generador procedural de efectos de sonido (SFX) Dark Fantasy en WAV.

Usa solo la biblioteca estándar (`wave`, `math`, `struct`, `random`) para
sintetizar efectos cortos, nítidos y agradables (16-bit mono, 22050 Hz, sin
clipping) en `data/assets/audio/`:

- `ui_click.wav`   (~0.05 s): clic metálico forjado y seco
- `ui_select.wav`  (~0.10 s): sutil campanilla de acero al elegir un ejército
- `ui_order.wav`   (~0.12 s): roce de pergamino/pluma + toque suave al trazar ruta
- `turn_horn.wav`  (~0.55 s): cuerno medieval resonante en quinta con envolvente suave
- `capture.wav`    (~0.48 s): fanfarria breve de bronce/campana + destello de acero
- `clash_steel.wav`(~0.24 s): choque metálico de espadas con transiente y resonancia
"""

from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

SAMPLE_RATE = 22050
OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "assets" / "audio"


def _lowpass(samples: list[float], cutoff_hz: float) -> list[float]:
    """Filtro pasa-bajos RC de un polo para suavizar frecuencias ásperas."""
    rc = 1.0 / (math.tau * max(20.0, cutoff_hz))
    dt = 1.0 / SAMPLE_RATE
    alpha = dt / (rc + dt)
    out: list[float] = []
    prev = 0.0
    for s in samples:
        prev += alpha * (s - prev)
        out.append(prev)
    return out


def _highpass(samples: list[float], cutoff_hz: float) -> list[float]:
    """Filtro pasa-altos RC de un polo para limpiar graves fangosos."""
    rc = 1.0 / (math.tau * max(20.0, cutoff_hz))
    dt = 1.0 / SAMPLE_RATE
    alpha = rc / (rc + dt)
    out: list[float] = []
    prev_out = 0.0
    prev_in = 0.0
    for s in samples:
        prev_out = alpha * (prev_out + s - prev_in)
        prev_in = s
        out.append(prev_out)
    return out


def _apply_edge_fades(
    samples: list[float],
    fade_in_s: float = 0.003,
    fade_out_s: float = 0.008,
) -> list[float]:
    """Evita clics digitales al comienzo y al final de cada muestra."""
    n = len(samples)
    fi = min(n, max(1, int(fade_in_s * SAMPLE_RATE)))
    fo = min(n, max(1, int(fade_out_s * SAMPLE_RATE)))
    out = list(samples)
    for i in range(fi):
        out[i] *= i / fi
    for i in range(fo):
        out[n - 1 - i] *= i / fo
    return out


def _normalize(samples: list[float], peak: float = 0.65) -> list[float]:
    """Normaliza al pico deseado (moderado, sin recorte)."""
    max_abs = max((abs(s) for s in samples), default=0.0)
    if max_abs <= 1e-9:
        return samples
    gain = peak / max_abs
    return [max(-0.98, min(0.98, s * gain)) for s in samples]


def _write_wav(path: Path, samples: list[float]) -> None:
    """Guarda muestras en [-1, 1] como WAV PCM 16-bit mono a 22050 Hz."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = bytearray()
    for s in samples:
        clamped = max(-1.0, min(1.0, s))
        pcm.extend(struct.pack("<h", int(round(clamped * 32767))))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(pcm))


def gen_ui_click() -> list[float]:
    """Clic metálico forjado y seco (~0.05 s)."""
    dur = 0.05
    n = int(dur * SAMPLE_RATE)
    rng = random.Random(101)
    samples = [0.0] * n
    for i in range(n):
        t = i / SAMPLE_RATE
        # Golpe breve grave-medio que baja de tono rápido
        freq_body = 270.0 * math.exp(-t * 28.0) + 120.0
        body = math.sin(math.tau * freq_body * t) * math.exp(-t * 95.0) * 0.55
        # Armónicos metálicos cortos de hierro forjado
        metal = (
            math.sin(math.tau * 1420.0 * t) * 0.35
            + math.sin(math.tau * 2890.0 * t) * 0.22
            + math.sin(math.tau * 4310.0 * t) * 0.10
        ) * math.exp(-t * 115.0)
        # Micro-transiente de impacto
        click = rng.uniform(-1.0, 1.0) * math.exp(-t * 260.0) * 0.35
        samples[i] = body + metal + click
    samples = _lowpass(samples, 4800.0)
    samples = _apply_edge_fades(samples, 0.0015, 0.006)
    return _normalize(samples, peak=0.58)


def gen_ui_select() -> list[float]:
    """Sutil campanilla de acero al seleccionar un ejército (~0.10 s)."""
    dur = 0.10
    n = int(dur * SAMPLE_RATE)
    rng = random.Random(202)
    samples = [0.0] * n
    for i in range(n):
        t = i / SAMPLE_RATE
        # Quinta metálica limpia (E5 + B5) con brillo breve
        env1 = (1.0 - math.exp(-t * 320.0)) * math.exp(-t * 28.0)
        env2 = (1.0 - math.exp(-t * 320.0)) * math.exp(-t * 38.0)
        env3 = math.exp(-t * 58.0)
        tone = (
            math.sin(math.tau * 659.25 * t) * env1 * 0.60
            + math.sin(math.tau * 987.77 * t) * env2 * 0.42
            + math.sin(math.tau * 1975.53 * t) * env3 * 0.16
            + math.sin(math.tau * 2637.0 * t) * math.exp(-t * 72.0) * 0.07
        )
        # Suave roce de hoja al inicio
        shimmer = rng.uniform(-1.0, 1.0) * math.exp(-t * 180.0) * 0.10
        samples[i] = tone + shimmer
    samples = _lowpass(samples, 4600.0)
    samples = _apply_edge_fades(samples, 0.0025, 0.012)
    return _normalize(samples, peak=0.56)


def gen_ui_order() -> list[float]:
    """Roce de pergamino/pluma + ligero toque al confirmar/trazar ruta (~0.12 s)."""
    dur = 0.12
    n = int(dur * SAMPLE_RATE)
    rng = random.Random(303)

    # Ruido filtrado con envolvente de trazo sobre pergamino
    raw_noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    brush = _highpass(_lowpass(raw_noise, 2600.0), 750.0)

    samples = [0.0] * n
    for i in range(n):
        t = i / SAMPLE_RATE
        # Envolvente suave de pincelada/pluma en los primeros 85 ms
        if t < 0.085:
            u = t / 0.085
            swoosh_env = math.sin(math.pi * u) ** 1.3
        else:
            swoosh_env = 0.0
        swoosh = brush[i] * swoosh_env * 0.72

        # Toque liviano de pluma/madera a los 70 ms
        tick = 0.0
        if t >= 0.068:
            dt_tick = t - 0.068
            tick = (
                math.sin(math.tau * 880.0 * dt_tick) * 0.55
                + math.sin(math.tau * 1760.0 * dt_tick) * 0.25
                + math.sin(math.tau * 390.0 * dt_tick) * 0.30
            ) * math.exp(-dt_tick * 90.0) * 0.55

        samples[i] = swoosh + tick

    samples = _lowpass(samples, 4200.0)
    samples = _apply_edge_fades(samples, 0.003, 0.010)
    return _normalize(samples, peak=0.56)


def gen_turn_horn() -> list[float]:
    """Cuerno de guerra medieval profundo en quinta con envolvente suave (~0.55 s)."""
    dur = 0.55
    n = int(dur * SAMPLE_RATE)
    samples = [0.0] * n
    phase_d2 = 0.0
    phase_d3 = 0.0
    phase_a3 = 0.0

    for i in range(n):
        t = i / SAMPLE_RATE
        # Ataque suave del cuerno (0.075 s) + caída cálida final (0.18 s)
        attack = min(1.0, t / 0.075) ** 1.4
        release = min(1.0, max(0.0, (dur - t) / 0.18)) ** 1.5
        env = attack * release

        # Sutil deslizamiento inicial de afinación y vibrato orgánico
        pitch_lift = 1.0 - 0.018 * math.exp(-t * 24.0)
        vib = 1.0 + 0.004 * math.sin(math.tau * 4.8 * t) * min(1.0, t / 0.15)
        mod = pitch_lift * vib

        f_d2 = 73.42 * mod
        f_d3 = 146.83 * mod
        f_a3 = 220.00 * mod

        phase_d2 += math.tau * f_d2 / SAMPLE_RATE
        phase_d3 += math.tau * f_d3 / SAMPLE_RATE
        phase_a3 += math.tau * f_a3 / SAMPLE_RATE

        # Timbre cálido de bronce (armónicos controlados)
        horn_root = (
            math.sin(phase_d3) * 0.62
            + math.sin(2.0 * phase_d3) * 0.36
            + math.sin(3.0 * phase_d3) * 0.20
            + math.sin(4.0 * phase_d3) * 0.09
        )
        horn_fifth = (
            math.sin(phase_a3) * 0.44
            + math.sin(2.0 * phase_a3) * 0.22
            + math.sin(3.0 * phase_a3) * 0.10
        )
        sub_bass = math.sin(phase_d2) * 0.34 + math.sin(2.0 * phase_d2) * 0.12

        # La quinta entra un instante después para sensación de coro/cuerno
        fifth_blend = min(1.0, max(0.0, (t - 0.04) / 0.09))
        samples[i] = (horn_root + sub_bass + horn_fifth * fifth_blend) * env

    samples = _lowpass(samples, 1150.0)
    samples = _highpass(samples, 55.0)
    samples = _apply_edge_fades(samples, 0.008, 0.025)
    return _normalize(samples, peak=0.68)


def gen_capture() -> list[float]:
    """Fanfarria breve de dos notas (bronce/campana) + brillo de acero (~0.48 s)."""
    dur = 0.48
    n = int(dur * SAMPLE_RATE)
    rng = random.Random(404)
    samples = [0.0] * n

    def _brass_bell(dt: float, freq: float, decay: float) -> float:
        if dt < 0.0:
            return 0.0
        att = min(1.0, dt / 0.012)
        env = att * math.exp(-dt * decay)
        return (
            math.sin(math.tau * freq * dt) * 0.58
            + math.sin(math.tau * freq * 2.0 * dt) * 0.28 * math.exp(-dt * 4.0)
            + math.sin(math.tau * freq * 3.0 * dt) * 0.14 * math.exp(-dt * 8.0)
            + math.sin(math.tau * freq * 4.02 * dt) * 0.07 * math.exp(-dt * 12.0)
        ) * env

    shimmer_noise = _highpass(_lowpass([rng.uniform(-1.0, 1.0) for _ in range(n)], 4800.0), 2200.0)

    for i in range(n):
        t = i / SAMPLE_RATE
        # Nota 1 (t=0.00): D4 + A4
        n1 = _brass_bell(t, 293.66, 7.5) * 0.65 + _brass_bell(t, 440.00, 8.5) * 0.35
        # Nota 2 (t=0.135): A4 + D5 + octava brillante
        t2 = t - 0.135
        n2 = (
            _brass_bell(t2, 440.00, 5.2) * 0.55
            + _brass_bell(t2, 587.33, 5.6) * 0.68
            + _brass_bell(t2, 1174.66, 9.5) * 0.18
        )
        # Leve destello de acero en la segunda nota
        shimmer = 0.0
        if t2 >= 0.0:
            shimmer = (
                shimmer_noise[i] * 0.16
                + math.sin(math.tau * 2940.0 * t2) * 0.08
            ) * math.exp(-t2 * 16.0)

        samples[i] = n1 + n2 + shimmer

    samples = _lowpass(samples, 3800.0)
    samples = _apply_edge_fades(samples, 0.004, 0.025)
    return _normalize(samples, peak=0.66)


def gen_clash_steel() -> list[float]:
    """Choque metálico nítido de espadas con ruido filtrado y resonancia (~0.24 s)."""
    dur = 0.24
    n = int(dur * SAMPLE_RATE)
    rng = random.Random(505)

    # Ruido metálico pasa-banda para el impacto inicial y el roce
    raw = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    impact_noise = _highpass(_lowpass(raw, 5200.0), 1100.0)

    # Modos inarmónicos de hoja de acero
    partials = (
        (1480.0, 0.32, 15.0),
        (2195.0, 0.28, 17.5),
        (3120.0, 0.22, 21.0),
        (4360.0, 0.15, 26.0),
        (5420.0, 0.09, 32.0),
    )

    samples = [0.0] * n
    for i in range(n):
        t = i / SAMPLE_RATE
        # Golpe seco de masa/empuñadura
        thud = math.sin(math.tau * (230.0 * math.exp(-t * 32.0) + 95.0) * t) * math.exp(-t * 75.0) * 0.42
        # Estallido inicial de impacto + breve roce secundario a los 38 ms
        noise_env = math.exp(-t * 85.0)
        if t >= 0.038:
            noise_env += 0.38 * math.exp(-(t - 0.038) * 65.0)
        noise = impact_noise[i] * noise_env * 0.72

        # Resonancia metálica de las hojas
        ring = 0.0
        for freq, amp, dec in partials:
            ring += math.sin(math.tau * freq * t) * amp * math.exp(-t * dec)
        if t >= 0.038:
            t2 = t - 0.038
            ring += (
                math.sin(math.tau * 2640.0 * t2) * 0.16
                + math.sin(math.tau * 3890.0 * t2) * 0.10
            ) * math.exp(-t2 * 24.0)

        samples[i] = thud + noise + ring * (1.0 - math.exp(-t * 450.0))

    samples = _lowpass(samples, 5800.0)
    samples = _highpass(samples, 110.0)
    samples = _apply_edge_fades(samples, 0.001, 0.018)
    return _normalize(samples, peak=0.68)


GENERATORS = {
    "ui_click.wav": gen_ui_click,
    "ui_select.wav": gen_ui_select,
    "ui_order.wav": gen_ui_order,
    "turn_horn.wav": gen_turn_horn,
    "capture.wav": gen_capture,
    "clash_steel.wav": gen_clash_steel,
}


def generate_all(out_dir: Path = OUT_DIR) -> list[Path]:
    """Genera todos los archivos WAV procedurales en `out_dir`."""
    created: list[Path] = []
    for filename, fn in GENERATORS.items():
        path = out_dir / filename
        _write_wav(path, fn())
        created.append(path)
    return created


def main() -> None:
    paths = generate_all()
    for p in paths:
        print(f"Generado: {p.name:16s} ({p.stat().st_size:6d} bytes)")


if __name__ == "__main__":
    main()
