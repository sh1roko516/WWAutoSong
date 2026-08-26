"""WWAutoSong Web 服务（FastAPI）：计算 / 编辑 / 回放 的后端 API。"""

from __future__ import annotations

import contextlib
import json
import threading
import time
from pathlib import Path

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config as config_mod
from . import extract, play, synth
from .notes import KEY_TO_INFO, NOTE_LEN

WEB_DIR = Path(__file__).parent / "web"
INSTALL_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = INSTALL_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
SONGS_DIR = INSTALL_DIR / "songs"
SONGS_DIR.mkdir(exist_ok=True)
ASSETS_DIR = Path(__file__).parent / "assets"

app = FastAPI(title="WWAutoSong")


@app.middleware("http")
async def _no_cache(request: Request, call_next):
    """静态资源与页面不缓存，避免前端改动后浏览器仍用旧文件。"""
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response


STATE = {
    "song": None,
    "song_path": None,
    "song_name": None,
    "play_song": None,
    "play_song_name": None,
    "playing": False,
    "config": config_mod.load(),
}

# 计算日志（前端轮询 /api/log 实时显示）
_LOG_LINES = []
_LOG_LOCK = threading.Lock()


def _append_log(line):
    line = str(line)
    if line:
        with _LOG_LOCK:
            _LOG_LINES.append(line)


def _clear_log():
    with _LOG_LOCK:
        _LOG_LINES.clear()


class _LogStream:
    """把 print 输出逐行转发到日志缓冲（供前端显示）。"""

    def __init__(self):
        self._buf = ""

    def write(self, s):
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                _append_log(line)

    def flush(self):
        if self._buf.strip():
            _append_log(self._buf)
            self._buf = ""


def _norm_transpose(t):
    if t in (None, "none", "off", 0, "0"):
        return 0
    if t == "auto":
        return "auto"
    return int(t)


# --------------------------------------------------------------------------- #
# 静态页面
# --------------------------------------------------------------------------- #
@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


# --------------------------------------------------------------------------- #
# 配置
# --------------------------------------------------------------------------- #
@app.get("/api/config")
def get_config():
    return STATE["config"]


@app.post("/api/config")
def set_config(cfg: dict):
    STATE["config"] = cfg
    config_mod.save(cfg)
    return {"ok": True}


@app.get("/api/log")
def get_log(since: int = 0):
    """返回计算日志（since 为已收到的行数，返回其后新增的行）。"""
    with _LOG_LOCK:
        lines = list(_LOG_LINES[since:])
        total = len(_LOG_LINES)
    return {"total": total, "lines": lines}


# --------------------------------------------------------------------------- #
# 映射（21 键 -> 音符信息）
# --------------------------------------------------------------------------- #
@app.get("/api/mapping")
def get_mapping():
    return {"keys": KEY_TO_INFO, "note_len": NOTE_LEN}


@app.get("/api/sample/{key}")
def get_sample(key: str):
    """返回某个按键对应的古琴样本（供编辑器试听单个音）。"""
    key = key.upper()
    wav_dir = ASSETS_DIR / "wavs"
    if wav_dir.exists():
        for p in sorted(wav_dir.glob(f"{key}_*.wav")):
            return FileResponse(str(p), media_type="audio/wav")
    return JSONResponse({"error": "无该音样本"}, status_code=404)


# --------------------------------------------------------------------------- #
# 计算
# --------------------------------------------------------------------------- #
@app.post("/api/compute")
def compute(file: UploadFile = File(...)):
    ext = Path(file.filename).suffix.lower() or ".wav"
    tmp = UPLOAD_DIR / f"input{ext}"
    tmp.write_bytes(file.file.read())

    cfg = STATE["config"]
    kwargs = dict(
        engine=cfg.get("engine", "basicpitch"),
        transpose=_norm_transpose(cfg.get("transpose", "auto")),
        adaptive=bool(cfg.get("adaptive", True)),
        vocal_enhance=bool(cfg.get("vocal_enhance", False)),
        vocal_range_shift=bool(cfg.get("vocal_range_shift", False)),
        merge_same=bool(cfg.get("merge_same", True)),
        merge_gap=float(cfg.get("merge_gap", 0.12)),
        fmin=float(cfg.get("fmin", 260.0)),
        fmax=float(cfg.get("fmax", 1000.0)),
        min_duration=float(cfg.get("min_duration", 0.10)),
    )

    _clear_log()
    _append_log(f"开始计算：{file.filename}（引擎 {kwargs['engine']}）")
    _append_log(f"参数：移调={kwargs['transpose']}，音域自适应={kwargs['adaptive']}，"
                f"人声范围={kwargs['vocal_range_shift']}，人声增强={kwargs['vocal_enhance']}")

    stream = _LogStream()
    song = None
    try:
        with contextlib.redirect_stdout(stream):
            song = extract.extract_melody(str(tmp), **kwargs)
    except Exception as e:
        _append_log(f"计算失败：{e}")
        raise
    finally:
        stream.flush()

    _append_log(f"完成：{len(song.get('notes', [])) if song else 0} 个音符，"
                f"已存到 songs/{Path(file.filename).stem}.json")
    STATE["song"] = song
    # 自动保存到 songs 文件夹（文件名取音频名）
    stem = Path(file.filename).stem or "song"
    name = f"{stem}.json"
    (SONGS_DIR / name).write_text(json.dumps(song, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
    STATE["song_path"] = str(SONGS_DIR / name)
    STATE["song_name"] = name
    song.setdefault("meta", {})["file"] = name
    return song


# --------------------------------------------------------------------------- #
# 歌曲加载 / 保存 / 编辑
# --------------------------------------------------------------------------- #
@app.get("/api/song")
def get_song():
    if STATE["song"] is None:
        return JSONResponse({"error": "尚未计算或加载歌曲"}, status_code=404)
    return STATE["song"]


@app.post("/api/song")
def set_song(song: dict):
    STATE["song"] = song
    return {"ok": True, "notes": len(song.get("notes", []))}


@app.post("/api/song/save")
def save_song(body: dict):
    name = (body.get("name") or STATE.get("song_name") or "melody.json").strip()
    if not name.endswith(".json"):
        name += ".json"
    path = SONGS_DIR / name
    song = STATE["song"] or {}
    song.setdefault("meta", {})["file"] = name
    path.write_text(json.dumps(song, ensure_ascii=False, indent=2), encoding="utf-8")
    STATE["song_path"] = str(path)
    STATE["song_name"] = name
    return {"ok": True, "path": str(path), "name": name}


@app.post("/api/song/open")
def open_song(body: dict):
    name = body.get("name") or body.get("path")
    p = Path(name)
    if not p.is_absolute():
        p = SONGS_DIR / name
    with open(p, "r", encoding="utf-8") as f:
        STATE["song"] = json.load(f)
    STATE["song_path"] = str(p)
    STATE["song_name"] = p.name
    return STATE["song"]


@app.post("/api/song/upload")
def upload_song(file: UploadFile = File(...)):
    name = Path(file.filename).name or "upload.json"
    if not name.endswith(".json"):
        name += ".json"
    data = json.loads(file.file.read().decode("utf-8"))
    (SONGS_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
    STATE["song"] = data
    STATE["song_path"] = str(SONGS_DIR / name)
    STATE["song_name"] = name
    return {"ok": True, "name": name, "song": data}


@app.get("/api/song/list")
def list_songs():
    """列出 songs 文件夹下的 *.json 旋律文件。"""
    files = []
    for p in sorted(SONGS_DIR.glob("*.json")):
        files.append({"name": p.name, "path": str(p)})
    return {"files": files}


# --------------------------------------------------------------------------- #
# 回放
# --------------------------------------------------------------------------- #
@app.post("/api/play/song/open")
def play_open_song(body: dict):
    """播放页独立打开曲谱文件。"""
    name = body.get("name")
    p = SONGS_DIR / name
    if not p.exists():
        return JSONResponse({"error": "文件不存在"}, status_code=404)
    with open(p, "r", encoding="utf-8") as f:
        STATE["play_song"] = json.load(f)
    STATE["play_song_name"] = name
    return STATE["play_song"]


@app.get("/api/play/song")
def play_get_song():
    s = STATE["play_song"] or STATE["song"]
    if s is None:
        # 自动加载 songs 里的第一个曲谱
        files = sorted(SONGS_DIR.glob("*.json"))
        if files:
            with open(files[0], "r", encoding="utf-8") as f:
                STATE["play_song"] = json.load(f)
            STATE["play_song_name"] = files[0].name
            s = STATE["play_song"]
    if s is None:
        return JSONResponse({"error": "未加载曲谱"}, status_code=404)
    return s


@app.get("/api/play/preview")
def play_preview():
    song = STATE["play_song"] or STATE["song"]
    if song is None:
        return JSONResponse({"error": "无曲谱"}, status_code=404)
    cfg = STATE["config"]
    x = synth.render(song, sr=48000, tempo=float(cfg.get("tempo", 1.0)),
                     wave_type="piano", amp=0.4)
    out = INSTALL_DIR / "play_preview_cache.wav"
    synth.write_wav(str(out), x, 48000)
    return FileResponse(str(out), media_type="audio/wav", filename="preview.wav")


def _play_worker(start_offset=0.0):
    cfg = STATE["config"]
    song = STATE["play_song"] or STATE["song"] or {}
    try:
        play.play(
            song.get("notes", []),
            tempo=float(cfg.get("tempo", 1.0)),
            hold=float(cfg.get("hold", 0.08)),
            countdown=float(cfg.get("countdown", 0.0)),
            method=cfg.get("method", "postmessage"),
            window_title=cfg.get("window_title", ""),
            window_process=cfg.get("window_process", ""),
            window_class=cfg.get("window_class", "UnrealWindow"),
            start_offset=start_offset,
        )
    except Exception as e:
        print("回放异常：", e)
    finally:
        STATE["playing"] = False


@app.post("/api/play/start")
def play_start(body: dict | None = None):
    song = STATE["play_song"] or STATE["song"]
    if not song:
        # 自动加载 songs 里的第一个曲谱
        files = sorted(SONGS_DIR.glob("*.json"))
        if files:
            with open(files[0], "r", encoding="utf-8") as f:
                STATE["play_song"] = json.load(f)
            STATE["play_song_name"] = files[0].name
            song = STATE["play_song"]
    if not song:
        return JSONResponse({"error": "无曲谱，请先在计算页拖入音频生成，或上传曲谱"}, status_code=400)
    offset = float((body or {}).get("start_offset", 0.0))
    play.ctrl_stop()
    time.sleep(0.05)
    STATE["playing"] = True
    t = threading.Thread(target=_play_worker, kwargs={"start_offset": offset}, daemon=True)
    t.start()
    return {"ok": True}


@app.post("/api/play/seek")
def play_seek(body: dict | None = None):
    offset = float((body or {}).get("offset", 0.0))
    play.ctrl_seek(offset)
    return {"ok": True}


@app.post("/api/play/pause")
def play_pause():
    paused = play.ctrl_toggle_pause()
    return {"ok": True, "paused": paused}


@app.post("/api/play/stop")
def play_stop():
    play.ctrl_stop()
    STATE["playing"] = False
    return {"ok": True}


@app.post("/api/play/restart")
def play_restart():
    play.ctrl_stop()
    time.sleep(0.05)
    play.ctrl_reset()
    STATE["playing"] = True
    t = threading.Thread(target=_play_worker, kwargs={"start_offset": 0.0}, daemon=True)
    t.start()
    return {"ok": True}


@app.get("/api/status")
def status():
    song = STATE["play_song"] or STATE["song"]
    pos, total = play.ctrl_pos()
    return {
        "playing": STATE["playing"],
        "song_loaded": song is not None,
        "song_name": STATE.get("play_song_name") or STATE.get("song_name") or "",
        "note_count": len(song.get("notes", [])) if song else 0,
        "pos": pos,
        "total": total,
        "pressed": play.ctrl_pressed(),
        "countdown": play.ctrl_countdown(),
    }


# --------------------------------------------------------------------------- #
# 预览（浏览器内试听）
# --------------------------------------------------------------------------- #
@app.get("/api/preview")
def preview():
    if not STATE["song"]:
        return JSONResponse({"error": "无歌曲"}, status_code=400)
    cfg = STATE["config"]
    x = synth.render(
        STATE["song"], sr=48000, tempo=float(cfg.get("tempo", 1.0)),
        wave_type="piano", amp=0.4)
    out = INSTALL_DIR / "preview_cache.wav"
    synth.write_wav(str(out), x, 48000)
    return FileResponse(str(out), media_type="audio/wav",
                        filename="preview.wav")
