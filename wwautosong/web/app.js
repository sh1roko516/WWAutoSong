/* WWAutoSong 前端逻辑 */
"use strict";

// 21 键，从上到下（高音在上）：高音 UYTREWQ / 中音 JHGFDSA / 低音 MNBVCXZ
const TRACKS = [..."UYTREWQ", ..."JHGFDSA", ..."MNBVCXZ"];
const TRACK_H = 26;
const RULER_H = 24;
const SNAP = 0.05;

const NOTE_COLORS = { hi: "#4c8dff", mid: "#4fc47f", lo: "#d8a86f" };

// 全局状态
let config = {};
let keyInfo = {};
let noteLen = 0.3;
let song = null;
let notes = [];

// 编辑器状态
const editor = {
  pps: 70,
  offset: 0,
  selection: new Set(),   // 选中音符索引集合
  hover: null,
  drag: null,
  playhead: 0,
  playing: false,
};

// 录制状态（编辑页按键录入）
const recorder = { state: "idle", startTime: 0, startOffset: 0, countdownTimer: null };

const $ = (id) => document.getElementById(id);
const canvas = $("timeline");
const ctx = canvas.getContext("2d");
let currentTab = "compute";

// --------------------------------------------------------------------------- #
// API
// --------------------------------------------------------------------------- #
async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const j = await res.json();
      msg = j.detail || j.error || msg;
    } catch (e) {}
    throw new Error(msg);
  }
  return res.json();
}

// --------------------------------------------------------------------------- #
// 分页切换
// --------------------------------------------------------------------------- #
document.querySelectorAll(".tabs button").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tabs button").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
    btn.classList.add("active");
    currentTab = btn.dataset.tab;
    $("tab-" + currentTab).classList.add("active");
    if (currentTab === "edit") { setupEditor(); resizeCanvas(); render(); refreshSongList(); }
    if (currentTab === "play") { refreshStatus(); refreshPlaySongList(); syncPlayTotal(); }
    if (currentTab !== "edit" && recorder.state === "recording") stopRecording();
  });
});

// --------------------------------------------------------------------------- #
// 配置
// --------------------------------------------------------------------------- #
function saveConfigFromForm() {
  config.engine = $("p-engine").value;
  config.transpose = $("p-transpose").value;
  config.merge_gap = parseFloat($("p-merge-gap").value) || 0.12;
  config.fmin = parseFloat($("p-fmin").value) || 260;
  config.fmax = parseFloat($("p-fmax").value) || 1000;
  config.min_duration = parseFloat($("p-min-dur").value) || 0.10;
  config.adaptive = $("p-adaptive").checked;
  config.vocal_enhance = $("p-vocal-enhance").checked;
  config.vocal_range_shift = $("p-vocal-range-shift").checked;
  config.merge_same = $("p-merge-same").checked;
  config.tempo = parseFloat($("q-tempo").value) || 1.0;
  config.hold = parseFloat($("q-hold").value) || 0.08;
  config.countdown = parseFloat($("q-countdown").value) || 0;
  config.method = $("q-method").value;
  config.window_class = $("q-window-class").value;
  config.window_title = $("q-window-title").value;
  config.window_process = $("q-window-process").value;
  postConfig();
}
async function postConfig() {
  try { await api("/api/config", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(config) }); } catch (e) {}
}

function applyConfigToForm() {
  $("p-engine").value = config.engine || "basicpitch";
  $("p-transpose").value = String(config.transpose ?? "auto");
  $("p-merge-gap").value = config.merge_gap ?? 0.12;
  $("p-fmin").value = config.fmin ?? 260;
  $("p-fmax").value = config.fmax ?? 1000;
  $("p-min-dur").value = config.min_duration ?? 0.10;
  $("p-adaptive").checked = config.adaptive !== false;
  $("p-vocal-enhance").checked = config.vocal_enhance !== false;
  $("p-vocal-range-shift").checked = config.vocal_range_shift !== false;
  $("p-merge-same").checked = config.merge_same !== false;
  $("q-tempo").value = config.tempo ?? 1.0;
  $("q-hold").value = config.hold ?? 0.08;
  $("q-countdown").value = config.countdown ?? 3;
  $("q-method").value = config.method || "postmessage";
  $("q-window-class").value = config.window_class || "";
  $("q-window-title").value = config.window_title || "";
  $("q-window-process").value = config.window_process || "";
  applyHotkeys();
}

// --------------------------------------------------------------------------- #
// 分页 1：计算
// --------------------------------------------------------------------------- #
const dropzone = $("dropzone");
const fileInput = $("file-input");
let audioFile = null;

dropzone.addEventListener("click", () => fileInput.click());
dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("drag"); });
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("drag"));
dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropzone.classList.remove("drag");
  if (e.dataTransfer.files.length) setAudioFile(e.dataTransfer.files[0]);
});
fileInput.addEventListener("change", () => { if (fileInput.files.length) setAudioFile(fileInput.files[0]); });

function setAudioFile(f) {
  audioFile = f;
  dropzone.querySelector(".dz-name")?.remove();
  const d = document.createElement("div");
  d.className = "dz-name";
  d.textContent = f.name;
  dropzone.appendChild(d);
  $("btn-compute").disabled = false;
  $("compute-status").textContent = `已选择：${f.name}（${(f.size / 1048576).toFixed(1)} MB）`;
}

$("btn-compute").addEventListener("click", async () => {
  if (!audioFile) return;
  $("btn-compute").disabled = true;
  $("compute-status").className = "status-text";
  $("compute-status").textContent = "计算中，请稍候（basic-pitch 约 10~30 秒）…";
  const logEl = $("compute-log");
  logEl.hidden = false;
  logEl.textContent = "";
  let since = 0;
  const logTimer = setInterval(async () => {
    try {
      const r = await api("/api/log?since=" + since);
      if (r.lines && r.lines.length) {
        since += r.lines.length;
        logEl.textContent += r.lines.join("\n") + "\n";
        logEl.scrollTop = logEl.scrollHeight;
      }
    } catch (e) {}
  }, 400);
  try {
    saveConfigFromForm();
    const fd = new FormData();
    fd.append("file", audioFile);
    song = await api("/api/compute", { method: "POST", body: fd });
    notes = song.notes.slice();
    editor.playhead = 0;
    clearSelection();
    markAudioDirty();
    $("compute-status").className = "status-text ok";
    $("compute-status").textContent = `完成：${notes.length} 个音符（已存到 songs/${song.meta?.file || ""}）`;
  } catch (err) {
    $("compute-status").className = "status-text error";
    $("compute-status").textContent = "失败：" + err.message;
  } finally {
    clearInterval(logTimer);
    // 最后再拉一次日志，确保收尾
    try {
      const r = await api("/api/log?since=" + since);
      if (r.lines && r.lines.length) {
        logEl.textContent += r.lines.join("\n") + "\n";
        logEl.scrollTop = logEl.scrollHeight;
      }
    } catch (e) {}
    $("btn-compute").disabled = false;
  }
});

// --------------------------------------------------------------------------- #
// 编辑器
// --------------------------------------------------------------------------- #
let audioCtx = null;
const sampleCache = {};
function ensureAudioCtx() {
  if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  if (audioCtx.state === "suspended") audioCtx.resume();
  return audioCtx;
}
async function playNotePreview(key) {
  key = key.toUpperCase();
  const ctx = ensureAudioCtx();
  try {
    if (!sampleCache[key]) {
      const resp = await fetch(`/api/sample/${key}`);
      if (!resp.ok) return;
      const buf = await resp.arrayBuffer();
      sampleCache[key] = await ctx.decodeAudioData(buf);
    }
    const src = ctx.createBufferSource();
    src.buffer = sampleCache[key];
    src.connect(ctx.destination);
    src.start();
  } catch (e) { /* 忽略试听错误 */ }
}

function flashLabel(key) {
  key = key.toUpperCase();
  const idx = TRACKS.indexOf(key);
  if (idx < 0) return;
  const d = $("play-labels").children[idx + 1];  // 第一个是 spacer
  if (!d) return;
  d.style.transition = "none";
  d.style.backgroundColor = "#7fb2ff";
  void d.offsetWidth;
  d.style.transition = "background-color 4.5s ease-out";
  d.style.backgroundColor = "rgba(127,178,255,0)";
}

function regOf(key) {
  if ("QWERTYU".includes(key)) return "hi";
  if ("ASDFGHJ".includes(key)) return "mid";
  return "lo";
}

function setupEditor() {
  const labels = $("track-labels");
  if (!labels.children.length) {
    const spacer = document.createElement("div");
    spacer.className = "lbl ruler-spacer";
    labels.appendChild(spacer);
    TRACKS.forEach((k) => {
      const d = document.createElement("div");
      d.className = "lbl " + regOf(k);
      d.textContent = k;
      labels.appendChild(d);
    });
  }
  // 试听列（点一下播放该音）
  const playLabels = $("play-labels");
  if (!playLabels.children.length) {
    const spacer = document.createElement("div");
    spacer.className = "spacer";
    playLabels.appendChild(spacer);
    TRACKS.forEach((k) => {
      const d = document.createElement("div");
      d.className = "pl";
      d.title = `试听 ${k}${keyInfo[k] ? " · " + keyInfo[k].note : ""}`;
      d.addEventListener("click", () => {
        playNotePreview(k);
        flashLabel(k);
      });
      playLabels.appendChild(d);
    });
  }
  if (song && song.meta) {
    $("meta-title").value = song.meta.title || "";
    $("meta-artist").value = song.meta.artist || "";
    $("meta-bpm").value = song.meta.bpm || "";
    $("meta-note").value = song.meta.note || "";
  }
  if (!notes.length && song) notes = song.notes.slice();
  $("nm-key").innerHTML = TRACKS.map(k => {
    const info = keyInfo[k] || {};
    return `<option value="${k}">${k} - ${info.note || ""}</option>`;
  }).join("");
}

function resizeCanvas() {
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, Math.round(rect.width * dpr));
  canvas.height = Math.max(1, Math.round(rect.height * dpr));
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  editor.cw = rect.width;
  editor.ch = rect.height;
}

function evPos(e) {
  const rect = canvas.getBoundingClientRect();
  return { mx: e.clientX - rect.left, my: e.clientY - rect.top };
}

function niceStep() {
  const target = 90 / editor.pps;
  const steps = [0.1, 0.2, 0.5, 1, 2, 5, 10, 30];
  return steps.find(s => s >= target) || 60;
}

function render() {
  const w = editor.cw, h = editor.ch;
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = "#0e1013";
  ctx.fillRect(0, 0, w, h);

  // 时间刻度
  ctx.fillStyle = "#1a1e25";
  ctx.fillRect(0, 0, w, RULER_H);
  const step = niceStep();
  const t0 = editor.offset, t1 = editor.offset + w / editor.pps;
  ctx.font = "10px sans-serif";
  for (let t = Math.floor(t0 / step) * step; t <= t1; t += step) {
    const x = (t - editor.offset) * editor.pps;
    ctx.strokeStyle = "#2a303b";
    ctx.beginPath(); ctx.moveTo(x, RULER_H); ctx.lineTo(x, h); ctx.stroke();
    ctx.fillStyle = "#8b94a3";
    ctx.fillText(t.toFixed(step < 1 ? 1 : 0) + "s", x + 3, 14);
  }

  // 轨道线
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
    const wd = Math.max(4, noteLen * editor.pps);
    ctx.fillStyle = NOTE_COLORS[regOf(n.key)] || "#888";
    ctx.globalAlpha = (i === editor.hover && !editor.selection.has(i)) ? 0.85 : 1;
    ctx.beginPath();
    ctx.roundRect(x, y + 1, wd, TRACK_H - 3, 3);
    ctx.fill();
    ctx.globalAlpha = 1;
    if (editor.selection.has(i)) {
      ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.roundRect(x, y + 1, wd, TRACK_H - 3, 3); ctx.stroke();
    }
  });

  // 框选矩形
  if (editor.drag && editor.drag.mode === "select") {
    const { t0, t1, tr0, tr1 } = marqueeRange();
    const x0 = (t0 - editor.offset) * editor.pps;
    const x1 = (t1 - editor.offset) * editor.pps;
    const y0 = RULER_H + tr0 * TRACK_H;
    const y1 = RULER_H + (tr1 + 1) * TRACK_H;
    ctx.fillStyle = "rgba(76,141,255,0.15)";
    ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
    ctx.strokeStyle = "rgba(76,141,255,0.6)";
    ctx.lineWidth = 1;
    ctx.strokeRect(x0, y0, x1 - x0, y1 - y0);
  }

  // 播放头（竖条贯穿整个时间轴）
  if (editor.playhead >= 0) {
    const x = (editor.playhead - editor.offset) * editor.pps;
    ctx.strokeStyle = "#e05555"; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
    // 顶部三角手柄
    ctx.fillStyle = "#e05555";
    ctx.beginPath();
    ctx.moveTo(x - 5, 0); ctx.lineTo(x + 5, 0); ctx.lineTo(x, 10);
    ctx.closePath(); ctx.fill();
  }
}

function posToTimeTrack(mx, my) {
  return { t: mx / editor.pps + editor.offset, track: Math.floor((my - RULER_H) / TRACK_H) };
}

function hitNote(mx, my) {
  const { t, track } = posToTimeTrack(mx, my);
  if (track < 0 || track >= TRACKS.length) return -1;
  const key = TRACKS[track];
  for (let i = notes.length - 1; i >= 0; i--) {
    const n = notes[i];
    if (n.key === key && t >= n.start && t <= n.start + n.duration) return i;
  }
  return -1;
}

const snap = (v) => Math.round(v / SNAP) * SNAP;

// --------------------------------------------------------------------------- #
// 选择 / 批量操作
// --------------------------------------------------------------------------- #
function clearSelection() { editor.selection.clear(); }
function selectOnly(i) { editor.selection.clear(); if (i >= 0) editor.selection.add(i); }
function selectedIndices() { return [...editor.selection].sort((a, b) => a - b); }

function deleteSelection() {
  const sel = selectedIndices().sort((a, b) => b - a);
  if (!sel.length) return;
  for (const i of sel) notes.splice(i, 1);
  editor.selection.clear();
  markAudioDirty();
  render();
  setStatus(`已删除 ${sel.length} 个音符`, "ok");
}

function copySelectionToEnd() {
  const sel = selectedIndices();
  if (!sel.length) return;
  const end = notes.reduce((m, n) => Math.max(m, n.start + n.duration), 0);
  const minStart = Math.min(...sel.map(i => notes[i].start));
  const copies = [];
  for (const i of sel) {
    const n = notes[i];
    const c = { ...n, start: snap(end + (n.start - minStart)) };
    notes.push(c);
    copies.push(c);
  }
  sortNotes();
  editor.selection.clear();
  copies.forEach(c => { const ni = notes.indexOf(c); if (ni >= 0) editor.selection.add(ni); });
  markAudioDirty();
  render();
  setStatus(`已复制 ${sel.length} 个音符到末尾`, "ok");
}

function marqueeRange() {
  const d = editor.drag;
  const t0 = Math.min(d.startMx, d.curMx) / editor.pps + editor.offset;
  const t1 = Math.max(d.startMx, d.curMx) / editor.pps + editor.offset;
  const tr0 = Math.max(0, Math.min(TRACKS.length - 1, Math.floor((Math.min(d.startMy, d.curMy) - RULER_H) / TRACK_H)));
  const tr1 = Math.max(0, Math.min(TRACKS.length - 1, Math.floor((Math.max(d.startMy, d.curMy) - RULER_H) / TRACK_H)));
  return { t0, t1, tr0, tr1 };
}

function applyMarquee() {
  const { t0, t1, tr0, tr1 } = marqueeRange();
  notes.forEach((n, i) => {
    const ti = TRACKS.indexOf(n.key);
    if (ti >= tr0 && ti <= tr1 && n.start <= t1 && n.start + n.duration >= t0) {
      editor.selection.add(i);
    }
  });
}

// --------------------------------------------------------------------------- #
// 指针交互
// --------------------------------------------------------------------------- #
canvas.addEventListener("pointerdown", (e) => {
  if (e.button === 2) return;
  canvas.setPointerCapture(e.pointerId);
  const { mx, my } = evPos(e);

  // 顶部时间轴：点/滑改变播放头位置（唯一入口）
  if (my < RULER_H) {
    editor.drag = { mode: "seek" };
    const { t } = posToTimeTrack(mx, my);
    seek(t);
    render();
    return;
  }

  const idx = hitNote(mx, my);
  if (idx >= 0) {
    if (e.ctrlKey || e.metaKey) {
      // Ctrl/⌘ + 点击：切换选中
      if (editor.selection.has(idx)) editor.selection.delete(idx);
      else editor.selection.add(idx);
      editor.drag = null;
    } else if (editor.selection.has(idx)) {
      // 拖拽已选中的音符：整组水平移动（限位 start >= 0）
      const sel = selectedIndices();
      editor.drag = {
        mode: "move-group",
        indices: sel,
        startMx: mx,
        origStarts: sel.map(i => notes[i].start),
      };
    } else {
      // 单选并准备移动（可换轨）
      selectOnly(idx);
      editor.drag = {
        mode: "move",
        index: idx, startMx: mx,
        origStart: notes[idx].start,
      };
    }
  } else {
    // 空白：框选（不再移动播放头）
    if (!(e.ctrlKey || e.metaKey)) editor.selection.clear();
    editor.drag = { mode: "select", startMx: mx, startMy: my, curMx: mx, curMy: my };
  }
  render();
});

canvas.addEventListener("pointermove", (e) => {
  const { mx, my } = evPos(e);
  if (editor.drag) {
    const d = editor.drag;
    if (d.mode === "seek") {
      const { t } = posToTimeTrack(mx, my);
      seek(t);
    } else if (d.mode === "move") {
      const dx = (mx - d.startMx) / editor.pps;
      const n = notes[d.index];
      n.start = Math.max(0, snap(d.origStart + dx));
      const track = Math.floor((my - RULER_H) / TRACK_H);
      if (track >= 0 && track < TRACKS.length) setNoteKey(n, TRACKS[track]);
      markAudioDirty();
    } else if (d.mode === "move-group") {
      const dx = (mx - d.startMx) / editor.pps;
      const minOrig = Math.min(...d.origStarts);
      const clamped = Math.max(-minOrig, snap(dx));   // 限位：整体不越过 0
      d.indices.forEach((ni, k) => { notes[ni].start = Math.max(0, d.origStarts[k] + clamped); });
      markAudioDirty();
    } else if (d.mode === "select") {
      d.curMx = mx; d.curMy = my;
    }
  } else {
    editor.hover = hitNote(mx, my);
    canvas.style.cursor = editor.hover >= 0 ? "move" : "crosshair";
  }
  render();
});

canvas.addEventListener("pointerup", () => {
  if (editor.drag && editor.drag.mode === "select") applyMarquee();
  editor.drag = null;
  render();
});

// 双击加音
canvas.addEventListener("dblclick", (e) => {
  const { mx, my } = evPos(e);
  const { t, track } = posToTimeTrack(mx, my);
  if (track < 0 || track >= TRACKS.length) return;
  const idx = hitNote(mx, my);
  if (idx >= 0) return;
  const n = makeNote(TRACKS[track], snap(t));
  notes.push(n);
  sortNotes();
  selectOnly(notes.indexOf(n));
  markAudioDirty();
  render();
});

// 滚轮：普通=横向平移，Ctrl=缩放
canvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  const { mx } = evPos(e);
  if (e.ctrlKey) {
    const tAt = mx / editor.pps + editor.offset;
    const factor = e.deltaY < 0 ? 1.1 : 1 / 1.1;
    editor.pps = Math.max(15, Math.min(800, editor.pps * factor));
    editor.offset = Math.max(0, tAt - mx / editor.pps);
  } else {
    editor.offset = Math.max(0, editor.offset + e.deltaY / editor.pps);
  }
  render();
}, { passive: false });

// 右键菜单
canvas.addEventListener("contextmenu", (e) => {
  e.preventDefault();
  const { mx, my } = evPos(e);
  const idx = hitNote(mx, my);
  if (idx >= 0 && !editor.selection.has(idx)) selectOnly(idx);
  render();
  showCtxMenu(e.clientX, e.clientY, idx, posToTimeTrack(mx, my));
});

function showCtxMenu(x, y, noteIdx, tt) {
  const menu = $("ctx-menu");
  menu.innerHTML = "";
  const addBtn = (label, fn, danger) => {
    const b = document.createElement("button");
    b.textContent = label;
    if (danger) b.className = "danger";
    b.onclick = () => { hideCtxMenu(); fn(); };
    menu.appendChild(b);
  };
  if (noteIdx >= 0) {
    addBtn("编辑参数", () => openNoteModal(noteIdx));
  }
  if (editor.selection.size > 0) {
    addBtn(`复制到末尾 (${editor.selection.size})`, copySelectionToEnd);
    addBtn(`删除选中 (${editor.selection.size})`, deleteSelection, true);
  }
  if (noteIdx < 0) {
    addBtn("在此添加音符", () => {
      if (tt.track >= 0 && tt.track < TRACKS.length) {
        const n = makeNote(TRACKS[tt.track], snap(tt.t));
        notes.push(n); sortNotes(); selectOnly(notes.indexOf(n)); markAudioDirty(); render();
      }
    });
    addBtn("合并同音", mergeSamePitchAction);
    addBtn("删除全部", () => { if (confirm("确认删除全部音符？")) { notes = []; editor.selection.clear(); markAudioDirty(); render(); } }, true);
  }
  menu.hidden = false;
  menu.style.left = Math.min(x, window.innerWidth - 180) + "px";
  menu.style.top = Math.min(y, window.innerHeight - 160) + "px";
}
function hideCtxMenu() { $("ctx-menu").hidden = true; }
document.addEventListener("click", (e) => { if (!$("ctx-menu").contains(e.target)) hideCtxMenu(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") hideCtxMenu(); });

// 音符编辑弹窗
let modalNoteIdx = null;
function openNoteModal(idx) {
  modalNoteIdx = idx;
  const n = notes[idx];
  $("nm-start").value = n.start;
  $("nm-key").value = n.key;
  $("note-modal").hidden = false;
}
$("nm-ok").onclick = () => {
  if (modalNoteIdx == null) return;
  const n = notes[modalNoteIdx];
  n.start = Math.max(0, parseFloat($("nm-start").value) || 0);
  n.duration = noteLen;
  setNoteKey(n, $("nm-key").value);
  sortNotes(); markAudioDirty(); render();
  $("note-modal").hidden = true;
};
$("nm-cancel").onclick = () => { $("note-modal").hidden = true; };

function makeNote(key, start) {
  const info = keyInfo[key] || {};
  return {
    register: info.register || "mid", register_label: info.register_label || "中音",
    degree: info.degree || 1, degree_name: info.degree_name || "do",
    midi: info.midi || 60, note: info.note || "C4", freq: info.freq || 261.626,
    key, start, duration: noteLen,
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
function mergeSamePitch(arr, gap) {
  arr.sort((a, b) => a.start - b.start);
  const out = []; const last = {};
  for (const n of arr) {
    const pi = last[n.key];
    if (pi !== undefined) {
      const prev = out[pi];
      if (n.start - (prev.start + prev.duration) <= gap) {
        prev.duration = +(n.start + n.duration - prev.start).toFixed(3);
        continue;
      }
    }
    out.push(n); last[n.key] = out.length - 1;
  }
  return out;
}
function mergeSamePitchAction() {
  const gap = config.merge_gap ?? 0.12;
  const before = notes.length;
  notes = mergeSamePitch(notes, gap);
  clearSelection();
  markAudioDirty(); render();
  setStatus(`合并同音（间隙≤${gap}s）：${before} → ${notes.length}`, "ok");
}

// 工具栏
$("btn-new").addEventListener("click", () => {
  if (notes.length && !confirm("新建会清空当前编辑内容，确认？")) return;
  song = { meta: { title: "新建曲谱", artist: "", bpm: "", note: "" }, notes: [], chords: [] };
  notes = [];
  editor.playhead = 0;
  clearSelection();
  setupEditor();
  render();
  markAudioDirty();
  setStatus("已新建空白曲谱（双击轨道加音）", "ok");
});
$("btn-play").addEventListener("click", () => playPauseEditor());
$("btn-refresh").addEventListener("click", refreshSongList);
$("btn-open").addEventListener("click", openSelectedSong);
$("btn-upload").addEventListener("click", () => $("json-input").click());
$("json-input").addEventListener("change", async () => {
  if (!$("json-input").files.length) return;
  const fd = new FormData();
  fd.append("file", $("json-input").files[0]);
  try {
    const r = await api("/api/song/upload", { method: "POST", body: fd });
    song = r.song; notes = song.notes.slice();
    clearSelection();
    setupEditor(); render(); refreshSongList();
    setStatus(`已上传并加载 ${r.name}（${notes.length} 音符）`, "ok");
  } catch (err) { setStatus("上传失败：" + err.message, "error"); }
  $("json-input").value = "";
});
$("btn-save").addEventListener("click", async () => {
  syncMetaToSong();
  song.notes = notes;
  await api("/api/song", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(song) });
  const name = song.meta?.file || song.meta?.title || "melody";
  const r = await api("/api/song/save", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
  setStatus(`已保存 songs/${r.name}（${notes.length} 音符）`, "ok");
  refreshSongList();
});
$("btn-merge").addEventListener("click", mergeSamePitchAction);
$("btn-del").addEventListener("click", deleteSelection);

function syncMetaToSong() {
  if (!song) song = { meta: {}, notes: [] };
  song.meta = song.meta || {};
  song.meta.title = $("meta-title").value;
  song.meta.artist = $("meta-artist").value;
  song.meta.bpm = $("meta-bpm").value;
  song.meta.note = $("meta-note").value;
}

function setStatus(msg, cls) {
  const el = $("editor-status");
  el.textContent = msg;
  el.className = "status-text" + (cls ? " " + cls : "");
}

async function refreshSongList() {
  try {
    const list = await api("/api/song/list");
    const sel = $("song-select");
    const cur = song?.meta?.file || "";
    sel.innerHTML = '<option value="">— 选择旋律 —</option>' + list.files.map(f =>
      `<option value="${f.name}" ${f.name === cur ? "selected" : ""}>${f.name}</option>`).join("");
  } catch (e) {}
}
async function openSelectedSong() {
  const name = $("song-select").value;
  if (!name) { setStatus("请先在左侧下拉框选择一个旋律文件", "error"); refreshSongList(); return; }
  song = await api("/api/song/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
  notes = song.notes.slice();
  clearSelection();
  setupEditor(); render(); markAudioDirty();
  setStatus(`已打开 songs/${name}（${notes.length} 音符）`, "ok");
}

// 键盘：删除选中
document.addEventListener("keydown", (e) => {
  if (isTyping()) return;
  if ((e.key === "Delete" || e.key === "Backspace") && currentTab === "edit") {
    deleteSelection();
  }
});

// --------------------------------------------------------------------------- #
// 编辑器音频播放（实时渲染 + 播放头 + 空格）
// --------------------------------------------------------------------------- #
let audioEl = new Audio();
let audioDirty = true;

function markAudioDirty() { audioDirty = true; }

async function ensureAudio() {
  if (!audioDirty && audioEl.src) return;
  const keepPos = editor.playhead;
  syncMetaToSong();
  song.notes = notes;
  await api("/api/song", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(song) });
  audioEl.src = "/api/preview?t=" + Date.now();
  audioDirty = false;
  await waitForAudioMeta();
  if (keepPos > 0) {
    try { audioEl.currentTime = Math.min(keepPos, audioEl.duration || keepPos); } catch (e) {}
  }
}

function waitForAudioMeta() {
  return new Promise(res => {
    if (audioEl.readyState >= 1) return res();
    audioEl.addEventListener("loadedmetadata", () => res(), { once: true });
  });
}

async function playPauseEditor() {
  if (!notes.length) { setStatus("暂无音符，请先计算或添加", "error"); return; }
  if (editor.playing) {
    audioEl.pause();
    editor.playing = false;
    $("btn-play").textContent = "▶ 播放";
    return;
  }
  try {
    await ensureAudio();
  } catch (err) { setStatus("生成音频失败：" + err.message, "error"); return; }
  prevActiveKeys = new Set();
  await audioEl.play();
  editor.playing = true;
  $("btn-play").textContent = "⏸ 暂停";
  requestAnimationFrame(tick);
}

let prevActiveKeys = new Set();
function tick() {
  if (!editor.playing) return;
  editor.playhead = audioEl.currentTime;
  // 当前发声音符：新出现的键闪动左侧试听列
  const t = editor.playhead;
  const active = new Set();
  notes.forEach(n => { if (t >= n.start && t < n.start + n.duration) active.add(n.key); });
  active.forEach(k => { if (!prevActiveKeys.has(k)) flashLabel(k); });
  prevActiveKeys = active;
  // 自动滚动跟随播放头
  const x = (editor.playhead - editor.offset) * editor.pps;
  if (x > editor.cw * 0.85) editor.offset = editor.playhead - editor.cw * 0.85 / editor.pps;
  if (x < 0) editor.offset = Math.max(0, editor.playhead);
  render();
  requestAnimationFrame(tick);
}

audioEl.addEventListener("ended", () => {
  editor.playing = false;
  editor.playhead = 0;
  $("btn-play").textContent = "▶ 播放";
  render();
});

function seek(t) {
  t = Math.max(0, t);
  editor.playhead = t;
  if (audioEl.src && audioEl.readyState >= 1) {
    audioEl.currentTime = t;
  }
  render();
}

// 空格控制播放/暂停（编辑页）
document.addEventListener("keydown", (e) => {
  if (e.code === "Space" && currentTab === "edit" && !isTyping()) {
    e.preventDefault();
    playPauseEditor();
  }
});

function isTyping() {
  const el = document.activeElement;
  return el && /INPUT|SELECT|TEXTAREA/.test(el.tagName);
}

// --------------------------------------------------------------------------- #
// 编辑页：按键试听 + 录制
// --------------------------------------------------------------------------- #
// 直接按 21 键试听音色（录制中则同时把音符实时写入编辑器）
document.addEventListener("keydown", (e) => {
  if (currentTab !== "edit" || isTyping() || e.repeat) return;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const key = e.key.toUpperCase();
  if (!TRACKS.includes(key)) return;
  e.preventDefault();
  playNotePreview(key);
  flashLabel(key);
  if (recorder.state === "recording") {
    const t = snap(Math.max(0, editor.playhead));
    notes.push(makeNote(key, t));
    sortNotes();
    markAudioDirty();
    render();
  }
});

function startRecordCountdown() {
  if (recorder.state !== "idle") return;
  recorder.state = "countdown";
  let count = 3;
  const btn = $("btn-record");
  btn.textContent = String(count);
  btn.classList.add("counting");
  setStatus("倒计时 " + count + " 秒…", "");
  recorder.countdownTimer = setInterval(() => {
    count -= 1;
    if (count > 0) {
      btn.textContent = String(count);
      setStatus("倒计时 " + count + " 秒…", "");
    } else {
      clearInterval(recorder.countdownTimer);
      recorder.countdownTimer = null;
      beginRecording();
    }
  }, 1000);
}

function cancelCountdown() {
  if (recorder.countdownTimer) { clearInterval(recorder.countdownTimer); recorder.countdownTimer = null; }
  recorder.state = "idle";
  const btn = $("btn-record");
  btn.textContent = "⏺ 录制";
  btn.classList.remove("counting");
  setStatus("已取消录制", "");
}

function beginRecording() {
  recorder.state = "recording";
  const btn = $("btn-record");
  btn.textContent = "⏹ 停止录制";
  btn.classList.remove("counting");
  btn.classList.add("recording");
  if (editor.playing) { audioEl.pause(); editor.playing = false; $("btn-play").textContent = "▶ 播放"; }
  clearSelection();
  recorder.startTime = performance.now();
  recorder.startOffset = editor.playhead;
  markAudioDirty();
  setStatus("录制中：按 21 键实时录入音符", "ok");
  requestAnimationFrame(recordTick);
}

function recordTick() {
  if (recorder.state !== "recording") return;
  editor.playhead = recorder.startOffset + (performance.now() - recorder.startTime) / 1000;
  const x = (editor.playhead - editor.offset) * editor.pps;
  if (x > editor.cw * 0.85) editor.offset = editor.playhead - editor.cw * 0.85 / editor.pps;
  if (x < 0) editor.offset = Math.max(0, editor.playhead);
  render();
  requestAnimationFrame(recordTick);
}

function stopRecording() {
  recorder.state = "idle";
  const btn = $("btn-record");
  btn.textContent = "⏺ 录制";
  btn.classList.remove("recording");
  setStatus("录制结束（共 " + notes.length + " 音符）", "ok");
  render();
}

$("btn-record").addEventListener("click", () => {
  if (recorder.state === "idle") startRecordCountdown();
  else if (recorder.state === "recording") stopRecording();
  else if (recorder.state === "countdown") cancelCountdown();
});

// --------------------------------------------------------------------------- #
// 分页 3：回放（键盘注入）+ 快捷键
// --------------------------------------------------------------------------- #
// 播放页独立曲谱
async function refreshPlaySongList() {
  try {
    const list = await api("/api/song/list");
    const sel = $("play-song-select");
    const cur = sel.value;
    sel.innerHTML = '<option value="">— 选择曲谱 —</option>' + list.files.map(f =>
      `<option value="${f.name}" ${f.name === cur ? "selected" : ""}>${f.name}</option>`).join("");
  } catch (e) {}
}
$("btn-play-open").addEventListener("click", async () => {
  const name = $("play-song-select").value;
  if (!name) { refreshPlaySongList(); return; }
  try {
    await api("/api/play/song/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
    seekOffset = 0;
    injectPos = 0;
    await syncPlayTotal();
    refreshStatus();
  } catch (e) { alert("打开失败：" + e.message); }
});
$("btn-play-refresh").addEventListener("click", refreshPlaySongList);

// 当前按键显示（键盘布局）
function buildKeyboard() {
  const el = $("keyboard-display");
  if (el.children.length) return;
  ["QWERTYU", "ASDFGHJ", "ZXCVBNM"].forEach(r => {
    const row = document.createElement("div");
    row.className = "row";
    for (const k of r) {
      const d = document.createElement("div");
      d.className = "k";
      d.dataset.key = k;
      d.textContent = k;
      row.appendChild(d);
    }
    el.appendChild(row);
  });
}
function updatePressed(keys) {
  document.querySelectorAll("#keyboard-display .k").forEach(el => {
    el.classList.toggle("pressed", keys.includes(el.dataset.key));
  });
}

// 注入进度（进度条可拖动跳转，控制键盘注入的演奏进度）
let seekOffset = 0;
let injectPos = 0;
let songTotal = 0;
let injectPlaying = false;
let injectDragging = false;
function fmtTime(s) {
  s = Math.max(0, Math.floor(s || 0));
  return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
}
function computeTotal(song) {
  const tempo = parseFloat($("q-tempo").value) || 1.0;
  let t = 0;
  for (const n of (song && song.notes ? song.notes : [])) {
    t = Math.max(t, (n.start + (n.duration || 0.2)) / tempo);
  }
  return t;
}
async function syncPlayTotal() {
  try {
    const s = await api("/api/play/song");
    songTotal = computeTotal(s);
    updateInjectUI();
  } catch (e) { songTotal = 0; }
}
function updateInjectUI() {
  if (injectDragging) return;   // 拖动中不覆盖进度条位置
  const display = injectPlaying ? injectPos : seekOffset;
  $("inject-time").textContent = fmtTime(display) + " / " + fmtTime(songTotal);
  if (songTotal > 0) $("inject-progress").value = Math.round(display / songTotal * 1000);
}
$("inject-progress").addEventListener("input", () => {
  injectDragging = true;
  if (songTotal > 0) {
    const t = ($("inject-progress").value / 1000) * songTotal;
    $("inject-time").textContent = fmtTime(t) + " / " + fmtTime(songTotal);
  }
});
$("inject-progress").addEventListener("change", () => {
  injectDragging = false;
  if (songTotal <= 0) return;
  const off = ($("inject-progress").value / 1000) * songTotal;
  if (injectPlaying) {
    // 播放中：实时跳转
    api("/api/play/seek", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ offset: off }) });
  } else {
    seekOffset = off;
    updateInjectUI();
  }
});

$("btn-start").addEventListener("click", () => {
  saveConfigFromForm();
  const off = seekOffset;
  seekOffset = 0;
  api("/api/play/start", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ start_offset: off }) }).catch(e => alert(e.message));
});
$("btn-pause").addEventListener("click", () => api("/api/play/pause", { method: "POST" }).catch(() => {}));
$("btn-restart").addEventListener("click", () => {
  saveConfigFromForm();
  seekOffset = 0;
  injectPos = 0;
  updateInjectUI();
  api("/api/play/restart", { method: "POST" }).catch(e => alert(e.message));
});
$("btn-stop").addEventListener("click", () => api("/api/play/stop", { method: "POST" }).catch(() => {}));

async function refreshStatus() {
  try {
    const s = await api("/api/status");
    injectPlaying = s.playing;
    if (s.pos != null) injectPos = s.pos;
    $("status-dot").className = "status-dot " + (s.playing ? "busy" : (s.song_loaded ? "ok" : ""));
    // 已加载文件信息
    $("play-song-info").textContent = s.song_loaded
      ? `已加载：${s.song_name}（${s.note_count} 音符）`
      : "未加载曲谱";
    // 倒计时显示
    const cd = $("play-countdown");
    if (s.countdown > 0) { cd.hidden = false; cd.textContent = s.countdown; }
    else cd.hidden = true;
    updateInjectUI();
    updatePressed(s.pressed || []);
  } catch (e) {}
}
setInterval(refreshStatus, 200);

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
  if (recordingHotkey) {
    e.preventDefault();
    const k = normalizeKey(e);
    config.hotkeys = config.hotkeys || {};
    config.hotkeys[recordingHotkey] = k;
    postConfig();
    applyHotkeys();
    recordingHotkey = null;
    document.activeElement.blur();
    return;
  }
  if (isTyping() || currentTab !== "play") return;
  const hk = config.hotkeys || {};
  const k = normalizeKey(e);
  if (k === hk.start) { saveConfigFromForm(); api("/api/play/start", { method: "POST" }); }
  else if (k === hk.pause) api("/api/play/pause", { method: "POST" });
  else if (k === hk.restart) { saveConfigFromForm(); api("/api/play/restart", { method: "POST" }); }
});

function normalizeKey(e) {
  if (e.key === " ") return "Space";
  if (e.key.length === 1) return e.key.toUpperCase();
  return e.key;
}

// --------------------------------------------------------------------------- #
// 初始化
// --------------------------------------------------------------------------- #
(async function init() {
  try {
    config = await api("/api/config");
    const mapping = await api("/api/mapping");
    keyInfo = mapping.keys || {};
    noteLen = mapping.note_len || 0.3;
    applyConfigToForm();
    await refreshSongList();
  } catch (e) { console.error(e); }
  resizeCanvas();
  render();
  buildKeyboard();
  new ResizeObserver(() => { resizeCanvas(); render(); }).observe(canvas.parentElement);
})();
