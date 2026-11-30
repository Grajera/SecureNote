# SecureNote

SecureNote is a local recording and note-taking application for classes, meetings, and personal use. It transcribes audio, keeps timestamped recordings and notes, and lets you ask questions about what was said. The goal is to make it easier to find information from past recordings without having to upload them to a cloud service.

The project started as part of ECE 6540 (AI Architecture) at Utah State University and now includes an experimental two-agent system for answering questions across multiple recordings.

## Project Assignment 3 — Quick Start

The PA3 agentic prototype runs independently of the browser application. Python 3.10–3.12 is required, but no additional Python packages, transcription models, FFmpeg, or GPU are needed for the scripted demonstration.

```bash
git clone https://github.com/Grajera/SecureNote.git
cd SecureNote
python tools/run_pa3_demo.py
```

To demonstrate live external knowledge retrieval:

```bash
python tools/run_pa3_demo.py --external --approve-term "discount factor"
```

The default demonstration uses a scripted provider and synthetic recordings to demonstrate agent coordination. Real-model inference requires a compatible local model server, as described in the [Asking questions with agents](#asking-questions-with-agents) section.

### Assignment deliverables

- [Architecture, failure injection report, and reflection](docs/PA3_REPORT.pdf)
- [Failure mode analysis (CSV)](docs/PA3_FMA.csv)
- [Failure mode analysis (Markdown)](docs/PA3_FMA.md)
- [Evaluation suite (JSON)](eval/PA3_EVAL_SUITE.json)
- [Evaluation suite (Markdown)](eval/PA3_EVAL_SUITE.md)
- [Supporting experimental evidence](evidence/INDEX.md)

The evaluation documents include successful results, observed failures, and known limitations.

## Features

- Import audio and video or record audio directly.
- Generate timestamped transcripts locally using faster-whisper.
- Review recordings, seek to specific passages, and manage personal notes in a browser.
- Search transcripts and ask questions about individual recordings.
- Ask questions across multiple recordings using the Archivist and Verifier agents (currently through the CLI).
- Optionally retrieve external information from Wikipedia, with explicit query approval.

## Getting started

You'll need 64-bit Python 3.10–3.12 (3.12 recommended) and FFmpeg, including `ffprobe`, on your PATH. The recording application supports Windows and Linux on x86-64.

On Ubuntu or Debian:

```bash
sudo apt update
sudo apt install python3-venv ffmpeg
```

On Windows, install Python 3.12 and FFmpeg:

```powershell
winget install --id Gyan.FFmpeg -e
```

Clone the repository:

```bash
git clone https://github.com/Grajera/SecureNote.git
cd SecureNote
```

Start the application on Windows:

```powershell
py -3.12 start.py
```

Or on Linux:

```bash
python3 start.py
```

You can also double-click `Start-SecureNote.cmd` on Windows.

Choose CPU setup for the simplest installation, or NVIDIA GPU setup if you have compatible hardware and drivers. The setup script creates a virtual environment, installs dependencies, downloads the required models, and checks that inference works. You'll need internet access and several GB of free disk space for the initial setup.

Once setup is complete, select **Start workspace**. SecureNote opens in your browser on `127.0.0.1`. Keep the terminal running while using the application.

### Other commands

The launcher also supports running directly from the command line:

```bash
python start.py setup --device cpu --no-launch
python start.py setup --device cuda --no-launch
python start.py run
python start.py run --no-browser
python start.py test
```

GPU mode accelerates Whisper transcription. The original per-recording question-answering model (FLAN-T5-small) runs on the CPU.

## Asking questions with agents

The browser workspace currently uses the original per-recording search and question-answering pipeline. The newer agent system runs separately from the command line and can search across recordings.

The Archivist retrieves relevant information, and the Verifier determines whether that information is sufficient to answer the question. They share an evidence board, allowing the Verifier to request additional information when needed. The orchestrator handles permissions, execution limits, citations, and publication of the final answer.

The following demonstrations use synthetic recordings and require only Python's standard library. You do not need to set up the recording application to run them.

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

## Testing and evaluation

Run the regression tests and retrieval evaluation from the repository root:

```bash
python -m unittest discover -s tests
python tools/run_retrieval_eval.py
python tools/run_pa3_experiments.py --suite inj
```

The last recorded regression run passed all 276 tests, including a repeat in a clean checkout. The evaluation includes 20 cases covering retrieval, agent coordination, security boundaries, and failure handling. Historical results are labeled separately from submission-revision results.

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

Transcription and the original question-answering pipeline run locally. For the agent system, model requests go to the server specified by `--base-url`; use a loopback address to keep inference on your own machine. External Wikipedia retrieval is disabled by default and requires an approved query term when using a real model.

The browser workspace binds to loopback. Recorder transfers use a device token and checksum, and remote transfers require HTTPS. Recordings and transcripts are not encrypted by SecureNote itself, so use an encrypted volume if needed. Deleting a recording from the workspace is not secure erasure and does not remove independent copies or backups.

The Raspberry Pi recorder design has not been tested on physical Pi hardware. The native Ollama provider is implemented but untested and is not available through the demo CLI. The newer agents are not yet integrated into the browser workspace.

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
