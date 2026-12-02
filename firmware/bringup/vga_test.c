// BRING-UP 4/4 -- flash on Pico B with the VGA breakout wired per board_config.h.
// Draws a border, all 16 colors, and text in the fonts you'll use. Driver: Hunter Adams (see third_party/ATTRIBUTION.md).
#include <stdio.h>
#include "pico/stdlib.h"
#include "VGA/vga16_graphics_v3.h"

int main(void) {
    set_sys_clock_khz(150000, true);     // same clock the galton demo uses
    stdio_init_all();
    initVGA();

    drawRect(0, 0, 640, 480, WHITE);
    for (int c = 0; c < 16; c++) fillRect(20 + c * 38, 60, 34, 34, c);
    drawTextGrotesk32(20, 10, "VGA OK  RP2040", WHITE, BLACK);
    drawTextArial24(20, 110, "Arousal: --   Goal: --   Intensity: --", GREEN, BLACK);
    drawTextVGA437(20, 150, "HR  --  RMSSD --  SBP --  PAT --", CYAN, BLACK);
    while (true) tight_loop_contents();
}
