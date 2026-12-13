# sdr — Multi-constellation GNSS SDR Receiver

Software-defined radio receiver application for GPS and Galileo, built during the JSNP Master at GNSS Academy.

**Live demo:** https://sdr.fpalero.cc

## Current status

First iteration: real-time GPS acquisition in Python from a one-minute RTL-SDR recording. It scans the sky in 0.45 seconds.

- Searches Doppler (10,000 Hz range; 1,000 Hz coarse and 50 Hz fine bins) and the code delay of the 1,023-chip Gold code in 1 ms blocks
- Carrier wipe-off per Doppler bin and FFT-based correlation
- Detection threshold from a false-alarm probability of 1e-8, with 100 non-coherent sums and a 10° elevation mask
- Outputs detections, Dopplers and C/N0, compared against reference values

## Roadmap

- Galileo E1 acquisition
- Tracking loops (DLL/PLL)
- Measurement generation: pseudorange and carrier phase
- Positioning

## Author

Fernando Palero Molina — GNSS Engineer. https://fpalero.cc · https://www.linkedin.com/in/fernando-palero-molina
