// A -> B packet format. One packet per sample, signals only: B never receives the hidden arousal C.
#pragma once
#include <stdint.h>

#define SAMPLE_RATE_HZ  250            // 4 ms/sample: PAT resolution is 4 ms. Open to change (proposal says so).
#define PKT_SYNC        0xA5

typedef struct __attribute__((packed)) {
    uint8_t  sync;     // always PKT_SYNC
    uint8_t  seq;      // wraps at 256 (~1 s); gaps = dropped packets
    int16_t  ecg;      // counts, signed
    int16_t  bp;       // counts, mmHg x 10 (e.g. 1200 = 120.0 mmHg)
    uint8_t  chk;      // XOR of bytes 1..5
} link_pkt_t;          // 7 bytes -> 1750 B/s at 250 Hz; 115200 baud carries ~11500 B/s

_Static_assert(sizeof(link_pkt_t) == 7, "link_pkt_t must be 7 bytes");

static inline uint8_t link_checksum(const link_pkt_t *p) {
    const uint8_t *b = (const uint8_t *)p;
    uint8_t c = 0;
    for (int i = 1; i <= 5; i++) c ^= b[i];
    return c;
}
