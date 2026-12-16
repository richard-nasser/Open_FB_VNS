#include <stdio.h>
#include <math.h>
#include <stdbool.h>
#include "pico/stdlib.h"
#include "hardware/uart.h"

#define LINK_UART   uart0
#define LINK_BAUD   115200
#define LINK_RX_PIN 1    


// Paste this into the terminal to see output: screen /dev/cu.usbmodem101 115200

// static volatile int C = 50;
// static const int C_step = 1;

// void update_C(uint gpio, uint32_t events) {
//     if (!(events & GPIO_IRQ_EDGE_FALL)) return;

//     if (gpio_get(ENC_A)) {
//         C -= C_step;                  // ccw
//         if (C < 0) C = 0;
//     } else {
//         C += C_step;                  // cc
//         if (C > 100) C = 100;
//     }
// }



#define ENC1_A 14
#define ENC1_B 15
#define ENC2_A 10
#define ENC2_B 9

//powers of 2
#define EKGBUFFER   1024
#define PEAKBUFFER  128
#define RBUFFER     64

//match uart sample arate
#define LINK_BAUD 115200
#define SAMPLE_RATE_HZ 1000.0f

//for peak detection
typedef struct {
    float buf[RBUFFER];
    uint32_t head;
    uint32_t count;
    uint32_t priort;
    bool hasprior;
} ringbuffer_t;

//the features
typedef struct {
    float hr;
    float rmssd;
} features_t;

//z scoring
typedef struct {
    float hr_mu;
    float hr_sd;
    float rm_mu;
    float rm_sd;
    float w_hr;
    float w_rm;
} score_cfg_t;

//lid calibration
static volatile float rho = 0.97f;
static const float alpha = 0.01f;
static const uint32_t window = 300;

static float ekgring[EKGBUFFER] = {0};
static uint32_t ringhead = 0;

static uint32_t peaks[PEAKBUFFER] = {0};
static uint32_t peakhead = 0;

//The math to define a peak is such: E = |EKG[t]|.
//rho is a voltage density approximation of baseline EKG activity. rho is set by the user.
//Lid[t] = If: E[t] > Lid[t - 1]; Then:Lid[t - 1] * alpha * (1 - rho); If E[t] < lid[t - 1]; Then: lid[t - 1] - alpha × rho
//Peak = time t if and only if:
//E[t] > Lid[t - 1]
//And E[t - 1] > E[t], and E[t - 1] > E[t - 2].
//And t - T_prior > window = width of R peak.


//advance sample ring buffer
static inline void update_ekg(float v) {
    ekgring[ringhead] = v;
    ringhead = (ringhead + 1) & (EKGBUFFER - 1);
}

//index into ring buffer
static inline float get_ekg(uint32_t lookback) {
    uint32_t idx = (ringhead - lookback) & (EKGBUFFER - 1);
    return ekgring[idx];
}

//update r peak buffer
static inline void update_peak(uint32_t t) {
    peaks[peakhead] = t;
    peakhead = (peakhead + 1) & (PEAKBUFFER - 1);
}

//actual peak detection
static bool detect_peak(uint32_t n) {
    static float lid_prev = 0.5f;
    static uint32_t t_prior = 0;

    float e0 = fabsf(get_ekg(1)); // E[t]
    float e1 = fabsf(get_ekg(2)); // E[t - 1]
    float e2 = fabsf(get_ekg(3)); // E[t - 2]

    bool is_peak = false;
    if ((e0 > lid_prev) &&
        (e1 > e0) &&
        (e1 > e2) &&
        ((n - t_prior) > window)) {
        is_peak = true;
        t_prior = n;
        update_peak(n);
    }

    // Update Lid[t]
    if (e0 > lid_prev) {
        lid_prev = lid_prev + alpha * (rho);
    } else {
        lid_prev = lid_prev - (alpha * (1.0f - rho));;
        if (lid_prev < 0.0f) lid_prev = 0.0f;
    }

    return is_peak;
}

//update rr interval ring buffer - use when a peak is detected
static void push_rr(ringbuffer_t *r, uint32_t n) {
    if (!r->hasprior) {
        r->priort = n;
        r->hasprior = true;
        return;
    }

    float rr_ms = ((float)(n - r->priort) * 1000.0f) / SAMPLE_RATE_HZ;
    r->priort = n;
    if (rr_ms < 450.0f || rr_ms > 1300.0f) return;

    r->buf[r->head] = rr_ms;
    r->head = (r->head + 1) & (RBUFFER - 1);
    if (r->count < 10) {
        r->count++;
    }
}

// feature finder
static features_t compute_features(const ringbuffer_t *r) {
    features_t f = {0.0f, 0.0f};
    if (r->count == 0) return f;

    uint32_t oldest = (r->head - r->count) & (RBUFFER - 1);
    float sum_rr = 0.0f;
    float sum_sq_diff = 0.0f;
    float prev_rr = 0.0f;

    for (uint32_t i = 0; i < r->count; i++) {
        float curr_rr = r->buf[(oldest + i) & (RBUFFER - 1)];
        sum_rr += curr_rr;

        if (i > 0) {
            float diff = curr_rr - prev_rr;
            sum_sq_diff += diff * diff;
        }
        prev_rr = curr_rr;
    }

    float mean_rr = sum_rr / (float)r->count;
    if (mean_rr > 0.0f) {
        f.hr = 60000.0f / mean_rr;
    }
    if (r->count > 1) {
        f.rmssd = sqrtf(sum_sq_diff / (float)(r->count - 1));
    }

    return f;
}

// z scoring and weighted combination
static int arousal_level(float hr) {
    static int level = 0;
    float a = powf(fmaxf(hr - 70.0f, 0.0f)/0.4f + 1.0f, 1.0f/1.56f) - 1.0f;
    if (level == 0 || a < level - 1.25f || a > level + 0.25f) level = 1 + (int)a;
    if (level > 10) level = 10;    // margin above stops flicker
    return level;
}

int main(void) {
    stdio_init_all();
    uart_init(LINK_UART, LINK_BAUD);
    gpio_set_function(LINK_RX_PIN, GPIO_FUNC_UART);

    ringbuffer_t rr = {0};
    // score_cfg_t cfg = {
    //     .hr_mu = 70.0f, .hr_sd = 10.0f,
    //     .rm_mu = 40.0f, .rm_sd = 15.0f,
    //     .w_hr  = 0.5f,  .w_rm  = -0.5f
    // };

    uint32_t n = 0;
    int count = 0;

    while (true) {
        if (!uart_is_readable_within_us(LINK_UART, 1000000)) {
            printf("nothing on GP1\n");
            continue;
        }
        uint8_t head = (uint8_t)uart_getc(LINK_UART);
        if (head == 0xBB) {            
            uint8_t t[2];
            uart_read_blocking(LINK_UART, t, 2);
            if (t[0] <= 100 && t[1] <= 100) {
                int truth = t[1] >= 100 ? 10 : t[1]/10 + 1;
                printf(">C:%u\n>A:%u\n>truth:%d\n", t[0], t[1], truth);
            }
            continue;
        }
        if (head != 0xAA) continue;

        float v;
        uart_read_blocking(LINK_UART, (uint8_t *)&v, sizeof v);
        if (!(v > -2.0f && v < 2.0f)) continue;

        update_ekg(v);
        if (detect_peak(n)) {
            push_rr(&rr, n);
            if (rr.count == 10) {          // wait for a full window
                features_t feat = compute_features(&rr);
                printf(">hr:%.1f\n>rmssd:%.1f\n>level:%d\n",
                       feat.hr, feat.rmssd, arousal_level(feat.hr));
            }
        }
        n++;

        if (++count % 4 == 0) printf(">ecg:%.3f\n", v);   
    }
}
