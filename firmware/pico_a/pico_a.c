// PICO A -- simulated EKG + blood pressure generator driven by the hidden arousal parameter C.
// SKELETON: the pipeline (timer tick -> generate -> packet -> UART) is complete; generate_sample() is a placeholder.
// Prototype the real generator in LAB_NOTEBOOK.ipynb (section 2), then port it here.
#include <stdio.h>
#include <math.h>
#include "pico/stdlib.h"
#include "hardware/uart.h"
#include "board_config.h"
#include "link_protocol.h"
#include "encoder.h"

#define C_MAX        1.0f     // arousal parameter range [-C_MAX, +C_MAX] (negative = depressed, positive = excited)
#define C_DIAL_GAIN  0.25f    // atan(gain * detents): how fast the dial saturates

static volatile bool tick = false;
static bool timer_cb(repeating_timer_t *t) { tick = true; return true; }

static encoder_t enc_arousal;
static bool enc_cb(repeating_timer_t *t) { encoder_poll(&enc_arousal); return true; }   // 2 kHz

// Dial -> C with an arctan envelope (bounded, per the proposal).
static float dial_to_C(int32_t detents) { return C_MAX * (2.0f / (float)M_PI) * atanf(C_DIAL_GAIN * detents); }

// TODO (port from notebook): hidden Markov / random-walk arousal a[t] around C, then HR, RMSSD, SBP, PAT -> waveforms.
static void generate_sample(float C, int16_t *ecg, int16_t *bp) {
    static float phase = 0;
    float hr_hz = (70.0f + 30.0f * C) / 60.0f;            // PLACEHOLDER mapping, just so the signal visibly changes with the dial
    phase += hr_hz / SAMPLE_RATE_HZ; if (phase >= 1.0f) phase -= 1.0f;
    *ecg = (int16_t)(1000.0f * sinf(2.0f * (float)M_PI * phase));
    *bp  = (int16_t)(1200.0f + 150.0f * sinf(2.0f * (float)M_PI * phase));   // x10 mmHg
}

int main(void) {
    stdio_init_all();
    uart_init(LINK_UART_ID, LINK_BAUD);
    gpio_set_function(LINK_TX_PIN, GPIO_FUNC_UART);
    uart_set_format(LINK_UART_ID, 8, 1, UART_PARITY_NONE);
    encoder_init(&enc_arousal, A_ENC_AROUSAL_A, A_ENC_AROUSAL_B);

    repeating_timer_t sample_timer, enc_timer;
    add_repeating_timer_us(-(1000000 / SAMPLE_RATE_HZ), timer_cb, NULL, &sample_timer);
    add_repeating_timer_us(-500, enc_cb, NULL, &enc_timer);

    uint8_t seq = 0; uint32_t n = 0;
    while (true) {
        while (!tick) tight_loop_contents();
        tick = false;
        float C = dial_to_C(encoder_detents(&enc_arousal));
        link_pkt_t p = { .sync = PKT_SYNC, .seq = seq++ };
        int16_t e, b;                       // not &p.ecg: pointers into a packed struct can be unaligned (HardFault on RP2040)
        generate_sample(C, &e, &b);
        p.ecg = e; p.bp = b;
        p.chk = link_checksum(&p);
        uart_write_blocking(LINK_UART_ID, (const uint8_t *)&p, sizeof p);
        // True C goes out USB only (never over the link) so B's classifier stays blind; log it to score B afterwards.
        if (++n % (SAMPLE_RATE_HZ / 5) == 0) printf("C=%.3f\n", C);
    }
}
