"""Tests unitarios de `wom/core/hexgrid.py`: topología odd-r y geometría."""

from __future__ import annotations

import math

import pytest

from wom.core.hexgrid import (
    HEX_DIRS,
    OPPOSITE_AXES,
    OPPOSITE_DIR,
    SQRT3,
    are_adjacent,
    cube_to_offset,
    fit_hex_width,
    hex_direction,
    hex_disk,
    hex_distance,
    hex_height,
    hex_map_pixel_size,
    hex_neighbor,
    hex_neighbors,
    hex_opposite_pairs,
    hex_radius,
    hex_to_pixel,
    hex_vertices,
    hex_world_pos,
    offset_to_cube,
    pixel_to_hex,
    world_to_pixel,
)


def test_neighbors_even_and_odd_rows():
    # Fila par (y=2)
    assert hex_neighbors((3, 2)) == [
        (4, 2),  # e
        (3, 1),  # ne
        (2, 1),  # nw
        (2, 2),  # w
        (2, 3),  # sw
        (3, 3),  # se
    ]
    # Fila impar (y=3)
    assert hex_neighbors((3, 3)) == [
        (4, 3),  # e
        (4, 2),  # ne
        (3, 2),  # nw
        (2, 3),  # w
        (3, 4),  # sw
        (4, 4),  # se
    ]


def test_neighbor_and_direction_symmetry():
    for pos in ((0, 0), (1, 0), (0, 1), (4, 3), (-2, -3)):
        for d in HEX_DIRS:
            nb = hex_neighbor(pos, d)
            assert hex_direction(pos, nb) == d
            assert hex_direction(nb, pos) == OPPOSITE_DIR[d]
            assert are_adjacent(pos, nb)
            assert are_adjacent(nb, pos)
        assert hex_direction(pos, pos) is None
        assert hex_direction(pos, (pos[0] + 2, pos[1])) is None
        assert not are_adjacent(pos, pos)


def test_offset_cube_roundtrip():
    for row in range(-5, 6):
        for col in range(-5, 6):
            q, r, s = offset_to_cube((col, row))
            assert q + r + s == 0
            assert cube_to_offset(q, r) == (col, row)


def test_hex_distance_properties():
    origin = (3, 2)
    assert hex_distance(origin, origin) == 0
    for nb in hex_neighbors(origin):
        assert hex_distance(origin, nb) == 1
        assert hex_distance(nb, origin) == 1
    # Dos pasos en una dirección dan distancia 2
    for d in HEX_DIRS:
        two = hex_neighbor(hex_neighbor(origin, d), d)
        assert hex_distance(origin, two) == 2
        assert not are_adjacent(origin, two)
    # Desigualdad triangular en una muestra
    pts = [(0, 0), (4, 1), (2, 5), (7, 4), (1, 3)]
    for a in pts:
        for b in pts:
            assert hex_distance(a, b) == hex_distance(b, a)
            for c in pts:
                assert hex_distance(a, c) <= hex_distance(a, b) + hex_distance(b, c)


def test_hex_opposite_pairs():
    for pos in ((3, 2), (3, 3)):
        pairs = hex_opposite_pairs(pos)
        assert len(pairs) == len(OPPOSITE_AXES) == 3
        cx, cy = hex_world_pos(pos)
        for a, b in pairs:
            assert are_adjacent(pos, a) and are_adjacent(pos, b)
            assert hex_distance(a, b) == 2
            ax, ay = hex_world_pos(a)
            bx, by = hex_world_pos(b)
            assert (ax + bx) / 2.0 == pytest.approx(cx)
            assert (ay + by) / 2.0 == pytest.approx(cy)


def test_hex_disk():
    center = (4, 3)
    assert hex_disk(center, -1) == []
    assert hex_disk(center, 0) == [center]
    for radius, expected_count in ((1, 7), (2, 19), (3, 37)):
        disk = hex_disk(center, radius)
        assert len(disk) == expected_count
        assert len(set(disk)) == expected_count
        assert center in disk
        assert all(hex_distance(center, h) <= radius for h in disk)
        # Coincide exactamente con fuerza bruta en una caja suficientemente grande
        brute = {
            (x, y)
            for x in range(center[0] - radius - 2, center[0] + radius + 3)
            for y in range(center[1] - radius - 2, center[1] + radius + 3)
            if hex_distance(center, (x, y)) <= radius
        }
        assert set(disk) == brute


def test_hex_world_pos_unit_neighbor_distance_and_angles():
    expected_angles = {
        "e": 0.0,
        "ne": -60.0,
        "nw": -120.0,
        "w": 180.0,
        "sw": 120.0,
        "se": 60.0,
    }
    for pos in ((3, 2), (3, 3)):
        wx, wy = hex_world_pos(pos)
        for d in HEX_DIRS:
            nx, ny = hex_world_pos(hex_neighbor(pos, d))
            dx, dy = nx - wx, ny - wy
            assert math.hypot(dx, dy) == pytest.approx(1.0)
            angle_deg = math.degrees(math.atan2(dy, dx))
            # Normaliza -180 y +180 al mismo ángulo para "w"
            diff = (angle_deg - expected_angles[d] + 180.0) % 360.0 - 180.0
            assert diff == pytest.approx(0.0, abs=1e-9)


def test_hex_to_pixel_and_pixel_to_hex_roundtrip():
    origin = (37.5, 22.0)
    hex_w = 48.0
    radius = hex_radius(hex_w)
    apothem = hex_w / 2.0
    assert hex_height(hex_w) == pytest.approx(2.0 * radius)

    for row in range(8):
        for col in range(10):
            pos = (col, row)
            cx, cy = hex_to_pixel(pos, origin, hex_w)
            assert world_to_pixel(*hex_world_pos(pos), origin, hex_w) == (cx, cy)
            # Centro exacto
            assert pixel_to_hex(cx, cy, origin, hex_w) == pos
            # Puntos descentrados estrictamente dentro del hexágono:
            # 12 ángulos al 85% del apotema (siempre dentro del polígono)
            for k in range(12):
                ang = math.radians(30.0 * k)
                px = cx + 0.85 * apothem * math.cos(ang)
                py = cy + 0.85 * apothem * math.sin(ang)
                assert pixel_to_hex(px, py, origin, hex_w) == pos
            # Cerca de los 6 vértices (90% del circunradio)
            for vx, vy in hex_vertices(cx, cy, radius):
                px = cx + 0.90 * (vx - cx)
                py = cy + 0.90 * (vy - cy)
                assert pixel_to_hex(px, py, origin, hex_w) == pos


def test_hex_vertices_edges_match_hex_dirs():
    origin = (100.0, 50.0)
    hex_w = 60.0
    radius = hex_radius(hex_w)
    apothem = radius * SQRT3 / 2.0

    for pos in ((2, 2), (2, 3)):
        cx, cy = hex_to_pixel(pos, origin, hex_w)
        verts = hex_vertices(cx, cy, radius)
        assert len(verts) == 6
        for vx, vy in verts:
            assert math.hypot(vx - cx, vy - cy) == pytest.approx(radius)

        for i, direction in enumerate(HEX_DIRS):
            v0 = verts[i]
            v1 = verts[(i + 1) % 6]
            mx = (v0[0] + v1[0]) / 2.0
            my = (v0[1] + v1[1]) / 2.0
            # Vector desde el centro al punto medio de la arista i
            ex, ey = mx - cx, my - cy
            assert math.hypot(ex, ey) == pytest.approx(apothem)
            # Debe apuntar exactamente hacia el vecino en HEX_DIRS[i]
            nx, ny = hex_to_pixel(hex_neighbor(pos, direction), origin, hex_w)
            dx, dy = nx - cx, ny - cy
            dist = math.hypot(dx, dy)
            assert dist == pytest.approx(hex_w)
            cos_theta = (ex * dx + ey * dy) / (apothem * dist)
            assert cos_theta == pytest.approx(1.0)


def test_fit_hex_width_and_map_pixel_size():
    for area_w, area_h, w, h in (
        (1000, 700, 30, 20),
        (800, 600, 22, 15),
        (1280, 720, 44, 29),
        (500, 100, 10, 1),
    ):
        hw = fit_hex_width(area_w, area_h, w, h)
        assert hw >= 1
        pw, ph = hex_map_pixel_size(w, h, hw)
        assert pw <= area_w and ph <= area_h
        pw_next, ph_next = hex_map_pixel_size(w, h, hw + 1)
        assert pw_next > area_w or ph_next > area_h

    # Con height == 1 no hay desplazamiento de fila impar (+0.5)
    pw1, _ = hex_map_pixel_size(10, 1, 20.0)
    pw2, _ = hex_map_pixel_size(10, 2, 20.0)
    assert pw1 == pytest.approx(200.0)
    assert pw2 == pytest.approx(210.0)
