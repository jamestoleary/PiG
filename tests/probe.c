#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <ladspa.h>

const LADSPA_Descriptor *ladspa_descriptor(unsigned long index);

static double power_at(const float *samples, size_t count, double frequency)
{
    double real = 0, imaginary = 0;
    for (size_t i = 0; i < count; i++) {
        const double phase = 6.283185307179586 * frequency * i / 48000;
        real += samples[i] * cos(phase);
        imaginary += samples[i] * sin(phase);
    }
    return real * real + imaginary * imaginary;
}

static void loop_feedback(uint32_t header[13])
{
    FILE *data = fopen(getenv("PIG_LOOP_MEM"), "rb");
    assert(data && fread(header, sizeof(*header), 13, data) == 13);
    fclose(data);
}

int main(void)
{
    static float input[40000], output[40000], clicks[40000];
    float settings[] = {6, 1, .62f, 0, 0, 0, 2, 240, 0};
    const LADSPA_Descriptor *descriptor = ladspa_descriptor(1);
    LADSPA_Handle instance = descriptor->instantiate(descriptor, 48000);
    assert(instance);
    descriptor->connect_port(instance, 0, input);
    descriptor->connect_port(instance, 1, output);
    for (size_t i = 0; i < 7; i++) descriptor->connect_port(instance, 2 + i, settings + i);
    descriptor->connect_port(instance, 9, &settings[7]);
    descriptor->connect_port(instance, 10, &settings[8]);
    descriptor->connect_port(instance, 11, clicks);

    settings[5] = 1;
    for (size_t i = 0; i < 1024; i++) input[i] = .2f;
    descriptor->run(instance, 1024);
    assert(fabsf(output[0] - .2f) < 1e-5f);
    for (size_t i = 0; i < 1024; i++) input[i] = 0;
    settings[5] = 2;
    descriptor->run(instance, 1024);
    assert(fabsf(output[0] - .124f) < 1e-5f);
    settings[5] = 3;
    for (size_t i = 0; i < 1024; i++) input[i] = .1f;
    descriptor->run(instance, 1024);
    settings[5] = 2;
    for (size_t i = 0; i < 1024; i++) input[i] = 0;
    descriptor->run(instance, 1024);
    assert(fabsf(output[0] - .17856f) < 1e-5f);
    settings[5] = 4;
    descriptor->run(instance, 1024);
    assert(fabsf(output[0]) < 1e-6f);
    settings[6] = 3;
    descriptor->run(instance, 1024);
    for (size_t i = 0; i < 1024; i++) input[i] = .3f;
    settings[5] = 1;
    descriptor->run(instance, 1024);
    for (size_t i = 0; i < 1024; i++) input[i] = 0;
    settings[5] = 2;
    descriptor->run(instance, 1024);
    assert(fabsf(output[0] - .186f) < 1e-5f);
    settings[6] = 2;
    descriptor->run(instance, 1024);
    assert(fabsf(output[0] - .17856f) < 1e-5f);
    settings[5] = 5;
    descriptor->run(instance, 1024);
    settings[5] = 2;
    descriptor->run(instance, 1024);
    assert(fabsf(output[0]) < 1e-6f);

    uint32_t feedback[13];
    settings[6] = 4;
    settings[5] = 6;
    for (size_t i = 0; i < 12000; i++) input[i] = 0.21f;
    for (unsigned beat = 1; beat <= 4; beat++) {
        descriptor->run(instance, 12000);
        loop_feedback(feedback);
        assert(feedback[4] == 0 && feedback[11] == 6 && feedback[12] == beat);
        assert(fabsf(clicks[6]) > 0.02f);
        assert(fabsf(output[6] - 0.21f) < 1e-6f);
    }
    descriptor->run(instance, 1);
    loop_feedback(feedback);
    assert(feedback[4] == 1 && feedback[11] == 1 && feedback[12] == 0);
    settings[5] = 1;
    descriptor->run(instance, 11999);
    loop_feedback(feedback);
    assert(feedback[4] == 12000 && feedback[11] == 1);
    settings[5] = 2;
    settings[8] = 1;
    for (size_t i = 0; i < 12000; i++) input[i] = 0;
    descriptor->run(instance, 12000);
    assert(fabsf(clicks[6]) > .02f);
    for (size_t i = 0; i < 12000; i++) assert(fabsf(output[i] - 0.1302f) < 1e-5f);
    descriptor->cleanup(instance);
    puts("Four sample-accurate count-in clicks and a separate, unrecorded metronome signal passed.");

    descriptor = ladspa_descriptor(0);
    instance = descriptor->instantiate(descriptor, 48000);
    assert(instance);
    descriptor->connect_port(instance, 0, input);
    descriptor->connect_port(instance, 1, output);
    for (size_t i = 0; i < 7; i++) descriptor->connect_port(instance, 2 + i, settings + i);
    settings[0] = 5;
    settings[2] = 370;
    settings[3] = .35f;
    settings[4] = .33f;
    input[0] = 1;
    descriptor->run(instance, 40000);
    assert(fabsf(output[17760] - .33f) < .001f);
    assert(fabsf(output[35520] - .1155f) < .001f);
    descriptor->cleanup(instance);
    puts("Two independent loop banks, record, playback, overdub, stop, clear, and timed delay repeats passed.");
    for (int shift = -12; shift <= 12; shift += 24) {
        instance = descriptor->instantiate(descriptor, 48000);
        assert(instance);
        descriptor->connect_port(instance, 0, input);
        descriptor->connect_port(instance, 1, output);
        for (size_t i = 0; i < 7; i++) descriptor->connect_port(instance, 2 + i, settings + i);
        settings[0] = 7;
        settings[1] = 1;
        settings[2] = shift;
        settings[3] = 1;
        for (size_t i = 0; i < 40000; i++) input[i] = 0.2f * sin(6.283185307179586 * 500 * i / 48000);
        descriptor->run(instance, 40000);
        double expected = shift > 0 ? 1000 : 250;
        double shifted = power_at(output + 16000, 24000, expected);
        assert(shifted > 25 * power_at(output + 16000, 24000, 500));
        settings[2] = 0;
        descriptor->run(instance, 1024);
        for (size_t i = 0; i < 1024; i++) assert(fabsf(output[i] - input[i]) < 1e-6f);
        descriptor->cleanup(instance);
    }
    puts("Octave up, octave down, and zero-shift dry pass passed.");
}
