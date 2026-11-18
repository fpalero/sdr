import numpy as np
import matplotlib.pyplot as plt

# 1-  Take the FFT of our samples. If we have x samples, the FFT size will be the length of x by default. Let’s use the first 1024 samples as an example to create a 1024-size FFT. The output will be 1024 complex floats.
# 2- Take the magnitude of the FFT output, which provides us 1024 real floats.
# 3- Square the resulting magnitude to get power.
# 4- Normalize: divide by the FFT size (N) and sample rate (Fs).
# 5- Convert to dB using 10log_10() we always view PSDs in log scale.
# 6- Perform an FFT shift, covered in the previous chapter, to move “0 Hz” in the center and negative frequencies to the left of center.
data = np.fromfile("no_ant.bin", dtype=np.float64)
I = data[0::2]
Q = data[1::2]

complex_signal = I+1j*Q

fft_output = np.fft.fft(complex_signal)
Fs = 1500000
Ts = 1/Fs
N = 2048

t = Ts*np.arange(N)
x = np.exp(1j*2*np.pi*50*t)

n = (np.random.randn(N) + 1j*np.random.randn(N))/np.sqrt(2)
noise_power = 2
r = x + n*np.sqrt(noise_power)

PSD = np.abs(np.fft.fft(fft_output))**2/(N*Fs)
PSD_log = 10.0*np.log10(PSD)
PSD_shift = np.fft.fftshift(PSD_log)

f = np.arange(Fs/-2.0, Fs/2.0, Fs/len(fft_output))

plt.plot(f, PSD_shift)
plt.xlabel("Frequency [Hz]")
plt.ylabel("Magnitude [dB]")
plt.grid(True)
plt.show()