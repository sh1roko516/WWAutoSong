"""从音频中自动提取旋律：音高追踪 -> 量化为 3 音域 x 7 音 -> 音符序列。

算法说明
--------
1. 用 ffmpeg 把任意音频解码为单声道 16-bit PCM，再用标准库 wave 读成浮点采样。
2. 分帧（加汉宁窗），对每帧做基于 FFT 的归一化自相关来估计基频 f0
   （等价于频域自相关，比逐样本自相关快得多，属于经典的自动音高追踪）。
3. 用置信度 + 能量门控剔除无声帧，局部中值滤波去毛刺，再做八度纠错。
4. 把 f0 量化为最近的 C 大调目标音（低音 C3~B3 / 中音 C4~B4 / 高音 C5~B5），
   合并相邻同音帧，得到带起止时间的音符序列。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import wave

import numpy as np

from .notes import (
    REGISTER_KEYS,
    REGISTERS,
    freq_to_midi,
    snap_midi,
)

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"


def decode_to_wav(src: str, sr: int = 22050) -> str:
    """用 ffmpeg 把任意音频解码为单声道 16-bit PCM WAV，返回临时文件路径。"""
    fd, tmp = tempfile.mkstemp(suffix=".wav", prefix="melody_")
    os.close(fd)
    cmd = [
        FFMPEG, "-y", "-loglevel", "error",
        "-i", src, "-ac", "1", "-ar", str(sr), "-sample_fmt", "s16", tmp,
    ]
    subprocess.run(cmd, check=True)
    return tmp


def read_wav_mono(path: str):
    """读取 WAV 为单声道 float32 数组（归一化到 [-1, 1]），返回 (x, sr)。"""
    with wave.open(path, "rb") as w:
        nch = w.getnchannels()
        sw = w.getsampwidth()
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    if sw != 2:
        raise ValueError(f"需要 16-bit PCM，当前为 {sw * 8}-bit")
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if nch > 1:
        x = x.reshape(-1, nch).mean(axis=1)
    return x, sr


def bandpass(x: np.ndarray, sr: int, low: float, high: float) -> np.ndarray:
    """频域软带通：突出 [low, high] 的旋律频段，抑制低音/打击乐与高频噪声。

    用升余弦做过渡带，避免砖墙滤波的振铃。"""
    X = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1.0 / sr)
    mask = np.ones_like(freqs)

    tlo = low * 0.7
    if tlo > 0:
        band = (freqs >= tlo) & (freqs < low)
        mask[band] = 0.5 - 0.5 * np.cos(np.pi * (freqs[band] - tlo) / max(low - tlo, 1e-6))
        mask[freqs < tlo] = 0.0

    thi = min(high * 1.4, sr / 2)
    band = (freqs > high) & (freqs <= thi)
    mask[band] = 0.5 + 0.5 * np.cos(np.pi * (freqs[band] - high) / max(thi - high, 1e-6))
    mask[freqs > thi] = 0.0

    return np.fft.irfft(X * mask, n=len(x))


def _frame_f0(frame: np.ndarray, sr: int, fmin: float, fmax: float):
    """归一化自相关（FFT 法）估计单帧基频，返回 (f0, 置信度)。"""
    x = frame - frame.mean()
    n = len(x)
    nfft = 1 << (2 * n - 1).bit_length()          # >= 2n 的最小 2 的幂
    spec = np.fft.rfft(x, n=nfft)
    ac = np.fft.irfft(spec * np.conj(spec), n=nfft)[:nfft]
    energy = float(ac[0])
    if energy < 1e-8:
        return 0.0, 0.0
    ac = ac / energy

    lo = max(1, int(sr / fmax))
    hi = min(int(sr / fmin), len(ac) - 2)
    if hi <= lo:
        return 0.0, 0.0
    seg = ac[lo:hi + 1]
    k = int(np.argmax(seg))
    conf = float(seg[k])
    if 0 < k < len(seg) - 1:                      # 抛物线插值细化时延
        a, b, c = seg[k - 1], seg[k], seg[k + 1]
        denom = a - 2.0 * b + c
        if abs(denom) > 1e-12:
            delta = 0.5 * (a - c) / denom
            if -1.0 <= delta <= 1.0:
                k = k + delta
    f0 = sr / (lo + k)
    return f0, conf


def track_pitch(x, sr, fmin=260.0, fmax=1000.0, win=2048, hop=512,
                conf_thresh=0.6, smooth=5):
    """分帧追踪基频，返回 (f0, voiced)（voiced 为布尔掩码）。"""
    n = len(x)
    if n < win:
        raise ValueError("音频过短，无法提取旋律")
    nframes = (n - win) // hop + 1
    window = np.hanning(win)
    f0 = np.zeros(nframes, dtype=np.float64)
    conf = np.zeros(nframes, dtype=np.float64)
    rms = np.zeros(nframes, dtype=np.float64)

    for i in range(nframes):
        s = i * hop
        fr = x[s:s + win] * window
        rms[i] = float(np.sqrt(np.mean(fr * fr)))
        f0[i], conf[i] = _frame_f0(fr, sr, fmin, fmax)

    # 能量门限：以非静音帧的低分位作为底噪参考
    nonzero = rms[rms > 1e-6]
    rms_thresh = max(1e-4, float(np.percentile(nonzero, 15))) if nonzero.size else 1e-4
    voiced = (conf > conf_thresh) & (rms > rms_thresh)

    # 局部中值 + 八度纠错
    k = smooth // 2
    for i in range(nframes):
        lo, hi = max(0, i - k), min(nframes, i + k + 1)
        seg = f0[lo:hi][voiced[lo:hi]]
        med = float(np.median(seg)) if seg.size else 0.0
        if not voiced[i] or med <= 0.0:
            continue
        ratio = f0[i] / med
        if ratio > 1.7:
            f0[i] /= 2.0
        elif ratio < 0.6:
            f0[i] *= 2.0

    return f0, voiced


def extract_notes(x, sr, fmin=260.0, fmax=1000.0, win=2048, hop=512,
                  min_duration=0.06, conf_thresh=0.6, smooth=5):
    """从采样数组提取音符序列（列表字典）。"""
    f0, voiced = track_pitch(x, sr, fmin, fmax, win, hop, conf_thresh, smooth)
    nframes = len(f0)

    snapped_midi = np.full(nframes, -1, dtype=np.int32)
    for i in range(nframes):
        if voiced[i] and f0[i] > 0:
            snapped_midi[i] = snap_midi(freq_to_midi(f0[i]))["midi"]

    # 合并相邻同音帧
    notes = []
    i = 0
    while i < nframes:
        midi = int(snapped_midi[i])
        if midi < 0:
            i += 1
            continue
        j = i
        while j < nframes and snapped_midi[j] == midi:
            j += 1
        start = i * hop / sr
        duration = (j - i) * hop / sr
        if duration >= min_duration:
            info = snap_midi(midi)
            info["start"] = round(start, 4)
            info["duration"] = round(duration, 4)
            notes.append(info)
        i = j
    return notes


def extract_melody(audio_path, sr=22050, fmin=260.0, fmax=1000.0,
                   min_duration=0.06, conf_thresh=0.6, smooth=5):
    """完整提取流程，返回可直接 JSON 序列化的字典。"""
    wav = decode_to_wav(audio_path, sr)
    try:
        x, sr = read_wav_mono(wav)
        x = bandpass(x, sr, fmin, fmax)      # 旋律频段带通，突出主旋律
        notes = extract_notes(x, sr, fmin, fmax, min_duration=min_duration,
                              conf_thresh=conf_thresh, smooth=smooth)
        duration = round(len(x) / sr, 3)
    finally:
        try:
            os.remove(wav)
        except OSError:
            pass

    counts = {r: 0 for r in REGISTERS}
    for n in notes:
        counts[n["register"]] += 1

    return {
        "meta": {
            "source": os.path.basename(audio_path),
            "sample_rate": sr,
            "duration_seconds": duration,
            "total_notes": len(notes),
            "note_counts": counts,
            "fmin": fmin,
            "fmax": fmax,
            "min_duration": min_duration,
            "scale": "C 大调 (do re mi fa sol la si)",
        },
        "mapping": {
            "high": REGISTER_KEYS["high"],
            "mid": REGISTER_KEYS["mid"],
            "low": REGISTER_KEYS["low"],
        },
        "notes": notes,
    }
