/* SecureNote live capture view (M7 increment a).
   Reads real pipeline state only: the /api/live job feed, plus one
   /api/jobs/<id> fetch per newly completed recording. The orb never
   animates fake listening — its states come from queue truth. */
'use strict';

const $ = (id) => document.getElementById(id);
const crawl = $('crawl');
const cards = $('cards');
const jobRail = $('jobs');
const pill = $('pill');
const pillText = $('pill-text');
const orbLabel = $('state');
const rec = $('rec');
const recTime = $('rec-time');
const recMeter = $('rec-meter');
const meterBars = recMeter.children;
const capSeconds = $('cap-seconds');
const btnRecord = $('btn-record');
const btnStop = $('btn-stop');
const capNote = $('cap-note');
const canvas = $('orb');
const ctx = canvas.getContext('2d');
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

const INDIGO = [99, 102, 241];
const CYAN = [34, 211, 238];

let initialized = false;
let firstPoll = true;
let mode = 'idle';
let flashUntil = 0;
let capturing = null;     // fresh levels from ANY recorder (REC chip truth)
let pageCapture = null;   // {"seconds","started_at"} while a page-started run is alive
let csrf = '';            // session CSRF token; set during boot()
let pollTimer = null;     // setTimeout handle so actions can poll immediately
const voiceSamples = [];  // [performance.now stamp, level] pairs from /api/live
let voice = 0;            // smoothed 0..1 loudness driving the orb
const seen = new Set();
const prevStatus = new Map();
const queue = [];

const trunc = (text, max) => (text.length > max ? text.slice(0, max - 1) + '…' : text);
const plural = (n, word) => n + ' ' + word + (n === 1 ? '' : 's');
function clock(seconds) {
  const total = Math.max(0, Math.floor(seconds || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor(total / 60) % 60;
  const s = total % 60;
  const two = (v) => String(v).padStart(2, '0');
  return h ? h + ':' + two(m) + ':' + two(s) : m + ':' + two(s);
}

async function api(path) {
  const response = await fetch(path, {credentials: 'same-origin'});
  if (!response.ok) throw new Error('HTTP ' + response.status);
  return response.json();
}

// Mutation POST: session cookie + CSRF header; the server's error text is
// surfaced verbatim in the note line (start/stop messages are written to be
// read by the person holding the microphone).
async function post(path, body) {
  const response = await fetch(path, {
    method: 'POST',
    credentials: 'same-origin',
    headers: {'Content-Type': 'application/json', 'X-Review-CSRF': csrf},
    body: JSON.stringify(body)
  });
  let data = {};
  try {
    data = await response.json();
  } catch (error) {
    // empty body; fall through to the status-based message
  }
  if (!response.ok) throw new Error(data.error || 'HTTP ' + response.status);
  return data;
}

function pollNow() {
  if (pollTimer) clearTimeout(pollTimer);
  pollTimer = setTimeout(poll, 250);
}

function setPill(text, state) {
  pill.className = 'pill ' + state;
  pillText.textContent = text;
}

function setMode(next) {
  if (next === mode) return;
  mode = next;
  orbLabel.textContent = mode === 'capturing' ? 'listening' : mode;
  if (reduced) draw(performance.now() / 1000);
}

function addLine(segment, isStatic) {
  const row = document.createElement('div');
  row.className = 'line' + (isStatic ? ' static' : '');
  const stamp = document.createElement('span');
  stamp.className = 'stamp';
  stamp.textContent = clock(segment.start);
  row.append(stamp, document.createTextNode(segment.text));
  crawl.prepend(row);
  while (crawl.childElementCount > 16) crawl.lastElementChild.remove();
}

function addCard(note, label, isStatic) {
  const card = document.createElement('div');
  card.className = 'card' + (isStatic ? ' static' : '');
  const cat = document.createElement('span');
  cat.className = 'cat';
  cat.textContent = note.category;
  const stamp = document.createElement('span');
  stamp.className = 'stamp';
  stamp.textContent = clock(note.start);
  const text = document.createElement('p');
  text.textContent = trunc(note.text, 220);
  const from = document.createElement('span');
  from.className = 'from';
  from.textContent = label;
  card.append(cat, stamp, text, from);
  cards.prepend(card);
  while (cards.childElementCount > 14) cards.lastElementChild.remove();
}

// Rail is keyed by recording id: chips persist across polls, so the
// card-in pop animation plays only when a chip genuinely arrives, and the
// processing elapsed counter updates in place without any re-render.
// Trashed recordings drop out of the rail entirely.
const railChips = new Map();
function renderJobs(list) {
  const live = list.filter((job) => !job.trashed).slice(0, 6);
  const shown = new Set();
  for (const job of live) {
    shown.add(job.recording_id);
    let entry = railChips.get(job.recording_id);
    if (!entry) {
      const chip = document.createElement('div');
      const dot = document.createElement('span');
      dot.className = 'dot';
      const title = document.createElement('span');
      title.className = 'chip-title';
      const meta = document.createElement('span');
      meta.className = 'chip-meta';
      chip.append(dot, title, meta);
      entry = { chip, dot, title, meta };
      railChips.set(job.recording_id, entry);
    }
    entry.chip.className = 'chip ' + job.status;
    entry.title.textContent = job.title || trunc(job.recording_id, 8);
    let status = job.status;
    if (job.status === 'processing' && job.started_at) {
      const began = Date.parse(job.started_at);
      if (!Number.isNaN(began)) {
        status = Math.max(0, Math.round((Date.now() - began) / 1000)) + 's';
      }
    }
    entry.meta.textContent = status;
  }
  for (const [identifier, entry] of railChips) {
    if (!shown.has(identifier)) {
      entry.chip.remove();
      railChips.delete(identifier);
    }
  }
  live.forEach((job, index) => {
    const chip = railChips.get(job.recording_id).chip;
    const current = jobRail.children[index];
    if (current !== chip) jobRail.insertBefore(chip, current || null);
  });
}

const elapsed = (capture) => {
  const began = Date.parse(capture.started_at);
  return Number.isNaN(began) ? '0:00' : clock((Date.now() - began) / 1000);
};

// REC chip: shown only while the feed carries a fresh capture. The meter is
// class-toggled blocks (CSP forbids inline styles); a modest gain makes quiet
// rooms visibly alive without implying speech recognition of any kind.
function renderCapture() {
  rec.hidden = !capturing;
  if (!capturing) {
    voice = 0;
    voiceSamples.length = 0;
    return;
  }
  recTime.textContent = elapsed(capturing);
  const recent = capturing.samples.slice(-8);
  const level = recent.length ? Math.max.apply(null, recent) : 0;
  const lit = Math.round(Math.min(1, level * 1.6) * meterBars.length);
  for (let index = 0; index < meterBars.length; index += 1) {
    meterBars[index].classList.toggle('on', index < lit);
  }
}

// Record/Stop visibility: Record hides while anything is recording (the
// server rejects a second page run, and a fresh CLI capture already holds
// the microphone); Stop appears only for a run this page started.
function renderControls() {
  btnRecord.hidden = Boolean(pageCapture) || Boolean(capturing);
  btnStop.hidden = !pageCapture;
}

async function captureAction(path, body) {
  capNote.textContent = '';
  try {
    await post(path, body);
  } catch (error) {
    capNote.textContent = error.message;
  }
  pollNow();
}
btnRecord.addEventListener('click', () =>
  captureAction('/api/live/start', {seconds: Number(capSeconds.value)}));
btnStop.addEventListener('click', () => captureAction('/api/live/stop', {}));

async function openRecording(job, animate) {
  seen.add(job.recording_id);
  let detail;
  try {
    detail = await api('/api/jobs/' + job.recording_id);
  } catch (error) {
    return;
  }
  if (detail.status !== 'completed') return;
  const label = detail.title || trunc(job.recording_id, 8);
  const segments = detail.segments || [];
  if (animate) {
    for (const segment of segments) queue.push(segment);
    flashUntil = performance.now() + 900;
  } else {
    for (const segment of segments.slice(-6)) addLine(segment, true);
  }
  const notes = (detail.notes || []).filter((note) => !note.hidden);
  for (const note of animate ? notes.slice(0, 8) : notes.slice(0, 6)) {
    addCard(note, label, !animate);
  }
}

async function poll() {
  let data;
  try {
    data = await api('/api/live');
  } catch (error) {
    setPill('workspace unreachable', 'offline');
    pollTimer = setTimeout(poll, 3000);
    return;
  }
  const fresh = [];
  for (const job of data.jobs) {
    prevStatus.set(job.recording_id, job.status);
    if (job.status === 'completed' && !seen.has(job.recording_id)) {
      if (firstPoll) {
        seen.add(job.recording_id);
        if (!initialized && !job.trashed) {
          initialized = true;
          openRecording(job, false).then(() => {
            // Label the seed: without this divider a freshly opened page
            // reads as live captions of a "recorded conversation" (lead,
            // 2026-11-18). Anything pumped after this sits below the line.
            const note = document.createElement('div');
            note.className = 'seednote';
            note.textContent = 'above: last finished recording — captions only roll in live while this page stays open during a recording';
            crawl.prepend(note);
          });
        }
      } else if (job.trashed) {
        seen.add(job.recording_id);
      } else {
        fresh.push(job);             // freshly completed: pump captions in
      }
    }
  }
  if (fresh.length) {
    // The feed lists jobs newest-first, but captions must pump oldest-first —
    // rolling capture segments can finish together, and awaiting them in
    // ascending captured_at order keeps the crawl in the order they were spoken.
    fresh.sort((a, b) => (a.captured_at || '').localeCompare(b.captured_at || ''));
    for (const job of fresh) {
      await openRecording(job, true);
    }
  }
  firstPoll = false;
  renderJobs(data.jobs.slice(0, 6));
  const active = (data.capturing || [])[0] || null;
  if (active && capturing && active.recording_id !== capturing.recording_id) {
    voiceSamples.length = 0;
  }
  capturing = active;
  if (capturing) {
    // Back-stamp each sample ~100 ms apart so the orb window decays between
    // polls instead of pulsing once per fetch.
    const stamp = performance.now();
    const samples = capturing.samples;
    for (let index = 0; index < samples.length; index += 1) {
      voiceSamples.push([stamp - (samples.length - 1 - index) * 100, samples[index]]);
    }
    if (voiceSamples.length > 60) voiceSamples.splice(0, voiceSamples.length - 60);
  }
  renderCapture();
  pageCapture = data.page_capture || null;
  renderControls();
  if (capturing) setMode('capturing');
  else setMode(data.counts.processing ? 'processing' : data.counts.queued ? 'queued' : 'idle');
  if (capturing) setPill('recording ' + elapsed(capturing), 'capturing');
  else if (pageCapture) setPill('starting capture…', 'queued');
  else if (data.counts.processing) setPill('transcribing ' + plural(data.counts.processing, 'clip'), 'processing');
  else if (data.counts.queued) setPill(plural(data.counts.queued, 'clip') + ' in queue', 'queued');
  else setPill('idle — no active job', 'idle');
  pollTimer = setTimeout(poll, 1200);
}

/* Orb: canvas-drawn blob + halo. Idle = slow breathe. Queued = slow ring.
   Processing = fast pulse + concentric ripples (real job state).
   Settle flash once per recording whose captions land. */
const view = {w: 0, h: 0};
function resize() {
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  view.w = canvas.clientWidth;
  view.h = canvas.clientHeight;
  canvas.width = Math.round(view.w * dpr);
  canvas.height = Math.round(view.h * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  if (reduced) draw(performance.now() / 1000);
}
addEventListener('resize', resize);

const mix = (a, b, k) => a.map((v, i) => Math.round(v + (b[i] - v) * k));
const rgba = (c, a) => 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',' + Math.max(0, Math.min(1, a)) + ')';

function draw(t) {
  const w = view.w;
  const h = view.h;
  ctx.clearRect(0, 0, w, h);
  if (!w || !h) return;
  const cx = w / 2;
  const cy = h * 0.47;
  const base = Math.min(w, h) * 0.19;
  let scale = 1 + 0.02 * Math.sin((t * 2 * Math.PI) / 3.4);
  if (mode === 'queued') scale = 1 + 0.025 * Math.sin((t * 2 * Math.PI) / 1.8);
  if (mode === 'processing') {
    scale = 1 + 0.05 * Math.sin((t * 2 * Math.PI) / 0.9) + 0.03 * Math.sin((t * 2 * Math.PI) / 0.37);
  }
  if (mode === 'capturing') {
    // Voice-reactive: fast attack on the newest levels, slow release.
    const nowMs = performance.now();
    let peak = 0;
    for (const [stamp, value] of voiceSamples) {
      if (nowMs - stamp <= 1600 && value > peak) peak = value;
    }
    voice += (peak - voice) * (peak > voice ? 0.35 : 0.08);
    scale = 1 + 0.06 * Math.sin((t * 2 * Math.PI) / 2.4) + 0.85 * voice;
  }
  const r = base * scale;
  const halo = ctx.createRadialGradient(cx, cy, r * 0.4, cx, cy, r * 2.4);
  halo.addColorStop(0, rgba(INDIGO, mode === 'processing' || mode === 'capturing' ? 0.22 : mode === 'idle' ? 0.1 : 0.14));
  halo.addColorStop(1, rgba(CYAN, 0));
  ctx.fillStyle = halo;
  ctx.fillRect(0, 0, w, h);
  if (!reduced && mode === 'processing') {
    ctx.lineWidth = 1.5;
    for (let k = 0; k < 3; k += 1) {
      const phase = (t / 1.5 + k / 3) % 1;
      ctx.strokeStyle = rgba(CYAN, (1 - phase) * 0.35);
      ctx.beginPath();
      ctx.arc(cx, cy, r * (1.25 + 1.9 * phase), 0, Math.PI * 2);
      ctx.stroke();
    }
  }
  if (!reduced && mode === 'queued') {
    const phase = (t / 2.4) % 1;
    ctx.lineWidth = 1.2;
    ctx.strokeStyle = rgba(INDIGO, (1 - phase) * 0.16);
    ctx.beginPath();
    ctx.arc(cx, cy, r * (1.2 + 1.2 * phase), 0, Math.PI * 2);
    ctx.stroke();
  }
  if (!reduced) {
    const since = performance.now() - (flashUntil - 900);
    if (flashUntil && since >= 0 && since < 900) {
      const p = since / 900;
      ctx.lineWidth = 2.5;
      ctx.strokeStyle = rgba(mix(INDIGO, CYAN, p), (1 - p) * 0.55);
      ctx.beginPath();
      ctx.arc(cx, cy, r * (1.2 + 2.8 * p), 0, Math.PI * 2);
      ctx.stroke();
    }
  }
  const body = ctx.createRadialGradient(cx - r * 0.28, cy - r * 0.34, r * 0.12, cx, cy, r);
  body.addColorStop(0, rgba(mix(CYAN, [255, 255, 255], 0.25), 0.95));
  body.addColorStop(0.55, rgba(CYAN, 0.75));
  body.addColorStop(1, rgba(INDIGO, 0.35));
  ctx.fillStyle = body;
  ctx.beginPath();
  ctx.arc(cx, cy, r, 0, Math.PI * 2);
  ctx.fill();
}

function frame(now) {
  draw(now / 1000);
  requestAnimationFrame(frame);
}

/* Caption pump: one segment per tick so a whole clip reads in over seconds. */
setInterval(() => {
  if (queue.length) addLine(queue.shift(), false);
}, 850);

async function boot() {
  const key = new URLSearchParams(location.hash.slice(1)).get('session');
  try {
    if (key) {
      const response = await fetch('/api/session', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {'X-Session-Key': key}
      });
      if (!response.ok) throw new Error('launch key rejected');
      csrf = (await response.json()).csrf || '';
    } else {
      csrf = (await api('/api/session')).csrf || '';
    }
  } catch (error) {
    $('gate').hidden = false;
    document.body.classList.add('gated');
    return;
  }
  resize();
  if (reduced) draw(performance.now() / 1000);
  else requestAnimationFrame(frame);
  poll();
}

boot();
