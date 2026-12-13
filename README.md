# PiG Pedalboard

PiG runs a guitar pedalboard and browser dashboard on a Raspberry Pi 3 Model B. The Scarlett Solo supplies instrument input and headphone output. PipeWire processes the guitar locally while the browser changes settings.

## Play PiG

- Plug the guitar into the Scarlett instrument input, select INST, and plug headphones into the Scarlett. Turn Direct Monitor off to hear the processed signal.
- Artist Tones loads a pedal recipe. **Return to my board** restores the controls from before the audition.
- The **British Crunch** head adds a modeled amp and cabinet. Adjust **Master** to compare amp on and bypass at similar loudness. Its starting level was set with a reference signal.
- The pedal cards follow signal order. The optional amplifier runs in the same PipeWire graph and processes the board output, so you can compare amp settings on a recorded phrase without routing it through another audio stream.
- **Octave / Pitch** offers five intervals above and below the played note, from two semitones to two octaves. Use **Mix** to blend the shifted voice with the guitar. The shifted voice uses short delay windows. The bypass and unison paths pass the guitar through directly.
- On an empty loop bank, **Record** plays four count-in clicks and starts recording on the next beat. Enter a whole-number tempo from 40 to 240 BPM or use **Tap tempo**. **Metronome** turns the ongoing click on or off. The click is heard in the monitor output and stays out of the recorded loop.
- Stop a loop before switching banks. The round switch cycles through record, play, and overdub. Completing a recording or stopping saves the bank. **Save** also saves explicitly. Each bank holds up to 30 seconds.
- Open **Tuner** and play one string at a time. It reads the guitar before the effects and shows the closest note and cents flat or sharp, using A4 = 440 Hz.
- Open **Diagnostics** for free SD space, temperature, CPU usage, playback errors, power flags, and the PipeWire block duration. Block duration is one processing interval. It differs from measured guitar-to-headphone latency. **Mark dropout** saves a snapshot alongside the time you heard a glitch.

## Connect the dashboard

On your computer, open a private SSH forward using the username and hostname you set on the Pi.

```sh
ssh -N -L 127.0.0.1:8765:127.0.0.1:8765 admin@PiG.local
```

Open [the dashboard](http://127.0.0.1:8765/) and leave the SSH connection running. The web server listens on PiG's loopback interface. At startup it can show **Waiting for Scarlett** while the hardware is unavailable.

On PiG installations with the local-network HTTP proxy enabled, open [pig.local](http://pig.local/) from the same network.

## Edit the code

| File | What it controls |
| --- | --- |
| [dsp/pig_stage.c](dsp/pig_stage.c) | Octave and pitch, distortion, phaser, chorus, tremolo, digital delay, and the looper |
| [make_graph.py](make_graph.py) | PipeWire signal order, processing block size, and connections, including overdrive and flanger |
| [amp/pig_amp.c](amp/pig_amp.c) and [amp/make_amp.py](amp/make_amp.py) | British-style preamp and generated cabinet response |
| [board.json](board.json) | Pedal names, control ranges, defaults, and colours |
| [app.js](app.js) | Artist tone recipes, knobs, footswitches, banks, and diagnostics UI |
| [dashboard.py](dashboard.py) | HTTP routes and live controls |
| [loop_store.py](loop_store.py) | Saved banks and shared audio buffers |
| [tuner.py](tuner.py) | Note and cents detection from the input monitor tap |
| [diagnostics.py](diagnostics.py) | Audio, CPU, thermal, power, and storage readings |

The flanger uses the SWH LADSPA plugin packaged by Debian. The installer fetches the Debian build and LADSPA headers. The cabinet response is generated from a modeled speaker EQ.

## Install on PiG

Use 64-bit Raspberry Pi OS with PipeWire and WirePlumber. Have Python 3, GCC, and the standard Debian package tools installed. Connect the Scarlett before the first install so the script can identify the input and output.

```sh
./install.sh
```

The script creates user services and enables the dashboard at boot. If the installer reports that it needs permission to enable lingering, run the displayed command on PiG. Stop and save any active loop before reinstalling because the installer restarts the audio engine. Board presets, saved banks, and diagnostic marks are stored on PiG under the application directory.

To run the page smoke tests with Node.js:

```sh
node tests/check_page.cjs
python3 -m unittest discover -s tests -p test_tuner.py
```

The [audio probe](tests/probe.c) exercises count-in and metronome isolation, recording, playback, overdubbing, stopping, clearing, switching between two banks, and the delay timing using synthetic input.
