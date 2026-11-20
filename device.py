"""Recorder role: queue, retain, transfer and acknowledge. No AI dependencies.

Capture adapters: file replay (enqueue), Windows dshow via FFmpeg (record
--backend dshow), Linux ALSA via arecord (record --backend alsa). FFmpeg is
the only added requirement on a Windows recorder; this machine already has
it for the processor side. This program never imports the inference
pipeline.
"""

import argparse
import base64
import http.client
import json
import math
import os
import platform
import shutil
import ssl
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from array import array
from pathlib import Path

from prototype.transfer import (
    MAX_BYTES,
    atomic_json,
    digest_file,
    event,
    now,
    read_token,
    validate_endpoint,
    validate_manifest,
)


def enqueue(source, spool="device-spool", device_id="pi-emulator-01", recording_id=None):
    """Copy a recording into durable spool storage before attempting delivery.

    A live capture pre-declares its id (so level batches can reference it
    before the finished file exists); the receiver's idempotence then matches
    the later upload to the same recording.
    """
    os.umask(0o077)
    source = Path(source)
    if (
        not source.is_file()
        or source.is_symlink()
        or not 0 < source.stat().st_size <= MAX_BYTES
    ):
        raise ValueError("Capture input must be a nonempty regular file up to 2 GiB")
    spool = Path(spool)
    spool.mkdir(parents=True, exist_ok=True)
    if recording_id is None:
        recording_id = uuid.uuid4().hex
    elif len(recording_id) != 32 or any(
        character not in "abcdef0123456789" for character in recording_id
    ):
        raise ValueError("Recording ID must be 32 hexadecimal characters")
    final = spool / recording_id
    staging = spool / (recording_id + ".pending")
    staging.mkdir(mode=0o700)
    started = time.perf_counter()
    try:
        payload = staging / "recording.media"
        with source.open("rb") as incoming, payload.open("wb") as outgoing:
            shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
            outgoing.flush()
            os.fsync(outgoing.fileno())
        manifest = validate_manifest(
            {
                "schema_version": "1.0",
                "recording_id": recording_id,
                "device_id": device_id,
                "captured_at": now(),
                "input_bytes": payload.stat().st_size,
                "sha256": digest_file(payload),
            }
        )
        atomic_json(staging / "manifest.json", manifest)
        atomic_json(staging / "delivery.json", {"status": "queued", "attempts": 0})
        staging.rename(final)
        event(
            spool / "device.jsonl",
            "capture_emulation",
            "queued",
            recording_id=recording_id,
            input_bytes=manifest["input_bytes"],
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return final


DSHOW_LIST = [
    "ffmpeg",
    "-hide_banner",
    "-list_devices",
    "true",
    "-f",
    "dshow",
    "-i",
    "dummy",
]


def dshow_audio_devices(listing_text):
    """Audio input names from `ffmpeg -list_devices` dshow output (stderr).

    Two observed layouts: FFmpeg <=8 prints a 'DirectShow audio devices'
    section (names quoted, ends at the next DirectShow marker); FFmpeg 9
    prints one line per device ending in '(audio)' or '(video)'.
    Alternative-name lines are skipped in both.
    """
    names = []
    inside_audio_section = False
    for line in listing_text.splitlines():
        if "DirectShow" in line:
            inside_audio_section = "DirectShow audio devices" in line
            continue
        if "Alternative name" in line or '"' not in line:
            continue
        if line.rstrip().endswith("(audio)"):
            names.append(line.split('"')[1])
        elif inside_audio_section:
            names.append(line.split('"')[1])
    return names


def dshow_listing():
    """Audio input names via `ffmpeg -list_devices` (UTF-8 stderr, not ANSI).

    Device names can carry non-ASCII (e.g. 'Intel®'); the default locale
    decode mangles them and ffmpeg then refuses to match the device.
    """
    listing = subprocess.run(
        DSHOW_LIST,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
    )
    return dshow_audio_devices(listing.stderr)


def dshow_command(device, path, seconds):
    """Mono 16 kHz PCM wav, the exact layout the pipeline decoder expects."""
    return [
        "ffmpeg",
        "-hide_banner",
        "-f",
        "dshow",
        "-i",
        f"audio={device}",
        "-t",
        str(seconds),
        "-ar",
        "16000",
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        "-y",
        str(path),
    ]


def dshow_chunk_command(device, chunk_pattern, seconds, chunk_seconds):
    """One dshow capture written as wav segments of `chunk_seconds` each.

    There is deliberately no master output: while the segment muxer is
    attached ffmpeg buffers *every* output until it exits (SEEN 2026-11-18,
    two probes: a master wav and a raw s16le master both stayed 0 bytes the
    whole capture, and each segment stayed 0 bytes until closed), so a
    master could not feed live levels anyway. Levels come from each closed
    segment instead (see segment_levels); the master is never uploaded.
    `-reset_timestamps 1` restarts each segment's clock at zero."""
    return [
        "ffmpeg",
        "-hide_banner",
        "-f",
        "dshow",
        "-i",
        f"audio={device}",
        "-t",
        str(seconds),
        "-ar",
        "16000",
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        "-f",
        "segment",
        "-segment_time",
        str(chunk_seconds),
        "-reset_timestamps",
        "1",
        "-y",
        str(chunk_pattern),
    ]


def connection(endpoint, ca_file=None, timeout=60):
    address = validate_endpoint(endpoint)
    if address.scheme == "https":
        context = ssl.create_default_context(cafile=ca_file)
        return http.client.HTTPSConnection(
            address.hostname, address.port or 443, context=context, timeout=timeout
        )
    return http.client.HTTPConnection(
        address.hostname, address.port or 80, timeout=timeout
    )


# Live-capture levels (M7 increment b). ffmpeg writes its RIFF chunk table
# when the file opens and patches the RIFF/data byte-lengths only at close,
# so no length field can be trusted mid-capture: the tailing loop scans
# chunk *tags* to find where the PCM starts, then reads to EOF. ffmpeg also
# inserts a LIST/INFO metadata chunk after `fmt `, putting its payload at
# byte 78 — not the canonical 44 arecord writes — so a fixed offset would
# feed metadata bytes into the first RMS windows (SEEN 2026-11-18).
# Chunk mode (--chunk) does not tail at all: while the segment muxer runs,
# every ffmpeg output stays buffered, so levels are computed from each
# closed segment file instead (see segment_levels).
WAV_HEADER_SCAN_BYTES = 512
WAV_SAMPLE_RATE = 16000
WAV_SAMPLE_BYTES = 2  # mono s16le, matching dshow_command/arecord output
LEVEL_WINDOW_SECONDS = 0.1
LEVEL_FLUSH_SECONDS = 0.5
LEVEL_BATCH_MAX = 48  # receiver accepts 1-64 samples per message
LEVEL_FAILURE_MAX = 5


def wav_payload_offset(header):
    """Byte offset where PCM begins in a growing wav; None while undecided.

    Walks the RIFF chunk tags until it sees `data` — never the length
    fields, which ffmpeg patches only when the file closes — so this works
    on a file still being written. A buffer that has not grown past the
    chunk table yields None so the tailing loop polls on; a scanned-but-
    malformed table falls back to the canonical 44 rather than stalling.
    """
    if len(header) < 12:
        return None
    if header[:4] != b"RIFF" or header[8:12] != b"WAVE":
        return 44  # not a RIFF container: the canonical guess beats nothing
    position = 12
    while position + 8 <= len(header):
        size = int.from_bytes(header[position + 4 : position + 8], "little")
        if header[position : position + 4] == b"data":
            return position + 8
        position += 8 + size + size % 2  # chunks are even-padded
        if position > WAV_HEADER_SCAN_BYTES:
            break
    if len(header) < WAV_HEADER_SCAN_BYTES:
        return None  # header still arriving; poll again
    return 44


def wav_level(pcm):
    """RMS amplitude (0..1) of mono s16le PCM bytes — a level, never audio.

    Trailing bytes that do not form a complete sample are ignored; the
    tailing loop keeps them aligned for the next window.
    """
    usable = len(pcm) - len(pcm) % WAV_SAMPLE_BYTES
    if not usable:
        return 0.0
    frames = array("h", pcm[:usable])
    if sys.byteorder == "big":
        frames.byteswap()
    total = 0
    for value in frames:
        total += value * value
    return round(math.sqrt(total / (usable // WAV_SAMPLE_BYTES)) / 32768.0, 4)


def post_levels(endpoint, capture_id, started_at, samples, token_file, ca_file=None):
    """POST one batch of amplitude samples; True only on the receiver's 200.

    Fresh short-timeout connection per batch; the token is read from its
    file every time and never appears in logs or the payload.
    """
    body = json.dumps(
        {"schema_version": "1.0", "started_at": started_at, "samples": samples}
    ).encode()
    client = connection(endpoint, ca_file, timeout=5)
    try:
        client.request(
            "POST",
            "/v1/levels/" + capture_id,
            body=body,
            headers={
                "Authorization": "Bearer " + read_token(token_file),
                "Content-Type": "application/json",
            },
        )
        response = client.getresponse()
        response.read(65536)
        return response.status == 200
    finally:
        client.close()


def stream_levels(
    path,
    capture_id,
    started_at,
    endpoint,
    token_file,
    ca_file=None,
    capturing=lambda: False,
):
    """Tail the growing capture file and post level batches while capture runs.

    One RMS value per ~0.1 s window, flushed in batches every ~0.5 s. Only
    scalar levels leave this loop. Posting can never disturb capture: the
    mic keeps recording regardless, and after LEVEL_FAILURE_MAX consecutive
    failures we stop posting entirely. Returns (posted_batches, failures).
    """
    window_bytes = int(WAV_SAMPLE_RATE * LEVEL_WINDOW_SECONDS) * WAV_SAMPLE_BYTES
    posted = failed = 0
    carry = b""
    batch = []
    header = b""
    payload = None  # PCM start offset; None until the chunk table is scanned
    cursor = 0  # next unread byte position in the file
    next_flush = time.monotonic() + LEVEL_FLUSH_SECONDS
    while True:
        chunk = b""
        try:
            with path.open("rb") as wav:
                if payload is None:
                    wav.seek(len(header))
                    header += wav.read(WAV_HEADER_SCAN_BYTES - len(header))
                    payload = wav_payload_offset(header)
                    if payload is not None:
                        chunk = header[payload:]
                        cursor = len(header)
                else:
                    wav.seek(cursor)
                    chunk = wav.read()
                    cursor = wav.tell()
        except OSError:
            pass  # File not created yet, or briefly locked; retry next poll.
        data = carry + chunk
        complete = len(data) - len(data) % WAV_SAMPLE_BYTES
        position = 0
        while position + window_bytes <= complete:
            batch.append(wav_level(data[position : position + window_bytes]))
            position += window_bytes
        carry = data[position:]  # partial window; keeps sample alignment
        if batch and (len(batch) >= LEVEL_BATCH_MAX or time.monotonic() >= next_flush):
            if failed < LEVEL_FAILURE_MAX and post_levels(
                endpoint, capture_id, started_at, batch, token_file, ca_file
            ):
                posted += 1
                failed = 0
            else:
                failed += 1
            batch = []
            next_flush = time.monotonic() + LEVEL_FLUSH_SECONDS
        if not capturing():
            if batch and failed < LEVEL_FAILURE_MAX:
                if post_levels(endpoint, capture_id, started_at, batch, token_file, ca_file):
                    posted += 1
                else:
                    failed += 1
            return posted, failed
        time.sleep(LEVEL_WINDOW_SECONDS)


def segment_levels(path):
    """One RMS level per ~0.1 s window over one closed wav segment.

    Chunk mode cannot tail a growing file (the segment muxer keeps every
    ffmpeg output buffered until ffmpeg exits), but a closed segment is a
    complete small wav: read it whole and reuse the same window math as
    stream_levels. Returns [] when the file is unreadable — posting levels
    is best-effort and can never disturb capture or upload."""
    try:
        data = path.read_bytes()
    except OSError:
        return []
    payload = wav_payload_offset(data[:WAV_HEADER_SCAN_BYTES])
    if payload is None:  # closed file: the table is complete, so guess
        payload = 44
    window_bytes = int(WAV_SAMPLE_RATE * LEVEL_WINDOW_SECONDS) * WAV_SAMPLE_BYTES
    levels = []
    position = 0
    while position + window_bytes <= len(data) - payload:
        levels.append(
            wav_level(data[payload + position : payload + position + window_bytes])
        )
        position += window_bytes
    return levels


def post_segment_levels(path, capture_id, started_at, endpoint, token_file, ca_file=None):
    """Post a closed segment's levels in receiver-sized batches (max 64)."""
    levels = segment_levels(path)
    for start in range(0, len(levels), LEVEL_BATCH_MAX):
        if not post_levels(
            endpoint,
            capture_id,
            started_at,
            levels[start : start + LEVEL_BATCH_MAX],
            token_file,
            ca_file,
        ):
            return False
    return bool(levels)


CHUNK_POLL_SECONDS = 0.4
CHUNK_NAME = re.compile(r"chunk\d{3,}\.wav\Z")


def closed_chunks(names, final):
    """Which wav segment filenames are finished being written.

    ffmpeg's segment muxer only opens segment N+1 once segment N is complete,
    so while capture runs every segment except the highest-numbered one is
    closed. Once ffmpeg has exited (`final`), whatever exists is closed.
    Non-segment names (the master wav, strays) are ignored."""
    present = sorted(
        (name for name in names if CHUNK_NAME.fullmatch(name)),
        # ffmpeg pads to only 3 digits, so "chunk999" must sort before
        # "chunk1000": order by digit count, then lexicographically.
        key=lambda name: (len(name), name),
    )
    if final or not present:
        return present
    return present[:-1]


def stream_chunks(
    temporary,
    spool,
    device_id,
    endpoint,
    token_file,
    ca_file=None,
    capturing=lambda: False,
    results=None,
    capture_id=None,
    started_at=None,
):
    """Enqueue and send each wav segment as soon as ffmpeg closes it.

    Each segment becomes an ordinary recording with its own id, so the
    transfer contract, idempotence and the processor queue are untouched;
    `captured_at` is the upload time, which keeps the live view's ordering
    ascending. A segment whose send fails stays in the spool for a later
    `device.py send`. Appends (name, recording_id, status) to `results`.

    When `capture_id`/`started_at` are given, each closed segment also
    feeds the REC orb: its levels are posted to /v1/levels/<capture_id>
    (post_segment_levels) after the segment is sent, so caption delivery
    is never delayed by level posting. The receiver ages the capture out
    3 s after the last post, and segments close every ~chunk_seconds, so
    the orb stays lit through the recording with a lag of about one
    segment. Levels are best-effort: LEVEL_FAILURE_MAX consecutive
    posting failures stop posting without touching capture or upload."""
    if results is None:
        results = []
    sent = set()
    level_failures = 0
    while True:
        names = [path.name for path in temporary.glob("chunk*.wav")]
        for name in closed_chunks(names, not capturing()):
            if name in sent:
                continue
            sent.add(name)
            recording_id = uuid.uuid4().hex
            enqueue(temporary / name, spool, device_id, recording_id=recording_id)
            delivery = send_one(
                Path(spool) / recording_id, endpoint, token_file, ca_file
            )
            results.append((name, recording_id, delivery["status"]))
            print(f"segment {name} -> {recording_id[:8]} {delivery['status']}")
            if capture_id and started_at and level_failures < LEVEL_FAILURE_MAX:
                if post_segment_levels(
                    temporary / name, capture_id, started_at, endpoint, token_file, ca_file
                ):
                    level_failures = 0
                else:
                    level_failures += 1
        if not capturing():
            return results
        time.sleep(CHUNK_POLL_SECONDS)


def send_one(directory, endpoint, token_file, ca_file=None):
    """Retain the local copy until the receiver acknowledges matching size and hash."""
    directory = Path(directory)
    manifest = validate_manifest(json.loads((directory / "manifest.json").read_text()))
    delivery = json.loads((directory / "delivery.json").read_text())
    if delivery["status"] == "delivered":
        return delivery
    delivery.update(status="queued", attempts=delivery.get("attempts", 0) + 1)
    atomic_json(directory / "delivery.json", delivery)
    started = time.perf_counter()
    client = None
    try:
        payload = directory / "recording.media"
        if (
            payload.stat().st_size != manifest["input_bytes"]
            or digest_file(payload) != manifest["sha256"]
        ):
            raise ValueError("Local recording changed after capture; transfer refused")
        token = read_token(token_file)
        client = connection(endpoint, ca_file)
        client.putrequest("POST", "/v1/recordings")
        client.putheader("Authorization", "Bearer " + token)
        client.putheader("Content-Type", "application/octet-stream")
        client.putheader("Content-Length", str(manifest["input_bytes"]))
        encoded = base64.b64encode(json.dumps(manifest).encode()).decode()
        client.putheader("X-SecureNote-Manifest", encoded)
        client.endheaders()
        with payload.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                client.send(chunk)
        response = client.getresponse()
        receipt = json.loads(response.read(65536))
        if (
            response.status not in (200, 201)
            or receipt.get("status") != "accepted"
            or any(
                receipt.get(key) != manifest[key]
                for key in ("recording_id", "input_bytes", "sha256")
            )
        ):
            raise ValueError("Receiver did not acknowledge the exact recording")
        delivery = {
            "status": "delivered",
            "attempts": delivery["attempts"],
            "receipt": receipt,
            "acknowledged_at": now(),
        }
        atomic_json(directory / "delivery.json", delivery)
        event(
            directory.parent / "device.jsonl",
            "transfer",
            "acknowledged",
            recording_id=manifest["recording_id"],
            input_bytes=manifest["input_bytes"],
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )
    except Exception as error:
        delivery.update(status="queued", last_error_type=type(error).__name__)
        atomic_json(directory / "delivery.json", delivery)
        event(
            directory.parent / "device.jsonl",
            "transfer",
            "retry_pending",
            recording_id=manifest["recording_id"],
            error_type=type(error).__name__,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )
    finally:
        if client:
            client.close()
    # Sources and spool copies are retained even after acknowledgment.
    return delivery


def remote_status(recording_id, endpoint, token_file, ca_file=None):
    if len(recording_id) != 32 or any(
        character not in "abcdef0123456789" for character in recording_id
    ):
        raise ValueError("Invalid recording ID")
    client = connection(endpoint, ca_file)
    try:
        client.request(
            "GET",
            "/v1/jobs/" + recording_id,
            headers={"Authorization": "Bearer " + read_token(token_file)},
        )
        response = client.getresponse()
        if response.status != 200:
            raise ValueError("Status request rejected")
        return json.loads(response.read(65536))
    finally:
        client.close()


def main():
    parser = argparse.ArgumentParser(description="SecureNote recorder / Pi emulator")
    subcommands = parser.add_subparsers(dest="command", required=True)
    capture = subcommands.add_parser(
        "enqueue", help="Emulate capture using an existing local recording"
    )
    capture.add_argument("input", type=Path)
    capture.add_argument("--spool", default="device-spool")
    capture.add_argument("--device-id", default="pi-emulator-01")
    record = subcommands.add_parser(
        "record", help="Live microphone capture (dshow on Windows, ALSA elsewhere)"
    )
    record.add_argument("--seconds", type=int, default=30)
    record.add_argument(
        "--backend",
        choices=("auto", "dshow", "alsa"),
        default="auto",
        help="auto picks dshow on Windows, alsa elsewhere",
    )
    record.add_argument(
        "--audio-device",
        help="Capture device name (dshow name, or ALSA device); default: first dshow audio input / 'default'",
    )
    record.add_argument(
        "--alsa-device",
        default=None,
        help="Deprecated alias for --audio-device on the ALSA backend",
    )
    record.add_argument(
        "--list-audio",
        action="store_true",
        help="List capture devices for the selected backend and exit",
    )
    record.add_argument("--spool", default="device-spool")
    record.add_argument("--device-id", default=None)
    record.add_argument(
        "--live",
        action="store_true",
        help="Stream amplitude envelopes to the receiver during capture, then send automatically",
    )
    record.add_argument(
        "--chunk",
        type=int,
        default=None,
        metavar="SECONDS",
        help="With --live: also upload SECONDS-long wav segments as they finish, "
        "so the live view gets captions while you are still talking",
    )
    record.add_argument(
        "--endpoint",
        default="http://127.0.0.1:8787",
        help="Receiver for --live levels and auto-send (default: the review workspace port)",
    )
    record.add_argument("--token-file")
    record.add_argument("--ca-file")
    send = subcommands.add_parser(
        "send", help="Send queued recordings; failures remain queued"
    )
    send.add_argument("--spool", default="device-spool")
    status = subcommands.add_parser("status")
    status.add_argument("recording_id")
    for command in (send, status):
        command.add_argument("--endpoint", default="http://127.0.0.1:8765")
        command.add_argument("--token-file", required=True)
        command.add_argument("--ca-file")
    args = parser.parse_args()
    if args.command == "enqueue":
        print(enqueue(args.input, args.spool, args.device_id))
    elif args.command == "record":
        if not 1 <= args.seconds <= 7200:
            raise ValueError("Capture must last 1-7200 seconds")
        if args.live and not args.token_file:
            raise ValueError(
                "--live needs --token-file so levels and the upload reach the receiver"
            )
        if args.chunk is not None and not args.live:
            raise ValueError("--chunk uploads segments during a --live capture; add --live")
        backend = args.backend
        if backend == "auto":
            backend = "dshow" if platform.system() == "Windows" else "alsa"
        if args.chunk is not None:
            if not 2 <= args.chunk <= 600:
                raise ValueError("Segment length must be 2-600 seconds")
            if backend != "dshow":
                raise ValueError(
                    "--chunk segments are wired for the dshow backend only so far"
                )
        device_name = args.audio_device or args.alsa_device
        if args.list_audio:
            if backend == "dshow":
                names = dshow_listing()
                if not names:
                    print("No dshow audio inputs found (is FFmpeg installed?)")
                for name in names:
                    print(name)
            else:
                subprocess.run(["arecord", "-L"], check=False, timeout=15)
            return 0
        device_id = args.device_id or (
            "pc-recorder-01" if backend == "dshow" else "pi-recorder-01"
        )
        Path(args.spool).mkdir(parents=True, exist_ok=True)
        capture_id = uuid.uuid4().hex if args.live else None
        started_at = now()
        with tempfile.TemporaryDirectory(
            prefix="capture-", dir=args.spool
        ) as temporary:
            path = Path(temporary) / "recording.wav"
            if backend == "dshow":
                if not device_name:
                    names = dshow_listing()
                    if not names:
                        raise ValueError(
                            "No dshow audio input found; pass --audio-device "
                            "or check --list-audio"
                        )
                    device_name = names[0]
                print(f"Recording {args.seconds}s from: {device_name}")
                if args.chunk:
                    command = dshow_chunk_command(
                        device_name,
                        Path(temporary) / "chunk%03d.wav",
                        args.seconds,
                        args.chunk,
                    )
                    print(f"Rolling {args.chunk}s segments -> live captions")
                else:
                    command = dshow_command(device_name, path, args.seconds)
                quiet = {"capture_output": True}
            else:
                command = [
                    "arecord",
                    "-q",
                    "-D",
                    device_name or "default",
                    "-f",
                    "S16_LE",
                    "-r",
                    "16000",
                    "-c",
                    "1",
                    "-d",
                    str(args.seconds),
                    str(path),
                ]
                quiet = {}
            if args.live:
                if args.chunk:
                    print(
                        "Live levels as each segment closes -> "
                        + args.endpoint
                        + "  (open its /live page)"
                    )
                else:
                    print(
                        "Live levels -> "
                        + args.endpoint
                        + "  (open its /live page)"
                    )
                process = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                chunk_results = []
                watcher = None
                if args.chunk:
                    watcher = threading.Thread(
                        target=stream_chunks,
                        args=(
                            Path(temporary),
                            args.spool,
                            device_id,
                            args.endpoint,
                            args.token_file,
                            args.ca_file,
                        ),
                        kwargs={
                            "capturing": lambda: process.poll() is None,
                            "results": chunk_results,
                            "capture_id": capture_id,
                            "started_at": started_at,
                        },
                        daemon=True,
                    )
                    watcher.start()
                else:
                    # Non-chunk live capture tails the growing single wav.
                    # Chunk mode cannot: the segment muxer buffers every
                    # output, so the watcher posts levels per closed segment.
                    posted, failed = stream_levels(
                        path,
                        capture_id,
                        started_at,
                        args.endpoint,
                        args.token_file,
                        args.ca_file,
                        lambda: process.poll() is None,
                    )
                    event(
                        Path(args.spool) / "device.jsonl",
                        "live_levels",
                        "streamed",
                        capture_id=capture_id,
                        batches=posted,
                        failures=failed,
                    )
                returncode = process.wait(timeout=args.seconds + 15)
                if returncode:
                    raise subprocess.CalledProcessError(returncode, command[0])
                if watcher:
                    # ffmpeg has exited, so the watcher's final pass drains every
                    # remaining segment; the master wav is never uploaded.
                    watcher.join(timeout=args.seconds + 15)
                    undelivered = sum(
                        status != "delivered" for _, _, status in chunk_results
                    )
                    event(
                        Path(args.spool) / "device.jsonl",
                        "live_segments",
                        "streamed",
                        capture_id=capture_id,
                        segments=len(chunk_results),
                        undelivered=undelivered,
                    )
                    return 2 if undelivered or not chunk_results else 0
                print(enqueue(path, args.spool, device_id, recording_id=capture_id))
                delivery = send_one(
                    Path(args.spool) / capture_id,
                    args.endpoint,
                    args.token_file,
                    args.ca_file,
                )
                print(capture_id, delivery["status"])
                if delivery["status"] != "delivered":
                    return 2
            else:
                subprocess.run(command, check=True, timeout=args.seconds + 15, **quiet)
                print(enqueue(path, args.spool, device_id))
    elif args.command == "send":
        failures = 0
        for path in sorted(Path(args.spool).glob("*/manifest.json")):
            if len(path.parent.name) != 32 or any(
                character not in "abcdef0123456789" for character in path.parent.name
            ):
                continue  # An interrupted capture staging directory is not queued.
            result = send_one(path.parent, args.endpoint, args.token_file, args.ca_file)
            print(path.parent.name, result["status"])
            failures += result["status"] != "delivered"
        return 2 if failures else 0
    else:
        print(
            json.dumps(
                remote_status(
                    args.recording_id, args.endpoint, args.token_file, args.ca_file
                ),
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(
            "Recorder command failed:",
            type(error).__name__,
            "- check local configuration",
        )
        raise SystemExit(2)
