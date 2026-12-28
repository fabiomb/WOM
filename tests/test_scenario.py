"""Tests del contenedor `.wom`: roundtrip, info liviana, armado de partida y pack oficial."""

import pytest

from wom.ai.ai_player import AIPlayer
from wom.core.game import Player
from wom.core.hexgrid import hex_neighbor, hex_neighbors
from wom.core.mapgen import _is_fully_connected
from wom.core.victory import VictoryMode
from wom.core.worldmap import (
    BRIDGE_AXIS,
    BRIDGE_TERRAINS,
    Fort,
    Terrain,
    Town,
    WorldMap,
)
from wom.persistence.scenario import (
    BUNDLED_SCENARIOS_DIR,
    SCENARIO_FORMAT_VERSION,
    ScenarioDoc,
    build_game,
    list_maps,
    load_scenario,
    save_scenario,
    scenario_info,
)


def _world() -> WorldMap:
    tiles = [[Terrain.PLAINS] * 12 for _ in range(10)]
    tiles[3][4] = Terrain.WATER
    world = WorldMap(width=12, height=10, tiles=tiles)
    world.forts = [Fort((1, 1), owner=0), Fort((10, 8), owner=1)]
    world.towns = [Town((5, 5))]
    return world


def _doc(image: bytes | None = b"PNGDATA") -> ScenarioDoc:
    return ScenarioDoc(
        world=_world(),
        players=[
            Player(0, "Jugador"),
            Player(1, "Rival", is_ai=True, ai_level="dificil"),
        ],
        army_specs=[
            {"owner": 0, "position": [1, 1], "composition": {"soldado": 10}},
            {"owner": 1, "position": [10, 8], "composition": {"arquero": 8}},
        ],
        title="Batalla de prueba",
        description="Un escenario de test",
        victory_mode=VictoryMode.FLAGS,
        ai_level="dificil",
        image_bytes=image,
    )


def test_roundtrip(tmp_path):
    path = save_scenario(_doc(), directory=tmp_path)
    assert path.suffix == ".wom"
    loaded = load_scenario(path)
    original = _doc()
    assert loaded.world.to_dict() == original.world.to_dict()
    assert loaded.army_specs == original.army_specs
    assert loaded.title == "Batalla de prueba"
    assert loaded.victory_mode is VictoryMode.FLAGS
    assert loaded.ai_level == "dificil"
    assert loaded.players[1].ai_level == "dificil"
    assert loaded.image_bytes == b"PNGDATA"


def test_roundtrip_sin_imagen(tmp_path):
    path = save_scenario(_doc(image=None), directory=tmp_path)
    loaded = load_scenario(path)
    assert loaded.image_bytes is None


def test_scenario_info_no_extrae_imagen(tmp_path):
    path = save_scenario(_doc(), name="info", directory=tmp_path)
    info = scenario_info(path)
    assert info["title"] == "Batalla de prueba"
    assert info["has_image"] is True
    assert "image_bytes" not in info  # solo metadata liviana


def test_build_game_escenario_completo(tmp_path):
    game = build_game(_doc())
    assert game.turn == 0
    assert {a.position for a in game.armies} == {(1, 1), (10, 8)}
    assert game.army_at((1, 1)).owner == 0
    assert game.army_at((10, 8)).composition == {"arquero": 8}
    assert game.victory_mode is VictoryMode.FLAGS
    assert game.players[1].ai_level == "dificil"
    assert game.players[0].food == game.config["comida_inicial"]


def test_build_game_con_overrides(tmp_path):
    """'Cargar mapa': el menú impone jugadores y victoria; se reusa el mapa."""
    doc = _doc()
    players = [Player(0, "Humano"), Player(1, "AI (facil)", is_ai=True, ai_level="facil")]
    game = build_game(doc, players=players, victory_mode=VictoryMode.TOTAL)
    assert game.victory_mode is VictoryMode.TOTAL
    assert game.players[1].ai_level == "facil"
    assert {a.position for a in game.armies} == {(1, 1), (10, 8)}


def test_partida_jugable_tras_cargar(tmp_path):
    """La partida armada desde un `.wom` corre un turno sin romper."""
    game = build_game(_doc())
    result = game.run_turn([])
    assert game.turn == 1
    assert result is not None


def test_list_maps(tmp_path):
    save_scenario(_doc(), name="uno", directory=tmp_path)
    save_scenario(_doc(), name="dos", directory=tmp_path)
    maps = list_maps([tmp_path])
    assert {p.name for p in maps} == {"uno.wom", "dos.wom"}


def test_list_maps_carpeta_inexistente(tmp_path):
    assert list_maps([tmp_path / "no_existe"]) == []


def test_load_rechaza_version_incompatible(tmp_path, monkeypatch):
    import wom.persistence.scenario as scenario

    monkeypatch.setattr(scenario, "SCENARIO_FORMAT_VERSION", SCENARIO_FORMAT_VERSION + 1)
    path = save_scenario(_doc(), name="futuro", directory=tmp_path)
    monkeypatch.setattr(scenario, "SCENARIO_FORMAT_VERSION", SCENARIO_FORMAT_VERSION)
    with pytest.raises(ValueError, match="formato"):
        load_scenario(path)


def test_from_setup_preserva_postura():
    """`Game.from_setup` / `build_game` preserva la postura inicial en `army_specs`."""
    world = _world()
    world.tiles[4][6] = Terrain.FOREST
    doc = ScenarioDoc(
        world=world,
        players=[
            Player(0, "Jugador", faction="guardia_hierro"),
            Player(1, "Rival", is_ai=True, ai_level="medio", faction="hijos_pantano"),
        ],
        army_specs=[
            {"owner": 0, "position": [1, 1], "composition": {"soldado": 10}, "stance": "entrench"},
            {"owner": 1, "position": [6, 4], "composition": {"partisano": 12}, "stance": "ambush"},
            {"owner": 1, "position": [10, 8], "composition": {"arquero": 8}},
        ],
        title="Posturas iniciales",
    )
    game = build_game(doc)
    assert game.army_at((1, 1)).stance == "entrench"
    assert game.army_at((6, 4)).stance == "ambush"
    assert game.army_at((10, 8)).stance == "normal"


OFFICIAL_SCENARIOS = [
    (
        "01_paso_de_hierro.wom",
        "El Paso de Hierro",
        (24, 16),
        ["guardia_hierro", "horda_carmesi"],
        VictoryMode.TOTAL,
        False,
    ),
    (
        "02_bosque_de_sombras.wom",
        "El Bosque de Sombras",
        (26, 18),
        ["cazadores_sombra", "hijos_pantano"],
        VictoryMode.FLAGS,
        True,
    ),
    (
        "03_asedio_de_la_ciudadela.wom",
        "El Asedio de la Ciudadela",
        (24, 16),
        ["guardia_hierro", "horda_carmesi"],
        VictoryMode.TIME,
        False,
    ),
    (
        "04_guerra_de_los_cuatro_clanes.wom",
        "La Guerra de los Cuatro Clanes",
        (32, 22),
        ["guardia_hierro", "horda_carmesi", "cazadores_sombra", "hijos_pantano"],
        VictoryMode.FLAGS,
        True,
    ),
]


def test_pack_oficial_completo_presente():
    """Los 4 escenarios oficiales existen en `data/scenarios/` y son descubiertos por `list_maps`."""
    expected = {entry[0] for entry in OFFICIAL_SCENARIOS}
    found = {p.name for p in list_maps([BUNDLED_SCENARIOS_DIR])}
    assert expected <= found


@pytest.mark.parametrize(
    ("filename", "title", "dims", "factions", "victory_mode", "fog_of_war"),
    OFFICIAL_SCENARIOS,
)
def test_escenario_oficial_valido_y_conectado(
    filename, title, dims, factions, victory_mode, fog_of_war
):
    path = BUNDLED_SCENARIOS_DIR / filename
    assert path.exists(), f"Falta el escenario oficial {path}"

    info = scenario_info(path)
    assert info["title"] == title
    assert info["has_image"] is True
    assert info["fog_of_war"] is fog_of_war

    doc = load_scenario(path)
    assert doc.is_scenario
    assert doc.title == title
    assert doc.description.strip()
    assert doc.image_bytes is not None and doc.image_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    assert (doc.world.width, doc.world.height) == dims
    assert doc.victory_mode is victory_mode
    assert doc.fog_of_war is fog_of_war
    assert [p.faction for p in doc.players] == factions
    assert _is_fully_connected(doc.world)

    # Verificar que todo puente conecta tierra en ambos extremos y no hay pantanos huérfanos.
    world = doc.world
    for y in range(world.height):
        for x in range(world.width):
            pos = (x, y)
            tile = world.terrain_at(pos)
            if tile in BRIDGE_TERRAINS:
                for direction in BRIDGE_AXIS[tile]:
                    nb = hex_neighbor(pos, direction)
                    assert world.in_bounds(nb) and world.can_step(pos, nb)
                    cur = nb
                    while world.in_bounds(cur) and world.terrain_at(cur) is tile:
                        cur = hex_neighbor(cur, direction)
                    assert world.in_bounds(cur)
                    end_tile = world.terrain_at(cur)
                    assert end_tile is not Terrain.WATER and end_tile not in BRIDGE_TERRAINS
            elif tile is Terrain.MARSH:
                assert any(
                    world.in_bounds(nb) and world.terrain_at(nb) is Terrain.WATER
                    for nb in hex_neighbors(pos)
                ), f"pantano huérfano en {filename} {pos}"

    game = build_game(doc)
    assert game.turn == 0
    assert game.victory_mode is victory_mode
    assert game.fog_of_war is fog_of_war
    assert [p.faction for p in game.players] == factions
    if filename == "02_bosque_de_sombras.wom":
        assert any(a.owner == 1 and a.stance == "ambush" for a in game.armies)


@pytest.mark.parametrize("entry", OFFICIAL_SCENARIOS, ids=[e[0] for e in OFFICIAL_SCENARIOS])
def test_escenario_oficial_sobrevive_3_turnos_ia(entry):
    """Cada escenario oficial instancia y corre 3 turnos de IA sin errores."""
    filename = entry[0]
    doc = load_scenario(BUNDLED_SCENARIOS_DIR / filename)
    game = build_game(doc)
    ais = [AIPlayer(p.id, level=p.ai_level or "medio") for p in game.players]
    for _ in range(3):
        orders = []
        for ai in ais:
            orders.extend(ai.decide_orders(game))
        result = game.run_turn(orders)
        assert result is not None
        if result.is_over:
            break
    assert game.turn >= 1
    assert game.turn == 3 or result.is_over
