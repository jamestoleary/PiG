#include <math.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <ladspa.h>

enum { IN, OUT, MODE, ENABLED, A, B, C, TRANSPORT, BANK, BPM, METRONOME, CLICK, PORTS };
enum { DISTORTION = 1, PHASER, CHORUS, TREMOLO, DELAY, LOOPER, PITCH, TUNER };
enum { EMPTY, RECORD, PLAY, OVERDUB, STOP, CLEAR, COUNT_IN };
enum { BANK_COUNT = 10, LOOP_RATE = 48000, BANK_FRAMES = LOOP_RATE * 30, TUNER_FRAMES = 2048 };
static const float tau = 6.28318530718f;

typedef struct {
    _Atomic uint32_t lengths[BANK_COUNT];
    _Atomic uint32_t active;
    _Atomic uint32_t transport;
    _Atomic uint32_t count_in;
    float audio[BANK_COUNT][BANK_FRAMES];
    _Atomic uint32_t tuner_head;
    float tuner[TUNER_FRAMES];
} Banks;

typedef struct {
    float *ports[PORTS];
    float *ring;
    unsigned long rate, capacity, head, length;
    unsigned long loop_head;
    int transport, command;
    float phase, mix, color, delay, stage[4], last;
    Banks *banks;
    unsigned long bank;
    unsigned count_in, beat, click_frames;
    int metronome_running;
    double beat_phase;
    float click_phase, click_step, click_level;
    uint32_t tuner_head;
    unsigned tuner_fill;
    float tuner_sum;
} Stage;

static float clamp(float value, float minimum, float maximum)
{
    return fminf(maximum, fmaxf(minimum, value));
}

static LADSPA_Handle create(const LADSPA_Descriptor *descriptor, unsigned long rate)
{
    Stage *stage = calloc(1, sizeof(*stage));
    if (!stage) return NULL;
    stage->rate = rate;
    if (descriptor->UniqueID == 64053 || descriptor->UniqueID == 64054) {
        const char *path = getenv("PIG_LOOP_MEM");
        int fd = path && rate == LOOP_RATE ? open(path, O_RDWR) : -1;
        struct stat info;
        if (fd >= 0 && fstat(fd, &info) == 0 && info.st_size == (off_t)sizeof(Banks)) {
            void *memory = mmap(NULL, sizeof(Banks), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
            if (memory != MAP_FAILED) stage->banks = memory;
        }
        if (fd >= 0) close(fd);
        if (!stage->banks) {
            free(stage);
            return NULL;
        }
        stage->bank = BANK_COUNT;
        stage->capacity = BANK_FRAMES + 2;
        return stage;
    }
    stage->capacity = rate * 2;
    stage->ring = calloc(stage->capacity, sizeof(*stage->ring));
    if (!stage->ring) {
        free(stage);
        return NULL;
    }
    return stage;
}

static void connect(LADSPA_Handle handle, unsigned long port, LADSPA_Data *data)
{
    ((Stage *)handle)->ports[port] = data;
}

static float delay_read(Stage *stage, float samples, unsigned long ring_size)
{
    float position = (float)stage->head - clamp(samples, 1.0f, ring_size - 2);
    if (position < 0.0f) position += ring_size;
    unsigned long current = (unsigned long)position;
    unsigned long next = current + 1 == ring_size ? 0 : current + 1;
    float fraction = position - current;
    return stage->ring[current] + fraction * (stage->ring[next] - stage->ring[current]);
}

static void delay_write(Stage *stage, float sample, unsigned long ring_size)
{
    stage->ring[stage->head] = sample;
    if (++stage->head == ring_size) stage->head = 0;
}

static float next_lfo(Stage *stage, float rate)
{
    float result = sinf(stage->phase);
    stage->phase += tau * rate / stage->rate;
    if (stage->phase >= tau) stage->phase -= tau;
    return result;
}

static float pitch_shift(Stage *stage, float input, float step, float span, float shortest,
                         float blend, unsigned long ring_size)
{
    stage->phase += step;
    if (stage->phase < 0.0f) stage->phase += 1.0f;
    if (stage->phase >= 1.0f) stage->phase -= 1.0f;
    float other = stage->phase < 0.5f ? stage->phase + 0.5f : stage->phase - 0.5f;
    float window = 0.5f - 0.5f * cosf(tau * stage->phase);
    float first = delay_read(stage, shortest + stage->phase * span, ring_size);
    float second = delay_read(stage, shortest + other * span, ring_size);
    float shifted = window * first + (1.0f - window) * second;
    return input + blend * (shifted - input);
}

static float phaser(Stage *stage, float input, float rate, float depth, float feedback)
{
    float lfo = 0.5f + 0.5f * next_lfo(stage, rate);
    float frequency = 230.0f + 3000.0f * depth * lfo * lfo;
    float omega = 0.5f * tau * frequency / stage->rate;
    float coefficient = (1.0f - omega) / (1.0f + omega);
    float signal = input + feedback * stage->last;
    for (unsigned long i = 0; i < 4; i++) {
        float output = stage->stage[i] - coefficient * signal;
        stage->stage[i] = signal + coefficient * output;
        signal = output;
    }
    stage->last = signal;
    return 0.56f * input + 0.44f * signal;
}

static void set_transport(Stage *stage, int transport)
{
    if (stage->transport == transport) return;
    if (transport == RECORD || transport == CLEAR) {
        stage->length = 0;
        stage->loop_head = 0;
    } else if (stage->transport == RECORD || stage->transport == STOP) {
        stage->loop_head = 0;
    }
    stage->count_in = 0;
    if (transport == COUNT_IN) {
        stage->beat_phase = 1.0;
        stage->beat = 0;
        stage->click_frames = 0;
    }
    stage->transport = transport;
}

static float metronome_sample(Stage *stage, double step, int enabled)
{
    if (!enabled && stage->transport != COUNT_IN) {
        stage->metronome_running = 0;
        stage->click_frames = 0;
        return 0.0f;
    }
    if (!stage->metronome_running) {
        stage->metronome_running = 1;
        stage->beat_phase = 1.0;
        stage->beat = 0;
    }
    const unsigned duration = stage->rate / 40;
    if (stage->beat_phase >= 1.0 - 1e-10) {
        stage->beat_phase -= 1.0;
        if (stage->transport == COUNT_IN && ++stage->count_in == 5) {
            set_transport(stage, RECORD);
        }
        if (enabled || stage->transport == COUNT_IN) {
            int accent = stage->beat == 0;
            stage->click_frames = duration;
            stage->click_phase = 0.0f;
            stage->click_step = tau * (accent ? 1500.0f : 1040.0f) / stage->rate;
            stage->click_level = accent ? 0.115f : 0.075f;
            stage->beat = (stage->beat + 1) % 4;
        }
    }
    stage->beat_phase += step;
    if (!stage->click_frames) return 0.0f;
    float envelope = (float)stage->click_frames-- / duration;
    float click = stage->click_level * envelope * envelope * envelope * sinf(stage->click_phase);
    stage->click_phase += stage->click_step;
    return click;
}

static float loop_sample(Stage *stage, float input, float level)
{
    if (stage->transport == RECORD && stage->length < stage->capacity - 2) {
        stage->ring[stage->length++] = input;
    }
    if (stage->length && (stage->transport == PLAY || stage->transport == OVERDUB)) {
        float previous = stage->ring[stage->loop_head];
        if (stage->transport == OVERDUB) {
            stage->ring[stage->loop_head] = clamp(0.94f * previous + input, -1.0f, 1.0f);
        }
        if (++stage->loop_head == stage->length) stage->loop_head = 0;
        input += level * previous;
    }
    float peak = fabsf(input);
    if (peak <= 0.78f) return input;
    float excess = peak - 0.78f;
    return copysignf(0.78f + 0.20f * excess / (0.20f + excess), input);
}

static void run(LADSPA_Handle handle, unsigned long samples)
{
    Stage *stage = handle;
    const float *input = stage->ports[IN];
    float *output = stage->ports[OUT];
    int mode = (int)*stage->ports[MODE];
    if (mode == TUNER && stage->banks) {
        int active = *stage->ports[ENABLED] >= 0.5f;
        if (!active) {
            stage->tuner_head = stage->tuner_fill = 0;
            stage->tuner_sum = 0;
        }
        for (unsigned long i = 0; i < samples; i++) {
            float sample = input[i];
            output[i] = sample;
            if (active) {
                stage->tuner_sum += sample;
                if (++stage->tuner_fill == 8) {
                    stage->banks->tuner[stage->tuner_head++ % TUNER_FRAMES] = stage->tuner_sum * 0.125f;
                    stage->tuner_fill = 0;
                    stage->tuner_sum = 0;
                }
            }
        }
        atomic_store(&stage->banks->tuner_head, stage->tuner_head);
        return;
    }
    float a = *stage->ports[A], b = *stage->ports[B], c = *stage->ports[C];
    float enabled = *stage->ports[ENABLED] >= 0.5f ? 1.0f : 0.0f;
    float fade = fminf(1.0f, 180.0f / stage->rate);
    float tone = fminf(0.95f, tau * b / stage->rate);
    unsigned long ring_size = stage->rate * 2;
    float pitch_span = 0.024f * stage->rate;
    float pitch_step = mode == PITCH ? (1.0f - exp2f(a / 12.0f)) / pitch_span : 0.0f;
    double beat_step = 0.0;
    int metronome_on = 0;
    if (mode == LOOPER && stage->banks) {
        unsigned long bank = (unsigned long)clamp(*stage->ports[BANK], 0, BANK_COUNT - 1);
        if (bank != stage->bank) {
            stage->bank = bank;
            stage->ring = stage->banks->audio[bank];
            stage->length = atomic_load(&stage->banks->lengths[bank]);
            stage->loop_head = 0;
            stage->transport = EMPTY;
            stage->command = -1;
        }
        int requested = (int)*stage->ports[TRANSPORT];
        if (requested != stage->command) {
            stage->command = requested;
            set_transport(stage, requested);
        }
        beat_step = clamp(*stage->ports[BPM], 40, 240) / (60.0 * stage->rate);
        metronome_on = *stage->ports[METRONOME] >= 0.5f;
    }
    for (unsigned long i = 0; i < samples; i++) {
        float dry = input[i], wet = dry;
        switch (mode) {
        case DISTORTION: {
            float clipped = clamp(dry * a, -0.62f, 0.52f);
            stage->color += tone * (clipped - stage->color);
            wet = stage->color * c;
            break;
        }
        case PHASER:
            wet = phaser(stage, dry, a, b, c);
            break;
        case CHORUS: {
            float lfo = next_lfo(stage, a);
            float samples_back = (0.019f + 0.001f * b * lfo) * stage->rate;
            float doubled = delay_read(stage, samples_back, ring_size);
            delay_write(stage, dry, ring_size);
            wet = dry * (1.0f - c) + doubled * c;
            break;
        }
        case TREMOLO: {
            float lfo = 0.5f + 0.5f * next_lfo(stage, a);
            float curve = lfo + c * (lfo * lfo * (3.0f - 2.0f * lfo) - lfo);
            wet = dry * (1.0f - b * curve);
            break;
        }
        case DELAY: {
            float target = a * 0.001f * stage->rate;
            if (stage->delay == 0.0f) stage->delay = target;
            stage->delay += 0.001f * (target - stage->delay);
            float tap = delay_read(stage, stage->delay, ring_size);
            delay_write(stage, clamp(dry + tap * b, -1.0f, 1.0f), ring_size);
            wet = dry + tap * c;
            break;
        }
        case LOOPER:
            if (stage->banks) stage->ports[CLICK][i] = metronome_sample(stage, beat_step, metronome_on);
            output[i] = stage->banks ? loop_sample(stage, dry, a) : dry;
            continue;
        case PITCH:
            if (a != 0.0f && (enabled || stage->mix > 0.001f)) {
                wet = pitch_shift(stage, dry, pitch_step, pitch_span, 0.002f * stage->rate, b, ring_size);
            }
            delay_write(stage, dry, ring_size);
            break;
        }
        stage->mix += fade * (enabled - stage->mix);
        output[i] = dry + stage->mix * (wet - dry);
    }
    if (mode == LOOPER && stage->banks) {
        atomic_store(&stage->banks->lengths[stage->bank], stage->length);
        atomic_store(&stage->banks->active, stage->bank);
        atomic_store(&stage->banks->transport, stage->transport);
        atomic_store(&stage->banks->count_in, stage->count_in);
    }
}

static void destroy(LADSPA_Handle handle)
{
    Stage *stage = handle;
    if (stage->banks) munmap(stage->banks, sizeof(Banks));
    else free(stage->ring);
    free(stage);
}

static const LADSPA_PortDescriptor port_types[PORTS] = {
    LADSPA_PORT_INPUT | LADSPA_PORT_AUDIO,
    LADSPA_PORT_OUTPUT | LADSPA_PORT_AUDIO,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_OUTPUT | LADSPA_PORT_AUDIO
};
static const char *port_names[PORTS] = {
    "Input", "Output", "Mode", "Enabled", "A", "B", "C", "Transport", "Bank",
    "BPM", "Metronome", "Click"
};
#define BOUNDED (LADSPA_HINT_BOUNDED_BELOW | LADSPA_HINT_BOUNDED_ABOVE)
static const LADSPA_PortRangeHint hints[PORTS] = {
    [MODE] = {BOUNDED | LADSPA_HINT_INTEGER, 1, 8},
    [ENABLED] = {BOUNDED | LADSPA_HINT_TOGGLED, 0, 1},
    [A] = {BOUNDED, -24, 1200},
    [B] = {BOUNDED, 0, 12000},
    [C] = {BOUNDED, 0, 3},
    [TRANSPORT] = {BOUNDED | LADSPA_HINT_INTEGER, 0, 6},
    [BANK] = {BOUNDED | LADSPA_HINT_INTEGER, 0, 9},
    [BPM] = {BOUNDED | LADSPA_HINT_INTEGER, 40, 240},
    [METRONOME] = {BOUNDED | LADSPA_HINT_TOGGLED, 0, 1},
};
static const LADSPA_Descriptor descriptor = {
    .UniqueID = 64051,
    .Label = "pig_stage",
    .Properties = LADSPA_PROPERTY_HARD_RT_CAPABLE,
    .Name = "PiG Pedal Stage",
    .Maker = "PiG",
    .Copyright = "None",
    .PortCount = BPM,
    .PortDescriptors = port_types,
    .PortNames = port_names,
    .PortRangeHints = hints,
    .instantiate = create,
    .connect_port = connect,
    .run = run,
    .cleanup = destroy,
};

static const LADSPA_Descriptor looper = {
    .UniqueID = 64053,
    .Label = "pig_looper",
    .Properties = LADSPA_PROPERTY_HARD_RT_CAPABLE,
    .Name = "PiG Saved Loop Banks",
    .Maker = "PiG",
    .Copyright = "None",
    .PortCount = PORTS,
    .PortDescriptors = port_types,
    .PortNames = port_names,
    .PortRangeHints = hints,
    .instantiate = create,
    .connect_port = connect,
    .run = run,
    .cleanup = destroy,
};

static const LADSPA_Descriptor tuner = {
    .UniqueID = 64054,
    .Label = "pig_tuner",
    .Properties = LADSPA_PROPERTY_HARD_RT_CAPABLE,
    .Name = "PiG Tuner Tap",
    .Maker = "PiG",
    .Copyright = "None",
    .PortCount = BPM,
    .PortDescriptors = port_types,
    .PortNames = port_names,
    .PortRangeHints = hints,
    .instantiate = create,
    .connect_port = connect,
    .run = run,
    .cleanup = destroy,
};

const LADSPA_Descriptor *ladspa_descriptor(unsigned long index)
{
    if (index == 0) return &descriptor;
    if (index == 1) return &looper;
    return index == 2 ? &tuner : NULL;
}
