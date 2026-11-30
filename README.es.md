# Tower Sprite Pipeline

Convierte un PNG de personaje y un pedido breve en cuadros individuales, una hoja PNG horizontal y un GIF con la cadencia elegida. La skill de Codex planifica los clips, controla el presupuesto compartido de FAL y guía la revisión cuadro a cuadro. Puedes probar el planificador y la exportación en local.

[English](README.md) · [Instalación](docs/INSTALL.md) · [Ejemplos](examples/README.md) · [Cobertura](docs/STATUS.md) · [Roadmap](ROADMAP.md) · [Contribuciones](CONTRIBUTING.md)

## Ayuda a mejorar las animaciones

¿Sabes de animación, haces juegos o escribes Python? Reproduce un GIF y cuéntanos qué cuadros compararías para comprobar el peso de un paso, el agarre de un arma o el impacto de una mordida. Puedes aportar en español o inglés. [Ver los GIF](#animaciones-revisadas) · [Proponer una idea](https://github.com/brayan-carlo/tower-sprite-pipeline/discussions/3)

Para contribuir con código o probar la instalación, elige una tarea que puedas reproducir sin FAL. [Tareas abiertas](https://github.com/brayan-carlo/tower-sprite-pipeline/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22) · [Cómo enviar un cambio](CONTRIBUTING.md)

## Cómo pedir una animación

Adjunta el PNG en Codex e indica la acción y la vista. Prueba con alguno de estos pedidos.

- «Correr de manera salvaje hacia la derecha, 8 cuadros de 100 ms».
- «Un ataque frontal con el martillo en la mano derecha. Quiero ver el impacto y la recuperación».
- «Camina de perfil, gira hacia mí y ataca». Con una guía que mire a la izquierda, se preparan la caminata izquierda, el giro y el ataque frontal. Cuando pasan la revisión, puedes ver cómo enlazan en una vista previa continua.

| Pedido | Vistas que admite el planificador | Reproducción por defecto |
| --- | --- | --- |
| Caminar | Izquierda, derecha, frente, espalda y cuatro vistas en tres cuartos | 8 × 100 ms, en bucle |
| Correr | Izquierda o derecha | 8 × 100 ms, en bucle |
| Atacar | Izquierda, derecha, frente, espalda y cuatro vistas en tres cuartos | 8 × 150 ms, una vez |
| Girar caminando | De cada lateral a frente o espalda, y en sentido inverso | 8 × 100 ms, una vez |

En un ataque de espalda vemos al personaje golpear hacia el fondo. Pedir una sola acción produce un solo clip. Puedes cambiar la cadencia. La calidad de cada personaje y vista se comprueba al reproducir su GIF. [Flujo de vistas y giros](references/directional-views.md) · [Alcance de las pruebas](docs/STATUS.md)

## Animaciones revisadas

Estas son las entregas que se revisaron en el piloto. Las vistas pequeñas conservan los píxeles de los GIF aprobados mediante muestreo por vecino más próximo. Abre el GIF a resolución nativa o la hoja PNG para ver los detalles.

| Guardiana de la cantera · caminata derecha | Jabalí de lomo cobrizo · caminata derecha |
| :---: | :---: |
| ![La guardiana avanza con el martillo en la mano derecha](examples/quarry-guardian/game.gif) | ![Jabalí cobrizo caminando hacia la derecha](examples/copperback-boar/game.gif) |
| [GIF original](examples/quarry-guardian/approved.gif) · [Hoja PNG](examples/quarry-guardian/sprite-sheet.png) | [GIF original](examples/copperback-boar/approved.gif) · [Hoja PNG](examples/copperback-boar/sprite-sheet.png) |

| Zombi · tajo frontal | Lobo · mordida frontal |
| :---: | :---: |
| ![El zombi encapuchado levanta la espada y descarga un tajo](examples/zombie-sword/game.gif) | ![El lobo se lanza al frente y cierra la mandíbula en el cuadro seis](examples/wolf-bite/game.gif) |
| [GIF original](examples/zombie-sword/approved.gif) · [Hoja PNG](examples/zombie-sword/sprite-sheet.png) | [GIF original](examples/wolf-bite/approved.gif) · [Hoja PNG](examples/wolf-bite/sprite-sheet.png) |

Las caminatas repiten ocho cuadros de 100 ms. Cada ataque se reproduce una vez con ocho cuadros de 150 ms. La galería incluye los dos originales de caminata, las guías derechas usadas en las pruebas, los GIF de entrega y una herramienta local para extraer las 32 poses PNG y reconstruir las vistas a tamaño de juego. [Reproducir la galería](examples/README.md) · [Licencia MIT](LICENSE)

Puedes probar ambos comandos desde la raíz con Python y Pillow instalados.

```sh
python -B examples/build.py --check
python -B scripts/generic_sprite_workflow.py plan --request "correr de manera salvaje hacia la derecha" --frames 6 --frame-ms 80
```

En la consola, usa ambos parámetros numéricos para indicar otra cantidad o cadencia. En Codex puedes indicarlos en el mensaje. La planificación y la galería funcionan sin cuenta de FAL.

## Qué se revisa antes de pagar la siguiente etapa

1. Comparar la guía con el PNG original. Revisar la paleta, los bordes, dos medidas estables del cuerpo y la mano anatómica que sujeta cada objeto.
2. Revisar el video disponible y los cuadros extraídos o la hoja sobre fondo opaco antes de pagar la limpieza. Si el apoyo o el impacto aparece en el video, volver a extraerlo del mismo archivo.
3. Reproducir el GIF a tamaño de juego. En un ciclo, revisar el paso del último cuadro al primero. En un ataque, distinguir la preparación, un solo impacto y la recuperación. Al corregir la apariencia, se conserva el movimiento aprobado fuera de la zona retocada.

La generación de movimiento en FAL requiere una cotización vigente y un presupuesto autorizado. [Instalación y clave](docs/INSTALL.md) · [Revisión del movimiento](references/lateral-action-review.md) · [Pruebas locales](docs/VALIDATION.md)
