#include "notch_filter.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

static double gain(double hz, int notch) {
    NotchFilter filter;
    notch_filter_init(&filter, 1000, notch, .98f);
    notch_filter_create(&filter);
    double input = 0, output = 0;
    for (int i = 0; i < 5000; ++i) {
        float wave = sin(2 * M_PI * hz * i / 1000.);
        float sample = notch_filter_apply(&filter, wave);
        if (i >= 1000) {
            input += wave * wave;
            output += sample * sample;
        }
    }
    return sqrt(output / input);
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    int notch = atoi(argv[1]);
    if (notch != 50 && notch != 60) return 2;
    printf("[%.8f,%.8f]\n", gain(notch, notch), gain(3 * notch, notch));
    return 0;
}
