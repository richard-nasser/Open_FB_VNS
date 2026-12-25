# Two-Pico arousal simulator and estimator: ECE 5730 final project

Richard Nasser · December 23, 2026

## Overview

This project contains one Raspberry Pi Pico 2, which simulates a patient whose heart rate reacts to a hidden arousal parameter, while a second sees only the live EKG and estimates that arousal level.

This is my individual project for ECE 5730, Cornell's microcontrollers course, in Fall 2026. Claude, Anthropic's AI assistant, wrote part of the code, as credited at the end. It is the sensing half of a closed-loop vagus nerve stimulation (VNS) device. Such a device has to decide from a body signal when to act, and that decision is hard to test without a patient, so the first board plays the patient and the second plays the device.

Pico A, the simulator, lets a hidden arousal state drift on its own around a setpoint that I turn with a rotary dial. On every heartbeat it converts that arousal into heart rate, beat-to-beat variability and T/U-wave timing, synthesizes the EKG, adds power-line and muscle-like noise, and streams the result at a 1 kHz sample rate. Pico B, the estimator, receives only the EKG samples. It detects each R peak with an adaptive threshold, averages the last ten beats into a heart rate, and reports an arousal level from 1 to 10, which a live plot shows beside the hidden truth. A one-way UART carries the samples and the truth values from A to B, and one USB cable powers both boards and carries Pico B's output to the laptop.

The project stops at the level estimate and has no stimulation output. The arousal-to-heart-rate curve is a model: its direction follows the literature, and its numbers are my choices, picked to give the estimator a usable range. The estimator inverts that same curve, so the project tests the signal chain, not the physiology.

It exercises embedded C on the RP2350, interrupt-driven input with hardware debounce, a binary serial protocol, real-time signal synthesis and detection against a 1 ms sample budget, and building a working model from papers.

## Background and design

A closed-loop stimulator has to estimate the patient's state from the body signal alone, so I split the simulator and the estimator onto two boards that share nothing but an EKG stream.

### Why heart rate stands in for arousal

Closed-loop VNS already exists. LivaNova's AspireSR has an AutoStim mode that adds a stimulation when it detects a heart-rate rise ([AspireSR FAQ](https://www.livanova.com/epilepsy-vnstherapy/en-us/hcp/products/aspiresr-faqs); [Fisher et al., 2021](https://doi.org/10.3389/fneur.2020.610379)). Detecting that kind of state from an EKG is the sensing problem I wanted to build and test on a bench. I took the direction of each effect from the literature:

- For heart rate, [Azarbarzin et al. (2014)](https://doi.org/10.5665/sleep.3560) relate the heart-rate rise to EEG arousal intensity during sleep arousals. I fitted a power law to that relation and added a 70 bpm awake baseline.
- For T-wave timing, [Nalivaiko et al. (2007)](https://doi.org/10.1152/ajpregu.00642.2006) measured QT shortening of about 12 ms for a 9 bpm rise and 20 ms for a 13 bpm rise, roughly 1.5 ms per bpm.
- For variability, [Raz and Lahad (2022)](https://doi.org/10.3389/fpsyt.2022.933692) and [Di Bernardi Luft and Bhattacharya (2015)](https://doi.org/10.1038/srep15717) report lower heart-rate variability with emotional arousal, so my RMSSD falls as arousal rises.

Three caveats apply. Azarbarzin's scale rates EEG arousal in sleep, so using it as a general 0 to 10 arousal index is my assumption. [Huo et al. (2023)](https://doi.org/10.1371/journal.pone.0284167) found variability rising during sleep arousals, so falling RMSSD is my choice rather than a settled fact. And the base heart rate, the RMSSD range and every other waveform parameter are my own values. The result is a pseudo-realistic model for exercising a digital system, not an accurate physiological simulator.

### The model in five equations

Once per heartbeat, two slow random drives push a hidden arousal state A (the constants are in the Pico A section).

> α(t) = (1 − γα) · α(t−1) + σα · ε(t)

> θ(t) = (1 − γθ) · θ(t−1) + γθ · α(t) + σθ · ε′(t)

Then A steps toward the dial setting C and is clamped to 0 to 100.

> A(t) = clamp( A(t−1) + k1 · θ(t) + k2 · (C − A(t−1)), 0, 100 )

With a = A/10, arousal sets the heart rate. It rises from 70 bpm at a = 0 to 86.4 bpm at a = 10.

> HR(a) = 70 + 0.4 · [ (a + 1)^1.56 − 1 ]  bpm

Pico B inverts that map from the heart rate it measures.

> â = ( (HR − 70) / 0.4 + 1 )^(1/1.56) − 1,    level = 1 + floor(â)

### Split across two boards

Pico A knows the truth and Pico B has to infer it. Only EKG samples and, for plotting, the truth values cross the link, and Pico B never uses the truth to compute its estimate. The UART is the only connection between the boards, and the laptop sees both the estimate and the truth. End to end, the signal path is:

- Pico A (pico_sim): dial C (rotary encoder, 0.1 uF debounce) → arousal drift (hidden A wanders around C) → arousal map (heart rate, variability, T/U timing) → EKG synthesis (40 harmonics, 60 Hz and EMG-like noise)
- One-way UART, 115200 baud: EKG samples and truth values, from Pico A to Pico B
- Pico B (Pico_Stim): frame parser (0xAA EKG sample, 0xBB truth frame) → peak detector (adaptive threshold on |EKG|) → heart rate (mean R-R interval of last 10 beats) → level 1 to 10 (inverts the map, with hysteresis)
- USB: serial output to the laptop, and power for both boards
- Laptop: Teleplot plots the level, heart rate, EKG and truth

### Design choices

| Choice | Alternative | Why |
| --- | --- | --- |
| Two boards | One board running both | The estimator sees only an EKG stream, as a real device would, so it can't read shared variables. |
| One-way UART | Another bus | UART is a hardware peripheral, so neither processor toggles pins to send bits. It carries any byte format, so truth values can ride along. |
| Binary frames | Text lines | A frame is 5 bytes per sample, about 43% of what 115200 baud carries. A text line per sample is about 10 bytes, near the link's limit. |
| ARM cores | RISC-V cores | Each sample calls cosf and sinf 40 times, and the Cortex-M33 has a single-precision FPU. The sample period fell from 2.04 ms to 1.05 ms, which is about 1.04 ms of work per sample down to about 0.05 ms. |
| 40 harmonics | 99, as in the source paper | 40 gives a recognizable EKG inside the 1 ms sample budget. |
| Hardware debounce | Software lockout | Two 0.1 uF capacitors on the encoder. The lockout code is still in the source, commented out. |

## Hardware

The build is two Raspberry Pi Pico 2 boards on one breadboard, one rotary encoder, two 0.1 uF capacitors and a reset button per board.

![Hardware schematic](images/hardware-schematic.png)

Figure 1. Hardware schematic. Pico B powers Pico A over VSYS and a shared ground, GP0 on Pico A feeds GP1 on Pico B over UART, and the rotary encoder with its two 0.1 uF capacitors is wired to Pico A.

### Power and programming

I built and programmed Pico A first, on its own, over a micro USB cable. Once Pico B was added, both boards stayed flashable over USB but were wired together for data and power. While running, Pico B's USB connection powers both boards: Pico B's VSYS and ground pins feed Pico A's. That was simpler than finding a battery harness or a second USB cable and adapter. Pico B also prints its output to the laptop over USB serial, which I read in the VS Code terminal and plot with the Teleplot extension.

### Wiring

| Connection | From | To |
| --- | --- | --- |
| Encoder A | Encoder A pin | Pico A GP14 (pin 19), with 0.1 uF to ground |
| Encoder B | Encoder B pin | Pico A GP15 (pin 20), with 0.1 uF to ground |
| Encoder common | Encoder common pin | Pico A GND (pin 18) |
| Data | Pico A GP0, UART0 TX (pin 1) | Pico B GP1, UART0 RX (pin 2) |
| Power | Pico B VSYS (pin 39) | Pico A VSYS (pin 39) |
| Ground | Pico B GND (pin 38) | Pico A GND (pin 38) |
| Reset | Button from RUN (pin 30) to GND (pin 28) | One on each board |

### Rotary encoder (dial C)

The dial sets the arousal setpoint C, the simulator's only user input. I used the encoder from the class lab kit because it is digital, needs no ADC, takes two GPIO pins and a ground, and clicks in repeatable steps. The setup is adapted from the encoder in Group Lab 2.

Both outputs use the Pico's internal pull-up resistors. They are square waves a quarter cycle apart. An interrupt fires on each falling edge of B, and the level of A on that edge gives the direction: A high steps C down (counterclockwise) and A low steps C up (clockwise). C is a volatile int that starts at 50, changes by 1 per click, and is clamped to 0 to 100.

Mechanical contacts bounce, so one click can produce several edges. I first wrote a 5 ms software lockout that ignored edges after each counted click. Once the capacitors arrived from the lab, I bridged one from each of GP14 and GP15 to ground, as in Lab 2. The lockout code is commented out, so the final build debounces in hardware only.

### UART link

Pico A sends to Pico B on UART0 at 115200 baud, from Pico A's GP0 TX to Pico B's GP1 RX, with a shared ground. It is one-way, so it needs one signal wire. UART is a hardware peripheral of the RP2350, so neither processor spends time toggling pins to send or receive bits. It also carries any byte format I define, so any ground-truth value I want to monitor on Pico A can travel to Pico B and appear in Teleplot beside the estimate.

## Pico A: the simulator

Pico A turns the dial setting into an EKG in four steps: drift the hidden arousal, map arousal to beat parameters, synthesize the beat, and stream the samples.

### Arousal drift

The encoder doesn't set arousal directly. It sets a target C, and the firmware generates a hidden arousal A (0 to 100) that wanders around C. I did this on purpose. In a body the autonomic balance drifts continuously, with or without stimulation, so a device that reacts to a physiological state has to estimate a moving one, and testing against a steady or scripted signal can hide problems in a prototype.

To get a mean-reverting wander that still follows the dial, I wrote a two-stage discrete Ornstein-Uhlenbeck cascade. I scripted and tuned it in a planning notebook, then ported it to C. It runs once per heartbeat, halfway through the beat, and has three state variables:

- A is the true arousal.
- theta is a velocity term that kicks A once per beat. It moves more slowly than A.
- alpha is a slow drive that theta follows. It drifts the slowest.

Each drift variable is driven by a Gaussian draw once per beat and forgets at a rate gamma: every beat keeps (1 - gamma) of its previous value. A push in one direction therefore persists for several beats, and no history buffer is needed. The constant k1 sets how strongly theta kicks A, and k2 sets how strongly A is pulled toward C.

| Constant | Value | Role |
| --- | --- | --- |
| k1 | 0.5 | How strongly theta kicks A |
| k2 | 0.55 | Pull of A toward C |
| gamma_alpha | 0.075 | Forgetting rate of alpha |
| gamma_theta | 0.3 | Forgetting rate of theta |
| sigma_alpha | 0.9 | Noise scale of alpha |
| sigma_theta | 0.5 | Noise scale of theta |
| std_alpha | 3.7 | Standard deviation of alpha's Gaussian draw |
| std_theta | 0.7 | Standard deviation of theta's Gaussian draw |

Gaussian draws use a Box-Muller transform on `rand()`. A is stored as a file-scoped int, so each update truncates toward zero, which biases A about half a unit low. Storing it as a float would remove the bias at some extra computation.

### Arousal map

After A updates, the arousal map converts it into three parameters for the next beat: its cycle length, its beat-to-beat variability and the position of the T and U waves. The P wave, the QRS complex and every wave amplitude stay fixed, because I could not find a quantitative relation for them in the literature.

| Parameter | Rule | At a = 0 | At a = 10 |
| --- | --- | --- | --- |
| Heart rate | 70 + 0.4[(a + 1)^1.56 - 1] bpm | 70 bpm (857 ms per beat) | 86.4 bpm (694 ms per beat) |
| Variability | RMSSD = 47 - 2a ms | 47 ms | 27 ms |
| T and U wave shift | 1.5 ms earlier per bpm of rise | 0 ms | about 25 ms earlier |

Each beat's length gets a random jitter: uniform, zero mean, with a standard deviation of RMSSD divided by the square root of 2, so the jitter produces the target RMSSD. The beat length is also floored at a minimum that shifts with the T and U position.

The map is implemented in `pico_sim/arousal_map.h`, which Claude wrote from references 1 to 5.

### EKG synthesis

Each heartbeat is built sample by sample as a Fourier series, following the modular method of [Tamar and Al-Sulaifanie](https://doi.org/10.64362/zjse.210). A beat is the sum of seven subwaves. P, T and U are parabolic arches. Q, R, S and SE are straight line segments, where SE returns the trace from the S trough to the baseline. A constant table in `wave.h` gives each subwave its half width, time shift and amplitude.

Before every beat, after A updates, the arousal map's T and U shift is applied to the wave table, and the beat's coefficients are computed once. For each of 40 harmonics, the program rotates every subwave's coefficients by its time shift and sums them. Each sample is then a DC term plus a short sum, with T the beat length in ms:

> s(t) = a0 + Σ (k = 1 to 40) [ Ak · cos(ωk · t) + Bk · sin(ωk · t) ],    ωk = 2πk / T

I chose 40 harmonics over the paper's 99 because 40 gives a visibly recognizable EKG well inside the 1 ms sample budget. Each sample costs 40 calls each to `cosf` and `sinf`, so I built for the Pico 2's ARM Cortex-M33 cores, which have a single-precision FPU, instead of its RISC-V cores. I measured the sample period in Teleplot while each sample still ended in a fixed 1 ms sleep: about 2.04 ms on RISC-V and about 1.05 ms on ARM. Subtracting the sleep, the work per sample was about 1.04 ms on RISC-V, which is over budget, and about 0.05 ms on ARM. The loop now waits for the next absolute 1 ms tick with `sleep_until`, so it holds 1 kHz as long as one sample's work stays under 1 ms. I added the noise generators after those measurements and have not re-measured the final rate (see Results still to come).

### Noise

I added two noise sources so that Pico B's detector is not working on a clean inverse of the simulator.

- Power-line interference: a free-running 60 Hz sine with 0.01 mV amplitude, like the interference in any wall-powered EKG in the US.
- EMG-like muscle noise: a sum of 12 sinusoids from 20 to 130 Hz in 10 Hz steps. Each has a Gaussian random amplitude weight and a Gaussian random frequency jitter, redrawn every sample, so the phases become random. The sum is scaled to about 0.03 mV.

### Streaming loop

The main loop runs one beat at a time. At the middle of each beat it updates A, sends a truth frame, recomputes the map and draws the next beat length. Every sample it sends an EKG frame and waits until the next absolute 1 ms tick.

| Frame | Bytes | Sent |
| --- | --- | --- |
| EKG sample | 0xAA, then a 4-byte float | Every 1 ms |
| Truth | 0xBB, C, A rounded to a byte | Once per beat, mid-beat |

The samples use 5 bytes per millisecond, about 43% of the 11.52 kB/s that 115200 baud (8N1) can carry.

## Pico B: the estimator

Pico B reads the UART stream, finds each R peak, averages the last ten beat intervals into a heart rate, and inverts the arousal map to report a level from 1 to 10.

### Frame parsing

Pico B reads UART0 on GP1 at 115200 baud. A byte of 0xAA starts an EKG sample, followed by a 4-byte float. A byte of 0xBB starts a truth frame with two bytes, C and A. Pico B checks that both are at most 100, converts A to a truth level, and prints them. The truth level is 10 when A is 100 and A divided by 10 plus 1 otherwise. Any other byte is skipped, so the parser resynchronizes on the next header. Samples outside plus or minus 2.0 are treated as corrupt and dropped. After one second of silence it prints "nothing on GP1", which makes a bad link obvious.

Each accepted sample counts as one millisecond of EKG time, so beat intervals are counted in samples. The heart rate depends on how many samples fall between peaks, not on how fast the samples arrive.

### R-peak detector

The detector works on the absolute value of the EKG and keeps an adaptive threshold that I call the lid. The lid starts at 0.5. On every sample it rises by alpha times rho (0.0097) if the sample is above it and falls by alpha times (1 - rho) (0.0003) if not, with alpha = 0.01 and rho = 0.97. Balancing the two rates puts about 3% of samples above the lid, so the lid tracks roughly the 97th percentile of the signal and only the R peaks poke through.

A sample counts as a peak when it is a local maximum above the lid and more than 300 samples have passed since the last peak. The 300 ms window keeps one beat from being counted twice.

| Parameter | Value |
| --- | --- |
| Lid start | 0.5 |
| Lid rise and fall per sample | 0.0097 and 0.0003 |
| Minimum gap between peaks | 300 samples |
| Accepted R-R interval | 450 to 1300 ms |
| Averaging window | 10 intervals |
| Level hysteresis | 0.25 of a level |

### Heart rate and level

The interval between two peaks is kept only if it falls between 450 and 1300 ms, which is 133 to 46 bpm. A rejected interval still updates the time of the last peak, so one bad beat does not spoil the next. The last ten accepted intervals sit in a ring buffer, and nothing is reported until it is full. The heart rate is 60000 divided by the mean interval in ms. Pico B also computes RMSSD over the window and prints it, but the level uses heart rate alone.

The level inverts the arousal map from Pico A. A hysteresis band stops the output from flickering when the estimate sits near a boundary. Level L covers a from L - 1 to L, and the level only changes once a moves 0.25 past the edge of the current level.

```c
a = powf(fmaxf(hr - 70, 0) / 0.4f + 1, 1 / 1.56f) - 1;
if (level == 0 || a < level - 1.25f || a > level + 0.25f) level = 1 + (int)a;
if (level > 10) level = 10;
```

### Output

Pico B prints Teleplot lines over USB serial: `hr`, `rmssd` and `level` once per beat after the window fills, `C`, `A` and `truth` once per truth frame, and every fourth EKG sample as `ecg`. Teleplot draws them live, so the estimated level and the hidden truth appear on the same time axis.

### Limits

- The level uses heart rate only. The truth values are printed for comparison and never enter the estimate.
- A ten-beat average means the estimate lags changes in arousal by several beats.
- Heart rate alone cannot separate arousal from other causes of a faster heart.
- The estimator inverts the same curve that generated the signal, so a good match shows the signal chain works, not that the model is physiologically right.
- There is no stimulation output. The board only prints a number.

## What did not work, and what I learned

Five things changed during the build.

| First attempt | What went wrong | What I changed to |
| --- | --- | --- |
| 5 ms software lockout to debounce the encoder | It was a stopgap until the capacitors arrived from the lab | A 0.1 uF capacitor on each encoder output; the lockout is commented out |
| Firmware built for the RISC-V cores | The simulator ran at about half speed: about 1.04 ms of work per sample, so the loop took 2.04 ms with its 1 ms sleep | The ARM Cortex-M33 build, about 0.05 ms of work per sample, in a loop that waits for an absolute 1 ms tick |
| 99 harmonics, as in the source paper | More computation per sample than a recognizable EKG needs | 40 harmonics |
| Text lines over the UART, one per sample | About 10 bytes per sample (`ecg:%.3f`), which at 1000 samples per second nearly fills the 11.52 kB/s that 115200 baud carries | Binary frames, 5 bytes per sample |
| First link test | Both programs used UART1, but the wires were on GP0 and GP1, which belong to UART0, so Pico B printed "nothing on GP1". An old build was also still on Pico B | UART0 on both boards, and a fresh build on Pico B |

Three lessons I took from it:

- Measure the work per sample, not only the sample rate. The sleep in my loop hid that the RISC-V build needed over a millisecond per sample, and switching cores fixed it without tuning any code.
- Test a new link with a plain receiver before building on it. My first test printed nothing, and the cause was a UART mismatch plus a stale build on the board.
- Let hardware do what it can. Two 0.1 uF capacitors handle the encoder bounce, so no debounce code runs on the board. The 5 ms software lockout was only a stopgap until the capacitors came in.

## Status and what comes next

Both boards run together: the dial steers a hidden arousal, Pico A streams the EKG, and Pico B reports a level that I watch live next to the truth. I demonstrated this in the course's final-project demo.

### Results still to come

I haven't measured how well the estimator tracks the truth, so this draft makes no accuracy claim. Still to measure:

- how often the estimated level matches the hidden truth level, and how often it is within one level;
- how many seconds the estimate lags after a step in the dial setting;
- the simulator's real sample rate, with the noise generators running, against the 1 kHz target;
- screenshots of the live plots and EKG traces at low and high arousal.

### Next steps

- Convert the level to a z-scored combination of heart rate and variability (RMSSD), which Pico B already computes, and tune it on real EKG data.
- Estimate how accurate the simulator is. Compare its signal with that of a known excitation and estimate the accuracy of my protocols.
- Estimate how accurate the estimator is. Run it on a real signal with a known excitation.

## References and credits

This is a course project and a bench simulator, not a medical device. Source code: [github.com/richard-nasser/Open_FB_VNS](https://github.com/richard-nasser/Open_FB_VNS)

### References

1. Azarbarzin A, Ostrowski M, Hanly P, Younes M. Relationship between arousal intensity and heart rate response to arousal. SLEEP 2014;37(4):645-653. [doi:10.5665/sleep.3560](https://doi.org/10.5665/sleep.3560)
2. Nalivaiko E, Catcheside PG, Adams A, Jordan AS, Eckert DJ, McEvoy RD. Cardiac changes during arousals from non-REM sleep in healthy volunteers. Am J Physiol Regul Integr Comp Physiol 2007;292:R1320-R1327. [doi:10.1152/ajpregu.00642.2006](https://doi.org/10.1152/ajpregu.00642.2006)
3. Di Bernardi Luft C, Bhattacharya J. Aroused with heart: modulation of heartbeat evoked potential by arousal induction and its oscillatory correlates. Sci Rep 2015;5:15717. [doi:10.1038/srep15717](https://doi.org/10.1038/srep15717)
4. Raz S, Lahad M. Physiological indicators of emotional arousal related to ANS activity in response to associative cards for psychotherapeutic PTSD treatment. Front Psychiatry 2022;13:933692. [doi:10.3389/fpsyt.2022.933692](https://doi.org/10.3389/fpsyt.2022.933692)
5. Huo J, Quan SF, Roveda J, Li A. Coupling analysis of heart rate variability and cortical arousal using a deep learning algorithm. PLoS ONE 2023;18(4):e0284167. [doi:10.1371/journal.pone.0284167](https://doi.org/10.1371/journal.pone.0284167)
6. Tamar MA, Al-Sulaifanie AK. Modular time-domain ECG synthesis using Fourier series. Zanin J Sci Eng 2026;2(2):1-18. [doi:10.64362/zjse.210](https://doi.org/10.64362/zjse.210) (CC BY-NC-SA 4.0)
7. Fisher B, DesMarteau JA, Koontz EH, Wilks SJ, Melamed SE. Responsive vagus nerve stimulation for drug resistant epilepsy: a review of new features and practical guidance for advanced practice providers. Front Neurol 2021;11:610379. [doi:10.3389/fneur.2020.610379](https://doi.org/10.3389/fneur.2020.610379)
8. LivaNova. AspireSR FAQs for physicians. [livanova.com](https://www.livanova.com/epilepsy-vnstherapy/en-us/hcp/products/aspiresr-faqs). Accessed December 25, 2026.

### Credits

- Raspberry Pi Pico C/C++ SDK for the board libraries.
- [Teleplot](https://github.com/nesnes/teleplot), a VS Code extension, for live plotting of Pico B's serial output.
- The rotary encoder interrupt approach comes from Group Lab 2 in ECE 5730.
- The EKG synthesis method is from reference 6, implemented from the paper's equations.
- Claude, Anthropic's AI assistant, wrote the arousal map (`pico_sim/arousal_map.h`) from references 1 to 5. It also checked the Fourier-synthesis math in my design notebook and helped fix the peak detector and the loop timing.
- Raspberry Pi and Pico are trademarks of Raspberry Pi Ltd. AspireSR is a LivaNova product name, used here only to describe existing closed-loop VNS.
