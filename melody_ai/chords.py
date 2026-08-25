"""和弦估计与映射：为旋律配和声伴奏，让弹奏更像双手弹钢琴。"""

from __future__ import annotations

import numpy as np

PITCHES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def _template(root: int, intervals):
    v = np.zeros(12, dtype=np.float32)
    for i in intervals:
        v[(root + i) % 12] = 1.0
    return v


def _build_templates():
    tmpl, names = [], []
    for r in range(12):
        tmpl.append(_template(r, [0, 4, 7])); names.append(PITCHES[r])       # 大调
    for r in range(12):
        tmpl.append(_template(r, [0, 3, 7])); names.append(PITCHES[r] + "m")  # 小调
    return np.stack(tmpl).astype(np.float32), names


_TEMPLATES, _TEMPLATE_NAMES = _build_templates()


def estimate_chords(audio_path: str, sr: int = 22050, hop_time: float = 0.5,
                    smooth: int = 5):
    """估计整曲每 hop_time 秒的和弦，返回 [(start_seconds, chord_name)]。

    对和弦序列做中值平滑，抑制逐帧抖动。"""
    import librosa

    y, sr = librosa.load(audio_path, sr=sr, mono=True)
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=512)
    # 每帧归一化
    chroma = chroma / np.maximum(chroma.sum(axis=0, keepdims=True), 1e-8)
    times = librosa.frames_to_time(np.arange(chroma.shape[1]), sr=sr, hop_length=512)

    names = []
    starts = []
    t = 0.0
    end = float(times[-1])
    while t < end:
        mask = (times >= t) & (times < t + hop_time)
        if int(mask.sum()) == 0:
            t += hop_time
            continue
        seg = chroma[:, mask].mean(axis=1)
        scores = _TEMPLATES @ seg
        idx = int(np.argmax(scores))
        starts.append(round(t, 2))
        names.append(_TEMPLATE_NAMES[idx])
        t += hop_time

    # 中值平滑和弦序列
    idx = np.array([_TEMPLATE_NAMES.index(n) for n in names])
    k = max(1, smooth // 2)
    smoothed = idx.copy()
    for i in range(len(idx)):
        lo, hi = max(0, i - k), min(len(idx), i + k + 1)
        smoothed[i] = int(np.median(idx[lo:hi]))
    return [(starts[i], _TEMPLATE_NAMES[int(smoothed[i])]) for i in range(len(idx))]


# Krumhansl-Schmuckler 调性模板（大调 / 小调）
_MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09,
                           2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53,
                           2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def detect_tonic(audio_path: str, sr: int = 22050):
    """用 Krumhansl-Schmuckler 调性检测估计主音，返回 (tonic_pc, quality)。

    tonic_pc: 0~11（0=C, 1=C# ... 11=B）；quality: 'major' / 'minor'。
    """
    import librosa

    y, sr = librosa.load(audio_path, sr=sr, mono=True)
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr)
    mean = chroma.mean(axis=1)

    best_score, best = -1.0, (0, "major")
    for i in range(12):
        s_maj = float(np.corrcoef(mean, np.roll(_MAJOR_PROFILE, i))[0, 1])
        s_min = float(np.corrcoef(mean, np.roll(_MINOR_PROFILE, i))[0, 1])
        if s_maj > best_score:
            best_score, best = s_maj, (i, "major")
        if s_min > best_score:
            best_score, best = s_min, (i, "minor")
    return best


def chord_to_keys(chord_name: str, register: str = "low"):
    """把和弦映射到按键（在指定音域内取和弦音，量化为 C 大调）。"""
    from .notes import REGISTER_TONIC, snap_midi

    root = chord_name[:-1] if chord_name.endswith("m") else chord_name
    intervals = [0, 3, 7] if chord_name.endswith("m") else [0, 4, 7]
    root_pc = PITCHES.index(root)
    tonic = REGISTER_TONIC.get(register, 48)

    keys = []
    for iv in intervals:
        pc = (root_pc + iv) % 12
        # 该音级放在音域主音附近（同八度内），再吸附到最近的 C 大调音
        midi = tonic + (pc if pc >= (tonic % 12) else pc + 12)
        info = snap_midi(midi)
        keys.append(info["key"])
    # 去重保序
    seen = []
    for k in keys:
        if k not in seen:
            seen.append(k)
    return seen
