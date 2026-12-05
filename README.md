# RVC F0 Stabilizer

English | [日本語](README.ja.md)

Real-time voice processing before RVC.

- **Input**: the recording device selected in the dropdown (microphone or a virtual device's recording side).
- **Output**: the playback device selected in the dropdown. This is where the app writes its processed audio — it is not necessarily a speaker you listen to.
- The app does not need to know VB-Cable, YAMAHA, BlackHole, etc. It simply lists all devices that can record and all devices that can play.

## Why use this app

RVC extracts F0 from the audio it receives. For male voices with low F0, a short analysis frame and noisy input can cause unstable or incorrect F0 detection (octave jumps, voiced/unvoiced mistakes). That instability can produce hoarse or garbled artifacts often called "gabi voice".

This app conditions the microphone signal before RVC:

- F0 estimates are smoothed with a median over recent frames.
- The internal analysis frame is long enough to cover at least two periods of 60 Hz, which helps low male voices.
- A pitch-period comb filter reinforces the stabilized period so the harmonic structure is clearer to RVC's F0 extractor.

This can reduce F0 misdetection and make RVC's pitch tracking more stable. It is not a cure: model quality, training data, formants, clipping, noise, sample-rate mismatch, and RVC's own F0 method still matter. It does not replace RVC's F0 extraction.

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

Internal fixed values: band-pass 60 Hz - 8 kHz, F0 search range 60 - 1200 Hz,
and F0 updates about every 50 ms. The analysis frame is always at least two
periods of 60 Hz (about 1602 samples at 48 kHz), even if a smaller frame length
is selected.

## Settings

| Setting | What it does | Guidance |
|---|---|---|
| **Input** | Selects the recording device. | Use the microphone or the recording side of a virtual cable. |
| **Output** | Selects the playback device where the processed audio is written. | Use a virtual cable's playback side (e.g. `Cable Input`) to feed RVC, or a speaker/headphone to listen. |
| **Refresh devices** | Re-reads the device list. | Use after plugging or unplugging devices. The current selection is kept when possible. |
| **Sample rate** | Sets the stream sample rate. | Both Input and Output must support it. 48 kHz is safest for virtual cables; 44.1 kHz for devices that require it; 40 kHz is rarely needed. |
| **Block size** | Audio callback size in samples. | Smaller = lower latency but more CPU and more callbacks. 256 is a good default; 128 for low latency; 512/1024 for stability. |
| **Analysis length** | Length of the buffer used for F0 analysis. | Longer = more context and more stable F0; shorter = more responsive. Internally it is raised to at least two periods of 60 Hz, so the effective length may be larger than the selected value. |
| **Frame length** | `librosa` frame length for pitch estimation. | Internally raised to at least two periods of 60 Hz (about 1602 samples at 48 kHz), so small values may be increased. 2048 gives more context but is heavier. |
| **Pitch method** | Chooses `yin` or `pyin`. | `yin` is the default and lighter for real-time use. `pyin` is more stable for voiced/unvoiced decisions but heavier and can glitch at very small block sizes. |
| **F0 smoothing window** | Number of recent F0 estimates used for the median. | Larger = smoother and less jitter, but slower to follow real pitch changes. Smaller = more responsive but more jitter. Default 5. |
| **Snap F0 to semitone** | Quantizes F0 to the nearest semitone on an A440 grid. | Can stabilize pitch, but may transpose the voice by up to half a semitone. Off by default to avoid unwanted pitch changes. |
| **Comb filter depth** | How much of a one-period delayed copy is mixed into the signal. | 0 = no comb. 0.3-0.5 is a good starting range. Too high (above about 0.7) can sound nasal or metallic. The output is normalized by `1 / (1 + depth)`. |
| **Output gain** | Gain applied after processing. | Compensates for the comb normalization and keeps the level usable. 1.0 is the default; adjust to avoid clipping or silence. |
| **Start / Stop** | Opens or closes the audio stream. | Settings are locked while running. |
| **Level meter** | Shows the output RMS level. | Use it to check for clipping or a too-low signal. |
| **Status** | Shows running/stopped state and stream or processing errors. | Check it if audio stops or sounds wrong. |
| **`config.json`** | Stores the selected devices and settings. | Created next to the app on first run and loaded on the next start. |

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
