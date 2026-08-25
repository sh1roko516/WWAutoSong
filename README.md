# WWAutoSong

AI 提取一首歌曲的旋律，按「低音 / 中音 / 高音」三个音域各 **7 个音** 量化，
映射到键盘按键自动弹奏；提供图形界面（计算 / 编辑 / 回放）。

## 按键映射

| 音域 | 键盘按键          | 音符（C 大调）          |
|------|-------------------|-------------------------|
| 高音 | `Q W E R T Y U`   | C5 D5 E5 F5 G5 A5 B5    |
| 中音 | `A S D F G H J`   | C4 D4 E4 F4 G4 A4 B4    |
| 低音 | `Z X C V B N M`   | C3 D3 E3 F3 G3 A3 B3    |

每排 7 个按键对应大调音阶的 do / re / mi / fa / sol / la / si。

## 目录结构

```
app.py                # GUI 入口（管理员提权 + 启动服务 + 打开浏览器）
wwautosong/
  notes.py     # 音符 <-> 按键映射
  separate.py  # 人声分离（Demucs，可选）
  extract.py   # 旋律提取（basic-pitch / CREPE / 自相关）
  chords.py    # 和弦估计 + 调性检测
  play.py      # 按键注入（Windows ctypes SendInput，支持暂停/停止）
  synth.py     # 音符合成（WAV 试听）
  config.py    # 配置（保存到安装目录 config.json）
  server.py    # Web 服务（FastAPI）
  web/         # 前端（index.html / app.js / style.css）
extract_melody.py   # 命令行提取入口
play_melody.py      # 命令行回放入口
preview_melody.py   # 命令行试听入口
```

## 图形界面

```bash
uv run python app.py
```

启动时会**自动请求管理员权限**（UAC），然后打开浏览器进入界面：

- **① 计算**：拖拽音频文件到选择框即可推理；参数可调，配置自动保存到安装目录
  `config.json`。
- **② 编辑**：21 轨时间轴编辑器 —— 拖动移动音符、拖右缘改时长、双击加音、
  Delete 删除、合并同音，并支持编辑元数据（标题/作者/BPM/备注）。
- **③ 回放**：开始/暂停/重来/停止，支持自定义快捷键（默认 F5/F6/F7），
  以及浏览器内试听。

## 命令行

用 [uv](https://docs.astral.sh/uv/) 管理（本机已配置清华 PyPI 镜像）。

```bash
# 安装依赖（创建 .venv 并生成 uv.lock）
uv sync

# 1) 提取旋律 -> melody.json
uv run python extract_melody.py "鸣潮先约电台,jixwang,Tarokiki - 远航星的告别.flac" -o melody.json

# 2) 回放（先把焦点切到目标窗口，默认 3 秒倒计时）
uv run python play_melody.py melody.json

# 3) 试听（不开游戏：把旋律合成音频并播放）
uv run python preview_melody.py melody.json

# 只想打印、不真正按键（测试用）
uv run python play_melody.py melody.json --dry-run --limit 20
```

### 试听预览（不开游戏）

`preview_melody.py` 把提取出的音符按其频率/起止时间合成音频，用标准库
winsound 播放，也可存成 WAV。

```bash
uv run python preview_melody.py melody.json            # 播放整曲（piano 音色）
uv run python preview_melody.py melody.json --limit 30 # 只听前 30 个音
uv run python preview_melody.py melody.json --wave sine --no-play -o p.wav  # 只存文件
```

> 提取依赖 ffmpeg（解码）、numpy（数值）、torch + torchcrepe（CREPE 音高模型）与
> demucs（人声分离，权重从 hf-mirror.com 下载并缓存）。按键注入用纯标准库 ctypes。

### GPU 加速（CUDA）

已配置 torch 使用官方 **CUDA 13.2** 版（`torch==2.13.0+cu132`，来自
`download.pytorch.org/whl/cu132`），在 NVIDIA GPU 上自动启用 GPU 推理。

```bash
# 自动：有 GPU 用 GPU，否则退回 CPU
uv run python extract_melody.py "歌曲.flac"

# 强制 GPU / 强制 CPU
uv run python extract_melody.py "歌曲.flac" --device cuda
uv run python extract_melody.py "歌曲.flac" --device cpu

# 更快但略降精度：tiny 模型
uv run python extract_melody.py "歌曲.flac" --model tiny
```

本机 RTX 4070 实测：full 模型整曲（225s）CREPE 推理约 8 秒。

> 注意：`uv.lock` 已锁定 CUDA 版 torch，仅适用于有 NVIDIA 驱动 + 显卡的机器。
> 换到无显卡机器时，可改用 `--engine autocorr`（不依赖 torch）；或重新安装
> CPU 版 torch（删除 `[tool.uv.sources]` 与 CUDA 索引后再 `uv sync`）。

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

- `extract_melody.py`：`--engine basicpitch|crepe|autocorr` 切换引擎（默认 basicpitch
  = Spotify 音频转 MIDI 成熟方案），`--onset/--frame` 调 basic-pitch 阈值，
  `--model full|tiny` 选 CREPE 模型，`--device auto|cuda|cpu` 选推理设备，
  `--no-separate` 关闭人声分离，`--separate-model htdemucs|htdemucs_ft` 选分离模型，
  `--no-chords` 关闭和弦伴奏，`--chord-hop` 和弦估计间隔，`--fmin/--fmax` 限定音域，
  `--min-dur` 过滤碎音。
- `play_melody.py`：`--tempo` 倍速、`--countdown` 倒计时、`--hold` 按键时长、
  `--hold-notes` 长音、`--limit` 只播前 N 个、`--dry-run` 只打印。
- `preview_melody.py`：`--wave piano|sine|triangle|square` 选音色、`--tempo` 倍速、
  `--limit` 只听前 N 个音、`--no-play` 只存不播、`-o` 指定输出 WAV。

## 说明与限制

- 提取流程（默认）：**Spotify Basic Pitch 直接对原音频做音频转 MIDI**
  （输出音符的起始/结束/音高）→ 量化到 C 大调目标音。不做人声分离、不附带和弦，
  `--onset`（默认 0.3，越小音符越多）调节密度。
- 备选引擎：`--engine crepe`（深度学习音高追踪 + 轮廓法，需 torch，可选 `--separate`
  人声分离）、`--engine autocorr`（经典自相关，最轻）。
- 歌曲若非 C 大调，音符会量化到 C 大调（轮廓保留、绝对音高有整体偏移）。
- 按键注入目前仅支持 Windows；`--dry-run` 可在任意平台安全预览。

## 按键注入故障排查

若游戏里「没反应」，按顺序排查：

1. **先测记事本**：`uv run python play_melody.py --probe --countdown 3`
   切到记事本，倒计时后应输出 `A`。若有输出说明注入本身正常，问题在游戏侧；
   无输出则换方式：`--probe --method vk`。
2. **管理员权限**（最常见原因）：若游戏以管理员身份运行，本脚本也必须以管理员运行，
   否则按键会被 UIPI 拦截。右键终端 → 以管理员身份运行，再执行。
3. **换注入方式**：`--method scan`（默认）/ `scan_vk` / `vk` 逐个试。
4. **加长按键时长**：`--hold 0.12`（部分游戏轮询较慢，短按会被忽略）。
5. **dwExtraInfo**：部分游戏/反外挂会过滤合成输入，试 `--extra-info 0x1234`。
6. **仍无反应**：说明该游戏用 RawInput / DirectInput / 反作弊直接忽略
   `SendInput`（Windows 会把注入事件标记为 `LLKHF_INJECTED`）。这种情况
   需要驱动级注入（如 Interception 驱动），超出本脚本范围。
