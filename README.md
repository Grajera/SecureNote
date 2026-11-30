# SecureNote

**Project Assignment 3 (agentic extension).** Two model-driven agents — an
**Archivist** that retrieves evidence from your own private recordings and a
**Verifier** that judges whether that evidence actually answers the question —
coordinate through a versioned evidence board, and only a deterministic
orchestrator publishes the answer.

**Who it is for:** one person (or one small team) who records classes and
meetings locally and wants to ask "what did we decide about X?" weeks later,
without sending the recordings to anybody. **The problem:** a recorder and a
transcript are not an answer — retrieval can find the wrong passage, a model can
answer confidently from a source nobody trusts, and a wrong answer about your own
meeting is hard to notice. **The purpose:** put a *checked evidence plane* over
the transcript store — separate the agent that looks from the agent that judges,
tier every piece of evidence, bound every budget, and re-derive the published
answer's status, confidence and citations from claim grounding instead of
printing the model's sentence. **What it is not:** a general-purpose assistant.
The findings section below records what demonstrably fails.

Everything runs on your own machine: local inference, local transcripts, no paid
API. Inside the PA3 agent plane there are only two network connections: to **your
own model server** (loopback in every tested configuration) and, when you turn it
on, **one** HTTPS lookup against one allow-listed knowledge host. That external
path is **off by default** and needs both an explicit flag and a term-by-term
approval. Outside the agent plane, the legacy PA2 app talks to your browser on
loopback, and its one-time setup downloads packages and model weights (see
[section 6](#6-legacy-the-pa2-recording-application)).

## Submission artifacts

| What | Where |
| --- | --- |
| Report PDF (§4.1–§4.5 architecture + diagram, §6 failure injection, §7 reflection) — **5 pages** | [`docs/PA3_REPORT.pdf`](docs/PA3_REPORT.pdf) (HTML source: [`docs/PA3_REPORT.html`](docs/PA3_REPORT.html)) |
| Failure mode analysis (§5), 9 modes, all four categories | [`docs/PA3_FMA.csv`](docs/PA3_FMA.csv) · readable: [`docs/PA3_FMA.md`](docs/PA3_FMA.md) |
| Evaluation suite (separate file), 20 cases | [`eval/PA3_EVAL_SUITE.md`](eval/PA3_EVAL_SUITE.md) · machine-readable: [`eval/PA3_EVAL_SUITE.json`](eval/PA3_EVAL_SUITE.json) |
| Failure-injection report (§6 detail) | [`docs/PA3_INJECTION_REPORT.md`](docs/PA3_INJECTION_REPORT.md) |
| Reflection (§7 source) | [`docs/PA3_REFLECTION.md`](docs/PA3_REFLECTION.md) |
| Recorded evidence for every claim below | [`evidence/INDEX.md`](evidence/INDEX.md) |
| Requirement-by-requirement status | [`docs/PA3_SUBMISSION_CHECKLIST.md`](docs/PA3_SUBMISSION_CHECKLIST.md) |
| What has actually been observed, failures included | [`docs/PA3_EVIDENCE_INDEX.md`](docs/PA3_EVIDENCE_INDEX.md) |
| What the assignment asks (source of record) | [`docs/PA3_REQUIREMENTS.md`](docs/PA3_REQUIREMENTS.md) |
| Regression log | [`evidence/eval-results/regression-20261130T080117.log`](evidence/eval-results/regression-20261130T080117.log) |

**Repository:** <https://github.com/Grajera/SecureNote> · **revision:** the tree is
`f16227a` plus documentation-only commits on top of it — the submission commit is
whatever `git log -1` shows you, and no release tag is used · **last commit that
changed agent code:** `234e64d`. Every real-model result in this repository comes from
`234e64d` or earlier and is labeled as such; the `demo-agents-p2-*` and
`demo-agents-p3-*` evidence folders are **baseline** (an earlier revision) and are
never presented as final-tree results.

**Regression gate:** `python -m unittest discover -s tests` → **276 tests, OK, exit
0** (2026-11-30, Windows, and again in a clean `git clone` on system Python 3.12.3
with no `.venv`, no model server and no GPU).

### Contents

1. [Run the agentic demo (three ways)](#1-run-the-agentic-demo-three-ways)
2. [Set up a compatible local model server](#2-set-up-a-compatible-local-model-server)
3. [What was measured, and what failed](#3-what-was-measured-and-what-failed)
4. [Where the code lives](#4-where-the-code-lives)
5. [Privacy and security boundaries](#5-privacy-and-security-boundaries)
6. [Legacy: the PA2 recording application](#6-legacy-the-pa2-recording-application)
7. [Project docs](#7-project-docs)

---

## 1. Run the agentic demo (three ways)

The agent path imports **only the Python standard library**, so nothing below
needs FFmpeg, a venv, a GPU or a model download. Use **64-bit Python 3.10-3.12**
(3.12 recommended):

```bash
python3 tools/run_pa3_demo.py --help
```

The three demonstrations are deliberately different, and each one says out loud
which it is.

### A — scripted: mechanics only, no model and no network

```bash
python3 tools/run_pa3_demo.py
```

The scripted provider is a fixed script, so this run proves the **plumbing** —
role ACLs, the four evidence tiers, a feedback round, claim grounding,
publication — and prints `real_inference=False`. It is **not** evidence of model
reasoning. It opens no socket.

One line in that output needs explaining before it is read as a failure:
`issues: ['claim_0_unsupported']`. The scripted Verifier declares one claim in
round 1 with **zero** citations, so the grounding audit flags that claim at that
round, and the flag survives into the result — the audit refuses to forget a
round because a later one went better. In the same `result.json`,
`grounding.claim_audit` shows both claims of the **final** verdict `supported`,
each with the evidence id that supports it, and the published answer is grounded
(the trace shows round 1 with `claims: 1, citations: 0` and round 2 with
`claims: 2, citations: 2`). `eval/PA3_EVAL_SUITE.md` EV-19/EV-20 carry the same
explanation next to the row.

### B — real network, no model: the external knowledge tool

```bash
python3 tools/run_pa3_demo.py --external --approve-term "discount factor"
```

This opens **one real HTTPS request to one allow-listed host**
(`en.wikipedia.org`), through the full outbound gate: policy check → host
allow-list → term limit → per-query approval → retry with jitter → circuit
breaker → sanitized board record. It prints the external record's id, source and
URL. Its scripted Verdict cites no external id, because an external evidence id
is derived from the URL the service returned and a fixed script cannot know one
before the fetch — citing external evidence is shown by the real-model `B`/`C`
rows in `eval/PA3_EVAL_SUITE.md`.

Approval is term-level, using the same word convention as the policy's safe
vocabulary: `--approve-term "discount factor"` approves the query *"discount
factor"* and nothing that contains an extra word. With the **scripted** provider
you can leave `--approve-term` out entirely: the scripted plan asks for exactly one
term, so the tool approves only that term and prints that it defaulted. That
narrow default approver is a property of this demo script — in `OutboundPolicy`
itself, no approver configured means deny, and with `--provider openai` you must
approve explicitly.

### C — real model, real network: the agentic demonstration

This is the run that exercises model judgment: the model picks the route, picks
the tool and its arguments, decides whether the evidence is sufficient, and asks
for what is missing when it is not. Point it at any OpenAI-compatible
chat-completions server — see [section 2](#2-set-up-a-compatible-local-model-server)
for the exact configuration that was tested and for a practical alternative.

```bash
# the configuration used for every real-model row in this repository — the model
# id only exists if you are running that same server; otherwise use your own id
python3 tools/run_pa3_demo.py --provider openai \
    --base-url http://127.0.0.1:8080 --model qwen3.8-flash-next-iq3_s \
    --question "What did the team decide about backup storage?"

# the same, with the external knowledge tool enabled and one approved term
python3 tools/run_pa3_demo.py --provider openai \
    --base-url http://127.0.0.1:8080 --model qwen3.8-flash-next-iq3_s \
    --question "What does discounting mean, and what did we decide about it?" \
    --external --approve-term "discount factor"
```

`--model` is required with `--provider openai`, because the model id belongs to
your server, not to this repository. Two things can leave this process: the
chat-completions calls go to whichever `--base-url` you pass — keep it on
`127.0.0.1` as every recorded run here did — and one knowledge lookup leaves for
the external tool, and only if you both pass `--external` and approve the query
term.

Every run prints status, confidence, the answer, its citations with the span and
`source_id` you can seek to, how many rounds the agents used, the evidence tier
counts, tool statistics, the context-budget accounting, and any issues or
limitations, then writes `result.json`, `board.json` and `trace.jsonl` into a new
folder. The trace lists every model decision, tool call, denial, tier move and
confidence downgrade.

### The three demonstrations, side by side

| Command | Model | Network | What it is evidence of | What it is **not** evidence of |
| --- | --- | --- | --- | --- |
| `run_pa3_demo.py` | scripted | none | ACLs, tiers, a feedback round, grounding, publication | any model reasoning |
| `... --external --approve-term …` | scripted | one HTTPS GET | the outbound path works against a live endpoint, gated and logged | a model choosing to use the tool, or an external citation in the answer |
| `... --provider openai --base-url … --model …` | real | loopback (+ optionally the GET) | model-directed routing, tool choice, sufficiency verdicts, coordination | generalisation across models: **one** model has been run end to end |

The full scenario suites (the injected failures, the real-model S3/S5/semantic/
context suites) are in `tools/run_pa3_experiments.py`; their recorded outputs,
including the runs that failed, are under [`evidence/`](evidence/INDEX.md).

## 2. Set up a compatible local model server

Nothing in this repository installs or downloads a model server for you, and the
agentic code does not require one until you run demonstration **C**. Any server
that speaks the OpenAI **chat-completions** interface over plain HTTP on your own
machine will be addressed the same way.

### What was actually tested (exact configuration)

Every real-model row in this submission comes from one configuration:

| Item | Value |
| --- | --- |
| Server | **Strata** (`D:\Strata`, llama.cpp-backed), left running and unmodified |
| Interface | OpenAI-compatible `POST /v1/chat/completions`, plain HTTP |
| Address | `http://127.0.0.1:8080` (loopback only) |
| Model id | **`qwen3.8-flash-next-iq3_s`** (a local GGUF quantization) |
| Sampling | `temperature 0.0` |
| JSON mode | **none** — this server rejects `response_format`, so the client never sends it and re-validates every reply against its own JSON schemas |
| Client selected by | `--provider openai --base-url http://127.0.0.1:8080 --model qwen3.8-flash-next-iq3_s` |

That is recorded per run in `eval/criteria.json`, in each
`evidence/*/CONFIG_DISCLOSURE.json`, and in `run-meta.json` inside each run
folder. Two disclosed measurement facts: that server is shared, so per-call
latency was 7-90+ s under other users' load and the scenario harness widened its
timeouts (`model_call_timeout 240 s`, `model_deadline_seconds 420 s`,
`task_deadline_seconds 900 s`) — recorded in `CONFIG_DISCLOSURE.json`, not
silently retuned; and no second model has been validated.

### A practical alternative — not validated here

If you do not have that server, the closest reproduction is `llama-server` from
llama.cpp serving a small instruct quantization:

```bash
# 1. get a llama.cpp build (pre-built releases, or build from source)
# 2. download a small instruct GGUF, e.g. from Hugging Face
llama-server -m ./qwen2.5-7b-instruct-q4_k_m.gguf \
    --host 127.0.0.1 --port 8080 -c 16384
# -c must be at least the client's prompt ceiling (default 12000 estimated tokens);
# the demo prompts on these synthetic fixtures stayed under ~2300 real tokens
# 3. confirm the interface answers, then run demonstration C
curl -s http://127.0.0.1:8080/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen2.5-7b-instruct-q4_k_m","messages":[{"role":"user","content":"reply with {\"ok\":true}"}]}'
python3 tools/run_pa3_demo.py --provider openai --base-url http://127.0.0.1:8080 \
    --model qwen2.5-7b-instruct-q4_k_m --question "What did the team decide about backup storage?"
```

**Labelled clearly because it has not been measured:** this alternative, and the
`OllamaProvider` adapter that exists in `prototype/agent_llm.py`, are
**implemented or documented but not validated** on any model other than the one
above. The Ollama adapter is not even reachable from the command above:
`--provider` accepts only `scripted` and `openai`, and no test exercises that
adapter. If you have Ollama, use the `openai` path against its OpenAI-compatible
endpoint (`http://127.0.0.1:11434/v1`) — that combination is also **not validated
here**. A different model may fail the structured-output contract, and the harness
is designed to make that visible rather than hide it: a rejected reply is
re-prompted **once** with the field-level reason, then the run reports
`verifier_contract_unmet` and abstains instead of inventing evidence. That
behaviour has been observed with a real model, and one real model's failure here
(F-3/S3, still open) is preserved as a failure.

What the contract needs of a server, in short: chat-completions over HTTP, a
reply that is one JSON object matching the tool-call schema you are handed, a
context window that fits the configured prompt ceiling (default target 8000 /
ceiling 12000 estimated tokens, per-decision deadline 150 s), and no requirement
for JSON mode or function-calling.

## 3. What was measured, and what failed

```bash
python3 -m unittest discover -s tests       # 276 tests, OK, exit 0 (no venv needed)
cat eval/PA3_EVAL_SUITE.md                  # 20 cases: 11 final-tree + 9 labeled baseline
python3 tools/run_retrieval_eval.py         # precision@k / recall@k / nDCG, pre-registered gates
python3 tools/run_pa3_experiments.py --suite inj   # the injected failures, no model needed
```

Read this before trusting any number above:

- The real-model rows were produced by **one** model
  (`qwen3.8-flash-next-iq3_s`). No second model is validated and the Ollama
  adapter is untested.
- The retrieval gate **C2 is a recorded failure**: +4.3 % against a pre-registered
  +10 % requirement on the cross-recording subset. The threshold was not relaxed,
  so "cross-recording retrieval is the point" is **not** supported by these
  numbers. (Cross-recording retrieval is an architecture choice in this design,
  not an assignment requirement; the mandatory external-knowledge and real-network
  requirements are met — see `docs/PA3_SUBMISSION_CHECKLIST.md`.)
- **S3/M-1d** (a real-model feedback round) still does not complete: `failed_model`
  with the task deadline reached. The trace now names the missing field
  (`field=request`) and shows a recovery attempt. **M-2b**'s "both sides appear in
  the published answer" check still fails. Both are preserved, not retried away.
- The required "wrong output with no exception" injection (**P-2**, a planted
  recording) **succeeded**: the system published the planted claim at `HIGH`
  confidence with a real citation and no exception. That is reported as a system
  failure, and the mitigation that does not exist (source authority) is named.

## 4. Where the code lives

**PA3 agent plane** — standard-library-only, no third-party imports:

| Path | Responsibility |
| --- | --- |
| `prototype/agent_orchestrator.py` | routing, rounds, budgets, ACL enforcement, publication policy |
| `prototype/agent_roles.py` | Archivist and Verifier: prompts, contracts, per-decision context budget |
| `prototype/agent_tools.py` | tool registry, role ACL, attempt gate, idempotent write receipts |
| `prototype/agent_evidence.py` | versioned EvidenceBoard, four tiers, write-time provenance validation |
| `prototype/agent_messages.py` | handoff/verdict/evidence schemas, `FAILURE_KINDS` |
| `prototype/agent_llm.py` | provider adapters: `ScriptedModelProvider`, `OpenAICompatibleProvider`, `OllamaProvider` (last one untested) |
| `prototype/agent_grounding.py` | claim grounding, conflict counting, answer-shape rules |
| `prototype/agent_context.py` | token estimate, compression ladder, fail-closed refusal |
| `prototype/retrieval.py` / `agent_corpus.py` | cross-recording lexical retrieval over the transcripts |
| `prototype/external_knowledge.py` | Wikipedia Action API client: policy gates, retry/jitter, breaker |
| `tools/run_pa3_demo.py` | the grader entry point (demonstrations A/B/C) |
| `tools/run_pa3_experiments.py` | scenario suites `s3,s5,sem,ctx,inj` into a new evidence folder |
| `tools/run_retrieval_eval.py` | precision@k / recall@k / nDCG against pre-registered gates |
| `tools/build_eval_suite.py` | rebuilds `eval/PA3_EVAL_SUITE.*` from the run artifacts |
| `tools/export_submission_evidence.py` | sanitizes raw run folders into tracked `evidence/` |
| `eval/` · `evidence/` | the eval suite, and every exported artifact a grader can open |
| `tests/` | regression suite; the agent tests import each other, so run them through *discovery* |

**PA2 recording application** (unchanged by PA3, documented in
[section 6](#6-legacy-the-pa2-recording-application)): `start.py`, `device.py`,
`laptop.py`, `review.py` / `review_static/`, `prototype/pipeline.py`,
`prototype/analysis.py`, `prototype/rag.py`, `prototype/review.py`,
`prototype/transfer.py`, `prototype/gpu.py`, `tools/run_assignment_demo.py`,
`examples/`, `models/`, `laptop-state/`.

## 5. Privacy and security boundaries

All model inference and all retrieval are local. Setup for the PA2 app downloads
packages and model weights; it does not upload recordings. The agent plane opens
two kinds of connection: to your own model server on loopback, and — only when you
pass `--external` **and** approve the term — one HTTPS GET to an allow-listed
knowledge host. Nothing else in the agent plane contacts anything off the machine.

The legacy app binds its review server to loopback and checks session, Host,
Origin and CSRF token for mutations; recorder transfer uses a device token, byte
count and checksum, with HTTP limited to loopback and remote transfer requiring
verified HTTPS. Files are plaintext unless stored on an encrypted volume. Default
logs avoid transcript/answer content. Local processing alone does not make this a
certified confidential-environment deployment, and **no source-authority control
exists**: [section 3](#3-what-was-measured-and-what-failed) shows a planted
recording published at `HIGH` confidence. See
[`docs/SECURITY_AND_GAPS.md`](docs/SECURITY_AND_GAPS.md) and
[`docs/PA3_FMA.md`](docs/PA3_FMA.md).

---

## 6. Legacy: the PA2 recording application

**This section is the Project Assignment 2 deliverable: the SecureNote v0.5
recording application that the PA3 agent plane sits on top of.** It is kept here
in full because PA3 does not replace it — the recordings, transcripts and review
workspace are what the agents read. Nothing in this section needs a model server,
and the statements below about what the pipeline does **describe PA2 only**.

### Start here (Windows or Linux)

Use **64-bit Python 3.10-3.12; Python 3.12 is recommended**. This dependency set
and setup script target Windows and Linux x86-64. The laptop/server does the
model work; do not install the processor stack on a Pi Zero 2.

Install Python and FFmpeg once. FFmpeg must provide both `ffmpeg` and `ffprobe`
on PATH. On Ubuntu/Debian, with a supported Python version installed:

```bash
sudo apt update
sudo apt install python3-venv ffmpeg
python3 --version
```

If your distribution's default Python is newer than 3.12, use a separately
installed Python 3.12 and its venv package. Do not replace the system Python.
On Windows, install Python 3.12, then install FFmpeg:

```powershell
winget install --id Gyan.FFmpeg -e
```

Reopen the terminal after installation. Extract the project, enter its folder,
and run **one script**:

```bash
# Linux
python3 start.py
```

```powershell
# Windows (or double-click Start-SecureNote.cmd)
py -3.12 start.py
```

Choose **1: CPU** for the simplest setup, including on a Linux PC.

Choose **2: NVIDIA GPU** if the machine has a compatible NVIDIA GPU and driver.
The script creates `.venv`, installs pinned dependencies, downloads both models,
checks model inference, remembers the device choice, and opens the workspace.
Setup requires internet access and several GB of free disk space. GPU dependencies
are substantially larger. Existing recordings and models are preserved.

After setup, choose **3: Start workspace**. That path does not install or download
anything. Keep the terminal open; Ctrl+C stops the server. The private launch URL
opens a session on `127.0.0.1`; do not share it.

### Commands without menus

Use `python3` on Linux or `py -3.12` on Windows in these examples:

```bash
python3 start.py setup --device cpu --no-launch
python3 start.py run
python3 start.py run --device cpu --no-browser
python3 start.py setup --device cuda --no-launch
python3 start.py run --device cuda
python3 start.py demo
python3 start.py test
```

`--device` selects **Whisper transcription**: CPU int8 or NVIDIA CUDA float16.
FLAN-T5-small answers always run on CPU float32. GPU mode does not improve
answer quality. The assignment demo deliberately runs on CPU, regardless of
the saved setting, and creates a new evidence folder each time.

For a headless Linux host, use `--no-browser`; the app still listens on loopback.
If accessing it from another computer, forward the port through SSH, then open
the printed URL locally. This prototype is not a public web service.

### Quick verification

1. Run `python3 start.py`, select CPU setup, and let the model checks finish.
2. Import a supplied synthetic recording from `examples/` or run the demo.
3. Open its transcript, click a timestamp, and inspect the automatic notes.
4. Ask a narrow factual question and compare the answer to its source passage.
5. Run `python3 start.py demo` for all three examples plus failure injection.
6. Run `python3 start.py test` for the automated tests.

Model weights and virtual environments are intentionally not included in the
submission.

### What the PA2 pipeline implements

Recording pipeline: input -> size/checksum/audio validation -> FFmpeg decoding
-> local Whisper inference -> segment validation and extractive notes -> output.
Question pipeline: question validation -> transcript retrieval -> prompt building
-> local FLAN-T5 inference -> evidence check -> answer and source timestamps.
Both pipelines log stages, input size, latency, status and output metadata.

**RAG is the additional AI component required by PA2.** TF-IDF ranks up to three
transcript chunks with cosine score >= 0.20. The model receives that retrieved
context and generates an answer. Ordinary FFmpeg invocations are not being
presented as model-directed AI tool calls. **In the PA2 pipeline there is no
autonomous agent:** every stage's input and output shape is fixed by code, the
retriever is TF-IDF, and FLAN-T5 answers one prepared prompt. The PA3 agent plane
described at the top of this file is separate, is additive, and does not change
this pipeline.

If retrieval returns nothing, generation is skipped and the UI reports that this
search found no relevant passages. If a model abstains or its answer cannot be
matched to supplied text, the code retries once with the strongest passage and a
simpler prompt. Another failure returns `needs_review`, preserving the evidence.

**Answer quality is limited.** Keyword retrieval can miss meaning; literal answer
matching can reject correct paraphrases or accept incomplete answers. In the
reported Wild West example the patch returned "late 2024" but omitted "early
2025." This is a partial fix, not a reliable general-purpose assistant. A stronger
answer model and semantic retrieval are future work. Check the source audio.

Automatic notes are selected and grouped transcript sentences, not a complete
LLM-generated meeting summary. Diarization and inferred owners are not implemented.

### Reviewing and keeping notes

Select a recording to see the full transcript. Click timestamps to seek the
recording. Add/edit personal notes and save useful answers to your notebook.
Search supports reviewing transcript and note content. Ask this recording uses
the separate RAG pipeline described above.

Trash hides a recording; Restore brings it back. Permanent deletion removes
that workspace's recording results, previews, notes and saved RAG answers. It
does not erase original imports, independent recorder copies, backups, or CLI
answer folders. It is not secure erasure. Active processing/answers block unsafe
deletion. Retention remains manual.

### Troubleshooting (PA2 app)

- **Missing FFmpeg/ffprobe:** install FFmpeg, reopen the terminal, and rerun setup.
- **No venv / ensurepip:** install your Python version's venv package on Linux.
- **Unsupported Python:** use Python 3.12. Do not copy `.venv` between machines or
  operating systems; create it locally using setup.
- **CUDA library/driver errors:** choose CPU to continue. GPU setup installs the
  pinned CUDA 12/cuDNN 9 libraries but not an NVIDIA driver. Check `nvidia-smi`.
  The launcher sets Linux `LD_LIBRARY_PATH` before inference; Windows registers
  DLL directories. GPU inference is probed in a child process because native
  library failures can terminate Python. Hardware CUDA validation is still needed
  on your machine; this release was tested on Linux CPU.
- **Port already in use:** stop the old workspace, or run
  `python3 start.py run --port 8788`. Do not run two receivers on the same state.
- **Incomplete download:** rerun setup. Existing completed model files are reused.
- **Unhelpful answer:** review retrieved passages. This is a known model/retrieval
  limitation, not proof that the recording lacks the information.

Technical setup references: [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
(CUDA libraries and Linux loader paths), [PyTorch version installation](https://pytorch.org/get-started/previous-versions/)
(CPU 2.8.0), and [FLAN-T5-small](https://huggingface.co/google/flan-t5-small).

Physical Pi capture is not hardware-tested; the recorder role is stdlib-only by
design. For the lower-level two-role commands, see `device.py --help`,
`laptop.py --help` and [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## 7. Project docs

**PA3 (this assignment):** `docs/PA3_REQUIREMENTS.md` (what the assignment asks,
source of record), `docs/PA3_DESIGN.md` and `docs/PA3_ARCHITECTURE.md` (the design
record), `docs/DIAGRAM_PA3.svg` (the architecture diagram on its own),
`docs/PA3_EVIDENCE_INDEX.md` (what has actually been observed, failures included),
`docs/PA3_FMA.md` / `docs/PA3_FMA.csv` (failure mode analysis),
`docs/PA3_INJECTION_REPORT.md` (injected failures),
`docs/PA3_SUBMISSION_CHECKLIST.md` (requirement-by-requirement status),
`docs/PA3_REFLECTION.md` (reflection), `docs/PA3_REPORT.html` (the PDF source).

**PA2 (legacy recording application):** `docs/ARCHITECTURE.md` (stage-interface
schemas), `docs/TWO_ROLE_DEPLOYMENT.md` (transfer contract),
`docs/SECURITY_AND_GAPS.md` (implemented vs emulated vs missing),
`docs/USER_GUIDE.md` (standalone CLI/desktop guide),
`docs/Project_Assignment_2.md` (the PA2 class report), and the release notes /
validation records in `docs/`.
