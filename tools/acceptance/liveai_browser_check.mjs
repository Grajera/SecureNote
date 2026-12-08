/* SecureNote Live AI — browser acceptance pass driven through real headless
   Chromium over CDP (no dependencies beyond Node >= 21 built-ins).

   WHAT RUNS (all product routes, real model server untouched):
     review.py #1 on a FRESH state dir, two disposable synthetic sessions via
     POST /api/example (examples/media/business.wav), ffmpeg preview prep,
     real Basalt answers, then checks 1-11 from the acceptance brief.
     review.py #2 on a COPY of the state with SECURENOTE_ASSISTANT_URL aimed
     at a closed local port (provider-error config; Basalt never touched).

   Evidence: run.log, checks.json, console.jsonl, screenshots/, chat/
   snapshots, run-meta.json (exact argv/versions). */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';

const argv = process.argv.slice(2);
function arg(name, def) {
  const i = argv.indexOf('--' + name);
  return i >= 0 ? argv[i + 1] : def;
}
// Defaults are portable: REPO resolves from this script's location inside
// the checkout; CHROME comes from $CHROME_PATH or per-OS common paths
// (override with --chrome <path>).
const REPO = path.resolve(arg('repo', path.join(import.meta.dirname, '..', '..')));
const CHROME = arg('chrome', process.env.CHROME_PATH || (
  process.platform === 'darwin'
    ? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
    : process.platform === 'win32'
      ? 'C:/Program Files/Google/Chrome/Application/chrome.exe'
      : 'google-chrome'));
const PYTHON = arg('python', process.env.SECURENOTE_PYTHON || path.join(
  REPO, '.venv', process.platform === 'win32' ? 'Scripts' : 'bin',
  process.platform === 'win32' ? 'python.exe' : 'python'));
const OUT = path.resolve(arg('out'));
const PORT1 = Number(arg('port1', 8791));
const PORT2 = Number(arg('port2', 8792));
const CDP_PORT = Number(arg('cdp', 9223));
const STATE = path.join(OUT, 'state');
const STATE2 = path.join(OUT, 'state-error');
// Optional: start from a PRESERVED state (layout probe re-checks a page with
// real conversation content without re-running the model).
const COPYSTATE = arg('copystate', '') ? path.resolve(arg('copystate')) : '';
const MODEL_URL = 'http://127.0.0.1:8080';
const DEAD_URL = 'http://127.0.0.1:8099';

fs.mkdirSync(OUT, { recursive: true });
fs.mkdirSync(path.join(OUT, 'screenshots'), { recursive: true });
fs.mkdirSync(path.join(OUT, 'chat'), { recursive: true });
if (COPYSTATE) fs.cpSync(COPYSTATE, STATE, { recursive: true, filter: (src) => !src.endsWith('.lock') });

const logLines = [];
function log(msg) {
  const line = new Date().toISOString() + ' ' + msg;
  logLines.push(line);
  console.log(line);
}
function saveLog() {
  fs.writeFileSync(path.join(OUT, 'run.log'), logLines.join('\n') + '\n');
}

const checks = [];
function record(id, title, pass, observed, kind = 'hard') {
  checks.push({ id, title, pass: !!pass, kind, observed });
  log('CHECK ' + id + ' [' + (pass ? 'PASS' : 'FAIL') + '] ' + title +
      ' :: ' + JSON.stringify(observed).slice(0, 300));
}
function observe(id, title, observed) {
  checks.push({ id, title, pass: null, kind: 'observation', observed });
  log('OBS   ' + id + ' ' + title + ' :: ' + JSON.stringify(observed).slice(0, 300));
}

/* ---------------- tiny stdlib http client with session cookie ------------- */
function httpRequest(port, method, urlPath, { body, headers } = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request(
      { host: '127.0.0.1', port, path: urlPath, method, headers },
      (res) => {
        const chunks = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => resolve({
          status: res.statusCode,
          headers: res.headers,
          text: Buffer.concat(chunks).toString('utf-8'),
        }));
      });
    req.on('error', reject);
    if (body) req.write(body);
    req.end();
  });
}

/* ---------------- process helpers ----------------------------------------- */
const processes = [];
function spawnServer(tag, port, stateDir, env = {}) {
  return new Promise((resolve, reject) => {
    fs.mkdirSync(stateDir, { recursive: true });
    log('SPAWN ' + tag + ': ' + PYTHON + ' review.py --state ' + stateDir +
        ' --port ' + port + ' --no-browser env=' + JSON.stringify(env));
    // cwd = evidence dir on purpose: review.py globs `demo*/laptop` under the
    // CWD for extra catalog roots, and running it from the repo would mix
    // historical demo sessions into this acceptance run's picker. Models are
    // reached by absolute path instead. (Harness lesson, 2026-12-07.)
    const proc = spawn(PYTHON,
      [path.join(REPO, 'review.py'), '--state', stateDir, '--port', String(port), '--no-browser',
       '--model-dir', path.join(REPO, 'models', 'base.en'),
       '--rag-model-dir', path.join(REPO, 'models', 'flan-t5-small')],
      { cwd: OUT, env: { ...process.env, ...env }, stdio: ['ignore', 'pipe', 'pipe'] });
    processes.push({ tag, proc });
    let out = '';
    let settled = false;
    proc.stdout.on('data', (c) => {
      out += c.toString();
      const match = out.match(/#session=([0-9a-f]{64})/);
      if (match && !settled) { settled = true; resolve({ proc, key: match[1] }); }
    });
    proc.stderr.on('data', (c) => log('[' + tag + ':err] ' + c.toString().trim()));
    proc.on('exit', (code) => {
      log('EXIT ' + tag + ' code=' + code);
      if (!settled) {
        settled = true;
        reject(new Error(tag + ' exited before printing launch URL (code ' + code + ')\n' + out));
      }
    });
    setTimeout(() => { if (!settled) { settled = true; reject(new Error('launch URL timeout')); } }, 60000);
  });
}

async function waitForHttpReady(port, timeoutMs = 60000) {
  const start = Date.now();
  for (;;) {
    try {
      const res = await httpRequest(port, 'GET', '/favicon.ico');
      if (res.status === 204) return;
    } catch {}
    if (Date.now() - start > timeoutMs) throw new Error('server on ' + port + ' never became ready');
    await new Promise((r) => setTimeout(r, 500));
  }
}

/* ---------------- CDP client (browser websocket, flat sessions) ----------- */
class CDPClient {
  constructor(url) {
    this.ws = new WebSocket(url);
    this.nextId = 1;
    this.pending = new Map();
    this.listeners = [];
    this.ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(typeof ev.data === 'string' ? ev.data : Buffer.from(ev.data).toString());
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.method + ': ' + JSON.stringify(msg.error)));
        else resolve(msg.result);
      } else if (msg.method) {
        for (const listener of this.listeners) listener(msg);
      }
    });
  }
  ready() {
    return new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true });
      this.ws.addEventListener('error', () => reject(new Error('CDP websocket error')), { once: true });
    });
  }
  send(method, params = {}, sessionId) {
    const id = this.nextId++;
    this.ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
    return new Promise((resolve, reject) => this.pending.set(id, { resolve, reject }));
  }
  on(listener) { this.listeners.push(listener); }
}

const consoleEvents = [];
const pageErrors = [];
function makePage(cdp) {
  let sessionId = null;
  const page = {
    name: 'page',
    async attach(targetId) {
      const { sessionId: id } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
      sessionId = id;
      await cdp.send('Runtime.enable', {}, id);
      await cdp.send('Page.enable', {}, id);
      await cdp.send('Log.enable', {}, id);
      cdp.on((msg) => {
        if (msg.sessionId !== id) return;
        if (msg.method === 'Runtime.exceptionThrown') {
          const d = msg.params.exceptionDetails;
          pageErrors.push({ page: page.name, kind: 'exception', text: d.exception?.description || d.text });
        } else if (msg.method === 'Runtime.consoleAPICalled' && ['error', 'warning'].includes(msg.params.type)) {
          consoleEvents.push({ page: page.name, level: msg.params.type,
            text: (msg.params.args || []).map((a) => a.value ?? a.description ?? a.type).join(' ') });
        } else if (msg.method === 'Log.entryAdded') {
          const e = msg.params.entry;
          if (['error', 'warning'].includes(e.level)) {
            consoleEvents.push({ page: page.name, level: e.level, source: e.source, text: e.text, url: e.url });
          }
        } else if (msg.method === 'Page.javascriptDialogOpening') {
          log('DIALOG auto-accepted: ' + msg.params.message);
          cdp.send('Page.handleJavaScriptDialog', { accept: true }, id).catch(() => {});
        }
      });
    },
    async navigate(url) { await cdp.send('Page.navigate', { url }, sessionId); },
    // Fragment-only navigations (same path, new #session key) do NOT reload
    // the page in Chromium; the old boot state and dead session cookie would
    // persist (pass 1 lesson). Force a real reload through about:blank.
    async goto(url) {
      await cdp.send('Page.navigate', { url: 'about:blank' }, sessionId);
      await new Promise((r) => setTimeout(r, 300));
      await cdp.send('Page.navigate', { url }, sessionId);
    },
    async js(expr) {
      const r = await cdp.send('Runtime.evaluate',
        { expression: expr, returnByValue: true, awaitPromise: true }, sessionId);
      if (r.exceptionDetails) {
        throw new Error('JS error: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
      }
      return r.result.value;
    },
    async wait(expr, timeout = 120000, every = 1000) {
      const start = Date.now();
      for (;;) {
        let value = false;
        try { value = await page.js(expr); } catch {}
        if (value) return value;
        if (Date.now() - start > timeout) throw new Error('wait timeout: ' + expr.slice(0, 160));
        await new Promise((r) => setTimeout(r, every));
      }
    },
    async screenshot(name) {
      const r = await cdp.send('Page.captureScreenshot', { format: 'png' }, sessionId);
      fs.writeFileSync(path.join(OUT, 'screenshots', name), Buffer.from(r.data, 'base64'));
      log('SCREENSHOT ' + name);
    },
    async metrics(width, height) {
      await cdp.send('Emulation.setDeviceMetricsOverride',
        { width, height, deviceScaleFactor: 1, mobile: false }, sessionId);
    },
  };
  return page;
}

async function newTarget(cdp, name) {
  const { targetId } = await cdp.send('Target.createTarget', { url: 'about:blank' });
  const page = makePage(cdp);
  page.name = name;
  await page.attach(targetId);
  return page;
}

/* ---------------- chat.json helpers --------------------------------------- */
function chatFile(id) { return path.join(STATE, 'assistant', id, 'chat.json'); }
function readChat(id) {
  return fs.existsSync(chatFile(id)) ? JSON.parse(fs.readFileSync(chatFile(id), 'utf-8')) : { turns: [] };
}
function chatSnapshot(tag, id) {
  if (!fs.existsSync(chatFile(id))) return null;
  const chat = readChat(id);
  fs.writeFileSync(path.join(OUT, 'chat', tag + '-' + id.slice(0, 8) + '.json'),
    JSON.stringify(chat, null, 1));
  return chat;
}

// A settled turn means: expected bubble count reached, no streaming bubble,
// last assistant badge is 'answered'. Count-anchored so an earlier answered
// bubble can never satisfy the wait (race fixed 2026-12-07 pass 1).
const settled = (n) => `(()=>{const t=document.querySelectorAll('#chat .turn.assistant');
  if(t.length!==${n})return false;
  if(document.querySelector('#chat .turn.assistant.streaming'))return false;
  const last=t[t.length-1];
  return !!(last&&last.querySelector('.badge')&&last.querySelector('.badge').textContent==='answered')})()`;

// Wait until the server has no run in flight for a recording (GET chat busy
// flag) and the persisted chat ends on a settled assistant turn. Never reload
// or rewrite chat.json while a generation is live: the reload would honestly
// cancel it (documented behavior) and poison the next check (pass 1 lesson).
async function waitForQuiet(admin, id) {
  const start = Date.now();
  for (;;) {
    const chatState = JSON.parse((await admin('GET', '/api/jobs/' + id + '/chat')).text);
    const last = chatState.turns[chatState.turns.length - 1];
    if (!chatState.busy && (!last || last.role !== 'assistant' ||
        ['complete', 'interrupted', 'failed', 'truncated'].includes(last.status))) return chatState;
    if (Date.now() - start > 300000) throw new Error('quiet timeout for ' + id);
    await new Promise((r) => setTimeout(r, 1500));
  }
}

/* =========================== main ========================================= */
async function main() {
  const runMeta = {
    started_at: new Date().toISOString(),
    node: process.version,
    argv: process.argv,
    model_server_probed_only: MODEL_URL,
    note: 'Browser acceptance of Live AI. Synthetic disposable sessions from ' +
      'examples/media/business.wav via the product import route. Model server ' +
      'used exactly as the product does; never started, stopped or reconfigured.',
  };
  fs.writeFileSync(path.join(OUT, 'run-meta.json'), JSON.stringify(runMeta, null, 2));

  const basaltBefore = await fetch(MODEL_URL + '/v1/models').then((r) => r.json());
  const basaltModel = basaltBefore.data?.[0]?.id;
  log('BASALT before: ' + basaltModel);

  /* --- fresh workspace server + two disposable sessions --- */
  let srv1 = await spawnServer('workspace#1', PORT1, STATE);
  await waitForHttpReady(PORT1);

  async function session(port, key) {
    const res = await httpRequest(port, 'POST', '/api/session', {
      headers: { Origin: 'http://127.0.0.1:' + port, 'X-Session-Key': key },
    });
    if (res.status !== 200) throw new Error('session key rejected: ' + res.status);
    const cookie = res.headers['set-cookie'][0].split(';')[0];
    const csrf = JSON.parse(res.text).csrf;
    return { cookie, csrf };
  }
  let s1 = await session(PORT1, srv1.key);
  async function admin(method, urlPath, body = '') {
    return httpRequest(PORT1, method, urlPath, {
      headers: {
        Cookie: s1.cookie, Origin: 'http://127.0.0.1:' + PORT1,
        'X-Review-CSRF': s1.csrf, 'Content-Type': 'application/json',
      },
      body,
    });
  }
  let ids = [];
  let A, B;
  if (COPYSTATE) {
    const jobs = JSON.parse((await admin('GET', '/api/jobs')).text);
    A = jobs[0].id; B = (jobs[1] || jobs[0]).id; // fewer than 2 sessions is legal
    log('copystate sessions A=' + A + ' B=' + B + ' (import skipped)');
  } else {
    for (let i = 0; i < 2; i++) {
      const res = await admin('POST', '/api/example');
      if (res.status !== 201) throw new Error('example import failed: ' + res.status + ' ' + res.text);
      ids.push(JSON.parse(res.text).id);
    }
    [A, B] = ids;
    log('imported sessions A=' + A + ' B=' + B);
    for (const id of ids) await admin('POST', '/api/jobs/' + id + '/prepare');
  }

  if (!COPYSTATE) {
  const importStart = Date.now();
  for (;;) {
    const jobs = JSON.parse((await admin('GET', '/api/jobs')).text);
    const statusOf = (id) => (jobs.find((j) => j.id === id) || {}).status;
    if (statusOf(A) === 'completed' && statusOf(B) === 'completed') break;
    if (['failed'].includes(statusOf(A)) || ['failed'].includes(statusOf(B)))
      throw new Error('pipeline failed: ' + statusOf(A) + '/' + statusOf(B));
    if (Date.now() - importStart > 420000) throw new Error('transcription never finished (A=' + statusOf(A) + ' B=' + statusOf(B) + ')');
    await new Promise((r) => setTimeout(r, 2000));
  }
  for (const id of ids) {
    for (;;) {
      const d = JSON.parse((await admin('GET', '/api/jobs/' + id)).text);
      if (d.preview === 'ready') break;
      if (d.preview === 'failed') throw new Error('preview conversion failed for ' + id);
      await new Promise((r) => setTimeout(r, 1500));
    }
  }
  }
  const detailA = JSON.parse((await admin('GET', '/api/jobs/' + A)).text);
  log('sessions completed; A has ' + detailA.segments.length + ' segments, duration ' +
      detailA.duration + ', preview ready');
  runMeta.session_a = A;
  runMeta.session_b = B;
  runMeta.session_a_segments = detailA.segments.length;
  runMeta.session_a_duration = detailA.duration;

  /* --- Chrome + CDP --- */
  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-first-run',
    '--remote-debugging-port=' + CDP_PORT, '--remote-allow-origins=*',
    '--user-data-dir=' + path.join(OUT, 'chrome-profile'),
    '--autoplay-policy=no-user-gesture-required',
    'about:blank',
  ], { stdio: 'ignore' });
  processes.push({ tag: 'chrome', proc: chrome });
  let version = null;
  for (let i = 0; i < 60 && !version; i++) {
    await new Promise((r) => setTimeout(r, 500));
    try { version = await fetch('http://127.0.0.1:' + CDP_PORT + '/json/version').then((r) => r.json()); } catch {}
  }
  if (!version) throw new Error('chrome CDP never came up');
  runMeta.chrome = version['Browser'];
  log('CHROME ' + version['Browser']);
  const cdp = new CDPClient(version.webSocketDebuggerUrl);
  await cdp.ready();

  const live = await newTarget(cdp, 'live');
  const liveUrl = (key) => 'http://127.0.0.1:' + PORT1 + '/live#session=' + key;
  await live.navigate(liveUrl(srv1.key));
  await live.wait('document.getElementById("recording") && document.getElementById("recording").options.length === ' + (COPYSTATE ? 1 : 2), 60000);
  const options = await live.js('Array.from(document.getElementById("recording").options).map(o=>o.value)');
  log('picker options (picker order): ' + options.join(', '));
  if (!options.includes(A) || !options.includes(B)) throw new Error('picker lost the imported sessions: ' + options.join(','));

  if (argv.includes('probe')) {
    // Layout probe (added 2026-12-07): one narrow-viewport measurement, no
    // model calls, then exit. Pass 3's CHECK 11 numbers PREDATE the live.css
    // fix (the page had already loaded its stylesheet when the edit landed),
    // so this verifies the fix before a full pass is spent on it. Measurement
    // expression must stay identical to CHECK 11's.
    await live.metrics(390, 700);
    await new Promise((r) => setTimeout(r, 800));
    const narrow = await live.js(`(()=>{const d=document.documentElement;const sel=(s)=>{const el=document.querySelector(s);if(!el)return {visible:false};const r=el.getBoundingClientRect();return {x:Math.round(r.x),right:Math.round(r.right),y:Math.round(r.y),visible:r.width>0&&r.height>0}};const offenders=[];for(const el of document.querySelectorAll('*')){const r=el.getBoundingClientRect();if(r.right>d.clientWidth+1)offenders.push({tag:el.tagName,cls:el.className.toString().slice(0,40),right:Math.round(r.right),width:Math.round(r.width)});}const over=[];for(const el of document.querySelectorAll('*')){if(el.clientWidth>0&&el.scrollWidth>el.clientWidth+1)over.push({tag:el.tagName,cls:el.className.toString().slice(0,40),sw:el.scrollWidth,cw:el.clientWidth});}return {scrollWidth:d.scrollWidth,clientWidth:d.clientWidth,offenders:offenders.slice(0,8),over:over.slice(0,10),recording:sel('#recording'),question:sel('#question'),player:sel('#player'),ask:sel('#askButton')}})()`);
    await live.screenshot('probe-390.png');
    // Track-level overflow hunt: none of the inner elements overflow their
    // own boxes, so one BODY grid row's min-content contribution sizes the
    // 399px track. Hide regions one at a time and re-measure; the region
    // whose removal drops scrollWidth to 390 owns the culprit.
    log('PROBE rows ' + JSON.stringify(await live.js(`(()=>{const rows=['.topbar','.composer','#askForm','.frame'];return rows.map(sel=>{const f=document.querySelector(sel);if(!f)return [sel,'missing'];return [sel,Math.round(f.getBoundingClientRect().width),Array.from(f.children).map(c=>(c.id||c.className)+':d'+getComputedStyle(c).display[0]+':w'+Math.round(c.getBoundingClientRect().width)+':mw'+getComputedStyle(c).minWidth)]});})()`)));
    const bisect = await live.js(`(async()=>{const d=document.documentElement;const out=[];const probe=async(sel)=>{const el=document.querySelector(sel);if(!el){out.push([sel,'missing']);return;}const old=el.style.display;el.style.display='none';await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));out.push([sel,d.scrollWidth]);el.style.display=old;await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));};for(const sel of ['#askForm','#question','#askButton','#cancelButton','#retryButton','.note-line','#turnstatus','.composer']) await probe(sel);const hideAll=async(pre)=>{const els=[...document.querySelectorAll(pre)];const olds=els.map(e=>e.style.display);els.forEach(e=>e.style.display='none');await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));out.push(['all:'+pre,d.scrollWidth]);els.forEach((e,i)=>e.style.display=olds[i]);await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));};await hideAll('.composer *');return out})()`);
    log('PROBE bisect ' + JSON.stringify(bisect));
    record('probe', '390px layout probe (copystate gives real conversation content; no model calls)',
      narrow.scrollWidth <= narrow.clientWidth + 1 &&
      narrow.recording.visible && narrow.question.visible && narrow.player.visible &&
      narrow.recording.right <= narrow.clientWidth + 1,
      { narrow });
    fs.writeFileSync(path.join(OUT, 'checks.json'), JSON.stringify({ checks }, null, 1));
    return;
  }

  const pillText = () => live.js('document.getElementById("pill-text").textContent');
  const select = (id) => live.js(`(()=>{const s=document.getElementById('recording');s.value=${JSON.stringify(id)};s.dispatchEvent(new Event('change'));})()`);
  const ask = (q) => live.js(`(()=>{const i=document.getElementById('question');i.value=${JSON.stringify(q)};document.getElementById('askForm').requestSubmit();})()`);
  const assistantBubbles = () => live.js(`Array.from(document.querySelectorAll('#chat .turn.assistant')).map(b=>{const p=b.querySelector('p');return {text:p?p.textContent:'',badge:(b.querySelector('.badge')||{}).textContent||''}})`);
  const userBubbles = () => live.js(`Array.from(document.querySelectorAll('#chat .turn.user p')).map(p=>p.textContent)`);

  /* ---------- check 1: select session, ask, watch the stream ---------- */
  try {
    await select(A);
    await live.wait('document.getElementById("context-line").textContent.includes("Ask anything")', 30000);
    const q1 = 'What decisions were made in this meeting? Quote the timestamps.';
    await ask(q1);
    const pillDuring = await pillText();
    const buttonDisabled = await live.js('document.getElementById("askButton").disabled');
    await live.wait('document.querySelector("#chat .turn.assistant.streaming") !== null', 240000);
    const early = await live.js('document.querySelector("#chat .turn.assistant.streaming p").textContent.length');
    await new Promise((r) => setTimeout(r, 4000));
    const later = await live.js('document.querySelector("#chat .turn.assistant.streaming") ? document.querySelector("#chat .turn.assistant.streaming p").textContent.length : -1');
    await live.wait(settled(1), 300000);
    const turns = await assistantBubbles();
    const finalTurn = turns[turns.length - 1];
    observe('1.stream', 'pill + Ask button during run', { pillDuring, buttonDisabled });
    record('1', 'select session, ask question, response streams then lands as an answered turn',
      pillDuring.includes('generating') && buttonDisabled && (later > early || later === -1) &&
      finalTurn.badge === 'answered' && finalTurn.text.length > 40,
      { pillDuring, earlyChars: early, laterChars: later, badge: finalTurn.badge,
        contextLine: await live.js('document.getElementById("context-line").textContent'),
        answer: finalTurn.text.slice(0, 400) });
  } catch (e) { record('1', 'streaming answer', false, String(e)); }

  /* ---------- check 2: follow-up completes using conversation history ------ */
  try {
    const q2 = 'What exact deadline was attached to the first decision you mentioned?';
    await ask(q2);
    await live.wait(settled(2), 300000);
    const turns = await assistantBubbles();
    const users = await userBubbles();
    record('2', 'follow-up completes using conversation history (dependency of the answer text judged soft, kept as seen)',
      users.length === 2 && turns.length === 2 && turns[1].badge === 'answered' && turns[1].text.length > 20,
      { q2, answer: turns[1].text.slice(0, 400) }, 'soft');
  } catch (e) { record('2', 'follow-up turn', false, String(e)); }

  /* ---------- check 3a: click a real citation chip; player seeks ---------- */
  try {
    await live.wait('document.getElementById("player").duration > 0', 60000);
    const duration = await live.js('document.getElementById("player").duration');
    const chips = await live.js(`(()=>{const last=Array.from(document.querySelectorAll('#chat .turn.assistant')).pop();return Array.from(last.querySelectorAll('p button.src')).map(b=>({label:b.textContent,title:b.title}))})()`);
    if (!chips.length) throw new Error('the real-model answers carried no inline citation chips this run (3b still tests the form on seeded state)');
    await live.js(`(()=>{const last=Array.from(document.querySelectorAll('#chat .turn.assistant')).pop();last.querySelectorAll('p button.src')[0].click();})()`);
    await live.wait('document.getElementById("player").currentTime > 0.05', 15000);
    const seekedTo = await live.js('document.getElementById("player").currentTime');
    const parsed = (s) => s.split(':').map(Number).reduce((acc, v) => acc * 60 + v, 0);
    const expected = parsed(chips[0].label);
    record('3a', 'real-model inline citation renders as a chip and clicking it seeks the player',
      Math.abs(seekedTo - expected) <= 2 && expected < duration,
      { chip: chips[0], expected, currentTime: seekedTo, duration });
  } catch (e) { record('3a', 'real-model citation chip seek', false, String(e)); }

  /* ---------- check 4a: Save as note on a real answered turn --------------- */
  // 2026-12-08: one click on "Save as note" now opens the timestamp picker
  // (lead asked the note anchor be chosen, not always the first cited time),
  // so the harness clicks the LAST chip — "here" (player position) when the
  // player has been used, else the last cited source, never the default
  // first — and asserts the bookmark carries exactly that time.
  try {
    await live.js(`(()=>{const b=Array.from(document.querySelectorAll('#chat .notebtn')).pop();b.click();})()`);
    await live.wait('document.querySelectorAll("#chat .notepick .src").length >= 1', 15000);
    const picked = await live.js(`(()=>{const row=Array.from(document.querySelectorAll('#chat .notepick')).pop();const chips=row.querySelectorAll('.src');const c=chips[chips.length-1];const label=c.textContent;c.click();return label})()`);
    await live.wait('document.getElementById("note-line").textContent.includes("saved as a note")', 15000);
    // Post-save UI contract (lead 2026-12-08): picker row closes, and the
    // button RE-ARMS as "Save another note" — one answer, many bookmarks.
    const after = await live.js(`(()=>({closed: document.querySelectorAll('#chat .notepick').length === 0,
      buttons: Array.from(document.querySelectorAll('#chat .notebtn')).map(b=>b.textContent).join('|')}))()`);
    const detail = JSON.parse((await admin('GET', '/api/jobs/' + A)).text);
    const bookmark = detail.annotation.bookmarks[0];
    const want = picked.replace('here · ', '').split(':').map(Number)
      .reduce((acc, v) => acc * 60 + v, 0);
    record('4a', 'Save as note opens a timestamp picker; the CHOSEN timestamp (last chip, not the default first) becomes the bookmark start; the picker closes and the button re-arms for multiple saves',
      after.closed && after.buttons.includes('Save another note') &&
      !!bookmark && bookmark.text.length > 20 &&
      Math.abs(bookmark.start - want) <= 2,
      { bookmarkText: bookmark?.text.slice(0, 160), start: bookmark?.start, pickedChip: picked, after });
  } catch (e) { record('4a', 'save as note', false, String(e)); }

  /* ---------- check 3b: SEEDED turn with combined + unknown citations ------ */
  try {
    await waitForQuiet(admin, A);  // never seed while a generation is in flight
    const seg = detailA.segments[2] || detailA.segments[0];
    const stamp = new Date(seg.start * 1000).toISOString().slice(11, 19) + '.00';
    const chat = readChat(A);
    const seededText = 'The team decided to use the local server for all meeting recordings [' +
      stamp + ' s2]. Someone also mentioned a raffle [s9999] and a coffee budget [s99999].';
    chat.turns.push({
      role: 'assistant', text: seededText, status: 'complete',
      created_at: new Date().toISOString(),
      sources: [{ id: 's2', start: seg.start }],
      issues: ['unknown_citation:s9999', 'unknown_citation:s99999'],
      context: { mode: 'full_transcript', note: 'SEEDED SYNTHETIC TURN — exercises citation-form rendering; not a model answer' },
      model: 'seeded', latency_ms: 0, index: chat.turns.length,
    });
    fs.writeFileSync(chatFile(A), JSON.stringify(chat, null, 1));
    await live.goto(liveUrl(srv1.key));
    await live.wait('document.getElementById("recording").options.length === 2', 60000);
    await select(A);
    await live.wait('document.querySelectorAll("#chat .turn.assistant").length >= 3', 60000);
    await live.wait('document.getElementById("player").duration > 0', 60000);
    // renderTurn appends TWO .contextnote divs (context note, then "flags:");
    // read them all — the first one is the context note (pass 2 lesson).
    const seeded = await live.js(`(()=>{const turns=Array.from(document.querySelectorAll('#chat .turn.assistant'));const last=turns[turns.length-1];const chip=last.querySelector('p button.src');return {chip:!!chip, chipLabel:chip?chip.textContent:'', rawText:last.querySelector('p').textContent, notes:Array.from(last.querySelectorAll('.contextnote')).map(n=>n.textContent)}})()`);
    const combinedClickable = seeded.chip && seeded.rawText.includes('[s9999]') && seeded.rawText.includes('[s99999]');
    await live.js(`(()=>{const turns=Array.from(document.querySelectorAll('#chat .turn.assistant'));turns[turns.length-1].querySelector('p button.src').click();})()`);
    await live.wait('document.getElementById("player").currentTime > 0.05', 15000);
    const seek = await live.js('document.getElementById("player").currentTime');
    const flagLine = (seeded.notes || []).join(' | ');
    const flagsOk = flagLine.includes('flags: unknown_citation:s9999, unknown_citation:s99999');
    record('3b', 'SEEDED turn: combined [HH:MM:SS.00 sN] citation renders as a clickable chip that seeks; unknown [sN] markers stay visible as plain text and are flagged',
      combinedClickable && flagsOk && Math.abs(seek - seg.start) <= 2,
      { chipLabel: seeded.chipLabel, seekTo: seek, segmentStart: seg.start, flags: seeded.flags,
        note: 'SEEDED state, not a model answer; the combined citation FORM on the real model was observed in demo-liveai-citationfix 2026-12-07' });
  } catch (e) { record('3b', 'seeded citation-form check', false, String(e)); }

  /* ---------- check 4b: the note survived reload, visible in the Workspace - */
  let workspace = null;
  try {
    const wantBookmark = JSON.parse((await admin('GET', '/api/jobs/' + A)).text)
      .annotation.bookmarks[0];
    workspace = await newTarget(cdp, 'workspace');
    await workspace.navigate('http://127.0.0.1:' + PORT1 + '/#session=' + srv1.key);
    await workspace.wait('document.querySelectorAll("#library button[data-recording-id]").length >= 2', 60000);
    await workspace.js('document.querySelector(\'#library button[data-recording-id="' + A + '"]\').click()');
    // a real bookmark card, not the empty-state placeholder (pass 2 lesson)
    await workspace.wait('document.querySelectorAll("#bookmarks article.note-card").length >= 1', 30000);
    const bm = await workspace.js('Array.from(document.querySelectorAll("#bookmarks article.note-card p")).map(p=>p.textContent).join("|")');
    record('4b', 'note survives reload: a real bookmark card matching the saved answer appears in the Workspace after a fresh page load',
      bm.length > 20 && wantBookmark && bm.slice(0, 80).includes(wantBookmark.text.slice(0, 40)),
      { bookmarkCardText: bm.slice(0, 200), serverBookmark: wantBookmark && wantBookmark.text.slice(0, 80) });
  } catch (e) { record('4b', 'note survives reload (workspace view)', false, String(e)); }

  /* ---------- check 5: cancel mid-answer, question kept, interrupted, retry  */
  try {
    const q3 = 'List every action item, every number and every deadline mentioned, and explain each one in a full paragraph.';
    const usersBefore = readChat(A).turns.filter((t) => t.role === 'user').length;
    await ask(q3);
    await live.wait('document.querySelector("#chat .turn.assistant.streaming") && document.querySelector("#chat .turn.assistant.streaming p").textContent.length > 20', 300000);
    await live.js('document.getElementById("cancelButton").click()');
    await new Promise((r) => setTimeout(r, 2000));
    const pillAfter = await pillText();
    const usersInDom = await userBubbles();
    await live.goto(liveUrl(srv1.key));
    await live.wait('document.getElementById("recording").options.length === 2', 60000);
    await select(A);
    await live.wait('document.querySelectorAll("#chat .turn.assistant").length >= 4', 60000);
    const interruptedTurn = await live.js(`(()=>{const b=Array.from(document.querySelectorAll('#chat .turn.assistant')).pop().querySelector('.badge');return {text:b?b.textContent:'',cls:b?b.className:''}})()`);
    const chatNow = chatSnapshot('after-cancel', A);
    const lastTurn = chatNow.turns[chatNow.turns.length - 1];
    const retryVisible = await live.js('!document.getElementById("retryButton").hidden');
    const completedBefore = chatNow.turns.filter((t) => t.role === 'assistant' && t.status === 'complete').length;
    const scarsBefore = chatNow.turns.filter((t) => t.role === 'assistant' && t.status === 'interrupted').length;
    const totalAssistantsNow = chatNow.turns.filter((t) => t.role === 'assistant').length;
    await live.js('document.getElementById("retryButton").click()');
    // count-anchored: the retry's completed turn is assistant #totalAssistantsNow+1
    await live.wait(settled(totalAssistantsNow + 1), 300000);
    const chatAfter = chatSnapshot('after-retry', A);
    const completedAfter = chatAfter.turns.filter((t) => t.role === 'assistant' && t.status === 'complete').length;
    // chatNow (taken AFTER the cancel) already contains the cancel's scar;
    // the retry must not add another and must not re-run it.
    const scars = chatAfter.turns.filter((t) => t.role === 'assistant' && t.status === 'interrupted').length;
    const usersAfter = chatAfter.turns.filter((t) => t.role === 'user').length;
    record('5', 'cancel mid-answer: question remains, partial turn persisted and badged interrupted; Retry adds exactly one completed turn, scar stays, no question duplicate',
      pillAfter.includes('cancelled') && interruptedTurn.text === 'interrupted' &&
      lastTurn.status === 'interrupted' && (lastTurn.text || '').length > 0 && retryVisible &&
      completedAfter === completedBefore + 1 && scars === scarsBefore && usersAfter === usersBefore + 1,
      { pillAfter, badge: interruptedTurn, persistedStatus: lastTurn.status,
        persistedChars: (lastTurn.text || '').length, completedBefore, completedAfter,
        scars: { before: scarsBefore, after: scars }, userTurns: { before: usersBefore, after: usersAfter } });
  } catch (e) { record('5', 'cancel + retry', false, String(e)); }

  /* ---------- check 6: switch sessions while a response is running ---------- */
  try {
    const q4 = 'Summarize the meeting room atmosphere and name every person mentioned, one detailed paragraph per point.';
    await ask(q4);
    await live.wait('document.querySelector("#chat .turn.assistant.streaming") !== null', 300000);
    await select(B);
    await live.wait('document.getElementById("context-line").textContent.includes("Ask anything")', 30000);
    const leakSamples = [];
    for (let i = 0; i < 4; i++) {
      await new Promise((r) => setTimeout(r, 2000));
      leakSamples.push({
        bAssistantTurns: await live.js('document.querySelectorAll("#chat .turn.assistant").length'),
        bChatChars: (await live.js('document.getElementById("chat").textContent')).length,
        pill: await pillText(),
      });
    }
    const leaked = leakSamples.some((s) => s.bAssistantTurns > 0);
    const chatB = readChat(B);
    let switchedRun = null;
    const pollStart = Date.now();
    for (;;) {
      const chatA = readChat(A);
      const last = chatA.turns[chatA.turns.length - 1];
      if (last && last.role === 'assistant' && ['interrupted', 'complete', 'failed'].includes(last.status)) {
        switchedRun = last;
        break;
      }
      if (Date.now() - pollStart > 300000) break;
      await new Promise((r) => setTimeout(r, 2000));
    }
    chatSnapshot('after-switch', A);
    await select(A);
    await live.wait('document.querySelectorAll("#chat .turn.assistant").length >= 6', 60000);
    record('6', 'switching recordings mid-answer paints nothing into the other session; the abandoned run persists into the recording that asked for it',
      !leaked && chatB.turns.length === 0 && switchedRun && ['interrupted', 'complete', 'failed'].includes(switchedRun.status),
      { samples: leakSamples, bChatTurns: chatB.turns.length,
        aLastTurn: switchedRun && { status: switchedRun.status, chars: (switchedRun.text || '').length } });
  } catch (e) { record('6', 'session switch isolation', false, String(e)); }

  /* ---------- check 7: competing requests → understandable busy state ------ */
  try {
    const busy2 = await newTarget(cdp, 'live2');
    await busy2.navigate(liveUrl(srv1.key));
    await busy2.wait('document.getElementById("recording").options.length >= 2', 60000);
    const q5 = 'Walk through the meeting second by second and describe every exchange you can find in as much detail as possible.';
    await ask(q5);
    await live.wait('document.querySelector("#chat .turn.assistant.streaming") !== null || document.getElementById("turnstatus").textContent.length > 0', 300000);
    const askDisabledOnBusyTab = await live.js('document.getElementById("askButton").disabled');
    const pillOnBusyTab = await pillText();
    await busy2.js(`(()=>{const s=document.getElementById('recording');s.value=${JSON.stringify(B)};s.dispatchEvent(new Event('change'));})()`);
    await busy2.js(`(()=>{const i=document.getElementById('question');i.value='What was the budget in this meeting?';document.getElementById('askForm').requestSubmit();})()`);
    await busy2.wait('document.getElementById("note-line").textContent.includes("model call is running")', 60000);
    const busyMsg = await busy2.js('document.getElementById("note-line").textContent');
    const bTurnCount = readChat(B).turns.length;
    await live.js('document.getElementById("cancelButton").click()');
    const settleStart = Date.now();
    for (;;) {
      const last = readChat(A).turns[readChat(A).turns.length - 1];
      if (last && last.role === 'assistant' && ['interrupted', 'complete', 'failed'].includes(last.status)) break;
      if (Date.now() - settleStart > 300000) break;
      await new Promise((r) => setTimeout(r, 2000));
    }
    await new Promise((r) => setTimeout(r, 1200));
    record('7', 'competing request while busy: own Ask disabled + busy pill; second page gets a plain-language "another local model call is running" 409 before any model call',
      askDisabledOnBusyTab && pillOnBusyTab.includes('generating') &&
      busyMsg.includes('Another local model call is running') && bTurnCount === 0,
      { askDisabledOnBusyTab, pillOnBusyTab, busyMsg, bTurnsRejected: bTurnCount });
  } catch (e) { record('7', 'busy state', false, String(e)); }

  /* ---------- check 8: provider error via a test config (Basalt untouched) -- */
  try {
    // .processor.lock is OS-locked by the live server; the copy must skip it
    // (the copied server creates its own).
    fs.cpSync(STATE, STATE2, { recursive: true, filter: (src) => !src.endsWith('.lock') });
    const srv2 = await spawnServer('workspace#2(dead-model)', PORT2, STATE2, {
      SECURENOTE_ASSISTANT_URL: DEAD_URL,
    });
    await waitForHttpReady(PORT2);
    // server-side first: the config route must report the dead URL honestly
    const s2 = await session(PORT2, srv2.key);
    const cfg2 = JSON.parse((await httpRequest(PORT2, 'GET', '/api/assistant/config',
      { headers: { Cookie: s2.cookie } })).text);
    log('STEP 8.server config: reachable=' + cfg2.reachable + ' base=' + cfg2.base_url +
        ' error=' + cfg2.error);
    await live.goto('http://127.0.0.1:' + PORT2 + '/live#session=' + srv2.key);
    try {
      await live.wait('document.getElementById("pill-text").textContent.includes("unreachable")', 60000);
    } catch (e) {
      log('STEP 8.diag: ' + JSON.stringify(await live.js(`({href: location.href, pill: document.getElementById("pill-text")?.textContent, gated: document.body?.classList.contains('gated'), gateHidden: document.getElementById('gate')?.hidden})`)));
      throw e;
    }
    const pillOffline = await pillText();
    const modelLine = await live.js('document.getElementById("model-line").textContent');
    await live.js(`(()=>{const s=document.getElementById('recording');s.value=${JSON.stringify(B)};s.dispatchEvent(new Event('change'));})()`);
    await live.wait('document.getElementById("context-line").textContent.length > 5', 30000);
    await ask('Does the model server answer here?');
    // Product wording for a refused connection (SEEN pass 4, 2026-12-07):
    // note-line gets the turn error "unavailable: [WinError 10061] ...
    // refused it"; the pill says "model server unreachable" and the model
    // line says "is not answering". Accept that taxonomy, nothing vaguer.
    await live.wait('/unavailable|unreachable|refused/i.test(document.getElementById("note-line").textContent)', 90000);
    const errorShown = await live.js('document.getElementById("note-line").textContent');
    const retryVisible = await live.js('!document.getElementById("retryButton").hidden');
    const failed2 = JSON.parse(fs.readFileSync(path.join(STATE2, 'assistant', B, 'chat.json'), 'utf-8'));
    const failedTurnPersisted = failed2.turns[failed2.turns.length - 1];
    await live.goto('http://127.0.0.1:' + PORT2 + '/live#session=' + srv2.key);
    await live.wait('document.querySelectorAll("#chat .turn.assistant").length >= 1', 60000);
    const failedBadge = await live.js(`(()=>{const b=Array.from(document.querySelectorAll('#chat .turn.assistant')).pop().querySelector('.badge');return b?b.textContent:''})()`);
    record('8', 'provider unreachable (test config, closed local port): honest pill + model line, named error shown, turn persisted failed with provider_* issue, Retry offered; Basalt untouched',
      pillOffline.includes('unreachable') && modelLine.includes('not answering') &&
      /unavailable|unreachable|refused/i.test(errorShown) && retryVisible && failedBadge === 'failed' &&
      failedTurnPersisted.status === 'failed' && (failedTurnPersisted.issues || []).some((i) => i.startsWith('provider_')),
      { pillOffline, modelLine: modelLine.slice(0, 160), errorShown, failedBadge,
        persisted: { status: failedTurnPersisted.status, issues: failedTurnPersisted.issues } });
  } catch (e) { record('8', 'provider error handling', false, String(e)); }

  /* ---------- check 9: SecureNote restart → conversation persists ---------- */
  try {
    await waitForQuiet(admin, A);
    const before = chatSnapshot('before-restart', A);
    srv1.proc.kill();
    await new Promise((r) => setTimeout(r, 3000));
    srv1 = await spawnServer('workspace#1-restarted', PORT1, STATE);
    await waitForHttpReady(PORT1);
    s1 = await session(PORT1, srv1.key);
    await live.goto(liveUrl(srv1.key));
    await live.wait('document.getElementById("recording").options.length >= 1', 60000);
    await select(A);
    await live.wait('document.getElementById("context-line").textContent.includes("Conversation restored")', 30000);
    const restored = await assistantBubbles();
    const contextLine = await live.js('document.getElementById("context-line").textContent');
    const badges = restored.map((t) => t.badge);
    const expectedBadges = before.turns.filter((t) => t.role === 'assistant').map((t) =>
      t.status === 'complete' ? 'answered' : t.status);
    // one real question on B so the purge in check 10 has assistant state to remove
    await select(B);
    await live.wait('document.getElementById("context-line").textContent.includes("Ask anything")', 30000);
    await ask('What decision was made in this meeting?');
    await live.wait(settled(1), 300000);
    const bHasChat = fs.existsSync(path.join(STATE, 'assistant', B, 'chat.json'));
    record('9', 'restart SecureNote: conversation reloads intact (same turns + badges, "Conversation restored" line); B gets a real chat turn as purge fodder',
      contextLine.includes('Conversation restored') &&
      JSON.stringify(badges) === JSON.stringify(expectedBadges) && bHasChat,
      { badges, expectedBadges, assistantTurns: restored.length, bHasChat });
  } catch (e) { record('9', 'persistence across restart', false, String(e)); }

  /* ---------- check 10: Trash / Restore / Purge of the disposable session --- */
  try {
    const jobB = JSON.parse(fs.readFileSync(path.join(STATE, 'inbox', B, 'job.json'), 'utf-8'));
    const resultName = jobB.result_directory;
    const bFilesBefore = {
      chat: fs.existsSync(path.join(STATE, 'assistant', B, 'chat.json')),
      runlog: fs.existsSync(path.join(STATE, 'assistant', B, 'run.jsonl')),
    };
    const wsDump = async (step) => {
      const state = await workspace.js(`(()=>({url:location.href, items:Array.from(document.querySelectorAll('#library button[data-recording-id]')).map(b=>b.dataset.recordingId.slice(0,8)), message:document.getElementById('message').textContent}))()`);
      log('STEP 10.' + step + ' ' + JSON.stringify(state));
      return state;
    };
    const wsSelect = async (id, step) => {
      await wsDump(step);
      // The trash-view label toggles BEFORE its async refreshLibrary() lands,
      // so an immediate item query can still see the PREVIOUS view (SEEN
      // pass 4: correct B-trash reported as "library lacks B"). Poll for it.
      const present = await workspace.wait(`!!document.querySelector('#library button[data-recording-id="${id}"]')`, 15000).then(() => true).catch(() => false);
      if (!present) throw new Error('library lacks ' + id.slice(0, 8) + ' at step ' + step);
      await workspace.js('document.querySelector(\'#library button[data-recording-id="' + id + '"]\').click()');
      // delete/restore/purge act on `current`, which boot auto-select and the
      // async renderLibrary re-render can overwrite between our click and the
      // action click. Act only once the clicked item visibly holds .selected
      // (lesson recorded from pass 3, 2026-12-07).
      await workspace.wait(`(()=>{const b=document.querySelector('#library button[data-recording-id="${id}"]');return !!b&&b.classList.contains('selected')})()`, 20000);
    };
    const wsTrashView = async (on, step) => {
      // Keying the toggle on item COUNT was wrong (pass 3): after trashing 1
      // of 2 recordings, the still-active view also shows exactly 1 item, so
      // the wait passed before the view had actually switched. Key on the
      // toggle's own label instead.
      await workspace.js('document.getElementById("trashView").click()');
      await workspace.wait(`document.getElementById("trashView").textContent.includes(${on ? "'Back'" : "'Open Trash'"})`, 20000);
      await wsDump(step);
    };
    await workspace.goto('http://127.0.0.1:' + PORT1 + '/#session=' + srv1.key);
    await workspace.wait('document.querySelectorAll("#library button[data-recording-id]").length >= 2', 60000);
    await wsSelect(B, 'select-for-trash');
    await workspace.wait('!document.getElementById("deleteRecording").hidden', 20000);
    await workspace.js('document.getElementById("deleteRecording").click()');
    await workspace.wait('document.getElementById("message").textContent.includes("Moved to Trash")', 30000);
    await live.goto(liveUrl(srv1.key));
    await live.wait('document.getElementById("recording").options.length === 1', 60000);
    const pickerAfterTrash = await live.js('Array.from(document.getElementById("recording").options).map(o=>o.value)');
    await wsTrashView(true, 'trash-open-restore');
    await wsSelect(B, 'trash-restore');
    await workspace.js('document.getElementById("restoreRecording").click()');
    await workspace.wait('document.getElementById("message").textContent.includes("Recording restored")', 30000);
    await wsTrashView(false, 'back-after-restore');
    await wsSelect(B, 're-trash');
    await workspace.js('document.getElementById("deleteRecording").click()');
    await workspace.wait('document.getElementById("message").textContent.includes("Moved to Trash")', 30000);
    await wsTrashView(true, 'trash-open-purge');
    await wsSelect(B, 'trash-purge');
    await workspace.js('document.getElementById("purgeRecording").click()');
    await workspace.wait('document.getElementById("message").textContent.includes("deleted")', 30000);
    await live.goto(liveUrl(srv1.key));
    await live.wait('document.getElementById("recording").options.length === 1', 60000);
    await new Promise((r) => setTimeout(r, 1500));
    const gone = {
      inbox: !fs.existsSync(path.join(STATE, 'inbox', B)),
      assistant: !fs.existsSync(path.join(STATE, 'assistant', B)),
      preview: !fs.existsSync(path.join(STATE, 'previews', B + '.mp3')),
      review: !fs.existsSync(path.join(STATE, 'reviews', B + '.json')),
      results: !fs.existsSync(path.join(STATE, 'results', resultName)),
    };
    await live.goto(liveUrl(srv1.key));
    await live.wait('document.getElementById("recording").options.length === 1', 60000);
    const pickerAfterPurge = await live.js('Array.from(document.getElementById("recording").options).map(o=>o.value)');
    record('10', 'Trash→(Live AI picker drops it)→Restore→Trash→Purge on the disposable session; purge removes inbox, assistant state (chat.json + run.jsonl), preview, annotation and results',
      bFilesBefore.chat && pickerAfterTrash.length === 1 && Object.values(gone).every(Boolean) &&
      pickerAfterPurge.length === 1 && pickerAfterPurge[0] === A,
      { bFilesBefore, pickerAfterTrash, gone, pickerAfterPurge });
  } catch (e) { record('10', 'trash/restore/purge', false, String(e)); }

  /* ---------- check 11: console errors + narrow window layout -------------- */
  try {
    await live.goto(liveUrl(srv1.key));
    await live.wait('document.getElementById("recording").options.length >= 1', 60000);
    await live.metrics(1280, 800);
    await new Promise((r) => setTimeout(r, 800));
    await live.screenshot('live-1280.png');
    await live.metrics(390, 700);
    await new Promise((r) => setTimeout(r, 800));
    const narrow = await live.js(`(()=>{const d=document.documentElement;const sel=(s)=>{const el=document.querySelector(s);if(!el)return {visible:false};const r=el.getBoundingClientRect();return {x:Math.round(r.x),right:Math.round(r.right),y:Math.round(r.y),visible:r.width>0&&r.height>0}};const offenders=[];for(const el of document.querySelectorAll('*')){const r=el.getBoundingClientRect();if(r.right>d.clientWidth+1)offenders.push({tag:el.tagName,cls:el.className.toString().slice(0,40),right:Math.round(r.right),width:Math.round(r.width)});}const over=[];for(const el of document.querySelectorAll('*')){if(el.clientWidth>0&&el.scrollWidth>el.clientWidth+1)over.push({tag:el.tagName,cls:el.className.toString().slice(0,40),sw:el.scrollWidth,cw:el.clientWidth});}return {scrollWidth:d.scrollWidth,clientWidth:d.clientWidth,offenders:offenders.slice(0,8),over:over.slice(0,10),recording:sel('#recording'),question:sel('#question'),player:sel('#player'),ask:sel('#askButton')}})()`);
    await live.screenshot('live-390.png');
    const jsErrors = pageErrors.filter((e) => !/autoplay|AudioContext|not allowed to start/i.test(e.text));
    // The busy-state check EXPECTS a 409 on /chat (that is the designed
    // rejection path); Chrome logs every non-2xx fetch as a network console
    // error. Everything else at error level counts.
    const consoleErrors = consoleEvents.filter((e) => e.level === 'error' &&
      !/favicon|ERR_ABORTED|autoplay/i.test(e.text) &&
      !(/status of 409/.test(e.text) && /\/chat/.test(e.url || '')) &&
      // Check 9 intentionally KILLS server #1 mid-pass to prove restart
      // persistence; an in-flight or re-armed /api/jobs poll from the
      // workspace page lands in that window and Chrome logs the failed
      // fetch (SEEN pass 5: 2 such lines, both ERR_CONNECTION_REFUSED on
      // /api/jobs). The app catches the failure and shows "workspace
      // unreachable" — that catch path is exactly what check 9 then
      // proves by reloading the conversation after the restart.
      !(e.text.includes('ERR_CONNECTION_REFUSED') && /\/api\/jobs/.test(e.url || '')) &&
      // ...and its twin: if the page's poll lands AFTER the restarted
      // server is back, it authenticates against the OLD session cookie
      // and Chrome logs a 401 on /api/jobs (SEEN in the sanitized-tools
      // rerun). The app catches it and shows the reconnect message —
      // the same restart-recovery check 9 proves — so this, too, is the
      // test's own kill/restart, not a product defect.
      !(e.text.includes('status of 401') && /\/api\/jobs/.test(e.url || '')));
    record('11', 'no uncaught page/console errors through the whole pass; 390px layout has no horizontal scroll and keeps picker/question/player on screen',
      jsErrors.length === 0 && consoleErrors.length === 0 &&
      narrow.scrollWidth <= narrow.clientWidth + 1 &&
      narrow.recording.visible && narrow.question.visible && narrow.player.visible &&
      narrow.recording.right <= narrow.clientWidth + 1,
      { narrow, jsErrors: jsErrors.slice(0, 6), consoleErrors: consoleErrors.slice(0, 6) });
  } catch (e) { record('11', 'console + narrow layout', false, String(e)); }

  /* ---------- wrap up ------------------------------------------------------ */
  const basaltAfter = await fetch(MODEL_URL + '/v1/models').then((r) => r.json()).catch(() => null);
  runMeta.basalt_after = basaltAfter?.data?.[0]?.id || 'unreachable';
  runMeta.basalt_unchanged = runMeta.basalt_after === basaltModel;
  fs.writeFileSync(path.join(OUT, 'console.jsonl'),
    consoleEvents.map((e) => JSON.stringify(e)).join('\n') + '\n' +
    pageErrors.map((e) => JSON.stringify(e)).join('\n') + '\n');
  const hard = checks.filter((c) => c.pass !== null);
  runMeta.checks_total = hard.length;
  runMeta.checks_passed = hard.filter((c) => c.pass).length;
  fs.writeFileSync(path.join(OUT, 'run-meta.json'), JSON.stringify(runMeta, null, 2));
  fs.writeFileSync(path.join(OUT, 'checks.json'), JSON.stringify({ runMeta, checks }, null, 1));
  log('SUMMARY ' + runMeta.checks_passed + '/' + hard.length + ' checks passed; Basalt unchanged: ' + runMeta.basalt_unchanged);
}

main().catch((e) => {
  log('FATAL ' + (e.stack || e));
  record('fatal', 'harness aborted', false, String(e && e.stack || e));
  fs.writeFileSync(path.join(OUT, 'checks.json'),
    JSON.stringify({ fatal: String(e && e.stack || e), checks }, null, 1));
}).finally(() => {
  saveLog();
  for (const { proc } of processes) { try { proc.kill(); } catch {} }
  setTimeout(() => process.exit(0), 1500);
});
