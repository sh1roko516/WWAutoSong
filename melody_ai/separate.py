"""人声/旋律分离（Demucs）。

用 Demucs 把完整混音分离成 鼓/贝斯/其他/人声 四轨，取人声轨后再追踪旋律，
从而避免单声部追踪器被低音、打击乐、伴奏带偏。模型权重从 HuggingFace
镜像（hf-mirror.com）下载，首次运行会缓存到本机。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import wave

import numpy as np

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
HF_ENDPOINT = "https://hf-mirror.com"

# demucs 输出源顺序
SOURCES = ["drums", "bass", "other", "vocals"]


def _ensure_hf_endpoint():
    if os.environ.get("HF_ENDPOINT") != HF_ENDPOINT:
        os.environ["HF_ENDPOINT"] = HF_ENDPOINT


def _decode_stereo(src: str, sr: int = 44100) -> str:
    """用 ffmpeg 解码为立体声 16-bit PCM WAV，返回临时文件路径。"""
    fd, tmp = tempfile.mkstemp(suffix=".wav", prefix="demucs_")
    os.close(fd)
    cmd = [
        FFMPEG, "-y", "-loglevel", "error",
        "-i", src, "-ac", "2", "-ar", str(sr), "-sample_fmt", "s16", tmp,
    ]
    subprocess.run(cmd, check=True)
    return tmp


def _read_wav(path: str):
    """读取 WAV 为 float32 数组 (样本, 声道)，返回 (x, sr)。"""
    with wave.open(path, "rb") as w:
        nch = w.getnchannels()
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    x = x.reshape(-1, nch)
    return x, sr


def separate_vocals(audio_path: str, model_name: str = "htdemucs",
                    device: str = "auto", shifts: int = 1,
                    sr_out: int = 16000):
    """分离人声，返回 (vocals_mono, sr_out)。device: auto/cuda/cpu。"""
    import torch
    import torchaudio.functional as AF
    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda" and not torch.cuda.is_available():
        print("[分离] 无可用 GPU，回退到 CPU（会较慢）", flush=True)
        device = "cpu"

    _ensure_hf_endpoint()

    wav = _decode_stereo(audio_path, 44100)
    try:
        x, sr = _read_wav(wav)          # (N, 2)
    finally:
        try:
            os.remove(wav)
        except OSError:
            pass

    mix = torch.from_numpy(np.ascontiguousarray(x.T, dtype=np.float32)).unsqueeze(0)  # (1,2,N)

    print(f"[分离] 加载 Demucs 模型 {model_name}（首次会从 hf-mirror 下载）...", flush=True)
    model = get_model(model_name)
    model.eval()

    print(f"[分离] 正在分离人声（device={device}, shifts={shifts}）...", flush=True)
    with torch.no_grad():
        sources = apply_model(model, mix, device=device, shifts=shifts,
                              split=True, overlap=0.25, progress=True)
    # sources: (1, 4, 2, N) -> 人声为第 3 源
    vocals = sources[0, SOURCES.index("vocals")].mean(dim=0)  # (N,) 单声道

    if sr_out != sr:
        wf = torch.from_numpy(vocals.detach().cpu().numpy()).unsqueeze(0)
        wf = AF.resample(wf, sr, sr_out)
        vocals = wf.squeeze(0)

    out = vocals.detach().cpu().numpy().astype(np.float32)
    # 归一化峰值，避免过载
    peak = float(np.max(np.abs(out))) if out.size else 0.0
    if peak > 1e-6:
        out = out / peak
    return out, sr_out
