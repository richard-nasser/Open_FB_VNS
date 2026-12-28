# Open_FB_VNS: two-Pico arousal simulator and estimator

My ECE 5730 (Cornell, Fall 2026) final project: two Raspberry Pi Pico 2 (RP2350) boards that stand in for the sensing half of a closed-loop vagus nerve stimulation (VNS) device.

- **Pico A (`pico_sim`)** plays the patient. A hidden arousal state drifts around a setpoint that I turn with a rotary encoder. Each heartbeat it maps that arousal to heart rate, variability and T/U-wave timing, synthesizes an EKG with power-line and muscle-like noise, and streams it at a 1 kHz sample rate.
- **Pico B (`Pico_Stim`)** plays the device. It sees only the EKG samples over a one-way UART, finds R peaks with an adaptive threshold, averages ten beats into a heart rate, and reports an arousal level from 1 to 10. Teleplot shows that level next to the hidden truth.

**Lab report:** [Two-Pico arousal simulator and estimator](docs/Two-Pico_lab_report.md) has the design, wiring, equations and what did not work.

This is a course project and a bench simulator, not a medical device. It has no stimulation output.

## What is in the repo

| Path | What it is |
| --- | --- |
| [`pico_sim/`](pico_sim/) | Pico A firmware. `pico_sim.c` has the encoder interrupt, the arousal drift, the main loop and the UART frames. `samplerender.h` has the EKG synthesis and the noise. `arousal_map.h` maps arousal to heart rate, variability and T/U shift. `wave.h` holds the wave table. |
| [`Pico_Stim/`](Pico_Stim/) | Pico B firmware: frame parser, R-peak detector, heart rate and level, Teleplot output. |
| [`docs/`](docs/) | The lab report, `wiring.md` with the as-built schematic, and the course proposal PDF. |
| `pico_sim/Plan simulator pico/` | Python scratch work for the Fourier EKG synthesis math (`MathNBforSynthesis.ipynb`). Not firmware. |
| [`Data validation/`](Data%20validation/) | In-progress notebook that will test feature extraction on real, noisy EKG. It is not finished. |
| [`firmware/`](firmware/), [`logs/`](logs/) | Early planning skeleton (superseded) and a placeholder for lab captures. |
| `requirements.txt` | Python packages for the notebooks. The firmware needs only the Pico SDK. |

`firmware/` is my first plan, which had a VGA dashboard, a blood-pressure signal, a different UART and 250 samples per second. The final build replaced it with `pico_sim/` and `Pico_Stim/`, so `firmware/` is kept only for history.

## Wiring

The schematic and per-board tables are in [`docs/wiring.md`](docs/wiring.md). In short:

| Connection | From | To |
| --- | --- | --- |
| Data (UART0, 115200 baud) | Pico A GP0 (TX) | Pico B GP1 (RX) |
| Encoder A and B | Encoder | Pico A GP14 and GP15, each with 0.1 uF to ground |
| Power | Pico B VSYS and GND | Pico A VSYS and GND |

Pico B's USB cable powers both boards and carries its serial output to the laptop.

## Build and run

Each folder is its own Pico SDK project. The CMake files set SDK 2.3.1 and `PICO_BOARD pico2`, with USB serial on and UART serial off.

1. In VS Code with the Raspberry Pi Pico extension, open `pico_sim/` and build it. Hold BOOTSEL while plugging in the board, then copy the `.uf2` from `build/` to the drive that appears.
2. Do the same for `Pico_Stim/`.
3. Wire the boards as above and power them from Pico B's USB cable.
4. Open Pico B's USB serial port with the Teleplot extension. It plots `hr`, `rmssd`, `level`, `C`, `A`, `truth` and `ecg`. If the link is silent, Pico B prints "nothing on GP1".

## Status

The boards run together: the dial steers the hidden arousal, Pico A streams the EKG, and Pico B reports a level. I have not measured how well the estimate tracks the truth, and I have not re-measured the simulator's sample rate with the noise running. The report's "Results still to come" section lists what is left to measure.

## Next steps

- Convert the level to a z-scored combination of heart rate and variability (RMSSD), and tune it on real EKG data.
- Finish the data-validation notebook.
- Measure the estimator's accuracy and lag, and the simulator's real sample rate.

## License

The original work in this repository is under the [MIT License](LICENSE).

## Third-party code

- `firmware/third_party/` holds Hunter Adams's VGA driver and Bruce Land's protothreads header from the Cornell ECE 4760 course materials. They keep their own terms, and the early skeleton in `firmware/` is the only code that uses them. See [`ATTRIBUTION.md`](firmware/third_party/ATTRIBUTION.md).
- `Data validation/sampling.py` is a sampling helper library that the notebooks import. Its source and license are still to be confirmed, and the MIT license does not cover it.

## Credits

- The arousal map (`pico_sim/arousal_map.h`) was written by Claude, Anthropic's AI assistant, from the papers cited in the report. Claude also checked the Fourier-synthesis math in my notebook and helped fix the peak detector and the loop timing.
- The EKG synthesis follows [Tamar and Al-Sulaifanie (2026)](https://doi.org/10.64362/zjse.210), implemented from the paper's equations.
- The encoder interrupt approach comes from Group Lab 2 in ECE 5730.
- [Teleplot](https://github.com/nesnes/teleplot) for live plotting, and the Raspberry Pi Pico C/C++ SDK.
