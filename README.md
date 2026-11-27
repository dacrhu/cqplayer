# CQ Player

A small cross-platform desktop app for radio amateurs to play **pre-recorded
audio** (CQ calls, canned overs, contest exchanges) out through the radio's
sound card, optionally keying PTT.

## Features

- **8 slots**, each with an editable name and a large Play button.
- Record straight from the computer's sound card, or **open an existing
  audio file** (WAV / FLAC / OGG).
- **CAT PTT** via Hamlib — a local serial connection, or over the network to
  a running `rigctld` daemon.
- **VOX mode** — no PTT keying; the app just plays the audio and the radio's
  own VOX takes care of transmit/receive switching.
- Optional **master compressor** on the output.
- **Output volume** fader and a **level meter** (shows the input signal
  normally, and the outgoing level while a slot is playing).
- Settings and recorded audio are **saved** and restored on the next start.

## Install (from source)

```sh
python -m venv .venv
. .venv/bin/activate
pip install -e .
cqplayer
```

Hamlib (`libhamlib`) and PortAudio (`libportaudio`) must be present for CAT
control and audio respectively. On Fedora: `sudo dnf install hamlib
portaudio`. On Debian/Ubuntu: `sudo apt install libhamlib4 libportaudio2`.
CAT is optional — the app runs fine without Hamlib (VOX mode still works);
PortAudio is required.

The operator runs their own `rigctld` when using network CAT — CQ Player
never starts one.

## Packaged builds

`packaging/build_appimage.sh` builds a self-contained Linux AppImage;
`packaging/cqplayer.spec` drives the Windows and macOS PyInstaller builds.
Both are wired up in `.github/workflows/`.

## Tests

```sh
pip install -e '.[dev]'
pytest
```

The suite is headless — it drives the audio callbacks directly and never
opens a real device.
