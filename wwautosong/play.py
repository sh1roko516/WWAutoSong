"""读取旋律文件，映射到键盘按键并自动输入。

在 Windows 上通过 ctypes 调用 user32.SendInput 注入键盘事件，
支持多种注入方式（纯扫描码 / 虚拟键码 / 两者），并附测试模式。
"""

from __future__ import annotations

import ctypes
import json
import sys
import threading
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


class Player:
    """按键播放器：从设计上支持实时跳转、暂停、停止、进度查询。"""

    def __init__(self):
        self.notes = []            # [{"start": t, "key": k}, ...] 按 start 排序
        self.total = 0.0
        self.position = 0.0
        self.playing = False
        self.paused = False
        self._tempo = 1.0
        self._hold = 0.08
        self._send = None
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self._t0 = 0.0            # position=0 对应的墙钟时间
        self._paused_pos = 0.0
        self._idx = 0

    def load(self, notes, tempo, hold, send):
        with self._lock:
            self.notes = sorted(notes, key=lambda n: n.get("start", 0.0))
            self.total = max(
                (n.get("start", 0.0) + n.get("duration", 0.2) for n in self.notes),
                default=0.0) / tempo
            self._tempo = tempo
            self._hold = hold
            self._send = send
            self.position = 0.0
            self.paused = False
            self._t0 = time.time()
            self._idx = 0

    def start(self, offset=0.0):
        self.stop()
        time.sleep(0.05)
        self._stop.clear()
        with self._lock:
            self.position = max(0.0, min(offset, self.total))
            self.paused = False
            self._t0 = time.time() - self.position
            self._idx = self._first_idx(self.position)
        self.playing = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _first_idx(self, t):
        for i, n in enumerate(self.notes):
            if n.get("start", 0.0) / self._tempo >= t:
                return i
        return len(self.notes)

    def _cur(self):
        if self.paused:
            return self._paused_pos
        return time.time() - self._t0

    def pause(self):
        with self._lock:
            if self.playing and not self.paused:
                self._paused_pos = self._cur()
                self.paused = True
                self.position = self._paused_pos

    def resume(self):
        with self._lock:
            if self.paused:
                self.paused = False
                self._t0 = time.time() - self._paused_pos

    def toggle_pause(self):
        if self.paused:
            self.resume()
        else:
            self.pause()
        return self.paused

    def seek(self, t):
        """实时跳转到第 t 秒。"""
        t = max(0.0, min(t, self.total))
        with self._lock:
            self._t0 = time.time() - t
            self._paused_pos = t
            self.position = t
            self._idx = self._first_idx(t)

    def stop(self):
        self._stop.set()
        self.paused = False

    def _run(self):
        try:
            while not self._stop.is_set():
                if self.paused:
                    time.sleep(0.02)
                    continue
                t = time.time() - self._t0
                self.position = t
                if self._idx >= len(self.notes) or t >= self.total:
                    break
                n = self.notes[self._idx]
                nt = n.get("start", 0.0) / self._tempo
                if nt <= t:
                    # 收集同一时刻（30ms 内）的所有音符，一起按下
                    keys = []
                    j = self._idx
                    while j < len(self.notes):
                        m = self.notes[j]
                        mt = m.get("start", 0.0) / self._tempo
                        if mt <= nt + 0.03:
                            keys.append(m.get("key", ""))
                            j += 1
                        else:
                            break
                    self._send(keys)
                    self._idx = j
                else:
                    delay = self._t0 + nt - time.time()
                    if delay > 0:
                        time.sleep(min(0.02, delay))
        finally:
            self.playing = False
            self.position = self.total


_PLAYER = Player()


def ctrl_reset():
    _PLAYER.stop()


def ctrl_pause():
    _PLAYER.pause()


def ctrl_resume():
    _PLAYER.resume()


def ctrl_toggle_pause():
    return _PLAYER.toggle_pause()


def ctrl_stop():
    _PLAYER.stop()


def ctrl_seek(offset: float):
    _PLAYER.seek(offset)


def ctrl_pos():
    return _PLAYER.position, _PLAYER.total


_PRESSED = {}  # key -> 单调时钟上的“释放”时刻，用于“当前按键”显示（比物理按下略作停留）


def ctrl_pressed():
    now = time.monotonic()
    for k in [k for k, t in _PRESSED.items() if t <= now]:
        _PRESSED.pop(k, None)
    return sorted(_PRESSED)


_COUNTDOWN = 0  # 播放倒计时剩余秒数（供前端显示）


def ctrl_countdown():
    return _COUNTDOWN


def is_playing():
    return _PLAYER.playing


def play(notes, tempo=1.0, hold=0.08, countdown=3.0, hold_notes=False,
         dry_run=False, limit=None, method="scan", extra_info=0, chords=None,
         window_title="", window_process="", window_class="UnrealWindow",
         start_offset=0.0):
    """回放旋律（基于 Player，支持实时跳转/暂停/停止）。"""
    if not dry_run:
        _ensure_windows()
        _hint_admin()
    if method == "postmessage" and not dry_run:
        ok = set_target_window(window_title, window_process, window_class)
        if not ok:
            print(f"[PostMessage] 未找到目标窗口（类='{window_class}' 标题='{window_title}' "
                  f"进程='{window_process}'），回退为前台输入", flush=True)
            method = "scan"

    notes = notes[:limit] if limit is not None else notes

    # 展平成单个音符列表（旋律 + 和弦）
    items = []
    for n in notes:
        items.append({"start": n.get("start", 0.0), "key": n.get("key", ""),
                      "duration": n.get("duration", 0.2)})
    for c in (chords or []):
        cs = c.get("start", 0.0)
        cd = c.get("duration", 0.2)
        for k in c.get("keys", []):
            items.append({"start": cs, "key": k, "duration": cd})

    _PLAYER._stop.clear()  # 新一轮播放：清除上一轮遗留的停止标志

    if countdown > 0:
        global _COUNTDOWN
        _COUNTDOWN = countdown
        print(f"将在 {countdown} 秒后开始，请把焦点切到目标窗口（游戏/应用）...")
        whole = int(countdown)
        for s in range(whole, 0, -1):
            _COUNTDOWN = s
            print(f"  {s} ...", flush=True)
            # 每 0.1s 检查一次停止，用户点“停止”可中断倒计时
            for _ in range(10):
                if _PLAYER._stop.is_set():
                    _COUNTDOWN = 0
                    return
                time.sleep(0.1)
        if countdown - whole > 0:
            time.sleep(countdown - whole)
        _COUNTDOWN = 0

    def send(keys):
        keys = [k for k in keys if k]
        if not keys:
            return
        if dry_run:
            print(f"[TAP] {'+'.join(keys)}", flush=True)
        else:
            for k in keys:
                _send_key(k, True, method, extra_info)
                _PRESSED[k] = time.monotonic() + max(hold, 0.3)
            time.sleep(hold)
            for k in keys:
                _send_key(k, False, method, extra_info)

    print(f"开始回放：{len(items)} 个音符（倍速 x{tempo}，注入方式 {method}）...")
    _PRESSED.clear()
    _PLAYER.load(items, tempo, hold, send)
    _PLAYER.start(start_offset)
    if _PLAYER._thread:
        _PLAYER._thread.join()
    _PRESSED.clear()
    print("回放已停止。" if _PLAYER._stop.is_set() else "回放结束。")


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
