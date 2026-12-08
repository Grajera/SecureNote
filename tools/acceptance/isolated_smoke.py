"""Isolated smoke: run the SecureNote workspace server from a chosen source
folder with a FRESH application state and walk one real turn end to end:
session gate -> config -> example import -> transcribe -> chat turn ->
chat.json persistence.

One real model call happens (the chat turn). This script proves the source
tree works away from a development working folder with fresh state; it is
NOT a clean-install test. Name your reused assets when reporting: the
interpreter you run it with, the model folders passed in, and the running
model server.

Usage (from any cwd):
    python tools/acceptance/isolated_smoke.py [--repo ROOT] [--copy SRC]
        [--port 8795] [--model-dir DIR] [--rag-model-dir DIR]

--copy (the source tree to run) defaults to --repo; point it at an
exported copy to reproduce the acceptance isolation check.
"""
import argparse
import atexit
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_REPO = Path(__file__).resolve().parents[2]

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--repo", type=Path, default=DEFAULT_REPO)
parser.add_argument("--copy", type=Path, default=None)
parser.add_argument("--port", type=int, default=8795)
parser.add_argument("--model-dir", type=Path, default=None,
                    help="faster-whisper model dir (defaults to <repo>/models/base.en)")
parser.add_argument("--rag-model-dir", type=Path, default=None)
args = parser.parse_args()

REPO = args.repo.resolve()
COPY = (args.copy or args.repo).resolve()
STATE = COPY / "acceptance-smoke-state"
PORT = args.port
BASE = "http://127.0.0.1:%d" % PORT
MODEL_DIR = args.model_dir or (REPO / "models" / "base.en")
RAG_MODEL_DIR = args.rag_model_dir or (REPO / "models" / "flan-t5-small")

if STATE.is_dir():
    subprocess.run(["cmd", "/c", "rmdir", "/s", "/q", str(STATE)], check=False)
proc = subprocess.Popen(
    [sys.executable, str(COPY / "review.py"),
     "--state", str(STATE), "--port", str(PORT), "--no-browser",
     "--model-dir", str(MODEL_DIR), "--rag-model-dir", str(RAG_MODEL_DIR)],
    cwd=str(COPY), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
atexit.register(lambda: proc.kill() if proc.poll() is None else None)

launch_key = None
deadline = time.time() + 60
while launch_key is None and time.time() < deadline:
    line = proc.stdout.readline()
    if not line:
        break
    print("[server]", line.rstrip())
    m = re.search(r"#session=([0-9a-f]{64})", line)
    if m:
        launch_key = m.group(1)
if launch_key is None:
    print("FAIL: no launch URL")
    sys.exit(1)

cookie = csrf = None


def http(method, path, body=None, mutation=False):
    global cookie, csrf
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Host": "127.0.0.1:%d" % PORT}
    if cookie:
        headers.update({"Cookie": cookie})
    if mutation:  # Origin + CSRF are required on mutations; omitting them
        # correctly earns a 403 (the product is right; the caller is wrong).
        headers.update({"Origin": BASE, "X-Review-CSRF": csrf,
                        "Content-Type": "application/json"})
    request = urllib.request.Request(BASE + path, data=data, headers=headers,
                                     method=method)
    try:
        response = urllib.request.urlopen(request, timeout=60)
    except urllib.error.HTTPError as error:
        print("HTTPError %s %s %s body=%s" % (
            error.code, request.get_method(), request.full_url,
            error.read().decode("utf-8", "replace")[:200]))
        raise
    raw = response.read()
    return response.status, (raw.decode("utf-8", "replace") if raw else "")


req = urllib.request.Request(BASE + "/api/session", method="POST",
                             headers={"Origin": BASE,
                                      "Host": "127.0.0.1:%d" % PORT,
                                      "X-Session-Key": launch_key})
resp = urllib.request.urlopen(req, timeout=10)
cookie = resp.headers["Set-Cookie"].split(";")[0]
csrf = json.loads(resp.read())["csrf"]

status, body = http("GET", "/api/assistant/config")
config = json.loads(body)
print("config reachable=%s model=%s n_ctx=%s" % (config["reachable"],
      config["model"], config["server_n_ctx"]))
if not config["reachable"]:
    print("NOTE: no model server reachable at the configured URL; the chat")
    print("turn below will fail with provider_* and the smoke reports INCOMPLETE.")
status, body = http("POST", "/api/example", mutation=True)
identifier = json.loads(body)["id"]
print("imported", identifier)
for _ in range(120):
    jobs = json.loads(http("GET", "/api/jobs")[1])
    if [j for j in jobs if j["id"] == identifier and j["status"] == "completed"]:
        break
    time.sleep(2)
else:
    print("FAIL: never completed")
    sys.exit(1)
detail = json.loads(http("GET", "/api/jobs/" + identifier)[1])
print("segments=%d duration=%.1f" % (len(detail["segments"]), detail["duration"]))

events = []
status, body = http("POST", "/api/jobs/%s/chat" % identifier,
                    {"question": "What decision was made in this meeting?"},
                    mutation=True)
print("chat status:", status)
for line in body.splitlines():
    if not line.strip():
        continue
    event = json.loads(line)
    events.append(event["event"])
    if event["event"] == "final":
        turn = event["turn"]
        print("turn status=%s sources=%d chars=%d" % (turn["status"],
              len(turn["sources"]), len(turn["text"])))
        print("answer head:", turn["text"][:160].replace("\n", " "))
    elif event["event"] == "error":
        print("error event:", event)
print("events:", events[:3], "...", events[-2:])
chat_path = STATE / "assistant" / identifier / "chat.json"
print("chat.json persisted:", chat_path.is_file())
print("SMOKE OK" if "final" in events and chat_path.is_file() else "SMOKE INCOMPLETE")
proc.terminate()
proc.wait(timeout=15)
