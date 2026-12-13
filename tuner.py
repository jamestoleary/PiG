import math

SAMPLE_RATE = 6000
NOTES = ("C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B")


def detect(samples):
    if len(samples) < 1024:
        return None
    mean = sum(samples) / len(samples)
    amplitude = sum((value - mean) ** 2 for value in samples) / len(samples)
    if amplitude < 0.002 ** 2:
        return None

    # Compare a fixed window with time-shifted copies using the YIN difference.
    max_lag = 135
    min_lag = 9
    window = samples[:len(samples) - max_lag:3]
    differences = [1.0]
    total = 0.0
    for lag in range(1, max_lag + 1):
        distance = sum((a - b) ** 2 for a, b in zip(window, samples[lag:lag + len(window) * 3:3]))
        total += distance
        differences.append(distance * lag / total if total else 1.0)

    for lag in range(min_lag, max_lag):
        middle = differences[lag]
        left, right = differences[lag - 1], differences[lag + 1]
        if middle < 0.2 and middle <= left and middle < right:
            curvature = left - 2 * middle + right
            adjustment = 0.5 * (left - right) / curvature if curvature else 0.0
            frequency = SAMPLE_RATE / (lag + adjustment)
            midi = round(69 + 12 * math.log2(frequency / 440))
            reference = 440 * 2 ** ((midi - 69) / 12)
            return {
                "note": NOTES[midi % 12] + str(midi // 12 - 1),
                "frequency": round(frequency, 1),
                "cents": round(1200 * math.log2(frequency / reference)),
            }
    return None
