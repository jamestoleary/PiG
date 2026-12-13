"use strict";

const message = document.querySelector("#message");
const connection = document.querySelector("#connection");
const container = document.querySelector("#pedals");
const views = new Map();
const ampKnobs = new Map();
const ampDefinitions = {
  gain: ["Gain", 0.5, 10, 0.1, 4, ""],
  bass: ["Bass", -8, 8, 0.5, 0, "dB"],
  mid: ["Mid", -8, 8, 0.5, 0, "dB"],
  treble: ["Treble", -8, 8, 0.5, 0, "dB"],
  master: ["Master", -12, 6, 0.5, -5.5, "dB"],
};
const tonePresets = [
  {
    name: "Kurt Cobain", reference: "Come As You Are",
    pedals: { chorus: {rate: 0.79, depth: 5.1, mix: 53} },
  },
  {
    name: "Liam Gallagher / Oasis", reference: "Live Forever",
    pedals: { overdrive: {drive: 3.4, tone: 6600, level: 5.5}, delay: {time: 85, feedback: 8, mix: 12} },
  },
  {
    name: "Eddie Vedder", reference: "Better Man",
    pedals: { overdrive: {drive: 1.1, tone: 5100, level: 0}, delay: {time: 200, feedback: 12, mix: 8} },
  },
  {
    name: "Eddie Van Halen", reference: "Early Van Halen",
    pedals: { distortion: {gain: 18, tone: 5500, level: -2}, phaser: {rate: 0.23, depth: 68, feedback: 16}, delay: {time: 115, feedback: 13, mix: 13} },
  },
  {
    name: "Slash", reference: "Sweet Child O’ Mine",
    pedals: { distortion: {gain: 13.5, tone: 4050, level: -0.5}, delay: {time: 320, feedback: 22, mix: 16} },
  },
];
let current;
let ampState;
let previousBoard;
let activeTone;
let auditioning = false;
let queue = Promise.resolve();
let pending = {};
let debounce;
let writes = 0;
let countTimer;
let tuningRequest = false;
let tuningEstimate;
const tunerNotes = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];

async function request(path, body) {
  const response = await fetch(path, body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

function report(error) {
  message.textContent = error.message;
}

function format(value, units) {
  const number = Number(value);
  if (units === "interval") {
    const semitones = [-24, -12, -7, -5, -2, 0, 2, 5, 7, 12, 24][number + 5];
    return semitones === 0 ? "Unison" : `${semitones > 0 ? "+" : ""}${semitones} st`;
  }
  return `${units === "dB" && number > 0 ? "+" : ""}${number}${units ? " " + units : ""}`;
}

function showKnob(view, value) {
  view.input.value = value;
  view.output.textContent = format(value, view.units);
  view.input.setAttribute("aria-valuetext", view.output.textContent);
  const fraction = (Number(value) - Number(view.input.min)) / (Number(view.input.max) - Number(view.input.min));
  view.dial.style.setProperty("--turn", `${-135 + 270 * fraction}deg`);
}

function finishKnobs() {
  clearTimeout(debounce);
  for (const [name, values] of Object.entries(pending)) {
    addRequest(name === "amp" ? "/api/amp" : "/api/pedal/" + name, values);
  }
  pending = {};
}

function addRequest(path, values, success = "") {
  writes += 1;
  queue = queue.then(async () => {
    try {
      const data = await request(path, values);
      if (writes === 1 && Object.keys(pending).length === 0) {
        if (path === "/api/amp") showAmp(data);
        else render(data);
      }
      if (success) message.textContent = success;
    } catch (error) {
      report(error);
    } finally {
      writes -= 1;
    }
  });
}

function send(path, values, success) {
  finishKnobs();
  addRequest(path, values, success);
}

function showToneButtons() {
  const dropdown = document.getElementById("tones");
  dropdown.disabled = !current || auditioning;
  dropdown.value = activeTone ? String(tonePresets.indexOf(activeTone)) : "";
  document.getElementById("returnTone").disabled = !previousBoard || auditioning;
}

function audition(preset) {
  if (auditioning || (!preset && !previousBoard)) return;
  finishKnobs();
  auditioning = true;
  writes += 1;
  showToneButtons();
  queue = queue.then(async () => {
    try {
      let state = await request("/api/state");
      const effects = Object.entries(state.pedals).filter(([name]) => name !== "looper");
      if (preset && !previousBoard) {
        previousBoard = Object.fromEntries(effects.map(([name, values]) => [name, {...values}]));
      }
      const changes = effects.map(([name, values]) => {
        const recipe = preset?.pedals[name];
        let target = previousBoard[name];
        if (preset) target = recipe ? {...recipe, on: true} : {on: false};
        const update = Object.fromEntries(Object.entries(target).filter(([key, value]) => value !== values[key]));
        return [name, update];
      }).filter(([, update]) => Object.keys(update).length);
      changes.sort(([, a], [, b]) => Number(a.on !== false) - Number(b.on !== false));
      for (const [name, update] of changes) state = await request("/api/pedal/" + name, update);
      activeTone = preset;
      if (!preset) previousBoard = undefined;
      render(state);
      message.textContent = preset ? preset.name + " tone loaded." : "Your board is back.";
    } catch (error) {
      report(error);
    } finally {
      writes -= 1;
      auditioning = false;
      showToneButtons();
    }
  });
}

function mountTones() {
  const list = document.getElementById("tones");
  for (const [index, preset] of tonePresets.entries()) {
    const option = document.createElement("option");
    option.value = String(index);
    option.textContent = preset.name + " · " + preset.reference;
    list.append(option);
  }
  list.addEventListener("change", () => {
    if (list.value !== "") audition(tonePresets[Number(list.value)]);
  });
  document.getElementById("returnTone").addEventListener("click", () => audition());
  showToneButtons();
}

function knob(name, key, definition) {
  const [label, minimum, maximum, step, value, units] = definition;
  const field = document.createElement("label");
  field.className = "knob";
  const caption = document.createElement("span");
  caption.textContent = label;
  const dial = document.createElement("span");
  dial.className = "dial";
  const pointer = document.createElement("span");
  pointer.className = "pointer";
  pointer.setAttribute("aria-hidden", "true");
  const input = document.createElement("input");
  Object.assign(input, {type: "range", id: name + "-" + key, min: minimum, max: maximum, step, value, disabled: true});
  input.setAttribute("aria-label", label);
  const output = document.createElement("output");
  output.htmlFor.value = input.id;
  dial.append(pointer, input);
  field.append(caption, dial, output);

  const view = {input, dial, output, units};
  function changed() {
    const number = Number(input.value);
    showKnob(view, number);
    (pending[name] ??= {})[key] = number;
    clearTimeout(debounce);
    debounce = setTimeout(finishKnobs, 90);
  }
  input.addEventListener("input", changed);

  let drag;
  input.addEventListener("pointerdown", event => {
    if (event.button !== 0) return;
    input.focus();
    input.setPointerCapture(event.pointerId);
    drag = {x: event.clientX, y: event.clientY, value: Number(input.value)};
    event.preventDefault();
  });
  input.addEventListener("pointermove", event => {
    if (!drag) return;
    const distance = (event.clientX - drag.x) + (drag.y - event.clientY);
    const target = drag.value + distance * (maximum - minimum) / 135;
    input.value = String(Math.min(maximum, Math.max(minimum, minimum + Math.round((target - minimum) / step) * step)));
    changed();
  });
  input.addEventListener("lostpointercapture", () => { drag = undefined; });
  showKnob(view, value);
  return {field, view};
}

const loopLabels = {
  empty: ["Ready · up to 30 s", "Record"],
  "count-in": ["Count-in", "Cancel count-in"],
  recording: ["Recording", "Play loop"],
  playing: ["Playing loop", "Overdub"],
  overdub: ["Overdubbing", "Play loop"],
  stopped: ["Stopped", "Play loop"],
};

function mountMetronome(view) {
  const group = document.createElement("div");
  group.className = "metronome";
  view.metronome = document.createElement("button");
  view.metronome.type = "button";
  view.metronome.textContent = "Metronome";
  view.metronome.disabled = true;
  view.metronome.addEventListener("click", () => send("/api/tempo", {metronome: !current.metronome}));
  const tap = document.createElement("button");
  view.tap = tap;
  tap.type = "button";
  tap.textContent = "Tap tempo";
  tap.disabled = true;
  const label = document.createElement("label");
  label.textContent = "BPM";
  const bpm = document.createElement("input");
  view.bpm = bpm;
  Object.assign(bpm, {type: "number", inputMode: "numeric", min: 40, max: 240, step: 1, value: 120, disabled: true});
  label.append(bpm);
  bpm.addEventListener("change", () => {
    const value = Number(bpm.value);
    if (!Number.isInteger(value) || value < 40 || value > 240) {
      report(new Error("Enter a whole-number tempo from 40 to 240 BPM."));
      bpm.value = current.bpm;
      return;
    }
    send("/api/tempo", {bpm: value});
  });
  bpm.addEventListener("keydown", event => {
    if (event.key === "Enter") bpm.blur();
  });
  let taps = [];
  tap.addEventListener("click", () => {
    const now = performance.now();
    const elapsed = now - taps.at(-1);
    if (elapsed > 2000) taps = [];
    else if (elapsed < 200) return;
    taps = [...taps.slice(-5), now];
    if (taps.length < 2) {
      message.textContent = "Tap again to set the tempo.";
      return;
    }
    const intervals = taps.slice(1).map((time, index) => time - taps[index]).sort((a,b) => a-b);
    const middle = (intervals.length - 1) / 2;
    const beat = (intervals[Math.floor(middle)] + intervals[Math.ceil(middle)]) / 2;
    const value = Math.max(40, Math.min(240, Math.round(60000 / beat)));
    send("/api/tempo", {bpm: value}, "Tempo set to " + value + " BPM.");
  });
  group.append(view.metronome, tap, label);
  view.pedal.append(group);
}

function showLooper(view, data) {
  const [status, next] = loopLabels[data.loop];
  const beat = data.loop === "count-in" && data.count_in ? " " + data.count_in + " / 4" : "";
  const caption = "Bank " + data.bank + " · " + status + beat;
  if (view.status.textContent !== caption) view.status.textContent = caption;
  view.legend.textContent = next;
  view.stomp.setAttribute("aria-label", next);
  view.pedal.dataset.on = String(["count-in", "recording", "playing", "overdub"].includes(data.loop));
  view.stomp.disabled = !data.connected;
  view.stop.disabled = !data.connected || ["empty", "stopped"].includes(data.loop);
  view.save.disabled = !data.connected || ["empty", "count-in", "recording", "overdub"].includes(data.loop);
  view.clear.disabled = !data.connected || ["empty", "count-in"].includes(data.loop);
  view.metronome.disabled = view.tap.disabled = view.bpm.disabled = !data.connected;
  view.metronome.setAttribute("aria-pressed", String(data.metronome));
  if (document.activeElement !== view.bpm) view.bpm.value = data.bpm;
  for (const [index, button] of view.banks.entries()) {
    const filled = data.banks[index] > 0;
    button.dataset.filled = String(filled);
    button.setAttribute("aria-pressed", String(index + 1 === data.bank));
    button.setAttribute("aria-label", "Bank " + (index + 1) + ", " + (filled ? data.banks[index] + " seconds" : "empty"));
    button.disabled = !data.connected || !["empty", "stopped"].includes(data.loop);
  }
}

function followCount() {
  if (countTimer || current?.loop !== "count-in") return;
  countTimer = setTimeout(async () => {
    try {
      if (current.loop === "count-in" && !writes) {
        const progress = await request("/api/transport");
        if (current.loop === "count-in" && !writes) {
          current = {...current, ...progress};
          showLooper(views.get("looper"), current);
        }
      }
    } catch (error) {
      report(error);
    } finally {
      countTimer = undefined;
      followCount();
    }
  }, 100);
}

function mount(definitions) {
  for (const [name, definition] of Object.entries(definitions)) {
    const pedal = document.createElement("section");
    pedal.className = "pedal";
    pedal.style.setProperty("--color", definition.color);
    const header = document.createElement("div");
    header.className = "pedal-head";
    const heading = document.createElement("h2");
    heading.textContent = definition.name;
    heading.id = name;
    pedal.setAttribute("aria-labelledby", name);
    const led = document.createElement("span");
    led.className = "led";
    led.setAttribute("aria-hidden", "true");
    header.append(heading, led);
    const knobs = document.createElement("div");
    knobs.className = "knobs";
    const controls = new Map();
    for (const [key, controlDefinition] of Object.entries(definition.controls)) {
      const {field, view} = knob(name, key, controlDefinition);
      knobs.append(field);
      controls.set(key, view);
    }
    const stomp = document.createElement("button");
    stomp.className = "stomp";
    stomp.disabled = true;
    const cap = document.createElement("span");
    cap.className = "switch-cap";
    cap.setAttribute("aria-hidden", "true");
    const legend = document.createElement("span");
    legend.textContent = "Bypassed";
    stomp.append(cap, legend);
    pedal.append(header, knobs);
    const view = {pedal, controls, stomp, legend, name: definition.name};
    if (name === "looper") {
      mountMetronome(view);
      const status = document.createElement("p");
      status.className = "loop-state";
      status.setAttribute("role", "status");
      pedal.append(status, stomp);
      const transport = document.createElement("div");
      transport.className = "transport";
      for (const action of ["stop", "save", "clear"]) {
        const button = document.createElement("button");
        button.textContent = action[0].toUpperCase() + action.slice(1);
        button.addEventListener("click", () => {
          if (action === "clear" && !confirm("Clear the recorded loop?")) return;
          send("/api/loop", {action});
        });
        transport.append(button);
        view[action] = button;
      }
      pedal.append(transport);
      const banks = document.createElement("div");
      banks.className = "banks";
      banks.setAttribute("role", "group");
      banks.setAttribute("aria-label", "Loop banks");
      view.banks = Array.from({length: 10}, (_, index) => {
        const bank = index + 1;
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = String(bank);
        button.disabled = true;
        button.addEventListener("click", () => {
          if (current.bank !== bank) send("/api/bank", {bank});
        });
        banks.append(button);
        return button;
      });
      pedal.append(banks);
      stomp.addEventListener("click", () => send("/api/loop", {action: current.loop === "count-in" ? "cancel" : "stomp"}));
      view.status = status;
    } else {
      pedal.append(stomp);
      stomp.addEventListener("click", () => send("/api/pedal/" + name, {on: !current.pedals[name].on}));
    }
    views.set(name, view);
    container.append(pedal);
  }
}

function showConnection(data) {
  connection.textContent = data.connected ? "Scarlett connected" : "Waiting for Scarlett";
  connection.dataset.live = String(data.connected);
}

function mountAmp() {
  for (const [name, definition] of Object.entries(ampDefinitions)) {
    const {field, view} = knob("amp", name, definition);
    ampKnobs.set(name, view);
    document.getElementById("ampKnobs").append(field);
  }
  document.getElementById("ampSwitch").addEventListener("click", () => {
    if (ampState) send("/api/amp", {on: !ampState.settings.on});
  });
}

function showAmp(data) {
  ampState = data;
  for (const [name, view] of ampKnobs) {
    showKnob(view, data.settings[name]);
    view.input.disabled = !data.ready;
  }
  const button = document.getElementById("ampSwitch");
  button.disabled = !data.ready;
  button.setAttribute("aria-pressed", String(data.settings.on));
  document.getElementById("ampState").textContent = !data.ready ? "Waiting for Scarlett" : data.settings.on ? "Amp on" : "Amp bypassed";
}

async function refreshAmp() {
  if (writes || Object.keys(pending).length) return;
  try {
    const data = await request("/api/amp");
    if (!writes && Object.keys(pending).length === 0) showAmp(data);
  } catch {
    document.getElementById("ampState").textContent = "Amp unavailable";
    document.getElementById("ampSwitch").disabled = true;
  }
}

function showTuning(reading, now) {
  const needle = document.getElementById("tunerNeedle");
  const display = document.getElementById("tunerReading");
  const recent = tuningEstimate && now - tuningEstimate.at < 650;
  if (!reading) {
    if (!recent) {
      tuningEstimate = undefined;
      needle.hidden = true;
      display.textContent = "Play one string";
      display.dataset.inTune = "false";
    }
    return;
  }
  const relative = reading.cents / 100;
  const note = Math.round(69 + 12 * Math.log2(reading.frequency / 440) - relative);
  const pitch = note + relative;
  if (!recent) {
    tuningEstimate = {pitch, note, at: now};
  } else {
    const difference = pitch - tuningEstimate.pitch;
    if (Math.abs(difference) > 1.5) {
      // A single harmonic or stray note should not move the display.
      const candidate = tuningEstimate.candidate;
      if (!candidate || now - candidate.at > 450 || Math.abs(pitch - candidate.pitch) > 0.45) {
        tuningEstimate.candidate = {pitch, at: now};
        return;
      }
      tuningEstimate = {pitch, note, at: now};
    } else {
      const timeConstant = Math.abs(difference) > 0.25 ? 160 : 300;
      const weight = 1 - Math.exp(-(now - tuningEstimate.at) / timeConstant);
      tuningEstimate.pitch += difference * weight;
      tuningEstimate.at = now;
      tuningEstimate.candidate = undefined;
      if (Math.abs(tuningEstimate.pitch - tuningEstimate.note) > 0.55) {
        tuningEstimate.note = Math.round(tuningEstimate.pitch);
      }
    }
  }
  const cents = Math.round(100 * (tuningEstimate.pitch - tuningEstimate.note));
  const frequency = (440 * 2 ** ((tuningEstimate.pitch - 69) / 12)).toFixed(1);
  const name = tunerNotes[tuningEstimate.note % 12] + (Math.floor(tuningEstimate.note / 12) - 1);
  const inTune = Math.abs(cents) <= 3;
  const tuning = inTune ? "In tune" : Math.abs(cents) + "¢ " + (cents < 0 ? "flat" : "sharp");
  needle.hidden = false;
  needle.style.setProperty("left", Math.max(0, Math.min(100, cents + 50)) + "%");
  needle.dataset.inTune = display.dataset.inTune = String(inTune);
  display.textContent = name + " · " + tuning + " · " + frequency + " Hz";
}

async function refreshTuner() {
  if (!current?.tuner || tuningRequest) return;
  tuningRequest = true;
  try {
    const data = await request("/api/tuner");
    if (current?.tuner) showTuning(data.reading, performance.now());
  } catch {
    if (current?.tuner) showTuning(null, performance.now());
  } finally {
    tuningRequest = false;
  }
}

function showDiagnostics(data) {
  const sample = data.sample;
  const button = document.getElementById("markDropout");
  button.disabled = !sample;
  const metrics = document.getElementById("metrics");
  const marks = document.getElementById("dropoutMarks");
  if (!sample) return;
  let power = "Unavailable";
  if (sample.power !== null) {
    if (sample.power & 15) power = "Power or throttle limit active";
    else if (sample.power & 65536) power = "Earlier undervoltage";
    else if (sample.power & 983040) power = "Earlier throttle limit";
    else power = "No warnings since boot";
  }
  const free = (sample.free / 1073741824).toFixed(1);
  const total = (sample.total / 1073741824).toFixed(1);
  const fields = {
    "SD space free": free + " GiB of " + total + " GiB",
    "CPU usage": sample.cpu + "%",
    "CPU temperature": sample.temperature === null ? "Waiting" : sample.temperature.toFixed(1) + " °C",
    "Audio block": sample.block_ms === null ? "Waiting for Scarlett" : sample.block_ms + " ms · " + sample.quantum + " frames",
    "Audio processing load": sample.dsp_percent === null ? "Waiting" : sample.dsp_percent + "% of block",
    "New playback errors · 60 s": sample.new_errors ?? "Waiting",
    "Power / throttling": power,
  };
  metrics.replaceChildren(...Object.entries(fields).map(([label, value]) => {
    const row = document.createElement("div");
    const name = document.createElement("dt");
    const reading = document.createElement("dd");
    name.textContent = label;
    reading.textContent = value;
    row.append(name, reading);
    return row;
  }));
  marks.replaceChildren(...data.marks.map(mark => {
    const item = document.createElement("li");
    const time = new Date(mark.marked * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit", second: "2-digit"});
    item.textContent = time + " · " + (mark.new_errors ?? "—") + " new playback errors · CPU " + mark.cpu + "%";
    return item;
  }));
}

async function refreshDiagnostics(mark = false) {
  if (!document.getElementById("diagnostics").open) return;
  const message = document.getElementById("diagnosticMessage");
  try {
    const data = await request(mark ? "/api/diagnostics/mark" : "/api/diagnostics", mark ? {} : undefined);
    showDiagnostics(data);
    if (mark) message.textContent = "Dropout marked.";
  } catch (error) {
    message.textContent = error.message;
  }
}

function render(data) {
  current = data;
  showConnection(data);
  const tuner = document.getElementById("tunerToggle");
  tuner.disabled = !data.connected;
  tuner.setAttribute("aria-pressed", String(data.tuner));
  document.getElementById("tunerPanel").hidden = !data.tuner;
  if (!data.tuner && tuningEstimate) {
    tuningEstimate = undefined;
    showTuning(null, performance.now());
  }
  for (const [name, view] of views) {
    const settings = data.pedals[name];
    for (const [key, knobView] of view.controls) {
      showKnob(knobView, settings[key]);
      knobView.input.disabled = false;
    }
    view.stomp.disabled = false;
    if (name === "looper") {
      showLooper(view, data);
    } else {
      view.legend.textContent = settings.on ? "On" : "Bypassed";
      view.stomp.setAttribute("aria-label", view.name + " footswitch");
      view.stomp.setAttribute("aria-pressed", String(settings.on));
      view.pedal.dataset.on = String(settings.on);
    }
  }
  for (const id of ["allOff", "recall", "save"]) document.getElementById(id).disabled = false;
  showToneButtons();
  followCount();
}

for (const [id, route, text] of [
  ["allOff", "bypass", "All pedals bypassed."],
  ["recall", "recall", "Saved board recalled."],
  ["save", "save", "Board saved."],
]) document.getElementById(id).addEventListener("click", () => send("/api/" + route, {}, text));

async function refresh() {
  if (writes || Object.keys(pending).length) return;
  try {
    const data = await request("/api/state");
    if (!writes && Object.keys(pending).length === 0) {
      if (!current || JSON.stringify(current) !== JSON.stringify(data)) render(data);
    }
  } catch (error) {
    connection.textContent = "Audio unavailable";
    connection.dataset.live = "false";
    if (!current) report(error);
  }
}

async function start() {
  try {
    mount(await request("/board.json"));
    mountTones();
    mountAmp();
    document.getElementById("diagnostics").addEventListener("toggle", () => refreshDiagnostics());
    document.getElementById("markDropout").addEventListener("click", () => refreshDiagnostics(true));
    document.getElementById("tunerToggle").addEventListener("click", () => send("/api/tuner", {enabled: !current.tuner}));
    await Promise.all([refresh(), refreshAmp()]);
    setInterval(() => { refresh(); refreshAmp(); }, 2400);
    setInterval(() => refreshDiagnostics(), 4000);
    setInterval(refreshTuner, 250);
  } catch (error) {
    report(error);
  }
}
start();
