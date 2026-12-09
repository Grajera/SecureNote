# SecureNote

SecureNote is a local recording and note-taking application for classes, meetings, and personal use. It transcribes audio, keeps timestamped recordings and notes, and lets you ask questions about what was said. The goal is to make it easier to find information from past recordings without having to upload them to a cloud service.

The project started as part of ECE 6540 (AI Architecture) at Utah State University and now includes an experimental two-agent system for answering questions across multiple recordings.

## Quick start

You'll need 64-bit Python 3.10–3.12 (3.12 recommended) and FFmpeg, including `ffprobe`, on your PATH. The recording application supports Windows and Linux on x86-64. Initial setup needs internet access and several GB of free disk space for the models.

On Ubuntu or Debian:

```bash
sudo apt update
sudo apt install python3-venv ffmpeg
```

On Windows, install Python 3.12 and FFmpeg:

```powershell
winget install --id Gyan.FFmpeg -e
```

Clone the repository and start the application:

```powershell
git clone https://github.com/Grajera/SecureNote.git
cd SecureNote
py -3.12 start.py
```

or on Linux:

```bash
python3 start.py
```

You can also double-click `Start-SecureNote.cmd` on Windows.

On a fresh clone the menu defaults to option 1, so pressing Enter runs the full CPU setup and then starts the workspace. Setup creates a `.venv` virtual environment, installs the pinned dependencies, downloads the Whisper and answer models, and runs smoke tests that prove inference actually works before saving the choice. Existing recordings are never touched by setup, and setup is safe to re-run.

When setup finishes, the workspace opens in your browser at `127.0.0.1`. Keep the terminal running while using the application; stop it with Ctrl-C when you are done.

For NVIDIA GPU transcription, choose option 2 (or run `python start.py setup --device cuda`). GPU mode accelerates Whisper; the original per-recording question-answering model (FLAN-T5-small) runs on the CPU.

### Other commands

The launcher also supports running directly from the command line:

```bash
python start.py setup --device cpu --no-launch
python start.py setup --device cuda --no-launch
python start.py run
python start.py run --no-browser
python start.py run --port 9000
python start.py demo
python start.py test
```

### If setup fails

- **"Missing ffmpeg, ffprobe"** — install FFmpeg (above), then reopen the terminal so the new PATH is picked up. `ffprobe -version` should print a version.
- **"Environment missing. Run: python start.py setup --device cpu"** — the workspace needs the environment that setup creates; run the setup command (or choose option 1 in the menu).
- **pip or model downloads fail** — check internet access and disk space, then re-run setup; it resumes cleanly and preserves existing recordings and model files.
- **The workspace opens but imports fail** — confirm `ffmpeg` and `ffprobe` are both on PATH in the terminal that started the server.
- **Live AI shows a configuration error** — Live AI needs a local OpenAI-compatible model server (see [Live AI](#live-ai--chat-with-a-recording) below). The rest of the workspace works without one.

## Features

- Import audio and video or record audio directly.
- Generate timestamped transcripts locally using faster-whisper.
- Review recordings, seek to specific passages, and manage personal notes in a browser.
- **Live AI**: chat conversationally with any recorded session through your own local model server, with clickable source timestamps, streaming answers, and support for multi-hour sessions. **Clear this conversation** wipes the chat without touching the recording, its notes or bookmarks.
- **Multi-select in the library**: select several recordings to move them all to Trash, restore them together, or export their transcripts, notes and Live AI chats as one ZIP of text artifacts (audio stays on this machine; the ZIP's manifest lists exactly what each recording contains).
- Search transcripts and ask questions about individual recordings.
- Ask questions across multiple recordings using the Archivist and Verifier agents (currently through the CLI).
- Optionally retrieve external information from Wikipedia, with explicit query approval.

## Live AI — chat with a recording

Open the workspace and use the **Live AI →** link (it replaces the old live-capture page; microphone capture remains available through `Record-Live.cmd` and the recorder commands). Pick a completed recording and ask what happened, what was decided, what something means, or what changed — follow-up questions keep the conversation context. Answers cite source timestamps; clicking one plays that moment. **Save as note** turns an answer into a bookmark on the recording.

Live AI calls your locally hosted OpenAI-compatible model server directly from the SecureNote backend. The browser never sees the endpoint or any key, and no cloud API is used. Configure it in `assistant-config.json`:

```json
{
  "base_url": "http://127.0.0.1:8080",
  "model": "",
  "max_context_tokens": 262144,
  "request_timeout_seconds": 300
}
```

(On the development machine this is a locally hosted llama.cpp-style serve on `http://127.0.0.1:8080` running `qwen3.8-flash-next-iq3_s` with a 262144-token context — the same server the PA3 tools use.)

- An empty `model` is resolved from the server's `/v1/models` at startup.
- Configuration precedence: built-in defaults ← `assistant-config.json` ← environment variables (the environment always wins). Overrides: `SECURENOTE_ASSISTANT_URL`, `SECURENOTE_ASSISTANT_MODEL`, `SECURENOTE_ASSISTANT_CONTEXT_TOKENS`, `SECURENOTE_ASSISTANT_TIMEOUT`, `SECURENOTE_ASSISTANT_KEY_ENV` (the key itself lives only in that named environment variable). The `/api/assistant/config` route reports which source is in play for each key.
- `max_context_tokens` is the authoritative budget shared by transcript, conversation, tool results and the response. Sizes shown in the UI are estimates, not exact token counts (with the development model they ran 6–13% *under* the server's own counts; the server-reported count is shown with each finished answer); context-limit errors from the server are handled by dropping to overview+question context and saying so — never by quietly cutting the transcript.

**Long sessions.** Import and playback accept sessions up to 8 hours by default (`SECURENOTE_MAX_RECORDING_SECONDS`, 300–86400; raise the 2 GiB input size limit yourself for lossless many-hour files). When the full transcript fits the configured window it is used whole; when it does not, SecureNote builds cached per-section summaries, a whole-session overview that covers every section (gaps are stated), and pulls primary transcript passages for specific claims. The status line tells you which mode an answer used. Derived summaries and chat history are cached under `laptop-state/assistant/` and are deleted with the recording; the original transcript is never modified.

To see the whole path against your model server with a synthetic 3.6-hour session and record an evidence folder (`demo-liveai-*`):

```bash
python tools/run_live_ai_demo.py
```

## Asking questions with agents

The browser workspace offers two question paths: **Live AI** (above), a conversational assistant for one recording driven by your configured model server, and the original per-recording search-and-FLAN-T5 box, which still works offline. The PA3 agent system (Archivist + Verifier) runs separately from the command line and can search across recordings.

The Archivist retrieves relevant information, and the Verifier determines whether that information is sufficient to answer the question. They share an evidence board, allowing the Verifier to request additional information when needed. The orchestrator handles permissions, execution limits, citations, and publication of the final answer.

The following demonstrations use synthetic recordings and require only Python's standard library (3.10–3.12). No additional Python packages, transcription models, FFmpeg, or GPU are needed. You do not need to set up the recording application to run them.

### Try the demo without a model

```bash
python tools/run_pa3_demo.py
```

This uses a scripted provider to demonstrate how the agents exchange evidence, request additional information, and produce a cited answer. It does not perform actual model inference or make network requests.

To try the external knowledge tool against the live Wikipedia API:

```bash
python tools/run_pa3_demo.py --external --approve-term "discount factor"
```

This still uses the scripted provider, but makes a real external request. It demonstrates external retrieval and evidence storage, not model-generated external citations.

### Run with a local language model

SecureNote supports an OpenAI-compatible chat-completions endpoint. The configuration used during development and evaluation was:

| Setting | Value |
| --- | --- |
| Server | Strata (llama.cpp-backed) |
| Address | `http://127.0.0.1:8080` |
| Model | `qwen3.8-flash-next-iq3_s` |
| Temperature | 0.0 |
| JSON mode | Not required; responses are validated by SecureNote |

If you already have a compatible server running, use its address and model ID:

```bash
python tools/run_pa3_demo.py --provider openai --base-url http://127.0.0.1:8080 --model qwen3.8-flash-next-iq3_s --question "What did the team decide about backup storage?"
```

To allow external retrieval as well:

```bash
python tools/run_pa3_demo.py --provider openai --base-url http://127.0.0.1:8080 --model qwen3.8-flash-next-iq3_s --question "What does discounting mean, and what did we decide about it?" --external --approve-term "discount factor"
```

The model ID above belongs to the development server and is not included in this repository. Replace it with the ID advertised by your own server.

If you need a model server, download [llama.cpp](https://github.com/ggml-org/llama.cpp/releases) and a compatible instruct GGUF model, such as [Qwen2.5-7B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF). For example:

```bash
llama-server -m ./qwen2.5-7b-instruct-q4_k_m.gguf --alias qwen-local --host 127.0.0.1 --port 8080 -c 16384
```

Then run:

```bash
python tools/run_pa3_demo.py --provider openai --base-url http://127.0.0.1:8080 --model qwen-local --question "What did the team decide about backup storage?"
```

This alternative model has not been evaluated with SecureNote. Model choice affects tool selection, structured responses, and answer quality. A context window of at least 16K is recommended for the default prompt budget of 12,000 estimated tokens and generated output.

Each run prints the answer, confidence, citations, agent rounds, and any issues encountered. It also saves `result.json`, `board.json`, and `trace.jsonl` for inspection. The model and external network demos are separate from the browser workspace.

### Assignment deliverables

- [Architecture, failure injection report, and reflection](docs/PA3_REPORT.pdf)
- [Failure mode analysis (CSV)](docs/PA3_FMA.csv)
- [Failure mode analysis (Markdown)](docs/PA3_FMA.md)
- [Evaluation suite (JSON)](eval/PA3_EVAL_SUITE.json)
- [Evaluation suite (Markdown)](eval/PA3_EVAL_SUITE.md)
- [Supporting experimental evidence](evidence/INDEX.md)

The evaluation documents include successful results, observed failures, and known limitations.

## Testing and evaluation

Run the regression tests and retrieval evaluation from the repository root:

```bash
python -m unittest discover -s tests
python tools/run_retrieval_eval.py
python tools/run_pa3_experiments.py --suite inj
python tools/run_live_ai_demo.py
```

The last recorded regression run on the current tree passed all 309 tests (2026-12-08). The Live AI browser flow was verified end-to-end in Chrome on 2026-12-07 (`docs/LIVE_AI_ACCEPTANCE.md`); workspace UI changes made after that acceptance run have not been re-accepted. The earlier 276-test suite was additionally verified in a clean checkout. The evaluation includes 20 cases covering retrieval, agent coordination, security boundaries, and failure handling. Historical results are labeled separately from submission-revision results.

The system is still experimental. Retrieval is lexical (TF-IDF/BM25), rather than neural embeddings. Four of five retrieval evaluation gates passed; the cross-recording improvement was below the target. Some real-model runs failed to complete a feedback round or fully explain conflicting evidence. A deliberately planted false recording also produced a high-confidence answer with a valid citation, demonstrating that a citation alone cannot establish source reliability. These results are retained in the evaluation and failure-injection reports.

## Project structure

| Path | Purpose |
| --- | --- |
| `start.py` | Installation and application launcher |
| `device.py` | Recorder, local spool, and upload |
| `laptop.py` | Recording receiver and processing queue |
| `review.py`, `review_static/` | Browser workspace |
| `prototype/` | Transcription, storage, retrieval, agent logic, and model providers |
| `tools/` | Demonstrations and evaluation scripts |
| `tests/` | Automated tests |
| `examples/` | Synthetic recordings and fixtures |
| `docs/` | Project documentation and reports |
| `eval/`, `evidence/` | Evaluation definitions and recorded experimental results |

Downloaded models, virtual environments, and personal recordings are not included in the repository.

## Privacy and limitations

Transcription and the original question-answering pipeline run locally. Live AI sends the selected recording's transcript, conversation history, and generated summaries to the model server configured in `assistant-config.json` — keep that at a loopback address to keep inference on your own machine. For the agent system, model requests go to the server specified by `--base-url`; use a loopback address to keep inference on your own machine. External Wikipedia retrieval is disabled by default and requires an approved query term when using a real model.

The browser workspace binds to loopback. Recorder transfers use a device token and checksum, and remote transfers require HTTPS. Recordings and transcripts are not encrypted by SecureNote itself, so use an encrypted volume if needed. Deleting a recording from the workspace is not secure erasure and does not remove independent copies or backups.

The Raspberry Pi recorder design has not been tested on physical Pi hardware. The native Ollama provider is implemented but untested and is not available through the demo CLI. The PA3 Archivist/Verifier agents are not yet integrated into the browser workspace (Live AI is a separate, per-session conversational path). Live AI chats and their derived summaries are stored unencrypted on disk, like all other local recording data. Live AI's browser flows were accepted end-to-end on short sessions on one Windows machine (2026-12-07); multi-hour chatting has so far run only against the synthetic 3.6-hour fixture through the demo tool, its read-tools were proven only with deterministic tests (the development model never found a reason to invoke them in real runs), and the current 309-test suite has not yet been re-verified from a clean checkout without the local virtual environment (the 276-test clean-clone pass predates the Live AI tree).

## Documentation

- [User guide](docs/USER_GUIDE.md)
- [Recording pipeline architecture](docs/ARCHITECTURE.md)
- [Recorder and processor deployment](docs/TWO_ROLE_DEPLOYMENT.md)
- [Agent architecture](docs/PA3_ARCHITECTURE.md)
- [Architecture diagram](docs/DIAGRAM_PA3.svg)
- [Security and known gaps](docs/SECURITY_AND_GAPS.md)

### ECE 6540 assignment deliverables

| Deliverable | File |
| --- | --- |
| Project Assignment 2 report | [PA2 report](docs/Project_Assignment_2.md) |
| Project Assignment 3 report | [Architecture, failure injections, and reflection (PDF)](docs/PA3_REPORT.pdf) |
| Failure mode analysis | [CSV](docs/PA3_FMA.csv) · [Markdown](docs/PA3_FMA.md) |
| Evaluation suite | [JSON](eval/PA3_EVAL_SUITE.json) · [Markdown](eval/PA3_EVAL_SUITE.md) |
| Failure injection details | [Injection report](docs/PA3_INJECTION_REPORT.md) |
| Experimental evidence | [Evidence index](evidence/INDEX.md) · [Run details](docs/PA3_EVIDENCE_INDEX.md) |
| Regression results | [Test log](evidence/eval-results/regression-20261130T080117.log) |
| Assignment requirements | [Requirements](docs/PA3_REQUIREMENTS.md) · [Submission checklist](docs/PA3_SUBMISSION_CHECKLIST.md) |

---

Developed by Michael Grajera.
