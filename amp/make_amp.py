import math
import struct
import sys
import wave
from pathlib import Path

root = Path(sys.argv[1])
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
