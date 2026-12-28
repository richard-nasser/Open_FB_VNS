# firmware: early planning skeleton (superseded)

This folder is my first plan for the project, written before the final design. It targeted a VGA dashboard, a simulated blood-pressure signal, a 7-byte packet over `uart1` and 250 samples per second. The final build dropped those and lives in [`../pico_sim/`](../pico_sim/) and [`../Pico_Stim/`](../Pico_Stim/).

Nothing here is part of the finished project. The skeleton was only syntax-checked against stub headers and was never built with the real Pico SDK or run on hardware. It is kept for history.

`third_party/` holds course code that is not mine. See [`third_party/ATTRIBUTION.md`](third_party/ATTRIBUTION.md).
