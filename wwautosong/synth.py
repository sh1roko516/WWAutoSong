"""把旋律渲染为音频（优先使用古琴样本），用于浏览器试听。"""

from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

SAMPLE_DIR = Path(__file__).parent / "assets" / "wavs"
WAVE_TYPES = ("piano", "sine", "triangle", "square")


def _read_sample(path):
    """读取 WAV 样本为 float32 (样本, 声道)，返回 (x, sr)。"""
    with wave.open(str(path), "rb") as w:
        nch = w.getnchannels()
        sw = w.getsampwidth()
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    if sw == 2:
        x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    else:
        x = np.frombuffer(raw, dtype=np.uint8).astype(np.float32) / 128.0 - 1.0
    x = x.reshape(-1, nch)
    return x, sr


_SAMPLES = None


def load_samples():
    """加载 assets/wavs 下的古琴样本：{按键}_{音名}.wav -> 按键。"""
    global _SAMPLES
    if _SAMPLES is None:
        _SAMPLES = {}
        if SAMPLE_DIR.exists():
            for p in sorted(SAMPLE_DIR.glob("*.wav")):
                key = p.stem.split("_")[0].upper()
                try:
                    _SAMPLES[key] = _read_sample(p)
                except Exception:
                    pass
    return _SAMPLES


def _note_wave(freq, duration, sr, wave_type, amp):
    """合成单个音符（无样本时的回退方案）。"""
    n = int(round(duration * sr))
    if n <= 0:
        return np.zeros(0, dtype=np.float32)
    t = np.arange(n) / sr
    phase = 2.0 * np.pi * freq * t
    if wave_type == "sine":
        w = np.sin(phase)
    elif wave_type == "triangle":
        w = 2.0 / np.pi * np.arcsin(np.sin(phase))
    elif wave_type == "square":
        w = np.sign(np.sin(phase))
    else:
        w = (np.sin(phase) + 0.5 * np.sin(2 * phase)
             + 0.25 * np.sin(3 * phase) + 0.125 * np.sin(4 * phase))
    attack = min(0.005, duration * 0.2)
    na = int(round(attack * sr))
    env = np.ones(n, dtype=np.float32)
    if na > 0:
        env[:na] = np.linspace(0.0, 1.0, na)
    if n > na:
        tt = np.arange(n - na) / max(n - na, 1)
        env[na:] = np.exp(-2.5 * tt).astype(np.float32)
    return (amp * env * w).astype(np.float32)


def render(song, sr=48000, tempo=1.0, wave_type="piano", amp=0.4, chord_amp=0.28):
    """把旋律渲染为音频：有古琴样本用样本（立体声），否则合成（单声道）。"""
    samples = load_samples()
    notes = song.get("notes", [])
    chords = song.get("chords", [])

    end_time = 0.0
    for n in notes:
        end_time = max(end_time, n["start"] / tempo + 0.3)
    for c in chords:
        end_time = max(end_time, (c["start"] + c["duration"]) / tempo)

    use_samples = bool(samples)
    nch = 1
    if use_samples:
        first = next(iter(samples.values()))
        sr = first[1]
        nch = first[0].shape[1]
    out = np.zeros((int(math.ceil((end_time + 1.0) * sr)), nch), dtype=np.float32)

    def add(buf, start):
        idx = int(round(start * sr))
        if idx >= len(out):
            return
        end = min(len(out), idx + len(buf))
        out[idx:end] += buf[:end - idx]

    if use_samples:
        for n in notes:
            key = str(n.get("key", "")).upper()
            if key in samples:
                x, ssr = samples[key]
                if ssr == sr:
                    add(x, n["start"] / tempo)
        for c in chords:
            for key in c.get("keys", []):
                key = str(key).upper()
                if key in samples:
                    x, ssr = samples[key]
                    if ssr == sr:
                        add(x, c["start"] / tempo)
    else:
        from .notes import KEY_TO_FREQ
        for n in notes:
            freq = n.get("freq") or KEY_TO_FREQ.get(str(n.get("key", "")))
            if freq:
                w = _note_wave(freq, n["duration"] / tempo, sr, wave_type, amp)
                add(w[:, None], n["start"] / tempo)

    peak = float(np.max(np.abs(out))) if out.size else 0.0
    if peak > 1e-6:
        out = out / peak * 0.9
    return out


def write_wav(path: str, x, sr: int):
    """把音频数组写入 16-bit WAV（支持单声道/立体声）。"""
    x = np.clip(x, -1.0, 1.0)
    if x.ndim == 1:
        x = x[:, None]
    y = (x * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(y.shape[1])
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(y.tobytes())


def play_wav(path: str):
    """用 Windows winsound 播放 WAV（同步，Ctrl+C 可中断）。"""
    import winsound
    winsound.PlaySound(path, winsound.SND_FILENAME)
