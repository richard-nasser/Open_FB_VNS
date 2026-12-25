# Wiring

Two Raspberry Pi Pico 2 boards on one breadboard, one rotary encoder on Pico A, and a reset button on each board. This is the as-built wiring for the final build (`pico_sim/` on Pico A, `Pico_Stim/` on Pico B). The pins match the `#define`s in `pico_sim/pico_sim.c` and `Pico_Stim/Pico_Stim.c`.

![Hardware schematic](images/hardware-schematic.png)

Figure 1. Pico B powers Pico A over VSYS and a shared ground. GP0 on Pico A feeds GP1 on Pico B over UART0. The rotary encoder and its two 0.1 uF capacitors are wired to Pico A. In the figure, GPxx (n) means GPIO number xx on physical pin n.

## Between the boards

| Connection | Pico A (`pico_sim`) | Pico B (`Pico_Stim`) |
| --- | --- | --- |
| ECG and truth data, UART0, 115200 baud, one way | GP0 TX (pin 1) | GP1 RX (pin 2) |
| Power | VSYS (pin 39) | VSYS (pin 39) |
| Ground | GND (pin 38) | GND (pin 38) |

Pico B's USB cable powers both boards while they run, through the VSYS and ground wires. It also carries Pico B's serial output to the laptop.

## Pico A (`pico_sim`)

| Connection | From | To |
| --- | --- | --- |
| Encoder A | Encoder A pin | GP14 (pin 19), with 0.1 uF to ground |
| Encoder B | Encoder B pin | GP15 (pin 20), with 0.1 uF to ground |
| Encoder common | Encoder common pin | GND (pin 18) |
| Reset button | RUN (pin 30) | GND (pin 28) |

## Pico B (`Pico_Stim`)

| Connection | From | To |
| --- | --- | --- |
| Reset button | RUN (pin 30) | GND (pin 28) |

Pico B uses no other pins in this build. It has no encoder, display or output besides USB serial.

## Notes

- The link is one way, so it needs one signal wire plus the shared ground.
- Both encoder outputs use the Pico's internal pull-up resistors. An interrupt fires on each falling edge of B, and the level of A on that edge gives the direction.
- The two 0.1 uF capacitors debounce the encoder in hardware. The 5 ms software lockout in `pico_sim.c` is commented out.
- Stdio goes over USB serial, not a hardware UART, so UART0 is free for the link.
