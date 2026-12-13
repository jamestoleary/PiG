import json
import math
import os
import re
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from amp.amp_control import Amp
from loop_store import COUNT, RATE, LoopStore, write_file
from diagnostics import Diagnostics
from tuner import detect

ROOT = Path(__file__).resolve().parent
PRESET = ROOT / "board-preset.json"
LIVE = ROOT / "board-live.json"
HANDOFF = Path(os.environ["XDG_RUNTIME_DIR"]) / "pig-pedal-dashboard.json"
DEFS = json.loads((ROOT / "board.json").read_text())
PORT = 8765
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}", "pig.local", "pig.local:80"}
FILES = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/board.json": ("board.json", "application/json"),
}
LOOP_CODES = {"empty": 0, "recording": 1, "playing": 2, "overdub": 3, "stopped": 4, "count-in": 6}
TEMPO = ROOT / "tempo.json"
PITCH_STEPS = (-24, -12, -7, -5, -2, 0, 2, 5, 7, 12, 24)


def default_board():
    return {
        name: {"on": False, **{key: limits[4] for key, limits in definition["controls"].items()}}
        for name, definition in DEFS.items()
    }


def read_board(path):
    try:
        raw = json.loads(path.read_text())
        settings = default_board()
        for name, controls in raw.items():
            settings[name].update(validate(name, controls))
        return settings
    except (OSError, AttributeError, ValueError, TypeError):
        return default_board()


def legacy_board(settings, flanger, effect):
    board = default_board()
    if all(key in settings for key in ("drive", "tone", "level", "bypass")):
        board["overdrive"] = {
            "drive": settings["drive"], "tone": settings["tone"],
            "level": max(6, round(40 * math.log10(settings["level"])) / 2),
            "on": effect == "overdrive" and not settings["bypass"],
        }
    if all(key in flanger for key in ("rate", "depth", "feedback", "bypass")):
        board["flanger"] = {
            "rate": flanger["rate"], "depth": flanger["depth"],
            "feedback": round(100 * flanger["feedback"]),
            "on": effect == "flanger" and not flanger["bypass"],
        }
    return board


def validate(name, patch):
    if name not in DEFS or not isinstance(patch, dict) or not patch:
        raise ValueError("Unknown pedal or empty settings.")
    for key, value in patch.items():
        if key == "on" and type(value) is bool:
            continue
        if key not in DEFS[name]["controls"]:
            raise ValueError("Unknown control.")
        _, low, high, *_ = DEFS[name]["controls"][key]
        if type(value) not in (float, int) or not low <= value <= high or not math.isfinite(value):
            raise ValueError(f"{key.capitalize()} is outside its range.")
        if name == "pitch" and key == "shift" and not float(value).is_integer():
            raise ValueError("Choose one of the pitch intervals.")
    return patch


def command(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=3).stdout


def inspect():
    status = command("wpctl", "status", "--name")
    match = re.search(r"\b(\d+)\.\s+input\.pig-pedal\s", status)
    if not match:
        raise RuntimeError("The audio engine is starting.")
    links = command("pw-link", "-l")
    guitar, direct = (
        re.search(rf"alsa_{direction}\.usb-Focusrite_Scarlett_Solo_USB[^\n]+\n(?:[ \t]+\|[^\n]+\n)*?[ \t]+\|[^\n]*{stream}\.pig-pedal:", links)
        for direction, stream in (("input", "input"), ("output", "output"))
    )
    connected = bool(guitar and direct)
    return match[1], connected


def gain(decibels):
    return 10 ** (decibels / 20)


class Board:
    def __init__(self):
        self.lock = threading.Lock()
        self.settings = read_board(LIVE if LIVE.exists() else PRESET)
        LIVE.unlink(missing_ok=True)
        self.node = None
        self.loop_mode = "empty"
        self.loops = LoopStore()
        self.bank = self.loops.selected()
        self.bpm = 120
        self.metronome = False
        self.tuner = False
        try:
            self.bpm = tempo_controls(json.loads(TEMPO.read_text())).get("bpm", self.bpm)
        except (OSError, ValueError):
            pass
        try:
            saved = json.loads(HANDOFF.read_text())
            node, _ = inspect()
            if saved["node"] == node and saved["serial"] == self.serial(node) and saved["loop"] in LOOP_CODES:
                self.settings = default_board()
                for name, values in saved["pedals"].items():
                    self.settings[name].update(validate(name, values))
                self.node, self.loop_mode = node, saved["loop"]
                self.metronome = saved.get("metronome") is True
                self.tuner = saved.get("tuner") is True
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            pass

    @staticmethod
    def serial(node):
        match = re.search(r'object.serial = "(\d+)"', command("wpctl", "inspect", node))
        return match[1] if match else None

    def save_runtime(self):
        temporary = HANDOFF.with_suffix(".tmp")
        temporary.write_text(json.dumps({
            "node": self.node, "serial": self.serial(self.node),
            "pedals": self.settings, "loop": self.loop_mode, "metronome": self.metronome, "tuner": self.tuner,
        }))
        temporary.replace(HANDOFF)

    def apply(self, settings, transport, node, bank, bpm, metronome, tuner):
        drive = settings["overdrive"]
        flange = settings["flanger"]
        controls = {
            "scale:Mult": drive["drive"],
            "tone:Freq": drive["tone"],
            "drive_mix:Gain 1": float(not drive["on"]),
            "drive_mix:Gain 2": gain(drive["level"]) * (1 + 0.17 * drive["drive"]) if drive["on"] else 0,
            "flange:Max slowdown (ms)": flange["depth"],
            "flange:LFO frequency (Hz)": flange["rate"],
            "flange:Feedback": flange["feedback"] / 100,
            "flange_mix:Gain 1": float(not flange["on"]),
            "flange_mix:Gain 2": 0.67 if flange["on"] else 0,
        }
        for name, pedal in settings.items():
            if name in ("overdrive", "flanger"):
                continue
            controls[name + ":Enabled"] = float(pedal["on"])
            for letter, (key, definition) in zip("ABC", DEFS[name]["controls"].items()):
                value = pedal[key]
                if definition[-1] == "%":
                    value /= 100
                elif definition[-1] == "dB":
                    value = gain(value)
                elif definition[-1] == "interval":
                    value = PITCH_STEPS[int(value) + 5]
                controls[f"{name}:{letter}"] = value
        controls["looper:Transport"] = transport
        controls["looper:Bank"] = bank
        controls["looper:BPM"] = bpm
        controls["looper:Metronome"] = float(metronome)
        controls["tuner:Enabled"] = float(tuner)
        payload = " ".join(f'"{key}" {value:.5f}' for key, value in controls.items())
        command("pw-cli", "set-param", node, "Props", f"{{ params = [ {payload} ] }}")

    def progress(self):
        beat = 0
        if self.loop_mode == "count-in":
            try:
                active, actual, count = self.loops.feedback()
                if active == self.bank and actual == LOOP_CODES["recording"]:
                    self.loop_mode = "recording"
                elif active == self.bank and actual == LOOP_CODES["count-in"]:
                    beat = count
            except OSError:
                pass
        return {"loop": self.loop_mode, "count_in": beat}

    def sync(self, edit=None, transport=None, bank=None, tempo=None, tuner=None):
        try:
            node, connected = inspect()
        except (OSError, RuntimeError, subprocess.SubprocessError):
            if edit or transport or bank is not None or tempo or tuner is not None:
                raise
            return self.state(False)
        changed = node != self.node
        selected = self.bank if bank is None else bank
        lengths = self.loops.lengths()
        if not changed:
            self.progress()
        settings, loop_mode = self.settings, self.loop_mode
        bpm = tempo.get("bpm", self.bpm) if tempo else self.bpm
        metronome = tempo.get("metronome", self.metronome) if tempo else self.metronome
        tuning = self.tuner if tuner is None else tuner
        if changed or selected != self.bank:
            loop_mode = "stopped" if lengths[selected] else "empty"
        if selected != self.bank and not changed and self.loop_mode not in ("stopped", "empty"):
            raise ValueError("Stop the loop before switching banks.")
        if (selected != self.bank or transport) and not connected:
            raise ValueError("Connect the Scarlett to use the looper.")
        if edit == "recall":
            settings = read_board(PRESET)
        elif edit == "bypass":
            settings = {name: {**values, "on": False} for name, values in settings.items()}
            loop_mode = "stopped" if lengths[selected] else "empty"
        elif edit:
            name, patch = edit
            settings = {**settings, name: {**settings[name], **patch}}
        if transport:
            if transport == "clear":
                loop_mode = "empty"
            elif transport == "cancel":
                if loop_mode != "count-in":
                    raise ValueError("The count-in has finished. Use Stop if you want to end recording.")
                loop_mode = "empty"
            elif transport == "stop":
                loop_mode = "stopped" if lengths[selected] else "empty"
            elif transport == "save":
                if loop_mode in ("count-in", "recording", "overdub"):
                    raise ValueError("Stop recording or overdubbing before saving.")
                self.loops.save(selected)
            else:
                loop_mode = {
                    "empty": "count-in", "count-in": "empty", "recording": "playing", "stopped": "playing",
                    "playing": "overdub", "overdub": "playing",
                }[loop_mode]
                if loop_mode == "count-in":
                    self.loops.prepare(selected)
        if changed or edit or transport or selected != self.bank or tempo or tuner is not None:
            code = 5 if transport == "clear" else LOOP_CODES[loop_mode]
            previous_mode = self.loop_mode
            self.apply(settings, code, node, selected, bpm, metronome, tuning)
            if connected and (transport or selected != self.bank or (edit == "bypass" and previous_mode != loop_mode)):
                self.loops.wait(selected, code)
            if transport in ("clear", "stop") or (previous_mode in ("recording", "overdub") and loop_mode in ("playing", "stopped") and connected):
                self.loops.save(selected)
            if selected != self.bank:
                self.loops.select(selected)
                self.bank = selected
            self.node, self.settings, self.loop_mode = node, settings, loop_mode
            if bpm != self.bpm:
                write_file(TEMPO, json.dumps({"bpm": bpm}).encode())
            self.bpm, self.metronome = bpm, metronome
            self.tuner = tuning
            self.save_runtime()
        return self.state(connected)

    def state(self, connected):
        try:
            banks = [round(length / RATE, 2) for length in self.loops.lengths()]
        except (OSError, ValueError):
            banks = [0.0] * COUNT
        return {
            "pedals": self.settings, **self.progress(), "bank": self.bank + 1, "banks": banks,
            "connected": connected, "saved": PRESET.exists(), "bpm": self.bpm, "metronome": self.metronome,
            "tuner": self.tuner,
        }

    def save(self):
        temporary = PRESET.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.settings))
        temporary.replace(PRESET)


def tempo_controls(value):
    if not isinstance(value, dict) or not value or value.keys() - {"bpm", "metronome"}:
        raise ValueError("Choose a tempo or toggle the metronome.")
    if "bpm" in value and (type(value["bpm"]) is not int or not 40 <= value["bpm"] <= 240):
        raise ValueError("Enter a whole-number tempo from 40 to 240 BPM.")
    if "metronome" in value and type(value["metronome"]) is not bool:
        raise ValueError("The metronome is either on or off.")
    return value


board = Board()
amp = Amp(inspect)
diagnostics = Diagnostics()


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, data, content_type="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        host = self.headers.get("Host", "").lower()
        if host in HOSTS and self.headers.get("Origin") in (None, "http://" + host):
            return True
        self.reply(403, {"error": "Open the dashboard at pig.local or through the SSH tunnel."})
        return False

    def do_GET(self):
        if not self.allowed():
            return
        if self.path in FILES:
            filename, mime = FILES[self.path]
            self.reply(200, (ROOT / filename).read_bytes(), mime)
        elif self.path == "/api/state":
            self.control()
        elif self.path == "/api/amp":
            self.amp_control()
        elif self.path == "/api/transport":
            with board.lock:
                progress = board.progress()
            self.reply(200, progress)
        elif self.path == "/api/tuner":
            with board.lock:
                enabled = board.tuner
                try:
                    audio = board.loops.tuning_audio() if enabled else ()
                except OSError:
                    audio = ()
            self.reply(200, {"enabled": enabled, "reading": detect(audio)})
        elif self.path == "/api/diagnostics":
            self.reply(200, diagnostics.status())
        else:
            self.reply(404, {"error": "Page not found."})

    def do_POST(self):
        if not self.allowed():
            return
        if self.headers.get_content_type() != "application/json":
            self.reply(415, {"error": "Send a JSON request."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048:
                raise ValueError("Invalid request length.")
            payload = json.loads(self.rfile.read(length))
            if self.path == "/api/amp":
                self.amp_control(payload, update=True)
            elif self.path == "/api/diagnostics/mark":
                self.reply(200, diagnostics.status(mark=True))
            elif self.path == "/api/tempo":
                self.control(tempo=tempo_controls(payload))
            elif self.path == "/api/tuner":
                if not isinstance(payload, dict) or payload.keys() != {"enabled"} or type(payload["enabled"]) is not bool:
                    raise ValueError("Toggle the tuner on or off.")
                self.control(tuner=payload["enabled"])
            elif self.path.startswith("/api/pedal/"):
                name = self.path.removeprefix("/api/pedal/")
                self.control(edit=(name, validate(name, payload)))
            elif self.path == "/api/loop" and isinstance(payload, dict) and payload.get("action") in ("stomp", "stop", "cancel", "clear", "save"):
                self.control(transport=payload["action"])
            elif self.path == "/api/bank" and isinstance(payload, dict):
                bank = payload.get("bank")
                if type(bank) is not int or not 1 <= bank <= COUNT:
                    raise ValueError("Choose a bank from 1 to 10.")
                self.control(bank=bank - 1)
            elif self.path in ("/api/recall", "/api/bypass"):
                self.control(edit=self.path.removeprefix("/api/"))
            elif self.path == "/api/save":
                self.control(save=True)
            else:
                self.reply(404, {"error": "Unknown control."})
        except (ValueError, UnicodeError) as error:
            self.reply(400, {"error": str(error)})

    def amp_control(self, patch=None, update=False):
        try:
            self.reply(200, amp.update(patch) if update else amp.state())
        except (OSError, RuntimeError, subprocess.SubprocessError):
            self.reply(503, {"error": "The amp is temporarily unavailable. Check the Scarlett connection."})

    def control(self, edit=None, transport=None, save=False, bank=None, tempo=None, tuner=None):
        try:
            with board.lock:
                response = board.sync(edit, transport, bank, tempo, tuner)
                if save:
                    board.save()
                    response["saved"] = True
            self.reply(200, response)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            self.reply(503, {"error": "Audio controls are temporarily unavailable. Check the Scarlett connection."})


if __name__ == "__main__":
    def keep_audio_ready():
        while True:
            time.sleep(1.5)
            try:
                with board.lock:
                    board.sync()
                    node = board.node
                amp.ensure(node)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                pass

    threading.Thread(target=keep_audio_ready, daemon=True).start()
    threading.Thread(target=diagnostics.run, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
