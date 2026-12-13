import json
import sys
from pathlib import Path

nodes, links = [], []


def add(name, label, controls=None, plugin=None):
    node = {"name": name, "label": label, "type": "ladspa" if plugin else "builtin"}
    if controls:
        node["control"] = controls
    if plugin:
        node["plugin"] = plugin
    nodes.append(node)


def link(output, target):
    links.append({"output": output, "input": target})


def stage(name, mode, incoming, a, b, c):
    label = "pig_looper" if name == "looper" else "pig_stage"
    controls = {"Mode": mode, "Enabled": 0, "A": a, "B": b, "C": c, "Transport": 0, "Bank": 0}
    if name == "looper":
        controls.update(BPM=120, Metronome=0)
    add(name, label, controls, "pig_stage")
    link(incoming, name + ":Input")
    return name + ":Output"


add("tuner", "pig_tuner", {"Mode": 8, "Enabled": 0}, "pig_stage")
add("pitch", "pig_stage", {"Mode": 7, "Enabled": 0, "A": 12, "B": 0.65}, "pig_stage")
add("drive_in", "copy")
link("tuner:Output", "pitch:Input")
link("pitch:Output", "drive_in:In")
add("drive_cut", "bq_highpass", {"Freq": 75, "Q": 0.707})
add("magnitude", "abs")
add("scale", "linear", {"Mult": 3.3, "Add": 1})
add("reciprocal", "recip")
add("clip", "mult")
add("tone", "bq_lowpass", {"Freq": 6000, "Q": 0.707})
add("drive_mix", "mixer", {"Gain 1": 0, "Gain 2": 0})
for start, end in (
    ("drive_in:Out", "drive_mix:In 1"),
    ("drive_in:Out", "drive_cut:In"),
    ("drive_cut:Out", "magnitude:In"),
    ("magnitude:Out", "scale:In"),
    ("scale:Out", "reciprocal:In"),
    ("drive_cut:Out", "clip:In 1"),
    ("reciprocal:Out", "clip:In 2"),
    ("clip:Out", "tone:In"),
    ("tone:Out", "drive_mix:In 2"),
):
    link(start, end)
output = stage("distortion", 1, "drive_mix:Out", 18, 3450, 0.71)
output = stage("phaser", 2, output, 0.45, 0.7, 0.26)
output = stage("chorus", 3, output, 0.72, 3.1, 0.39)

add("flange_in", "copy")
add("flange", "flanger", {"Delay base (ms)": 1.0, "Max slowdown (ms)": 3.2, "LFO frequency (Hz)": 0.38, "Feedback": 0.35}, "flanger_1191")
add("flange_mix", "mixer", {"Gain 1": 1, "Gain 2": 0})
link(output, "flange_in:In")
link("flange_in:Out", "flange_mix:In 1")
link("flange_in:Out", "flange:Input")
link("flange:Output", "flange_mix:In 2")

output = stage("tremolo", 4, "flange_mix:Out", 4.2, 0.65, 0.24)
output = stage("delay", 5, output, 370, 0.35, 0.33)
output = stage("looper", 6, output, 0.62, 0, 0)

capture, playback, destination, cabinet, *options = sys.argv[1:]
node_name = options[0] if options else "pig-pedal"
add("amp_in", "copy")
add("amp_preamp", "pig_amp", {"Gain": 4}, "pig_amp")
add("amp_bass", "bq_lowshelf", {"Freq": 140, "Q": 0.7, "Gain": 0})
add("amp_mid", "bq_peaking", {"Freq": 780, "Q": 0.8, "Gain": 0})
add("amp_treble", "bq_highshelf", {"Freq": 2600, "Q": 0.7, "Gain": 0})
add("amp_cab", "convolver")
nodes[-1]["config"] = {"filename": cabinet, "blocksize": 64}
add("amp_master", "linear", {"Mult": 1, "Add": 0})
add("amp_limit", "clamp", {"Min": -0.92, "Max": 0.92})
add("amp_mix", "mixer", {"Gain 1": 1, "Gain 2": 0})
add("monitor", "mixer")
add("monitor_limit", "clamp", {"Min": -0.98, "Max": 0.98})
for start, end in (
    (output, "amp_in:In"), ("amp_in:Out", "amp_mix:In 1"), ("amp_in:Out", "amp_preamp:Input"),
    ("amp_preamp:Output", "amp_bass:In"), ("amp_bass:Out", "amp_mid:In"),
    ("amp_mid:Out", "amp_treble:In"), ("amp_treble:Out", "amp_cab:In"),
    ("amp_cab:Out", "amp_master:In"), ("amp_master:Out", "amp_limit:In"),
    ("amp_limit:Out", "amp_mix:In 2"),
    ("amp_mix:Out", "monitor:In 1"), ("looper:Click", "monitor:In 2"),
    ("monitor:Out", "monitor_limit:In"),
):
    link(start, end)
args = {
    "node.name": node_name,
    "node.description": "PiG Pedalboard",
    "node.latency": "320/48000",
    "audio.rate": 48000,
    "audio.channels": 1,
    "audio.position": ["MONO"],
    "filter.graph": {"nodes": nodes, "links": links, "inputs": ["tuner:Input"], "outputs": ["monitor_limit:Out"]},
}
for stream, target in (("capture", capture), ("playback", playback)):
    args[stream + ".props"] = {
        "target.object": target, "node.name": ("input" if stream == "capture" else "output") + "." + node_name,
        "node.autoconnect": True, "node.dont-fallback": True, "node.linger": True,
    }
args["playback.props"]["node.force-quantum"] = 320
config = {
    "context.properties": {"log.level": 1},
    "context.spa-libs": {"audio.convert.*": "audioconvert/libspa-audioconvert", "support.*": "support/libspa-support"},
    "context.modules": [
        {"name": "libpipewire-module-rt", "flags": ["ifexists", "nofail"]},
        {"name": "libpipewire-module-protocol-native"},
        {"name": "libpipewire-module-client-node"},
        {"name": "libpipewire-module-adapter"},
        {"name": "libpipewire-module-filter-chain", "args": args},
    ],
}
def spa(value, depth=0):
    indent = "  " * depth
    child = "  " * (depth + 1)
    if isinstance(value, dict):
        return "{\n" + "\n".join(f"{child}{json.dumps(key)} = {spa(item, depth + 1)}" for key, item in value.items()) + "\n" + indent + "}"
    if isinstance(value, list):
        return "[\n" + "\n".join(child + spa(item, depth + 1) for item in value) + "\n" + indent + "]"
    return json.dumps(value)


Path(destination).write_text("\n".join(f"{key} = {spa(value)}" for key, value in config.items()) + "\n")
