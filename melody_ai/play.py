"""读取旋律文件，映射到键盘按键并自动输入。

在 Windows 上通过 ctypes 调用 user32.SendInput 注入键盘事件（扫描码 + 虚拟键码），
无需任何第三方库，绝大多数游戏/应用都能识别。
"""

from __future__ import annotations

import ctypes
import json
import sys
import time
from ctypes import wintypes

# 三排按键的键盘扫描码（PS/2 Set 1）
SCANCODES = {
    "Q": 0x10, "W": 0x11, "E": 0x12, "R": 0x13, "T": 0x14, "Y": 0x15, "U": 0x16,
    "A": 0x1E, "S": 0x1F, "D": 0x20, "F": 0x21, "G": 0x22, "H": 0x23, "J": 0x24,
    "Z": 0x2C, "X": 0x2D, "C": 0x2E, "V": 0x2F, "B": 0x30, "N": 0x31, "M": 0x32,
}

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUTUNION)]


def _ensure_windows():
    if sys.platform != "win32":
        raise RuntimeError("按键注入目前仅支持 Windows（使用 SendInput）")


def _send_key(key: str, down: bool):
    key = key.upper()
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.union.ki.wVk = ord(key)
    inp.union.ki.wScan = SCANCODES[key]
    inp.union.ki.dwFlags = KEYEVENTF_SCANCODE | (0 if down else KEYEVENTF_KEYUP)
    inp.union.ki.time = 0
    inp.union.ki.dwExtraInfo = 0
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


def tap(key: str, hold: float = 0.06):
    """按下并抬起一个按键。"""
    _send_key(key, True)
    time.sleep(hold)
    _send_key(key, False)


def load_song(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def play(notes, tempo=1.0, hold=0.06, countdown=3.0, hold_notes=False,
         dry_run=False, limit=None):
    """按时间轴回放音符。

    tempo 为倍速；countdown 为开始前的倒计时秒数（方便切换到目标窗口）；
    hold_notes 为 True 时按满音符时长（长音），否则固定按键时长 hold。
    """
    if not dry_run:
        _ensure_windows()

    total = len(notes) if limit is None else min(limit, len(notes))

    # 预计算相邻音符的时间间隔与可按住时长
    gaps = []
    prev = None
    for n in notes:
        gaps.append(0.0 if prev is None else (n["start"] - prev) / tempo)
        prev = n["start"]

    hold_durs = []
    for i, n in enumerate(notes):
        if not hold_notes:
            hold_durs.append(hold)
            continue
        nxt = gaps[i + 1] if i + 1 < len(notes) else n["duration"] / tempo
        hold_durs.append(max(0.02, min(n["duration"] / tempo, max(nxt * 0.85, 0.02))))

    if countdown > 0:
        print(f"将在 {countdown} 秒后开始，请把焦点切到目标窗口（游戏/应用）...")
        whole = int(countdown)
        for s in range(whole, 0, -1):
            print(f"  {s} ...", flush=True)
            time.sleep(1)
        if countdown - whole > 0:
            time.sleep(countdown - whole)

    print(f"开始回放 {total} 个音符（共 {len(notes)} 个，倍速 x{tempo}）...")
    for i, n in enumerate(notes):
        if limit is not None and i >= limit:
            break
        if gaps[i] > 0:
            time.sleep(gaps[i])
        if dry_run:
            print(f"[{i:>5}] {n['register_label']}{n['note']}({n['degree_name']}) "
                  f"-> {n['key']}  t={n['start']:.2f}s  d={n['duration']:.2f}s")
        else:
            _send_key(n["key"], True)
            time.sleep(hold_durs[i])
            _send_key(n["key"], False)
    print("回放结束。")
