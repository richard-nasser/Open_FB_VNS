# Reading map: which course material helps which part of the project
Page titles are from the ECE4760/5730 "Algorithms and techniques" list in your screenshot (I could not see the link
URLs, so look them up by title on the course site). Anything you adapt must be cited by directory and author
(see `firmware/third_party/ATTRIBUTION.md`).

| Project block | Look at (page title) | Why |
|---|---|---|
| A->B link, packet format | **UART communication** | baud, framing, FIFO behavior |
| Signal generation on A | **Direct Digital Synthesis**, **Fixed point arithmetic** | table-lookup waveforms (EKG template, BP pulse) without floating point on the RP2040 |
| Filtering on B | **Digital lowpass filters**, **Complementary filters** | smoothing EKG/BP before peak detection |
| Window statistics / state estimation (optional, later) | **Worked estimation examples**, **Particle filters, sigma-point filters, EKF's, UKF's, KF's** | only if the z-score classifier is not enough |
| Goal/intensity response shaping | **PID control (phenomenological intro)** | deadband and gain intuition, even though the loop is open |
| Starting-from-working-code | **The RP2040 boot sequence**, VGA demos in `Hunter-Adams-RP2040-Demos-master/VGA_Graphics` | your VGA driver base |

Local code you already have: `~/Documents/ECE Rp2040/Hunter-Adams-RP2040-Demos-master` (full demo repo) and
`~/Documents/ECE Rp2040/galton` (a working VGA + protothreads project). This lab folder copies only the VGA driver
and the protothreads header from galton.

## Things the report still needs (from your proposal)
- Published literature for the signal-generation method (not chosen yet in the proposal)
- Citations for normal HR / RMSSD / SBP / PAT values and spreads (replace the placeholders in the notebook)
- Citations for VNS background (open-loop vs closed-loop, regulatory status) and for the DARPA program mentioned
