#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Simulacion del pivote (giro en el lugar) y del giro Ackermann del rover rocker-bogie.

Genera en esta misma carpeta:
  pivote_vista_superior.png        Ruedas, angulos y traccion: consigna v3.1, corregida e ideal
  ackermann_vista_superior.png     Lo mismo para A + W (giro a la izquierda)
  pivote_secuencia_reposo.png      Servos y PWM en el tiempo, Q + W desde reposo
  pivote_secuencia_en_marcha.png   Servos y PWM en el tiempo, de W a Q + W
  pivote_animacion.gif             Animacion corta del pivote desde reposo

Uso:  python 03_Documentacion_y_Guias/Simulaciones/simular_pivote.py
Requiere matplotlib, numpy y Pillow (para el GIF).

Origen de las constantes:
  - Rampas y servos: se leen del ejecutor (01_Oficial/Ejecutor_NanoESP32/Ejecutor_NanoESP32.ino).
  - Angulos, potencia y geometria: se importan de 01_Oficial/HMI/HMI_Rover.py.
  - Consigna v3.1 (antes de la correccion): HMI_Rover.py en main, lineas 148-151.
  - Velocidad maxima y medidas de rueda: SUPUESTOS del simulador anterior
    (04_Deprecado/HMI/Debug_V2_x/simulador_cinematico_rover.py). No estan medidos.

Modelo:
  - Firmware: copia en Python de actualizarMotores() y actualizarServos() del ejecutor,
    con y sin la espera de ruedas de la rama fix/pivote. Se contrasto contra el banco
    de tests/banco_firmware (firmware real compilado con g++).
  - Movimiento del chasis: cuerpo rigido ajustado por minimos cuadrados a la velocidad que
    pide cada rueda (rodadura en la direccion de la rueda, a velocidad proporcional al PWM).
    Lo que no cierra es deslizamiento. Es un modelo cinematico: no calcula fuerzas, par ni
    si el motor llega a vencer el rozamiento.
"""

import math
import re
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import animation  # noqa: E402
from matplotlib.patches import Circle, FancyArrowPatch, Polygon, Rectangle  # noqa: E402

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
INO_RX = RAIZ / "01_Oficial/Ejecutor_NanoESP32/Ejecutor_NanoESP32.ino"
sys.path.insert(0, str(RAIZ / "01_Oficial/HMI"))

import HMI_Rover as hmi  # noqa: E402

# -----------------------------------------------------------------------------
# Constantes
# -----------------------------------------------------------------------------
_TEXTO_INO = INO_RX.read_text(encoding="utf-8")


def constante_ino(nombre):
    return int(re.search(rf"\b{nombre}\s*=\s*(-?\d+)", _TEXTO_INO).group(1))


PERIODO_TICK_MS = constante_ino("PERIODO_TICK_MS")
PASO_RAMPA_PWM = constante_ino("PASO_RAMPA_PWM")
PAUSA_EN_CERO_MS = constante_ino("PAUSA_EN_CERO_MS")
DESFASE_ARRANQUE_MS = constante_ino("DESFASE_ARRANQUE_MS")
PASO_SERVO_GRADOS = constante_ino("PASO_SERVO_GRADOS")
INTERVALO_SERVO_MS = constante_ino("INTERVALO_SERVO_MS")
SERVO_TICKS_0 = constante_ino("SERVO_TICKS_0")
SERVO_TICKS_180 = constante_ino("SERVO_TICKS_180")

L = hmi.SEMI_BATALLA_M          # SUPUESTO (ver HMI_Rover.py)
W = hmi.SEMI_TROCHA_M           # SUPUESTO; se asume la misma trocha para las ruedas centrales
POTENCIA = 150                  # Valor inicial de los deslizadores de potencia de la HMI
SERVOS_PIVOTE_V31 = (45, 135, 135, 45)     # HMI_Rover.py:149 en main
SERVOS_ACKERMANN_V31 = (120, 120, 60, 60)  # HMI_Rover.py:157 en main
VEL_MAX_MS = 0.35               # SUPUESTO: velocidad lineal a PWM 255 (simulador anterior)
DIAMETRO_RUEDA_M = 0.09         # SUPUESTO: radio 45 mm (simulador anterior)
ANCHO_RUEDA_M = 0.04            # SUPUESTO, solo para el dibujo

# Ruedas: nombre, posicion (x a la derecha, y hacia adelante) e indice de servo (None = fija)
RUEDAS = (
    ("DI", (-W, L), 0), ("DD", (W, L), 1),
    ("CI", (-W, 0.0), None), ("CD", (W, 0.0), None),
    ("TI", (-W, -L), 2), ("TD", (W, -L), 3),
)
NOMBRES_SERVO = ("S1 DI", "S2 DD", "S3 TI", "S4 TD")

COLOR_IZQ = "#2563eb"
COLOR_DER = "#d97706"
COLOR_SERVO = ("#2563eb", "#d97706", "#0891b2", "#b45309")
COLOR_SUELO = "#6b7280"
COLOR_DESLIZ = "#dc2626"


def angulo_a_ticks(angulo):
    """map() de Arduino con aritmetica entera, como en escribirServo()."""
    return (angulo * (SERVO_TICKS_180 - SERVO_TICKS_0)) // 180 + SERVO_TICKS_0


def ticks_a_us(ticks, frecuencia_hz=50):
    return ticks * 1e6 / (frecuencia_hz * 4096)


# -----------------------------------------------------------------------------
# Modelo del ejecutor (copia de actualizarMotores y actualizarServos)
# -----------------------------------------------------------------------------
class ModeloEjecutor:
    MUY_ANTES = -10 ** 6

    def __init__(self, esperar_ruedas, motores=(0, 0), servos=(90, 90, 90, 90)):
        self.esperar_ruedas = esperar_ruedas
        self.obj_m = list(motores)
        self.apl_m = list(motores)
        self.t_cero = [self.MUY_ANTES] * 2
        self.ult_arranque = self.MUY_ANTES
        self.obj_s = list(servos)
        self.apl_s = list(servos)
        self.ult_paso = [self.MUY_ANTES] * 4
        self.turno = 0

    def pivote_pedido(self):
        a, b = self.obj_m
        return (a > 0 > b) or (a < 0 < b)

    def actualizar_motores(self, ahora):
        esperar = self.esperar_ruedas and self.pivote_pedido() and self.apl_s != self.obj_s
        for lado in (0, 1):
            aplicado = self.apl_m[lado]
            objetivo = 0 if esperar else self.obj_m[lado]
            if aplicado == objetivo:
                continue
            if aplicado == 0:
                if ahora - self.t_cero[lado] < PAUSA_EN_CERO_MS:
                    continue
                if ahora - self.ult_arranque < DESFASE_ARRANQUE_MS:
                    continue
                self.ult_arranque = ahora
            invierte = aplicado * objetivo < 0
            destino = 0 if invierte else objetivo
            nuevo = aplicado + max(-PASO_RAMPA_PWM, min(PASO_RAMPA_PWM, destino - aplicado))
            if nuevo == 0:
                self.t_cero[lado] = ahora
            self.apl_m[lado] = nuevo

    def actualizar_servos(self, ahora):
        for i in range(4):
            canal = (self.turno + i) % 4
            if self.apl_s[canal] == self.obj_s[canal]:
                continue
            if ahora - self.ult_paso[canal] < INTERVALO_SERVO_MS:
                continue
            delta = max(-PASO_SERVO_GRADOS, min(PASO_SERVO_GRADOS, self.obj_s[canal] - self.apl_s[canal]))
            self.apl_s[canal] += delta
            self.ult_paso[canal] = ahora
            self.turno = (canal + 1) % 4
            return


def simular(consignas, esperar_ruedas, duracion_ms):
    """consignas: lista de (t_ms, Consigna), desde reposo.

    Devuelve arrays t, pwm[2], servos[4] aplicados y servos[4] pedidos.
    """
    m = ModeloEjecutor(esperar_ruedas)
    pendientes = sorted(consignas, key=lambda c: c[0])
    t, pwm, servos, pedidos = [], [], [], []
    for ahora in range(0, duracion_ms + 1, PERIODO_TICK_MS):
        while pendientes and pendientes[0][0] <= ahora:
            c = pendientes.pop(0)[1]
            m.obj_m = [c.izq, c.der]
            m.obj_s = list(c.servos)
        m.actualizar_motores(ahora)
        m.actualizar_servos(ahora)
        t.append(ahora)
        pwm.append(tuple(m.apl_m))
        servos.append(tuple(m.apl_s))
        pedidos.append(tuple(m.obj_s))
    return np.array(t), np.array(pwm), np.array(servos), np.array(pedidos)


# -----------------------------------------------------------------------------
# Cinematica
# -----------------------------------------------------------------------------
def rumbo(angulo_servo):
    """Vector unitario de avance de la rueda. Mas de 90 grados orienta hacia la izquierda."""
    fi = math.radians(angulo_servo - hmi.ANGULO_CENTRO)
    return np.array([-math.sin(fi), math.cos(fi)])


def angulos_ruedas(servos):
    return [hmi.ANGULO_CENTRO if i is None else servos[i] for _, _, i in RUEDAS]


def velocidades_por_lado(pwm_izq, pwm_der):
    return [(pwm_izq if pos[0] < 0 else pwm_der) / hmi.PWM_MAX * VEL_MAX_MS for _, pos, _ in RUEDAS]


def ajuste_rigido(angulos, velocidades):
    """Movimiento de cuerpo rigido (vx, vy, w) mas cercano a lo que pide cada rueda.

    Devuelve (vx, vy, w), la velocidad pedida y la del suelo en cada rueda.
    """
    filas, b, pedidas = [], [], []
    for (_, (x, y), _), ang, v in zip(RUEDAS, angulos, velocidades):
        u = rumbo(ang) * v
        pedidas.append(u)
        filas += [[1.0, 0.0, -y], [0.0, 1.0, x]]
        b += [u[0], u[1]]
    sol, *_ = np.linalg.lstsq(np.array(filas), np.array(b), rcond=None)
    vx, vy, w = sol
    suelo = [np.array([vx - w * y, vy + w * x]) for _, (x, y), _ in RUEDAS]
    return (vx, vy, w), pedidas, suelo


def desvio_tangente(angulo, pos):
    """Angulo entre la rueda y la tangente a su circulo alrededor del centro del chasis."""
    x, y = pos
    r = math.hypot(x, y)
    u = rumbo(angulo)
    return math.degrees(math.asin(min(1.0, abs(u[0] * x + u[1] * y) / r)))


def deslizamiento(pedida, suelo):
    ref = max(np.linalg.norm(pedida), 1e-9)
    return float(np.linalg.norm(pedida - suelo) / ref)


def pivote_ideal(semi_batalla=L, semi_trocha=W):
    """Angulos tangentes y velocidad relativa de las 6 ruedas (1 = esquinas)."""
    servos = hmi.angulos_pivote(semi_batalla, semi_trocha)
    r_esq = math.hypot(semi_batalla, semi_trocha)
    relativas = [1.0 if i is not None else semi_trocha / r_esq for _, _, i in RUEDAS]
    return servos, relativas


def ackermann_ideal(giro_interior_grados=30.0):
    """Giro a la izquierda con 4 ruedas directrices simetricas y centro sobre el eje medio.

    Se conserva el angulo interior de la v3.1 (30 grados). Devuelve los servos, el radio
    del centro del chasis, la velocidad relativa de las 6 ruedas (1 = esquina exterior) y
    el factor por lado mas cercano con 2 canales (promedio de radios de cada lado).
    """
    r_int = L / math.tan(math.radians(giro_interior_grados))
    radio = r_int + W
    r_ext = radio + W
    giro_ext = math.degrees(math.atan2(L, r_ext))
    gi, ge = round(giro_interior_grados), round(giro_ext)
    servos = (90 + gi, 90 + ge, 90 - gi, 90 - ge)
    radios = []
    for _, (x, y), _ in RUEDAS:
        radios.append(math.hypot(x + radio, y))
    r_max = max(radios)
    relativas = [r / r_max for r in radios]
    izq = [r for (_, (x, _), _), r in zip(RUEDAS, radios) if x < 0]
    der = [r for (_, (x, _), _), r in zip(RUEDAS, radios) if x > 0]
    factor = (sum(izq) / len(izq)) / (sum(der) / len(der))
    return servos, radio, relativas, factor


# -----------------------------------------------------------------------------
# Dibujo
# -----------------------------------------------------------------------------
ESCALA_FLECHA = 0.55  # metros de flecha por m/s


def flecha(ax, origen, vector, color, estilo="-", ancho=2.0, alfa=1.0):
    fin = origen + vector * ESCALA_FLECHA
    if np.linalg.norm(vector) < 1e-6:
        return
    ax.add_patch(FancyArrowPatch(origen, fin, arrowstyle="-|>", mutation_scale=12, color=color,
                                 linewidth=ancho, linestyle=estilo, alpha=alfa, zorder=5))


def dibujar_rover(ax, servos, velocidades, titulo, notas=True, pose=(0.0, 0.0, 0.0), suelo_visible=True,
                  con_desvio=True):
    angulos = angulos_ruedas(servos)
    (vx, vy, w), pedidas, suelo = ajuste_rigido(angulos, velocidades)
    px, py, th = pose
    rot = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])

    def al_mundo(p):
        return rot @ np.asarray(p) + np.array([px, py])

    cuerpo = [al_mundo(p) for p in ((-0.12, -0.17), (0.12, -0.17), (0.12, 0.17), (-0.12, 0.17))]
    ax.add_patch(Polygon(cuerpo, closed=True, facecolor="#e5e7eb", edgecolor="#374151", linewidth=1.2, zorder=1))
    for lado in (-1, 1):  # Balancin y bogie, solo como referencia visual
        a, b = al_mundo((lado * W, L)), al_mundo((lado * W, -L))
        ax.plot([a[0], b[0]], [a[1], b[1]], color="#9ca3af", linewidth=3, zorder=1, solid_capstyle="round")
    ax.add_patch(Circle(al_mundo((0, 0)), 0.008, color="#111827", zorder=6))
    ax.add_patch(Circle(al_mundo((0, 0)), math.hypot(L, W), fill=False, linestyle=":", color="#9ca3af", zorder=0))
    ax.add_patch(Circle(al_mundo((0, 0)), W, fill=False, linestyle=":", color="#d1d5db", zorder=0))

    max_desliz = 0.0
    for (nombre, pos, i_servo), ang, v, ped, sue in zip(RUEDAS, angulos, velocidades, pedidas, suelo):
        centro = al_mundo(pos)
        u = rot @ rumbo(ang)
        n = np.array([-u[1], u[0]])
        d, a = DIAMETRO_RUEDA_M / 2, ANCHO_RUEDA_M / 2
        esquinas = [centro + s1 * d * u + s2 * a * n for s1, s2 in ((1, 1), (1, -1), (-1, -1), (-1, 1))]
        color = COLOR_IZQ if pos[0] < 0 else COLOR_DER
        ax.add_patch(Polygon(esquinas, closed=True, facecolor=color, edgecolor="#111827", alpha=0.85, zorder=3))
        flecha(ax, centro, rot @ ped, color)
        if suelo_visible:
            flecha(ax, centro, rot @ sue, COLOR_SUELO, estilo="--", ancho=1.4, alfa=0.9)
        des = deslizamiento(ped, sue) if np.linalg.norm(ped) > 1e-9 else 0.0
        max_desliz = max(max_desliz, des)
        if notas:
            texto = nombre
            if i_servo is not None:
                texto += f"  {ang} gr"
                if con_desvio:
                    texto += f"\ndesvio {desvio_tangente(ang, pos):.1f} gr"
            if np.linalg.norm(ped) > 1e-9:
                texto += f"\ndesliz. {100 * des:.0f} %"
            dx = -0.075 if pos[0] < 0 else 0.075
            ax.text(centro[0] + dx, centro[1], texto, fontsize=7.5, ha="right" if dx < 0 else "left",
                    va="center", color="#111827", zorder=7)

    if abs(w) > 1e-6:  # Centro instantaneo de rotacion
        icr = al_mundo(np.array([-vy / w, vx / w]))
        ax.plot(*icr, marker="x", color=COLOR_DESLIZ, markersize=9, mew=2, zorder=8)
    ax.set_title(titulo, fontsize=10)
    ax.set_aspect("equal")
    ax.set_xlim(-0.48, 0.48)
    ax.set_ylim(-0.42, 0.42)
    ax.set_xticks([])
    ax.set_yticks([])
    return (vx, vy, w), max_desliz


def pie_de_figura(fig, texto):
    fig.text(0.5, 0.015, texto, ha="center", fontsize=8, color="#374151")


def figura_pivote():
    servos_ideal, relativas = pivote_ideal()
    v_lado = POTENCIA / hmi.PWM_MAX * VEL_MAX_MS
    casos = (
        ("Consigna v3.1\nservos 45/135, 2 canales a PWM 150", SERVOS_PIVOTE_V31,
         velocidades_por_lado(-POTENCIA, POTENCIA)),
        (f"Corregida (rama fix/pivote)\nservos {servos_ideal[0]}/{servos_ideal[1]}, 2 canales a PWM 150",
         servos_ideal, velocidades_por_lado(-POTENCIA, POTENCIA)),
        ("Ideal con 6 canales\ncentrales al {:.0f} % de las esquinas".format(100 * relativas[2]), servos_ideal,
         [(-1 if pos[0] < 0 else 1) * v_lado * k for (_, pos, _), k in zip(RUEDAS, relativas)]),
    )
    fig, ejes = plt.subplots(1, 3, figsize=(15, 6.2))
    for ax, (titulo, servos, vel) in zip(ejes, casos):
        (vx, vy, w), desliz = dibujar_rover(ax, servos, vel, titulo)
        ax.text(0, -0.40, f"giro {math.degrees(w):.0f} gr/s   deslizamiento max. {100 * desliz:.0f} %",
                ha="center", fontsize=8.5, color=COLOR_DESLIZ)
    fig.suptitle("Pivote a la izquierda (Q + W), vista superior. Adelante es arriba.", fontsize=12)
    pie_de_figura(fig, "desvio: angulo entre la rueda y la tangente a su circulo. Flecha llena: velocidad que impone la rueda. Flecha gris a trazos: velocidad del suelo con el "
                       "movimiento rigido mas cercano. La diferencia es deslizamiento. X roja: centro de giro.\n"
                       f"Geometria SUPUESTA: semi-batalla {L * 1000:.0f} mm, semi-trocha {W * 1000:.0f} mm. "
                       f"Velocidad SUPUESTA {VEL_MAX_MS} m/s a PWM 255.")
    fig.tight_layout(rect=(0, 0.06, 1, 0.95))
    fig.savefig(AQUI / "pivote_vista_superior.png", dpi=110)
    plt.close(fig)


def figura_ackermann():
    servos_ok, radio, relativas, factor = ackermann_ideal()
    v_ext = POTENCIA / hmi.PWM_MAX * VEL_MAX_MS
    casos = (
        (f"Consigna v3.1\nservos 120/120/60/60, izquierda x{hmi.FACTOR_GIRO}", SERVOS_ACKERMANN_V31,
         velocidades_por_lado(int(hmi.FACTOR_GIRO * POTENCIA), POTENCIA)),
        ("Propuesta con 2 canales\nservos {}/{}/{}/{}, izquierda x{:.2f}".format(*servos_ok, factor), servos_ok,
         velocidades_por_lado(int(factor * POTENCIA), POTENCIA)),
        ("Ideal con 6 canales\ncentro de giro a {:.0f} mm del centro".format(radio * 1000), servos_ok,
         [v_ext * k for k in relativas]),
    )
    fig, ejes = plt.subplots(1, 3, figsize=(15, 6.2))
    for ax, (titulo, servos, vel) in zip(ejes, casos):
        (vx, vy, w), desliz = dibujar_rover(ax, servos, vel, titulo, con_desvio=False)
        r = math.hypot(vx, vy) / abs(w) if abs(w) > 1e-9 else float("inf")
        ax.text(0, -0.40, f"radio {r * 1000:.0f} mm   deslizamiento max. {100 * desliz:.0f} %",
                ha="center", fontsize=8.5, color=COLOR_DESLIZ)
    fig.suptitle("Giro Ackermann a la izquierda (A + W), vista superior", fontsize=12)
    pie_de_figura(fig, "Mismas convenciones que el pivote. El centro de giro queda fuera del cuadro, a la izquierda.\n"
                       f"Geometria SUPUESTA: semi-batalla {L * 1000:.0f} mm, semi-trocha {W * 1000:.0f} mm.")
    fig.tight_layout(rect=(0, 0.06, 1, 0.95))
    fig.savefig(AQUI / "ackermann_vista_superior.png", dpi=110)
    plt.close(fig)


def ventanas_de_derrape(t, pwm, servos, pedidos):
    """Intervalos con traccion aplicada mientras algun servo no llego al angulo pedido."""
    malo = (np.abs(pwm).max(axis=1) > 0) & (np.abs(servos - pedidos).max(axis=1) > 0)
    tramos, inicio = [], None
    for ti, m in zip(t, malo):
        if m and inicio is None:
            inicio = ti
        elif not m and inicio is not None:
            tramos.append((inicio, ti))
            inicio = None
    if inicio is not None:
        tramos.append((inicio, t[-1]))
    return tramos


def figura_secuencia(nombre, titulo, consignas_v31, consignas_fix, duracion_ms, t_evento):
    fig, ejes = plt.subplots(2, 2, figsize=(13, 7), sharex=True)
    columnas = ((consignas_v31, False, "main: servos 45/135, sin espera de ruedas"),
                (consignas_fix, True, "fix/pivote: servos {}/{}, con espera de ruedas".format(*hmi.SERVOS_PIVOTE[:2])))
    for col, (consignas, esperar, subt) in enumerate(columnas):
        objetivo = consignas[-1][1].servos
        t, pwm, servos, pedidos = simular(consignas, esperar, duracion_ms)
        ax_s, ax_m = ejes[0][col], ejes[1][col]
        for i in range(4):
            ax_s.step(t, servos[:, i], where="post", color=COLOR_SERVO[i], label=NOMBRES_SERVO[i])
        ax_m.step(t, pwm[:, 0], where="post", color=COLOR_IZQ, label="PWM izquierdo")
        ax_m.step(t, pwm[:, 1], where="post", color=COLOR_DER, label="PWM derecho")
        for a, b in ventanas_de_derrape(t, pwm, servos, pedidos):
            for ax in (ax_s, ax_m):
                ax.axvspan(a, b, color=COLOR_DESLIZ, alpha=0.12, linewidth=0)
            ax_m.text((a + b) / 2, 0, f"traccion con ruedas\nfuera de posicion\n{b - a} ms",
                      ha="center", va="center", fontsize=8, color=COLOR_DESLIZ)
        llegada = t[np.argmax((t >= t_evento) & (servos == np.array(objetivo)).all(axis=1))]
        for ax in (ax_s, ax_m):
            ax.axvline(t_evento, color="#111827", linestyle=":", linewidth=1)
            ax.axvline(llegada, color="#059669", linestyle="--", linewidth=1)
            ax.grid(alpha=0.3)
        ax_s.text(llegada, 92, f" servos en posicion\n {llegada - t_evento} ms", fontsize=8, color="#059669", va="bottom")
        ax_s.set_title(subt, fontsize=10)
        ax_s.set_ylabel("Angulo aplicado (grados)")
        ax_m.set_ylabel("PWM aplicado (con signo)")
        ax_m.set_xlabel("Tiempo (ms)")
        ax_s.set_ylim(30, 150)
        ax_m.set_ylim(-170, 170)
        if col == 0:
            ax_s.legend(fontsize=8, loc="upper left", ncol=2)
            ax_m.legend(fontsize=8, loc="lower left")
    fig.suptitle(titulo, fontsize=12)
    pie_de_figura(fig, f"Rampas del ejecutor: PASO_RAMPA_PWM={PASO_RAMPA_PWM} por tick de {PERIODO_TICK_MS} ms, "
                       f"PAUSA_EN_CERO_MS={PAUSA_EN_CERO_MS}, DESFASE_ARRANQUE_MS={DESFASE_ARRANQUE_MS}, "
                       f"servos {PASO_SERVO_GRADOS} gr cada {INTERVALO_SERVO_MS} ms y una escritura por tick.")
    fig.tight_layout(rect=(0, 0.04, 1, 0.95))
    fig.savefig(AQUI / nombre, dpi=110)
    plt.close(fig)


def animacion_pivote(duracion_ms=1600, paso_ms=40):
    consigna = hmi.Consigna(-POTENCIA, POTENCIA, hmi.SERVOS_PIVOTE)
    consigna_v31 = hmi.Consigna(-POTENCIA, POTENCIA, SERVOS_PIVOTE_V31)
    corridas = (
        ("main: servos 45/135, sin espera", simular([(0, consigna_v31)], False, duracion_ms)[:3]),
        ("fix/pivote: servos {}/{}, con espera".format(*hmi.SERVOS_PIVOTE[:2]),
         simular([(0, consigna)], True, duracion_ms)[:3]),
    )
    fig, ejes = plt.subplots(1, 2, figsize=(10, 4.6))
    fig.text(0.5, 0.03, "Modelo cinematico: muestra cuanto deslizan las ruedas, no si los motores vencen el rozamiento.\n"
                        "Con deslizamiento alto la demanda de par y de corriente sube; en el rover real puede no girar.",
             ha="center", fontsize=8.5, color="#374151")
    fig.subplots_adjust(left=0.02, right=0.98, top=0.88, bottom=0.14, wspace=0.08)
    poses = [[0.0, 0.0, 0.0] for _ in corridas]
    cuadros = list(range(0, duracion_ms + 1, paso_ms))

    def dibujar(k):
        t_ms = cuadros[k]
        for ax, (titulo, (t, pwm, servos)), pose in zip(ejes, corridas, poses):
            ax.clear()
            idx = int(np.searchsorted(t, t_ms))
            idx = min(idx, len(t) - 1)
            vel = velocidades_por_lado(*pwm[idx])
            (vx, vy, w), desliz = dibujar_rover(ax, tuple(servos[idx]), vel, f"{titulo}\nt = {t_ms} ms",
                                                notas=False, pose=tuple(pose), suelo_visible=False)
            ax.text(0, -0.40, f"PWM {pwm[idx][0]:+d} / {pwm[idx][1]:+d}   deslizamiento {100 * desliz:.0f} %",
                    ha="center", fontsize=9, color=COLOR_DESLIZ if desliz > 0.15 else "#111827")
            # Integracion de la pose para el cuadro siguiente (modelo cinematico)
            th = pose[2]
            dt = paso_ms / 1000.0
            pose[0] += (vx * math.cos(th) - vy * math.sin(th)) * dt
            pose[1] += (vx * math.sin(th) + vy * math.cos(th)) * dt
            pose[2] += w * dt
        return []

    anim = animation.FuncAnimation(fig, dibujar, frames=len(cuadros), blit=False)
    anim.save(AQUI / "pivote_animacion.gif", writer=animation.PillowWriter(fps=12), dpi=70)
    plt.close(fig)


def resumen():
    servos_ideal, relativas = pivote_ideal()
    print(f"Geometria SUPUESTA: semi-batalla {L} m, semi-trocha {W} m")
    print(f"Pivote ideal: servos {servos_ideal}, giro de esquina {90 - servos_ideal[0]} gr")
    print(f"  Velocidad relativa centrales/esquinas: {relativas[2]:.3f}")
    for nombre, servos in (("v3.1", SERVOS_PIVOTE_V31), ("fix", servos_ideal)):
        (vx, vy, w), ped, sue = ajuste_rigido(angulos_ruedas(servos), velocidades_por_lado(-POTENCIA, POTENCIA))
        des = [deslizamiento(p, s) for p, s in zip(ped, sue)]
        print(f"  {nombre}: w={math.degrees(w):.1f} gr/s, desliz. por rueda " +
              ", ".join(f"{n}={100 * d:.1f}%" for (n, _, _), d in zip(RUEDAS, des)))
    servos_a, radio, rel_a, factor = ackermann_ideal()
    print(f"Ackermann ideal (interior 30 gr): servos {servos_a}, radio {radio:.3f} m, factor 2 canales {factor:.3f}")
    for a in sorted(set(SERVOS_PIVOTE_V31 + servos_ideal + (90,))):
        tk = angulo_a_ticks(a)
        print(f"  angulo {a:3d} -> {tk} ticks -> {ticks_a_us(tk):.0f} us")


def main():
    resumen()
    figura_pivote()
    figura_ackermann()
    def pivote(servos):
        return hmi.Consigna(-POTENCIA, POTENCIA, servos)

    avance = hmi.Consigna(POTENCIA, POTENCIA)
    figura_secuencia("pivote_secuencia_reposo.png", "Q + W desde reposo en t = 0",
                     [(0, pivote(SERVOS_PIVOTE_V31))], [(0, pivote(hmi.SERVOS_PIVOTE))], 1200, 0)
    figura_secuencia("pivote_secuencia_en_marcha.png", "Avance con W y, en t = 600 ms, Q + W",
                     [(0, avance), (600, pivote(SERVOS_PIVOTE_V31))],
                     [(0, avance), (600, pivote(hmi.SERVOS_PIVOTE))], 1900, 600)
    animacion_pivote()
    print("Figuras en", AQUI)


if __name__ == "__main__":
    main()
