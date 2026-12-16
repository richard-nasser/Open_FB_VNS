#include <stdio.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include "pico/stdlib.h"
#include "arousal_map.h"
#include "wave.h"
#include "samplerender.h"
#include "hardware/uart.h"

#define LINK_UART uart0
#define LINK_BAUD 115200
#define LINK_TX_PIN 0

// Paste this into the terminal to see output: screen /dev/cu.usbmodem101 115200

//universal constants

// time_us_32() counts microseconds, so 1 ms = 1000 us
#define CLOCK_HZ 1000000
#define CLOCK_MS (CLOCK_HZ / 1000)

#define ENC_A 14
#define ENC_B 15

#define k1 0.5f
#define k2 0.55f
#define gammaa 0.075f
#define siga 0.9f
#define gammat 0.3f
#define sigt 0.5f
#define stda 3.7f
#define stdt 0.7f



//writable constants
static float alpha = 0.0f;
static float theta = 0.0f;
static int A = 50.0f;
        //cardiac waves


//clamp function beacuse i like it (Autocorrect suggested "because I'm lazy", and that works too.)

static float clampfloat(float x, float floor, float ceiling) {
    return (x<floor) ? floor : (x>ceiling) ? ceiling : x;
}
static int clampint(int x, int floor, int ceiling) {
    return (x<floor) ? floor : (x>ceiling) ? ceiling : x;
}


// ===== TEMP SOFTWARE DEBOUNCE: delete when the 0.1 uF capacitors are installed =====
// After a counted click, no new click is counted until this much time has passed.
// #define DEBOUNCE_TIME_MS 5
// static volatile uint32_t last_enc_time = 0;   
// ===== END TEMP =====

// C runs from 0 to 100. volatile because the interrupt changes it and main reads it.
// Signed int so that going below 0 can be caught
static volatile int C = 50;
static const int C_step = 1;

// Interrupt callback: runs on every falling edge of B (same method as Lab 2).
// When B falls, A gives the direction: A low = clockwise (C up), A high = counter-clockwise (C down).
void update_C(uint gpio, uint32_t events) {
    if (!(events & GPIO_IRQ_EDGE_FALL)) return;

    // ===== TEMP SOFTWARE DEBOUNCE: delete when the capacitors are installed =====
    // uint32_t now = time_us_32();
    // if ((now - last_enc_time) < DEBOUNCE_TIME_MS * CLOCK_MS) return;   // still locked out
    // last_enc_time = now;
    // ===== END TEMP =====

    if (gpio_get(ENC_A)) {
        C -= C_step;                  // ccw
        if (C < 0) C = 0;
    } else {
        C += C_step;                  // cc
        if (C > 100) C = 100;
    }
}



//Pseudocode for T in time
//Alpha = (1 - gammaa) × alpha + siga × Gaussian(0, 1)a.
//θ = (1 - gammat) × θ + gammat × alpha + sigt × Gaussian(0, 1)t
//A = A + k1 × θ + k2 × (C[t] - A)

//interim Gaussian will be Box-Muller. this is a claude func because i messed mie up
// float callgaus(float mean, float std) {
//     float u1 = ((float)rand() + 1.0f) / ((float)RAND_MAX + 2.0f);
//     float u2 = ((float)rand() + 1.0f) / ((float)RAND_MAX + 2.0f);
//     return mean + std * sqrt(-2.0f * log(u1)) * cos(2.0f * M_PI * u2);
// }


//The Gaussian I messed up.
float gaussian_sample(float mean, float std) {
    return mean + std * sqrt(-2 * log(rand())) * cos(2 * M_PI * rand());
}


float A_walk(int c) {
    alpha = (1.0f - gammaa) * alpha + siga * callgaus(0.0f, stda);
    theta = (1.0f - gammat) * theta + gammat * alpha + sigt * callgaus(0.0f, stdt);
    A = clampfloat(A + k1*theta + k2*((float)c - A), 0.0f, 100.0f);
    return A;
}



int main() {
    stdio_init_all();
    gpio_init(ENC_A); gpio_set_dir(ENC_A, GPIO_IN); gpio_pull_up(ENC_A);
    gpio_init(ENC_B); gpio_set_dir(ENC_B, GPIO_IN); gpio_pull_up(ENC_B);
    gpio_set_irq_enabled_with_callback(ENC_B, GPIO_IRQ_EDGE_FALL, true, &update_C);

    uart_init(LINK_UART, LINK_BAUD);
    gpio_set_function(LINK_TX_PIN, GPIO_FUNC_UART);

    A = C;

    float a = (float)A / 10.0f;
    arousal_params_t p = arousal_to_params(a);
    float u01 = (float)rand() / (float)RAND_MAX;
    float rr_ms = next_rr_ms(&p, u01);
    
    absolute_time_t next_time = get_absolute_time();

    while (true) {
        int n = (int)rr_ms;
        wave_t waves[W_N];
        memcpy(waves, WAVES_BASE, sizeof waves);
        waves[W_T].phi = T_PHI0_MS + p.dqt_ms;
        waves[W_U].phi = U_PHI0_MS + p.dqt_ms;

        cycle_params_t c;
        prepare_cycles(waves, rr_ms, &c);

        int sample_at = (int)(n * 0.5f);
        //print a and c at 5hz
        int print_ct = (int)(n * 0.2f);
        for (int t = 0; t < n; t++) {
            //print a and c at 5hz
            // if (t == print_ct) {
            //     printf(">A:%d\n", A);
            //     printf(">C:%d\n", C);
            //     print_ct += (int)(n * 0.2f);
            // }

            \

            if (t == sample_at) {
                A = A_walk(C);

                //to print c to uart
                uint8_t truth[3] = {0xBB, (uint8_t)C, (uint8_t)(A + 0.5f)};
                uart_write_blocking(LINK_UART, truth, sizeof truth);

                a = (float)A / 10.0f;
                p = arousal_to_params(a);
                u01 = (float)rand() / (float)RAND_MAX;
                rr_ms = next_rr_ms(&p, u01);
                //print a and rotary encoder C as well
                printf("rr_mean:%.1f rr_sd:%.1f dqt:%.1f rr_min:%.1f rr:%.1f Tphi:%.1f Uphi:%.1f\n",
                       p.rr_mean_ms, p.rr_sd_ms, p.dqt_ms, p.rr_min_ms, rr_ms,
                       T_PHI0_MS + p.dqt_ms, U_PHI0_MS + p.dqt_ms);
            }

            //print ekg value to link, not text, just the valuef
            float v = ecg_sample(&c, t, true, noise_emg_generator(t));
            uart_putc_raw(LINK_UART, 0xAA);
            uart_write_blocking(LINK_UART, (const uint8_t *)&v, sizeof v);
            next_time = delayed_by_us(next_time, 1000);
            sleep_until(next_time);
        }
    }
}



//Switching to ARM made a massive difference. At RISC-V, I had 2.04 ms per sample. In ARM, I have 1.05 ms.
//This means that I should have 0.05 ms once I remove the `sleep 1 milliseconds` one command and just make it a `wait until next absolute time` instead.





// In the main loop, print the C value (0 to 100) as the encoder is turned.
// int main() {
//     stdio_init_all();
//     gpio_init(ENC_A); gpio_set_dir(ENC_A, GPIO_IN); gpio_pull_up(ENC_A);
//     gpio_init(ENC_B); gpio_set_dir(ENC_B, GPIO_IN); gpio_pull_up(ENC_B);
//     gpio_set_irq_enabled_with_callback(ENC_B, GPIO_IRQ_EDGE_FALL, true, &update_C);
//     A = (float)C; //init val
//     while (true) {
//         int csnap = C;
//         float rr_ms = 800.0f;   // cycle length (ms); later: next_rr_ms() from arousal_map.h
//         cycle_params_t c;
//         prepare_cycles(WAVES_BASE, rr_ms, &c);
//         A = A_walk(csnap);
//         printf("A %d\n", A);
//         printf("rr_ms:%f\n", rr_ms);
//         for (int t = 0; t < (int)rr_ms; t++) {
//             float ecg = ecg_sample(&c, t);
//             printf(">ecg:%f\n", ecg);
//             sleep_ms(1);
//         }
        
//     }

// }