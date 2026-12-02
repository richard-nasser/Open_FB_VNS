// Polled quadrature decoder (call encoder_poll() at >= 1 kHz; mechanical contacts bounce).
#pragma once
#include <stdint.h>
#include "pico/stdlib.h"
#include "board_config.h"

typedef struct { uint pin_a, pin_b; uint8_t last; int32_t raw; } encoder_t;

static inline void encoder_init(encoder_t *e, uint a, uint b) {
    e->pin_a = a; e->pin_b = b;
    gpio_init(a); gpio_set_dir(a, GPIO_IN); gpio_pull_up(a);
    gpio_init(b); gpio_set_dir(b, GPIO_IN); gpio_pull_up(b);
    e->last = (gpio_get(a) << 1) | gpio_get(b);
    e->raw = 0;
}

static inline void encoder_poll(encoder_t *e) {
    // index = (previous<<2)|current; +1/-1 for valid Gray-code steps, 0 for no change or bounce
    static const int8_t tbl[16] = { 0,-1, 1, 0,  1, 0, 0,-1, -1, 0, 0, 1,  0, 1,-1, 0 };
    uint8_t cur = (gpio_get(e->pin_a) << 1) | gpio_get(e->pin_b);
    e->raw += tbl[(e->last << 2) | cur];
    e->last = cur;
}

static inline int32_t encoder_detents(const encoder_t *e) { return e->raw / ENC_COUNTS_PER_DETENT; }
