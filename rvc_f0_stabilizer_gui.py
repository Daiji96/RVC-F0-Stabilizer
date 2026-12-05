# -*- coding: utf-8 -*-
"""
RVC F0 Stabilizer (real-time)

Input : a recording device (microphone, virtual cable recording side, etc.)
Output: a playback device (virtual audio interface, speaker, headphone, etc.)

The processed signal is intended to be captured by RVC (or another app) as its
recording input.  Example routing:

    microphone -> [this app Input] -> DSP -> [this app Output = Cable Input]
    RVC Input = Cable Output

The DSP estimates F0, smooths/stabilizes it, and applies a pitch-period comb
filter so the harmonic structure stays aligned with the stabilized pitch.

Dependencies: sounddevice, numpy, scipy, librosa
"""

import json
import math
import os
import sys
import tempfile
import threading
from collections import deque
from pathlib import Path

# Keep numba's on-disk cache outside the application/distribution folder.
# This avoids embedding machine-specific paths in the packaged files.
os.environ.setdefault(
    "NUMBA_CACHE_DIR",
    str(Path(tempfile.gettempdir()) / "rvc_f0_stabilizer_numba_cache"),
)

import numpy as np
import sounddevice as sd
import tkinter as tk
from tkinter import ttk, messagebox
from scipy.signal import butter, sosfilt

try:
    import librosa
except Exception:  # missing dependency is reported by main()
    librosa = None


APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"

SAMPLE_RATES = {
    "48000 (48 kHz)": 48000,
    "44100 (44.1 kHz)": 44100,
    "40000 (40 kHz)": 40000,
}
BLOCK_SIZES = ["128", "256", "512", "1024"]
ANALYSIS_LENGTHS = ["1024", "2048", "4096"]
FRAME_LENGTHS = ["512", "1024", "2048"]
PITCH_METHODS = ["pyin", "yin"]


def load_config():
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(cfg):
    try:
        CONFIG_PATH.write_text(
            json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    except Exception:
        pass


class F0Processor:
    """Band-pass, F0 estimation + smoothing, and pitch-period comb filter."""

    def __init__(
        self,
        sr,
        analysis_length,
        frame_length,
        pitch_method,
        smooth=5,
        snap=False,
        comb_depth=0.5,
        gain=1.0,
        band_low=60.0,
        band_high=8000.0,
        fmin=60.0,
        fmax=1200.0,
    ):
        self.sr = int(sr)
        self.frame_length = int(frame_length)
        self.pitch_method = pitch_method
        self.smooth = max(1, int(smooth))
        self.snap = bool(snap)
        self.comb_depth = float(comb_depth)
        self.gain = float(gain)
        self.fmin = float(fmin)
        self.fmax = float(fmax)

        # librosa wants at least two periods of fmin inside the analysis frame.
        # Use a long enough internal frame even if the UI value is smaller.
        self.est_frame = max(
            self.frame_length,
            int(math.ceil(2.0 * self.sr / self.fmin)) + 2,
        )
        self.analysis_length = max(int(analysis_length), self.est_frame)

        high = min(band_high, self.sr / 2.0 - 100.0)
        low = max(10.0, band_low)
        if high <= low:
            high = low + 100.0
        self.sos = butter(4, [low, high], btype="bandpass", fs=self.sr, output="sos")
        self.zi = np.zeros((self.sos.shape[0], 2), dtype=np.float64)

        self.audio = np.zeros(0, dtype=np.float64)
        self.tail = np.zeros(0, dtype=np.float64)
        self.f0_hist = deque(maxlen=self.smooth)
        self.period = 0.0
        self.since_update = 0
        self.update_every = max(self.est_frame, int(self.sr * 0.05))
        self.max_delay = int(self.sr / self.fmin) + 4

    def _snap_f0(self, f0):
        if f0 <= 0:
            return f0
        n = round(12.0 * math.log2(f0 / 440.0))
        return 440.0 * (2.0 ** (n / 12.0))

    def _estimate_f0(self):
        if librosa is None:
            return None
        if self.audio.size < self.est_frame:
            return None
        y = self.audio.astype(np.float32)
        try:
            if self.pitch_method == "pyin":
                f0, voiced, _ = librosa.pyin(
                    y,
                    fmin=self.fmin,
                    fmax=self.fmax,
                    sr=self.sr,
                    frame_length=self.est_frame,
                )
                vals = f0[np.isfinite(f0) & voiced]
            else:
                f0 = librosa.yin(
                    y,
                    fmin=self.fmin,
                    fmax=self.fmax,
                    sr=self.sr,
                    frame_length=self.est_frame,
                )
                vals = f0[np.isfinite(f0) & (f0 > 0)]
        except Exception:
            return None
        if vals.size == 0:
            return None
        return float(np.median(vals))

    def _update_target(self):
        if not self.f0_hist:
            return
        f0 = float(np.median(self.f0_hist))
        if self.snap:
            f0 = self._snap_f0(f0)
        f0 = min(self.fmax, max(self.fmin, f0))
        self.period = self.sr / f0

    def warm_up(self):
        """Compile the pitch estimator before the stream starts.

        numba compiles librosa's pitch functions on the first call.  Doing that
        here avoids a multi-second stall inside the real-time audio callback.
        """
        if librosa is None:
            return
        test = (
            0.1
            * np.sin(2.0 * np.pi * 200.0 * np.arange(self.est_frame) / self.sr)
        ).astype(np.float64)
        self.audio = test
        try:
            self._estimate_f0()
        except Exception:
            pass
        self.audio = np.zeros(0, dtype=np.float64)

    def process(self, block):
        x = np.asarray(block, dtype=np.float64).copy()
        if x.size == 0:
            return x

        # Remove DC/rumble and limit the band to the voice range.
        x, self.zi = sosfilt(self.sos, x, zi=self.zi)

        self.audio = np.concatenate((self.audio, x))
        if self.audio.size > self.analysis_length:
            self.audio = self.audio[-self.analysis_length:]

        self.since_update += x.size
        if self.since_update >= self.update_every and self.audio.size >= self.est_frame:
            self.since_update = 0
            f0 = self._estimate_f0()
            if f0 is not None and f0 > 0:
                self.f0_hist.append(f0)
                self._update_target()

        y = x
        if self.period > 0 and self.tail.size > 0:
            full = np.concatenate((self.tail, x))
            start = self.tail.size
            n = np.arange(start, start + x.size, dtype=np.float64)
            idx = n - self.period
            i0 = np.floor(idx).astype(np.int64)
            i1 = i0 + 1
            ok = (i0 >= 0) & (i1 < full.size)
            if np.any(ok):
                frac = idx - i0
                delayed = np.zeros_like(x)
                delayed[ok] = (
                    full[i0[ok]] * (1.0 - frac[ok]) + full[i1[ok]] * frac[ok]
                )
                y = (x + self.comb_depth * delayed) / (1.0 + self.comb_depth)

        # Keep filtered history for the fractional delay of the next block.
        full = np.concatenate((self.tail, x))
        keep = min(full.size, self.max_delay + 2)
        self.tail = full[-keep:].copy() if keep > 0 else np.zeros(0, dtype=np.float64)

        y = y * self.gain
        return np.clip(y, -1.0, 1.0)


class App:
    def __init__(self, root):
        self.root = root
        self.stream = None
        self.processor = None
        self.running = False
        self.level = 0.0
        self.status_text = ""
        self.lock = threading.Lock()

        self.input_map = {}
        self.output_map = {}
        self.config = load_config()

        self._build_ui()
        self.refresh_devices()
        self._apply_config()

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self._poll)

    # ---------------------------------------------------------------- UI ----
    def _build_ui(self):
        root = self.root
        root.title("RVC F0 Stabilizer")
        root.geometry("840x720")
        root.columnconfigure(0, weight=1)

        title = ttk.Label(
            root, text="RVC F0 Stabilizer", font=("Segoe UI", 15, "bold")
        )
        title.grid(row=0, column=0, sticky="w", padx=12, pady=(10, 2))

        subtitle = ttk.Label(
            root,
            text="マイク入力 → 音声処理 → 任意の再生デバイスへ出力",
        )
        subtitle.grid(row=1, column=0, sticky="w", padx=12, pady=(0, 6))

        dev_frame = ttk.LabelFrame(root, text="デバイス")
        dev_frame.grid(row=2, column=0, sticky="ew", padx=12, pady=6)
        dev_frame.columnconfigure(1, weight=1)

        ttk.Label(dev_frame, text="Input（録音側 / マイク）").grid(
            row=0, column=0, sticky="w", padx=8, pady=6
        )
        self.input_combo = ttk.Combobox(
            dev_frame, state="readonly", width=60
        )
        self.input_combo.grid(row=0, column=1, sticky="ew", padx=8, pady=6)

        ttk.Label(dev_frame, text="Output（再生側 / 仮想IF・スピーカー）").grid(
            row=1, column=0, sticky="w", padx=8, pady=6
        )
        self.output_combo = ttk.Combobox(
            dev_frame, state="readonly", width=60
        )
        self.output_combo.grid(row=1, column=1, sticky="ew", padx=8, pady=6)

        self.refresh_btn = ttk.Button(
            dev_frame, text="デバイスを更新", command=self.refresh_devices
        )
        self.refresh_btn.grid(row=2, column=1, sticky="e", padx=8, pady=(0, 8))

        audio_frame = ttk.LabelFrame(root, text="オーディオ設定")
        audio_frame.grid(row=3, column=0, sticky="ew", padx=12, pady=6)
        audio_frame.columnconfigure(1, weight=1)
        audio_frame.columnconfigure(3, weight=1)

        ttk.Label(audio_frame, text="サンプルレート").grid(
            row=0, column=0, sticky="w", padx=8, pady=6
        )
        self.sr_combo = ttk.Combobox(
            audio_frame, state="readonly", values=list(SAMPLE_RATES.keys())
        )
        self.sr_combo.grid(row=0, column=1, sticky="ew", padx=8, pady=6)

        ttk.Label(audio_frame, text="ブロックサイズ").grid(
            row=0, column=2, sticky="w", padx=8, pady=6
        )
        self.block_combo = ttk.Combobox(
            audio_frame, state="readonly", values=BLOCK_SIZES
        )
        self.block_combo.grid(row=0, column=3, sticky="ew", padx=8, pady=6)

        dsp_frame = ttk.LabelFrame(root, text="音声処理 (DSP)")
        dsp_frame.grid(row=4, column=0, sticky="ew", padx=12, pady=6)
        for c in (1, 3, 5):
            dsp_frame.columnconfigure(c, weight=1)

        ttk.Label(dsp_frame, text="解析長").grid(
            row=0, column=0, sticky="w", padx=8, pady=6
        )
        self.analysis_combo = ttk.Combobox(
            dsp_frame, state="readonly", values=ANALYSIS_LENGTHS, width=10
        )
        self.analysis_combo.grid(row=0, column=1, sticky="ew", padx=8, pady=6)

        ttk.Label(dsp_frame, text="フレーム長").grid(
            row=0, column=2, sticky="w", padx=8, pady=6
        )
        self.frame_combo = ttk.Combobox(
            dsp_frame, state="readonly", values=FRAME_LENGTHS, width=10
        )
        self.frame_combo.grid(row=0, column=3, sticky="ew", padx=8, pady=6)

        ttk.Label(dsp_frame, text="ピッチ推定").grid(
            row=0, column=4, sticky="w", padx=8, pady=6
        )
        self.method_combo = ttk.Combobox(
            dsp_frame, state="readonly", values=PITCH_METHODS, width=10
        )
        self.method_combo.grid(row=0, column=5, sticky="ew", padx=8, pady=6)

        ttk.Label(dsp_frame, text="F0平滑化（フレーム数）").grid(
            row=1, column=0, sticky="w", padx=8, pady=6
        )
        self.smooth_var = tk.StringVar(value="5")
        self.smooth_spin = ttk.Spinbox(
            dsp_frame, from_=1, to=15, textvariable=self.smooth_var, width=8
        )
        self.smooth_spin.grid(row=1, column=1, sticky="w", padx=8, pady=6)

        self.snap_var = tk.BooleanVar(value=False)
        self.snap_check = ttk.Checkbutton(
            dsp_frame, text="F0を半音に固定", variable=self.snap_var
        )
        self.snap_check.grid(row=1, column=2, columnspan=2, sticky="w", padx=8, pady=6)

        ttk.Label(dsp_frame, text="コムフィルタ深度").grid(
            row=2, column=0, sticky="w", padx=8, pady=6
        )
        self.depth_value_label = ttk.Label(dsp_frame, text="0.50", width=5)
        self.depth_scale = tk.Scale(
            dsp_frame,
            from_=0.0,
            to=1.0,
            resolution=0.05,
            orient="horizontal",
            showvalue=False,
            command=self._on_depth,
        )
        self.depth_scale.grid(row=2, column=1, columnspan=2, sticky="ew", padx=8, pady=6)
        self.depth_value_label.grid(row=2, column=3, sticky="w", padx=4, pady=6)

        ttk.Label(dsp_frame, text="出力ゲイン").grid(
            row=3, column=0, sticky="w", padx=8, pady=6
        )
        self.gain_value_label = ttk.Label(dsp_frame, text="1.00", width=5)
        self.gain_scale = tk.Scale(
            dsp_frame,
            from_=0.1,
            to=3.0,
            resolution=0.1,
            orient="horizontal",
            showvalue=False,
            command=self._on_gain,
        )
        self.gain_scale.grid(row=3, column=1, columnspan=2, sticky="ew", padx=8, pady=6)
        self.gain_value_label.grid(row=3, column=3, sticky="w", padx=4, pady=6)

        control_frame = ttk.LabelFrame(root, text="操作")
        control_frame.grid(row=5, column=0, sticky="ew", padx=12, pady=6)
        control_frame.columnconfigure(3, weight=1)

        self.start_btn = ttk.Button(
            control_frame, text="開始", command=self.start
        )
        self.start_btn.grid(row=0, column=0, padx=8, pady=8)

        self.stop_btn = ttk.Button(
            control_frame, text="停止", command=self.stop, state="disabled"
        )
        self.stop_btn.grid(row=0, column=1, padx=8, pady=8)

        ttk.Label(control_frame, text="レベル").grid(
            row=0, column=2, sticky="w", padx=(8, 2)
        )
        self.meter = ttk.Progressbar(
            control_frame, maximum=100.0, length=180, mode="determinate"
        )
        self.meter.grid(row=0, column=3, sticky="ew", padx=8, pady=8)

        self.status_var = tk.StringVar(value="停止")
        self.status_label = ttk.Label(
            control_frame, textvariable=self.status_var, anchor="e"
        )
        self.status_label.grid(row=1, column=0, columnspan=4, sticky="ew", padx=8, pady=(0, 8))

        hint = ttk.Label(
            root,
            text=(
                "ルーティング例: ここで仮想ケーブルの再生側 (例: Cable Input) を Output に選び、"
                "RVC 側ではケーブルの録音側 (例: Cable Output) を Input に選びます。\n"
                "物理スピーカーを Output にすると、その音を RVC の入力としては直接読めません。"
                "（WASAPI Loopback / ステレオミキサ等が必要）"
            ),
            wraplength=800,
            justify="left",
            foreground="#555555",
        )
        hint.grid(row=6, column=0, sticky="ew", padx=12, pady=(4, 10))

        self.setting_widgets = [
            self.input_combo,
            self.output_combo,
            self.refresh_btn,
            self.sr_combo,
            self.block_combo,
            self.analysis_combo,
            self.frame_combo,
            self.method_combo,
            self.smooth_spin,
            self.snap_check,
            self.depth_scale,
            self.gain_scale,
        ]

    def _on_depth(self, value):
        self.depth_value_label.config(text=f"{float(value):.2f}")

    def _on_gain(self, value):
        self.gain_value_label.config(text=f"{float(value):.2f}")

    def _set_settings_enabled(self, enabled):
        for widget in self.setting_widgets:
            if isinstance(widget, ttk.Combobox):
                widget.config(state="readonly" if enabled else "disabled")
            else:
                widget.config(state="normal" if enabled else "disabled")

    # ----------------------------------------------------------- Devices ----
    def _device_label(self, index, device, kind):
        host = sd.query_hostapis(device["hostapi"])["name"]
        if kind == "input":
            channels = device["max_input_channels"]
            side = "in"
        else:
            channels = device["max_output_channels"]
            side = "out"
        return f"{index}: {device['name']}  [{host}, {side} {channels}ch]"

    def _current_device(self, combo, mapping):
        label = combo.get()
        if label in mapping:
            index, name = mapping[label]
            return name, index
        return None, None

    def refresh_devices(self):
        try:
            devices = sd.query_devices()
        except Exception as exc:
            messagebox.showerror(
                "デバイスエラー", f"オーディオデバイスを取得できません:\n{exc}"
            )
            return

        prev_in_name, prev_in_index = self._current_device(
            self.input_combo, self.input_map
        )
        prev_out_name, prev_out_index = self._current_device(
            self.output_combo, self.output_map
        )

        self.input_map = {}
        self.output_map = {}
        input_labels = []
        output_labels = []

        for index, device in enumerate(devices):
            if device["max_input_channels"] > 0:
                label = self._device_label(index, device, "input")
                input_labels.append(label)
                self.input_map[label] = (index, device["name"])
            if device["max_output_channels"] > 0:
                label = self._device_label(index, device, "output")
                output_labels.append(label)
                self.output_map[label] = (index, device["name"])

        self.input_combo["values"] = input_labels
        self.output_combo["values"] = output_labels

        self._select_device(
            self.input_combo, self.input_map, prev_in_name, prev_in_index
        )
        self._select_device(
            self.output_combo, self.output_map, prev_out_name, prev_out_index
        )

    def _select_device(self, combo, mapping, name, index):
        labels = list(mapping.keys())
        if not labels:
            combo.set("")
            return
        if name:
            candidates = [label for label in labels if mapping[label][1] == name]
            if index is not None:
                exact = [label for label in candidates if mapping[label][0] == index]
                if exact:
                    candidates = exact
            if candidates:
                combo.set(candidates[0])
                return
        combo.current(0)

    def _apply_config(self):
        cfg = self.config
        self._select_device(
            self.input_combo,
            self.input_map,
            cfg.get("input_device_name"),
            cfg.get("input_device_index"),
        )
        self._select_device(
            self.output_combo,
            self.output_map,
            cfg.get("output_device_name"),
            cfg.get("output_device_index"),
        )

        sr = int(cfg.get("sample_rate", 48000))
        sr_label = next(
            (label for label, value in SAMPLE_RATES.items() if value == sr),
            "48000 (48 kHz)",
        )
        self.sr_combo.set(sr_label)

        block = str(cfg.get("block_size", 256))
        self.block_combo.set(block if block in BLOCK_SIZES else BLOCK_SIZES[1])

        analysis = str(cfg.get("analysis_length", 2048))
        self.analysis_combo.set(
            analysis if analysis in ANALYSIS_LENGTHS else ANALYSIS_LENGTHS[1]
        )

        frame = str(cfg.get("frame_length", 1024))
        self.frame_combo.set(
            frame if frame in FRAME_LENGTHS else FRAME_LENGTHS[1]
        )

        method = cfg.get("pitch_method", "yin")
        self.method_combo.set(method if method in PITCH_METHODS else "yin")

        self.smooth_var.set(str(cfg.get("smooth", 5)))
        self.snap_var.set(bool(cfg.get("snap", False)))

        self.depth_scale.set(float(cfg.get("comb_depth", 0.5)))
        self.gain_scale.set(float(cfg.get("gain", 1.0)))
        self._on_depth(self.depth_scale.get())
        self._on_gain(self.gain_scale.get())

    def _config_dict(self):
        input_label = self.input_combo.get()
        output_label = self.output_combo.get()
        input_index, input_name = self.input_map.get(input_label, (None, None))
        output_index, output_name = self.output_map.get(output_label, (None, None))

        try:
            block = int(self.block_combo.get())
        except ValueError:
            block = 256
        try:
            analysis = int(self.analysis_combo.get())
        except ValueError:
            analysis = 2048
        try:
            frame = int(self.frame_combo.get())
        except ValueError:
            frame = 1024
        try:
            smooth = int(self.smooth_var.get())
        except ValueError:
            smooth = 5

        return {
            "input_device_name": input_name,
            "input_device_index": input_index,
            "output_device_name": output_name,
            "output_device_index": output_index,
            "sample_rate": SAMPLE_RATES.get(self.sr_combo.get(), 48000),
            "block_size": block,
            "analysis_length": analysis,
            "frame_length": frame,
            "pitch_method": self.method_combo.get() or "yin",
            "smooth": smooth,
            "snap": bool(self.snap_var.get()),
            "comb_depth": round(float(self.depth_scale.get()), 2),
            "gain": round(float(self.gain_scale.get()), 2),
        }

    def _save_config(self):
        save_config(self._config_dict())

    # ------------------------------------------------------------- Audio ----
    def _callback(self, indata, outdata, frames, time_info, status):
        if status:
            with self.lock:
                self.status_text = str(status)

        processor = self.processor
        if processor is None:
            outdata.fill(0.0)
            return

        try:
            x = indata[:, 0]
            y = processor.process(x)

            with self.lock:
                self.level = float(np.sqrt(np.mean(y * y))) if y.size else 0.0

            out = y.astype(np.float32)
            if outdata.shape[1] == 1:
                outdata[:, 0] = out
            else:
                outdata[:] = out[:, None]
        except Exception as exc:
            with self.lock:
                self.status_text = f"処理エラー: {exc}"
            outdata.fill(0.0)

    def _close_stream(self):
        if self.stream is not None:
            try:
                self.stream.stop()
            except Exception:
                pass
            try:
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    def start(self):
        if self.running:
            return

        input_label = self.input_combo.get()
        output_label = self.output_combo.get()
        if input_label not in self.input_map or output_label not in self.output_map:
            messagebox.showwarning(
                "デバイス未選択", "Input と Output の両方を選択してください。"
            )
            return

        input_index, _ = self.input_map[input_label]
        output_index, _ = self.output_map[output_label]

        sr = SAMPLE_RATES.get(self.sr_combo.get())
        if sr is None:
            messagebox.showerror("設定エラー", "サンプルレートが不正です。")
            return

        try:
            block = int(self.block_combo.get())
            analysis = int(self.analysis_combo.get())
            frame = int(self.frame_combo.get())
            smooth = int(self.smooth_var.get())
        except ValueError:
            messagebox.showerror("設定エラー", "数値設定が不正です。")
            return

        processor = F0Processor(
            sr=sr,
            analysis_length=analysis,
            frame_length=frame,
            pitch_method=self.method_combo.get(),
            smooth=smooth,
            snap=bool(self.snap_var.get()),
            comb_depth=float(self.depth_scale.get()),
            gain=float(self.gain_scale.get()),
        )
        self.processor = processor
        self.status_text = ""
        self.status_var.set("開始中...")

        # Compile the pitch estimator before real-time audio starts.
        processor.warm_up()

        stream = None
        last_error = None
        for channels in ((1, 1), (2, 2), (1, 2), (2, 1)):
            try:
                stream = sd.Stream(
                    device=(input_index, output_index),
                    samplerate=sr,
                    blocksize=block,
                    channels=channels,
                    dtype="float32",
                    callback=self._callback,
                )
                stream.start()
                break
            except Exception as exc:
                last_error = exc
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
                    stream = None

        if stream is None:
            self.processor = None
            self.status_var.set("停止")
            messagebox.showerror(
                "オーディオエラー",
                "オーディオストリームを開けませんでした。\n"
                "デバイスが他のアプリで使用中か、チャンネル設定が合わない可能性があります。\n\n"
                f"{last_error}",
            )
            return

        self.stream = stream
        self.running = True
        self.status_var.set("実行中")
        self.start_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self._set_settings_enabled(False)
        self._save_config()

    def stop(self):
        self._close_stream()
        self.processor = None
        self.running = False
        self.status_var.set("停止")
        self.start_btn.config(state="normal")
        self.stop_btn.config(state="disabled")
        self._set_settings_enabled(True)

    def _poll(self):
        with self.lock:
            level = self.level
            text = self.status_text

        self.meter["value"] = min(100.0, level * 400.0)

        base = "実行中" if self.running else "停止"
        if text:
            base = f"{base} | {text}"
        self.status_var.set(base)

        self.root.after(100, self._poll)

    def on_close(self):
        self.stop()
        self._save_config()
        self.root.destroy()


def main():
    if "--selftest" in sys.argv:
        if librosa is None:
            return 2
        try:
            processor = F0Processor(
                48000, 2048, 1024, "yin", smooth=5, snap=False,
                comb_depth=0.5, gain=1.0,
            )
            processor.warm_up()
            for i in range(20):
                block = 0.3 * np.sin(
                    2.0 * np.pi * 200.0
                    * np.arange(i * 256, (i + 1) * 256) / 48000.0
                )
                processor.process(block)
            return 0 if processor.period > 0 else 1
        except Exception:
            return 1

    if librosa is None:
        messagebox.showerror(
            "依存ライブラリ不足",
            "librosa が見つかりません。\n"
            "run_app.bat を実行して依存パッケージをインストールしてください。",
        )
        return

    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
