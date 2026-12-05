# Estado vivo del proyecto

Lectura obligatoria al iniciar una sesion, junto con `AGENTS.md` y `CHANGELOG.md`. Actualizar al terminar cada bloque de trabajo. Sin emojis.

Ultima actualizacion: 2026-12-05 (rama `exp/servos-microsegundos`).

## Estado

| Item | Estado |
|---|---|
| Version activa | v3.1 (HMI). Firmwares y protocolo v3.0. En prueba: HMI v3.2 y firmwares v3.1 (rama `exp/servos-microsegundos`) |
| Pruebas en PC (`tests/`) | Pasan |
| Compilacion con el nucleo ESP32 real | Pasa en CI (`arduino:esp32:nano_nora`). v3.1 compilada en local el 2026-12-05 |
| Prueba en hardware | v3.0 funciona en el rover con L9110S (informado por el equipo el 2026-11-06). El mando v3.1 esta pendiente de prueba |

## Version estable de respaldo

Cada cambio que hay que probar en el rover va en una rama y deja marcado el ultimo estado que funciona.

| Que | Donde |
|---|---|
| Estado estable actual | Etiqueta `estable-2026-12-05` (rama `fix/pivote`): firmwares v3.0, los que ya estan flasheados en el rover, y HMI v3.1.1 con los angulos medidos `73,75,75,75` / `24,123,128,25` |
| Ultima release publicada | Etiqueta `v3.1` en `main`: HMI v3.1 y firmwares v3.0 |
| En prueba | Rama `exp/servos-microsegundos`: firmwares v3.1 (pulsos calibrados en us) y HMI v3.2 |

Volver al estado estable si algo falla en la prueba: `git checkout estable-2026-12-05`, flashear los dos firmwares de esa etiqueta y abrir su HMI. HMI y firmwares van en pareja: la HMI v3.2 con firmwares v3.0, o al reves, deja las ruedas unos 19 grados corridas. La HMI avisa en el semaforo del transmisor si la version de la placa no coincide, pero no puede ver la version del ejecutor: flashear siempre las dos placas juntas.

## Tareas inmediatas

1. Probar en el rover el mando v3.1: direccion sola sin movimiento, `A`/`D` + `W`/`S`, y pivote con `Q`/`E` + `W`/`S`.
2. Pivote: fallaba por hardware, no por software (confirmado por el equipo el 2026-12-05). Se revirtio el arreglo de software de la rama `fix/pivote` (espera de motores en el ejecutor y angulos tangentes). La prerelease `prueba-pivote-2026-11-30` de GitHub quedo obsoleta: borrarla.
3. Angulos medidos en el rover (2026-12-05): con firmware v3.0, adelante `73,75,75,75` y pivote `24,123,128,25` (etiqueta `estable-2026-12-05`). Con firmware v3.1 son los mismos pulsos: adelante `92,94,94,94` y pivote `44,141,146,45`.
4. Probar la calibracion en us (rama `exp/servos-microsegundos`). Prerelease en GitHub `prueba-servos-us-2026-12-05` con los dos pares: HMI v3.2 + firmwares v3.1 (nuevo) y HMI v3.1.1 + firmwares v3.0 (estable). flashear los dos firmwares v3.1, abrir la HMI v3.2 y verificar que con la HMI en reposo las ruedas quedan derechas, que el pivote queda igual que con la HMI estable, que el rango de los sliders llega mas cerca de los extremos y que ningun servo zumba contra el tope en 10 o en 170. Antes la calibracion (ticks 150 a 550) daba 732 a 2686 us, con 90 en 1709 us: con el limite [10, 170] no llegaba unos 30 grados al extremo bajo y desde 163 empujaba contra el tope alto. Ahora [10, 170] da 611 a 2389 us. Supone servos de 500 a 2500 us y oscilador del PCA9685 de 25 MHz: si un osciloscopio muestra otro pulso, ajustar `PULSO_MIN_US`, `PULSO_MAX_US` o `PCA_OSCILADOR_HZ`. Si funciona, unir a `main` y publicar como v3.2.
5. Release v3.1 publicada a mano el 2026-11-06 (Actions bloqueado por un problema de facturacion de la cuenta). Cuando se destrabe, las siguientes las arma `.github/workflows/release.yml`.
6. Confirmar el modelo de servo. Determina la corriente del riel de servos: MG996R requiere un regulador de al menos 10 A.
7. Vigilar la temperatura de los L9110S en rampa: cada canal maneja un motor y admite unos 0,8 A continuos.
8. Si vuelven los reinicios, seguir la tabla de diagnostico del esquematico y anotarlo aca.

## Configuracion validada en el rover (2026-11-06)

- 3 modulos L9110S dobles en paralelo: `PUENTE_H_L298N 0`, pines A1A D2, A1B D5, B1A D3, B1B D4.
- `INVERTIR_IZQ = true` e `INVERTIR_DER = true`: con false avanzaba al reves.
- Sintoma con `PUENTE_H_L298N 1`: 3 salidas en 0 V y solo 3 motores andando.

## Riesgo abierto: alimentacion del Nano ejecutor (2026-11-14)

El Nano ejecutor se alimenta por VIN con una pila aparte de unos 4 V. El PCA9685 y los puentes H tienen alimentacion propia aislada y las masas estan unidas, asi que los picos de los motores no llegan al Nano. Pero VIN pide 6 a 21 V: con 4 V anda sin margen y en los picos de su propio WiFi puede reiniciarse por brownout, cada vez mas a medida que la pila se descarga. Usar 6 V o mas en VIN. Detalle en `05_Futuro/Traccion_Escalonada/PROPUESTA_TRACCION_ESCALONADA.md`, seccion 4.

Tambien confirmado: el L9110S frena los motores sin PWM (no tiene rueda libre).

## Problema de reinicios del ejecutor

Causa fisica: brownout del Arduino Nano ESP32 (su modulo u-blox NORA-W106 lleva un ESP32-S3). Se esta revisando la alimentacion.

Problemas de software que los provocaban o agravaban, corregidos en v3.0:

| Problema | Efecto |
|---|---|
| La HMI enviaba solo al cambiar una tecla y el puente solo reenviaba eso | Con una tecla sostenida, a los 500 ms saltaba el failsafe y centraba los servos, y la trama siguiente los volvia a mover |
| El failsafe y el arranque movian los 4 servos a la vez, sin rampa | Pico conjunto. Puede encadenar reinicios: arranque, pico, brownout, arranque |
| Los motores pasaban de 0 a la consigna en una sola trama, y la reversa invertia sin pasar por cero | Corriente de arranque y de frenado a contramarcha |
| Los angulos se aceptaban hasta 360 en el ejecutor con PCA9685 | Pulsos fuera de rango, servo contra el tope con corriente de bloqueo |
| Ejecutor como AP, con WiFi a potencia maxima | Picos de radio sobre la bateria compartida |
| Varias lineas `Serial.printf` por trama, con salida bloqueante | Retrasos en el lazo de control |

Otros errores corregidos en la misma revision:

- El par PCA9685 V2 tenia las dos placas como estacion: ninguna creaba la red.
- Sus pines de motor eran de ESP32 clasico.
- La tecla S enviaba valores positivos que ese ejecutor interpretaba como avance.
- El transmisor seguia enviando la ultima consigna con la HMI cerrada.

## Limites conocidos

- No se puede afirmar que los brownouts desaparezcan hasta medir en el rover.
- La latencia de la HMI debug se mide con el reloj de la PC e incluye la demora del USB. Sirve para comparar, no como valor absoluto.
- El contador de reinicios usa memoria RTC: se conserva en resets, y una caida total de tension lo reinicia. La HMI debug tambien detecta reinicios porque el tiempo de encendido retrocede.
- Se retiro el boton de flasheo de la HMI: los firmwares se cargan con Arduino IDE o `arduino-cli`.
- Las guias de estudio en `03_Documentacion_y_Guias/Guias/` describen la arquitectura nRF24 anterior.
