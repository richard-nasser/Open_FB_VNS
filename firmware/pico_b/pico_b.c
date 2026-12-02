// PICO B -- receives A's signals, extracts features, classifies arousal, maps goal/intensity to stimulation parameters,
// and draws the VGA dashboard. SKELETON: receive loop, encoders, kill switch and dashboard layout are in place;
// the DSP / classifier / parameter mapping are marked TODO (prototype them in LAB_NOTEBOOK.ipynb, sections 3-5).
//
// Core split (proposal: keep the timing-critical path free of UI and graphics):
//   core 0: UART receive -> filtering -> feature extraction -> classification   (timing critical)
//   core 1: encoders, stimulation-parameter generation, VGA dashboard
// NOTE the proposal lists "classification" under both cores. This skeleton puts it on core 0. Decide and update the report.
#include <stdio.h>
#include <string.h>
#include "pico/stdlib.h"
#include "pico/multicore.h"
#include "hardware/uart.h"
#include "board_config.h"
#include "link_protocol.h"
#include "encoder.h"
#include "VGA/vga16_graphics_v3.h"

// ---------- shared state (core0 writes features/class, core1 writes inputs; single-word volatile reads are fine) ----------
typedef struct {
    volatile float hr_bpm, rmssd_ms, sbp_mmhg, pat_ms;   // live features
    volatile float arousal_score;                        // weighted z-score
    volatile int   arousal_band;                         // 0..N_BANDS-1 (open decision: how many bands; notebook assumes 5)
    volatile uint32_t pkts_good, pkts_bad, pkts_dropped;
} features_t;

typedef struct {
    volatile int  goal_band, intensity_level;
    volatile bool killed;
    volatile float pulse_width_us, pulse_freq_hz, amplitude;   // simulated stimulation output
} controls_t;

static features_t F;
static controls_t U = { .goal_band = 2, .intensity_level = 1 };
#define N_BANDS 5

// ---------- core 0: DSP ----------
static void dsp_push_sample(int16_t ecg, int16_t bp) {
    (void)ecg; (void)bp;
    // TODO: bandpass/lowpass, R-peak detect, RR -> HR & RMSSD, BP peak -> SBP, R->BP-foot -> PAT, then classify (window of last x beats).
}

static void core0_receive_loop(void) {
    uint8_t buf[sizeof(link_pkt_t)]; int n = 0; int have_seq = 0; uint8_t last_seq = 0;
    while (true) {
        while (uart_is_readable(LINK_UART_ID)) {
            uint8_t c = uart_getc(LINK_UART_ID);
            if (n == 0 && c != PKT_SYNC) continue;
            buf[n++] = c;
            if (n == (int)sizeof buf) {
                link_pkt_t *p = (link_pkt_t *)buf;
                if (link_checksum(p) == p->chk) {
                    if (have_seq) F.pkts_dropped += (uint8_t)(p->seq - last_seq - 1);
                    have_seq = 1; last_seq = p->seq; F.pkts_good++;
                    dsp_push_sample(p->ecg, p->bp);
                } else F.pkts_bad++;
                n = 0;
            }
        }
    }
}

// ---------- core 1: inputs, stimulation mapping, dashboard ----------
static encoder_t enc_goal, enc_int;
static bool enc_cb(repeating_timer_t *t) {          // 2 kHz, on core 1 (started from core1_main)
    encoder_poll(&enc_goal); encoder_poll(&enc_int);
    U.killed = !gpio_get(B_KILL_BUTTON);            // active low; TODO latch + debounce once you decide the behavior
    return true;
}

static int clampi(int v, int lo, int hi) { return v < lo ? lo : (v > hi ? hi : v); }

static void update_stimulation(void) {
    // TODO: error = goal_band - arousal_band; if |error| <= deadband -> hold. Else arctan-envelope the error into
    // pulse width / frequency; intensity multiplies amplitude. Kill switch forces everything to 0.
    if (U.killed) { U.pulse_width_us = U.pulse_freq_hz = U.amplitude = 0; return; }
    U.pulse_width_us = 0; U.pulse_freq_hz = 0; U.amplitude = 0;
}

static void draw_dashboard(void) {
    char s[64];
    fillRect(0, 0, 640, 480, BLACK);   // TODO: erase only what changes (graphics simplification is an optimization goal in the proposal)
    drawTextGrotesk32(10, 8, "VNS MONITOR (SIM)", WHITE, BLACK);
    snprintf(s, sizeof s, "Arousal: %d / %d", F.arousal_band, N_BANDS - 1);  drawTextArial24(10, 60, s, GREEN, BLACK);
    snprintf(s, sizeof s, "Goal:    %d   Intensity: %d", U.goal_band, U.intensity_level); drawTextArial24(10, 90, s, YELLOW, BLACK);
    snprintf(s, sizeof s, "HR %.0f  RMSSD %.0f  SBP %.0f  PAT %.0f", F.hr_bpm, F.rmssd_ms, F.sbp_mmhg, F.pat_ms); drawTextArial24(10, 130, s, CYAN, BLACK);
    snprintf(s, sizeof s, "PW %.0f us  F %.0f Hz  Amp %.2f %s", U.pulse_width_us, U.pulse_freq_hz, U.amplitude, U.killed ? "KILLED" : ""); drawTextArial24(10, 170, s, U.killed ? RED : WHITE, BLACK);
    snprintf(s, sizeof s, "pkts good %lu bad %lu drop %lu", (unsigned long)F.pkts_good, (unsigned long)F.pkts_bad, (unsigned long)F.pkts_dropped); drawTextTiny8(10, 460, s, LIGHT_BLUE, BLACK);
}

static void core1_main(void) {
    initVGA();
    encoder_init(&enc_goal, B_ENC_GOAL_A, B_ENC_GOAL_B);
    encoder_init(&enc_int,  B_ENC_INTENSITY_A, B_ENC_INTENSITY_B);
    gpio_init(B_KILL_BUTTON); gpio_set_dir(B_KILL_BUTTON, GPIO_IN); gpio_pull_up(B_KILL_BUTTON);
    gpio_init(B_STATUS_LED);  gpio_set_dir(B_STATUS_LED, GPIO_OUT);
    // Own alarm pool so the 2 kHz encoder timer really runs on core 1 (the default pool's IRQ lives on core 0).
    alarm_pool_t *pool = alarm_pool_create_with_unused_hardware_alarm(1);
    repeating_timer_t t; alarm_pool_add_repeating_timer_us(pool, -500, enc_cb, NULL, &t);
    while (true) {
        U.goal_band       = clampi(2 + encoder_detents(&enc_goal), 0, N_BANDS - 1);
        U.intensity_level = clampi(1 + encoder_detents(&enc_int),  0, 4);
        update_stimulation();
        gpio_put(B_STATUS_LED, !U.killed);
        draw_dashboard();
        sleep_ms(50);   // ~20 Hz refresh
    }
}

int main(void) {
    set_sys_clock_khz(150000, true);
    stdio_init_all();
    uart_init(LINK_UART_ID, LINK_BAUD);
    gpio_set_function(LINK_RX_PIN, GPIO_FUNC_UART);
    uart_set_format(LINK_UART_ID, 8, 1, UART_PARITY_NONE);
    multicore_launch_core1(core1_main);
    core0_receive_loop();
}
