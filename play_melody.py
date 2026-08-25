#!/usr/bin/env python
"""回放旋律（映射到按键并自动输入）的命令行入口。

用法： uv run python play_melody.py <melody.json> [--countdown 3] [--dry-run]
"""
from wwautosong.cli import play_main

if __name__ == "__main__":
    play_main()
