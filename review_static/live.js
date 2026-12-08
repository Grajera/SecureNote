/* SecureNote Live AI — chat with one recorded session through the local
   model server. Every state shown here comes from server events; nothing
   animates "fake" progress. Switching recordings aborts the previous
   stream and ignores its late events (the server still persists whatever
   it had — into the recording that asked for it, never into the new one). */
'use strict';

const $ = (id) => document.getElementById(id);
const chat = $('chat');
const pill = $('pill');
const pillText = $('pill-text');
const contextLine = $('context-line');
const modelLine = $('model-line');
const turnstatus = $('turnstatus');
const noteLine = $('note-line');
const recSelect = $('recording');
const meta = $('meta');
const player = $('player');
const askForm = $('askForm');
const questionInput = $('question');
const askButton = $('askButton');
const cancelButton = $('cancelButton');
const retryButton = $('retryButton');
const orbCanvas = $('orb');
const orbLabel = $('state');
const ctx = orbCanvas.getContext('2d');
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

let csrf = '';
let recordingId = null;   // the session the page is currently showing
let runSeq = 0;           // guards against late events from an abandoned run
let aborter = null;       // AbortController for the in-flight stream
let lastQuestion = '';    // for Retry after a failed/interrupted turn
let busy = false;
let orbMode = 'idle';

const INDIGO = [99, 102, 241];
const CYAN = [34, 211, 238];
const MARKER = /\[(?:[0-9]{1,2}(?::[0-9]{1,2})+(?:\.[0-9]+)?\s+)?(s\d{1,7})\]/g;

const trunc = (text, max) => (text.length > max ? text.slice(0, max - 1) + '…' : text);
function clock(seconds) {
  const total = Math.max(0, Math.floor(seconds || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor(total / 60) % 60;
  const s = total % 60;
  const two = (v) => String(v).padStart(2, '0');
  return h ? h + ':' + two(m) + ':' + two(s) : m + ':' + two(s);
}

async function api(path, options) {
  const response = await fetch(path, Object.assign({credentials: 'same-origin'}, options));
  if (!response.ok) throw new Error('HTTP ' + response.status);
  return response.json();
}

async function post(path, body) {
  const response = await fetch(path, {
    method: 'POST',
    credentials: 'same-origin',
    headers: {'Content-Type': 'application/json', 'X-Review-CSRF': csrf},
    body: JSON.stringify(body || {})
  });
  let data = {};
  try { data = await response.json(); } catch (error) { /* empty body */ }
  if (!response.ok) throw new Error(data.error || 'HTTP ' + response.status);
  return data;
}

function setPill(text, state) {
  pill.className = 'pill ' + state;
  pillText.textContent = text;
}

function setOrb(mode) {
  orbMode = mode;
  orbLabel.textContent = mode;
  if (reduced) draw(performance.now() / 1000);
}

/* ---------------- recordings and history ---------------- */

async function loadRecordings() {
  let jobs;
  try {
    jobs = await api('/api/jobs');
  } catch (error) {
    setPill('workspace unreachable', 'offline');
    return;
  }
  const ready = jobs.filter((job) => job.status === 'completed');
  recSelect.replaceChildren(...ready.map((job) => {
    const option = document.createElement('option');
    option.value = job.id;
    option.textContent = trunc(job.title || job.id.slice(0, 8), 60) +
      ' · ' + (job.created_at || '').slice(0, 16).replace('T', ' ');
    return option;
  }));
  const wanted = new URLSearchParams(location.search).get('recording');
  if (wanted && ready.some((job) => job.id === wanted)) recSelect.value = wanted;
  if (ready.length) selectRecording(recSelect.value || ready[0].id);
  else {
    recordingId = null;
    meta.textContent = 'No completed recordings yet — import or record one in the Workspace.';
  }
}

async function selectRecording(identifier) {
  abandonRun();
  recordingId = identifier;
  chat.replaceChildren();
  contextLine.textContent = 'Loading conversation…';
  retryButton.hidden = true;
  try {
    player.src = '/api/jobs/' + identifier + '/media';
    const chatState = await api('/api/jobs/' + identifier + '/chat');
    for (const turn of chatState.turns) renderTurn(turn);
    const last = chatState.turns[chatState.turns.length - 1];
    if (last && last.role === 'assistant' && last.status !== 'complete') {
      retryButton.hidden = false;
    }
    contextLine.textContent = chatState.turns.length
      ? 'Conversation restored from this machine. Ask a follow-up any time.'
      : 'Ask anything about this recording. Answers cite timestamps.';
    if (chatState.busy) setPill('an answer is finishing…', 'busy');
    chat.scrollTop = chat.scrollHeight;
  } catch (error) {
    contextLine.textContent = 'This recording is not ready for Live AI (' + error.message + ').';
  }
}

recSelect.onchange = () => selectRecording(recSelect.value);

/* ---------------- turn rendering ---------------- */

function renderTurn(turn) {
  const box = document.createElement('div');
  box.className = 'turn ' + turn.role;
  const paragraph = document.createElement('p');
  if (turn.role === 'assistant') appendCitedText(paragraph, turn.text || '', turn);
  else paragraph.textContent = turn.text || '';
  box.append(paragraph);

  const metaRow = document.createElement('div');
  metaRow.className = 'turnmeta';
  if (turn.role === 'assistant') {
    if (turn.status === 'complete') {
      const badge = document.createElement('span');
      badge.className = 'badge ok';
      badge.textContent = 'answered';
      metaRow.append(badge);
    } else {
      const badge = document.createElement('span');
      badge.className = 'badge ' + (turn.status === 'interrupted' ? 'warn' : 'bad');
      badge.textContent = turn.status;
      metaRow.append(badge);
      if (turn.error) {
        const why = document.createElement('span');
        why.textContent = trunc(turn.error, 160);
        metaRow.append(why);
      }
    }
    for (const source of turn.sources || []) {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'src';
      chip.textContent = clock(source.start);
      chip.title = 'Play from ' + source.id;
      chip.onclick = () => seek(source.start);
      metaRow.append(chip);
    }
    if (turn.text && turn.status === 'complete') {
      const save = document.createElement('button');
      save.type = 'button';
      save.className = 'notebtn';
      save.textContent = 'Save as note';
      save.onclick = () => saveNote(turn, save);
      metaRow.append(save);
    }
    const when = document.createElement('span');
    when.textContent = (turn.created_at || '').slice(11, 16);
    metaRow.append(when);
    box.append(metaRow);
    if (turn.context) {
      const note = document.createElement('div');
      note.className = 'contextnote';
      note.textContent = turn.context.note || '';
      box.append(note);
    }
    if ((turn.issues || []).length) {
      const issues = document.createElement('div');
      issues.className = 'contextnote';
      issues.textContent = 'flags: ' + turn.issues.join(', ');
      box.append(issues);
    }
  } else {
    const when = document.createElement('span');
    when.textContent = (turn.created_at || '').slice(11, 16);
    metaRow.append(when);
    box.append(metaRow);
  }
  chat.append(box);
  chat.scrollTop = chat.scrollHeight;
  return box;
}

/* Inline [sN] markers become clickable timestamp buttons when the id is a
   real segment (the server validated it); unknown ids stay plain text and
   appear under flags — hiding them would hide that the model miscited. */
function appendCitedText(paragraph, text, turn) {
  const known = new Set((turn.sources || []).map((source) => source.id));
  let last = 0;
  for (const match of text.matchAll(MARKER)) {
    if (match.index > last) renderInline(text.slice(last, match.index), paragraph);
    if (known.has(match[1])) {
      const source = turn.sources.find((row) => row.id === match[1]);
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'src';
      chip.textContent = clock(source.start);
      chip.onclick = () => seek(source.start);
      paragraph.append(chip);
    } else {
      paragraph.append(match[0]);
    }
    last = match.index + match[0].length;
  }
  renderInline(text.slice(last), paragraph);
}

/* Markdown-lite: local models emit **bold**, *italics* and `code` in chat
   text; render those three inline forms as real elements. Nothing else is
   interpreted — no links, no HTML, no raw innerHTML anywhere. Unpaired
   markers (common mid-stream) stay literal, so partial answers never
   render half-open spans. */
function renderInline(text, container) {
  if (!text) return;
  const EMPH = /\*\*[^*\n]+\*\*|\*[^*\n]+\*|`[^`\n]+`/g;
  let last = 0;
  for (const match of text.matchAll(EMPH)) {
    if (match.index > last) container.append(text.slice(last, match.index));
    const token = match[0];
    const node = document.createElement(
      token.startsWith('**') ? 'strong' : token.startsWith('`') ? 'code' : 'em');
    node.textContent = token.slice(token.startsWith('**') ? 2 : 1, -1);
    container.append(node);
    last = match.index + token.length;
  }
  container.append(text.slice(last));
}

function seek(seconds) {
  player.currentTime = seconds;
  player.play().catch(() => noteLine.textContent = 'Press play to hear that moment.');
}

async function saveNote(turn, button) {
  button.disabled = true;
  try {
    await post('/api/jobs/' + recordingId + '/chat/note', {turn: turn.index});
    button.textContent = 'saved as note';
    noteLine.textContent = 'Answer saved as a note (bookmark) on this recording.';
  } catch (error) {
    button.disabled = false;
    noteLine.textContent = 'Could not save the note: ' + error.message;
  }
  setTimeout(() => { noteLine.textContent = ''; }, 6000);
}

/* ---------------- streaming a turn ---------------- */

function abandonRun() {
  runSeq += 1;
  if (aborter) aborter.abort();
  aborter = null;
  busy = false;
  askButton.disabled = false;
  cancelButton.hidden = true;
  turnstatus.textContent = '';
  setOrb('idle');
}

async function streamTurn(path, body) {
  if (!recordingId) { noteLine.textContent = 'Pick a recording first.'; return; }
  abandonRun();
  const seq = runSeq;
  const identifier = recordingId;
  aborter = new AbortController();
  busy = true;
  askButton.disabled = true;
  cancelButton.hidden = false;
  retryButton.hidden = true;
  noteLine.textContent = '';
  setPill('generating locally', 'busy');
  let live = null;   // the in-flight assistant bubble
  let streamed = '';
  const startBubble = () => {
    if (live) return;
    live = renderTurn({role: 'assistant', text: '', status: 'complete',
                       created_at: '', sources: [], index: -1});
    live.classList.add('streaming');
    const caret = document.createElement('span');
    caret.className = 'caret';
    live.querySelector('p').append(caret);
  };
  try {
    const response = await fetch(path, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-Review-CSRF': csrf},
      body: JSON.stringify(body),
      signal: aborter.signal
    });
    if (!response.ok) {
      let message = 'HTTP ' + response.status;
      try { message = (await response.json()).error || message; } catch (error) {}
      throw new Error(message);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream: true});
      const lines = buffer.split('\n');
      buffer = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        let event;
        try { event = JSON.parse(line); } catch (error) { continue; }
        if (seq !== runSeq) return;  // abandoned: never paint old runs
        if (event.event === 'status') {
          const labels = {
            summarizing_history: 'summarizing earlier turns…',
            planning_context: 'planning what to show the model…',
            preparing_overview: 'building the session overview (' +
              (event.done + 1) + '/' + event.total + ')…',
            reading_evidence: 'reading more of the recording (round ' + event.round + ')…',
            generating: 'writing the answer…'
          };
          turnstatus.textContent = labels[event.state] || event.state;
          if (event.state === 'preparing_overview') setOrb('preparing');
          else if (event.state === 'reading_evidence') setOrb('reading');
          else if (event.state === 'generating') {
            setOrb('generating');
            // Reasoning models spend a long phase thinking BEFORE the first
            // content token; opening the bubble (with a blinking caret) at
            // "writing the answer…" shows something is happening while the
            // model reasons. The bubble never lies: it holds no text until
            // real deltas arrive, and it is removed on final/error/cancel.
            startBubble();
          }
          else setOrb('planning');
          if (event.context) showContext(event.context);
        } else if (event.event === 'delta') {
          startBubble();
          streamed += event.text;
          // repaint markdown-lite progressively (same renderer as final
          // turns); a caret element trails the text so growth is visible
          const para = live.querySelector('p');
          para.replaceChildren();
          renderInline(streamed, para);
          const caret = document.createElement('span');
          caret.className = 'caret';
          para.append(caret);
          chat.scrollTop = chat.scrollHeight;
        } else if (event.event === 'final') {
          if (live) live.remove();
          renderTurn(event.turn);
          showContext(event.turn.context);
          if (event.turn.status !== 'complete') retryButton.hidden = false;
        } else if (event.event === 'error') {
          if (live) live.remove();
          turnstatus.textContent = '';
          noteLine.textContent = event.error || 'The answer failed.';
          retryButton.hidden = false;
          setPill('model error', 'offline');
        }
      }
    }
  } catch (error) {
    if (error.name === 'AbortError') return;  // switch/cancel already handled
    if (seq === runSeq) noteLine.textContent = error.message;
  } finally {
    if (seq === runSeq) {
      busy = false;
      askButton.disabled = false;
      cancelButton.hidden = true;
      turnstatus.textContent = '';
      setOrb('idle');
      if (pill.classList.contains('busy')) refreshConnection();
    }
  }
}

function showContext(context) {
  if (!context) return;
  const modes = {
    full_transcript: 'Full transcript included.',
    relevant_sections: 'Relevant sections + whole-session overview included.',
  };
  contextLine.innerHTML = '';
  const lead = document.createElement('b');
  lead.textContent = modes[context.mode] || context.mode;
  contextLine.append(lead, ' ' + (context.note || ''));
}

askForm.onsubmit = (event) => {
  event.preventDefault();
  const question = questionInput.value.trim();
  if (!question || busy) return;
  lastQuestion = question;
  const userBox = renderTurn({role: 'user', text: question, status: 'complete',
                              created_at: new Date().toISOString(), index: -1});
  questionInput.value = '';
  streamTurn('/api/jobs/' + recordingId + '/chat', {question});
};

retryButton.onclick = () => streamTurn('/api/jobs/' + recordingId + '/chat/retry', {});

cancelButton.onclick = async () => {
  if (!recordingId) return;
  try { await post('/api/jobs/' + recordingId + '/chat/cancel', {}); } catch (error) {}
  abandonRun();
  setPill('cancelled — partial answer kept below', 'idle');
};

/* ---------------- connection state ---------------- */

async function refreshConnection() {
  try {
    const config = await api('/api/assistant/config');
    if (config.reachable) {
      setPill('model: ' + trunc(config.model || config.configured_model, 34), 'ready');
      const limit = (config.max_context_tokens / 1024).toFixed(0);
      modelLine.innerHTML = '';
      modelLine.append('Model ', document.createElement('strong'));
      modelLine.querySelector('strong').textContent = config.model || config.configured_model;
      modelLine.append(' at ', config.base_url, ' · context limit ' + limit + 'K tokens (configured). Context sizes are estimates, not token counts; the server reports actual usage with each answer.');
      if (config.server_n_ctx && config.server_n_ctx !== config.max_context_tokens) {
        modelLine.append(' (server reports ' + (config.server_n_ctx / 1024).toFixed(0) + 'K).');
      }
    } else {
      setPill('model server unreachable', 'offline');
      modelLine.textContent = 'The configured model server (' + config.base_url +
        ') is not answering. Start it; SecureNote will not retry-spam it.';
    }
  } catch (error) {
    setPill('workspace unreachable', 'offline');
  }
}

/* ---------------- orb (honest state only) ---------------- */

const view = {w: 0, h: 0};
function resize() {
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  view.w = orbCanvas.clientWidth;
  view.h = orbCanvas.clientHeight;
  orbCanvas.width = Math.round(view.w * dpr);
  orbCanvas.height = Math.round(view.h * dpr);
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
  const cy = h * 0.46;
  const base = Math.min(w, h) * 0.2;
  let scale = 1 + 0.02 * Math.sin((t * 2 * Math.PI) / 3.4);
  if (orbMode === 'preparing') scale = 1 + 0.03 * Math.sin((t * 2 * Math.PI) / 1.8);
  if (orbMode === 'planning' || orbMode === 'reading')
    scale = 1 + 0.045 * Math.sin((t * 2 * Math.PI) / 1.2);
  if (orbMode === 'generating')
    scale = 1 + 0.05 * Math.sin((t * 2 * Math.PI) / 0.9) + 0.03 * Math.sin((t * 2 * Math.PI) / 0.37);
  const r = base * scale;
  const halo = ctx.createRadialGradient(cx, cy, r * 0.4, cx, cy, r * 2.2);
  halo.addColorStop(0, rgba(INDIGO, orbMode === 'idle' ? 0.08 : 0.16));
  halo.addColorStop(1, rgba(CYAN, 0));
  ctx.fillStyle = halo;
  ctx.fillRect(0, 0, w, h);
  if (!reduced && orbMode !== 'idle') {
    ctx.lineWidth = 1.4;
    for (let k = 0; k < 2; k += 1) {
      const phase = (t / 1.6 + k / 2) % 1;
      ctx.strokeStyle = rgba(CYAN, (1 - phase) * 0.28);
      ctx.beginPath();
      ctx.arc(cx, cy, r * (1.2 + 1.6 * phase), 0, Math.PI * 2);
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

/* ---------------- boot (same local-session gate as before) ---------------- */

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
  await refreshConnection();
  await loadRecordings();
}

boot();
