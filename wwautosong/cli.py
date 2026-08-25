"""命令行入口。"""

from __future__ import annotations

import argparse
import json

from . import extract, play, synth


def extract_main(argv=None):
    p = argparse.ArgumentParser(
        prog="extract-melody",
        description="AI 提取歌曲旋律：低/中/高三个音域各 7 个音，保存为 JSON。",
    )
    p.add_argument("audio", help="输入音频文件（flac/mp3/wav 等 ffmpeg 支持的格式）")
    p.add_argument("-o", "--output", default="melody.json", help="输出 JSON 路径")
    p.add_argument("--engine", choices=["basicpitch", "crepe", "autocorr"], default="basicpitch",
                   help="提取引擎：basicpitch=Spotify 音频转MIDI(默认) / crepe=深度学习 / autocorr=经典自相关")
    p.add_argument("--model", choices=["full", "tiny"], default="full",
                   help="CREPE 模型：full=精度高 / tiny=速度快")
    p.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto",
                   help="推理设备：auto=有 GPU 用 GPU / cuda=强制 GPU / cpu=强制 CPU")
    p.add_argument("--decoder", choices=["argmax", "viterbi"], default="argmax",
                   help="CREPE 解码器：argmax=快(默认) / viterbi=更平滑但慢")
    p.add_argument("--batch-size", type=int, default=None,
                   help="CREPE 批大小（默认 GPU=1024 / CPU=2048，显存不足会自动减半）")
    p.add_argument("--sr", type=int, default=None,
                   help="分析采样率（默认按引擎：crepe=16000, autocorr=22050）")
    p.add_argument("--fmin", type=float, default=260.0, help="最低频率 Hz（默认 260，过低会混入低音伴奏）")
    p.add_argument("--fmax", type=float, default=1000.0, help="最高频率 Hz（默认 1000）")
    p.add_argument("--min-dur", type=float, default=0.10, help="最短音符时长秒（默认 0.10，过滤碎音）")
    p.add_argument("--merge-gap", type=float, default=0.12,
                   help="同音音符始末间隙合并阈值秒（默认 0.12≈十六分音符；0=不合并）")
    p.add_argument("--periodicity", type=float, default=0.5, help="CREPE 置信度阈值 0~1（默认 0.5）")
    p.add_argument("--conf", type=float, default=0.6, help="自相关置信度阈值 0~1（仅 autocorr）")
    p.add_argument("--no-separate", action="store_true",
                   help="不做人声分离（直接对原始混音追踪，更快但更碎更乱）")
    p.add_argument("--separate-model", choices=["htdemucs", "htdemucs_ft"], default="htdemucs",
                   help="Demucs 分离模型：htdemucs(默认,快) / htdemucs_ft(更准但慢约4倍)")
    p.add_argument("--shifts", type=int, default=1, help="分离 shift-trick 次数（默认 1，越大越稳但更慢）")
    p.add_argument("--prominence", type=float, default=2.0,
                   help="转折点最小音高差（半音，默认 2.0；越小音符越多越碎）")
    p.add_argument("--no-chords", action="store_true", help="不估计和弦伴奏（只输出旋律）")
    p.add_argument("--chord-hop", type=float, default=2.0, help="和弦估计时间间隔秒（默认 2.0）")
    p.add_argument("--no-auto-key", action="store_true",
                   help="关闭自动调性检测/移调（保持原调直接映射到 C 大调）")
    p.add_argument("--transpose", type=int, default=None,
                   help="手动移调半音数（覆盖自动检测；正=升，负=降）")
    p.add_argument("--no-adaptive-octave", action="store_true",
                   help="关闭音域自适应八度折叠（固定映射到 C3~B5）")
    args = p.parse_args(argv)

    transpose = "auto"
    if args.no_auto_key:
        transpose = 0
    elif args.transpose is not None:
        transpose = args.transpose

    song = extract.extract_melody(
        args.audio, sr=args.sr, engine=args.engine, model=args.model,
        device=args.device, decoder=args.decoder, batch_size=args.batch_size,
        fmin=args.fmin, fmax=args.fmax, min_duration=args.min_dur,
        merge_gap=args.merge_gap, periodicity_thresh=args.periodicity,
        conf_thresh=args.conf, min_prominence=args.prominence,
        separate=not args.no_separate, separate_model=args.separate_model,
        shifts=args.shifts, chords=not args.no_chords, chord_hop=args.chord_hop,
        transpose=transpose, adaptive=not args.no_adaptive_octave,
    )
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(song, f, ensure_ascii=False, indent=2)

    meta = song["meta"]
    counts = meta["note_counts"]
    sep = "分离人声" if meta.get("separated") else "原始混音"
    print(f"提取完成 -> {args.output}  (引擎: {meta['engine']}"
          + (f"/{meta['model']}" if meta["model"] else "") + f", {sep})")
    print(f"  音符总数: {meta['total_notes']}  时长: {meta['duration_seconds']}s")
    print(f"  低音: {counts['low']}  中音: {counts['mid']}  高音: {counts['high']}")


def play_main(argv=None):
    p = argparse.ArgumentParser(
        prog="play-melody",
        description="读取旋律 JSON，映射到键盘按键并自动输入。",
    )
    p.add_argument("melody", nargs="?", help="旋律 JSON 文件（--probe 测试模式下可省略）")
    p.add_argument("--countdown", type=float, default=3.0, help="开始前倒计时秒（默认 3）")
    p.add_argument("--tempo", type=float, default=1.0, help="回放倍速（默认 1.0）")
    p.add_argument("--hold", type=float, default=0.08, help="按键时长秒（默认 0.08，游戏不识别可加大）")
    p.add_argument("--hold-notes", action="store_true", help="长音：按满音符时长")
    p.add_argument("--limit", type=int, default=None, help="只回放前 N 个音符")
    p.add_argument("--method", choices=["scan", "scan_vk", "vk"], default="scan",
                   help="按键注入方式：scan=纯扫描码(默认) / scan_vk=扫描码+虚拟键 / vk=仅虚拟键")
    p.add_argument("--extra-info", type=int, default=0,
                   help="dwExtraInfo 值（部分游戏/反外挂据此过滤注入，可试 0x1234 等非 0 值）")
    p.add_argument("--dry-run", action="store_true", help="只打印，不真正按键")
    p.add_argument("--probe", action="store_true", help="测试模式：只按一个键若干次验证注入")
    p.add_argument("--probe-key", default="A", help="测试按键（默认 A）")
    args = p.parse_args(argv)

    if args.probe:
        play.probe(args.probe_key, countdown=args.countdown, hold=args.hold,
                   method=args.method, extra_info=args.extra_info)
        return

    if not args.melody:
        p.error("需要提供旋律 JSON 文件，或使用 --probe 进入测试模式")

    song = play.load_song(args.melody)
    nch = len(song.get("chords", []))
    print(f"已加载 {args.melody}: {song['meta']['total_notes']} 个音符, {nch} 个和弦")
    play.play(
        song["notes"], tempo=args.tempo, hold=args.hold,
        countdown=args.countdown, hold_notes=args.hold_notes,
        dry_run=args.dry_run, limit=args.limit,
        method=args.method, extra_info=args.extra_info,
        chords=song.get("chords", []),
    )


def preview_main(argv=None):
    p = argparse.ArgumentParser(
        prog="preview-melody",
        description="把提取出的旋律合成为音频并播放/保存，不开游戏即可试听。",
    )
    p.add_argument("melody", help="旋律 JSON 文件")
    p.add_argument("-o", "--out", default="preview.wav", help="输出 WAV 路径（默认 preview.wav）")
    p.add_argument("--wave", choices=list(synth.WAVE_TYPES), default="piano",
                   help="音色：piano(默认) / sine / triangle / square")
    p.add_argument("--tempo", type=float, default=1.0, help="播放倍速（默认 1.0）")
    p.add_argument("--sr", type=int, default=44100, help="采样率（默认 44100）")
    p.add_argument("--amp", type=float, default=0.4, help="振幅 0~1（默认 0.4）")
    p.add_argument("--limit", type=int, default=None, help="只预览前 N 个音符")
    p.add_argument("--no-play", action="store_true", help="只生成文件，不自动播放")
    args = p.parse_args(argv)

    song = play.load_song(args.melody)
    notes = song["notes"][:args.limit] if args.limit else song["notes"]
    sub = dict(song, notes=notes)
    print(f"已加载 {args.melody}: 预览 {len(notes)} 个音符")

    x = synth.render(sub, sr=args.sr, tempo=args.tempo, wave_type=args.wave, amp=args.amp)
    synth.write_wav(args.out, x, args.sr)
    dur = len(x) / args.sr
    print(f"已合成 -> {args.out}  (时长 {dur:.1f}s, 音色 {args.wave})")

    if args.no_play:
        print("已跳过播放。")
        return
    print("正在播放（Ctrl+C 停止）...")
    try:
        synth.play_wav(args.out)
    except KeyboardInterrupt:
        print("\n已停止。")
    except Exception as e:
        print(f"自动播放失败（可手动打开 {args.out}）：{e}")
