#ifndef WAVE_H
#define WAVE_H
typedef struct {
    float b, phi;
    float amp;
    int linear;
    float start, end;
} wave_t;



enum {W_P, W_Q, W_R, W_S, W_SE, W_T, W_U, W_N};
static const wave_t WAVES_BASE[W_N] = {
    [W_P] = { .b = 60, .phi = -176, .amp = 0.12f, .linear = 0},
    [W_Q] = { .b = 8, .phi = -40, .start = 0.0f, .end = -0.2f, .linear = 1},
    [W_R] = { .b = 16, .phi = -16, .start = -0.2f, .end = 1.0f, .linear = 1}, 
    [W_S] = { .b = 24, .phi = 24, .start = 1.0f, .end = -0.5f, .linear = 1},
    [W_SE] = { .b = 8, .phi = 56, .start = -0.5f, .end = 0.0f, .linear = 1},
    [W_T] = { .b = 64, .phi = 240, .amp = 0.2f, .linear = 0},
    [W_U] = { .b = 20.8f, .phi = 352, .amp = 0.02f, .linear = 0},
};


#endif