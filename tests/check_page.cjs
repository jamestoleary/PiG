const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.handlers = {};
    this.attrs = {};
    this.dataset = {};
    this.style = { setProperty(name, value) { this[name] = value; } };
    this.htmlFor = {};
    this.textContent = "";
  }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(name, handler) { this.handlers[name] = handler; }
}

async function run() {
  const source = process.argv[2];
  const remote = Boolean(source);
  const defs = remote
    ? await (await fetch(source + "/board.json")).json()
    : JSON.parse(fs.readFileSync(path.join(__dirname, "..", "board.json")));
  const script = remote
    ? await (await fetch(source + "/app.js")).text()
    : fs.readFileSync(path.join(__dirname, "..", "app.js"), "utf8");
  const state = {
    connected: true,
    loop: "empty",
    count_in: 0,
    bpm: 120,
    metronome: false,
    tuner: false,
    bank: 1,
    banks: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    pedals: Object.fromEntries(Object.entries(defs).map(([pedal, {controls}]) => [
      pedal, {on: false, ...Object.fromEntries(Object.entries(controls).map(([key, def]) => [key, def[4]]))},
    ])),
  };
  const ids = Object.fromEntries(["message", "connection", "pedals", "tones", "returnTone", "allOff", "recall", "save", "ampKnobs", "ampSwitch", "ampState", "diagnostics", "markDropout", "metrics", "diagnosticMessage", "dropoutMarks", "tunerToggle", "tunerPanel", "tunerNeedle", "tunerReading"].map(id => [id, new Element("div")]));
  const seen = [];
  let tapTime = 0;
  const amp = {ready: true, settings: {on: false, gain: 4, bass: 0, mid: 0, treble: 0, master: -6}};
  const context = {
    document: {
      querySelector: selector => ids[selector.slice(1)],
      getElementById: id => ids[id],
      createElement: tag => new Element(tag),
    },
    async fetch(route, options) {
      seen.push(route);
      if (route === "/api/amp") {
        if (options?.body) Object.assign(amp.settings, JSON.parse(options.body));
        return {ok: true, json: async () => amp};
      }
      if (route === "/api/bank") {
        state.bank = JSON.parse(options.body).bank;
      }
      if (route === "/api/tempo") Object.assign(state, JSON.parse(options.body));
      if (route === "/api/tuner" && options?.body) state.tuner = JSON.parse(options.body).enabled;
      if (route === "/api/loop" && options?.body) state.loop = "count-in";
      if (route === "/api/transport") {
        return {ok: true, json: async () => ({loop:"recording", count_in: 0})};
      }
      if (route.startsWith("/api/diagnostics")) {
        const sample = {cpu: 12, temperature: 52, total: 256, free: 128, power: 0, block_ms: 8, quantum: 384, dsp_percent: 10, new_errors: 2};
        return {ok: true, json: async () => ({sample, marks: []})};
      }
      if (options && route.startsWith("/api/pedal/")) {
        const name = route.split("/").at(-1);
        const settings = JSON.parse(options.body);
        for (const [key, value] of Object.entries(settings)) {
          if (key === "on") assert.equal(typeof value, "boolean");
          else {
            const [, low, high] = defs[name].controls[key];
            assert(value >= low && value <= high, name + " " + key);
          }
        }
        Object.assign(state.pedals[name], settings);
      }
      return {ok: true, json: async () => route === "/board.json" ? defs : state};
    },
    setTimeout, clearTimeout, setInterval() {},
    performance: {now: () => tapTime},
  };
  vm.runInNewContext(script, context);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(ids.message.textContent, "");
  assert.equal(ids.pedals.children.length, 9);
  const pitch = ids.pedals.children.find(card => card.attrs["aria-labelledby"] === "pitch");
  assert.equal(pitch.children[1].children[0].children.at(-1).textContent, "+12 st");
  assert.equal(ids.connection.textContent, "Scarlett connected");
  const distortion = ids.pedals.children.find(card => card.attrs["aria-labelledby"] === "distortion");
  const footswitch = distortion.children.at(-1);
  assert.equal(footswitch.disabled, false);
  assert.equal(footswitch.attrs["aria-pressed"], "false");
  footswitch.handlers.click();
  await new Promise(resolve => setImmediate(resolve));
  assert(seen.includes("/api/pedal/distortion"));
  assert.equal(footswitch.attrs["aria-pressed"], "true");
  const boardBeforeTones = structuredClone(state.pedals);
  const expected = [
    ["Kurt Cobain", ["chorus"]],
    ["Liam Gallagher / Oasis", ["overdrive", "delay"]],
    ["Eddie Vedder", ["overdrive", "delay"]],
    ["Eddie Van Halen", ["distortion", "phaser", "delay"]],
    ["Slash", ["distortion", "delay"]],
  ];
  for (const [index, [name, enabled]] of expected.entries()) {
    const option = ids.tones.children.find(item => item.textContent.startsWith(name + " · "));
    assert(option, name);
    ids.tones.value = option.value;
    ids.tones.handlers.change();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(ids.tones.value, String(index), ids.message.textContent);
    assert.deepEqual(Object.keys(state.pedals).filter(key => state.pedals[key].on), enabled);
  }
  ids.returnTone.handlers.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(state.pedals, boardBeforeTones);
  assert(!seen.includes("/api/loop"));
  assert.equal(ids.ampKnobs.children.length, 5);
  assert.equal(ids.ampSwitch.attrs["aria-pressed"], "false");
  ids.ampSwitch.handlers.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(ids.ampSwitch.attrs["aria-pressed"], "true");
  assert.equal(ids.ampState.textContent, "Amp on");
  const looper = ids.pedals.children.find(card => card.attrs["aria-labelledby"] === "looper");
  const banks = looper.children.at(-1).children;
  assert.equal(banks.length, 10);
  banks[1].handlers.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(banks[1].attrs["aria-pressed"], "true");
  const tempo = looper.children.find(element => element.className === "metronome").children;
  tempo[0].handlers.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(tempo[0].attrs["aria-pressed"], "true");
  const bpm = tempo[2].children[0];
  bpm.value = "98";
  bpm.handlers.change();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(state.bpm, 98);
  tempo[1].handlers.click();
  tapTime += 500;
  tempo[1].handlers.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(state.bpm, 120);
  const record = looper.children.find(element => element.className === "stomp");
  record.handlers.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(record.attrs["aria-label"], "Cancel count-in");
  await new Promise(resolve => setTimeout(resolve, 150));
  assert.equal(record.attrs["aria-label"], "Play loop");
  ids.tunerToggle.handlers.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(ids.tunerPanel.hidden, false);
  const reading = (midi, cents) => ({frequency: 440 * 2 ** ((midi - 69 + cents / 100) / 12), cents});
  const show = context.showTuning;
  const needle = ids.tunerNeedle;
  show(reading(69, 18), 1000);
  assert.equal(needle.style.left, "68%");
  show(reading(69, 8), 1250);
  assert(parseFloat(needle.style.left) > 58 && parseFloat(needle.style.left) < 68);
  show(null, 1500);
  assert.equal(needle.hidden, false);
  show(null, 2000);
  assert.equal(needle.hidden, true);
  show(reading(69, 49), 2250);
  show(reading(70, -49), 2500);
  assert.match(ids.tunerReading.textContent, /^A4 ·/);
  show(reading(40, 0), 2750);
  assert.match(ids.tunerReading.textContent, /^A4 ·/);
  show(reading(40, 0), 3000);
  assert.match(ids.tunerReading.textContent, /^E2 · In tune/);
  assert.equal(needle.style.left, "50%");
  assert.equal(needle.dataset.inTune, "true");
  ids.diagnostics.open = true;
  ids.diagnostics.handlers.toggle();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(ids.metrics.children[0].children[0].textContent, "SD space free");
  ids.markDropout.handlers.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(ids.diagnosticMessage.textContent, "Dropout marked.");
  console.log("Dashboard controls passed, including count-in, tap tempo, manual BPM, and tuner.");
}
run().catch(error => { console.error(error); process.exitCode = 1; });
