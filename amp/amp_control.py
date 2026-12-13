import json
import math
import subprocess
import threading
from pathlib import Path

from loop_store import write_file

SETTINGS = Path(__file__).resolve().parent / "settings.json"
DEFAULT = {"on": False, "gain": 4.0, "bass": 0, "mid": 0, "treble": 0, "master": -5.5}
LIMITS = {"gain": (0.5, 10), "bass": (-8, 8), "mid": (-8, 8), "treble": (-8, 8), "master": (-12, 6)}


def validate(patch):
    if not isinstance(patch, dict) or not patch:
        raise ValueError("Send an amp control.")
    for key, value in patch.items():
        if key == "on" and type(value) is bool:
            continue
        if key not in LIMITS:
            raise ValueError("Unknown amp control.")
        low, high = LIMITS[key]
        if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
            raise ValueError(f"{key.capitalize()} is outside its range.")
    return patch


class Amp:
    def __init__(self, inspect):
        self.inspect = inspect
        self.lock = threading.Lock()
        self.node = None
        self.settings = DEFAULT.copy()
        try:
            self.settings.update(validate(json.loads(SETTINGS.read_text())))
        except (OSError, ValueError):
            pass

    def apply(self, node, settings):
        values = {
            "amp_preamp:Gain": settings["gain"], "amp_bass:Gain": settings["bass"],
            "amp_mid:Gain": settings["mid"], "amp_treble:Gain": settings["treble"],
            "amp_master:Mult": 10 ** (settings["master"] / 20),
            "amp_mix:Gain 1": float(not settings["on"]), "amp_mix:Gain 2": float(settings["on"]),
        }
        items = " ".join(f'"{key}" {value:.5f}' for key, value in values.items())
        subprocess.run(["pw-cli", "set-param", node, "Props", f"{{ params = [ {items} ] }}"],
                       check=True, capture_output=True, timeout=3)
        self.node = node

    def ensure(self, node):
        with self.lock:
            if node and node != self.node:
                self.apply(node, self.settings)

    def state(self):
        try:
            node, ready = self.inspect()
        except (OSError, RuntimeError, subprocess.SubprocessError):
            return {"settings": self.settings, "ready": False}
        self.ensure(node)
        return {"settings": self.settings, "ready": ready}

    def update(self, patch):
        validate(patch)
        with self.lock:
            node, ready = self.inspect()
            if not ready:
                raise RuntimeError("Amp is waiting for Scarlett.")
            settings = {**self.settings, **patch}
            self.apply(node, settings)
            self.settings = settings
            write_file(SETTINGS, json.dumps(settings).encode())
            return {"settings": settings, "ready": ready}
