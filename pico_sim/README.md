# pico_sim: Pico A, the EKG simulator

Firmware for the first Raspberry Pi Pico 2 (RP2350). It plays the patient: a hidden arousal state drifts around a setpoint that a rotary encoder sets, and the board streams the matching synthetic EKG to Pico B over UART. The design and equations are in the [lab report](../docs/Two-Pico_lab_report.md).

## Files

| File | What it does |
| --- | --- |
| `pico_sim.c` | Encoder interrupt, arousal drift, beat loop, UART frames, USB debug output. |
| `samplerender.h` | Fourier-series EKG synthesis (40 harmonics), 60 Hz noise and EMG-like noise. |
| `arousal_map.h` | Arousal to heart rate, variability and T/U-wave shift. Written by Claude (Anthropic's AI assistant) from the papers cited in the report. |
| `wave.h` | Constant table of the seven subwaves (P, Q, R, S, SE, T, U). |
| `CMakeLists.txt` | Pico SDK 2.3.1 project for `PICO_BOARD pico2`, USB stdio on, UART stdio off. |
| `Plan simulator pico/` | Python notebook with the synthesis math, written before the C code. Not firmware. |

## Pins

| Function | Pin |
| --- | --- |
| Encoder A and B | GP14 and GP15, each with 0.1 uF to ground |
| UART0 TX to Pico B | GP0 |

The full wiring and schematic are in [`../docs/wiring.md`](../docs/wiring.md).

## What it sends

UART0 at 115200 baud, one way:

| Frame | Bytes | Sent |
| --- | --- | --- |
| EKG sample | `0xAA`, then a 4-byte float | Every 1 ms |
| Truth | `0xBB`, C, A (one byte each) | Once per beat, mid-beat |

Over USB serial it prints each beat's parameters (`rr_mean`, `rr_sd`, `dqt`, `rr_min`, `rr`, `Tphi`, `Uphi`).

## Build

Open this folder in VS Code with the Raspberry Pi Pico extension, build, then flash the `.uf2` from `build/` in BOOTSEL mode. The dial starts at C = 50 and is clamped to 0 to 100.

## Known limits

- A is stored as a file-scoped `int`, so each update truncates toward zero.
- The loop waits for an absolute 1 ms tick. The final sample rate with the noise generators running has not been re-measured.
