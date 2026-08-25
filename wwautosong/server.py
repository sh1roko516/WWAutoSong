"""WWAutoSong Web 服务（FastAPI）：计算 / 编辑 / 回放 的后端 API。"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from fastapi import FastAPI, File, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config as config_mod
from . import extract, play, synth
from .notes import KEY_TO_INFO

WEB_DIR = Path(__file__).parent / "web"
INSTALL_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = INSTALL_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

app = FastAPI(title="WWAutoSong")

STATE = {
    "song": None,
    "song_path": None,
    "playing": False,
    "config": config_mod.load(),
}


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


# --------------------------------------------------------------------------- #
# 映射（21 键 -> 音符信息）
# --------------------------------------------------------------------------- #
@app.get("/api/mapping")
def get_mapping():
    return {"keys": KEY_TO_INFO}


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
        merge_gap=float(cfg.get("merge_gap", 0.12)),
        fmin=float(cfg.get("fmin", 260.0)),
        fmax=float(cfg.get("fmax", 1000.0)),
        min_duration=float(cfg.get("min_duration", 0.10)),
    )
    song = extract.extract_melody(str(tmp), **kwargs)
    STATE["song"] = song
    STATE["song_path"] = None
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
    path = body.get("path") or STATE.get("song_path") or str(INSTALL_DIR / "melody.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(STATE["song"], f, ensure_ascii=False, indent=2)
    STATE["song_path"] = path
    return {"ok": True, "path": path}


@app.post("/api/song/open")
def open_song(body: dict):
    path = body["path"]
    with open(path, "r", encoding="utf-8") as f:
        STATE["song"] = json.load(f)
    STATE["song_path"] = path
    return STATE["song"]


@app.get("/api/song/list")
def list_songs():
    """列出安装目录下的 *.json 旋律文件，供编辑器打开。"""
    files = []
    for p in sorted(INSTALL_DIR.glob("*.json")):
        if p.name == "config.json":
            continue
        files.append({"name": p.name, "path": str(p)})
    return {"files": files}


# --------------------------------------------------------------------------- #
# 回放
# --------------------------------------------------------------------------- #
def _play_worker():
    cfg = STATE["config"]
    song = STATE["song"] or {}
    try:
        play.play(
            song.get("notes", []),
            tempo=float(cfg.get("tempo", 1.0)),
            hold=float(cfg.get("hold", 0.08)),
            countdown=float(cfg.get("countdown", 0.0)),
            method=cfg.get("method", "scan"),
        )
    except Exception as e:
        print("回放异常：", e)
    finally:
        STATE["playing"] = False


@app.post("/api/play/start")
def play_start():
    if not STATE["song"]:
        return JSONResponse({"error": "无歌曲"}, status_code=400)
    play.ctrl_stop()          # 停止当前
    time.sleep(0.05)
    STATE["playing"] = True
    t = threading.Thread(target=_play_worker, daemon=True)
    t.start()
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
    t = threading.Thread(target=_play_worker, daemon=True)
    t.start()
    return {"ok": True}


@app.get("/api/status")
def status():
    song = STATE["song"]
    return {
        "playing": STATE["playing"],
        "song_loaded": song is not None,
        "note_count": len(song.get("notes", [])) if song else 0,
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
        STATE["song"], sr=44100, tempo=float(cfg.get("tempo", 1.0)),
        wave_type="piano", amp=0.4)
    out = INSTALL_DIR / "preview_cache.wav"
    synth.write_wav(str(out), x, 44100)
    return FileResponse(str(out), media_type="audio/wav",
                        filename="preview.wav")
