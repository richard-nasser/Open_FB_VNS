// arousal_map.h -- interim arousal -> EKG parameter map, one call per cardiac cycle.
// Per cycle: t.phi = T_PHI0_MS + p.dqt_ms; u.phi = U_PHI0_MS + p.dqt_ms;
//            next cycle length = next_rr_ms(&p, u01)
#ifndef AROUSAL_MAP_H
#define AROUSAL_MAP_H
#include <math.h>
#define HR0_BPM          70.0f
#define K_QT_MS_PER_BPM   1.5f
#define RMSSD0_MS        47.0f
#define RMSSD_SLOPE_MS    2.0f
#define A_MAX             9.99f
#define T_PHI0_MS       240.0f
#define U_PHI0_MS       352.0f
#define RR_MIN_BASE_MS  540.0f
typedef struct { float rr_mean_ms; float rr_sd_ms; float dqt_ms; float rr_min_ms; } arousal_params_t;
static inline float deltahr(float a) { return 0.4f * powf(a + 1.0f, 1.56f); }
static inline float d_hr(float a) { return deltahr(a) - deltahr(0.0f); }
static inline arousal_params_t arousal_to_params(float a) {
    if (a < 0.0f)  a = 0.0f;
    if (a > A_MAX) a = A_MAX;
    float dhr = d_hr(a);
    arousal_params_t p;
    p.rr_mean_ms = 60000.0f / (HR0_BPM + dhr);
    float rmssd  = RMSSD0_MS - RMSSD_SLOPE_MS * a;
    p.rr_sd_ms   = rmssd * 0.70710678f;
    p.dqt_ms     = -K_QT_MS_PER_BPM * dhr;
    p.rr_min_ms  = RR_MIN_BASE_MS + p.dqt_ms;
    return p;
}
static inline float next_rr_ms(const arousal_params_t *p, float u01) {
    float g  = (u01 - 0.5f) * 3.4641016f;
    float rr = p->rr_mean_ms + p->rr_sd_ms * g;
    return (rr < p->rr_min_ms) ? p->rr_min_ms : rr;
}
#endif