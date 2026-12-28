# WOM — Warriors of Metal

Juego de estrategia militar 2D por turnos con estética **Dark Fantasy** sobre
**mapa hexagonal**: elegí tu facción, manejá posturas tácticas, explorá bajo
niebla de guerra, dirigí batallas en tiempo real con habilidades de comandante y
jugá contra la IA, contra humanos en red o contra un rival LLM. Hecho en
**Python 3.13 + pygame-ce**.

![Partida en curso](docs/screenshot_m2.png)

## El juego (v1.0.0)

- **Mapa hexagonal orgánico (`odd-r`)**: cadenas montañosas, bosques densos y
  ralos, colinas, pantanos costeros, lagos y ríos serpenteantes cruzados por
  **puentes en 3 ejes**. Misma seed = mismo mapa y misma partida determinista.
- **Cuatro clases de unidad** (Partisano, Soldado a pie, Caballero, Arquero) con
  spritesheets animados (pose, marcha, ataque y caída), retratos pintados al
  óleo, bonus de terreno y piedra-papel-tijera entre clases. Los arqueros
  ignoran el bonus defensivo de las murallas al asaltar un fuerte.
- **Cuatro facciones de *Warriors of Metal*** (`data/config/factions.json`):
  *Guardia de Hierro*, *Horda Carmesí*, *Cazadores del Bosque* e *Hijos del
  Pantano*, cada una con bonificaciones de combate, economía o visión.
- **Posturas de ejército (`1–4`)**: *Normal*, *Atrincherar* (+25 % defensa en
  campo abierto y +2 XP/turno), *Marcha forzada* (+1 velocidad a cambio de
  comida y XP) y *Emboscada* (oculta en bosque/pantano y +20 % por sorpresa).
- **Niebla de guerra opcional**: visión por fuertes, pueblos y ejércitos
  (+1 con Partisanos exploradores, +1 en montañas/colinas y bonus de facción),
  reflejada tanto en el mapa como en el minimapa hexagonal.
- **HUD acoplado de mesa de guerra sin solapamiento**: barra superior de estado
  con escudos heráldicos, consola inferior contextual con retrato/barras de
  Moral y Suministros, **minimapa hexagonal interactivo**, rutas con marcadores
  por turno (`T1`, `T2`…) y **predictor de combate** antes de atacar.
- **Mapa vivo a 60 FPS y atmósfera Dark Fantasy**: destellos de agua, braseros
  con brillo aditivo, bruma en pantanos, banderas ondeando, polvo al marchar,
  chispas de acero, *screen shake*, bajas/capturas flotantes y brasas
  ambientales (desactivables en *Opciones → Video*).
- **Zoom de batalla en tiempo real (campo abierto y asedio a fuerte)**:
  despliegue en 4 formaciones (`1–4`), obstáculos reales según el terreno
  (arboledas, peñascos con ventaja de altura, charcos pantanosos), **carga de
  caballería**, **flanqueo**, moral visible, flechas parabólicas clavables y
  **3 habilidades activas de comandante** (`Q` *Muro de Escudos*, `W` *Salva de
  Flechas*, `E` *Grito de Guerra*). Disponible también **en multijugador**.
- **Pack de 4 escenarios oficiales + Editor de mapas hexagonal**: escenarios
  listos en `data/scenarios/` (*El Paso de Hierro*, *El Bosque de Sombras*,
  *El Asedio de la Ciudadela* y *La Guerra de los Cuatro Clanes*) y editor
  integrado con puente auto-orientado, pincel de 1/7 hexes y formato `.wom` v2.
- **IA con 3 niveles y 3 personalidades**: fácil / medio / difícil con
  carácter *agresivo*, *estratega* o *moderado*, validada por simulación masiva.
- **Multijugador de 2 a 4 jugadores**: por **red local** (LAN) o **Internet**
  con **servidor dedicado** (lobby, chat global, varias partidas simultáneas,
  reemplazo por IA ante caída y reconexión).
- **Jugador LLM**: un modelo de lenguaje (Ollama, LM Studio, Gemini, Claude o
  ChatGPT) puede jugar como rival conectado por red, con consola en vivo (`F2`).

| Menú principal | Nueva partida |
| --- | --- |
| ![Menú principal](docs/screenshot_menu_main.png) | ![Nueva partida](docs/screenshot_menu_new.png) |

| Mapa hexagonal y HUD acoplado | Zoom de batalla en tiempo real |
| --- | --- |
| ![Partida sobre el mapa hexagonal](docs/screenshot_m2.png) | ![Dirigir la batalla en tiempo real](docs/screenshot_batalla.png) |

| Ayuda rápida (F1) | Pantalla de victoria |
| --- | --- |
| ![Ayuda rápida F1](docs/screenshot_ayuda_f1.png) | ![Victoria](docs/screenshot_gameover_victoria.png) |

## Multijugador (red local)

Desde **Multijugador** en el menú: un jugador **crea** la partida (elige modo de
victoria, tamaño de mapa, niebla de guerra, turnos máximos, tiempo por turno,
**zoom de batalla** —off / acordado / siempre— y puerto) y los demás se
**conectan** por IP. Todos esperan en la sala hasta marcar «Listo».

| Crear partida | Partida en red con chat |
| --- | --- |
| ![Crear partida en red](docs/screenshot_multiplayer_lobby.png) | ![Partida multijugador](docs/screenshot_multiplayer.png) |

Bajo el capó usa **lockstep determinista**: todos los clientes ejecutan el mismo
turno sobre el mismo paquete de órdenes y seed (el host es la autoridad, valida
propiedad y resincroniza ante cualquier divergencia). La consola inferior
integra el chat, estado de conexión y reloj de turno sin tapar el mapa.

## Multijugador por Internet (servidor dedicado)

Además del modo LAN, WOM incluye un **servidor dedicado** stand-alone (carpeta
`server/`, **solo stdlib** — sin pygame ni assets) que aloja un **lobby con
chat** y **múltiples partidas simultáneas**, actuando como autoridad sin ser
jugador.

```bash
python tools/pack_server.py                       # arma el paquete mínimo (dist/wom-server)
python -m server --config server.toml --check     # valida la instalación
python -m server --config server.toml             # corre el servidor
```

Diseño en [`docs/server.md`](docs/server.md); despliegue con `systemd` y
firewall en [`docs/server_deploy.md`](docs/server_deploy.md).

## Jugador LLM (modelo de lenguaje como rival)

Un **LLM puede jugar como rival** — tanto desde el menú (*Multijugador → Jugar
contra AI LLM*, con consola en vivo en `F2`) como conectándose por CLI a una
partida LAN hospedada:

```powershell
# Local con Ollama (sin API key)
.venv\Scripts\python tools\llm_client.py --provider ollama --model gemma3 --name Gemma

# Online (la API key se toma de la variable de entorno)
$env:ANTHROPIC_API_KEY = "sk-ant-..."
.venv\Scripts\python tools\llm_client.py --provider anthropic --model claude-opus-4-8 `
    --name Claude --thinking --effort high
```

Soporta **Ollama, LM Studio, OpenAI, Gemini y Anthropic** sin SDKs externos.
Diseño completo en [`docs/llm.md`](docs/llm.md).

## Cómo jugar

**Linux / macOS**
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

**Windows**
```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py
```

### Controles rápidos
- **Clic izquierdo**: seleccionar ejército o fuerte / trazar ruta de marcha.
- **Doble clic** en destino (o clic en el ejército): confirmar ruta y soltar foco.
- **Clic derecho**: borrar ruta / deseleccionar.
- **`1`–`4`** (con ejército seleccionado): cambiar postura (*Normal / Atrincherar / Marcha forzada / Emboscada*).
- **`D`** / **`Shift+clic`**: dividir ejército o transferir/fusionar tropas con uno adyacente.
- **Rueda / botón del medio / clic en minimapa**: zoom y paneo táctico.
- **En batalla táctica**: `1`–`4` formación, `Espacio` comenzar, arrastrar para seleccionar grupo, clic derecho mover/atacar, `H` aguantar, `A` todas, **`Q` / `W` / `E`** habilidades de comandante.
- **`Enter`**: fin del turno · **`G`**: guardar · **`F1`**: ayuda rápida · **`F2`**: consola LLM · **`M`**: música · **`T`**: chat en red · **`ESC`**: menú.

### Modo headless (sin ventana)

```bash
# Linux / macOS
.venv/bin/python main.py --headless --seed 42
.venv/bin/python main.py --headless --debug-ai

# Windows
.venv\Scripts\python main.py --headless --seed 42
.venv\Scripts\python main.py --headless --debug-ai
```

## Documentación

- [`docs/como_jugar.md`](docs/como_jugar.md) — guía completa para jugadores.
- [`docs/overhaul_v1.md`](docs/overhaul_v1.md) — resumen técnico del overhaul *Warriors of Metal* (Fases 1–6).
- [`docs/especificaciones.md`](docs/especificaciones.md) — especificación técnica y arquitectura del motor.
- [`docs/escenarios.md`](docs/escenarios.md) — formato `.wom` v2, editor hexagonal y escenarios oficiales.
- [`docs/multiplayer.md`](docs/multiplayer.md) — diseño del multijugador (lockstep determinista y zoom en red).
- [`docs/server.md`](docs/server.md) y [`docs/server_deploy.md`](docs/server_deploy.md) — servidor dedicado y despliegue.
- [`docs/llm.md`](docs/llm.md) — jugador LLM y backends.
- [`idea.md`](idea.md) — el documento original de la idea.

## Arquitectura

Separación estricta en capas — `wom/core/`, `wom/net/`, `wom/llm/`,
`wom/persistence/` y `server/` nunca importan `pygame` (verificado por tests):

```
wom/core/         lógica pura: hexgrid, mapa, ejércitos, turnos, batallas, visión, táctico
wom/ai/           jugadores IA estratégicos y tácticos
wom/ui/           pygame-ce: render hex, HUD acoplado, minimapa, VFX, atmósfera, editor, batalla
wom/net/          multijugador: lockstep determinista, lobby y servidor (sin pygame)
wom/llm/          jugador LLM: observación, acciones, backends y runner embebido
wom/persistence/  savegames JSON (v2), escenarios .wom (v2) y settings.json
server/           servidor online dedicado stand-alone (stdlib, sin pygame)
data/config/      balance en JSON (classes, game, ai, factions)
data/assets/      terrenos Dark Fantasy, edificios, spritesheets, retratos y SFX
data/fonts/       tipografías abiertas (Cinzel y Alegreya Sans)
data/scenarios/   pack de 4 escenarios oficiales (.wom v2)
```

## Tests y herramientas

```powershell
.venv\Scripts\python -m pytest tests -v                          # suite completa (654 tests)
$env:PYTHONPATH='D:\dev\WOM'; .venv\Scripts\python tools\simulate.py --games 60
$env:PYTHONPATH='D:\dev\WOM'; .venv\Scripts\python tools\build_assets.py
$env:PYTHONPATH='D:\dev\WOM'; .venv\Scripts\python tools\gen_sfx.py
$env:PYTHONPATH='D:\dev\WOM'; .venv\Scripts\python tools\build_scenarios.py
$env:PYTHONPATH='D:\dev\WOM'; .venv\Scripts\python tools\screenshot_m2.py
$env:PYTHONPATH='D:\dev\WOM'; .venv\Scripts\python tools\screenshot_battle.py
$env:PYTHONPATH='D:\dev\WOM'; .venv\Scripts\python tools\screenshot_multiplayer.py
```

## Build distribuible

```bash
pip install pyinstaller
pyinstaller wom.spec    # genera dist/wom/ (ejecutable + data/ + ffmpeg)
```

El bundle es portable: `saves/` y `settings.json` se crean junto al
ejecutable. El workflow de GitHub Actions ([`build.yml`](.github/workflows/build.yml))
corre los tests, compila en Windows, Linux y macOS (arm64) y publica el release
automáticamente al pushear un tag `v*`:

```bash
git tag -a v1.0.0 -m "WOM v1.0.0 — Warriors of Metal"
git push origin v1.0.0
```

## Autor

**Fabio Baccaglioni** — <fabiomb@gmail.com>
