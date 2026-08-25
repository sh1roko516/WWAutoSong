# melody-ai

AI 提取一首歌曲的旋律，按「低音 / 中音 / 高音」三个音域各 **7 个音** 量化，
保存为文件；配套程序读取该文件，把每个音映射到键盘按键并自动输入（弹奏）。

## 按键映射

| 音域 | 键盘按键          | 音符（C 大调）          |
|------|-------------------|-------------------------|
| 高音 | `Q W E R T Y U`   | C5 D5 E5 F5 G5 A5 B5    |
| 中音 | `A S D F G H J`   | C4 D4 E4 F4 G4 A4 B4    |
| 低音 | `Z X C V B N M`   | C3 D3 E3 F3 G3 A3 B3    |

每排 7 个按键对应大调音阶的 do / re / mi / fa / sol / la / si。

## 目录结构

```
melody_ai/
  notes.py     # 音符 <-> 按键映射
  extract.py   # 旋律提取（FFT 自相关音高追踪 + 量化）
  play.py      # 按键注入（Windows ctypes SendInput）
  cli.py       # 命令行入口
extract_melody.py   # 提取入口
play_melody.py      # 回放入口
```

## 依赖与运行

用 [uv](https://docs.astral.sh/uv/) 管理（本机已配置清华 PyPI 镜像）。

```bash
# 安装依赖（创建 .venv 并生成 uv.lock）
uv sync

# 1) 提取旋律 -> melody.json
uv run python extract_melody.py "鸣潮先约电台,jixwang,Tarokiki - 远航星的告别.flac" -o melody.json

# 2) 回放（先把焦点切到目标窗口，默认 3 秒倒计时）
uv run python play_melody.py melody.json

# 只想打印、不真正按键（测试用）
uv run python play_melody.py melody.json --dry-run --limit 20
```

> 提取依赖 ffmpeg（用于解码 flac/mp3 等格式）与 numpy（数值/FFT）。
> 按键注入用纯标准库 ctypes，无需额外依赖。

## 旋律文件格式（melody.json）

```json
{
  "meta":  { "total_notes": 1234, "duration_seconds": 225.0, "note_counts": {"low": 12, "mid": 900, "high": 322} },
  "mapping": { "high": ["Q","W","E","R","T","Y","U"], "mid": ["A","S","D","F","G","H","J"], "low": ["Z","X","C","V","B","N","M"] },
  "notes": [
    { "register": "mid", "register_label": "中音", "degree": 3, "degree_name": "mi",
      "midi": 64, "note": "E4", "freq": 329.628, "key": "D", "start": 1.234, "duration": 0.28 }
  ]
}
```

## 常用参数

- `extract_melody.py`：`--fmin/--fmax` 限定旋律音域，`--min-dur` 过滤短噪声，
  `--conf` 调节置信度阈值。
- `play_melody.py`：`--tempo` 倍速、`--countdown` 倒计时、`--hold` 按键时长、
  `--hold-notes` 长音、`--limit` 只播前 N 个、`--dry-run` 只打印。

## 说明与限制

- 提取流程：**频域带通滤波（突出 260~1000Hz 旋律频段，抑制低音伴奏与打击乐）
  → 基于 FFT 的归一化自相关音高追踪 → 中值滤波 + 八度纠错 → 量化**。
  对人声 + 伴奏的完整歌曲，结果是「主旋律的自动近似」，不一定 100% 等于人声旋律；
  主旋律偏低时调小 `--fmin`，偏高时调大 `--fmin`/`--fmax`（本例歌曲低音伴奏很强，
  默认 260Hz 能滤掉低音泛音、突出 C4 以上的主旋律）。
- 若要接更强的神经网络模型（如 CREPE / basic-pitch），可在 `extract.py` 的
  `track_pitch` 处替换为模型推理，量化与输出格式保持不变。
- 按键注入目前仅支持 Windows；`--dry-run` 可在任意平台安全预览。
