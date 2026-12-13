#include <math.h>
#include <stdlib.h>
#include <ladspa.h>

enum { INPUT, OUTPUT, DRIVE, PORT_COUNT };
static const float tau = 6.28318530718f;

typedef struct {
    float *ports[PORT_COUNT];
    float rate, bass, presence, envelope, dc, previous;
} Amp;

static LADSPA_Handle create(const LADSPA_Descriptor *descriptor, unsigned long sample_rate)
{
    (void)descriptor;
    Amp *amp = calloc(1, sizeof(*amp));
    if (amp) amp->rate = sample_rate;
    return amp;
}

static void connect_port(LADSPA_Handle handle, unsigned long port, LADSPA_Data *pointer)
{
    ((Amp *)handle)->ports[port] = pointer;
}

static float saturate(float input)
{
    const float clamped = fminf(3.0f, fmaxf(-3.0f, input));
    const float squared = clamped * clamped;
    return clamped * (27.0f + squared) / (27.0f + 9.0f * squared);
}

static float preamp(Amp *amp, float input, float gain, float slow, float fast, float tone)
{
    amp->bass += slow * (input - amp->bass);
    const float voiced = input - 0.88f * amp->bass;
    const float first = saturate(voiced * gain + 0.11f) - 0.1096f;
    amp->presence += tone * (first - amp->presence);
    amp->envelope += fast * (fabsf(first) - amp->envelope);
    const float sag = 1.0f / (1.0f + 0.52f * amp->envelope);
    const float second = saturate((amp->presence + 0.25f * (first - amp->presence)) * 1.18f * sag - 0.055f) + 0.055f;
    amp->dc += slow * 0.19f * (second - amp->dc);
    return second - amp->dc;
}

static void process(LADSPA_Handle handle, unsigned long count)
{
    Amp *amp = handle;
    const float *input = amp->ports[INPUT];
    float *output = amp->ports[OUTPUT];
    const float drive = fminf(10.0f, fmaxf(0.5f, *amp->ports[DRIVE]));
    const float gain = 1.0f + 0.38f * drive + 0.15f * drive * drive;
    const float slow = 1.0f - expf(-tau * 79.0f / (amp->rate * 2.0f));
    const float fast = 1.0f - expf(-tau * 6.0f / (amp->rate * 2.0f));
    const float tone = 1.0f - expf(-tau * 3350.0f / (amp->rate * 2.0f));
    const float trim = 0.65f / (1.0f + drive * 0.073f);
    for (unsigned long sample = 0; sample < count; sample++) {
        const float current = input[sample];
        const float halfway = preamp(amp, 0.5f * (amp->previous + current), gain, slow, fast, tone);
        const float full = preamp(amp, current, gain, slow, fast, tone);
        output[sample] = 0.5f * (halfway + full) * trim;
        amp->previous = current;
    }
}

static void cleanup(LADSPA_Handle handle)
{
    free(handle);
}

static const LADSPA_PortDescriptor types[PORT_COUNT] = {
    LADSPA_PORT_INPUT | LADSPA_PORT_AUDIO,
    LADSPA_PORT_OUTPUT | LADSPA_PORT_AUDIO,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
};
static const char *names[PORT_COUNT] = {"Input", "Output", "Gain"};
static const LADSPA_PortRangeHint ranges[PORT_COUNT] = {
    [DRIVE] = {LADSPA_HINT_BOUNDED_BELOW | LADSPA_HINT_BOUNDED_ABOVE, 0.5f, 10.0f},
};
static const LADSPA_Descriptor descriptor = {
    .UniqueID = 64052,
    .Label = "pig_amp",
    .Properties = LADSPA_PROPERTY_HARD_RT_CAPABLE,
    .Name = "PiG British Crunch Preamp",
    .Maker = "PiG",
    .Copyright = "None",
    .PortCount = PORT_COUNT,
    .PortDescriptors = types,
    .PortNames = names,
    .PortRangeHints = ranges,
    .instantiate = create,
    .connect_port = connect_port,
    .run = process,
    .cleanup = cleanup,
};

const LADSPA_Descriptor *ladspa_descriptor(unsigned long index)
{
    return index == 0 ? &descriptor : NULL;
}
