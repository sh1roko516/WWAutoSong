/* WWAutoSong 前端逻辑 */
"use strict";

// 21 键，从上到下：高音 QWERTYU / 中音 ASDFGHJ / 低音 ZXCVBNM
const TRACKS = [..."QWERTYU", ..."ASDFGHJ", ..."ZXCVBNM"];
const TRACK_H = 26;
const RULER_H = 24;

// 全局状态
let config = {};
let keyInfo = {};   // key -> {register, degree, note, freq, ...}
let song = null;    // 当前歌曲
let notes = [];     // 编辑器里的音符数组

// 编辑器状态
const editor = {
  pps: 70,          // 每秒像素（缩放）
  offset: 0,        // 时间偏移（秒）
  selected: null,   // notes 下标
  drag: null,       // {mode, index, startX, startY, origStart, origDur, origKey}
  playhead: -1,
};

const $ = (id) => document.getElementById(id);
const canvas = $("timeline");
const ctx = canvas.getContext("2d");

// --------------------------------------------------------------------------- #
// API
// --------------------------------------------------------------------------- #
async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch (e) {}
    throw new Error(msg);
  }
  return res.json();
}

async function apiText(path) {
  const res = await fetch(path);
  if (!res.ok) throw new Error(res.statusText);
  return res.text();
}

// --------------------------------------------------------------------------- #
// 分页切换
// --------------------------------------------------------------------------- #
document.querySelectorAll(".tabs button").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tabs button").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
    btn.classList.add("active");
    $("tab-" + btn.dataset.tab).classList.add("active");
    if (btn.dataset.tab === "edit") { setupEditor(); resizeCanvas(); render(); }
    if (btn.dataset.tab === "play") refreshStatus();
  });
});

// --------------------------------------------------------------------------- #
// 分页 1：计算
// --------------------------------------------------------------------------- #
const dropzone = $("dropzone");
const fileInput = $("file-input");

dropzone.addEventListener("click", () => fileInput.click());
dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("drag"); });
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("drag"));
dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropzone.classList.remove("drag");
  if (e.dataTransfer.files.length) setAudioFile(e.dataTransfer.files[0]);
});
fileInput.addEventListener("change", () => {
  if (fileInput.files.length) setAudioFile(fileInput.files[0]);
});

let audioFile = null;
function setAudioFile(f) {
  audioFile = f;
  dropzone.querySelector("div:nth-child(2)").textContent = f.name;
  $("btn-compute").disabled = false;
  $("compute-status").textContent = `已选择：${f.name}（${(f.size / 1048576).toFixed(1)} MB）`;
}

$("btn-compute").addEventListener("click", async () => {
  if (!audioFile) return;
  $("btn-compute").disabled = true;
  $("compute-status").className = "status-text";
  $("compute-status").textContent = "计算中，请稍候（basic-pitch 约 10~30 秒）…";
  try {
    saveConfigFromForm();
    const fd = new FormData();
    fd.append("file", audioFile);
    song = await api("/api/compute", { method: "POST", body: fd });
    notes = song.notes.slice();
    $("compute-status").className = "status-text ok";
    $("compute-status").textContent = `完成：${notes.length} 个音符`;
  } catch (err) {
    $("compute-status").className = "status-text error";
    $("compute-status").textContent = "失败：" + err.message;
  } finally {
    $("btn-compute").disabled = false;
  }
});

// --------------------------------------------------------------------------- #
// 配置读写
// --------------------------------------------------------------------------- #
function saveConfigFromForm() {
  config.engine = $("p-engine").value;
  config.transpose = $("p-transpose").value;
  config.merge_gap = parseFloat($("p-merge-gap").value) || 0.12;
  config.fmin = parseFloat($("p-fmin").value) || 260;
  config.fmax = parseFloat($("p-fmax").value) || 1000;
  config.min_duration = parseFloat($("p-min-dur").value) || 0.10;
  config.adaptive = $("p-adaptive").checked;
  config.tempo = parseFloat($("q-tempo").value) || 1.0;
  config.hold = parseFloat($("q-hold").value) || 0.08;
  config.countdown = parseFloat($("q-countdown").value) || 0;
  config.method = $("q-method").value;
  api("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(config),
  }).catch(() => {});
}

function applyConfigToForm() {
  $("p-engine").value = config.engine || "basicpitch";
  $("p-transpose").value = String(config.transpose ?? "auto");
  $("p-merge-gap").value = config.merge_gap ?? 0.12;
  $("p-fmin").value = config.fmin ?? 260;
  $("p-fmax").value = config.fmax ?? 1000;
  $("p-min-dur").value = config.min_duration ?? 0.10;
  $("p-adaptive").checked = config.adaptive !== false;
  $("q-tempo").value = config.tempo ?? 1.0;
  $("q-hold").value = config.hold ?? 0.08;
  $("q-countdown").value = config.countdown ?? 3;
  $("q-method").value = config.method || "scan";
  applyHotkeys();
}

// --------------------------------------------------------------------------- #
// 分页 2：编辑器
// --------------------------------------------------------------------------- #
function setupEditor() {
  // 轨道标签
  const labels = $("track-labels");
  if (!labels.children.length) {
    TRACKS.forEach((k) => {
      const d = document.createElement("div");
      d.className = "lbl " + regOf(k);
      d.textContent = k;
      labels.appendChild(d);
    });
  }
  // 元数据
  if (song && song.meta) {
    $("meta-title").value = song.meta.title || "";
    $("meta-artist").value = song.meta.artist || "";
    $("meta-bpm").value = song.meta.bpm || "";
    $("meta-note").value = song.meta.note || "";
  }
  if (!notes.length && song) notes = song.notes.slice();
  fitEditor();
}

function regOf(key) {
  if ("QWERTYU".includes(key)) return "hi";
  if ("ASDFGHJ".includes(key)) return "mid";
  return "lo";
}

function fitEditor() {
  const d = notes.reduce((m, n) => Math.max(m, n.start + n.duration), 0);
  editor.pps = Math.max(20, Math.min(400, canvas.clientWidth / Math.max(d, 10)));
}

function resizeCanvas() {
  const dpr = window.devicePixelRatio || 1;
  canvas.width = canvas.clientWidth * dpr;
  canvas.height = (RULER_H + TRACKS.length * TRACK_H) * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}

const NOTE_COLORS = { hi: "#4c8dff", mid: "#4fc47f", lo: "#d8a86f" };

function render() {
  const w = canvas.clientWidth, h = RULER_H + TRACKS.length * TRACK_H;
  ctx.clearRect(0, 0, w, h);

  // 背景
  ctx.fillStyle = "#0e1013";
  ctx.fillRect(0, 0, w, h);

  // 时间刻度
  ctx.fillStyle = "#1a1e25";
  ctx.fillRect(0, 0, w, RULER_H);
  ctx.strokeStyle = "#343b47";
  ctx.fillStyle = "#8b94a3";
  ctx.font = "10px sans-serif";
  const step = niceStep();
  const t0 = editor.offset;
  const t1 = editor.offset + w / editor.pps;
  for (let t = Math.floor(t0 / step) * step; t <= t1; t += step) {
    const x = (t - editor.offset) * editor.pps;
    ctx.strokeStyle = "#2a303b";
    ctx.beginPath(); ctx.moveTo(x, RULER_H); ctx.lineTo(x, h); ctx.stroke();
    ctx.fillStyle = "#8b94a3";
    ctx.fillText(t.toFixed(step < 1 ? 1 : 0) + "s", x + 3, 14);
  }

  // 轨道分隔线
  ctx.strokeStyle = "#22262e";
  for (let i = 0; i <= TRACKS.length; i++) {
    const y = RULER_H + i * TRACK_H;
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
  }

  // 音符
  notes.forEach((n, i) => {
    const ti = TRACKS.indexOf(n.key);
    if (ti < 0) return;
    const x = (n.start - editor.offset) * editor.pps;
    const y = RULER_H + ti * TRACK_H;
    const wd = Math.max(3, n.duration * editor.pps);
    ctx.fillStyle = NOTE_COLORS[regOf(n.key)] || "#888";
    if (i === editor.selected) { ctx.globalAlpha = 1; ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.5; }
    ctx.beginPath();
    ctx.roundRect(x, y + 1, wd, TRACK_H - 3, 3);
    ctx.fill();
    if (i === editor.selected) { ctx.stroke(); ctx.globalAlpha = 1; }
  });

  // 播放头
  if (editor.playhead >= 0) {
    const x = (editor.playhead - editor.offset) * editor.pps;
    ctx.strokeStyle = "#e05555";
    ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
  }
}

function niceStep() {
  const target = 90 / editor.pps;
  const steps = [0.1, 0.2, 0.5, 1, 2, 5, 10, 30];
  return steps.find(s => s >= target) || 60;
}

function hitNote(mx, my) {
  const ti = Math.floor((my - RULER_H) / TRACK_H);
  if (ti < 0 || ti >= TRACKS.length) return -1;
  const t = mx / editor.pps + editor.offset;
  const key = TRACKS[ti];
  for (let i = notes.length - 1; i >= 0; i--) {
    const n = notes[i];
    if (n.key === key && t >= n.start && t <= n.start + n.duration) return i;
  }
  return -1;
}

function noteRightEdge(n, mx) {
  const x = (n.start - editor.offset) * editor.pps;
  const xr = x + n.duration * editor.pps;
  return mx >= xr - 4 && mx <= xr + 4;
}

// 鼠标交互
canvas.addEventListener("mousedown", (e) => {
  const rect = canvas.getBoundingClientRect();
  const mx = e.clientX - rect.left, my = e.clientY - rect.top;
  const idx = hitNote(mx, my);
  if (idx >= 0) {
    editor.selected = idx;
    const n = notes[idx];
    const onEdge = noteRightEdge(n, mx);
    editor.drag = {
      mode: onEdge ? "resize" : "move",
      index: idx, mx, my,
      origStart: n.start, origDur: n.duration, origKey: n.key,
    };
  } else {
    editor.selected = null;
    editor.drag = null;
  }
  render();
});

canvas.addEventListener("mousemove", (e) => {
  if (!editor.drag) return;
  const rect = canvas.getBoundingClientRect();
  const mx = e.clientX - rect.left, my = e.clientY - rect.top;
  const dx = (mx - editor.drag.mx) / editor.pps;
  const n = notes[editor.drag.index];
  const snap = 0.05;
  if (editor.drag.mode === "move") {
    let ns = Math.max(0, editor.drag.origStart + dx);
    ns = Math.round(ns / snap) * snap;
    n.start = +ns.toFixed(3);
    const ti = Math.floor((my - RULER_H) / TRACK_H);
    if (ti >= 0 && ti < TRACKS.length) setNoteKey(n, TRACKS[ti]);
  } else {
    let nd = Math.max(snap, editor.drag.origDur + dx);
    nd = Math.round(nd / snap) * snap;
    n.duration = +nd.toFixed(3);
  }
  render();
});

canvas.addEventListener("mouseup", () => { editor.drag = null; });
canvas.addEventListener("dblclick", (e) => {
  const rect = canvas.getBoundingClientRect();
  const mx = e.clientX - rect.left, my = e.clientY - rect.top;
  const ti = Math.floor((my - RULER_H) / TRACK_H);
  if (ti < 0 || ti >= TRACKS.length) return;
  const t = Math.round((mx / editor.pps + editor.offset) / 0.05) * 0.05;
  const n = makeNote(TRACKS[ti], t, 0.3);
  notes.push(n);
  sortNotes();
  render();
});

canvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  const rect = canvas.getBoundingClientRect();
  const mx = e.clientX - rect.left;
  const tAt = mx / editor.pps + editor.offset;
  const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
  editor.pps = Math.max(15, Math.min(600, editor.pps * factor));
  editor.offset = tAt - mx / editor.pps;
  render();
}, { passive: false });

// 键盘：删除选中
document.addEventListener("keydown", (e) => {
  if (document.activeElement && /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
  if (e.key === "Delete" || e.key === "Backspace") {
    if (editor.selected != null) {
      notes.splice(editor.selected, 1);
      editor.selected = null;
      render();
    }
  }
});

function makeNote(key, start, duration) {
  const info = keyInfo[key] || {};
  return {
    register: info.register || "mid",
    register_label: info.register_label || "中音",
    degree: info.degree || 1,
    degree_name: info.degree_name || "do",
    midi: info.midi || 60,
    note: info.note || "C4",
    freq: info.freq || 261.626,
    key, start, duration,
  };
}

function setNoteKey(n, key) {
  const info = keyInfo[key] || {};
  n.key = key;
  n.register = info.register || n.register;
  n.register_label = info.register_label || n.register_label;
  n.degree = info.degree || n.degree;
  n.degree_name = info.degree_name || n.degree_name;
  n.midi = info.midi || n.midi;
  n.note = info.note || n.note;
  n.freq = info.freq || n.freq;
}

function sortNotes() { notes.sort((a, b) => a.start - b.start); }

// 工具栏
$("btn-save").addEventListener("click", async () => {
  syncMetaToSong();
  song.notes = notes;
  const r = await api("/api/song", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(song) });
  const s = await api("/api/song/save", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) });
  $("editor-status").className = "status-text ok";
  $("editor-status").textContent = `已保存 ${s.path}（${notes.length} 音符）`;
});

$("btn-open").addEventListener("click", async () => {
  const list = await api("/api/song/list");
  if (!list.files.length) { alert("安装目录下没有 .json 旋律文件"); return; }
  const name = prompt("输入文件名打开：\n" + list.files.map(f => "  " + f.name).join("\n"), "melody.json");
  if (!name) return;
  song = await api("/api/song/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: name }) });
  notes = song.notes.slice();
  setupEditor(); render();
});

$("btn-merge").addEventListener("click", () => {
  const gap = config.merge_gap ?? 0.12;
  const before = notes.length;
  notes = mergeSamePitch(notes, gap);
  $("editor-status").className = "status-text";
  $("editor-status").textContent = `合并同音（间隙≤${gap}s）：${before} → ${notes.length}`;
  render();
});

$("btn-del").addEventListener("click", () => {
  if (editor.selected != null) {
    notes.splice(editor.selected, 1);
    editor.selected = null;
    render();
  }
});

$("btn-preview-edit").addEventListener("click", () => {
  syncMetaToSong();
  song.notes = notes;
  api("/api/song", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(song) });
  const audio = $("preview-audio");
  audio.src = "/api/preview?t=" + Date.now();
  audio.play().catch(() => {});
});

function syncMetaToSong() {
  if (!song) song = { meta: {}, notes: [] };
  song.meta = song.meta || {};
  song.meta.title = $("meta-title").value;
  song.meta.artist = $("meta-artist").value;
  song.meta.bpm = $("meta-bpm").value;
  song.meta.note = $("meta-note").value;
}

function mergeSamePitch(arr, gap) {
  arr.sort((a, b) => a.start - b.start);
  const out = [];
  const last = {};
  for (const n of arr) {
    const pi = last[n.key];
    if (pi !== undefined) {
      const prev = out[pi];
      if (n.start - (prev.start + prev.duration) <= gap) {
        prev.duration = +(n.start + n.duration - prev.start).toFixed(3);
        continue;
      }
    }
    out.push(n);
    last[n.key] = out.length - 1;
  }
  return out;
}

// --------------------------------------------------------------------------- #
// 分页 3：回放
// --------------------------------------------------------------------------- #
$("btn-start").addEventListener("click", () => { saveConfigFromForm(); api("/api/play/start", { method: "POST" }).catch(alert); });
$("btn-pause").addEventListener("click", () => api("/api/play/pause", { method: "POST" }).catch(() => {}));
$("btn-restart").addEventListener("click", () => { saveConfigFromForm(); api("/api/play/restart", { method: "POST" }).catch(alert); });
$("btn-stop").addEventListener("click", () => api("/api/play/stop", { method: "POST" }).catch(() => {}));

async function refreshStatus() {
  try {
    const s = await api("/api/status");
    $("status-dot").className = "status-dot " + (s.playing ? "busy" : (s.song_loaded ? "ok" : ""));
  } catch (e) {}
}
setInterval(refreshStatus, 2000);

// 快捷键
function applyHotkeys() {
  const hk = config.hotkeys || {};
  $("hk-start").value = hk.start || "F5";
  $("hk-pause").value = hk.pause || "F6";
  $("hk-restart").value = hk.restart || "F7";
}

let recordingHotkey = null;
["start", "pause", "restart"].forEach(name => {
  const el = $("hk-" + name);
  el.addEventListener("focus", () => { recordingHotkey = name; el.value = "按下按键…"; });
  el.addEventListener("blur", () => { recordingHotkey = null; applyHotkeys(); });
});
document.addEventListener("keydown", (e) => {
  if (!recordingHotkey) return;
  e.preventDefault();
  const k = normalizeKey(e);
  config.hotkeys = config.hotkeys || {};
  config.hotkeys[recordingHotkey] = k;
  api("/api/config", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(config) });
  applyHotkeys();
  recordingHotkey = null;
  document.activeElement.blur();
});
document.addEventListener("keydown", (e) => {
  const hk = config.hotkeys || {};
  const k = normalizeKey(e);
  if (k === hk.start) { saveConfigFromForm(); api("/api/play/start", { method: "POST" }); }
  else if (k === hk.pause) api("/api/play/pause", { method: "POST" });
  else if (k === hk.restart) { saveConfigFromForm(); api("/api/play/restart", { method: "POST" }); }
});

function normalizeKey(e) {
  if (e.key === " ") return "Space";
  if (e.key.length === 1) return e.key.toUpperCase();
  return e.key; // F1..F12, Enter, etc.
}

// --------------------------------------------------------------------------- #
// 初始化
// --------------------------------------------------------------------------- #
(async function init() {
  try {
    config = await api("/api/config");
    keyInfo = (await api("/api/mapping")).keys || {};
    applyConfigToForm();
  } catch (e) {
    console.error(e);
  }
  resizeCanvas();
  render();
  window.addEventListener("resize", () => { resizeCanvas(); render(); });
})();
