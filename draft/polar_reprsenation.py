import matplotlib.animation as animation
import matplotlib.pyplot as plt
import numpy as np

# 1. Cargar datos
data = np.fromfile("no_ant.bin", dtype=np.float64)

# 2. Separar componentes I y Q
I_raw = data[0::2]
Q_raw = data[1::2]

# --- CORRECCIÓN 1: Evitar el "silencio" inicial (Downsampling / Offset) ---
# Si la antena capturó millones de muestras, los primeros datos pueden ser solo ruido plano.
# Dibuja una muestra cada 'paso' para avanzar más rápido en el tiempo.
paso = 1  # Cambia a 10 o 100 si la señal tarda mucho en cambiar
I_raw = I_raw[::paso]
Q_raw = Q_raw[::paso]

# Tomamos un bloque de datos para animar
num_points = min(600, len(I_raw))
I = I_raw[:num_points]
Q = Q_raw[:num_points]

# --- CORRECCIÓN 2: Normalización de Amplitud ---
# Eliminamos cualquier desvío constante (DC Offset) centrándolo en 0
I = I - np.mean(I)
Q = Q - np.mean(Q)

# Escalamos para que el valor máximo absoluto sea 1.0
max_amplitude = max(np.max(np.abs(I)), np.max(np.abs(Q)))
if max_amplitude > 0:
    I = I / max_amplitude
    Q = Q / max_amplitude

# 3. Configurar la Figura
fig, ax = plt.subplots(figsize=(6, 6))
ax.set_title("Trayectoria de Señal IQ (Normalizada)")
ax.set_xlabel("En-Fase (I)")
ax.set_ylabel("Cuadratura (Q)")
ax.grid(True)

# Al estar normalizado, los límites fijos de -1.1 a 1.1 funcionarán perfectamente
ax.set_xlim(-1.1, 1.1)
ax.set_ylim(-1.1, 1.1)

# Dibujar un círculo unitario de referencia para ver la forma de la señal
an = np.linspace(0, 2 * np.pi, 100)
ax.plot(np.cos(an), np.sin(an), "k--", alpha=0.2, label="Círculo Unitario")

# Elementos de la animación
(line,) = ax.plot([], [], "b-", alpha=0.4, linewidth=1, label="Historial")
(point,) = ax.plot([], [], "ro", markersize=8, label="Muestra Actual")
ax.legend(loc="upper right")


def init():
    line.set_data([], [])
    point.set_data([], [])
    return line, point


def update(frame):
    # Historial de la trayectoria (mostramos solo los últimos 50 puntos para no saturar el gráfico)
    start_frame = max(0, frame - 50)
    x_hist = I[start_frame : frame + 1]
    y_hist = Q[start_frame : frame + 1]

    line.set_data(x_hist, y_hist)
    point.set_data([I[frame]], [Q[frame]])

    return line, point


ani = animation.FuncAnimation(
    fig, update, frames=num_points, init_func=init, blit=True, interval=30
)

plt.show()
