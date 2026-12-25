# VNS Solo Lab: start here
Closed-loop vagus-nerve-stimulation **simulator** on two RP2040 Pico boards (ECE 5730 final project; see `docs/ECE_Final_Proposal.pdf`).
Pico A simulates EKG + blood pressure from a hidden arousal parameter C. Pico B classifies arousal, maps goal/intensity to simulated
stimulation parameters, and shows it all on VGA.

**Lab report:** [Two-Pico arousal simulator and estimator](docs/Two-Pico_lab_report.md) describes the build as completed (portfolio draft).

## At the bench: do this
1. Open **`LAB_NOTEBOOK.ipynb`**, Section 1. It is an ordered bring-up checklist with `Result:` lines to fill in.
2. Each step has a ready-to-flash program in `firmware/bringup/`. Wiring is in `docs/wiring.md`.
3. When all four bring-up steps pass, flash `pico_a` and `pico_b` (skeletons), then port the algorithms from the notebook.

## What is in the folder
| Path | What it is | State |
|---|---|---|
| `LAB_NOTEBOOK.ipynb` | Section 1 lab log + checklist; Sections 2-5 Python prototypes of the generator, feature extractor, classifier, stimulation mapping; Section 6 open decisions | Prototypes run end to end |
| `firmware/bringup/` | `uart_tx`, `uart_rx`, `encoder_test` (A and B builds), `vga_test` | Written, not yet built on your machine |
| `firmware/pico_a/`, `firmware/pico_b/` | Real firmware skeletons: timers, UART link, encoders, kill switch, dual-core split, VGA dashboard layout | Plumbing done; signal generation, DSP, classifier, stimulation mapping are `TODO` |
| `firmware/common/` | `board_config.h` (all pins), `link_protocol.h` (7-byte packet), `encoder.h` (quadrature decoder) | Shared by every program |
| `firmware/third_party/` | Hunter Adams VGA driver + Bruce Land protothreads header copied from your galton project, with `ATTRIBUTION.md` | Cite in the report |
| `docs/` | Proposal PDF, `wiring.md`, `references_and_reading.md` | |
| `logs/` | Drop serial captures and photos here | empty |
| `Simulator pico/` | Python-only scratch: `MathNBforSynthesis.ipynb` (Fourier ECG synthesis math) and `sampling.py` (imported by that notebook). Not firmware | Active |
| `_archive/` | Old Lab 2 template, its build output, duplicate VGA/SDK files, Hunter Adams demos clone. See `_archive/WHAT_IS_HERE.md` | Parked, nothing deleted |

## Building
Open `firmware/` in VS Code with the Raspberry Pi Pico extension and use **Import Project**, choosing the ARM toolchain.
Targets: `bringup_uart_tx`, `bringup_uart_rx`, `bringup_enc_a`, `bringup_enc_b`, `bringup_vga`, `pico_a`, `pico_b`.
Hold BOOTSEL while plugging in, then drag the `.uf2` from `build/` onto the `RPI-RP2` drive.

**Board:** your boards are Pico 2 (RP2350), so `firmware/CMakeLists.txt` sets `PICO_BOARD pico2`. For a plain Pico (RP2040), change that one line to `pico`.

## Design choices already baked in (change if you disagree; details in notebook Section 6)
- One-way A -> B link on `uart1` (GP8 -> GP9), 115200 baud, 250 samples/s, 7-byte packets, signals only. B never sees C.
- True C is printed on A's USB serial so B's classification can be scored offline.
- `printf` uses USB serial; hardware UART stdio is disabled so it cannot collide with the link.
- Core 0 (B): receive + DSP + classify. Core 1 (B): encoders, stimulation parameters, VGA.
- Encoders polled at 2 kHz from a timer; kill switch is momentary.

## Caveats
- The firmware was syntax-checked against stub headers but **never compiled with the real Pico SDK or run on hardware**. Expect to fix small errors in step 1 of the checklist.
- Simulator constants (HR/RMSSD/SBP/PAT mappings, population spreads, band edges) are placeholders, not literature values.
