"""配置管理：参数保存在软件安装目录（项目根目录）的 config.json。"""

from __future__ import annotations

import json
from pathlib import Path

# 安装目录 = 包所在目录的上一级（即项目根目录）
INSTALL_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = INSTALL_DIR / "config.json"

DEFAULTS = {
    # —— 计算参数 ——
    "engine": "basicpitch",        # basicpitch / crepe / autocorr
    "transpose": "auto",           # auto / 0(不调) / 整数(半音)
    "adaptive": True,              # 音域自适应八度折叠
    "vocal_enhance": True,         # 人声增强：按响度区分伴奏/人声段（仅 basicpitch）
    "vocal_range_shift": True,     # 人声范围：主要在高音则整首降一个八度并丢弃低音（仅 basicpitch）
    "merge_same": True,            # 同声合并：相邻同音音符合并
    "merge_gap": 0.12,             # 同音合并间隙（秒）
    "fmin": 260.0,
    "fmax": 1000.0,
    "min_duration": 0.10,
    # —— 回放参数 ——
    "hold": 0.08,
    "tempo": 1.0,
    "method": "postmessage",       # postmessage / scan / scan_vk / vk
    "window_title": "",            # PostMessage 目标窗口标题（留空用类名）
    "window_class": "UnrealWindow",  # PostMessage 目标窗口类名（Unreal 引擎游戏）
    "window_process": "Client-Win64-Shipping.exe",  # PostMessage 目标进程名
    "countdown": 3.0,
    # —— 快捷键 ——
    "hotkeys": {
        "start": "F5",
        "pause": "F6",
        "restart": "F7",
    },
    "last_file": "",
}


def load() -> dict:
    data = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except Exception:
            pass
    return data


def save(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
