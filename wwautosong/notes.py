"""音符与键盘按键的映射。

三个音域（低音 / 中音 / 高音），每个音域是大调音阶的 7 个音
（do re mi fa sol la si），分别映射到键盘的三排按键：

    高音  Q W E R T Y U  ->  C5 D5 E5 F5 G5 A5 B5
    中音  A S D F G H J  ->  C4 D4 E4 F4 G4 A4 B4
    低音  Z X C V B N M  ->  C3 D3 E3 F3 G3 A3 B3
"""

from __future__ import annotations

import math

NOTE_NAMES = ["C", "D", "E", "F", "G", "A", "B"]
DEGREE_OFFSETS = [0, 2, 4, 5, 7, 9, 11]   # 大调音阶各音级相对主音的半音数
DEGREE_NAMES = ["do", "re", "mi", "fa", "sol", "la", "si"]

REGISTERS = ["low", "mid", "high"]
REGISTER_LABELS = {"low": "低音", "mid": "中音", "high": "高音"}
REGISTER_KEYS = {
    "high": list("QWERTYU"),
    "mid": list("ASDFGHJ"),
    "low": list("ZXCVBNM"),
}
REGISTER_TONIC = {"low": 36, "mid": 48, "high": 60}   # C2 / C3 / C4（对齐游戏古琴音域）

A4_MIDI = 69
A4_FREQ = 440.0

# 固定音符块长度（秒）：古琴等弹拨类乐器按键时长与音符时长无关，统一用一个固定块。
NOTE_LEN = 0.2


def midi_to_freq(midi: float) -> float:
    return A4_FREQ * (2.0 ** ((midi - A4_MIDI) / 12.0))


def freq_to_midi(freq: float) -> float:
    return A4_MIDI + 12.0 * math.log2(freq / A4_FREQ)


# 预建 21 个目标音的完整信息
TARGET_NOTES: list[dict] = []
for _reg in REGISTERS:
    _tonic = REGISTER_TONIC[_reg]
    for _deg, _off in enumerate(DEGREE_OFFSETS):
        _midi = _tonic + _off
        _octave = _midi // 12 - 1
        TARGET_NOTES.append({
            "register": _reg,
            "register_label": REGISTER_LABELS[_reg],
            "degree": _deg + 1,                    # 音级 1~7
            "degree_name": DEGREE_NAMES[_deg],     # 唱名
            "midi": _midi,
            "note": f"{NOTE_NAMES[_deg]}{_octave}",
            "freq": round(midi_to_freq(_midi), 3),
            "key": REGISTER_KEYS[_reg][_deg],
        })


def snap_midi(midi: float) -> dict | None:
    """把任意音高（MIDI 值）吸附到最近的 21 个目标音之一，返回其完整信息。"""
    if midi is None:
        return None
    idx = min(range(len(TARGET_NOTES)),
              key=lambda i: abs(TARGET_NOTES[i]["midi"] - midi))
    return dict(TARGET_NOTES[idx])


def note_key(register: str, degree: int) -> str:
    """由音域（low/mid/high）与音级（1~7）得到对应按键。"""
    return REGISTER_KEYS[register][degree - 1]


KEY_TO_FREQ = {n["key"]: n["freq"] for n in TARGET_NOTES}
KEY_TO_NOTE = {n["key"]: n["note"] for n in TARGET_NOTES}
KEY_TO_INFO = {n["key"]: dict(n) for n in TARGET_NOTES}


def info_for_key(key: str) -> dict:
    """返回某按键对应的完整音符信息（register/degree/note/freq/midi）。"""
    return dict(KEY_TO_INFO.get(key.upper(), {}))
