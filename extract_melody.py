#!/usr/bin/env python
"""提取旋律的命令行入口。

用法： uv run python extract_melody.py <音频文件> [-o melody.json]
"""
from wwautosong.cli import extract_main

if __name__ == "__main__":
    extract_main()
