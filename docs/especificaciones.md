# WOM — Especificaciones Técnicas (v1)

Documento de arquitectura y especificación técnica derivado de `idea.md`.
Estado: borrador inicial para la etapa de planificación.

## 1. Stack tecnológico

| Componente | Elección | Justificación |
|---|---|---|
| Lenguaje | Python 3.13 | Ya instalado, ideal para lógica de juego y AI |
| Gráfica/Input | pygame-ce | 2D simple, multiplataforma, comunidad activa |
| Configuración | JSON | Clases, parámetros de AI y de juego editables sin tocar código |
| Persistencia | JSON (savegames) | Guardado/carga legible y debuggeable |
| Distribución | PyInstaller | Ejecutable único para Windows y Linux |
| Tests | pytest | El core es lógica pura, fácil de testear sin gráfica |

### Fiabilidad en el entorno de desarrollo

- Windows 11 + Python 3.13.7: soportado por pygame-ce con wheels precompilados (no requiere compilador).
- Linux: pygame-ce y PyInstaller funcionan igual; el build de Linux debe hacerse **en** Linux (PyInstaller no cross-compila). Opciones: WSL2, máquina virtual o CI (GitHub Actions).
- Rendimiento: juego por turnos 2D, sin riesgo. Python sobra para mapas de cientos de tiles y decenas de ejércitos.

## 2. Principio arquitectónico central

**El core del juego no importa pygame.** Separación estricta en tres capas:

```
┌─────────────────────────────────────────┐
│  ui/        pygame: render, input, menú │  ← depende de core
├─────────────────────────────────────────┤
│  ai/        jugador AI (emite Orders)   │  ← depende de core
├─────────────────────────────────────────┤
│  core/      lógica pura: estado, turnos,│  ← sin dependencias
│             mapa, batallas, victoria    │     externas
└─────────────────────────────────────────┘
```

Beneficios concretos para WOM:
- La AI se desarrolla y prueba **headless** (sin abrir ventana), miles de partidas simuladas por minuto para ajustar parámetros.
- Tests de batallas, producción y victoria sin gráfica.
- El multiplayer futuro (v2+) se monta sobre el mismo core: una partida es estado + lista de órdenes por turno.

## 3. Modelo de dominio (core/)

### 3.1 Mapa (`core/worldmap.py`, `core/mapgen.py`)

- Grilla de tiles `(ancho, alto)`. Cada tile tiene un `Terrain` (enum): `PLAINS`, `FOREST`, `MOUNTAIN`, `WATER` (intransitable), `BRIDGE_H`/`BRIDGE_V` (puentes sobre el agua, transitables a costo 1), más tres variantes "livianas": `FOREST_LIGHT` (bosque ralo, `forest-less`; costo 1, sin penalidad de movimiento, pero estorba a caballero/arquero en combate y cubre al partisano), `MOUNTAIN_LIGHT` (colina, `mountain-less`; costo 2, leve para todos, con ventaja de combate solo para arquero y partisano) y `MARSH` (pantano, `marshes`; costo 3 para todos salvo los partisanos —costo 1, vía `costo_terreno_clase`— y donde el partisano además pelea mejor). El generador talla las variantes livianas en la llanura adyacente a su feature (bosque ralo en los bordes de bosques y suelto, colinas alrededor de las montañas y ocasionales) y el pantano **solo en la llanura pegada al agua**. El generador pone los puentes en los ríos en lugar de los vados, perpendiculares al curso, y los construye con toda el agua ya pintada extendiéndolos **de orilla a orilla**: un puente nunca termina en agua. Para el movimiento, los puentes son **túneles de un solo eje** (`WorldMap.can_step`): BRIDGE_H solo conecta este-oeste y BRIDGE_V norte-sur, tanto para entrar como para salir — no se puede salir por el lateral aunque haya tierra u otro puente contiguo. La regla la respetan el motor de movimiento, el pathfinding (Dijkstra usa `neighbors`), las retiradas y el chequeo de conectividad del generador.
- El agua se dibuja con **autotiling** (`wom/ui/tiling.py`, puro y testeable): además del tile de agua pura hay 15 variantes que cubren las 16 combinaciones de costa — `water_n/s/e/w` (orilla en un lateral), `water_ne/nw/se/sw` (esquinas), `water_ns`/`water_ew` (canales de río de 1 tile), `water_u_n/s/e/w` (en U, con salida hacia ese punto cardinal) y `water_single` (charco rodeado de tierra). Los puentes y el borde del mapa cuentan como agua.
- El terreno afecta: costo de movimiento y modificador de batalla.
- `Fort` y `Town` ocupan un tile, tienen dueño (`player_id` o neutral) y bandera.
- Los forts tienen además una **reserva** de tropas (`reserve`, por clase): la
  producción se acumula ahí y las tropas solo salen al mapa por una acción
  voluntaria del jugador (crear ejército o reabastecer uno estacionado).
  Un fuerte capturado pierde toda su reserva.
- **Generador**: recibe `MapParams(width, height, n_forts, n_towns, seed)`. Garantiza: forts iniciales de cada jugador en extremos opuestos, todo fort/town alcanzable (conectividad por flood-fill).
- El terreno se genera por **features coherentes** (no ruido tile a tile): cadenas montañosas (caminatas con dirección dominante, serpenteo y engrosamiento), bosques en manchas (crecimiento desde semillas), lagos y un río serpenteante que cruza el mapa dejando **vados** transitables cada 3-6 tiles para no cortar la conectividad. Las proporciones objetivo (`TERRAIN_TARGETS`: 20% bosque, 15% montaña, 10% agua) viven en `core/mapgen.py`.
- El mapa se serializa a JSON → "fácil de editar" y base del editor futuro.

### 3.2 Ejércitos (`core/army.py`)

```
Army:
  id, owner (player_id)
  position (tile)
  composition: {clase: cantidad}     # suma ≤ MAX_ARMY_SIZE (config, default 100)
  xp: int                            # 0 ⇒ ejército eliminado (cruz en el mapa)
  food: 0..100                       # eficiencia en combate
  path: [tiles]                      # órdenes pendientes (camino a seguir)
```

- Velocidad del ejército = `min(velocidad de clase presente)`.
- Recuperación de XP por turno: +10 en fort, +5 en town, +1 en otro tile (valores en config).

### 3.3 Clases de unidad (`data/config/classes.json`)

Las cuatro clases (`partisano`, `soldado`, `caballero`, `arquero`) se definen **solo** en config:

```json
{
  "caballero": {
    "nombre": "Caballero",
    "velocidad": 3,
    "ataque": 8,
    "defensa": 6,
    "bonus_terreno": {"plains": 1.3, "forest": 0.7},
    "bonus_vs": {"arquero": 1.5}
  }
}
```

Esquema por clase: `velocidad`, `ataque`, `defensa`, `bonus_terreno` (multiplicadores), `bonus_vs` (piedra-papel-tijera entre clases), `ignora_bonus_fort` (opcional: al atacar un fuerte la clase no sufre el bonus defensivo del fuerte; lo tiene el arquero). Agregar/balancear clases no toca código.

### 3.4 Turnos (`core/game.py`, `core/orders.py`)

Fases de un turno (orden fijo, determinista dado un seed):

1. **Órdenes** — cada jugador (humano vía UI, AI vía `ai/`) asigna `path` a sus ejércitos y/o emite `CreateArmyOrder` para crear un ejército en un fuerte propio con tropas de su reserva (hasta `max_army_size`).
2. **Movimiento** — todos los ejércitos avanzan según velocidad y costo de terreno. Si un ejército intenta entrar al tile de un enemigo ⇒ ambos se detienen y se encola una batalla.
3. **Batallas** — se resuelven todas las encoladas (ver 3.5).
4. **Captura** — fort/town con un ejército enemigo encima cambia de dueño; la reserva de un fuerte capturado se destruye.
5. **Producción** — towns: +1 comida al dueño; forts: producen tropas según fórmula `tropas_nuevas = floor(comida_disponible * tasa_produccion)` (tasa en config), consumiendo la comida usada. Las tropas se **acumulan en la reserva del fuerte** (cap `max_reserva_fort`): no salen al mapa sin una orden del jugador. El orden entre los fuertes de un jugador **rota por turno**: cuando la comida no alcanza para todos, cada fuerte (incluidos los capturados) produce a su turno en vez de que el primero acapare el stock.
6. **Recuperación** — XP según ubicación; un ejército estacionado en fuerte propio se **reabastece** desde la reserva hasta `max_army_size` (transferencia round-robin por clase) y come del stock del jugador; estacionado en un **pueblo propio come directamente del pueblo** (sin consumir stock). Ejércitos con XP ≤ 0 se eliminan (se registra cruz) y sus tropas restantes cuentan como bajas del jugador (`Player.troops_lost`, mostrado en el HUD).
7. **Victoria** — se evalúan las condiciones (ver 3.6). Si hay ganador, fin.

### 3.5 Batalla v1 (`core/battle.py`) — autoresuelta, sin zoom

```
poder(ejército) = Σ por clase [ cantidad × stat × bonus_vs × bonus_terreno ]
                  × factor_comida(food)      # 0.5 a 1.0 lineal
                  × factor_xp(xp)            # moral/experiencia
                  × random.uniform(1-σ, 1+σ) # σ en config (default 0.2)

donde stat = `ataque` para el atacante y `defensa` para el defensor.
La batalla ocurre cuando un ejército intenta entrar al tile de un enemigo:
cada bando pelea desde su propio tile (usa su propio bonus de terreno).
```

- Ratio de poderes determina resultado: victoria clara, empate o retirada (umbrales en config).
- Pérdidas: proporcionales al ratio; el perdedor pierde más; **la retirada penaliza extra** en XP y tropas.
- Defensa en fort/town otorga multiplicador defensivo (config: `bonus_defensa_fort` 1.5, `bonus_defensa_town` 1.2). Excepción: las clases atacantes con `ignora_bonus_fort` (los arqueros, que disparan por encima de las murallas) cancelan el bonus de fuerte para su propia contribución y pelean 1:1 contra el defensor.
- Toda la aleatoriedad usa el RNG de la partida (seed) ⇒ replays y tests deterministas.

### 3.6 Victoria (`core/victory.py`)

Evaluadas en este orden al final de cada turno:
1. **Victoria total**: el rival no tiene ejércitos ni forts.
2. **Captura de banderas**: un jugador controla todas las banderas objetivo (forts/towns marcados).
3. **Superioridad por tiempo**: al llegar al turno límite, gana quien tenga más territorio (tiles controlados) y, en empate, más tropas.

El modo de victoria activo se elige al crear la partida.

## 4. AI (`ai/`)

- Interfaz: `AIPlayer.decide_orders(game_state) -> list[Order]`. Misma API que el jugador humano ⇒ intercambiables, y AI vs AI para testing.
- **Motor de scoring de objetivos** (un solo código para los tres niveles): para cada ejército se puntúan los objetivos posibles — capturar fort/town, atacar (solo con ventaja ≥ `umbral_ataque`), defender fuerte amenazado, reabastecerse (tropas o comida) y **guarnecer** un fuerte propio de frente — con `score = valor / (1 + distancia / horizonte)`, y se elige el mejor.
- **Tres niveles** (`data/config/ai.json`, bajo la clave `niveles`): cada nivel es un set de pesos/parámetros, no código distinto:
  - `facil`: horizonte 1 (solo ve lo inmediato), ignora la economía, ataca casi siempre (umbral 0.8).
  - `medio`: evalúa distancias, defiende fuertes, ataca con ventaja numérica (umbral 1.1), guarnece sus fuertes y fusiona ejércitos débiles (`fusiona`).
  - `dificil`: además activa capacidades exclusivas: `agrupa` (fuego concentrado: ataca si la fuerza combinada de los ejércitos cercanos supera el umbral), `coordina` (reparte objetivos de captura entre ejércitos en vez de amontonarlos), `evita_peligro` (el ruteo rodea las zonas de enemigos más fuertes en vez de chocar de frente en batallas parejas decididas por el azar) y `divide` (deja guarnición y desprende un destacamento de un ejército grande parado en un fuerte de frente).
- **Guarnición** (`peso_guarnicion`): un ejército sobre su propio fuerte de frente — enemigo dentro de `GARRISON_RADIUS` — valora quedarse (distancia 0, sin descuento), y un fuerte de frente sin defensor atrae al ejército propio más conveniente. Evita que la AI abandone los fuertes recién producidos.
- **Reorganización por órdenes** (`fusiona`/`divide`): la AI emite las mismas reorganizaciones que el humano, pero por el flujo normal de órdenes — `MergeArmyOrder` consolida dos ejércitos propios aledanños y débiles de retaguardia, `SplitArmyOrder` divide uno grande en un fuerte de frente. Los ejércitos reorganizados actúan ya consolidados/divididos el turno siguiente.
- **Personalidades** (`data/config/ai.json`, bajo `personalidades`): al empezar la partida cada AI recibe una personalidad (`agresivo`, `estratega`, `moderado`) elegida de forma **determinista** a partir de la seed (`choose_personality(seed, player_id, names)`), reproducible al recargar un savegame. La personalidad no cambia la pericia del nivel (horizonte, agrupa, coordina, evita_peligro); modula el carácter multiplicando pesos (`mult_agresividad`, `mult_peso_economia`, `mult_peso_defensa`, `mult_peso_guarnicion`, `mult_umbral_ataque`) y puede habilitar/inhibir `fusiona` y `divide`.
- Parámetros ajustables documentados: `agresividad`, `peso_economia`, `peso_defensa`, `peso_guarnicion`, `horizonte`, `umbral_ataque`, `umbral_crear_ejercito`, `umbral_fusion`, `umbral_division`, `agrupa`, `coordina`, `evita_peligro`, `fusiona`, `divide`.
- La memoria de amenazas (posición previa de los enemigos respecto de los fuertes propios) sube la urgencia de defensa cuando un enemigo se acerca: la AI reacciona al movimiento del jugador.
- Cada decisión de la AI puede loguearse con su justificación (`--debug-ai`) para cumplir el requisito de "perfectamente documentada para mejorar y modificar".
- **Balance validado por simulación masiva** (`tools/simulate.py`): partidas AI vs AI con lados alternados. Resultado actual: medio > facil (~63%), dificil > medio (~60%), dificil > facil (~67%).

## 5. UI (`ui/`)

- **Menú** (v1, implementado en M4): Nueva partida (nivel de AI, tamaño de mapa chico/medio/grande y condición de victoria, opciones cíclicas por click), Cargar partida (lista de saves con turno), Opciones, Salir. Guardar disponible durante la partida (botón del HUD o tecla G); ESC en plena partida pide confirmación antes de volver al menú (sale directo si ya terminó).
- **Ventana**: redimensionable y maximizable. El juego dibuja siempre en un canvas lógico de 1280×720 que la app escala a la ventana manteniendo la proporción (`wom/ui/scale.py`: bandas negras si la relación no coincide, eventos de mouse traducidos a coordenadas lógicas y hovers vía `scale.mouse_pos()`). En Opciones se configura la **resolución** de la ventana (cicla entre 1280×720, 1600×900, 1920×1080 y 2560×1440; es el tamaño físico, la lógica no cambia) y si **inicia maximizado** (manda sobre la resolución); ambas se aplican al instante, persisten en `settings.json` y se aplican al arrancar.
- **Portada**: `data/assets/title.png` se estira a la ventana y el menú se dibuja con estilo "tinta" dentro del pergamino central (zona definida por `SCROLL_AREA` en `menu_screen.py`, como fracciones de la imagen). Si el asset no existe, el menú cae al fondo plano con el título "WOM".
- **Música** (`wom/ui/music.py`): playlist de mp3/ogg desde una carpeta (default `data/music`); arranca con la app en un tema al azar y encadena los siguientes (evento de fin de tema). La tecla **M** abre el reproductor modal en cualquier pantalla (menú o partida): anterior/play-pausa/stop/siguiente y volumen, también por teclado (flechas, espacio). El menú **Opciones** es un hub con dos submenús — **Sonido** (música on/off, volumen cíclico de a 10%, carpeta editable escribiendo en el botón, orden aleatorio/secuencial) y **Video** (resolución, iniciar maximizado) — y ESC retrocede de a un nivel; cada cambio se aplica y persiste al instante en `settings.json` (raíz del proyecto, fuera de git), releído en cada arranque. Sin placa de audio o sin archivos válidos el reproductor queda mudo sin romper el juego.
- **Vista de mapa**: tiles con sprites PNG, ejércitos como íconos con contador de tropas, banderas de color por jugador (`flag_red`/`flag_blue`/`flag` gris para neutrales), cruces donde murieron ejércitos. Las cruces guardan el turno de la muerte y se **desvanecen con la edad** (opacidad plena el turno siguiente, un quinto menos por turno); el core las purga a los `turnos_cruz` turnos (config, default 5) para ir liberando el mapa.
- **Sidebar**: por jugador muestra ejércitos, tropas activas, **bajas acumuladas**, fuertes, pueblos y comida; debajo, la lista "Tus ejércitos" con número, tropas y posición de cada ejército del humano (el seleccionado se resalta).
- **Órdenes**: click en ejército → click(s) en el mapa para trazar el camino → el path se dibuja. Otro click en el mismo ejército (o ESC) **confirma la ruta y deselecciona** — necesario para poder clickear después un fuerte u otro tile sin agregar waypoints; click derecho borra la ruta. Botón "Fin del turno".
- **Fusión de ejércitos**: con un ejército propio seleccionado, Shift+click en otro propio en un tile aledaño abre un diálogo de confirmación; al aceptar (botón o tecla S) se fusionan en uno (`Game.merge_armies`): el seleccionado se integra al clickeado, XP y comida quedan como promedio ponderado por tropas, y la suma no puede superar `max_army_size` (si excede, se avisa y no se fusiona). N/ESC cancela.
- **Movimiento animado**: al finalizar el turno los ejércitos se deslizan por los tiles que recorrieron (el core lo registra en `Game.last_moves`, retirada incluida), todos en simultáneo a velocidad constante. Enter/Espacio/click saltea la animación; el resto del input se bloquea mientras tanto. Los ejércitos que mueren animan su recorrido y desaparecen al final (queda la cruz); el overlay de fin de partida espera a que termine la animación del último turno.
- **Assets placeholder**: PNG planos generados por script (`tools/gen_placeholders.py`): tiles de 64×64 px, unidades de 48×48 px, íconos de 32×32 px. El arte final reemplaza archivos con el mismo nombre y tamaño.

## 6. Persistencia (`persistence/`)

- Savegame = JSON con: versión de formato (`format_version`), fecha de guardado, seed, mapa completo, estado de todos los ejércitos/forts/towns/jugadores (incluido el nivel de AI), número de turno, modo de victoria **y el estado interno del RNG**: una partida cargada continúa exactamente igual que la original (mismas batallas con la misma seed).
- La config de balance (`data/config/*.json`) no viaja en el savegame: se relee al cargar.
- Guardar en `saves/` con timestamp; cargar reconstruye `Game` exacto (validado por test de continuación determinista).

## 7. Estructura del proyecto

```
WOM/
├── wom/                  # paquete principal
│   ├── core/             # lógica pura (sin pygame)
│   ├── ai/               # jugadores AI
│   ├── ui/               # pygame: render, input, menú
│   └── persistence/      # save/load
├── data/
│   ├── config/           # classes.json, game.json, ai.json
│   └── assets/           # PNGs (placeholders primero)
├── saves/                # partidas guardadas
├── tools/                # gen_placeholders.py, etc.
├── tests/                # pytest sobre core/ y ai/
├── docs/                 # este documento
└── main.py               # punto de entrada
```

## 8. Roadmap propuesto

| Hito | Contenido | Validación |
|---|---|---|
| M1 | Core sin gráfica: mapa, generador, ejércitos, turnos, batalla, victoria | Tests + partida AI vs AI por consola |
| M2 | UI mínima: render del mapa, dar órdenes con mouse, fin de turno | Partida humano vs AI fácil jugable |
| M3 | AI media y difícil, balance de clases vía config | AI vs AI masivo, ajuste de parámetros |
| M4 | Menú completo, guardar/cargar, placeholders definitivos | Partida completa de punta a punta |
| M5 | Jugabilidad y presentación: portada, arte, fusión de ejércitos, animaciones, música, opciones de sonido/video | Verificación visual + suite de tests |
| M6 | Build distribuible Windows (PyInstaller) y Linux (GitHub Actions) | Ejecutable corre en máquina limpia |

Estado: M1 a M6 completados. El build se genera con `pyinstaller wom.spec` (onedir en `dist/wom/`); el workflow `.github/workflows/build.yml` corre los tests, construye en Windows y Linux y, al taguear `v*`, **publica el release** con los paquetes adjuntos (`-windows.zip` y `-linux.tar.gz`, este último para conservar el bit de ejecución) y changelog autogenerado. El bundle lleva `data/` adentro y escribe `saves/` y `settings.json` junto al ejecutable (`wom/paths.py`).

Fuera de alcance v1 (explícito en idea.md): zoom de batalla táctica, editor de mapas, multiplayer.

## 9. Riesgos y mitigaciones

| Riesgo | Impacto | Mitigación |
|---|---|---|
| Build Linux desde Windows | Medio | Resuelto en M6: GitHub Actions (matrix windows/ubuntu) |
| Balance de clases | Medio | Todo en config + simulación AI vs AI masiva |
| Scope creep hacia v2 | Alto | Roadmap cerrado; zoom/editor/multiplayer explícitamente fuera de v1 |
| Rendimiento de render con mapas grandes | Bajo | Render por dirty-rects o por viewport; mapas v1 acotados |


## 10. Desarrollo extra

Estado: **implementado** (post-M6). Cómo quedó cada punto:

### Mapa
* Zoom in/out con la rueda del mouse, anclado al cursor (el punto del mapa bajo el mouse no se mueve al hacer zoom). Con zoom, llevar el mouse a los bordes del área de mapa panea la vista en esa dirección. La cámara (`wom/ui/camera.py`, pura) usa niveles discretos de zoom; el nivel 0 siempre encuadra el mapa entero centrado, y los assets se reescalan una sola vez por nivel (cache en el renderer). El render recorta a los tiles visibles.
* Tamaños de mapa ampliados en el menú: `grande` pasó a 44×29 (6 fuertes, 9 pueblos) y se agregó `super grande` de 60×40 (9 fuertes, 14 pueblos). Con el zoom, los mapas grandes son navegables aunque el tile base quede chico.

### Movimiento
* Doble click en el destino mientras se traza un camino: fija la ruta y libera el foco (equivale al click en el propio ejército), así se puede seleccionar otra tropa o fuerte sin agregar waypoints.
* Las rutas se dibujan como trazos "a mano alzada": curvas suaves (corte de esquinas de Chaikin, `wom/ui/pathline.py`, puro) rematadas con una punta de flecha en el destino.

### Organización de tropas
* Dividir: con un ejército seleccionado, botón "Dividir ejército" del HUD o tecla D. Un modal permite elegir cuántas tropas de cada clase forman el ejército nuevo (debe quedar al menos una en cada parte); el nuevo aparece en un tile aledaño libre (sin ejército ni fuerte/pueblo) y hereda XP y comida (`Game.split_army`).
* Fusionar: el shift+click sobre dos ejércitos propios aledaños ahora abre un modal de transferencia que arranca en "Todo" (la fusión clásica) y permite ajustar la cantidad por clase con botones −/+ (con Shift van de a 10), respetando `max_army_size` del destino. Si se transfiere todo, el origen desaparece sin cruz; si es parcial, ambos siguen en el mapa (`Game.transfer_troops`). El modal es el mismo componente que el de dividir (`wom/ui/dialogs.py`).
### IA más competitiva y realista

Mejoras sobre el motor de scoring de objetivos para que la AI gestione mejor sus fuertes, se reorganice como un humano y tenga carácter propio:

* **Guarnición de fuertes** (`peso_guarnicion`): la AI ya no abandona los fuertes recién producidos. Un ejército sobre su propio fuerte de frente (enemigo dentro de `GARRISON_RADIUS`) valora quedarse, y un fuerte de frente sin defensor atrae al ejército propio más conveniente.
* **Dividir y fusionar ejércitos**: la AI emite las mismas reorganizaciones que el humano, pero por el flujo normal de órdenes (`MergeArmyOrder` / `SplitArmyOrder`, aplicadas antes de los movimientos). `fusiona` (medio y difícil) consolida dos ejércitos propios aledanños y débiles de retaguardia en uno más fuerte; `divide` (difícil) parte un ejército grande parado en un fuerte de frente, dejando guarnición y desprendiendo un destacamento móvil. Los reorganizados actúan ya consolidados/divididos el turno siguiente.
* **Personalidades** (`data/config/ai.json`, clave `personalidades`): al comenzar la partida cada AI recibe una personalidad — `agresivo` (busca la batalla, descuida la defensa), `estratega` (economía y defensa primero, guarnece y divide, solo ataca con ventaja clara) o `moderado` (equilibrado) — elegida de forma **determinista** a partir de la seed (`choose_personality`), reproducible al recargar un savegame. La personalidad no toca la pericia del nivel; modula el carácter multiplicando pesos (`mult_agresividad`, `mult_peso_economia`, `mult_peso_defensa`, `mult_peso_guarnicion`, `mult_umbral_ataque`) y puede habilitar/inhibir `fusiona`/`divide`. Cada personalidad es configurable en JSON.
* El `ai.json` pasó a tener dos secciones (`niveles` y `personalidades`); el cargador (`load_ai_config` / `load_ai_personalities`) es retrocompatible con el formato anterior. El balance se revalidó con `tools/simulate.py` manteniendo difícil > medio > fácil.


## 11. Fase 2 — Multiplayer (v0.4.0) ✅ implementado

El diseño completo (y el estado de las fases MP1–MP6) vive en
[`docs/multiplayer.md`](multiplayer.md). Una partida humano vs humano por LAN ya
es jugable de punta a punta: lobby (crear/conectar/listo), lockstep determinista
con verificación de hash y resincronización autoritativa, reglas del host
(victoria, turnos máximos, tiempo por turno), chat en el sidebar, nombres e
indicadores de conexión, y manejo de desconexión.

### Diseño de multiplayer

* **Metodología elegida: lockstep determinista con host autoritativo de
  respaldo.** Ambos clientes corren la misma simulación (`Game.run_turn`) con
  las mismas órdenes y la misma seed; por la red solo viajan las órdenes de cada
  jugador por turno (+ seed y reglas al inicio). Se aprovecha que el core ya es
  determinista (RNG con seed, savegame reproducible). Un hash de estado por
  turno verifica la sincronía; ante divergencia, el host reenvía el estado
  completo (`STATE_SYNC`). Detalle, alternativas descartadas y garantías de
  determinismo en `docs/multiplayer.md` §2–3.
* Nuevo paquete `wom/net/` (TCP de stdlib, sin pygame, se suma al test de humo).
  Sin dependencias externas nuevas.

### Desarrollar multiplayer

* Definir reglas, el jugador que crea la partida define las reglas: 
	* reglas de victoria
	* turnos máximos (si se alcanza el máximo se calcula una condición de victoria o empate)
	* tiempo para turno (infinito o x segundos a definir el máximo de tiempo hasta que se le pasa el turno al otro jugador)
* Agregar nombre de jugador al crear partida
* Agregar nombre de jugador al conectarse (cliente)
* Agregar chat entre jugadores en el sidebar
* Agregar en el menú opción "Multijugador" que abre pantalla de configuración
	* Dentro opción conectarse a una partida o crear una partida
	* Al elegir opción de conectarse: ingresar IP y puerto
	* Al elegir opción de crear partida, pantalla de reglas y activar para esperar conexiones
* Al esperar las conexiones mostrar el estado, si entra un jugador o no y cuando se conecta avisarle al host
* una vez ambos jugadores se conectan mostrar un diálogo que le pregunte a ambos si están listos para la partida, si dan el OK ambos comienza
* El host puede dar de baja la partida en cualquier momento, si quiere salir un diálogo le debe avisar que desconectará al jugador externo

## 12 Escenarios

### Escenarios predefinidos

Sección con mapas predefinidos para poder jugar escenarios, tropas y mapa ya dibujado y organizado representando batallas de fantasía o históricas.

* Editor de mapas (con botón de generación automática)
* Editor de ejércitos (permite ubicar tropas para el escenario predefinido)
* Configuración de condiciones de victoria
* Texto descriptivo de la batalla representada
* Imagen descriptiva de la batalla representada

## 13 Zoom en batalla

Dos escenarios posibles: contra un castillo, en terreno abierto

---

## 14. Overhaul "Warriors of Metal" (v0.9 / Fases 1–6)

Evolución integral de la arquitectura, el arte y la profundidad táctica manteniendo inalterada la separación estricta de capas (`wom/core/` sigue sin importar `pygame`). La documentación maestra completa fase por fase vive en [`docs/overhaul_v1.md`](overhaul_v1.md).

### 14.1 Nuevos módulos y configuración

| Capa | Módulo / Archivo | Responsabilidad |
| :--- | :--- | :--- |
| `core/` | `wom/core/hexgrid.py` | Geometría y topología de grilla hexagonal **pointy-top odd-r** (`hex_neighbors`, `hex_distance`, `hex_opposite_pairs`, `hex_disk`, conversiones cúbicas y a píxel/mundo). |
| `core/` | `wom/core/combat_preview.py` | Previsión determinista de batallas (`predict_battle` → 5 niveles, sin RNG) y marcadores de fin de turno en rutas (`path_turn_markers`). |
| `core/` | `wom/core/vision.py` | Niebla de guerra opcional: radios de visión por fuerte/pueblo/ejército, bonos por Partisano, montaña/colina y facción, y sigilo de `ambush`. |
| `config/` | `data/config/factions.json` | 4 facciones jugables (`guardia_hierro`, `horda_carmesi`, `cazadores_sombra`, `hijos_pantano`) cargadas por `wom/core/config.py`. |
| `ui/` | `wom/ui/fonts.py` | Cargador cacheado de tipografías temáticas Dark Fantasy (`data/fonts/`: Cinzel + Alegreya Sans) con fallback seguro. |
| `ui/` | `wom/ui/chrome.py` | Componentes metálicos reutilizables (paneles forjados de obsidiana/bronce, botones biselados, barras de estado y escudos heráldicos). |
| `ui/` | `wom/ui/minimap.py` | `HexMinimap`: minimapa hexagonal cacheado con fuertes, pueblos, ejércitos, niebla de guerra, viewport de zoom y navegación por clic. |
| `ui/` | `wom/ui/vfx.py` | Motor VFX en Python puro (sin `pygame`, RNG propio de presentación): `VfxSystem`, `Particle`, `FloatingText`, `ScreenShake` y ondas ambientales. |
| `ui/` | `wom/ui/transition.py` | `ScreenFade`: transición de fundido oscuro (~0.22 s) no bloqueante entre pantallas. |
| `ui/` | `wom/ui/atmosphere.py` | Capa atmosférica Dark Fantasy (`AmbientEmbers`, `glow_sprite`/`draw_additive_glow` con `BLEND_RGB_ADD`, `mood_overlay`), conmutable vía `Settings.video_atmosphere`. |

### 14.2 Cambios clave en módulos existentes

- **Mapa hexagonal y puentes de 3 ejes**: `WorldMap` adopta `BRIDGE_H` (`'h'`), `BRIDGE_NE` (`'d'`) y `BRIDGE_NW` (`'u'`); `Game._is_pinned` chequea los 3 ejes opuestos; `wom/ui/tiling.py` calcula costas de 6 bordes y orientación automática de puentes.
- **Posturas y telemetría (`army.py`, `orders.py`, `game.py`, `battle.py`)**: 4 posturas (`normal`, `entrench`, `forced_march`, `ambush`) aplicadas mediante `SetStanceOrder`; telemetría transitoria (`last_captures`, `last_casualties`, `last_production`) consumida por VFX/SFX.
- **Combate táctico profundo (`tactical.py`, `tactical_ai.py`, `net_battle.py`, `battle_screen.py`)**: obstáculos `FieldFeature` (`tree_grove`, `rock_ridge`, `bog_pool`), carga de caballería (`×1.45`), flanqueo (`×1.25`), moral visible (`0..100`), 3 habilidades de comandante (`Q`/`W`/`E`) sincronizadas por red (`hits`, `morale`, `abilities`, `ability_events`) y render 2.5D con sombras de contacto y flechas parabólicas clavables.
- **HUD acoplado (`hud.py`)**: layout sin solapamiento sobre canvas lógico `1920×1080` (barra superior `56 px` + consola inferior de mesa de guerra `176 px` en 3 secciones + `HexMinimap`), con micro-barras de composición y retratos al óleo de las 4 clases (`data/assets/portraits/`).
- **Pipelines y distribución**: spritesheets en `data/assets/sheets/` (`tools/build_assets.py`), 6 SFX procedurales WAV (`tools/gen_sfx.py`), pack de 4 escenarios oficiales (`tools/build_scenarios.py` → `data/scenarios/01..04*.wom`) y `wom.spec` auditado sin dependencias runtime nuevas.

### 14.3 Persistencia y escenarios — Formato v2

- Tanto los savegames (`SAVE_FORMAT_VERSION = 2` en `wom/persistence/savegame.py`) como los contenedores de mapas/escenarios (`SCENARIO_FORMAT_VERSION = 2` en `wom/persistence/scenario.py`) pasaron a **v2** al adoptar la grilla hexagonal `odd-r`, los 3 códigos de puente (`h`/`d`/`u`), `faction` en jugadores, `stance` en ejércitos y `fog_of_war` (+ `explored` en savegames).
- Los archivos v1 cuadrados se rechazan explícitamente al cargar para evitar estados geométricos incompatibles. Ver detalle del esquema en [`docs/escenarios.md`](escenarios.md) y el desglose completo en [`docs/overhaul_v1.md`](overhaul_v1.md).
