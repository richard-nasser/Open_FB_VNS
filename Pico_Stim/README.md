# Pico_Stim: Pico B, the estimator

Firmware for the second Raspberry Pi Pico 2 (RP2350). It plays the device: it sees only the EKG samples from Pico A, finds each R peak, and reports an arousal level from 1 to 10. It has no stimulation output. The design is in the [lab report](../docs/Two-Pico_lab_report.md).

## What it does

1. Reads UART0 on GP1 at 115200 baud. `0xAA` starts an EKG sample (4-byte float). `0xBB` starts a truth frame (C and A, one byte each). Other bytes are skipped, and samples outside plus or minus 2.0 are dropped.
2. Detects R peaks on |EKG| with an adaptive threshold (start 0.5, rise 0.0097 and fall 0.0003 per sample) and a 300-sample minimum gap.
3. Keeps R-R intervals of 450 to 1300 ms and averages the last 10 into a heart rate.
4. Inverts the arousal map to a level from 1 to 10, with a 0.25-level hysteresis band.

Pico B never uses the truth frames to compute its estimate. They are only printed for comparison.

## Output

USB serial, in [Teleplot](https://github.com/nesnes/teleplot) format:

| Line | When |
| --- | --- |
| `>hr`, `>rmssd`, `>level` | Once per beat, after 10 intervals are collected |
| `>C`, `>A`, `>truth` | Once per truth frame |
| `>ecg` | Every fourth sample |
| `nothing on GP1` | After 1 s with no data on the link |

## Pins

| Function | Pin |
| --- | --- |
| UART0 RX from Pico A | GP1 |

The full wiring is in [`../docs/wiring.md`](../docs/wiring.md).

## Build

Open this folder in VS Code with the Raspberry Pi Pico extension and build for `pico2` (SDK 2.3.1). Flash in BOOTSEL mode, then open the board's USB serial port in Teleplot.

## Known limits

- The level uses heart rate only. RMSSD is computed and printed but not used.
- A 10-beat average means the estimate lags changes in arousal by several beats.
- The estimator inverts the same curve that generated the signal, so a good match shows the signal chain works, not that the model is physiologically right.
