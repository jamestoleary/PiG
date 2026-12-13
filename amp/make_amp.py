import json
import math
import struct
import sys
import wave
from pathlib import Path

root = Path(sys.argv[1])
playback = sys.argv[2]
rate = 48000


def biquad(kind, frequency, q, gain=0.0):
    omega = 2 * math.pi * frequency / rate
    cosine = math.cos(omega)
    alpha = math.sin(omega) / (2 * q)
    if kind == "highpass":
        b0, b1, b2 = (1 + cosine) / 2, -(1 + cosine), (1 + cosine) / 2
        a0, a1, a2 = 1 + alpha, -2 * cosine, 1 - alpha
    elif kind == "lowpass":
        b0, b1, b2 = (1 - cosine) / 2, 1 - cosine, (1 - cosine) / 2
        a0, a1, a2 = 1 + alpha, -2 * cosine, 1 - alpha
    else:
        amplitude = 10 ** (gain / 40)
        b0, b1, b2 = 1 + alpha * amplitude, -2 * cosine, 1 - alpha * amplitude
        a0, a1, a2 = 1 + alpha / amplitude, -2 * cosine, 1 - alpha / amplitude
    return tuple(value / a0 for value in (b0, b1, b2, a1, a2))


def response(section, source):
    b0, b1, b2, a1, a2 = section
    z1 = z2 = 0.0
    for value in source:
        output = b0 * value + z1
        z1 = b1 * value - a1 * output + z2
        z2 = b2 * value - a2 * output
        yield output


impulse = [1.0] + [0.0] * 255
for band in (
    ("highpass", 83, 0.77),
    ("peak", 128, 1.0, 2.0),
    ("peak", 665, 0.85, -2.0),
    ("peak", 1720, 1.5, 2.5),
    ("peak", 3150, 2.0, -2.0),
    ("lowpass", 5600, 0.66),
    ("lowpass", 6400, 0.72),
):
    impulse = list(response(biquad(*band), impulse))
for index in range(224, len(impulse)):
    impulse[index] *= 0.5 + 0.5 * math.cos(math.pi * (index - 224) / 31)
with wave.open(str(root / "british-cab.wav"), "wb") as output:
    output.setparams((1, 2, rate, 0, "NONE", "not compressed"))
    output.writeframes(struct.pack("<256h", *(round(sample * 32767) for sample in impulse)))


def spa(value, depth=0):
    indent = "  " * depth
    child = indent + "  "
    if isinstance(value, dict):
        return "{\n" + "\n".join(f"{child}{json.dumps(key)} = {spa(item, depth+1)}" for key, item in value.items()) + "\n" + indent + "}"
    if isinstance(value, list):
        return "[\n" + "\n".join(child + spa(item, depth+1) for item in value) + "\n" + indent + "]"
    return json.dumps(value)


nodes = [
    {"type": "ladspa", "name": "preamp", "plugin": "pig_amp", "label": "pig_amp", "control": {"Gain": 4}},
    {"type": "builtin", "name": "bass", "label": "bq_lowshelf", "control": {"Freq": 140, "Q": 0.7, "Gain": 0}},
    {"type": "builtin", "name": "mid", "label": "bq_peaking", "control": {"Freq": 780, "Q": 0.8, "Gain": 0}},
    {"type": "builtin", "name": "treble", "label": "bq_highshelf", "control": {"Freq": 2600, "Q": 0.7, "Gain": 0}},
    {"type": "builtin", "name": "cab", "label": "convolver", "config": {"filename": str(root / "british-cab.wav"), "blocksize": 64}},
    {"type": "builtin", "name": "master", "label": "linear", "control": {"Mult": 1, "Add": 0}},
    {"type": "builtin", "name": "limit", "label": "clamp", "control": {"Min": -0.92, "Max": 0.92}},
]
links = [
    {"output": output, "input": target}
    for output, target in (
        ("preamp:Output", "bass:In"), ("bass:Out", "mid:In"), ("mid:Out", "treble:In"),
        ("treble:Out", "cab:In"), ("cab:Out", "master:In"), ("master:Out", "limit:In"),
    )
]
args = {
    "node.description": "PiG British Crunch",
    "audio.channels": 1,
    "audio.position": ["MONO"],
    "node.latency": "384/48000",
    "filter.graph": {"nodes": nodes, "links": links, "inputs": ["preamp:Input"], "outputs": ["limit:Out"]},
    "capture.props": {"node.name": "pig-amp.in", "media.class": "Audio/Sink", "priority.session": 1},
    "playback.props": {
        "node.name": "pig-amp.out", "target.object": playback,
        "node.autoconnect": True, "node.dont-fallback": True,
    },
}
config = {
    "context.properties": {"log.level": 2},
    "context.spa-libs": {"audio.convert.*": "audioconvert/libspa-audioconvert", "support.*": "support/libspa-support"},
    "context.modules": [
        {"name": "libpipewire-module-rt", "flags": ["ifexists", "nofail"]},
        {"name": "libpipewire-module-protocol-native"},
        {"name": "libpipewire-module-client-node"},
        {"name": "libpipewire-module-adapter"},
        {"name": "libpipewire-module-filter-chain", "args": args},
    ],
}
(root / "amp.conf").write_text("\n".join(f"{key} = {spa(value)}" for key, value in config.items()) + "\n")
