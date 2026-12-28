# Cómo jugar a WOM — Warriors of Metal

Guía para jugadores nuevos. WOM es un juego de **estrategia militar 2D por turnos**
en un mundo Dark Fantasy: mové tus ejércitos sobre un **mapa hexagonal**, elegí tu
**facción**, administrá posturas y suministros, tomá fuertes y pueblos, y derrotá
a tus rivales (contra la IA o en multijugador humano/LLM de hasta 4 jugadores).

> Atajo dentro del juego: apretá **F1** en cualquier momento para abrir una ayuda
> visual rápida con lo esencial de esta guía.

---

## 1. Lo básico y la pantalla de juego

- La partida avanza por **turnos**. En tu turno das órdenes a tus ejércitos
  (moverlos, cambiar postura, crearlos, reorganizarlos) y cuando estás listo
  apretás **Fin del turno** (**Enter**). Recién ahí se ejecuta todo: primero se
  mueven los ejércitos, después se libran las batallas, se capturan los sitios,
  los fuertes producen tropas y los ejércitos se recuperan.
- No das órdenes "en vivo": las **planificás** durante tu turno y se resuelven
  todas juntas al terminarlo. El movimiento, las capturas, las bajas y los
  combates se muestran animados con efectos visuales y sonido.
- Cada jugador tiene un **color heráldico** (rojo J1, azul J2, verde J3,
  amarillo J4). Los sitios neutrales (sin dueño) llevan estandarte **gris**.
- Tu objetivo depende del **modo de victoria** elegido al crear la partida (ver
  §9). Por defecto se gana eliminando por completo a los rivales.

### El HUD acoplado (mesa de guerra)

La pantalla organiza la información sin tapar nunca el mapa:

- **Barra superior**: muestra el turno actual, el modo de victoria, el resumen
  de cada jugador/facción (escudo, tropas, fuertes, pueblos y comida) y los
  botones **Ayuda (F1)**, **Guardar (G)** y **Menú**.
- **Mapa hexagonal central**: vista limpia del campo de batalla estratégico con
  zoom y desplazamiento.
- **Consola inferior** (dividida en 3 zonas):
  - **Izquierda (Selección)**: al elegir un ejército ves su retrato, **Moral (XP)**,
    **Suministros**, desglose por clase, las **4 posturas (`1–4`)** y el botón
    **Dividir (D)**. Al elegir un fuerte ves su reserva y **Crear ejército**. Si
    no hay nada seleccionado, muestra la lista clicable de **Tus ejércitos**.
  - **Centro (Parte de Guerra / Chat)**: resumen de batallas del turno anterior
    y atajos útiles (en multijugador muestra el chat y el reloj de turno).
  - **Derecha (Mesa de mando)**: **minimapa hexagonal** interactivo (hacé clic
    para saltar con la cámara), aviso de órdenes/reservas y el botón dorado
    **FIN DEL TURNO (ENTER)**.

### El turno, paso a paso

El motor resuelve cada turno en este orden fijo:

1. **Órdenes** — lo que planificaste (rutas, posturas, creación, fusión/división).
2. **Movimiento** — cada ejército avanza por su ruta hasta agotar su velocidad.
3. **Batallas** — se resuelven los choques contra ejércitos enemigos.
4. **Captura** — quien quede sobre un fuerte/pueblo enemigo o neutral lo toma.
5. **Producción** — tus fuertes acumulan tropas en su reserva y los pueblos dan comida.
6. **Recuperación** — los ejércitos suben XP, aplican efectos de postura y reabastecen comida.
7. **Chequeo de victoria** — se evalúa si la partida terminó.

---

## 2. El mapa hexagonal y el terreno

El mapa es una **grilla hexagonal** donde cada casillero (hex) tiene **6 vecinos**
(Este, Noreste, Noroeste, Oeste, Suroeste y Sureste). Cada hex tiene un **terreno**
que afecta cuánto cuesta moverse por él y los bonus de combate:

| Terreno         | Costo de movimiento | Notas de combate |
|-----------------|---------------------|------------------|
| **Llanura**     | 1                   | Terreno abierto; favorece a caballeros y soldados. |
| **Bosque**      | 2                   | Cubre a partisanos y arqueros; estorba a la caballería. Apto para **emboscada**. |
| **Bosque ralo** | 1                   | Versión liviana del bosque (no frena el avance); cubre al partisano y estorba a caballero y arquero. Apto para **emboscada**. |
| **Montaña**     | 3                   | Lo mejor para arqueros y partisanos; pésimo para caballeros. Da **+1 visión** con niebla de guerra. |
| **Colina**      | 2                   | Montaña liviana: leve costo para todos; ventaja de combate para arqueros y partisanos. Da **+1 visión** con niebla de guerra. |
| **Pantano**     | 3 (1 si el ejército es solo de partisanos) | Frena a todos salvo a los partisanos (que además pelean mejor ahí); estorba a la caballería. Solo aparece junto al agua. Apto para **emboscada**. |
| **Agua**        | intransitable       | Solo se cruza por puentes. |
| **Puente**      | 1                   | Cruza el agua en **uno de 3 ejes** (E–O, NE–SO o NO–SE). |

**Puentes hexagonales:** existen tres orientaciones (**Este–Oeste**,
**Noreste–Suroeste** y **Noroeste–Sureste**). Cada puente es un **túnel de un
solo eje**: solo podés entrar y salir por sus dos extremos de orilla, nunca por
los cuatro lados laterales.

El costo de terreno importa porque cada ejército tiene una **velocidad** (puntos
de movimiento por turno): cruzar bosque o montaña gasta más puntos, así que
avanzás menos hexes por turno. Al trazar una ruta, el mapa marca con etiquetas
**`T1`**, **`T2`**, **`T3`…** exactamente hasta qué hex llega tu ejército al
final de cada turno.

---

## 3. Sitios: fuertes y pueblos

Hay dos tipos de sitios que se pueden poseer, marcados con una **bandera** del
color de su dueño (gris si es neutral):

### Fuertes 🏰
Son el corazón de tu economía militar:
- **Producen tropas**: cada turno acumulan tropas en su **reserva** (hasta un
  máximo). Esas tropas no salen solas al mapa.
- Para sacarlas, seleccioná el fuerte y usá **"Crear ejército"**: nace un
  ejército nuevo con las tropas de la reserva.
- Un ejército propio parado sobre tu fuerte **se reabastece** automáticamente:
  rellena sus tropas desde la reserva hasta el tope (cuesta comida de tu stock).
- En defensa, estar sobre un fuerte da un **bonus de defensa fuerte** (×1.5).
- Un ejército parado en un fuerte **nunca se retira**: la retirada solo pasa en
  campo abierto. Para desalojar a quien defiende un fuerte hay que destruirlo.
- **Capturar un fuerte enemigo destruye su reserva.** Negar producción al rival
  es tan valioso como ganarla vos.

### Pueblos 🏘️
Son apoyo logístico:
- Aportan **comida** a tu stock cada turno (la comida alimenta a tus ejércitos).
- Un ejército propio parado en un pueblo **rellena su comida** directo, sin
  gastar stock.
- En defensa dan un bonus menor que el fuerte (×1.2).
- No producen tropas.

Tomar un sitio es simple: terminá el turno con un ejército tuyo **encima** de un
sitio enemigo o neutral y pasa a ser tuyo.

---

## 4. Los ejércitos

Un ejército es un grupo de tropas que se mueve por el mapa como una sola pieza.
Lo definen:

- **Composición**: cuántas tropas tiene de cada clase (máximo **100** en total).
  En el mapa, cada ejército muestra **micro-barras de composición** bajo su
  ficha para leer de un vistazo qué mezcla de clases lleva.
- **XP (experiencia / moral)**: arranca en 100. Sube quedándose quieto y baja al
  pelear. Si llega a **0, el ejército se destruye**. La XP también multiplica su
  poder de combate, así que un ejército desgastado pega menos.
- **Comida**: de 0 a 100. Baja unos puntos cada turno y se rellena en pueblos o
  fuertes propios. Poca comida también baja su eficiencia en combate.
- **Rutas y planificación**: al trazar el camino de un ejército, verás etiquetas
  **`T1`, `T2`, `T3`…** indicando hasta dónde llega en cada turno. Si el destino
  apunta a un enemigo, aparece el **predictor de combate** (de *Victoria
  probable* a *Desfavorable*) teniendo en cuenta el terreno desde el cual vas a
  atacar, tu facción, posturas y si llevás arqueros contra un fuerte.

> En resumen: la XP es a la vez la "vida/moral" del ejército y un multiplicador
> de fuerza. Reabastecer comida y descansar para recuperar XP es parte de la
> estrategia, no un detalle.

### Posturas de ejército (teclas `1–4`)

Con un ejército seleccionado podés cambiar su postura usando las teclas **`1` a
`4`** o los botones de la consola inferior:

| Tecla | Postura | Efecto | Notas |
| :---: | :--- | :--- | :--- |
| **`1`** | **Normal** | Movimiento y combate estándar. | Postura inicial de todo ejército. |
| **`2`** | **Atrincherar** | **+25 % defensa** (`×1.25`) en campo abierto o pueblo y **+2 XP** extra por turno. | Velocidad `0` (inmóvil). No se acumula sobre el bonus de fuerte. |
| **`3`** | **Marcha forzada** | **+1 velocidad** por turno. | Consume **−8 comida** y **−4 XP** extra cada turno; se cancela sola si bajás de 20 comida o 25 XP. |
| **`4`** | **Emboscada** | **+20 % poder defensivo** (`×1.20`) y **sigilo** bajo niebla de guerra (solo te descubren a 1 hex de distancia). | Velocidad `0`. Solo en **bosque**, **bosque ralo** o **pantano** (fuera de fuertes y pueblos). |

### Velocidad
La velocidad del ejército es la de **su clase más lenta** (modificada por su
postura). Un ejército mixto con soldados (velocidad 3) y caballeros (velocidad 6)
se mueve a 3: la caballería no "corre" si va acompañada de infantería lenta.

### Reorganizar ejércitos
- **Fusionar / transferir**: con un ejército seleccionado, **Shift+clic** sobre
  otro propio aledaño abre un cuadro para pasarle tropas (todo, o solo una parte
  por clase).
- **Dividir**: con un ejército seleccionado, botón **"Dividir ejército"** (o
  tecla **D**) para separar parte de las tropas en un ejército nuevo en un hex
  libre vecino.

---

## 5. Facciones de *Warriors of Metal*

Al crear una partida nueva (o en los escenarios oficiales) cada jugador puede
elegir una de las cuatro órdenes del continente — o jugar **Sin facción**
(clásico):

| Facción | Ventaja de combate | Ventaja estratégica |
| :--- | :--- | :--- |
| **Guardia de Hierro** | **+10 % defensa** a Soldados | **+15 % recuperación de XP** en fuertes propios |
| **Horda Carmesí** | **+12 % ataque** a Caballeros | **+2 comida** inicial |
| **Cazadores del Bosque** | **+12 % ataque** a Arqueros | **+1 radio de visión** (en ejércitos y fuertes) |
| **Hijos del Pantano** | **+15 % ataque y defensa** a Partisanos | **+15 % producción de tropas** en fuertes |

---

## 6. Tipos de tropa y cuándo conviene cada una

Hay cuatro clases. Cada una tiene **velocidad, ataque y defensa**, además de
bonus según el **terreno** y según **contra qué clase** pelea. No hay una clase
"mejor": el truco es usar cada una donde brilla.

| Clase            | Vel | Atq | Def | Fuerte en…            | Castiga a…            |
|------------------|----:|----:|----:|-----------------------|-----------------------|
| **Partisano**    | 4   | 4   | 3   | Bosque, montaña       | Soldado               |
| **Soldado a pie**| 3   | 6   | 6   | Llanura               | Caballero             |
| **Caballero**    | 6   | 8   | 5   | Llanura               | Arquero               |
| **Arquero**      | 3   | 7   | 3   | Montaña, bosque       | Soldado, partisano    |

### Cómo leer la tabla en contexto

- **Partisano** — barato y escurridizo. Pega flojo en campo abierto (penalizado
  en llanura) pero se crece en **bosque** (×1.5) y **montaña** (×1.3), y le gana
  bien al soldado. Ideal para hostigar y defender terreno difícil.
- **Soldado a pie** — la columna vertebral: ataque y defensa parejos y altos. Va
  cómodo en **llanura** y le gana al caballero. Es tu tropa de línea y la mejor
  para **aguantar** posiciones (gran defensa, sobre todo dentro de un fuerte).
- **Caballero** — el martillo. Mucho ataque y **velocidad 6** para cruzar el
  mapa rápido. Domina en **llanura** (×1.4) y aplasta arqueros (×1.5), pero el
  **bosque y la montaña lo frenan en seco** (×0.6 y ×0.5): nunca lo metas a
  pelear ahí. Úsalo para flanquear y cazar arqueros en campo abierto.
- **Arquero** — alto ataque, defensa frágil. Brilla en **montaña** (×1.3) y
  castiga a soldados y partisanos. Su rasgo especial: **ignora el bonus de
  fuerte** del defensor, así que es la mejor pieza para **asaltar un fuerte**
  (pelea 1:1 contra la guarnición, como si las murallas no existieran). En campo
  abierto es vulnerable a la caballería.

### Triángulo de ventajas (regla rápida)

```
   Soldado  ──vence a──▶  Caballero
      ▲                       │
      │                       │ vence a
  vence a                     ▼
   Arquero  ◀──vence a──  (y al partisano)
```

- ¿Te atacan con caballería? Respondé con **soldados**.
- ¿El rival se atrinchera con soldados? Mandá **arqueros**.
- ¿Hay arqueros sueltos en campo abierto? **Caballería** encima.
- ¿Tenés que pelear en bosque o montaña? **Partisanos y arqueros**, nunca
  caballería.

La mayoría de los ejércitos conviene que sean **mixtos**: así el bonus contra
una clase enemiga se promedia según la composición del rival, y no quedás
desnudo ante un counter.

---

## 7. Niebla de guerra

La **Niebla de guerra** es una opción activable al crear una partida nueva, en
multijugador, en el editor y en escenarios específicos (como *El Bosque de
Sombras* y *La Guerra de los Cuatro Clanes*):

- **Hexes no explorados**: quedan cubiertos en tinieblas hasta que alguna unidad
  o sitio tuyo los descubra.
- **Hexes explorados (sin visión activa)**: ves el terreno y los sitios, pero no
  los movimientos de ejércitos enemigos que pasen por ahí.
- **Radios de visión**:
  - **Fuerte propio**: **3 hexes** (`+1` si sos *Cazadores del Bosque*).
  - **Pueblo propio**: **2 hexes**.
  - **Ejército propio**: **2 hexes** base, más:
    - **+1 hex** si lleva al menos un **Partisano** (explorador).
    - **+1 hex** si está parado en **Montaña** o **Colina** (ventaja de altura).
    - **+1 hex** si jugás con **Cazadores del Bosque**.
- **Sigilo de emboscada**: un ejército enemigo en postura **Emboscada** (`4`)
  dentro de bosque, bosque ralo o pantano permanece **invisible** aunque esté
  dentro de tu radio de visión, y recién se revela cuando un ejército, fuerte o
  pueblo tuyo se acerca a **1 hex** de distancia.

---

## 8. Cómo funcionan las batallas

Una batalla se dispara cuando un ejército intenta **entrar al hex de un
enemigo** (los ejércitos nunca comparten casillero). Cada bando pelea desde su
propio hex, con el bonus de su propio terreno; el defensor suma además el bonus
de fuerte, pueblo o postura si corresponde.

Antes de confirmar una ruta hacia un enemigo, el **predictor de combate** te
muestra la expectativa del choque (*Victoria probable*, *Ventaja*, *Parejo*,
*Arriesgado* o *Desfavorable*) evaluada desde el hex de ataque.

El sistema calcula el **poder** de cada bando combinando:

- Cantidad de tropas × su ataque (atacante) o defensa (defensor).
- Bonus contra las clases enemigas presentes, bonus de **terreno** y de **facción**.
- Estado del ejército: **comida** y **XP** (cuanto más bajos, menos poder).
- Bonus defensivo por **fuerte** (`×1.5`), **pueblo** (`×1.2`) o postura
  (**Atrincherar** `×1.25` fuera de fuerte, **Emboscada** `×1.20`).
- Un pequeño factor de azar.

Según la **proporción de poderes** el choque puede terminar en victoria clara,
retirada de uno de los bandos o empate. Toda batalla cuesta tropas y XP a ambos
lados; el que pierde o se retira paga más. Recordá: **quien defiende un fuerte
no se retira nunca** — hay que aniquilarlo para echarlo.

**Para asaltar un fuerte bien defendido, los arqueros son clave**: anulan el
bonus de las murallas para su parte del ataque.

### Zoom de batalla (combate en tiempo real)

En **partida individual**, cada vez que se produce una batalla tuya el juego te
pregunta: **«Dirigir batalla» (tecla Z)** o **«Auto-resolver» (tecla A)**. En
**multijugador**, el host también puede habilitarlo desde las reglas de la sala
(*Siempre* o *Por acuerdo*).

Si dirigís la batalla, entrás a un **campo táctico 2.5D en tiempo real** donde
tus tropas se despliegan como unidades con sombra de contacto, anillo de color
del dueño y su cantidad de tropas:

- **Preparación y formaciones**: arranca con una cuenta regresiva (10 s) en la
  que tus fichas aguantan la posición. Elegís la formación con **`1` Línea**,
  **`2` Clásica**, **`3` Compacta** o **`4` En V**, y comenzás con **Espacio**
  (o al llegar el contador a 0).
- **Control táctico**: clic o arrastrar recuadro para seleccionar (**`A`** todas);
  **clic derecho** en campo para mover o sobre un enemigo para atacar; **`H`**
  aguantar posición; **`ESC`** pausar.
- **Obstáculos según el terreno** (en campo abierto):
  - **Arboledas** (bosque / bosque ralo): dan **−15 % daño recibido** a
    partisanos y arqueros, pero frenan a los caballeros al 65 % de velocidad.
  - **Riscos** (montaña / colina): bloquean el paso directo y otorgan **+15 %
    daño** por altura a los arqueros apostados cerca.
  - **Ciénagas** (pantano): ralentizan al 60 % a todas las tropas excepto
    partisanos.
- **Asalto a fuerte**: si el defensor está en un fuerte, el campo tiene
  **murallas y una puerta**; los arqueros disparan flechas parabólicas por
  encima de las murallas.
- **Carga de caballería y flanqueo**:
  - Un **Caballero** que galopa en terreno despejado carga impulso y, al chocar,
    asesta una **Carga (`×1.45` daño)** que además golpea la moral rival.
  - Atacar cuerpo a cuerpo por la espalda de una ficha enemiga cuenta como
    **Flanqueo (`×1.25` daño)** y también reduce su moral.
- **Moral visible (`0..100`)**: cada bando tiene una barra de moral arriba. Si
  se desploma por bajas, cargas y flanqueos hasta el umbral de quiebre, ese
  ejército huye del campo (excepto defensores dentro de un fuerte).
- **Habilidades activas de comandante (`Q`, `W`, `E`)**: disponibles en la barra
  inferior (la IA también las usa según su nivel):
  - **`Q` — Muro de Escudos** (5 s / 18 s recarga): tus Soldados y Partisanos
    reciben **−35 % de daño**.
  - **`W` — Salva de Flechas** (4.5 s / 20 s recarga): tus Arqueros disparan
    mucho más rápido (**−38 %** tiempo entre descargas).
  - **`E` — Grito de Guerra** (5 s / 22 s recarga): todas tus fichas ganan
    **+20 % daño**, **+25 % velocidad** y **+12 moral** al instante.

Cuando un bando es aniquilado o se quiebra, la batalla termina y el resultado
(bajas, XP, retirada) se aplica igual que una batalla normal. En partida
individual podés tocar **«Auto-resolver»** en cualquier momento para que el
motor termine el combate.

---

## 9. Cómo se gana y Escenarios oficiales

El modo de victoria se elige al crear la partida:

- **Total** (por defecto): ganás cuando los rivales se quedan **sin ejércitos y
  sin fuertes**. Eliminación completa.
- **Banderas**: ganás cuando controlás **todas las banderas** del mapa (los
  fuertes y pueblos marcados con bandera).
- **Tiempo**: al llegar al **turno límite**, gana quien tenga más **territorio**
  (fuertes + pueblos); si hay empate, decide quién tiene más tropas.

En cualquier modo, si dejás a tus rivales sin ejércitos ni fuertes, ganás al
instante.

### Escenarios oficiales

Desde el menú principal entrá en **Escenarios** para jugar cuatro batallas
diseñadas a mano con mapa hexagonal, facciones y objetivos propios:

1. **El Paso de Hierro** (*24×16 · 2P · Total*): Guardia de Hierro vs Horda
   Carmesí por dos pasos de montaña y dos puentes sobre el río negro.
2. **El Bosque de Sombras** (*26×18 · 2P · Banderas · Niebla de guerra*):
   Cazadores del Bosque vs Hijos del Pantano entre bosques, ciénagas y
   emboscadas.
3. **El Asedio de la Ciudadela** (*24×16 · 2P · Tiempo · IA Difícil*): defensa
   asimétrica atrincherada en una isla fluvial rodeada por tres puentes.
4. **La Guerra de los Cuatro Clanes** (*32×22 · 4P todos contra todos ·
   Banderas · Niebla de guerra*): los cuatro clanes compiten por la fortaleza
   central entre los lagos malditos.

### Opciones de Video y Efectos atmosféricos

En **Opciones → Video** podés ajustar resolución, inicio maximizado y activar o
desactivar los **Efectos atmosféricos** (brasas flotantes, veladura nocturna y
brillo aditivo en fuertes, pueblos y combates), guardado al instante en
`settings.json`.

---

## 10. Por dónde empezar (tu primera partida)

1. **Encontrá tu ejército inicial.** Al empezar, unos anillos amarillos señalan
   dónde está. Hacé clic para seleccionarlo.
2. **Mirá el mapa.** Ubicá los fuertes y pueblos cercanos, sobre todo los
   **neutrales o grises**: son los más fáciles de tomar primero.
3. **Mandá tu ejército a un fuerte cercano.** Con el ejército seleccionado,
   hacé clic en el destino para trazar la ruta. Terminá el turno y, al llegar y
   quedarte encima, lo capturás.
4. **Producí tropas.** Una vez que tengas un fuerte, cada turno acumula tropas en
   su reserva. Seleccionalo y usá **"Crear ejército"** para sacarlas al mapa.
5. **Cuidá tu economía.** Tomá **pueblos** para tener comida y no quedarte sin
   reabastecimiento. Reabastecé ejércitos gastados parándolos en tus fuertes/pueblos.
6. **Armá ejércitos con criterio.** Mezclá clases y mandá la tropa correcta al
   terreno correcto (caballería en llanura, partisanos/arqueros en bosque y
   montaña, arqueros para asaltar fuertes).
7. **Defendé tus fuertes.** Un ejército sobre tu fuerte no se retira y defiende
   con bonus: es tu mejor posición para aguantar un ataque.
8. **Avanzá hacia el rival.** Cuando tengas ventaja, presioná sus fuertes para
   cortarle la producción y cumplir la condición de victoria.

---

## 11. Controles

| Acción                              | Cómo |
|-------------------------------------|------|
| Seleccionar ejército / fuerte       | Clic izquierdo |
| Trazar ruta (con ejército elegido)  | Clic en el destino (clics sucesivos agregan tramos; muestra `T1`, `T2`… y predictor) |
| Confirmar ruta / soltar selección   | Clic en el ejército, doble clic en el destino, o ESC |
| Cancelar ruta                       | Clic derecho |
| Cambiar postura del ejército        | **1** Normal · **2** Atrincherar · **3** Marcha forzada · **4** Emboscada |
| Fusionar / transferir tropas        | Shift+clic en dos ejércitos propios aledaños |
| Dividir ejército                    | Botón "Dividir ejército" o tecla **D** |
| Crear ejército (fuerte elegido)     | Botón "Crear ejército" |
| Fin del turno                       | Botón "Fin del turno" o **Enter** |
| Dirigir / auto-resolver una batalla | Tecla **Z** (zoom) / **A** (auto) en el aviso de batalla |
| En el combate: comenzar             | **Espacio** (tras ordenar a tus tropas en la preparación) |
| En el combate: formación            | **1** línea · **2** clásica · **3** compacta · **4** en V (durante la preparación) |
| En el combate: habilidades          | **Q** Muro de Escudos · **W** Salva de Flechas · **E** Grito de Guerra |
| En el combate: seleccionar          | Arrastrar recuadro, clic en unidad, **A** todas |
| En el combate: mover / atacar       | Clic derecho (campo / enemigo); **H** aguantar; **ESC** pausa |
| Guardar partida                     | Botón "Guardar" o tecla **G** |
| Zoom / saltar con minimapa          | Rueda del mouse / clic en el minimapa hexagonal |
| Desplazar el mapa (con zoom)        | Mouse al borde, o arrastrar con botón del medio |
| Reproductor de música               | Tecla **M** |
| Esta ayuda                          | Tecla **F1** |
| Volver al menú                      | **ESC** (pide confirmación) |

¡A jugar! 🚩
