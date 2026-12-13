import json
import math
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SETTINGS = ROOT / "settings.json"
INPUT = "pig-amp.in"
OUTPUT = "pig-amp.out"
BOARD = "output.pig-pedal"
DEFAULT = {"on": False, "gain": 4.0, "bass": 0, "mid": 0, "treble": 0, "master": -5.5}
LIMITS = {"gain": (0.5, 10), "bass": (-8, 8), "mid": (-8, 8), "treble": (-8, 8), "master": (-12, 6)}
SCARLETT = r"alsa_output\.usb-Focusrite_Scarlett_Solo_USB[^\s]+\.HiFi__Line1__sink"


def command(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=3).stdout


def nodes():
    status = command("wpctl", "status", "--name")
    return {name: id for id, name in re.findall(r"\b(\d+)\.\s+(\S+)", status)}


def scarlett(mapping):
    return next((name for name in mapping if re.fullmatch(SCARLETT, name)), None)


def linked(links, source, target):
    found_target = False
    for line in links.splitlines():
        if not line.startswith((" ", "\t")):
            found_target = line.startswith(target + ":")
        elif found_target and "|<- " + source + ":" in line:
            return True
    return False


def move_to(id, name):
    command("pw-metadata", "-n", "default", id, "target.object", name, "Spa:String")


def restore():
    mapping = nodes()
    sink = scarlett(mapping)
    if sink and BOARD in mapping:
        move_to(mapping[BOARD], sink)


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
    def __init__(self):
        self.lock = threading.Lock()
        self.settings = DEFAULT.copy()
        try:
            self.settings.update(validate(json.loads(SETTINGS.read_text())))
        except (OSError, ValueError):
            pass
        self.settings["on"] = False

    def apply(self, index, settings):
        values = {
            "preamp:Gain": settings["gain"], "bass:Gain": settings["bass"],
            "mid:Gain": settings["mid"], "treble:Gain": settings["treble"],
            "master:Mult": 10 ** (settings["master"] / 20),
        }
        payload = " ".join(f'"{key}" {value:.5f}' for key, value in values.items())
        command("pw-cli", "set-param", index, "Props", f"{{ params = [ {payload} ] }}")

    def state(self):
        with self.lock:
            mapping = nodes()
            links = command("pw-link", "-l")
            ready = self.available(mapping, links)
            return {"settings": {**self.settings, "on": ready and linked(links, BOARD, INPUT)}, "ready": ready}

    @staticmethod
    def available(mapping, links):
        sink = scarlett(mapping)
        return bool(sink and BOARD in mapping and INPUT in mapping and linked(links, OUTPUT, sink))

    def update(self, patch):
        validate(patch)
        with self.lock:
            mapping = nodes()
            links = command("pw-link", "-l")
            if not self.available(mapping, links):
                raise RuntimeError("Amp is unavailable. Check the Scarlett connection.")
            settings = {**self.settings, "on": linked(links, BOARD, INPUT), **patch}
            sink = scarlett(mapping)
            self.apply(mapping[INPUT], settings)
            target = INPUT if settings["on"] else sink
            current = INPUT if linked(links, BOARD, INPUT) else sink
            if current != target or not linked(links, BOARD, target):
                move_to(mapping[BOARD], target)
                for _ in range(12):
                    if linked(command("pw-link", "-l"), BOARD, target):
                        break
                    time.sleep(0.08)
                else:
                    move_to(mapping[BOARD], sink)
                    raise RuntimeError("PiG could not switch the amp route.")
            self.settings = settings
            temporary = SETTINGS.with_suffix(".tmp")
            temporary.write_text(json.dumps(settings))
            temporary.replace(SETTINGS)
            return {"settings": settings, "ready": True}


if __name__ == "__main__":
    if sys.argv[1:] == ["restore"]:
        restore()
    elif sys.argv[1:] == ["state"]:
        print(json.dumps(Amp().state()))
    else:
        print(json.dumps(Amp().update(json.loads(sys.argv[1]))))
