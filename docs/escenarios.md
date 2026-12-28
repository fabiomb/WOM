# Escenarios, editor de mapas y carga de mapa

Tres funciones que comparten un mismo artefacto portable: el contenedor
`.wom` (**formato v2** sobre grilla hexagonal `odd-r`, actualizado en el
overhaul *Warriors of Metal*). Diseñadas juntas para que crear, compartir y
jugar mapas y escenarios sea coherente.

## El contenedor `.wom`

Un `.wom` es un **ZIP** con:

- `scenario.json` — el documento (ver esquema v2 abajo).
- `image.png` — ilustración opcional del escenario (480×300 en el pack oficial).

Es un formato de *setup inicial*, **no un savegame**: guarda el mapa hexagonal,
los sitios, las tropas sembradas (incluida su postura inicial), los jugadores
(con su facción) y la metadata, pero **no** el estado vivo (RNG, turno, comida,
hexes explorados). Al cargarlo se arranca una partida nueva en turno 0
(`Game.from_setup`), con una seed de RNG aleatoria como cualquier partida nueva.

Mismo formato para dos usos, distinguidos por **tener título o no**:

- **Escenario** — `.wom` con título. Se muestra su intro (título, descripción,
  imagen) y se juega con la **IA, facciones, niebla de guerra y victoria** que
  trae adentro.
- **Mapa** — `.wom` sin título. Terreno + tropas para jugar como **partida
  nueva**, eligiendo IA, facciones, niebla de guerra y victoria en el menú
  ("Nueva partida → Origen del mapa: archivo").

### Esquema de `scenario.json` (formato v2)

```json
{
  "format_version": 2,
  "saved_at": "2026-12-28T12:00:00",
  "meta": {
    "title": "El Bosque de Sombras",
    "description": "La bruma envuelve el bosque ancestral…",
    "victory_mode": "flags",
    "ai_level": "medio",
    "author": "WOM Oficial",
    "has_image": true,
    "fog_of_war": true
  },
  "setup": {
    "world": { "...": "WorldMap.to_dict() — grilla hexagonal odd-r" },
    "armies": [
      {
        "owner": 1,
        "position": [16, 7],
        "composition": {"partisano": 25, "arquero": 10},
        "stance": "ambush"
      }
    ],
    "players": [
      {
        "id": 0,
        "name": "Jugador",
        "is_ai": false,
        "ai_level": null,
        "faction": "cazadores_sombra"
      },
      {
        "id": 1,
        "name": "Hijos del Pantano",
        "is_ai": true,
        "ai_level": "medio",
        "faction": "hijos_pantano"
      }
    ]
  }
}
```

Detalles clave del **formato v2** (`SCENARIO_FORMAT_VERSION = 2`):

- **`setup.world`**: `WorldMap.to_dict()` sobre grilla hexagonal **pointy-top
  odd-r**. Cada fila de `tiles` codifica los terrenos con un carácter:
  `p` (llanura), `f` (bosque), `l` (bosque ralo), `m` (montaña), `n` (colina),
  `s` (pantano), `w` (agua) y los **3 ejes de puente hexagonal**:
  - `h` — `BRIDGE_H` (Este–Oeste)
  - `d` — `BRIDGE_NE` (Noreste–Suroeste)
  - `u` — `BRIDGE_NW` (Noroeste–Sureste)
- **`meta.fog_of_war`**: booleano opcional (default `false`) que activa la
  Niebla de Guerra al lanzar el escenario.
- **`setup.players[].faction`**: identificador de facción en
  `data/config/factions.json` (`guardia_hierro`, `horda_carmesi`,
  `cazadores_sombra`, `hijos_pantano`, o `""` sin facción).
- **`setup.armies[].stance`**: postura inicial opcional (`"normal"`,
  `"entrench"`, `"forced_march"`, `"ambush"`; default `"normal"`), además de
  `owner`, `position`, `composition` y `xp`/`food` opcionales.
- Los archivos v1 (grilla cuadrada) se rechazan al cargar con un mensaje claro.

## Módulo de persistencia (`wom/persistence/scenario.py`)

Stdlib puro (`zipfile` + `json`): **no importa pygame** (verificado en el smoke
test). La imagen viaja como bytes crudos; la UI los convierte a Surface.

- `ScenarioDoc` — dataclass con `world`, `players`, `army_specs`, `title`,
  `description`, `victory_mode`, `ai_level`, `author`, `image_bytes`,
  `fog_of_war`. `is_scenario` ⇔ tiene título.
- `save_scenario(doc, name=None, directory=None) -> Path` — empaqueta el ZIP.
- `load_scenario(path) -> ScenarioDoc` — documento completo (con imagen).
- `scenario_info(path) -> dict` — resumen liviano para el menú (lee solo el
  JSON, sin extraer la imagen).
- `list_maps(directories=None) -> list[Path]` — `.wom` de las carpetas (default:
  distribuidos + usuario), más reciente primero.
- `build_game(doc, *, players=None, victory_mode=None) -> Game` — llama a
  `Game.from_setup`. Sin overrides = escenario completo (usa los jugadores y la
  victoria del `.wom`); con overrides = "Cargar mapa" (terreno+tropas del `.wom`
  pero jugadores/victoria del menú).

### Carpetas

- `data/scenarios/` (`BUNDLED_SCENARIOS_DIR`) — escenarios distribuidos con el
  juego (solo lectura; resuelve dentro del bundle de PyInstaller).
- `maps/` (`MAPS_DIR`) — lo que guarda el editor y comparte el usuario, junto al
  ejecutable (escribible, gitignored).

## Pack de escenarios oficiales (`tools/build_scenarios.py`)

El juego incluye **4 escenarios oficiales** empaquetados en `data/scenarios/`
(formato v2, con ilustración 480×300 generada en PNG, facciones y validación
automática de conectividad, ejes de puente, ausencia de pantanos huérfanos y
posturas válidas):

| Archivo | Título | Mapa | Jugadores y facciones | Victoria | Niebla |
| :--- | :--- | :---: | :--- | :---: | :---: |
| `01_paso_de_hierro.wom` | **El Paso de Hierro** | `24×16` | 2P: Guardia de Hierro vs Horda Carmesí (IA Medio) | Total | No |
| `02_bosque_de_sombras.wom` | **El Bosque de Sombras** | `26×18` | 2P: Cazadores del Bosque vs Hijos del Pantano (IA Medio) | Banderas | Sí |
| `03_asedio_de_la_ciudadela.wom` | **El Asedio de la Ciudadela** | `24×16` | 2P: Guardia de Hierro vs Horda Carmesí (IA Difícil) | Tiempo | No |
| `04_guerra_de_los_cuatro_clanes.wom` | **La Guerra de los Cuatro Clanes** | `32×22` | 4P FFA: los 4 clanes (3 IAs Medio) | Banderas | Sí |

Para regenerar y validar el pack completo de forma determinista:

```powershell
$env:PYTHONPATH='.' ; .venv\Scripts\python.exe tools\build_scenarios.py
```

## Editor de mapas hexagonal (`wom/ui/editor_screen.py`)

Pantalla con la misma forma que `GameScreen` y estética Dark Fantasy (`chrome.py`
+ `fonts.py`). Mantiene un `Game` interno como buffer de edición (mundo
hexagonal de pura pradera) y **reutiliza `MapRenderer`** para dibujar el lienzo
con el mismo aspecto que la partida. Tras pintar terreno llama
`MapRenderer.refresh_terrain()` para re-autotilar las costas de 6 bordes en vivo.

Paleta de la sidebar:

- **Terreno (8 herramientas en 2×4)** — pradera, bosque, bosque ralo, montaña,
  colina, pantano, agua y **Puente inteligente**. Al pintar un puente,
  `auto_bridge_terrain` elige automáticamente el eje (`BRIDGE_H`/`BRIDGE_NE`/
  `BRIDGE_NW`) según el agua y orillas vecinas; volver a clickear un puente
  existente cicla los 3 ejes (`next_bridge_terrain`).
- **Pincel 1 / 7 hexes** — alterna `brush_radius` entre `0` (un único hex) y `1`
  (disco de 7 hexes vía `hex_disk`) para pintar terreno y borrar áreas rápido.
- **Sitios y tropas** — fuerte, pueblo, ejército, borrador.
- **Selector de dueño** — Neutral / Jugador 1…Jugador 4 (`MAX_PLAYERS = 4`;
  al guardar, la cantidad de jugadores del `.wom` la determinan los dueños
  presentes en el mapa).
- **Menú y metadata** — Nuevo (tamaño preset → lienzo en blanco), **Datos del
  escenario** (edita título, descripción, modo de victoria, IA, **niebla de
  guerra** e imagen sin guardar todavía), Guardar, Guardar como…, Cargar
  (`ListModal` sobre `list_maps`), Generar aleatorio (confirma; `generate_map`),
  Volver al menú.

### Guardar / Guardar como (comportamiento de editor estándar)

El editor recuerda el archivo en edición (`current_path`) y su metadata
(`doc_meta` + `doc_image`):

- **Guardar** — si ya hay un archivo asociado, lo **sobreescribe** sin volver a
  pedir datos; si todavía no se guardó nunca, abre el formulario (como "Guardar
  como").
- **Guardar como…** — siempre abre el formulario (prellenado con la metadata
  actual) y crea un archivo nuevo, cuyo nombre deriva del título.
- **Cargar** un `.wom` pasa a editar ese archivo (el próximo "Guardar" lo pisa).
- **Nuevo** descarta el archivo asociado (documento sin guardar).

El sidebar muestra `Editando: <nombre>` (o `(sin guardar)`) para saber qué mapa
se está editando, y un aviso `Guardado: <archivo>.wom` al confirmar.

Clic izquierdo pinta/coloca (arrastre continuo para terreno y borrador); clic de
tropas sobre un ejército existente abre `TroopPicker` para editar su
composición. Rueda hace zoom y el botón del medio arrastra la vista (igual que
en la partida).

## Flujos del menú (`wom/ui/menu_screen.py` → `app.py`)

- **Escenarios** — lista `.wom` con título; al elegir uno, intro con
  texto+imagen y botón Jugar → `ScenarioChoice` → `scenario_game(choice)`.
- **Editor de mapas** — acción `"editor"` → `EditorScreen`.
- **Nueva partida → Origen del mapa: archivo** — modo `pick_map` lista todos los
  `.wom`; el elegido viaja en `NewGameChoice.map_path` y `new_game` lo usa como
  terreno+tropas con los jugadores/victoria del menú.

## Tests

- `tests/test_scenario.py` — roundtrip del `.wom`, `scenario_info`,
  `build_game`/`from_setup`, overrides, `list_maps`.
- `tests/test_editor.py` — operaciones de edición headless, guardar+recargar,
  `refresh_terrain`.
- `tests/test_ui_smoke.py` — `EditorScreen.draw`, flujo de Escenarios/intro y de
  origen-de-mapa en el menú.
