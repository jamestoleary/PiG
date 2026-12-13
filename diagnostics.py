import collections
import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

from loop_store import write_file

ROOT = Path(__file__).resolve().parent
MARKS = ROOT / "diagnostics-marks.json"


def cpu_totals():
    fields = Path("/proc/stat").read_text().splitlines()[0].split()[1:9]
    values = tuple(map(int, fields))
    return sum(values), values[3] + values[4]


class Diagnostics:
    def __init__(self):
        self.lock = threading.Lock()
        self.history = collections.deque(maxlen=61)
        try:
            self.marks = collections.deque(json.loads(MARKS.read_text())[-20:], maxlen=20)
        except (OSError, ValueError, TypeError):
            self.marks = collections.deque(maxlen=20)
        self.cpu = cpu_totals()
        self.power = None
        self.last_power = 0

    def collect(self, rows):
        tick, idle = cpu_totals()
        previous_tick, previous_idle = self.cpu
        self.cpu = tick, idle
        usage = 100 * (1 - (idle - previous_idle) / (tick - previous_tick)) if tick > previous_tick else 0
        free = shutil.disk_usage(ROOT)
        try:
            temperature = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
        except (OSError, ValueError):
            temperature = None
        now = time.time()
        if now - self.last_power >= 5:
            try:
                response = subprocess.check_output(["vcgencmd", "get_throttled"], text=True, timeout=1)
                self.power = int(response.strip().split("=", 1)[1], 0)
            except (OSError, ValueError, IndexError, subprocess.SubprocessError):
                self.power = None
            self.last_power = now
        playback = next((item for name, item in rows.items() if name.startswith("alsa_output.usb-Focusrite_Scarlett_Solo_USB") and item["running"]), None)
        board = rows.get("output.pig-pedal", {})
        clock = next((item for name, item in rows.items() if name.startswith("alsa_input.hw_USB_") and item["running"] and item["quantum"] and item["rate"]), board)
        rate = clock.get("rate", 0)
        quantum = clock.get("quantum", 0)
        sample = {
            "time": int(now), "cpu": round(max(0, min(100, usage)), 1), "temperature": temperature,
            "free": free.free, "total": free.total, "power": self.power,
            "rate": rate, "quantum": quantum, "block_ms": round(1000 * quantum / rate, 1) if quantum and rate else None,
            "dsp_percent": board.get("busy"), "scarlett_errors": playback["errors"] if playback else None,
        }
        with self.lock:
            previous = next((s["scarlett_errors"] for s in self.history if now - s["time"] <= 60 and s["scarlett_errors"] is not None), None)
            errors = sample["scarlett_errors"]
            sample["new_errors"] = max(0, errors - previous) if errors is not None and previous is not None else None
            self.history.append(sample)

    @staticmethod
    def row(line):
        parts = line.split()
        if len(parts) < 10 or parts[0] not in ("R", "S") or not parts[1].isdigit():
            return None
        try:
            return parts[-1], {
                "running": parts[0] == "R", "quantum": int(parts[2]), "rate": int(parts[3]),
                "errors": int(parts[8]), "busy": round(100 * float(parts[7]), 1) if parts[7] not in ("---", "+++") else None,
            }
        except ValueError:
            return None

    def run(self):
        while True:
            try:
                with subprocess.Popen(["pw-top", "-b"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as process:
                    try:
                        rows = {}
                        for line in process.stdout:
                            if "QUANT" in line and "ERR" in line:
                                if rows:
                                    self.collect(rows)
                                rows = {}
                            elif (row := self.row(line)) is not None:
                                rows[row[0]] = row[1]
                    finally:
                        if process.poll() is None:
                            process.terminate()
            except (OSError, subprocess.SubprocessError, ValueError):
                pass
            time.sleep(2)

    def status(self, mark=False):
        with self.lock:
            if mark and self.history:
                self.marks.append({**self.history[-1], "marked": int(time.time())})
                write_file(MARKS, json.dumps(list(self.marks)).encode())
            return {"sample": self.history[-1] if self.history else None, "marks": list(reversed(self.marks))}
