"""Tests del motor VFX puro (`wom.ui.vfx`) y de los SFX procedurales."""

from __future__ import annotations

import struct
import subprocess
import sys
import wave
from pathlib import Path

import pytest

from wom.ui.vfx import (
    MAX_PARTICLES,
    FloatingText,
    Particle,
    ScreenShake,
    VfxSystem,
    brazier_flicker,
    flag_wave_offset,
    unit_idle_bob,
    water_shimmer_phase,
)


def test_vfx_does_not_import_pygame():
    """`wom.ui.vfx` debe mantenerse 100 % libre de pygame (subproceso limpio)."""
    code = (
        "import sys; "
        "import wom.ui.vfx; "
        "sys.exit(1 if 'pygame' in sys.modules else 0)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"wom.ui.vfx importó pygame:\n{result.stderr}"


def test_particle_lifecycle_and_alpha():
    p = Particle(x=10.0, y=20.0, vx=5.0, vy=-10.0, life=1.0, alpha_max=200)
    assert p.alive is True
    assert p.progress == pytest.approx(0.0)
    assert p.alpha == 200

    p.age = 0.5
    assert p.alive is True
    assert p.progress == pytest.approx(0.5)
    mid_alpha = p.alpha
    assert 0 < mid_alpha < 200

    p.age = 0.9
    assert 0 < p.alpha < mid_alpha

    p.age = 1.0
    assert p.alive is False
    assert p.progress == pytest.approx(1.0)
    assert p.alpha == 0


def test_particle_motion_and_gravity():
    vfx = VfxSystem()
    p = Particle(x=0.0, y=100.0, vx=20.0, vy=-40.0, life=1.0, gravity=100.0)
    vfx.particles.append(p)

    vfx.update(0.25)
    assert p.x == pytest.approx(5.0)
    assert p.y == pytest.approx(90.0)
    assert p.vy == pytest.approx(-15.0)
    assert p.age == pytest.approx(0.25)

    vfx.update(0.8)
    assert vfx.particles == []  # purgada al expirar


def test_floating_text_eased_rise_and_fade():
    ft = FloatingText(x=50.0, y=100.0, text="-12", color=(230, 80, 70), life=1.0, rise_speed=40.0)
    assert ft.alive is True
    assert ft.alpha == 255
    assert ft.current_y == pytest.approx(100.0)

    # Primer 55 % mantiene opacidad plena
    ft.age = 0.50
    assert ft.alpha == 255
    expected_y = 100.0 - 0.50 * 40.0 * (1.0 - 0.35 * 0.50)
    assert ft.current_y == pytest.approx(expected_y)
    assert ft.current_y < 100.0

    # Desaceleración: el segundo tramo sube menos que el primero
    y_half = ft.current_y
    ft.age = 0.99
    assert 0 <= ft.alpha < 255
    first_half_rise = 100.0 - y_half
    second_half_rise = y_half - ft.current_y
    assert second_half_rise < first_half_rise

    ft.age = 1.0
    assert ft.alive is False
    assert ft.alpha == 0


def test_screen_shake_trigger_strongest_and_decay():
    shake = ScreenShake()
    assert shake.offset() == (0, 0)

    shake.trigger(8.0, 0.4)
    ox0, oy0 = shake.offset()
    assert (ox0, oy0) != (0, 0)

    # Un sacudón más débil no debe pisar al más fuerte activo
    shake.trigger(2.0, 0.2)
    assert shake.amplitude == pytest.approx(8.0)
    assert shake.duration == pytest.approx(0.4)

    # Un sacudón más fuerte sí reemplaza al activo
    shake.trigger(12.0, 0.3)
    assert shake.amplitude == pytest.approx(12.0)

    # Decae hasta (0, 0) al terminar
    shake.update(0.15)
    assert shake.elapsed == pytest.approx(0.15)
    shake.update(0.20)
    assert shake.offset() == (0, 0)
    assert shake.amplitude == 0.0


def test_vfx_emitters_and_clear():
    vfx = VfxSystem()

    vfx.emit_dust(10.0, 20.0, count=4)
    assert sum(1 for p in vfx.particles if p.kind == "dust") == 4

    vfx.emit_clash_sparks(50.0, 60.0, count=14)
    assert sum(1 for p in vfx.particles if p.kind == "spark") == 14
    assert sum(1 for p in vfx.particles if p.kind == "ring") == 1
    assert vfx.shake.amplitude == pytest.approx(5.5)
    assert vfx.shake.duration == pytest.approx(0.24)

    vfx.emit_capture_burst(80.0, 90.0, (200, 60, 60), count=18)
    assert sum(1 for p in vfx.particles if p.kind == "ember") == 18
    assert sum(1 for p in vfx.particles if p.kind == "ring") == 2

    vfx.emit_death_smoke(100.0, 110.0, count=14)
    assert sum(1 for p in vfx.particles if p.kind == "smoke") >= 8
    assert sum(1 for p in vfx.particles if p.kind == "ember") > 18

    vfx.emit_embers(120.0, 130.0, count=2)
    vfx.add_text(10.0, 10.0, "Capturado", (245, 206, 102))
    assert len(vfx.texts) == 1

    vfx.update(0.1)
    assert vfx.time == pytest.approx(0.1)

    vfx.clear()
    assert vfx.particles == []
    assert vfx.texts == []
    assert vfx.shake.offset() == (0, 0)


def test_vfx_respects_max_particles_cap():
    vfx = VfxSystem()
    for _ in range(40):
        vfx.emit_clash_sparks(0.0, 0.0, count=14)
    assert len(vfx.particles) == MAX_PARTICLES == 320


def test_vfx_presentation_rng_is_deterministic():
    a = VfxSystem()
    b = VfxSystem()
    a.emit_clash_sparks(100.0, 100.0, count=10)
    b.emit_clash_sparks(100.0, 100.0, count=10)
    assert [(p.vx, p.vy, p.color, p.life) for p in a.particles] == [
        (p.vx, p.vy, p.color, p.life) for p in b.particles
    ]


def test_ambient_wave_helpers_ranges():
    shimmer_vals = [water_shimmer_phase(x, y, t) for x in range(4) for y in range(4) for t in (0.0, 0.7, 2.3)]
    assert all(0.0 <= v <= 1.0 for v in shimmer_vals)
    assert max(shimmer_vals) > min(shimmer_vals)

    dx, dy = flag_wave_offset(3, 5, 1.2)
    assert isinstance(dx, float) and isinstance(dy, float)
    assert flag_wave_offset(3, 5, 1.2) != flag_wave_offset(3, 5, 2.0)

    bobs = [unit_idle_bob(seed, t) for seed in range(6) for t in (0.0, 0.5, 1.1, 2.4)]
    assert all(0.0 <= b <= 1.5 for b in bobs)
    assert max(bobs) > min(bobs)

    flickers = [brazier_flicker(x, y, t) for x in range(4) for y in range(4) for t in (0.0, 0.3, 0.9, 1.7)]
    assert all(0.65 <= f <= 1.0 for f in flickers)
    assert max(flickers) > min(flickers)


def test_generated_dark_fantasy_wavs_valid_and_registered():
    """Los 6 WAV procedurales existen, son 16-bit mono 22050 Hz y están en SOUND_EVENTS."""
    from wom.ui.sound import SOUND_EVENTS

    expected = ("ui_click", "ui_select", "ui_order", "turn_horn", "capture", "clash_steel")
    audio_dir = Path(__file__).resolve().parents[1] / "data" / "assets" / "audio"

    for event in expected:
        assert event in SOUND_EVENTS
        wav_path = audio_dir / f"{event}.wav"
        assert wav_path.exists(), f"Falta {wav_path}"
        size = wav_path.stat().st_size
        assert 1500 <= size <= 30000, f"{wav_path.name} tamaño inesperado: {size} bytes"

        with wave.open(str(wav_path), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getframerate() == 22050
            raw = wf.readframes(wf.getnframes())
            samples = struct.unpack(f"<{wf.getnframes()}h", raw)
            peak = max(abs(s) for s in samples)
            assert 4000 < peak < 32767, f"{wav_path.name} pico fuera de rango moderado: {peak}"
