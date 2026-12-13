#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <ladspa.h>

const LADSPA_Descriptor *ladspa_descriptor(unsigned long index);

int main(void)
{
    static float input[40000], output[40000];
    float settings[] = {6, 1, .62f, 0, 0, 0, 2};
    const LADSPA_Descriptor *descriptor = ladspa_descriptor(1);
    LADSPA_Handle instance = descriptor->instantiate(descriptor, 48000);
    assert(instance);
    descriptor->connect_port(instance, 0, input);
    descriptor->connect_port(instance, 1, output);
    for (size_t i = 0; i < 7; i++) descriptor->connect_port(instance, 2 + i, settings + i);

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
    descriptor->cleanup(instance);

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
}
