"""读取旋律文件，映射到键盘按键并自动输入。

在 Windows 上通过 ctypes 调用 user32.SendInput 注入键盘事件，
支持多种注入方式（纯扫描码 / 虚拟键码 / 两者），并附测试模式。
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

# 注入方式说明（供提示/文档使用）
METHODS = {
    "postmessage": "PostMessage 后台输入（直接发消息给游戏窗口，无需前台焦点）",
    "scan": "纯扫描码（wVk=0，最通用，多数游戏可识别）",
    "scan_vk": "扫描码 + 虚拟键码（同时设置）",
    "vk": "仅虚拟键码（等价 keybd_event）",
}

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
MAPVK_VK_TO_VSC = 0
_HWND = None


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


def _is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _hint_admin():
    if not _is_admin():
        print("提示：当前不是管理员权限。若目标游戏以管理员运行，请同样以管理员身份"
              "运行本脚本（否则按键会被 UIPI 拦截、游戏无反应）。", flush=True)


def _process_name(pid: int) -> str:
    psapi = ctypes.windll.psapi
    kernel32 = ctypes.windll.kernel32
    h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(260)
        if psapi.GetModuleBaseNameW(h, None, buf, 260):
            return buf.value.lower()
        return ""
    finally:
        kernel32.CloseHandle(h)


def find_hwnd(title: str = "", process: str = "", cls: str = ""):
    """按窗口类名 / 标题 / 进程名查找目标窗口句柄（用于后台 PostMessage 输入）。"""
    user32 = ctypes.windll.user32
    if cls:
        hwnd = user32.FindWindowW(cls, None)
        if hwnd:
            return hwnd
    if title:
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            return hwnd
    if process:
        proc = process.lower()
        found = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd, lparam):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if proc in _process_name(pid.value):
                found.append(hwnd)
                return False  # 找到即停止
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
        if found:
            return found[0]
    return None


def set_target_window(title: str = "", process: str = "", cls: str = ""):
    """设置 PostMessage 输入的目标窗口，返回是否成功。"""
    global _HWND
    _HWND = find_hwnd(title, process, cls)
    return _HWND is not None


def _send_key_postmessage(hwnd, key: str, down: bool):
    vk = ord(key.upper())
    scan = ctypes.windll.user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)
    lparam = (scan << 16) | (0 if down else ((1 << 30) | (1 << 31)))
    ctypes.windll.user32.PostMessageW(hwnd, WM_KEYDOWN if down else WM_KEYUP, vk, lparam)


def _send_key(key: str, down: bool, method: str = "scan", extra_info: int = 0):
    key = key.upper()
    if method == "postmessage":
        if _HWND:
            _send_key_postmessage(_HWND, key, down)
        return
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.union.ki.time = 0
    inp.union.ki.dwExtraInfo = extra_info
    if method == "vk":
        inp.union.ki.wVk = ord(key)
        inp.union.ki.wScan = 0
        inp.union.ki.dwFlags = 0 if down else KEYEVENTF_KEYUP
    elif method == "scan_vk":
        inp.union.ki.wVk = ord(key)
        inp.union.ki.wScan = SCANCODES[key]
        inp.union.ki.dwFlags = KEYEVENTF_SCANCODE | (0 if down else KEYEVENTF_KEYUP)
    else:  # scan：纯扫描码（最通用）
        inp.union.ki.wVk = 0
        inp.union.ki.wScan = SCANCODES[key]
        inp.union.ki.dwFlags = KEYEVENTF_SCANCODE | (0 if down else KEYEVENTF_KEYUP)
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


def tap(key: str, hold: float = 0.08, method: str = "scan", extra_info: int = 0):
    """按下并抬起一个按键。"""
    _send_key(key, True, method, extra_info)
    time.sleep(hold)
    _send_key(key, False, method, extra_info)


def load_song(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# 回放控制状态（供 GUI 线程暂停/停止/重来/跳转）
_CTRL = {"pause": False, "stop": False, "pos": 0.0, "total": 0.0, "seek": None}


def ctrl_reset():
    _CTRL["pause"] = False
    _CTRL["stop"] = False
    _CTRL["pos"] = 0.0


def ctrl_pause():
    _CTRL["pause"] = True


def ctrl_resume():
    _CTRL["pause"] = False


def ctrl_toggle_pause():
    _CTRL["pause"] = not _CTRL["pause"]
    return _CTRL["pause"]


def ctrl_stop():
    _CTRL["stop"] = True


def ctrl_seek(offset: float):
    _CTRL["seek"] = offset


def ctrl_pos():
    return _CTRL["pos"], _CTRL["total"]


def is_playing():
    return not _CTRL["stop"]


def play(notes, tempo=1.0, hold=0.08, countdown=3.0, hold_notes=False,
         dry_run=False, limit=None, method="scan", extra_info=0, chords=None,
         window_title="", window_process="", window_class="UnrealWindow",
         start_offset=0.0):
    """按时间轴回放旋律 + 和弦伴奏（和弦多键同时按下）。

    window_class/window_title/window_process：PostMessage 目标窗口定位。
    start_offset：从第几秒开始注入（进度条跳转）。
    """
    if not dry_run:
        _ensure_windows()
        _hint_admin()
    if method == "postmessage" and not dry_run:
        ok = set_target_window(window_title, window_process, window_class)
        if not ok:
            print(f"[PostMessage] 未找到目标窗口（类='{window_class}' 标题='{window_title}' "
                  f"进程='{window_process}'），回退为前台输入", flush=True)
            method = "scan"
    ctrl_reset()

    notes = notes[:limit] if limit is not None else notes
    chords = chords or []
    if limit is not None and notes:
        # 只回放到最后一个音符附近，和弦也截断到同一时间窗
        end_t = max(n["start"] + n["duration"] for n in notes)
        chords = [c for c in chords if c["start"] < end_t]

    # 旋律相邻间隔（用于长音按住时长）
    gaps = []
    prev = None
    for n in notes:
        gaps.append(0.0 if prev is None else (n["start"] - prev) / tempo)
        prev = n["start"]

    # 构造按键事件时间线 (time, key, is_down)
    events = []
    for i, n in enumerate(notes):
        s = n["start"] / tempo
        if hold_notes:
            nxt = gaps[i + 1] if i + 1 < len(notes) else n["duration"] / tempo
            d = max(0.02, min(n["duration"] / tempo, max(nxt * 0.85, 0.02)))
        else:
            d = hold
        events.append((s, n["key"], True))
        events.append((s + d, n["key"], False))
    for c in chords:
        s = c["start"] / tempo
        e = s + c["duration"] / tempo
        for k in c.get("keys", []):
            events.append((s, k, True))
            events.append((e, k, False))

    # 同一时刻先按下、后抬起
    events.sort(key=lambda ev: (ev[0], 0 if ev[2] else 1))

    if countdown > 0:
        print(f"将在 {countdown} 秒后开始，请把焦点切到目标窗口（游戏/应用）...")
        whole = int(countdown)
        for s in range(whole, 0, -1):
            print(f"  {s} ...", flush=True)
            time.sleep(1)
        if countdown - whole > 0:
            time.sleep(countdown - whole)

    print(f"开始回放：{len(notes)} 个旋律音 + {len(chords)} 个和弦 "
          f"（{len(events)} 个按键事件，倍速 x{tempo}，注入方式 {method}）...")

    start_offset = max(0.0, start_offset or 0.0)
    total = max((t for t, _, _ in events), default=0.0)
    _CTRL["total"] = total
    _CTRL["pos"] = start_offset

    t0 = time.time() - start_offset
    paused_at = None
    pause_total = 0.0
    for t, key, down in events:
        if _CTRL["stop"]:
            break
        if t < start_offset:
            continue
        while _CTRL["pause"]:
            if paused_at is None:
                paused_at = time.time()
            time.sleep(0.03)
            if _CTRL["stop"]:
                break
        if paused_at is not None:
            pause_total += time.time() - paused_at
            paused_at = None
        delay = (t0 + t + pause_total) - time.time()
        if delay > 0:
            time.sleep(delay)
        _CTRL["pos"] = t
        if dry_run:
            print(f"[{'DOWN' if down else 'UP  '}] {key}  t={t:.2f}s")
        else:
            _send_key(key, down, method, extra_info)
    _CTRL["pos"] = total if not _CTRL["stop"] else _CTRL["pos"]
    print("回放已停止。" if _CTRL["stop"] else "回放结束。")


def probe(key="A", repeat=3, interval=0.6, hold=0.08, countdown=3.0,
          method="scan", extra_info=0):
    """测试模式：倒计时后连续按某个键，验证注入是否被目标窗口识别。"""
    _ensure_windows()
    _hint_admin()
    key = key.upper()
    print(f"将在 {countdown} 秒后连续按 {repeat} 次 '{key}'（注入方式 {method}）。")
    print("请先把焦点切到「记事本」或游戏窗口，观察是否有字符/反应。")
    whole = int(countdown)
    for s in range(whole, 0, -1):
        print(f"  {s} ...", flush=True)
        time.sleep(1)
    if countdown - whole > 0:
        time.sleep(countdown - whole)
    for i in range(repeat):
        print(f"  第 {i + 1} 次按下 {key}", flush=True)
        tap(key, hold, method, extra_info)
        time.sleep(interval)
    print("测试结束。若记事本无输出：换 --method vk，或右键以管理员运行终端。")
