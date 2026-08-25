"""把旋律音符合成为音频（WAV），用于不开游戏直接试听。

每个音符按其频率、起止时间合成波形，叠加成一条音轨。
播放用 Windows 标准库 winsound，无需任何第三方库。
"""

from __future__ import annotations

import math
import wave

import numpy as np

WAVE_TYPES = ("piano", "sine", "triangle", "square")


def _note_wave(freq: float, duration: float, sr: int, wave_type: str, amp: float):
    """合成单个音符的波形。"""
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
    else:  # piano：基频 + 前几个泛音，更像拨弦/琴键
        w = (np.sin(phase)
             + 0.5 * np.sin(2.0 * phase)
             + 0.25 * np.sin(3.0 * phase)
             + 0.125 * np.sin(4.0 * phase))

    # 包络：5ms 快起音 + 指数衰减（短音清脆、长音延续）
    attack = min(0.005, duration * 0.2)
    na = int(round(attack * sr))
    env = np.ones(n, dtype=np.float32)
    if na > 0:
        env[:na] = np.linspace(0.0, 1.0, na)
    if n > na:
        tt = np.arange(n - na) / max(n - na, 1)
        env[na:] = np.exp(-2.5 * tt).astype(np.float32)

    return (amp * env * w).astype(np.float32)


def render(song, sr=44100, tempo=1.0, wave_type="piano", amp=0.4, chord_amp=0.28):
    """把旋律 + 和弦伴奏渲染为 float32 波形（[-1, 1]）。"""
    from .notes import KEY_TO_FREQ

    notes = song["notes"]
    chords = song.get("chords", [])
    if not notes and not chords:
        return np.zeros(int(sr * 0.5), dtype=np.float32)

    end_time = 0.0
    for n in notes:
        end_time = max(end_time, (n["start"] + n["duration"]) / tempo)
    for c in chords:
        end_time = max(end_time, (c["start"] + c["duration"]) / tempo)
    out = np.zeros(int(math.ceil((end_time + 0.2) * sr)), dtype=np.float32)

    def add(wave, start):
        idx = int(round(start * sr))
        if idx >= len(out):
            return
        end = min(len(out), idx + len(wave))
        out[idx:end] += wave[:end - idx]

    # 旋律
    for n in notes:
        wave = _note_wave(n["freq"], n["duration"] / tempo, sr, wave_type, amp)
        add(wave, n["start"] / tempo)

    # 和弦伴奏：各音略微错开 25ms，模拟手弹的滚奏
    for c in chords:
        start = c["start"] / tempo
        dur = c["duration"] / tempo
        for j, key in enumerate(c.get("keys", [])):
            freq = KEY_TO_FREQ.get(key)
            if freq is None:
                continue
            s = start + j * 0.025
            d = max(0.05, dur - j * 0.025)
            wave = _note_wave(freq, d, sr, wave_type, chord_amp)
            add(wave, s)

    peak = float(np.max(np.abs(out))) if out.size else 0.0
    if peak > 1e-6:
        out = out / peak * 0.9
    return out


def write_wav(path: str, x, sr: int):
    """把 float32 波形写入 16-bit 单声道 WAV。"""
    y = np.clip(x, -1.0, 1.0)
    y = (y * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(y.tobytes())


def play_wav(path: str):
    """用 Windows winsound 播放 WAV（同步，Ctrl+C 可中断）。"""
    import winsound
    winsound.PlaySound(path, winsound.SND_FILENAME)
