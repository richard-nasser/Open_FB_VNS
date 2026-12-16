#ifndef SAMPLERENDER_H
#define SAMPLERENDER_H

#include <math.h>
#include <string.h>
#include "wave.h"

#define nharmonics 40

typedef struct {
    float dc;
    float w[nharmonics];
    float Ak[nharmonics];
    float Bk[nharmonics];
} cycle_params_t;

float callgaus(float mean, float std) {
    float u1 = ((float)rand() + 1.0f) / ((float)RAND_MAX + 2.0f);
    float u2 = ((float)rand() + 1.0f) / ((float)RAND_MAX + 2.0f);
    return mean + std * sqrt(-2.0f * log(u1)) * cos(2.0f * M_PI * u2);
}

static float wk(int k, float t0) { return 2.0f * M_PI * k / t0; }
static float a0parabolic(float b, float t0) { return 4.0f * b * b * b /(3.0f *t0); }
static float akparabolic(float b, float t0, int k) {float w = wk(k, t0); return (4.0f/t0) * (2.0f * sinf(w * b) / (w * w * w) - 2.0f * b * cosf(w * b) / (w * w)); }
static float a0linear(float b, float t0, float c, float m) { return 4.0f * (m * b*b + c * b) / t0; }
static float aklinear(float b, float t0, int k, float c, float m) { float w = wk(k, t0); return 4.0f * (m*b + c) * sinf(w*b) / (w*t0); }
static float bklinear(float b, float t0, int k, float m) { float w = wk(k, t0); return (4.0f*m/t0) * (-b*cosf(w*b)/w + sinf(w*b)/(w*w)); }

//60hz noise generator
float noise_60hz_generator(float t) {
    static uint32_t ms = 0;
    t = ms/1000.0f;
    ms = (ms + 1) % 1000;
    return 0.01f * sinf(2.0f * M_PI * 60.0f * t);
}



//emg noise lives about 20-140hz
//If you were to plot it in the frequency domain from 0 to 200 Hz, it would kind of look like a Pareto distribution, where from 0-20 Hertz, it's relatively fat, and from 20 to 30, there are a few isolated harmonics, and then from 30 to 140. It is more dense, but still dropping in amplitude envelope.
float noise_emg_generator(float t) {
    static uint32_t ms = 0;
    t = ms/1000.0f;
    ms = (ms + 1) % 1000;
    float sum = 0.0f;
    for (int f=20; f<140; f += 10) {
        sum += callgaus(0.25f, 0.05f) * sinf(2.0f * M_PI * f * callgaus(1.0f, 0.1f) * t);
    }
    return 0.05f * sum;
}

float a_tothepowerof_b(float a, float b) {
    return powf(a, b);
}

float factorial(int n) {
    if (n == 0) return 1;
    return n * factorial(n-1);
}
float poisson_emg_generator(float t, float lambda) {
    static uint32_t ms = 0;
    static float phase[14];
    t = ms/1000.0f;
    ms = (ms + 1) % 1000;
    float sum = 0.0f;
    for (int f=10; f<140; f += 10) {
        int k = f / 10;
        float p = powf(lambda, k) * exp(-lambda * k * t)  / factorial(k);
        phase[k] += 2.0f * M_PI * f * callgaus(1.0f, 0.1f) * t;
        sum += sqrtf(p) * callgaus(0.25f, 0.05f) * sinf(phase[k]);
    }
    return sum;
}


float claude_noise_emg_generator(float t) {
    (void)t;
    static float l1, l2, s;
    l1 += 0.43f * (callgaus(0.0f, 1.0f) - l1);
    l2 += 0.43f * (l1 - l2);
    s  += 0.44f * (l2 - s);
    return 0.083f * (l2 - s);
}


static void prepare_cycles(const wave_t *waves, float rr_ms, cycle_params_t *out) {
    memset(out, 0, sizeof(cycle_params_t));
    for (int k = 1 ; k <= nharmonics; k++) {
        int ki = k-1;
        out -> w[ki] = wk(k, rr_ms);
        for (int i = 0; i < W_N; i++) {
            float b = waves[i].b;
            float ak, bk;
            if (waves[i].linear) {
                float c = waves[i].start;
                float m = (waves[i].end - waves[i].start) / (2.0f * b);
                if (k == 1) out->dc += a0linear(b, rr_ms, c, m) / 2;
                ak = aklinear(b, rr_ms, k, c, m);
                bk = bklinear(b, rr_ms, k, m);
            } else {
                float scale = waves[i].amp / (b*b);
                if (k == 1) out->dc += scale * a0parabolic(b, rr_ms);
                ak = scale * akparabolic(b, rr_ms, k);
                bk = 0.0f;
            }
            float phase = out->w[ki] * waves[i].phi;
            float cp = cosf(phase), sp = sinf(phase);
            out->Ak[ki] += ak * cp - bk * sp;
            out->Bk[ki] += ak * sp + bk * cp;
        }
    }
}


static float ecg_sample(const cycle_params_t *c, float t_ms, bool noise_60hz, const float noise_emg) {
    float sample = c->dc;
    if (noise_60hz) {
        sample += noise_60hz_generator(t_ms);
    }
    for (int i = 0; i < nharmonics; i++) {
        float ph = c->w[i] * t_ms;
        sample += c->Ak[i] * cosf(ph) + c->Bk[i] * sinf(ph);
    }
    return sample + noise_emg;
}

#endif