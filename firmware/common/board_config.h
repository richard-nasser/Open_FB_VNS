// Pin map for the early planning skeleton in firmware/. The final build's wiring is in docs/wiring.md.
#pragma once

// ---- A -> B UART link (uart1). Cross the wires: A.TX -> B.RX, and tie grounds together. ----
#define LINK_UART_ID   uart1
#define LINK_BAUD      115200
#define LINK_TX_PIN    8      // Pico A GP8 (pin 11) -> Pico B GP9
#define LINK_RX_PIN    9      // Pico B GP9 (pin 12) <- Pico A GP8

// ---- Pico A: arousal encoder ----
#define A_ENC_AROUSAL_A  2    // GP2 (pin 4)
#define A_ENC_AROUSAL_B  3    // GP3 (pin 5)

// ---- Pico B: user inputs ----
#define B_ENC_GOAL_A       2  // GP2 (pin 4)
#define B_ENC_GOAL_B       3  // GP3 (pin 5)
#define B_ENC_INTENSITY_A  4  // GP4 (pin 6)
#define B_ENC_INTENSITY_B  5  // GP5 (pin 7)
#define B_KILL_BUTTON      6  // GP6 (pin 9), other side to GND, internal pull-up, active low
#define B_STATUS_LED       7  // GP7 (pin 10) -> ~330 ohm -> LED -> GND  (lit = output enabled)

// ---- Pico B: VGA (fixed by the Hunter Adams driver, do not reuse GP16-21) ----
//  GP16 Hsync | GP17 Vsync | GP18 green-lo (470R) | GP19 green-hi (330R) | GP20 blue (330R) | GP21 red (330R) | GND

// Encoders: mechanical, common pin to GND, internal pull-ups. Counts per detent is measured in bring-up step 4.
#define ENC_COUNTS_PER_DETENT 4
