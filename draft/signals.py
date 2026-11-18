import numpy as np
import matplotlib.pyplot as plt

# ----------------------------------------------------
# 1. Generación de Datos
# ----------------------------------------------------
FS = 1
N = 100
t = np.arange(N)
s = np.sin(0.15 * 2 * np.pi * t)
f = np.arange(FS/-2,FS/2, FS/N)
# Cálculo de la FFT y sus componentes
S = np.fft.fftshift(np.fft.fft(s))
s_mag = np.abs(S)
s_phase = np.angle(S)

# ----------------------------------------------------
# FIGURA 1: Señal en el dominio del tiempo
# ----------------------------------------------------
plt.figure(1)  # Crea la primera ventana/figura
plt.plot(t, s, marker='o', linestyle='-', color='blue', markersize=4)
plt.title("Figura 1: Onda Senoidal (Dominio del Tiempo)")
plt.xlabel("Tiempo (t)")
plt.ylabel("Amplitud (s)")
plt.grid(True)

# ----------------------------------------------------
# FIGURA 2: Magnitud de la FFT (Espectro de Frecuencia)
# ----------------------------------------------------
plt.figure(2)  # Crea la segunda ventana/figura
# Usamos un gráfico de líneas verticales (stem) ideal para espectros discretos
plt.stem(f, s_mag, linefmt='r-', markerfmt='ro', basefmt='k-')
plt.title("Figura 2: Magnitud de la FFT (Espectro)")
plt.xlabel("Índice de Frecuencia (k)")
plt.ylabel("Magnitud")
plt.grid(True)

# ----------------------------------------------------
# FIGURA 3: Fase de la FFT
# ----------------------------------------------------
plt.figure(3)  # Crea la tercera ventana/figura
plt.plot(f, s_phase, 'o-', color='green', markersize=4)
plt.title("Figura 3: Fase de la FFT")
plt.xlabel("Índice de Frecuencia (k)")
plt.ylabel("Fase (Radianes)")
plt.grid(True)

# Muestra todas las figuras simultáneamente en pantalla
plt.show()  # Corrección: Se agregaron los paréntesis ()
