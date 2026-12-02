// BRING-UP 3/4 -- built twice: bringup_enc_a (Pico A, 1 encoder) and bringup_enc_b (Pico B, 2 encoders + kill button).
// Turn each knob one click at a time and watch the USB serial monitor. This measures YOUR encoders' counts per detent
// (set ENC_COUNTS_PER_DETENT in board_config.h to the number you see per click: usually 4, sometimes 2 or 1).
#include <stdio.h>
#include "pico/stdlib.h"
#include "board_config.h"
#include "encoder.h"

int main(void) {
    stdio_init_all();
#if defined(BOARD_A)
    encoder_t enc[1]; const char *name[1] = { "arousal" };
    encoder_init(&enc[0], A_ENC_AROUSAL_A, A_ENC_AROUSAL_B);
    const int N = 1;
#else
    encoder_t enc[2]; const char *name[2] = { "goal", "intensity" };
    encoder_init(&enc[0], B_ENC_GOAL_A, B_ENC_GOAL_B);
    encoder_init(&enc[1], B_ENC_INTENSITY_A, B_ENC_INTENSITY_B);
    const int N = 2;
    gpio_init(B_KILL_BUTTON); gpio_set_dir(B_KILL_BUTTON, GPIO_IN); gpio_pull_up(B_KILL_BUTTON);
    gpio_init(B_STATUS_LED);  gpio_set_dir(B_STATUS_LED, GPIO_OUT);
#endif
    int32_t shown[2] = { 0, 0 };
    while (true) {
        for (int i = 0; i < N; i++) {
            encoder_poll(&enc[i]);
            if (enc[i].raw != shown[i]) {
                printf("%s: raw=%ld detents=%ld\n", name[i], (long)enc[i].raw, (long)encoder_detents(&enc[i]));
                shown[i] = enc[i].raw;
            }
        }
#if defined(BOARD_B)
        static int last_btn = 1;
        int btn = gpio_get(B_KILL_BUTTON);
        if (btn != last_btn) { printf("kill button: %s\n", btn ? "released" : "PRESSED"); last_btn = btn; }
        gpio_put(B_STATUS_LED, btn);   // LED on while button NOT pressed (simulates "output enabled")
#endif
        sleep_us(250);                 // ~4 kHz polling
    }
}
