# Wiring (mirrors `firmware/common/board_config.h`: if you change a pin, change both)

## Pico A (signal generator)
| Function | Pico pin | GPIO | Connects to |
|---|---|---|---|
| UART TX (uart1) | 11 | GP8 | Pico B GP9 (RX) |
| Arousal encoder A | 4 | GP2 | encoder A terminal |
| Arousal encoder B | 5 | GP3 | encoder B terminal |
| Encoder common | any GND | | encoder common terminal |
| GND | any GND | | Pico B GND (must be shared) |

## Pico B (classifier + stimulation + VGA)
| Function | Pico pin | GPIO | Connects to |
|---|---|---|---|
| UART RX (uart1) | 12 | GP9 | Pico A GP8 (TX) |
| Goal encoder A / B | 4 / 5 | GP2 / GP3 | encoder terminals |
| Intensity encoder A / B | 6 / 7 | GP4 / GP5 | encoder terminals |
| Kill button | 9 | GP6 | button to GND (internal pull-up, active low) |
| Status LED | 10 | GP7 | ~330 ohm -> LED anode, cathode -> GND |
| VGA Hsync | 21 | GP16 | VGA pin 13 |
| VGA Vsync | 22 | GP17 | VGA pin 14 |
| VGA green (lo) | 24 | GP18 | 470 ohm -> VGA pin 2 |
| VGA green (hi) | 25 | GP19 | 330 ohm -> VGA pin 2 |
| VGA blue | 26 | GP20 | 330 ohm -> VGA pin 3 |
| VGA red | 27 | GP21 | 330 ohm -> VGA pin 1 |
| VGA GND | any GND | | VGA pins 5-10 |

The VGA pin numbers are the standard DE-15 connector pins and the GP16-21 assignment comes from the Hunter Adams
driver header comment in the galton project. **Check the lab's VGA breakout against this before powering up**: if it
already has resistors on board, do not add yours.

Notes
- The link is one-way (A -> B), so only one signal wire plus ground. Feedback to A was removed from scope.
- Both boards are powered from USB. If both USB cables go to the same laptop, grounds are already common through the
  laptop, but still wire GND to GND.
- `printf` goes over **USB serial** (stdio over UART is disabled in `CMakeLists.txt`) so the hardware UARTs stay free.
