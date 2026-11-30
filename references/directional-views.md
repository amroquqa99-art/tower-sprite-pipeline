# Frente, espalda, tres cuartos y giros caminando

El usuario proporciona el personaje, la acción y la vista. Codex identifica la orientación inequívoca de la guía y maneja los archivos de trabajo. Si una petición de perfil o tres cuartos admite dos lados después de inspeccionar la guía, pide sólo el lado que falta.

## Qué producir

| Pedido | Clips | Cadencia predeterminada |
|---|---|---|
| «Correr de manera salvaje hacia la derecha» o una carrera hacia la izquierda | Una carrera lateral que conserva la intensidad solicitada | 8 × 100 ms, en bucle |
| Caminata de frente, de espaldas o en tres cuartos | Una caminata en el sitio | 8 × 100 ms, en bucle |
| Ataque frontal, de espaldas o en tres cuartos | Un ataque desde la vista indicada | 8 × 150 ms, una vez |
| Gira caminando desde un lateral a frente o espalda, o a la inversa | Un giro con dos guías | 8 × 100 ms, una vez |
| Camina de perfil, gira hacia mí y ataca | Caminata, giro, ataque y una vista previa de la cadena | Cada clip conserva su cadencia |

En vista trasera el personaje mira hacia el fondo y golpea o camina alejándose. Si pide caminar hacia atrás mirando a cámara, aclara esa acción distinta. En un ciclo frontal el personaje camina en el sitio, el juego mueve su posición. El zoom y el cuerpo conservan su escala. Las direcciones de tres cuartos son `front_left`, `front_right`, `back_left` y `back_right`. Un golpe individual termina en recuperación. El giro lateral ↔ profundidad pasa por el ángulo intermedio correspondiente mientras los pies siguen caminando.

```text
python scripts/generic_sprite_workflow.py plan --request "camina de perfil, gira hacia mí y ataca" --source-orientation left
python scripts/generic_sprite_workflow.py plan --request "ataque de espalda"
```

Si la petición cambia la cantidad o la cadencia, el agente las pasa al planificador como `--frames` y `--frame-ms`. Por ejemplo, `plan --request "correr hacia la derecha" --frames 6 --frame-ms 80` planifica seis cuadros de 80 ms.

El plan enumera las vistas y las acciones en orden. Si dos pedidos contiguos saltan de vista sin un giro, conserva sus clips independientes y señala la unión en `discontinuous_joins`. Sólo compone cadenas con orientaciones compatibles. Un pedido individual abre un único objetivo de animación. Reutiliza clips ya aprobados del mismo personaje cuando coincidan acción, vista, duración y apoyos. Para una secuencia abre los objetivos pendientes dentro del mismo presupuesto. El comando de planificación es local.

## Controles de movimiento

En el cierre de una caminata, compara el cuadro 8 con el 1 y con el siguiente apoyo real del video fuente. Para un ataque, distingue la preparación, el instante de contacto y la recuperación al reproducir el GIF a tamaño de juego. La [mordida del lobo](../examples/wolf-bite/approved.gif) cierra en el cuadro 6 y comienza a recuperarse en el 7. En el [tajo del zombi](../examples/zombie-sword/approved.gif) se conservan la boca abierta con variación, los dientes mellados y la textura de la capucha. Las caminatas de la guardiana y el jabalí permiten revisar el cierre de bucle. [Arte y reproducción local](../examples/README.md)

## Guías de una pose

Busca por SHA-256 del PNG original, orientación y fase de apoyo. La vista frontal sirve a la caminata y al ataque del mismo personaje si su postura es apropiada. Un giro necesita dos apoyos compatibles, también cuando se solicita solo. Nunca solicita caminatas de relleno. El inicio y el final presentan ángulos distintos, con el mismo apoyo anatómico acordado. En una pata oculta emplea las señales visibles de carga y nombra la incertidumbre. Si la carga o el equipo no se distinguen, usa otra pose verificable.

Si falta una guía, cotiza una edición de una pose desde el original. En FAL usa el objetivo independiente `action=view_guide`, `orientation=<vista>`, `requirements={"frames":1,"guide_generation":"single_pose_v1"}`. La vía gestionada usa Nano Banana 2 Edit, una imagen cuadrada 2K, con la cámara, el apoyo y las manos en `--description`. La reserva ordinaria incluye una limpieza contingente que se libera al recuperar el PNG de esta operación. La producción de la guía termina en `GUIDE_IMAGE_READY`. El PNG todavía requiere la revisión de abajo. Reabre por manifiesto ante una interrupción.

```text
python scripts/generic_sprite_workflow.py generate --source ORIGINAL.png --action view_guide --orientation front --description "..." --task-manifest TASK --target-id guide-front --max-generation-attempts 1 --max-cost-usd 0.13
python scripts/sprite_view_guides.py --original ORIGINAL.png --guide POSE.png --review OBSERVACION.json --library BIBLIOTECA
```

Devuelve la guía al lienzo original con una sola transformación uniforme, sin estirar ejes. Comprueba los rasgos faciales o dorsales que identifican la vista, el diseño, el equipo y la silueta. El archivo de observación contiene estos campos:

- `original_sha256`, `guide_sha256`, `source_orientation`, `orientation` y `support`. Los apoyos incluyen `left_contact`, `right_contact`, `left_passing`, `right_passing`, los contactos diagonales o anteriores de cuadrúpedos y `neutral`. Una postura neutra sólo se admite para un clip sin giro.
- `identity`, `angle` y `support_observation` describen lo visto en el PNG y en la pose.
- `anchors` contiene dos referencias corporales homólogas comparables entre los ángulos. Cada una identifica `name`, `original:[[x1,y1],[x2,y2]]` y `guide:[[x1,y1],[x2,y2]]`. La comprobación local admite hasta el mayor de 1 píxel y el 3 % de cada longitud. Comprueba a resolución nativa las referencias y cuánto ocupan en el cuerpo. Un arma que apunta en profundidad puede acortarse en pantalla.
- `equipment` enumera cada objeto con `item`, `original_limb`, `guide_limb` y `observation`. Nombra la mano o extremidad del personaje. Una lista vacía corresponde a una criatura sin equipo sujeto. Al pasar de frente a espalda pueden invertirse las posiciones en pantalla.

El registro identifica por contenido tanto las medidas y las manos como la foto exacta. Una pose frontal neutra puede servir para caminar y atacar. Si la caminata ya estaba pedida, un cuadro de apoyo verificable del mismo video puede convertirse en el extremo del giro después de comprobar sus dos medidas y el agarre. Registra la procedencia, el índice del cuadro y cualquier traslación aplicada. En un clip fijo, el buscador prefiere una pose neutra registrada. En un giro toma el apoyo no neutro común entre las dos vistas cuando hay una sola opción. Si quedan varias poses igualmente adecuadas, elige la apropiada con `--support` o `--start-guide` y `--end-guide` apuntando a sus recibos. El giro verifica ambos archivos al preparar, al enviar y al reanudar. El SHA del personaje original conserva la identidad del objetivo.

## Animar y revisar

Usa un objetivo por clip en la contabilidad compartida. `requirements` del giro incluye obligatoriamente `start_orientation`, además de cuadros y cadencia acordados. Los objetivos de ataque y caminata emplean su propia orientación. La interfaz normal acepta el pedido natural y las observaciones de la fuente. Para un giro explícito, `--action walk_turn --start-orientation left --orientation front` equivale a la frase natural.

```text
python scripts/generic_sprite_workflow.py generate --source ORIGINAL.png --request "ataque frontal descendente con espada" --subject-file SUJETO.json --guide-library BIBLIOTECA --task-manifest TASK --target-id attack-front
python scripts/generic_sprite_workflow.py generate --source ORIGINAL.png --request "gira caminando de izquierda a frente" --subject-file SUJETO.json --guide-library BIBLIOTECA --task-manifest TASK --target-id turn-left-front
```

Incluye `attack_method` en el perfil del ataque. Para estas vistas, la ruta automática de caminata, ataque y giro usa H3. El giro requiere video. Una hoja estática solicitada explícitamente usa su PNG suministrado como condicionamiento y su propia revisión. Las ejecuciones históricas conservan las decisiones selladas.

En `RAW_REVIEW_REQUIRED`, mira el video completo y las poses seleccionadas antes de limpiar. En la caminata frontal o trasera identifica contactos opuestos, cruce, transferencia y cierre. En el ataque localiza preparación, impacto único apoyado por el tronco y recuperación. En cada giro verifica extremos, ángulo intermedio, centro, apoyos y mano de los objetos. El informe usa los identificadores, índices y comprobaciones devueltos por `inspect`. Para el giro, `turn_views` vincula las fases `turn_start`, `turn_mid` y `turn_end` con sus orientaciones. El apoyo y la mano de cada objeto se comprueban en esos tres cuadros, incluida la reaparición tras una oclusión. El inicio y el final deben estar en los extremos de la selección. Ajusta la selección con `select-frames` si el video contiene una fase mejor. Si falla el video, registra el defecto y libera la limpieza. Revisa después las medidas y el movimiento en el GIF alineado a su cadencia real.

## Identidad y textura entre vistas

Recorta un rasgo distintivo y su material contiguo a tamaño nativo en el PNG original, un clip aceptado, la guía de la nueva vista, las poses del video y el GIF decodificado. Usa la misma escala de visualización. Compara la guía frontal con el frontal y examina el giro en la entrada, el ángulo intermedio y la salida. En el ataque incluye preparación, impacto y recuperación. Si la cámara oculta la cara, sigue otra marca visible del mismo personaje.

En una cara expuesta, observa el perfil de las órbitas, la anchura y la altura de la abertura de la boca, los dientes y la silueta de la mandíbula. Registra la expresión propia del personaje y la variación que la acción exige. En un mordisco corresponde una mandíbula móvil. Para la textura, contrasta manchas de tela, grupos de píxeles, reflejos en el hueso o el metal y su tamaño respecto a la cabeza. Registra por separado la aprobación del movimiento y la continuidad visual.

Si el desenfoque de un impulso borra los ojos o el hocico, examina los cuadros contiguos del mismo video a tamaño nativo. Sustituye el cuadro cuando la pose vecina conserve la fase y el dibujo. Vuelve a comprobar la transición completa hasta el cierre de la mandíbula. En una guía de espaldas compara un rasgo que sí se vea, como la trama de la capucha o la cara interior del escudo. Al recuperar la textura desde el original, elige una muestra que contenga sólo el material y comprueba que el retoque conserve el número de ojos, dientes u otros rasgos cercanos.

Contrasta también los colores pequeños del GIF decodificado con los mismos píxeles del PNG exportado. En el lobo frontal, los ojos ámbar se volvieron grises durante la codificación. Si confirmas una pérdida así, puedes añadir `"gif_palette": "max_coverage"` a las anotaciones de `align` y generar un derivado local desde los mismos PNG. Verifica el color recuperado, las sombras dominantes, el alfa, los tiempos y la geometría de los ocho cuadros. La paleta de mayor cobertura puede aumentar el error en tonos frecuentes. Guarda ambas observaciones con el caso.

Para cada nuevo perfil compatible, el agente toma del PNG original dos observaciones para `subject.appearance`. `features` describe un rasgo visible y la expresión o variación propia de la acción. `surface` describe el acabado de un material visible. Integra ambas en la descripción al preparar una guía. Las dos pasan al prompt del movimiento. En los videos y hojas con este perfil, la revisión comprueba que las observaciones de `identity_features` y `surface_detail` cubran las poses seleccionadas antes de la limpieza. Identificar el defecto en la imagen sigue requiriendo inspección visual.

Para reutilizar una guía en un pedido con `subject.appearance`, su observación registrada incorpora `appearance.features` y `appearance.surface`. Describe qué coincide en ese PNG y qué queda oculto en la vista. Si existe la imagen y falta esa comparación, `VIEW_GUIDE_APPEARANCE_REVIEW_REQUIRED` devuelve el control antes de cotizar o enviar el video. Revisar el PNG existente es una operación local. Cuando la comparación resulta favorable, registra la observación ampliada para la misma imagen. Una guía con una discrepancia visible requiere corregirse antes de usarla como referencia.

En el zombi, la guía frontal ya mostraba dientes más uniformes y menos manchas en la capucha. El video del ataque cerraba la boca y el GIF conservaba ese cierre.

## Retoque local con movimiento aprobado

Usa el PNG original para los colores y las marcas del dibujo. Registra el clip aceptado y la geometría visible de la nueva vista. Marca en cada pose el área que pertenece al rasgo y protege el contorno, el equipo que cruza por delante y el resto del personaje. Adapta el dibujo a la orientación y al escorzo. Si una cara pasa de perfil a frente, comprueba dónde caen ambas órbitas y cómo gira la mandíbula. Conserva la variación de la expresión que pidió el usuario.

Exporta copias con los mismos cuadros, duraciones y modo de reproducción. Conserva el canal alfa completo de cada PNG, incluida la transparencia parcial dentro del dibujo. En el GIF usa los colores disponibles en cada cuadro para retocar sólo la región marcada. Al reabrir ambos formatos comprueba el alfa en todo el lienzo y la igualdad de píxeles fuera de las máscaras. Revisa los recortes junto al original y reproduce la secuencia a su cadencia para comprobar el giro, el impacto y los empalmes. Registra las medidas por cuadro junto con las imágenes, las fuentes exactas y el coste.

En el piloteo del zombi, la abertura central en el impacto pasó de 0 a 28 px y la caminata lateral aprobada conservó sus ocho cuadros. La revisión incluye la mandíbula en recuperación y el cruce de la espada sobre la capucha.

## Montaje local de clips aprobados

El plan de composición identifica las entregas exactas y el punto de registro común en coordenadas enteras del lienzo original. Para mantener ese punto en el centro horizontal del GIF aunque los clips traigan márgenes distintos, usa `center_pivot_x: true`. El ajuste añade margen transparente por igual a toda la secuencia y conserva la posición vertical. El pivote de cada clip corresponde al mismo punto de registro. La traslación es constante por clip y preserva el rebote. Ejemplo esquemático de una entrada:

```json
{
  "schema": "sprite_sequence_v1",
  "center_pivot_x": true,
  "pivot_reference": {"landmark": "Centro de apoyo alineado con la pelvis", "source_point": [120, 220]},
  "clips": [
    {"run_manifest": ".../walk/run-manifest.json", "artifact_set_sha256": "<SHA de inspect>", "pivot": [120, 220]},
    {"run_manifest": ".../turn/run-manifest.json", "artifact_set_sha256": "<SHA de inspect>", "pivot": [120, 220]}
  ]
}
```

```text
python scripts/sprite_sequence.py compose --plan PLAN.json --output CARPETA
python scripts/sprite_sequence.py review --plan PLAN.json --output CARPETA --report OBSERVACION.json
python scripts/sprite_sequence.py inspect --plan PLAN.json --output CARPETA
```

En un ciclo aprobado, `entry_frame` elige el primer cuadro de la vista previa (numeración desde 1). Esto permite enlazar con el siguiente apoyo del ciclo en el punto de unión. Conserva cada cuadro y su duración recorriendo el ciclo en orden. Los giros y ataques reproducidos una vez empiezan en el cuadro 1.

Conserva los clips individuales. En el montaje compara dos poses reales a cada lado de cada unión, los apoyos, la continuidad del cuerpo y las manos. Un contacto repetido que coincide exactamente se cuenta una sola vez en el empalme. Revisa a velocidad de juego los contactos visualmente parecidos que no coinciden píxel por píxel. Una observación de empalme fallido requiere elegir un clip o fase compatible. Registra por separado cada combinación de acción, anatomía y vista que haya tenido un GIF efectivamente revisado.

## Corregir un clip de una secuencia

Guarda la valoración del usuario por clip junto a su huella, el problema visto y los tramos que aprobó. Para una caminata que se percibe rígida, reproduce el ciclo en solitario y al entrar en el giro. Compara la carga sobre los pies, el cruce de las piernas y el movimiento del hombro, la capa o el equipo respecto al torso. Si tienes el video original y su hoja limpia, prueba si contienen un paso más legible. Conserva el ángulo acordado y compara dos medidas corporales con el PNG. Si la articulación o el arma quedan ocultas, describe cuándo desaparecen y reaparecen. La amplitud del balanceo depende del personaje.

Al reemplazar un clip, copia las propiedades `canvas` y `pivot` del `sequence.json` anterior al campo `retained_layout` del nuevo plan. El compositor exige espacio para cada cuadro con ese registro. Reutiliza las entradas exactas de los clips aceptados, revisa el nuevo empalme con dos poses a cada lado y compara los píxeles decodificados y las duraciones del tramo conservado. En el caso del zombi, el usuario pidió mantener el ángulo oblicuo del PNG y corregir la rigidez del primer ciclo.

## Evidencia del piloto equipado

El piloto del 26 de noviembre de 2026 produjo y revisó tres GIF del zombi equipado. La caminata frontal alternó el pie derecho e izquierdo en los cuadros de análisis 23 y 43 y volvió al derecho en el 63. El tajo frontal precisó una nueva selección del mismo video para conservar la punta de la espada durante la preparación. El giro desde la izquierda terminó en el apoyo derecho del cuadro de análisis 28 de esa caminata. La guía frontal quieta tenía ambos pies en el suelo. Esta prueba cubre ese personaje, esos tres clips y sus cadencias. En una prueba posterior se revisaron también la caminata trasera del zombi y la mordida frontal del lobo. Las demás transiciones y las vistas fijas de tres cuartos requieren muestras propias.
