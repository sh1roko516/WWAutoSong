#!/usr/bin/env python
"""预览旋律音频（不开游戏即可试听）的命令行入口。

用法： uv run python preview_melody.py melody.json [--wave piano] [--limit 30]
"""
from wwautosong.cli import preview_main

if __name__ == "__main__":
    preview_main()
