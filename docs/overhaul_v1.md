# WOM — Warriors of Metal · Documentación del Overhaul (Fases 1–6)

Referencia técnica y de diseño del overhaul completo de **WOM — Warriors of Metal** (v0.9, Fases 1 a 6). Documenta la transformación integral del juego desde el prototipo cuadrado inicial hasta su edición Dark Fantasy hexagonal, con mapa vivo, batalla táctica enriquecida, facciones, posturas, niebla de guerra, escenarios oficiales y atmósfera cinematográfica — preservando intacta la regla arquitectónica central: **`wom/core/` nunca importa `pygame`**.

---

## 1. Resumen ejecutivo

El overhaul reorganizó las tres capas del proyecto (`core/`, `ai/` + `net/`, `ui/` + `assets/`) en seis fases incrementales y verificadas con pruebas automatizadas:

- **Identidad Dark Fantasy unificada**: paleta obsidiana, hierro forjado, bronce envejecido y acentos dorados (`theme.py`), tipografías temáticas (`Cinzel` + `Alegreya Sans`), paneles metálicos reutilizables (`chrome.py`), retratos pintados al óleo de las 4 clases y spritesheets empaquetados (~410 KB).
- **Mapa hexagonal real (`odd-r pointy-top`)**: 6 direcciones, distancias exactas en coordenadas cúbicas, puentes de 3 ejes, autotiling de agua de 6 bordes, cámara/animación en espacio continuo y editor hexagonal con pincel de 1/7 hexes y puente inteligente.
- **HUD acoplado sin solapamiento**: barra superior de 56 px y consola inferior de mesa de guerra de 176 px (canvas lógico `1920×1080`), dejando el área central (`1920×848`) completamente libre para el mapa, con minimapa hexagonal enmarcado.
- **Mapa vivo y UX táctica**: predictor determinista de combate, marcadores de llegada por turno (`T1`, `T2`, …), micro-barras de composición, partículas/textos flotantes/sacudón de cámara a 60 FPS, transiciones de fundido y 6 SFX procedurales nuevos.
- **Combate táctico en tiempo real renovado**: obstáculos generados según el terreno, carga de caballería, flanqueo cuerpo a cuerpo, barra de moral visible, 3 habilidades de comandante (`Q`/`W`/`E`) también operadas por la IA y sincronizadas en red, render 2.5D con sombras de contacto y flechas parabólicas clavables.
- **Diferenciación estratégica y campaña inicial**: 4 facciones configurables (`factions.json`), 4 posturas de ejército (`1–4`), Niebla de Guerra opcional (`vision.py`), pack de 4 escenarios oficiales hexagonales (`.wom` v2) y atmósfera Dark Fantasy con brillo aditivo (`BLEND_RGB_ADD`) configurable desde Opciones → Video.

---

## 2. Desglose por fases

### Fase 1 — Motor Hexagonal y Editor Hex

El tablero migró por completo de grilla ortogonal de 4 vecinos a una grilla hexagonal **pointy-top** en coordenadas offset **odd-r** `(col, row)`.

- **Geometría compartida (`wom/core/hexgrid.py`)**: módulo puro (solo `math`, sin `pygame`) consumido por `core/`, `ai/`, `net/`, `llm_client.py` y `ui/`.
  - 6 direcciones canónicas `HEX_DIRS = ("e", "ne", "nw", "w", "sw", "se")` y 3 ejes opuestos (`OPPOSITE_AXES`).
  - Topología discreta: `hex_neighbor`, `hex_neighbors`, `hex_direction`, `offset_to_cube`, `cube_to_offset`, `hex_distance`, `are_adjacent`, `hex_opposite_pairs` y `hex_disk(center, radius)`.
  - Geometría continua: `hex_world_pos`, `hex_radius`, `hex_height`, `hex_map_pixel_size`, `fit_hex_width`, `hex_to_pixel`, `pixel_to_hex` y `hex_vertices`.
- **Puentes de 3 ejes (`wom/core/worldmap.py`)**: `Terrain.BRIDGE_H` (`'h'`, E–O), `Terrain.BRIDGE_NE` (`'d'`, NE–SO) y `Terrain.BRIDGE_NW` (`'u'`, NO–SE). Cada puente sigue siendo un túnel estricto en su eje (`WorldMap.can_step`), respetado por movimiento, Dijkstra, retiradas y conectividad del generador.
- **Pinning en 3 ejes (`wom/core/game.py`)**: `Game._is_pinned` usa `hex_opposite_pairs` — un ejército queda trabado si tiene enemigos en extremos opuestos de cualquiera de los 3 ejes (E/O, NE/SO o NO/SE).
- **IA hexagonal (`wom/ai/`)**: radios de amenaza, guarnición y coordinación recalculados con `hex_distance` y `hex_disk`.
- **Persistencia v2**: `SAVE_FORMAT_VERSION = 2` (`wom/persistence/savegame.py`) y `SCENARIO_FORMAT_VERSION = 2` (`wom/persistence/scenario.py`) rechazan archivos v1 cuadrados con mensaje claro y soportan los 3 códigos de puente (`h`/`d`/`u`).
- **Autotiling, cámara y animación**:
  - `wom/ui/tiling.py` calcula costas sobre los **6 bordes** del hexágono e incluye `auto_bridge_terrain` y `next_bridge_terrain`.
  - `wom/ui/camera.py` y `wom/ui/animation.py` interpolan desplazamientos y choques en espacio continuo hexagonal (`hex_world_pos`).
- **Editor hexagonal (`wom/ui/editor_screen.py`)**:
  - **Puente inteligente**: una sola herramienta "Puente" elige automáticamente el eje (`BRIDGE_H`/`BRIDGE_NE`/`BRIDGE_NW`) según el agua/orillas vecinas; volver a clickear el mismo hex cicla los 3 ejes.
  - **Pincel 1 / 7 hexes**: alterna `brush_radius = 0` (1 hex) y `brush_radius = 1` (disco de 7 hexes vía `hex_disk`) para pintar terreno y borrar con rapidez.

---

### Fase 2 — Arte Dark Fantasy, Tipografías, Spritesheets y HUD Acoplado

Rediseño completo de la identidad visual y del layout en pantalla para eliminar paneles flotantes sobre el tablero.

- **Tipografías temáticas (`data/fonts/` + `wom/ui/fonts.py`)**:
  - Fuentes Google Fonts (OFL) empaquetadas localmente: `Cinzel-Regular.ttf`, `Cinzel-Bold.ttf` (display medieval/metal para títulos, turnos y encabezados) y `AlegreyaSans-Regular.ttf`, `AlegreyaSans-Bold.ttf` (UI humanista de alta legibilidad).
  - Cargador cacheado `fonts.display(size, bold=...)` y `fonts.ui(size, bold=...)` con validación de cabecera TTF/OTF y degradación automática a fuentes de sistema si faltan archivos o si `pygame.font` se reinicializa en tests.
- **Paleta y componentes forjados (`wom/ui/theme.py` + `wom/ui/chrome.py`)**:
  - Paleta Dark Fantasy de obsidiana (`PANEL_BG`), hierro (`BORDER_IRON`), bronce (`BORDER_BRONZE`), oro (`GOLD_BRIGHT`) y 4 colores heráldicos de jugador.
  - Helpers reutilizables: `draw_panel` (doble marco hierro/bronce, luz cenital y remaches), `draw_button` (gradiente metálico, estados primario/peligro/hover/deshabilitado y *badge*), barras de estado, divisores ornamentales y escudos heráldicos.
- **Pipeline de assets (`tools/build_assets.py`)**:
  - Empaqueta los 4 estados de animación (`idle`, `walk`, `attack`, `death`) de cada clase en `data/assets/sheets/<clase>.png` + `.json` (cuadros normalizados de `128×128 px` alineados por los pies; total conjunto ~410 KB frente a decenas de MB en PNGs sueltos).
  - Genera/instala terrenos Dark Fantasy, fortaleza gótica, pueblo fortificado, estandartes heráldicos (`flag*.png` de `64×64 px`), cruz de caídos y los retratos al óleo (`256×256 px` en `data/assets/portraits/`).
- **Minimapa hexagonal (`wom/ui/minimap.py`)**: `HexMinimap` cachea la capa estática de terreno por firma del mapa, dibuja fuertes, pueblos, ejércitos, niebla de guerra y el rectángulo de viewport con zoom, y permite navegar haciendo clic.
- **HUD acoplado sin solapamiento (`wom/ui/hud.py`, canvas `1920×1080`)**:
  - **Barra superior (`56 px`, `y = 0..56`)**: título, turno actual, insignia de modo de victoria, tarjetas de jugadores/facciones con escudo heráldico y botones forjados (*Ayuda*, *Guardar*, *Menú*).
  - **Área central de mapa (`1920×848`, `y = 56..904`)**: 100 % despejada, sin superposición de paneles.
  - **Consola inferior de mesa de guerra (`176 px`, `y = 904..1080`)**, dividida en 3 secciones forjadas:
    1. *Selección contextual (izquierda)*: retrato `112×112`, barras de Moral (XP) y Suministros, desglose de clases, selector de posturas `1–4` y botón *Dividir (D)* para ejércitos; vista de reserva y *Crear ejército* para fuertes; o lista clicable de hasta 8 ejércitos propios (2×4) si no hay selección.
    2. *Centro*: Parte de Guerra / atajos y resumen de batallas del último turno (en individual), o consola integrada de Chat & Red + reloj (en multijugador).
    3. *Command Deck (derecha)*: `HexMinimap`, estado de órdenes/reservas y botón primario dorado **FIN DEL TURNO (ENTER)**.
- **Unificación de pantallas**: menú principal, lobbies LAN/Internet, configuración de rival LLM, editor de mapas, ayuda (`F1`), modales y pantalla de fin de partida adoptaron el sistema `chrome.py` + `fonts.py`.

---

### Fase 3 — Mapa Vivo, VFX, UX Táctica y SFX

Capa de feedback inmediato para que la planificación del turno y su resolución se lean con claridad sin consultar tablas externas.

- **Predictor determinista y marcadores de ruta (`wom/core/combat_preview.py`)**:
  - Módulo puro sin `pygame` ni RNG: `predict_battle(...) -> BattlePreview` replica exactamente el poder esperado de `battle._army_power` (con azar = `1.0`, incluyendo terreno, `bonus_vs`, comida, XP, fuerte/pueblo, facción, postura y anulación de muralla por arqueros) y clasifica el ratio en 5 niveles:
    - `≥ 1.50`: **Victoria probable** (`win`)
    - `≥ 1.15`: **Ventaja** (`advantage`)
    - `≥ 0.88`: **Parejo** (`even`)
    - `≥ 0.65`: **Arriesgado** (`risky`)
    - `< 0.65`: **Desfavorable** (`danger`)
  - `path_turn_markers(army, path, world, classes, config)` simula el consumo real de puntos de movimiento por turno (incluyendo overrides como partisanos en pantano) para pintar etiquetas `T1`, `T2`, `T3`… sobre la ruta trazada.
- **Telemetría transitoria del turno (`wom/core/game.py`)**: atributos no serializados alimentados durante `finish_turn` / `resolve_one_battle` para disparar VFX y SFX:
  - `Game.last_captures`: lista de `(coord, new_owner, kind)`.
  - `Game.last_casualties`: lista de `(coord, owner, count)`.
  - `Game.last_production`: lista de `(coord, amount, kind)` (`"food"` o `"troops"`).
- **Motor VFX en Python puro (`wom/ui/vfx.py`)**: sin `pygame`, determinista con RNG propio de presentación (nunca toca `Game.rng`), tope de `MAX_PARTICLES = 320`:
  - `Particle` (`dust`, `spark`, `smoke`, `ember`, `ring`), `FloatingText` (ascenso desacelerado con desvanecimiento suave), `ScreenShake` (sacudón amortiguado de cámara) y ondas ambientales a 60 FPS compartidos por `MapRenderer` y `BattleScreen`.
- **Transiciones suaves (`wom/ui/transition.py`)**: `ScreenFade` (~`0.22 s`) realiza un fundido rápido desde obsidiana `(10, 11, 15)` al cambiar entre pantallas sin bloquear input.
- **SFX procedurales (`tools/gen_sfx.py`)**: genera con stdlib puro (`wave`, `math`, `struct`, 16-bit mono 22050 Hz) 6 archivos WAV en `data/assets/audio/`:
  - `ui_click.wav` (~0.05 s) — clic metálico forjado.
  - `ui_select.wav` (~0.10 s) — campanilla de acero al elegir ejército.
  - `ui_order.wav` (~0.12 s) — roce de pergamino/pluma al trazar ruta.
  - `turn_horn.wav` (~0.55 s) — cuerno medieval en quinta al cerrar turno.
  - `capture.wav` (~0.48 s) — fanfarria breve de bronce al capturar sitio.
  - `clash_steel.wav` (~0.24 s) — choque de acero en batallas.
- **Legibilidad en el mapa**: micro-barras de composición por clase debajo de cada ficha de ejército y suavizado *smoothstep* en las animaciones de marcha y retroceso.

---

### Fase 4 — Overhaul del Zoom de Batalla Táctica

El combate en tiempo real (`wom/core/tactical.py` + `wom/ai/tactical_ai.py` + `wom/net/net_battle.py` + `wom/ui/battle_screen.py`) pasó de escaramuza plana a un duelo táctico completo.

- **Obstáculos del campo según terreno (`FieldFeature`)**: en campo abierto (`_generate_obstacles`, determinista por RNG táctico) aparecen rasgos según el terreno dominante del combate:
  - `tree_grove` (*arboleda*: 5 en bosque, 3 en bosque ralo) — cobertura `-15 %` daño recibido para partisanos y arqueros (`×0.85`); frena a caballeros al `65 %` de velocidad (`×0.65`).
  - `rock_ridge` (*risco*: 4 en montaña, 2 en colina) — obstáculo sólido que las unidades rodean suavemente (`_slide_obstacles`); arqueros cercanos ganan `+15 %` de daño por altura (`×1.15`).
  - `bog_pool` (*ciénaga*: 5 en pantano) — reduce la velocidad al `60 %` (`×0.60`) a todas las clases excepto partisanos.
- **Carga de caballería y flanqueo**:
  - **Carga**: un caballero en terreno despejado acumula `charge_meter` (`0.0..1.0`) al avanzar; al impactar con `charge_meter >= 0.7` inflige **`×1.45`** de daño, consume la carga y resta `-2.0` de moral al rival.
  - **Flanqueo**: cualquier unidad cuerpo a cuerpo que golpee por detrás de la orientación (`facing_x`) del objetivo inflige **`×1.25`** de daño y resta `-1.2` de moral al rival.
- **Moral visible (`0..100`)**: `TacticalBattle.morale[owner]` combina la proporción de tropas vivas con el modificador táctico (`_morale_bonus` por cargas, flanqueos y Grito de Guerra). Cuando cae al umbral de quiebre (`umbral_quiebre`), el bando se desbanda (salvo defensores dentro de un fuerte, que nunca se quiebran).
- **3 Habilidades activas de comandante** (`ABILITY_SPECS`, ejecutables con `Q`/`W`/`E` o la barra inferior, también usadas por `TacticalAI` y replicadas en red):

| Tecla | Habilidad | Efecto | Duración | Recarga |
| :---: | :--- | :--- | :---: | :---: |
| **`Q`** | **Muro de Escudos** (`shield_wall`) | Soldados y partisanos propios reciben `-35 %` de daño (`×0.65`). | 5.0 s | 18.0 s |
| **`W`** | **Salva de Flechas** (`arrow_volley`) | Reduce el cooldown de disparo de arqueros propios a `×0.62` (+61 % cadencia). | 4.5 s | 20.0 s |
| **`E`** | **Grito de Guerra** (`war_cry`) | `+20 %` daño (`×1.20`), `+25 %` velocidad (`×1.25`) a todas tus fichas y `+12` moral inmediata. | 5.0 s | 22.0 s |

- **Sincronización en red (`wom/net/net_battle.py` + `protocol.py`)**: `BattleBegin` transmite los `obstacles` del campo; `BattleSnapshot` (~30 Hz) incluye `hits` (con etiqueta `"charge"`/`"flank"`), `morale`, `abilities` (estado activo/cooldown) y `ability_events` para que los clientes muestren exactamente los mismos efectos y estados.
- **Presentación 2.5D (`wom/ui/battle_screen.py`)**:
  - Unidades con sombra elíptica de contacto, anillo de color del dueño en perspectiva y ordenamiento por profundidad (`y`).
  - Flechas con arco parabólico que permanecen clavadas en el suelo (`MAX_STUCK_ARROWS = 48`, vida `4.5 s`, desvanecimiento `1.5 s`).
  - *Hit-flash* blanco (`0.12 s`) + micro-retroceso al recibir impacto, partículas de `VfxSystem` (chispas, polvo, humo de muerte, sacudón, textos flotantes `"¡CARGA!"`/`"¡FLANCO!"`) y barra inferior interactiva de habilidades y moral.

---

### Fase 5 — Diferenciación Estratégica y Escenarios Oficiales

Añade identidad asimétrica por facción, control táctico en el mapa estratégico, información imperfecta opcional y contenido curado listo para jugar.

- **4 Facciones de *Warriors of Metal* (`data/config/factions.json`)**:

| ID | Facción | Bonificación de combate | Bonificación estratégica |
| :--- | :--- | :--- | :--- |
| `guardia_hierro` | **Guardia de Hierro** | `+10 %` defensa a Soldados | `+15 %` recuperación de XP en fuertes |
| `horda_carmesi` | **Horda Carmesí** | `+12 %` ataque a Caballeros | `+2` comida inicial |
| `cazadores_sombra` | **Cazadores del Bosque** | `+12 %` ataque a Arqueros | `+1` radio de visión (ejércitos y fuertes) |
| `hijos_pantano` | **Hijos del Pantano** | `+15 %` ataque y defensa a Partisanos | `+15 %` producción de tropas en fuertes |

  *(También se puede jugar sin facción / modo clásico con `faction = ""`.)*

- **4 Posturas de ejército (`wom/core/army.py`, `SetStanceOrder`, teclas `1–4`)**:

| Tecla | Postura | Velocidad | Efecto en combate y turno | Restricción |
| :---: | :--- | :---: | :--- | :--- |
| **`1`** | **Normal** (`normal`) | Base | Sin modificadores. | Ninguna. |
| **`2`** | **Atrincherar** (`entrench`) | `0` | `+25 %` defensa en campo abierto/pueblo (`×1.25`, no suma sobre fuerte) y `+2 XP` extra al cierre del turno. | Inmóvil. |
| **`3`** | **Marcha forzada** (`forced_march`) | `Base + 1` | Mayor alcance por turno; cuesta `-8` comida y `-4` XP adicionales al fin del turno. | Se cancela sola si comida `< 20` o XP `< 25`. |
| **`4`** | **Emboscada** (`ambush`) | `0` | `+20 %` poder defensivo (`×1.20` en autoresolución y `+20 %` daño en zoom) y oculta al ejército bajo niebla de guerra salvo que el enemigo se acerque a distancia hex ≤ 1. | Solo en bosque, bosque ralo o pantano (`AMBUSH_TERRAINS`), fuera de sitios. |

- **Niebla de Guerra opcional (`wom/core/vision.py`)**:
  - Radios base: Fuerte = `3` hexes (`FORT_VISION`), Pueblo = `2` (`TOWN_VISION`), Ejército = `2` (`ARMY_VISION`).
  - Modificadores de ejército: `+1` si incluye Partisanos (`PARTISAN_VISION_BONUS`), `+1` si está en Montaña o Colina (`HIGHGROUND_VISION_BONUS`), `+1` si pertenece a Cazadores del Bosque (`vision_extra`, también aplica a fuertes).
  - Tres estados visuales en mapa y `HexMinimap`: no explorado (oscuro), explorado sin visión actual (atenuado, terreno/sitios visibles pero sin tropas enemigas) y visible en vivo.
  - Integrada en el menú Nueva Partida, Multijugador, Editor de Mapas, IA (`AIPlayer` respeta la visión cuando `fog_of_war=True`) y `tools/llm_client.py`.
- **Pack de 4 Escenarios Oficiales (`tools/build_scenarios.py` → `data/scenarios/*.wom`)**:
  1. `01_paso_de_hierro.wom` — **El Paso de Hierro** (`24×16`, 2P, Conquista Total, IA Medio, sin niebla): Guardia de Hierro vs Horda Carmesí por dos pasos montañosos y dos puentes.
  2. `02_bosque_de_sombras.wom` — **El Bosque de Sombras** (`26×18`, 2P, Banderas, IA Medio, con niebla): Cazadores del Bosque vs Hijos del Pantano entre espesuras, pantanos y emboscadas.
  3. `03_asedio_de_la_ciudadela.wom` — **El Asedio de la Ciudadela** (`24×16`, 2P, Límite de Turnos, IA Difícil, sin niebla): defensa asimétrica atrincherada en una isla fluvial con 3 puentes contra dos columnas de la Horda Carmesí.
  4. `04_guerra_de_los_cuatro_clanes.wom` — **La Guerra de los Cuatro Clanes** (`32×22`, 4P FFA, Banderas, IA Medio, con niebla): los 4 clanes desde cada cuadrante hacia una fortaleza central rodeada de lagos y 4 puentes.

---

### Fase 6 — Atmósfera, Retrato Final, Empaquetado y Documentación

Pulido final de presentación, consistencia artística y distribución limpia.

- **Capa atmosférica ligera (`wom/ui/atmosphere.py`)**: 100 % `pygame-ce` puro, compatible con `SDL_VIDEODRIVER=dummy` y sin asignaciones de superficies por frame:
  - `AmbientEmbers`: ~24 brasas/motas doradas flotantes con ascenso suave y vaivén sinusoidal.
  - `glow_sprite` / `draw_additive_glow`: halos radiales cacheados con `pygame.BLEND_RGB_ADD` para braseros, pueblos, impactos y efectos tácticos.
  - `mood_overlay`: veladura vertical cacheada por tamaño (tinte lunar frío arriba, profundidad cálida oscura abajo).
- **Interruptor de usuario (`wom/persistence/settings.py`)**: `Settings.video_atmosphere` (default `True`), configurable al instante desde **Opciones → Video → Efectos atmosféricos** y persistido en `settings.json`.
- **4º retrato pintado al óleo**: `data/assets/portraits/partisano.png` completa el cuarteto junto a `soldado.png`, `caballero.png` y `arquero.png`.
- **Auditoría de empaquetado (`wom.spec`)**: cero dependencias runtime nuevas (solo `pygame-ce` + stdlib; `imageio-ffmpeg` opcional para video de fin de partida se copia como binario `data/bin/ffmpeg[.exe]` y el paquete se excluye del bundle). La carpeta `data/` incluye automáticamente `fonts/`, `assets/sheets/`, `assets/portraits/`, `assets/audio/`, `config/factions.json` y `scenarios/*.wom` en Windows, Linux y macOS.

---

## 3. Referencia rápida de herramientas y comandos

Todos los comandos se ejecutan desde la raíz del repositorio (`D:\dev\WOM`). Los scripts de `tools/` requieren `PYTHONPATH` apuntando a la raíz.

| Tarea | Comando (Windows PowerShell) |
| :--- | :--- |
| Ejecutar el juego | `.venv\Scripts\python.exe main.py` |
| Suite completa de tests | `.venv\Scripts\python.exe -m pytest tests -v` |
| Reempaquetar spritesheets y assets | `$env:PYTHONPATH='.'; .venv\Scripts\python.exe tools\build_assets.py` |
| Regenerar los 6 SFX procedurales WAV | `$env:PYTHONPATH='.'; .venv\Scripts\python.exe tools\gen_sfx.py` |
| Regenerar y validar los 4 escenarios `.wom` | `$env:PYTHONPATH='.'; .venv\Scripts\python.exe tools\build_scenarios.py` |
| Simulación masiva de balance IA vs IA | `$env:PYTHONPATH='.'; .venv\Scripts\python.exe tools\simulate.py --games 30` |
| Capturas headless de verificación visual | `$env:PYTHONPATH='.'; .venv\Scripts\python.exe tools\screenshot_m2.py` *(y `screenshot_menu.py`, `screenshot_battle.py`, `screenshot_gameover.py`, `screenshot_multiplayer.py`)* |
| Partida consola IA vs IA (headless) | `.venv\Scripts\python.exe main.py --headless --seed 42` |
| Build distribuible PyInstaller (`dist/wom/`) | `pyinstaller wom.spec` |

---

## 4. Historial de commits del overhaul

Lista cronológica (del más antiguo al más reciente, sobre la base `7ca649f` v0.8.2):

| Fase | Commit | Descripción |
| :---: | :---: | :--- |
| Fase 1–3 (core) | `7c6894f` | `feat(core): motor hexagonal odd-r, predictor de combate y telemetría de turno` |
| Fase 2–3 (arte/audio) | `fc0ec2e` | `feat(assets): dirección de arte Dark Fantasy, tipografías, spritesheets, VFX y SFX` |
| Fase 1–3 (UI/editor) | `ae3dddc` | `feat(ui): mapa hexagonal vivo, HUD acoplado sin solapamiento, editor hex y pantallas Dark Fantasy` |
| Fase 4 (tactical core) | `77b0498` | `feat(tactical): obstáculos por terreno, carga, flanqueo, moral y habilidades Q/W/E` |
| Fase 4 (battle UI) | `3be3cbb` | `feat(ui): overhaul visual del zoom de batalla con sombras 2.5D, flechas parabólicas y VFX` |
| Fase 5 (core) | `8f9477d` | `feat(core): facciones de Warriors of Metal, posturas de ejército y niebla de guerra` |
| Fase 5 (UI) | `0789ebc` | `feat(ui): niebla de guerra, selector de facciones y controles de postura 1-4` |
| Fase 5 (escenarios) | `eab2308` | `feat(scenarios): pack de 4 escenarios oficiales hexagonales con facciones y niebla de guerra` |
| Fase 6 (atmósfera) | `0f78e04` | `feat(polish): atmósfera Dark Fantasy con bloom aditivo, retrato del Partisano y opción de video` |

---

## 5. Hoja de ruta para una futura v2

Gracias a la separación estricta entre el núcleo puro (`wom/core/`, `wom/ai/`, `wom/net/`, `wom/persistence/`) y la capa de presentación (`wom/ui/`), el juego está preparado para evolucionar hacia una **v2** sin reescribir las reglas ni el balance:

- **Migración opcional de la capa visual a Godot 4**: portar el render 2.5D, shaders de niebla volumétrica, iluminación dinámica sobre mapas hexagonales e interfaz a Godot 4 (GDScript/C# o puente con el motor lógico), reutilizando directamente las especificaciones de `data/config/*.json`, el formato `.wom` v2, los spritesheets y los retratos al óleo.
- **Campaña enlazada y progresión**: encadenar escenarios `.wom` con mapa estratégico de campaña, ejército persistente entre misiones y eventos narrativos.
- **Batallas tácticas ampliadas**: moral individual por escuadrón, habilidades específicas por facción (reemplazando o extendiendo el trío base `Q`/`W`/`E`) y clima dinámico en campo abierto.
- **Repeticiones (*replays*) deterministas**: aprovechar el lockstep basado en semilla + lista de `Order` por turno para guardar y reproducir partidas completas desde la UI.
