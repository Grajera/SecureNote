"""Local review workspace. Launch: python review.py

The existing recorder/receiver protocol remains intact. Browser imports use the
same recorder spool and actual authenticated HTTP transfer into the processor.
This viewer binds only to loopback; it is not a network deployment frontend.
"""

import argparse
import hmac
import io
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
import zipfile
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from device import enqueue, send_one
from laptop import Handler, Processor
from prototype.analysis import search_passages, sentence_passages
from prototype.agent_llm import ProviderError
from prototype.assistant import (
    AssistantError,
    AssistantStore,
    ChatClient,
    TurnRunner,
    load_assistant_config,
)
from prototype.review import ReviewStore, parse_range, validate_identifier
from prototype.transfer import MAX_BYTES, read_token

ROOT = Path(__file__).resolve().parent

LIVE_KEYS = (
    "recording_id",
    "status",
    "pipeline_status",
    "device_id",
    "captured_at",
    "received_at",
    "started_at",
    "finished_at",
    "result_directory",
    "input_bytes",
)

PAGE_CAPTURE_MIN_SECONDS = 5
PAGE_CAPTURE_MAX_SECONDS = 600
PAGE_CAPTURE_CHUNK_SECONDS = 4  # rolling 4 s segments, as in Record-Live.cmd;
# 2 s segments starve real-speech Whisper on this CPU (~3 s fixed cost per
# clip regardless of length; RTF ~1.6 measured late night 2026-11-18 — the queue grew
# faster than it drained and captions never caught up)


def page_capture_command(seconds, token_file, origin, python=None, root=ROOT):
    """Fixed argv for a browser-started capture; the body is one validated int.

    The token stays a server-local file path (Rule 5): the browser can
    neither read it nor slip it into a URL or an argument. Every other
    element is a literal here, mirroring the proven Record-Live.cmd line,
    so nothing but the seconds count reaches the command line."""
    return [
        python or sys.executable,
        str(Path(root) / "device.py"),
        "record",
        "--seconds",
        str(seconds),
        "--live",
        "--chunk",
        str(PAGE_CAPTURE_CHUNK_SECONDS),
        "--endpoint",
        origin,
        "--token-file",
        str(token_file),
    ]


def launch_page_capture(command):
    """Start a capture detached from the review terminal's console.

    New process group (Windows) / new session (POSIX): Ctrl+C in the
    review window stops the workspace, not a mid-flight recording;
    terminate_page_capture() is the deliberate stop path. stdio goes to
    DEVNULL because device.py progress lines would otherwise pile up in
    the workspace terminal."""
    if os.name == "nt":
        return subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
    return subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def terminate_page_capture(process):
    """Stop a page capture *and the ffmpeg child it spawned*.

    device.py runs ffmpeg with DEVNULL stdio, so there is no graceful
    'q'-on-stdin stop; the whole tree must go. `taskkill /T /F` walks the
    tree on Windows; on POSIX the capture leads its own session, so the
    signal reaches ffmpeg through the process group."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.call(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        if os.name != "nt":
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.kill()
        process.wait()


def live_snapshot(processor, store, limit=20, capture_age=3.0, page_capture=None):
    """Compact live-view state: pipeline job statuses and titles only.

    Transcript text is never part of this feed; the page fetches segments
    once per completed recording through the existing /api/jobs/<id> route.

    `capturing` reports in-progress microphone captures (M7 increment b):
    capture id, start time, and the recent amplitude envelope — numbers
    only, no audio. Entries older than capture_age seconds (the recorder
    stopped posting) are dropped, so the view can never show stale "live".

    `page_capture` echoes the page-started capture (M7 increment e) so the
    Record/Stop buttons can mirror their own server-side state; it is
    separate from `capturing`, which reflects level freshness from any
    recorder, CLI or page-started.
    """
    jobs = []
    for path in (processor.state / "inbox").glob("*/job.json"):
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
            identifier = job["recording_id"]
            if not re.fullmatch(r"[a-f0-9]{32}", str(identifier)):
                continue
            jobs.append({key: job.get(key, "") for key in LIVE_KEYS})
        except (OSError, ValueError, KeyError, TypeError):
            continue  # A broken job never blanks the live feed.
    jobs.sort(
        key=lambda job: job["received_at"] or job["captured_at"] or "", reverse=True
    )
    titles = {row["id"]: row["title"] for row in store.catalog(False)}
    trashed = {row["id"] for row in store.catalog(True)}
    for job in jobs:
        job["title"] = titles.get(job["recording_id"], "")
        job["trashed"] = job["recording_id"] in trashed
    statuses = [job["status"] for job in jobs if job["status"] in ("queued", "processing")]
    capturing = []
    current = time.monotonic()
    with processor.captures_lock:
        for capture_id, entry in processor.captures.items():
            if current - entry["last_seen"] > capture_age:
                continue  # recorder stopped posting; never show stale "live"
            capturing.append(
                {
                    "recording_id": capture_id,
                    "started_at": entry["started_at"],
                    "samples": entry["samples"][-24:],  # ~2.4 s envelope tail
                }
            )
    capturing.sort(key=lambda item: item["started_at"] or "", reverse=True)
    return {
        "jobs": jobs[:limit],
        "counts": {"queued": statuses.count("queued"), "processing": statuses.count("processing")},
        "completed_total": sum(1 for job in jobs if job["status"] == "completed"),
        "capturing": capturing[:4],
        "page_capture": page_capture,
    }


class WorkspaceServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self, address, processor, roots=(), rag_model_directory="models/flan-t5-small"
    ):
        self.processor = processor
        self.rag_model_directory = Path(rag_model_directory)
        self.rag_active = set()
        self.token = read_token(processor.state / "device.token")
        self.store = ReviewStore(processor.state, roots)
        self.launch_key = secrets.token_hex(32)
        self.session = secrets.token_hex(32)
        self.csrf = secrets.token_hex(32)
        self.capture_lock = threading.Lock()
        self.page_capture = None  # Popen of device.py record, started from /live
        self.page_capture_info = None  # {"seconds", "started_at"} while alive
        # Live AI (2026-12-06): per-recording chat, derived-context cache,
        # and in-flight generation bookkeeping. Config comes from
        # assistant-config.json overridden by SECURENOTE_ASSISTANT_* env
        # vars; the client is built lazily so a workspace with no model
        # server still serves every other route.
        self.assistant_store = AssistantStore(processor.state)
        self.assistant_config = load_assistant_config(
            ROOT / "assistant-config.json"
        )["values"]
        self.assistant_client = None
        self.assistant_runs = {}  # run_id -> {recording_id, cancel, done}
        self.assistant_lock = threading.Lock()
        self.assistant_slot = threading.Semaphore(
            int(self.assistant_config["max_concurrent_model_calls"])
        )
        super().__init__(address, WorkspaceHandler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.cookie_name = "securenote_" + str(self.server_port)

    def assistant_get_client(self):
        with self.assistant_lock:
            if self.assistant_client is None:
                self.assistant_client = ChatClient(self.assistant_config)
            return self.assistant_client

    def assistant_busy(self, recording_id=None):
        with self.assistant_lock:
            runs = [
                run
                for run in self.assistant_runs.values()
                if recording_id is None or run["recording_id"] == recording_id
            ]
            return bool(runs)

    def capture_view(self):
        """Page-started capture state for the live feed; None once it exits.

        A capture whose process died — finished on its seconds budget,
        crashed, or found the microphone busy — clears itself here, so the
        Stop button can never aim at a corpse."""
        with self.capture_lock:
            if self.page_capture is not None and self.page_capture.poll() is not None:
                self.page_capture = None
                self.page_capture_info = None
            if self.page_capture_info:
                return dict(self.page_capture_info)
            return None

    def capture_stop(self):
        """Terminate a running page capture. True if one was stopped."""
        with self.capture_lock:
            process = self.page_capture
            stopped = process is not None and process.poll() is None
            if stopped:
                terminate_page_capture(process)
            self.page_capture = None
            self.page_capture_info = None
            return stopped

    def ingest(self, source, title):
        capture = enqueue(
            source, self.processor.state / "review-device", "laptop-recorder-emulator"
        )
        delivery = send_one(capture, self.origin, self.processor.state / "device.token")
        if delivery["status"] != "delivered":
            raise ValueError(
                "Transfer failed; the recorder copy remains queued locally"
            )
        annotation = self.store.annotation(capture.name)
        self.store.save_annotation(
            capture.name, {"version": annotation["version"], "title": title[:200]}
        )
        return capture.name


class WorkspaceHandler(Handler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        )
        super().end_headers()

    def host_ok(self):
        if self.headers.get("Host") != urlsplit(self.server.origin).netloc:
            self.reply(403, {"error": "Unrecognized local host"})
            return False
        return True

    def session_ok(self, mutation=False):
        # Loopback alone does not protect against requests from another website.
        # Mutations also require the expected Origin and session-specific CSRF token.
        if not self.host_ok():
            return False
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except Exception:
            self.reply(401, {"error": "Invalid local review session"})
            return False
        value = cookies.get(self.server.cookie_name)
        if not value or not hmac.compare_digest(
            value.value.encode(), self.server.session.encode()
        ):
            self.reply(
                401, {"error": "Open the launch link printed by review.py to reconnect"}
            )
            return False
        if mutation and (
            self.headers.get("Origin") != self.server.origin
            or not hmac.compare_digest(
                self.headers.get("X-Review-CSRF", "").encode(),
                self.server.csrf.encode(),
            )
        ):
            self.reply(403, {"error": "Review session validation failed"})
            return False
        return True

    def send_bytes(self, data, content_type, status=200, extra=None, head=False):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if not head:
            self.wfile.write(data)

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if self.headers.get("Transfer-Encoding") or not 0 < length <= 131072:
            raise ValueError("Invalid review request size")
        value = json.loads(self.rfile.read(length))
        if not isinstance(value, dict):
            raise ValueError("Expected a review object")
        return value

    def do_HEAD(self):
        self.do_GET(head=True)

    def do_GET(self, head=False):
        if self.path.startswith("/v1/"):
            if not self.host_ok():
                return
            return super().do_GET()
        parsed = urlsplit(self.path)
        if parsed.path == "/favicon.ico":
            if not self.host_ok():
                return
            return self.send_bytes(b"", "image/x-icon", 204, head=head)
        assets = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
            "/live": ("live.html", "text/html; charset=utf-8"),
            "/live.js": ("live.js", "text/javascript; charset=utf-8"),
            "/live.css": ("live.css", "text/css; charset=utf-8"),
        }
        if parsed.path in assets:
            if not self.host_ok():
                return
            filename, content_type = assets[parsed.path]
            return self.send_bytes(
                (ROOT / "review_static" / filename).read_bytes(),
                content_type,
                head=head,
            )
        if not self.session_ok():
            return
        try:
            if parsed.path == "/api/session":
                return self.reply(200, {"csrf": self.server.csrf})
            if parsed.path == "/api/search":
                return self.reply(
                    200,
                    self.server.store.search(parse_qs(parsed.query).get("q", [""])[0]),
                )
            if parsed.path == "/api/live":
                return self.reply(
                    200,
                    live_snapshot(
                        self.server.processor,
                        self.server.store,
                        page_capture=self.server.capture_view(),
                    ),
                )
            if parsed.path == "/api/engine":
                return self.reply(
                    200,
                    {
                        "device": self.server.processor.device,
                        "compute_type": self.server.processor.compute_type,
                    },
                )
            if parsed.path == "/api/assistant/config":
                # Connection state for the Live AI page: what the product
                # *configured* vs what the server *reports* — never a key.
                config = dict(self.server.assistant_config)
                view = {
                    "configured_model": config["model"] or "(resolved from server)",
                    "base_url": config["base_url"],
                    "max_context_tokens": config["max_context_tokens"],
                    "response_reserve_tokens": config["response_reserve_tokens"],
                    "safety_margin_tokens": config["safety_margin_tokens"],
                    "request_timeout_seconds": config["request_timeout_seconds"],
                    "estimate_note": "context sizes are estimates, not token counts "
                                     "(this model's estimates ran 6-13% under provider "
                                     "usage on 2026-12-07; actual usage is reported "
                                     "per answer)",
                    "reachable": False,
                    "model": None,
                    "server_n_ctx": None,
                    "error": None,
                }
                try:
                    status = self.server.assistant_get_client().status()
                    view.update(reachable=True, **status)
                    if not config["model"]:
                        view["configured_model"] = "(resolved: " + status["model"] + ")"
                except Exception:
                    # Content-free: the failure kind is enough for the UI.
                    view["error"] = "model server unreachable"
                return self.reply(200, view)
            if parsed.path == "/api/jobs":
                return self.reply(
                    200,
                    self.server.store.catalog(
                        parse_qs(parsed.query).get("trash") == ["1"]
                    ),
                )
            parts = parsed.path.strip("/").split("/")
            if len(parts) not in (3, 4) or parts[:2] != ["api", "jobs"]:
                return self.reply(404, {"error": "Not found"})
            identifier = validate_identifier(parts[2])
            if len(parts) == 3:
                return self.reply(200, self.server.store.detail(identifier))
            if parts[3] == "media":
                self.server.store.locate(identifier)
                path = self.server.store.preview_path(identifier)
                if not path.is_file():
                    return self.reply(404, {"error": "Playback preview is not ready"})
                size = path.stat().st_size
                try:
                    start, end, partial = parse_range(self.headers.get("Range"), size)
                except ValueError:
                    return self.send_bytes(
                        b"",
                        "audio/mpeg",
                        416,
                        {"Content-Range": f"bytes */{size}"},
                        head,
                    )
                self.send_response(206 if partial else 200)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(end - start + 1))
                if partial:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.end_headers()
                if not head:
                    with path.open("rb") as media:
                        media.seek(start)
                        remaining = end - start + 1
                        while remaining:
                            chunk = media.read(min(1024 * 1024, remaining))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                return
            if parts[3] == "chat":
                detail = self.server.store.detail(identifier)
                if detail["status"] != "completed" or detail["annotation"].get(
                    "trashed"
                ):
                    raise ValueError("Choose a completed recording outside Trash")
                chat = self.server.assistant_store.load_chat(identifier)
                return self.reply(
                    200,
                    {
                        "recording_id": identifier,
                        "turns": chat["turns"],
                        "digest": chat.get("digest"),
                        "busy": self.server.assistant_busy(identifier),
                    },
                )
            if parts[3] == "search":
                query = parse_qs(parsed.query).get("q", [""])[0]
                detail = self.server.store.detail(identifier)
                matches = search_passages(
                    sentence_passages(detail["segments"]), query, 20
                )
                return self.reply(200, matches)
            if parts[3] == "export":
                transcript_only = parse_qs(parsed.query).get("format") == ["transcript"]
                text = self.server.store.export(identifier, transcript_only)
                name = "transcript.txt" if transcript_only else "meeting-notes.md"
                return self.send_bytes(
                    text.encode(),
                    "text/plain; charset=utf-8",
                    extra={
                        "Content-Disposition": 'attachment; filename="' + name + '"'
                    },
                    head=head,
                )
            return self.reply(404, {"error": "Not found"})
        except FileNotFoundError:
            self.reply(404, {"error": "Recording not found"})
        except (ValueError, KeyError, TypeError):
            self.reply(400, {"error": "Invalid request or incomplete recording data"})
        except (BrokenPipeError, ConnectionResetError):
            pass  # Media seeking commonly cancels a previous byte-range response.

    def do_POST(self):
        if self.path.startswith("/v1/"):
            if not self.host_ok():
                return
            return super().do_POST()
        if self.path == "/api/session":
            if not self.host_ok():
                return
            valid = self.headers.get(
                "Origin"
            ) == self.server.origin and hmac.compare_digest(
                self.headers.get("X-Session-Key", "").encode(),
                self.server.launch_key.encode(),
            )
            if not valid:
                return self.reply(401, {"error": "Invalid launch session"})
            return self.send_bytes(
                json.dumps({"csrf": self.server.csrf}).encode(),
                "application/json",
                extra={
                    "Set-Cookie": self.server.cookie_name
                    + "="
                    + self.server.session
                    + "; HttpOnly; SameSite=Strict; Path=/"
                },
            )
        if not self.session_ok(mutation=True):
            return
        try:
            if self.path == "/api/import":
                length = int(self.headers.get("Content-Length", "0"))
                if self.headers.get("Transfer-Encoding") or not 0 < length <= MAX_BYTES:
                    raise ValueError(
                        "Recording must be nonempty and no larger than 2 GiB"
                    )
                title = unquote(self.headers.get("X-Recording-Title", "New recording"))[
                    :200
                ]
                directory = self.server.processor.state / "browser-uploads"
                directory.mkdir(exist_ok=True)
                with tempfile.TemporaryDirectory(dir=directory) as temporary:
                    source = Path(temporary) / "recording.media"
                    with source.open("wb") as output:
                        remaining = length
                        while remaining:
                            chunk = self.rfile.read(min(1024 * 1024, remaining))
                            if not chunk:
                                raise ValueError("Recording import was interrupted")
                            output.write(chunk)
                            remaining -= len(chunk)
                    identifier = self.server.ingest(source, title)
                return self.reply(201, {"id": identifier})
            if self.path == "/api/example":
                identifier = self.server.ingest(
                    ROOT / "examples/media/business.wav",
                    "Project sync · sample meeting",
                )
                return self.reply(201, {"id": identifier})
            if self.path == "/api/live/start":
                payload = self.read_json()
                if set(payload) != {"seconds"}:
                    raise ValueError("Expected exactly one field: seconds")
                seconds = payload["seconds"]
                # `type(...) is int` rejects bools; range keeps the capture
                # inside the documented page budget (5 s..10 min).
                if (
                    type(seconds) is not int
                    or not PAGE_CAPTURE_MIN_SECONDS <= seconds <= PAGE_CAPTURE_MAX_SECONDS
                ):
                    raise ValueError(
                        f"seconds must be an integer from "
                        f"{PAGE_CAPTURE_MIN_SECONDS} to {PAGE_CAPTURE_MAX_SECONDS}"
                    )
                command = page_capture_command(
                    seconds,
                    self.server.processor.state / "device.token",
                    self.server.origin,
                )
                with self.server.capture_lock:
                    if (
                        self.server.page_capture is not None
                        and self.server.page_capture.poll() is None
                    ):
                        return self.reply(
                            409,
                            {"error": "A recording started from this page is already running"},
                        )
                    self.server.page_capture = launch_page_capture(command)
                    self.server.page_capture_info = {
                        "seconds": seconds,
                        "started_at": datetime.now(timezone.utc).isoformat(
                            timespec="seconds"
                        ),
                    }
                return self.reply(202, {"status": "recording", "seconds": seconds})
            if self.path == "/api/live/stop":
                if not self.server.capture_stop():
                    return self.reply(
                        409, {"error": "No recording started from this page is running"}
                    )
                return self.reply(200, {"status": "stopped"})
            parts = self.path.strip("/").split("/")
            if len(parts) not in (4, 5) or parts[:2] != ["api", "jobs"]:
                return self.reply(404, {"error": "Not found"})
            if parts[2] == "bulk":
                # "bulk" is a route word, never a recording id; validate_identifier
                # would reject it (32 hex only), so it branches before that.
                return self.handle_bulk(parts)
            identifier = validate_identifier(parts[2])
            if parts[3] == "ask":
                from prototype.rag import answer_question

                payload = self.read_json()
                if set(payload) != {"question"}:
                    raise ValueError("Expected a question")
                # Reserve this recording until inference finishes so a concurrent
                # delete cannot remove the transcript or output directory.
                with self.server.store.lock:
                    detail = self.server.store.detail(identifier)
                    if detail["status"] != "completed" or detail["annotation"].get(
                        "trashed"
                    ):
                        raise ValueError("Choose a completed recording outside Trash")
                    if identifier in self.server.rag_active:
                        raise RuntimeError(
                            "An answer for this recording is still running"
                        )
                    self.server.rag_active.add(identifier)
                try:
                    _, result, summary = answer_question(
                        detail["segments"],
                        detail["duration"],
                        payload["question"],
                        self.server.rag_model_directory,
                        self.server.processor.state / "answers" / identifier,
                        source=identifier,
                    )
                finally:
                    with self.server.store.lock:
                        self.server.rag_active.discard(identifier)
                return self.reply(200 if summary["status"] != "failed" else 400, result)
            if parts[3] == "chat":
                if len(parts) == 4:
                    payload = self.read_json()
                    if set(payload) != {"question"}:
                        raise ValueError("Expected exactly one field: question")
                    return self.stream_assistant_turn(
                        identifier, "ask", payload["question"]
                    )
                if parts[4] == "cancel":
                    with self.server.assistant_lock:
                        runs = [
                            run
                            for run in self.server.assistant_runs.values()
                            if run["recording_id"] == identifier
                        ]
                        for run in runs:
                            run["cancel"].set()
                    return self.reply(200, {"cancelled": bool(runs)})
                if parts[4] == "retry":
                    return self.stream_assistant_turn(identifier, "retry")
                if parts[4] == "note":
                    payload = self.read_json()
                    if not set(payload) <= {"turn", "source", "start"} or "turn" not in payload:
                        raise ValueError(
                            "Expected turn, and at most one of source/start"
                        )
                    if "source" in payload and "start" in payload:
                        raise ValueError("Pick one timestamp: source or start")
                    turn_index = payload["turn"]
                    if type(turn_index) is not int:
                        raise ValueError("turn must be an integer index")
                    chat = self.server.assistant_store.load_chat(identifier)
                    turn = next(
                        (
                            row
                            for row in chat["turns"]
                            if row.get("index") == turn_index
                            and row["role"] == "assistant"
                        ),
                        None,
                    )
                    if turn is None or not str(turn.get("text", "")).strip():
                        raise ValueError("No such assistant turn to save")
                    # Explicit user action -> existing note mechanism:
                    # the turn becomes a bookmark ("Your note"), capped to
                    # the annotation contract. The timestamp is the user's
                    # pick (lead feedback 2026-12-07, always-first was wrong):
                    # a segment this answer cited (provenance stays inside
                    # the turn), or an explicit player position validated
                    # against the recording duration; default stays the
                    # first cited source.
                    text = " ".join(str(turn["text"]).split())[:1000]
                    if "source" in payload:
                        source_row = next(
                            (
                                row
                                for row in turn.get("sources", [])
                                if row.get("id") == payload["source"]
                            ),
                            None,
                        )
                        if source_row is None:
                            raise ValueError("That timestamp was not cited by this answer")
                        start = float(source_row["start"])
                    elif "start" in payload:
                        requested = payload["start"]
                        if type(requested) not in (int, float):
                            raise ValueError("start must be a number of seconds")
                        duration = float(
                            self.server.store.detail(identifier)["duration"]
                        )
                        if not 0.0 <= float(requested) <= duration:
                            raise ValueError(
                                "start is outside this recording (0..%.1f s)" % duration
                            )
                        start = float(requested)
                    else:
                        start = (
                            float(turn["sources"][0]["start"])
                            if turn.get("sources")
                            else 0.0
                        )
                    bookmark = {
                        "id": secrets.token_hex(16),
                        "start": start,
                        "text": text,
                    }
                    with self.server.store.lock:
                        annotation = self.server.store.annotation(identifier)
                        updated = self.server.store.save_annotation(
                            identifier,
                            {
                                "version": annotation["version"],
                                "bookmarks": list(annotation["bookmarks"])
                                + [bookmark],
                            },
                        )
                    return self.reply(
                        200,
                        {"saved": True, "bookmark": bookmark["id"],
                         "version": updated["version"]},
                    )
                if parts[4] == "clear":
                    payload = self.read_json()
                    if payload:
                        raise ValueError("Expected an empty object")
                    detail = self.server.store.detail(identifier)
                    if detail["status"] != "completed" or detail["annotation"].get(
                        "trashed"
                    ):
                        raise ValueError("Choose a completed recording outside Trash")
                    if identifier in self.server.rag_active or self.server.assistant_busy(
                        identifier
                    ):
                        raise RuntimeError(
                            "Wait for the current answer to finish before clearing"
                        )
                    # Lead ask 2026-12-07: the live conversation is cleared
                    # explicitly. Everything that is NOT conversation (the
                    # recording, Workspace notes/bookmarks, the context cache)
                    # stays — Trash/Purge remain the only destructive paths.
                    removed = self.server.assistant_store.clear_conversation(
                        identifier
                    )
                    return self.reply(200, {"cleared": True,
                                            "turns_removed": removed})
                return self.reply(404, {"error": "Not found"})
            if parts[3] in ("trash", "restore", "purge"):
                with self.server.processor.lock, self.server.store.lock:
                    if identifier in self.server.rag_active or self.server.assistant_busy(
                        identifier
                    ):
                        raise RuntimeError(
                            "Wait for the current answer to finish before deleting"
                        )
                    result = (
                        self.server.store.purge(identifier)
                        if parts[3] == "purge"
                        else self.server.store.trash(identifier, parts[3] == "restore")
                    )
                return self.reply(200, result)
            if parts[3] == "review":
                return self.reply(
                    200, self.server.store.save_annotation(identifier, self.read_json())
                )
            if parts[3] == "prepare":
                return self.reply(
                    202, {"status": self.server.store.prepare_preview(identifier)}
                )
            if parts[3] == "retry":
                root, job = self.server.store.locate(identifier)
                title = (
                    self.server.store.annotation(identifier)["title"]
                    or "Retried recording"
                )
                new_identifier = self.server.ingest(
                    root / "inbox" / identifier / "recording.media", title
                )
                return self.reply(201, {"id": new_identifier})
            return self.reply(404, {"error": "Not found"})
        except RuntimeError as error:
            self.reply(409, {"error": str(error)})
        except (ValueError, KeyError, TypeError) as error:
            self.reply(400, {"error": str(error)})
        except OSError:
            self.reply(500, {"error": "Unable to access local recording storage"})

    def handle_bulk(self, parts):
        """Multi-select operations for the library (lead ask 2026-12-07,
        bulk permanent-delete added 2026-12-08):
        bulk Trash/Restore/Purge and bulk export. The whole id list is validated
        FIRST — unknown ids, malformed ids, and (for export) trashed or
        unfinished recordings reject the request before anything is touched;
        then items are processed one by one and reported per-item honestly
        (a recording with an answer running is skipped with its reason,
        never silently)."""
        if len(parts) != 4 or parts[3] not in ("trash", "restore", "export", "purge"):
            return self.reply(404, {"error": "Not found"})
        payload = self.read_json()
        if set(payload) != {"ids"}:
            raise ValueError("Expected exactly one field: ids")
        ids = payload["ids"]
        if (
            not isinstance(ids, list)
            or not 1 <= len(ids) <= 100
            or any(not isinstance(item, str) for item in ids)
        ):
            raise ValueError("ids must be a list of 1..100 recording ids")
        ids = list(dict.fromkeys(ids))
        for identifier in ids:
            try:
                validate_identifier(identifier)
                _, job = self.server.store.locate(identifier)
            except FileNotFoundError:
                raise ValueError("Recording not found: " + identifier[:12])
            if parts[3] == "purge":
                if not self.server.store.annotation(identifier).get("trashed"):
                    raise ValueError(
                        "Only Trashed recordings can be deleted permanently: "
                        + identifier[:12]
                    )
            if parts[3] == "export":
                annotation = self.server.store.annotation(identifier)
                if annotation.get("trashed"):
                    raise ValueError(
                        "Restore before exporting a Trashed recording: "
                        + identifier[:12]
                    )
                if job["status"] != "completed":
                    raise ValueError(
                        "Export only finished recordings: " + identifier[:12]
                    )
        if parts[3] == "export":
            return self.bulk_export(ids)
        results = {}
        with self.server.processor.lock, self.server.store.lock:
            for identifier in ids:
                if identifier in self.server.rag_active or self.server.assistant_busy(
                    identifier
                ):
                    results[identifier] = {"error": "an answer is running for it"}
                    continue
                try:
                    if parts[3] == "purge":
                        # store.purge re-checks trashed/processing itself and
                        # takes the (RLock) store lock internally.
                        self.server.store.purge(identifier)
                        results[identifier] = {"purged": True}
                    else:
                        results[identifier] = self.server.store.trash(
                            identifier, parts[3] == "restore"
                        )
                except (OSError, ValueError, RuntimeError) as error:
                    results[identifier] = {"error": str(error)}
        return self.reply(200, {"results": results})

    def bulk_export(self, ids):
        """One ZIP of the TEXT artifacts for the selected recordings: job
        metadata, the result folder's JSON/text files (transcript, summary,
        notes), the Workspace annotation (title/edits/bookmarks), and the
        Live AI chat — plus an EXPORT-MANIFEST.json stating exactly what is
        included and skipped per recording. Audio is deliberately not
        included; the manifest says so, so the ZIP is never oversold as the
        whole recording."""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        rows = []
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for identifier in ids:
                root, job = self.server.store.locate(identifier)
                annotation = self.server.store.annotation(identifier)
                prefix = identifier + "/"
                included, skipped = [], []

                def add(path, name):
                    if path.is_file():
                        archive.writestr(prefix + name, path.read_bytes())
                        included.append(name)

                add(root / "inbox" / identifier / "job.json", "job.json")
                # The annotation FILE only exists once someone edited
                # title/notes/bookmarks; a self-contained export writes the
                # computed (possibly default) annotation either way.
                archive.writestr(
                    prefix + "annotation.json", json.dumps(annotation, indent=1)
                )
                included.append("annotation.json")
                assistant_dir = self.server.assistant_store.directory(identifier)
                add(assistant_dir / "chat.json", "assistant/chat.json")
                add(assistant_dir / "run.jsonl", "assistant/run.jsonl")
                name = job.get("result_directory", "")
                if re.fullmatch(r"\d{8}T\d{6}-[a-f0-9]{8}", name):
                    directory = root / "results" / name
                    for path in sorted(directory.rglob("*")):
                        if not path.is_file():
                            continue
                        rel = "result/" + path.relative_to(directory).as_posix()
                        if path.suffix.lower() in (".json", ".jsonl", ".txt", ".md"):
                            archive.writestr(prefix + rel, path.read_bytes())
                            included.append(rel)
                        else:
                            skipped.append(rel)
                rows.append(
                    {
                        "id": identifier,
                        "title": annotation["title"] or identifier[:8],
                        "status": job["status"],
                        "included": included,
                        "skipped": skipped,
                    }
                )
            archive.writestr(
                "EXPORT-MANIFEST.json",
                json.dumps(
                    {
                        "schema": "securenote-export/1.0",
                        "exported_at": datetime.now(timezone.utc).isoformat(
                            timespec="seconds"
                        ),
                        "note": "Text artifacts only — audio/media are NOT in "
                                "this ZIP; managed recording files stay on this "
                                "machine. Trash is emptied separately.",
                        "recordings": rows,
                    },
                    indent=1,
                ),
            )
        return self.send_bytes(
            buffer.getvalue(),
            "application/zip",
            extra={
                "Content-Disposition": 'attachment; filename="securenote-export-'
                + stamp + '.zip"'
            },
        )

    def stream_assistant_turn(self, identifier, mode, question=None):
        """One Live AI turn, streamed as close-delimited NDJSON.

        Events: {"event":"status",...} honest pipeline state,
        {"event":"delta","text":...} answer tokens, {"event":"final","turn":...}
        the persisted turn, {"event":"error","kind","error"} a named failure.

        Boundaries: the recording must be completed and outside Trash; one
        run per recording; a global slot bounds concurrent local generations
        (acquired BEFORE streaming starts so "busy" is a plain 409, not a
        half-open stream). Cancel stops further rounds and closes the
        provider read; whether the server finishes the current generation is
        the server's choice — the UI says so rather than claiming a stop it
        cannot guarantee. A browser that goes away mid-stream cancels the run;
        the partial answer is persisted by the runner marked interrupted."""
        with self.server.store.lock:
            detail = self.server.store.detail(identifier)
            if detail["status"] != "completed" or detail["annotation"].get("trashed"):
                raise ValueError("Choose a completed recording outside Trash")
        run_id = secrets.token_hex(8)
        with self.server.assistant_lock:
            if any(
                run["recording_id"] == identifier
                for run in self.server.assistant_runs.values()
            ):
                raise RuntimeError("An answer for this recording is still running")
            if not self.server.assistant_slot.acquire(blocking=False):
                raise RuntimeError(
                    "Another local model call is running; try again when it finishes"
                )
            self.server.assistant_runs[run_id] = {
                "recording_id": identifier,
                "cancel": threading.Event(),
            }
        # HTTP/1.0 close-delimited NDJSON: no Content-Length (the answer
        # grows), no chunked framing (protocol_version is 1.0 here); the
        # connection closing IS the end of the stream.
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()

        def event(payload):
            self.wfile.write(
                (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
            )
            self.wfile.flush()

        runner = TurnRunner(
            self.server.assistant_store,
            self.server.assistant_get_client(),
            self.server.assistant_config,
            identifier,
            detail,
        )
        # The run dict is captured now (registered under assistant_lock
        # before this point), so cancel arrives through the same Event the
        # cancel route sets.
        cancel_check = self.server.assistant_runs[run_id]["cancel"].is_set
        try:
            if mode == "ask":
                runner.run(question, event, cancel_check)
            else:
                runner.retry(event, cancel_check)
        except AssistantError as error:
            try:
                event({"event": "error", "kind": error.kind, "error": error.message})
            except OSError:
                pass
        except (BrokenPipeError, ConnectionResetError):
            with self.server.assistant_lock:
                run = self.server.assistant_runs.get(run_id)
            if run is not None:
                run["cancel"].set()  # browser gone: stop all further work
        except (ValueError, KeyError, TypeError):
            try:
                event(
                    {
                        "event": "error",
                        "kind": "input",
                        "error": "Invalid request or incomplete recording data",
                    }
                )
            except OSError:
                pass
        finally:
            with self.server.assistant_lock:
                self.server.assistant_runs.pop(run_id, None)
            self.server.assistant_slot.release()


def main():
    parser = argparse.ArgumentParser(description="SecureNote local review workspace")
    parser.add_argument("--state", default="laptop-state")
    parser.add_argument("--model-dir", default="models/base.en")
    parser.add_argument("--rag-model-dir", default="models/flan-t5-small")
    parser.add_argument("--include-state", action="append", default=[])
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    args = parser.parse_args()
    if args.device == "cuda":
        from prototype.gpu import check_cuda

        check_cuda(args.model_dir)
    # Discover only known demo directories beneath this project, not arbitrary disks.
    roots = args.include_state + [str(path) for path in Path.cwd().glob("demo*/laptop")]
    processor = Processor(args.state, args.model_dir, device=args.device)
    server = WorkspaceServer(
        ("127.0.0.1", args.port), processor, roots, args.rag_model_dir
    )
    processor.start()
    launch_url = server.origin + "/#session=" + server.launch_key
    print(
        "SecureNote review is running locally. Open this private launch link:",
        flush=True,
    )
    print(launch_url, flush=True)
    print("Keep this terminal open. Ctrl+C stops the workspace.", flush=True)
    if not args.no_browser:
        webbrowser.open(launch_url)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("Stopping after any active transcription finishes.")
    finally:
        # Ctrl+C must not leave the microphone held by an orphaned capture.
        server.capture_stop()
        server.server_close()
        processor.close()


if __name__ == "__main__":
    main()
