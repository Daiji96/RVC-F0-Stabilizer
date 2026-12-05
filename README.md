# RVC F0 Stabilizer

English | [日本語](README.ja.md)

Real-time voice processing before RVC.

- **Input**: the recording device selected in the dropdown (microphone or a virtual device's recording side).
- **Output**: the playback device selected in the dropdown. This is where the app writes its processed audio — it is not necessarily a speaker you listen to.
- The app does not need to know VB-Cable, YAMAHA, BlackHole, etc. It simply lists all devices that can record and all devices that can play.

## Routing

There are two common ways to use the Output.

### 1. Feed RVC (recommended)

| This app | Device to select | Meaning |
|---|---|---|
| Input | microphone | recording side |
| Output | virtual cable's playback side, e.g. `Cable Input` | the app writes the processed audio into the cable |
| RVC Input | the same cable's recording side, e.g. `Cable Output` | RVC reads the processed audio |

You do not hear this output from the speakers. That is intentional.

Device names such as `Cable Input` and `Cable Output` are named from the cable's own point of view. `Cable Input` is the cable's **playback** endpoint; from this app's point of view it is an **output** device. The word "Input" in the device name does not mean the app's Input.

### 2. Listen directly

| This app | Device to select | Meaning |
|---|---|---|
| Input | microphone | recording side |
| Output | speaker / headphone | you hear the processed voice |

A physical speaker cannot normally be read by RVC. If RVC must capture it, use WASAPI Loopback / Stereo Mix / a virtual cable.

## DSP

1. Band-pass filter (60 Hz - 8 kHz) removes rumble and DC.
2. F0 is estimated with `librosa.pyin` or `librosa.yin` every ~50 ms.
3. F0 estimates are smoothed by a median over the last N frames.
4. Optionally the F0 is snapped to the nearest semitone (A440 grid).
5. A pitch-period comb filter reinforces the stabilized pitch period, so the
   harmonic structure is aligned with the target F0.

The comb depth controls how much of the delayed (one-period) signal is mixed in.
Output gain compensates for the normalization.

## Files

```text
rvc_f0_stabilizer_gui.py   application
requirements.txt           dependencies
run_app.bat                create .venv, install missing packages, run app
build_exe.bat              create dist\RVC_F0_Stabilizer\RVC_F0_Stabilizer.exe
README.md                  English README
README.ja.md               Japanese README
LICENSE                    MIT license
```

`config.json` is created automatically next to the application on first run.

## Run

Double-click `run_app.bat`.

The first run creates `.venv` in the same folder and installs `sounddevice`,
`numpy`, `scipy`, and `librosa`. Later runs reuse the environment and only
install packages that are missing or outdated.

If Python is not installed, install Python 3.9+ and enable "Add Python to PATH".

## Build the .exe

Double-click `build_exe.bat`.

It installs PyInstaller into `.venv` and builds an `onedir` distribution:

```text
dist\RVC_F0_Stabilizer\
  RVC_F0_Stabilizer.exe
  ... runtime files ...
```

Keep the whole folder together. A one-file build would be slower to start and
more likely to be flagged by antivirus.

A built executable may exist at this path, relative to the project folder:

```text
dist\RVC_F0_Stabilizer\RVC_F0_Stabilizer.exe
```

## License

MIT License. See [LICENSE](LICENSE).

## Notes

- Select the sample rate that both the input and output devices support. 48 kHz
  is usually the safest choice for virtual cables.
- Small block sizes (128/256) reduce latency but increase CPU load.
- `yin` is the default and is much lighter for real-time use.
- `pyin` gives more stable voiced/unvoiced results but is heavier; it can cause
  occasional glitches at very small block sizes.
- If the stream cannot be opened, close other apps using the device and try a
  different sample rate or device.
