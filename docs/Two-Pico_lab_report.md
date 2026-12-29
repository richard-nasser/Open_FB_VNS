# Two-Pico arousal simulator and estimator: ECE 5730 final project

Richard Nasser · December 23, 2026

## Overview

Two Raspberry Pi Pico 2 boards model the sensing half of a closed-loop vagus nerve stimulation (VNS) device. Such a device has to decide from a body signal when to act, which is hard to test without a patient, so one board plays the patient and the other plays the device.

**Pico A, the simulator,** lets a hidden arousal state drift around a setpoint that I turn with a rotary dial. Every heartbeat it converts arousal into heart rate, beat-to-beat variability and T/U-wave timing, synthesizes an EKG with power-line and muscle-like noise, and streams it at 1 kHz. **Pico B, the estimator,** sees only the EKG. It finds each R peak with an adaptive threshold, averages the last ten beats into a heart rate, and reports an arousal level from 1 to 10, shown live beside the hidden truth.

This is my individual project for ECE 5730, Cornell's microcontrollers course (Fall 2026). Claude, Anthropic's AI assistant, wrote part of the code, as credited at the end. The project stops at the level estimate and has no stimulation output. The arousal-to-heart-rate curve is a model: its direction follows the literature, its numbers are my choices, and the estimator inverts the same curve. So it tests the signal chain, not the physiology. It exercises embedded C on the RP2350, interrupt-driven input, a binary serial protocol, and real-time synthesis and detection against a 1 ms budget.

## Design

### Why heart rate stands in for arousal

Closed-loop VNS already exists: LivaNova's AspireSR adds a stimulation when it detects a heart-rate rise ([AspireSR FAQ](https://www.livanova.com/epilepsy-vnstherapy/en-us/hcp/products/aspiresr-faqs); [Fisher et al., 2021](https://doi.org/10.3389/fneur.2020.610379)). I took the direction of each effect from the literature. Heart rate rises with EEG arousal intensity ([Azarbarzin et al., 2014](https://doi.org/10.5665/sleep.3560)), and I fitted a power law to that relation on a 70 bpm baseline. The T wave moves earlier, about 1.5 ms per bpm ([Nalivaiko et al., 2007](https://doi.org/10.1152/ajpregu.00642.2006)). Variability falls with emotional arousal ([Raz and Lahad, 2022](https://doi.org/10.3389/fpsyt.2022.933692); [Di Bernardi Luft and Bhattacharya, 2015](https://doi.org/10.1038/srep15717)).

The mapping is my assumption. Azarbarzin's scale rates sleep arousals, [Huo et al. (2023)](https://doi.org/10.1371/journal.pone.0284167) found variability rising during sleep arousals, and the base rate, RMSSD range and waveform parameters are my own values. The result is a pseudo-realistic model for exercising a digital system, not an accurate physiological simulator.

### The model in five equations

Once per heartbeat, two slow random drives push a hidden arousal state A (constants are in the Pico A section).

> α(t) = (1 − γα) · α(t−1) + σα · ε(t)

> θ(t) = (1 − γθ) · θ(t−1) + γθ · α(t) + σθ · ε′(t)

Then A steps toward the dial setting C and is clamped to 0 to 100.

> A(t) = clamp( A(t−1) + k1 · θ(t) + k2 · (C − A(t−1)), 0, 100 )

With a = A/10, arousal sets the heart rate, from 70 bpm at a = 0 to 86.4 bpm at a = 10. Pico B inverts that map from the heart rate it measures.

> HR(a) = 70 + 0.4 · [ (a + 1)^1.56 − 1 ]  bpm

> â = ( (HR − 70) / 0.4 + 1 )^(1/1.56) − 1,    level = 1 + floor(â)

## Hardware

Two Pico 2 boards on one breadboard, a rotary encoder, two 0.1 uF capacitors and a reset button per board. Pico A knows the truth and Pico B has to infer it, so they share only an EKG stream. A one-way UART carries the samples and, for plotting, the truth values, and Pico B never uses the truth in its estimate. Pico B's USB cable powers both boards and carries its serial output to the laptop, where the Teleplot extension in VS Code plots it. Pins are listed in [`wiring.md`](wiring.md).

![Hardware schematic](images/hardware-schematic.png)

Figure 1. Hardware schematic. Pico B powers Pico A over VSYS and a shared ground, GP0 on Pico A feeds GP1 on Pico B over UART, and the rotary encoder with its two 0.1 uF capacitors is wired to Pico A.

**UART link.** UART0 at 115200 baud, from Pico A's GP0 TX to Pico B's GP1 RX, with a shared ground. One-way means one signal wire, no processor time spent toggling pins, and room for truth values to ride along.

**Rotary encoder (dial C).** The dial sets the arousal setpoint C, the simulator's only input. I used the lab-kit encoder because it is digital and needs no ADC, with the setup adapted from Group Lab 2. Both outputs use the internal pull-ups, and an interrupt on each falling edge of B reads A for direction: A high steps C down, A low steps C up. C starts at 50, changes by 1 per click and is clamped to 0 to 100. To debounce, I put a 0.1 uF capacitor from each of GP14 and GP15 to ground, as in Lab 2, in place of a 5 ms software lockout that is now commented out.

## Pico A: the simulator

### Arousal drift

The dial sets a target C, not arousal itself. The firmware generates a hidden arousal A (0 to 100) that wanders around C, because a real body's autonomic balance drifts, so a device has to estimate a moving state, and a steady test signal can hide prototype problems.

The drift is a two-stage discrete Ornstein-Uhlenbeck cascade, tuned in a planning notebook and ported to C, run once per heartbeat. A is the arousal, theta is a slower velocity term that kicks A, and alpha is the slowest drive, which theta follows. Each drift variable gets a Gaussian draw per beat and keeps (1 − gamma) of its last value, so a push persists for several beats with no history buffer. The constant k1 sets how hard theta kicks A, and k2 how hard A is pulled toward C.

Constants: k1 = 0.5, k2 = 0.55, gamma_alpha = 0.075, gamma_theta = 0.3, sigma_alpha = 0.9, sigma_theta = 0.5, with draw standard deviations of 3.7 for alpha and 0.7 for theta. A is stored as an int, which truncates toward zero and biases it about half a unit low.

### Arousal map

After A updates, the map sets three parameters for the next beat: its cycle length, its beat-to-beat variability and the position of the T and U waves. The P wave, the QRS complex and all amplitudes stay fixed, because I found no quantitative relation for them.

| Parameter | Rule | At a = 0 | At a = 10 |
| --- | --- | --- | --- |
| Heart rate | 70 + 0.4[(a + 1)^1.56 - 1] bpm | 70 bpm (857 ms per beat) | 86.4 bpm (694 ms per beat) |
| Variability | RMSSD = 47 - 2a ms | 47 ms | 27 ms |
| T and U wave shift | 1.5 ms earlier per bpm of rise | 0 ms | about 25 ms earlier |

Each beat's length gets zero-mean uniform jitter with a standard deviation of RMSSD divided by the square root of 2, so the jitter produces the target RMSSD. The map is in `pico_sim/arousal_map.h`, which Claude wrote from references 1 to 5.

### EKG synthesis

Each beat is built sample by sample as a Fourier series, following the modular method of [Tamar and Al-Sulaifanie](https://doi.org/10.64362/zjse.210). A beat is the sum of seven subwaves: parabolic P, T and U arches, and straight Q, R, S and SE segments, where SE returns the trace to baseline. `wave.h` gives each subwave its half width, time shift and amplitude. Before each beat, the program applies the map's T and U shift and computes the coefficients for 40 harmonics once, so each sample is a short sum, with T the beat length in ms:

> s(t) = a0 + Σ (k = 1 to 40) [ Ak · cos(ωk · t) + Bk · sin(ωk · t) ],    ωk = 2πk / T

I chose 40 harmonics over the paper's 99 because they give a recognizable EKG well inside the 1 ms budget. Each sample costs 40 calls each to `cosf` and `sinf`, so I built for the Pico 2's ARM Cortex-M33 cores, which have a single-precision FPU, instead of its RISC-V cores. With a 1 ms sleep still in the loop, the sample period was about 2.04 ms on RISC-V and 1.05 ms on ARM, so the work per sample fell from about 1.04 ms to about 0.05 ms. The loop now waits for an absolute 1 ms tick with `sleep_until`. I added the noise after these measurements and have not re-measured the final rate (see Results still to come).

### Noise and streaming

Two noise sources keep Pico B's detector from working on a clean inverse of the simulator: 60 Hz power-line interference at 0.01 mV, and EMG-like muscle noise, a sum of 12 sinusoids from 20 to 130 Hz in 10 Hz steps with random amplitude and frequency jitter, scaled to about 0.03 mV.

The main loop runs one beat at a time. Halfway through, it updates A, sends a truth frame, recomputes the map and draws the next beat length. Every sample it sends an EKG frame and waits for the next 1 ms tick.

| Frame | Bytes | Sent |
| --- | --- | --- |
| EKG sample | 0xAA, then a 4-byte float | Every 1 ms |
| Truth | 0xBB, C, A rounded to a byte | Once per beat, mid-beat |

Samples use 5 bytes per millisecond, about 43% of the 11.52 kB/s that 115200 baud (8N1) carries.

## Pico B: the estimator

**Frame parsing.** Pico B reads UART0 on GP1. A 0xAA byte starts a 4-byte float EKG sample. A 0xBB byte starts a truth frame, C and A, each checked to be at most 100, which Pico B turns into a truth level (A divided by 10 plus 1, or 10 at A = 100). Other bytes are skipped, so the parser resynchronizes on the next header, samples beyond plus or minus 2.0 are dropped, and a second of silence prints "nothing on GP1". Each accepted sample counts as 1 ms of EKG time, so heart rate depends on samples between peaks, not on how fast they arrive.

**R-peak detector.** The detector works on the absolute value of the EKG and tracks an adaptive threshold I call the lid, starting at 0.5. Each sample raises it by alpha times rho (0.0097) if the sample is above it and lowers it by alpha times (1 - rho) (0.0003) if not, with alpha = 0.01 and rho = 0.97. That balance leaves about 3% of samples above the lid, so only the R peaks poke through. A peak is a local maximum above the lid, more than 300 samples after the last one.

**Heart rate and level.** An R-R interval is kept only if it is 450 to 1300 ms (133 to 46 bpm), and a rejected one still updates the last-peak time. The last ten kept intervals fill a ring buffer, and the heart rate is 60000 divided by their mean in ms. RMSSD is printed too, but the level uses heart rate alone. The level inverts the arousal map, with hysteresis so it does not flicker near a boundary: level L covers a from L - 1 to L, and it changes only once a moves 0.25 past the edge.

```c
a = powf(fmaxf(hr - 70, 0) / 0.4f + 1, 1 / 1.56f) - 1;
if (level == 0 || a < level - 1.25f || a > level + 0.25f) level = 1 + (int)a;
if (level > 10) level = 10;
```

**Output.** Pico B prints `hr`, `rmssd` and `level` once per beat, `C`, `A` and `truth` once per truth frame, and every fourth EKG sample as `ecg`. Teleplot plots them live on one time axis.

## What did not work

| First attempt | What went wrong | What I changed to |
| --- | --- | --- |
| 5 ms software lockout for the encoder | A stopgap until the lab capacitors arrived | A 0.1 uF capacitor on each encoder output |
| Firmware built for RISC-V | About 2.04 ms per sample, half speed | The ARM Cortex-M33 build |
| 99 harmonics, as in the paper | More computation than a recognizable EKG needs | 40 harmonics |
| Text lines over the UART | About 10 bytes per sample, nearly filling the link | Binary frames, 5 bytes per sample |

## Results still to come

I haven't measured how well the estimator tracks the truth, so there is no accuracy claim yet. Still to measure:

- how often the level matches the hidden truth or is within one level, and how many seconds it lags after a step in the dial;
- the simulator's real sample rate with the noise running, against the 1 kHz target;
- screenshots of the live plots and EKG traces at low and high arousal.

## Next steps

- Convert the level to a z-scored combination of heart rate and variability (RMSSD), which Pico B already computes, and tune it on real EKG data.
- Check the simulator and the estimator against a real signal with a known excitation.

## References and credits

This is a course project and a bench simulator, not a medical device. Source code: [github.com/richard-nasser/Open_FB_VNS](https://github.com/richard-nasser/Open_FB_VNS)

1. Azarbarzin A, Ostrowski M, Hanly P, Younes M. Relationship between arousal intensity and heart rate response to arousal. SLEEP 2014;37(4):645-653. [doi:10.5665/sleep.3560](https://doi.org/10.5665/sleep.3560)
2. Nalivaiko E, Catcheside PG, Adams A, Jordan AS, Eckert DJ, McEvoy RD. Cardiac changes during arousals from non-REM sleep in healthy volunteers. Am J Physiol Regul Integr Comp Physiol 2007;292:R1320-R1327. [doi:10.1152/ajpregu.00642.2006](https://doi.org/10.1152/ajpregu.00642.2006)
3. Di Bernardi Luft C, Bhattacharya J. Aroused with heart: modulation of heartbeat evoked potential by arousal induction and its oscillatory correlates. Sci Rep 2015;5:15717. [doi:10.1038/srep15717](https://doi.org/10.1038/srep15717)
4. Raz S, Lahad M. Physiological indicators of emotional arousal related to ANS activity in response to associative cards for psychotherapeutic PTSD treatment. Front Psychiatry 2022;13:933692. [doi:10.3389/fpsyt.2022.933692](https://doi.org/10.3389/fpsyt.2022.933692)
5. Huo J, Quan SF, Roveda J, Li A. Coupling analysis of heart rate variability and cortical arousal using a deep learning algorithm. PLoS ONE 2023;18(4):e0284167. [doi:10.1371/journal.pone.0284167](https://doi.org/10.1371/journal.pone.0284167)
6. Tamar MA, Al-Sulaifanie AK. Modular time-domain ECG synthesis using Fourier series. Zanin J Sci Eng 2026;2(2):1-18. [doi:10.64362/zjse.210](https://doi.org/10.64362/zjse.210) (CC BY-NC-SA 4.0)
7. Fisher B, DesMarteau JA, Koontz EH, Wilks SJ, Melamed SE. Responsive vagus nerve stimulation for drug resistant epilepsy: a review of new features and practical guidance for advanced practice providers. Front Neurol 2021;11:610379. [doi:10.3389/fneur.2020.610379](https://doi.org/10.3389/fneur.2020.610379)
8. LivaNova. AspireSR FAQs for physicians. [livanova.com](https://www.livanova.com/epilepsy-vnstherapy/en-us/hcp/products/aspiresr-faqs). Accessed December 25, 2026.

**Credits.** The Raspberry Pi Pico C/C++ SDK, and [Teleplot](https://github.com/nesnes/teleplot) for live plotting. The encoder interrupt approach comes from Group Lab 2 in ECE 5730, and the EKG synthesis from reference 6, implemented from the paper's equations. Claude, Anthropic's AI assistant, wrote the arousal map (`pico_sim/arousal_map.h`) from references 1 to 5, checked the Fourier-synthesis math in my design notebook, and helped fix the peak detector and the loop timing. Raspberry Pi and Pico are trademarks of Raspberry Pi Ltd. AspireSR is a LivaNova product name, used here only to describe existing closed-loop VNS.
