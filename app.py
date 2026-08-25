#!/usr/bin/env python
"""WWAutoSong 图形界面入口：管理员提权 + 启动 Web 服务 + 自动打开浏览器。"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import webbrowser


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def main():
    if sys.platform == "win32" and not is_admin():
        # 以管理员身份重新启动自身（弹 UAC 授权框）
        script = os.path.abspath(__file__)
        ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable,
                                            f'"{script}"', None, 1)
        return

    import uvicorn
    from wwautosong.server import app

    port = 8765
    url = f"http://127.0.0.1:{port}"
    threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"WWAutoSong 已启动：{url}")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
