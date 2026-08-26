"""从音频中自动提取旋律：机器学习音高追踪 -> 量化为 3 音域 x 7 音 -> 音符序列。

默认使用 CREPE（深度卷积网络的单声部音高追踪，模型权重内置、离线可跑），
备选经典的自相关法。两种引擎都先做旋律频段带通滤波，再把逐帧基频量化为
最近的 C 大调目标音（低音 C3~B3 / 中音 C4~B4 / 高音 C5~B5），
最后合并相邻同音帧得到带起止时间的音符序列。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import wave

import numpy as np

from .notes import (
    NOTE_LEN,
    REGISTER_KEYS,
    REGISTERS,
    freq_to_midi,
    snap_midi,
)

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"

CREPE_SR = 16000      # CREPE 模型的训练采样率
CLASSIC_SR = 22050    # 经典引擎采样率


# --------------------------------------------------------------------------- #
# 解码
# --------------------------------------------------------------------------- #
def decode_to_wav(src: str, sr: int = CREPE_SR) -> str:
    """用 ffmpeg 把任意音频解码为单声道 16-bit PCM WAV，返回临时文件路径。"""
    fd, tmp = tempfile.mkstemp(suffix=".wav", prefix="melody_")
    os.close(fd)
    cmd = [
        FFMPEG, "-y", "-loglevel", "error",
        "-i", src, "-ac", "1", "-ar", str(sr), "-sample_fmt", "s16", tmp,
    ]
    subprocess.run(cmd, check=True)
    return tmp


def read_wav_mono(path: str):
    """读取 WAV 为单声道 float32 数组（归一化到 [-1, 1]），返回 (x, sr)。"""
    with wave.open(path, "rb") as w:
        nch = w.getnchannels()
        sw = w.getsampwidth()
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    if sw != 2:
        raise ValueError(f"需要 16-bit PCM，当前为 {sw * 8}-bit")
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if nch > 1:
        x = x.reshape(-1, nch).mean(axis=1)
    return x, sr


# --------------------------------------------------------------------------- #
# 频域带通
# --------------------------------------------------------------------------- #
def bandpass(x: np.ndarray, sr: int, low: float, high: float) -> np.ndarray:
    """频域软带通：突出 [low, high] 的旋律频段，抑制低音/打击乐与高频噪声。

    用升余弦做过渡带，避免砖墙滤波的振铃。"""
    X = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1.0 / sr)
    mask = np.ones_like(freqs)

    tlo = low * 0.7
    if tlo > 0:
        band = (freqs >= tlo) & (freqs < low)
        mask[band] = 0.5 - 0.5 * np.cos(np.pi * (freqs[band] - tlo) / max(low - tlo, 1e-6))
        mask[freqs < tlo] = 0.0

    thi = min(high * 1.4, sr / 2)
    band = (freqs > high) & (freqs <= thi)
    mask[band] = 0.5 + 0.5 * np.cos(np.pi * (freqs[band] - high) / max(thi - high, 1e-6))
    mask[freqs > thi] = 0.0

    return np.fft.irfft(X * mask, n=len(x))


# --------------------------------------------------------------------------- #
# 引擎一：经典自相关（备用）
# --------------------------------------------------------------------------- #
def _frame_f0(frame: np.ndarray, sr: int, fmin: float, fmax: float):
    """归一化自相关（FFT 法）估计单帧基频，返回 (f0, 置信度)。"""
    x = frame - frame.mean()
    n = len(x)
    nfft = 1 << (2 * n - 1).bit_length()          # >= 2n 的最小 2 的幂
    spec = np.fft.rfft(x, n=nfft)
    ac = np.fft.irfft(spec * np.conj(spec), n=nfft)[:nfft]
    energy = float(ac[0])
    if energy < 1e-8:
        return 0.0, 0.0
    ac = ac / energy

    lo = max(1, int(sr / fmax))
    hi = min(int(sr / fmin), len(ac) - 2)
    if hi <= lo:
        return 0.0, 0.0
    seg = ac[lo:hi + 1]
    k = int(np.argmax(seg))
    conf = float(seg[k])
    if 0 < k < len(seg) - 1:                      # 抛物线插值细化时延
        a, b, c = seg[k - 1], seg[k], seg[k + 1]
        denom = a - 2.0 * b + c
        if abs(denom) > 1e-12:
            delta = 0.5 * (a - c) / denom
            if -1.0 <= delta <= 1.0:
                k = k + delta
    f0 = sr / (lo + k)
    return f0, conf


def track_pitch_autocorr(x, sr, fmin=260.0, fmax=1000.0, win=2048, hop=512,
                         conf_thresh=0.6, smooth=5):
    """经典自相关分帧追踪基频，返回 (f0, voiced)。"""
    n = len(x)
    if n < win:
        raise ValueError("音频过短，无法提取旋律")
    nframes = (n - win) // hop + 1
    window = np.hanning(win)
    f0 = np.zeros(nframes, dtype=np.float64)
    conf = np.zeros(nframes, dtype=np.float64)
    rms = np.zeros(nframes, dtype=np.float64)

    for i in range(nframes):
        s = i * hop
        fr = x[s:s + win] * window
        rms[i] = float(np.sqrt(np.mean(fr * fr)))
        f0[i], conf[i] = _frame_f0(fr, sr, fmin, fmax)

    nonzero = rms[rms > 1e-6]
    rms_thresh = max(1e-4, float(np.percentile(nonzero, 15))) if nonzero.size else 1e-4
    voiced = (conf > conf_thresh) & (rms > rms_thresh)

    k = smooth // 2
    for i in range(nframes):
        lo, hi = max(0, i - k), min(nframes, i + k + 1)
        seg = f0[lo:hi][voiced[lo:hi]]
        med = float(np.median(seg)) if seg.size else 0.0
        if not voiced[i] or med <= 0.0:
            continue
        ratio = f0[i] / med
        if ratio > 1.7:
            f0[i] /= 2.0
        elif ratio < 0.6:
            f0[i] *= 2.0

    return f0, voiced


# --------------------------------------------------------------------------- #
# 引擎二：CREPE 深度学习（默认）
# --------------------------------------------------------------------------- #
def _resolve_device(device, torch):
    """把 auto/cuda/cpu 解析为实际设备，并校验 CUDA 可用性。"""
    if device == "auto":
        return "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError(
            "未检测到可用的 CUDA GPU（torch.cuda.is_available() 为 False），"
            "请改用 --device cpu")
    return device


def track_pitch_crepe(x, sr, fmin=260.0, fmax=1000.0, hop_ms=10.0,
                      periodicity_thresh=0.5, model="full", batch_size=None,
                      device="auto", decoder="argmax"):
    """用 CREPE 深度网络估计逐帧基频，返回 (f0, voiced)。

    decoder: argmax（GPU 向量化，快，默认）/ viterbi（更平滑但 CPU 逐帧、慢）。
    """
    import torch
    import torchcrepe

    device = _resolve_device(device, torch)
    if device == "cuda":
        print(f"[GPU] 使用 {torch.cuda.get_device_name(0)}", flush=True)
        if batch_size is None:
            batch_size = 1024
    else:
        print("[CPU] 未使用 GPU，使用 CPU 推理", flush=True)
        if batch_size is None:
            batch_size = 2048

    decoder_fn = (torchcrepe.decode.viterbi if decoder == "viterbi"
                  else torchcrepe.decode.argmax)

    hop = max(1, int(round(sr * hop_ms / 1000.0)))
    audio = torch.from_numpy(np.ascontiguousarray(x, dtype=np.float32)).unsqueeze(0)
    with torch.no_grad():
        while True:      # 显存不足时自动减半批大小重试
            try:
                f0, periodicity = torchcrepe.predict(
                    audio, sr, hop_length=hop, fmin=fmin, fmax=fmax, model=model,
                    batch_size=batch_size, device=device, return_periodicity=True,
                    decoder=decoder_fn,
                )
                break
            except torch.cuda.OutOfMemoryError:
                if device != "cuda" or batch_size <= 64:
                    raise
                batch_size = max(64, batch_size // 2)
                torch.cuda.empty_cache()
                print(f"[GPU] 显存不足，批大小降为 {batch_size} 重试", flush=True)
    f0 = f0.detach().cpu().numpy().reshape(-1).astype(np.float64)
    periodicity = periodicity.detach().cpu().numpy().reshape(-1).astype(np.float64)
    voiced = (periodicity > periodicity_thresh) & (f0 > fmin)
    return f0, voiced


# --------------------------------------------------------------------------- #
# 量化 + 建音符
# --------------------------------------------------------------------------- #
def _fill_short_gaps(voiced, hop, sr, max_gap=0.35):
    """把短于 max_gap 的无声间隙视为同一句（填充为 voiced），避免呼吸切断旋律。"""
    filled = voiced.copy()
    n = len(voiced)
    gap_frames = max(1, int(max_gap * sr / hop))
    i = 0
    while i < n:
        if filled[i]:
            i += 1
            continue
        j = i
        while j < n and not filled[j]:
            j += 1
        if 0 < i and j < n and 0 < (j - i) <= gap_frames:
            filled[i:j] = True
        i = j
    return filled


def _rdp_simplify(midi, epsilon):
    """Ramer-Douglas-Peucker 曲线简化：返回音高曲线的关键转折点下标（已排序）。

    epsilon 为容差（半音）：只保留偏离直线超过 epsilon 的点，即曲线的"骨架顶点"。
    """
    n = len(midi)
    if n < 3:
        return list(range(n))
    keep = {0, n - 1}

    def rec(lo, hi):
        if hi <= lo + 1:
            return
        max_d, max_i = -1.0, lo
        for i in range(lo + 1, hi):
            t = (i - lo) / (hi - lo)
            d = abs(midi[i] - (midi[lo] + t * (midi[hi] - midi[lo])))
            if d > max_d:
                max_d, max_i = d, i
        if max_d > epsilon:
            rec(lo, max_i)
            keep.add(max_i)
            rec(max_i, hi)

    rec(0, n - 1)
    return sorted(keep)


def _contour_notes(f0, voiced, sr, hop, min_duration=0.10, min_prominence=2.0,
                   smooth_win=61):
    """轮廓法：把旋律看作一条音高曲线，音符放在曲线的转折点（局部极值）与句首。

    先重度平滑（中值 + Savitzky-Golay）去掉颤音/快速抖动，再对平滑曲线找转折点，
    只保留音高变化显著的转折点，从而得到稀疏但可辨识的旋律骨架。
    """
    import scipy.signal as sig

    n = len(f0)
    if n == 0:
        return []

    filled = _fill_short_gaps(voiced, hop, sr)

    notes = []
    i = 0
    while i < n:
        if not filled[i]:
            i += 1
            continue
        j = i
        while j < n and filled[j]:
            j += 1
        if (j - i) * hop / sr < 0.25:      # 丢弃过短的小段（前奏/呼吸噪声）
            i = j
            continue

        midi = np.array([freq_to_midi(float(f0[k])) if f0[k] > 0 else np.nan
                         for k in range(i, j)])
        # 句内 NaN 线性插值
        xs = np.arange(len(midi))
        ok = ~np.isnan(midi)
        if int(ok.sum()) < 2:
            i = j
            continue
        midi = np.interp(xs, xs[ok], midi[ok])

        # 重度平滑：先中值去野值，再 Savitzky-Golay 保形平滑
        if len(midi) >= 11:
            midi = sig.medfilt(midi, kernel_size=11)
        w = min(smooth_win, len(midi) - (1 if len(midi) % 2 == 0 else 0))
        if w >= 5 and w % 2 == 1:
            midi = sig.savgol_filter(midi, w, 3)

        # 曲线简化：保留最能代表曲线形状的转折点（骨架顶点）
        kept = _rdp_simplify(midi, min_prominence)

        for ii, k in enumerate(kept):
            end_k = kept[ii + 1] if ii + 1 < len(kept) else len(midi) - 1
            start = (i + k) * hop / sr
            end = (i + end_k) * hop / sr
            info = snap_midi(midi[k])
            info["start"] = round(start, 4)
            info["duration"] = round(max(min_duration, end - start), 4)
            notes.append(info)
        i = j
    return notes


def _merge_gaps(notes, merge_gap):
    """合并被短暂静音切开的同音音符（间隙 <= merge_gap 时视为一个持续音）。"""
    out = []
    for n in notes:
        if out and out[-1]["midi"] == n["midi"]:
            prev = out[-1]
            prev_end = prev["start"] + prev["duration"]
            if n["start"] - prev_end <= merge_gap:
                prev["duration"] = round(n["start"] + n["duration"] - prev["start"], 4)
                continue
        out.append(n)
    return out


def _snap_and_build(f0, voiced, sr, hop, min_duration, merge_gap, smooth_frames=5):
    """把逐帧基频量化为最近目标音，合并相邻同音帧得到音符序列。"""
    n = len(f0)
    snapped = np.full(n, -1, dtype=np.int32)
    for i in range(n):
        if voiced[i] and f0[i] > 0:
            snapped[i] = snap_midi(freq_to_midi(float(f0[i])))["midi"]

    # 中值平滑，消除颤音/量化边界抖动导致的碎音
    k = max(1, smooth_frames // 2)
    smoothed = snapped.copy()
    for i in range(n):
        lo, hi = max(0, i - k), min(n, i + k + 1)
        seg = snapped[lo:hi]
        valid = seg[seg >= 0]
        if valid.size:
            smoothed[i] = int(np.median(valid))

    notes = []
    i = 0
    while i < n:
        midi = int(smoothed[i])
        if midi < 0:
            i += 1
            continue
        j = i
        while j < n and smoothed[j] == midi:
            j += 1
        start = i * hop / sr
        duration = (j - i) * hop / sr
        if duration >= min_duration:
            info = snap_midi(midi)
            info["start"] = round(start, 4)
            info["duration"] = round(duration, 4)
            notes.append(info)
        i = j
    return _merge_gaps(notes, merge_gap)


def extract_notes(x, sr, engine="crepe", fmin=260.0, fmax=1000.0,
                  win=2048, hop=512, hop_ms=10.0, min_duration=0.10,
                  merge_gap=0.15, conf_thresh=0.6, periodicity_thresh=0.5,
                  smooth=5, smooth_frames=5, min_prominence=2.0,
                  model="full", batch_size=None, device="auto", decoder="argmax"):
    """从采样数组提取音符序列（engine: crepe | autocorr）。"""
    if engine == "crepe":
        hop = max(1, int(round(sr * hop_ms / 1000.0)))
        f0, voiced = track_pitch_crepe(
            x, sr, fmin, fmax, hop_ms, periodicity_thresh, model,
            batch_size, device, decoder)
    else:
        f0, voiced = track_pitch_autocorr(
            x, sr, fmin, fmax, win, hop, conf_thresh, smooth)
    return _contour_notes(f0, voiced, sr, hop, min_duration=min_duration,
                          min_prominence=min_prominence)


def _estimate_chords(audio_path, hop_time=0.5):
    """估计和弦并把每个和弦映射到低音区按键，合并相邻同和弦，返回事件列表。"""
    from . import chords as chords_mod

    raw = chords_mod.estimate_chords(audio_path, hop_time=hop_time)
    out = []
    for start, name in raw:
        if out and out[-1]["chord"] == name:
            out[-1]["duration"] = round(start + hop_time - out[-1]["start"], 2)
            continue
        out.append({
            "start": round(start, 2),
            "duration": round(hop_time, 2),
            "chord": name,
            "keys": chords_mod.chord_to_keys(name, "low"),
        })
    return out


def _merge_same_pitch(notes, gap):
    """合并同音音符：同一音高、始末间隙 <= gap 的相邻音符合并成一个（复音感知）。

    gap 取一个音乐时长（如十六分音符），用于把被 basic-pitch 切碎的持续音拼回。
    """
    out = []
    last = {}  # midi -> out 中的下标
    for n in notes:
        midi = n["midi"]
        if midi in last:
            prev = out[last[midi]]
            prev_end = prev["start"] + prev["duration"]
            if n["start"] - prev_end <= gap:
                prev["duration"] = round(n["start"] + n["duration"] - prev["start"], 4)
                continue
        out.append(n)
        last[midi] = len(out) - 1
    return out


def _map_pitch(pitch, median_octave=3):
    """把（已移调）音高映射到 21 键：按 C 大调音级 + 绝对八度折叠到 C2~B4。

    C2~B2 -> 低音，C3~B3 -> 中音，C4~B4 -> 高音（对齐游戏古琴音域）；
    超出该范围的音折叠八度。
    """
    from .notes import (
        DEGREE_NAMES, DEGREE_OFFSETS, NOTE_NAMES,
        REGISTER_KEYS, REGISTER_LABELS, REGISTERS,
    )
    pitch = float(pitch)
    pc = pitch % 12.0
    best_deg, best_d = 0, 99.0
    for deg, off in enumerate(DEGREE_OFFSETS):
        d = min(abs(pc - off), 12.0 - abs(pc - off))
        if d < best_d:
            best_d, best_deg = d, deg
    octave_idx = int(round((pitch - DEGREE_OFFSETS[best_deg]) / 12.0))  # = midi // 12
    # 中音基准为 C3（midi//12 = 4），折叠到低/中/高三个八度
    rel = max(-1, min(1, octave_idx - 4))
    register = REGISTERS[rel + 1]
    folded_idx = 4 + rel
    midi = folded_idx * 12 + DEGREE_OFFSETS[best_deg]
    sci_octave = folded_idx - 1
    return {
        "register": register,
        "register_label": REGISTER_LABELS[register],
        "degree": best_deg + 1,
        "degree_name": DEGREE_NAMES[best_deg],
        "midi": midi,
        "note": NOTE_NAMES[best_deg] + str(sci_octave),
        "freq": round(440.0 * (2.0 ** ((midi - 69) / 12.0)), 3),
        "key": REGISTER_KEYS[register][best_deg],
    }


def _otsu_threshold(values):
    """一维 Otsu 自动阈值：把一列响度值分成「弱 / 响」两类，返回分界阈值。"""
    values = np.asarray(values, dtype=np.float64)
    values = values[np.isfinite(values) & (values > 0)]
    if values.size < 2:
        return float(values.max()) if values.size else 0.0
    lo, hi = float(values.min()), float(values.max())
    if hi - lo < 1e-9:
        return hi
    hist, edges = np.histogram(values, bins=64, range=(lo, hi))
    total = float(hist.sum())
    centers = (edges[:-1] + edges[1:]) / 2.0
    sum_all = float((hist * centers).sum())
    sum_b, w_b = 0.0, 0.0
    best_var, best_t = -1.0, (lo + hi) / 2.0
    for i in range(len(hist)):
        w_b += hist[i]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += hist[i] * centers[i]
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        var_b = w_b * w_f * (m_b - m_f) ** 2
        if var_b > best_var:
            best_var, best_t = var_b, centers[i]
    return float(best_t)


def _vocal_loudness_filter(events, hop=0.25, smooth=7):
    """可选增强：按总体响度把时间轴分为「伴奏段 / 人声段」。

    - 伴奏段（响度低）：所有音符正常输出；
    - 人声段（响度高）：只保留 amplitude 高于人声段中位数的音符（人声更响，
      伴奏和声被滤掉）。

    events 为 basic-pitch 的 note_events 行序列 [(start, end, pitch, amp, bends), ...]，
    返回同结构的列表。
    """
    events = list(events)
    if len(events) < 3:
        return events

    def amp_of(e):
        try:
            a = float(e[3])
            return a if np.isfinite(a) else 0.0
        except Exception:
            return 0.0

    starts = np.array([float(e[0]) for e in events])
    ends = np.array([float(e[1]) for e in events])
    amps = np.array([amp_of(e) for e in events])
    duration = float(ends.max())
    n = max(1, int(duration / hop) + 1)

    # 响度包络：每个时间格子的 amplitude 总和
    env = np.zeros(n, dtype=np.float64)
    for s, en, a in zip(starts, ends, amps):
        i0 = max(0, int(s / hop))
        i1 = min(n - 1, int(en / hop))
        env[i0:i1 + 1] += a
    if env.max() <= 1e-9:
        return events

    # 滑动中值平滑，消除段边界抖动
    if smooth > 1:
        half = smooth // 2
        sm = env.copy()
        for i in range(n):
            lo, hi = max(0, i - half), min(n, i + half + 1)
            sm[i] = float(np.median(env[lo:hi]))
        env = sm

    thr = _otsu_threshold(env)
    loud = env > thr
    mids = (starts + ends) / 2.0
    idx = np.clip((mids / hop).astype(int), 0, n - 1)
    is_vocal = loud[idx]

    vocal_amps = amps[is_vocal]
    amp_thr = float(np.median(vocal_amps)) if vocal_amps.size else 0.0

    out = [e for e, vocal, a in zip(events, is_vocal, amps)
           if (not vocal) or (a > amp_thr)]
    if not out:      # 保底：至少保留响度最高的那个音符
        out = [max(events, key=amp_of)]
    return out


def _vocal_octave_shift(events, shift=0, high_thresh=60.0):
    """检测人声主要分布音区（amplitude 加权中位数）。

    若加权中位数落在高音区（>= high_thresh，默认 C4），说明人声大部分在高音，
    返回 -12（整首下降一个八度）；否则返回 0（不变）。
    """
    pitches = []
    weights = []
    for e in events:
        try:
            a = float(e[3])
        except Exception:
            continue
        if not np.isfinite(a) or a <= 0:
            continue
        pitches.append(float(e[2]) + shift)
        weights.append(a)
    if not pitches:
        return 0
    pitches = np.array(pitches, dtype=np.float64)
    weights = np.array(weights, dtype=np.float64)
    order = np.argsort(pitches)
    ps = pitches[order]
    ws = weights[order]
    cum = np.cumsum(ws)
    median_pitch = float(ps[np.searchsorted(cum, cum[-1] / 2.0)])
    return -12 if median_pitch >= high_thresh else 0


def _extract_basicpitch(audio_path, transpose="auto", adaptive=True, merge_gap=0.12,
                        vocal_enhance=True, vocal_range_shift=True, merge_same=True):
    """Basic Pitch 直出：默认参数（与官方 demo 一致），仅做移调 + 映射到 21 键。

    transpose: "auto"=自动检测调性并移到 C 大调 / 0 或 None=不移调 / 整数=手动移调半音。
    adaptive: True=按音域自适应折叠八度（方案 D），False=固定 C3~B5。
    merge_gap: 同音音符始末间隙合并阈值（秒），<= 该值则合并为一个音符。
    merge_same: True=对相邻同音音符做同声合并（False 则跳过合并）。
    vocal_enhance: True=按总体响度区分伴奏段/人声段，人声段只保留响度更大的音符。
    vocal_range_shift: True=自动检测人声主要音区，若主要在高音则整首降一个八度，并丢弃降八度后低于 C2 的低音。
    """
    from basic_pitch.inference import predict
    from .chords import PITCHES, detect_tonic

    shift = 0
    if transpose == "auto":
        tonic, quality = detect_tonic(audio_path)
        shift = (0 - tonic) % 12
        print(f"[调性] 检测主音 {PITCHES[tonic]}{'' if quality == 'major' else 'm'}"
              f"，移调 {shift} 半音 -> C 大调", flush=True)
    elif transpose:
        shift = int(round(transpose))

    print("Basic Pitch 推理中（约 10~30 秒）...", flush=True)
    _, _, note_events = predict(audio_path)
    print(f"Basic Pitch 输出 {len(note_events)} 个音符事件", flush=True)

    if vocal_enhance:
        before = len(note_events)
        note_events = _vocal_loudness_filter(note_events)
        print(f"[人声增强] 按总体响度分段过滤：{before} -> {len(note_events)} 个事件", flush=True)

    # 自动人声范围：主要在高音则整首降一个八度（在音域映射之前）
    oct_shift = 0
    if vocal_range_shift:
        oct_shift = _vocal_octave_shift(note_events, shift)
        if oct_shift != 0:
            print("[人声范围] 人声主要分布在高音区，整首下降一个八度", flush=True)

    notes = []
    dropped = 0
    for start, end, pitch, amp, bends in note_events:
        p = float(pitch) + shift + oct_shift
        if oct_shift != 0 and p < 36.0:      # 降八度后低于 C2：多为 bass 和声，直接丢弃
            dropped += 1
            continue
        info = _map_pitch(p) if adaptive else snap_midi(p)
        info["start"] = round(start, 4)
        info["duration"] = round(end - start, 4)
        notes.append(info)
    if dropped:
        print(f"[人声范围] 丢弃 {dropped} 个低音事件（降八度后低于 C2）", flush=True)
    notes.sort(key=lambda n: n["start"])
    if merge_same and merge_gap > 0:
        before = len(notes)
        notes = _merge_same_pitch(notes, merge_gap)
        print(f"[合并] 同音间隙 <= {merge_gap}s 合并：{before} -> {len(notes)} 个音符", flush=True)
    # 固定块长度：古琴等弹拨类按键时长与音符时长无关
    for n in notes:
        n["duration"] = NOTE_LEN
    return notes


def _extract_contour(audio_path, sr=None, engine="crepe", fmin=260.0, fmax=1000.0,
                     win=2048, hop=512, hop_ms=10.0, min_duration=0.10,
                     merge_gap=0.15, conf_thresh=0.6, periodicity_thresh=0.5,
                     smooth=5, smooth_frames=5, min_prominence=2.0,
                     model="full", batch_size=None, device="auto", decoder="argmax",
                     separate=True, separate_model="htdemucs", shifts=1):
    """CREPE/自相关 轮廓法提取，返回 (notes, duration, sr)。"""
    if sr is None:
        sr = CREPE_SR if engine == "crepe" else CLASSIC_SR

    wav = None
    try:
        if separate and engine == "crepe":
            from .separate import separate_vocals
            x, sr = separate_vocals(audio_path, separate_model, device=device,
                                    shifts=shifts, sr_out=CREPE_SR)
        else:
            wav = decode_to_wav(audio_path, sr)
            x, sr = read_wav_mono(wav)

        x = bandpass(x, sr, fmin, fmax)
        notes = extract_notes(
            x, sr, engine=engine, fmin=fmin, fmax=fmax,
            win=win, hop=hop, hop_ms=hop_ms, min_duration=min_duration,
            merge_gap=merge_gap, conf_thresh=conf_thresh,
            periodicity_thresh=periodicity_thresh,
            smooth=smooth, smooth_frames=smooth_frames,
            min_prominence=min_prominence, model=model,
            batch_size=batch_size, device=device, decoder=decoder,
        )
        duration = round(len(x) / sr, 3)
    finally:
        if wav:
            try:
                os.remove(wav)
            except OSError:
                pass
    return notes, duration, sr


def extract_melody(audio_path, sr=None, engine="basicpitch", fmin=260.0, fmax=1000.0,
                   win=2048, hop=512, hop_ms=10.0, min_duration=0.10,
                   merge_gap=0.12, conf_thresh=0.6, periodicity_thresh=0.5,
                   smooth=5, smooth_frames=5, min_prominence=2.0,
                   model="full", batch_size=None, device="auto", decoder="argmax",
                   separate=True, separate_model="htdemucs", shifts=1, chords=True,
                   chord_hop=2.0, transpose="auto", adaptive=True,
                   vocal_enhance=True, vocal_range_shift=True, merge_same=True):
    """完整提取流程，返回可直接 JSON 序列化的字典。

    engine: basicpitch（默认，Spotify 音频转 MIDI，默认参数直出）/ crepe / autocorr。
    vocal_enhance: 仅 basicpitch 生效——按总体响度区分伴奏/人声段，人声段只保留响度更大的音符。
    """
    if engine == "basicpitch":
        notes = _extract_basicpitch(audio_path, transpose=transpose, adaptive=adaptive,
                                    merge_gap=merge_gap, vocal_enhance=vocal_enhance,
                                    vocal_range_shift=vocal_range_shift, merge_same=merge_same)
        try:
            import librosa
            duration = round(float(librosa.get_duration(filename=audio_path)), 3)
        except Exception:
            duration = 0.0
        sr = 22050
        chord_list = []      # 直接用 basic-pitch，不用自定义和弦
    else:
        notes, duration, sr = _extract_contour(
            audio_path, sr=sr, engine=engine, fmin=fmin, fmax=fmax,
            win=win, hop=hop, hop_ms=hop_ms, min_duration=min_duration,
            merge_gap=merge_gap, conf_thresh=conf_thresh,
            periodicity_thresh=periodicity_thresh, smooth=smooth,
            smooth_frames=smooth_frames, min_prominence=min_prominence,
            model=model, batch_size=batch_size, device=device, decoder=decoder,
            separate=separate, separate_model=separate_model, shifts=shifts)
        chord_list = _estimate_chords(audio_path, chord_hop) if chords else []

    counts = {r: 0 for r in REGISTERS}
    for n in notes:
        counts[n["register"]] += 1

    return {
        "meta": {
            "source": os.path.basename(audio_path),
            "sample_rate": sr,
            "duration_seconds": duration,
            "total_notes": len(notes),
            "note_counts": counts,
            "engine": engine,
            "model": ("basic-pitch" if engine == "basicpitch"
                      else (model if engine == "crepe" else None)),
            "separated": bool(separate and engine != "basicpitch"),
            "separate_model": separate_model if (separate and engine != "basicpitch") else None,
            "fmin": fmin if engine != "basicpitch" else None,
            "fmax": fmax if engine != "basicpitch" else None,
            "min_duration": min_duration if engine != "basicpitch" else None,
            "chord_count": len(chord_list),
            "vocal_enhance": bool(vocal_enhance and engine == "basicpitch"),
            "vocal_range_shift": bool(vocal_range_shift and engine == "basicpitch"),
            "merge_same": bool(merge_same and engine == "basicpitch"),
            "scale": "C 大调 (do re mi fa sol la si)",
        },
        "mapping": {
            "high": REGISTER_KEYS["high"],
            "mid": REGISTER_KEYS["mid"],
            "low": REGISTER_KEYS["low"],
        },
        "notes": notes,
        "chords": chord_list,
    }
