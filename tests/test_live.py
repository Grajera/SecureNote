"""Live AI page + live-capture API boundaries: page assets, session gate,
feed shape, capture controls. The /live page is the Live AI conversation
view (2026-12-06); the capture endpoints below stay because device.py and
Record-Live.cmd use them."""

import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from laptop import Processor
from review import LIVE_KEYS, WorkspaceServer, page_capture_command
from prototype.transfer import atomic_json, read_token


class FakeProcess:
    """Stand-in for the device.py Popen: no process, no microphone."""

    def __init__(self):
        self.pid = 42424242
        self.exited = False

    def poll(self):
        return 0 if self.exited else None

    def kill(self):
        self.exited = True

    def wait(self, timeout=None):
        return 0


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.state = Path(self.temporary.name) / "laptop"
        self.processor = Processor(self.state, "unused-model")
        self.completed = "a" * 32
        self.processing = "b" * 32
        self.queued = "c" * 32
        result = self.state / "results" / "20261023T000000-aaaaaaaa"
        result.mkdir(parents=True)
        atomic_json(
            result / "summary.json",
            {"status": "ok", "decoded_audio": {"duration_seconds": 3}},
        )
        atomic_json(
            result / "transcript.json",
            {
                "segments": [
                    {
                        "start": 0.0,
                        "end": 3.0,
                        "text": "We decided not to upload recordings to the cloud.",
                    }
                ]
            },
        )

        def seed(identifier, **fields):
            directory = self.state / "inbox" / identifier
            directory.mkdir(parents=True)
            job = {
                "recording_id": identifier,
                "status": "queued",
                "device_id": "test-recorder",
                "input_bytes": 480044,
                "captured_at": "2026-10-23T00:00:00+00:00",
                "received_at": "2026-10-23T00:00:00+00:00",
            }
            job.update(fields)
            atomic_json(directory / "job.json", job)

        seed(
            self.completed,
            status="completed",
            captured_at="2026-10-23T00:20:00+00:00",
            received_at="2026-10-23T00:20:01+00:00",
            started_at="2026-10-23T00:20:02+00:00",
            finished_at="2026-10-23T00:20:09+00:00",
            pipeline_status="ok",
            result_directory=result.name,
        )
        seed(
            self.processing,
            status="processing",
            captured_at="2026-10-23T00:30:00+00:00",
            received_at="2026-10-23T00:30:01+00:00",
            started_at="2026-10-23T00:30:02+00:00",
        )
        seed(
            self.queued,
            captured_at="2026-10-23T00:10:00+00:00",
            received_at="2026-10-23T00:10:01+00:00",
        )
        for index in range(20):  # older filler jobs test the feed cap
            seed(
                "%032x" % (0xF0000 + index),
                captured_at="2026-10-22T23:%02d:00+00:00" % index,
                received_at="2026-10-22T23:%02d:01+00:00" % index,
                status="completed",
            )
        broken = self.state / "inbox" / ("d" * 32)
        broken.mkdir(parents=True)
        (broken / "job.json").write_text("{not json", encoding="utf-8")
        foreign = self.state / "inbox" / ("g" * 32)
        foreign.mkdir(parents=True)
        atomic_json(foreign / "job.json", {"recording_id": "g" * 32, "status": "queued"})
        self.server = WorkspaceServer(("127.0.0.1", 0), self.processor)
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.02},
            daemon=True,
        )
        self.thread.start()
        self.cookie = ""

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temporary.cleanup()

    def request(self, method, path, headers=None, body=None):
        client = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        values = {"Cookie": self.cookie, **(headers or {})}
        client.request(method, path, body=body, headers=values)
        response = client.getresponse()
        result = (response.status, dict(response.getheaders()), response.read())
        client.close()
        return result

    def login(self):
        status, headers, body = self.request(
            "POST",
            "/api/session",
            headers={
                "Origin": self.server.origin,
                "X-Session-Key": self.server.launch_key,
            },
        )
        self.assertEqual(status, 200)
        self.cookie = headers["Set-Cookie"].split(";")[0]
        return json.loads(body)["csrf"]

    def test_live_page_and_assets_are_loopback_host_gated(self):
        status, headers, body = self.request("GET", "/live")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn(b"SecureNote Live AI", body)
        for path, marker, kind in (
            ("/live.css", b"--indigo", "text/css"),
            ("/live.js", b"streamTurn", "text/javascript"),
        ):
            status, headers, body = self.request("GET", path)
            self.assertEqual(status, 200)
            self.assertIn(kind, headers["Content-Type"])
            self.assertIn(marker, body)
        status, _, body = self.request("GET", "/live", headers={"Host": "attacker.invalid"})
        self.assertEqual(status, 403)

    def test_live_api_requires_local_session(self):
        status, _, body = self.request("GET", "/api/live")
        self.assertEqual(status, 401)
        self.login()
        data = json.loads(self.request("GET", "/api/live")[2])
        self.assertIn("jobs", data)
        self.assertIsNone(data["page_capture"])  # the feed carries the capture slot

    def test_live_feed_is_newest_first_capped_and_counted(self):
        self.login()
        data = json.loads(self.request("GET", "/api/live")[2])
        identifiers = [job["recording_id"] for job in data["jobs"]]
        self.assertEqual(identifiers[:3], [self.processing, self.completed, self.queued])
        self.assertEqual(len(identifiers), 20)  # filler jobs beyond the cap are dropped
        self.assertNotIn("d" * 32, identifiers)  # broken job.json never blanks the feed
        self.assertNotIn("g" * 32, identifiers)  # non-hex identifiers are rejected
        self.assertEqual(data["counts"], {"queued": 1, "processing": 1})
        self.assertEqual(data["completed_total"], 21)
        allowed = set(LIVE_KEYS) | {"title", "trashed"}
        for job in data["jobs"]:
            self.assertLessEqual(set(job), allowed)
        by_identifier = {job["recording_id"]: job for job in data["jobs"]}
        self.assertEqual(
            by_identifier[self.completed]["title"],
            "We decided not to upload recordings to the cloud.",
        )

    def test_live_feed_marks_trashed_recordings(self):
        self.login()
        self.server.store.trash(self.completed)
        data = json.loads(self.request("GET", "/api/live")[2])
        by_identifier = {job["recording_id"]: job for job in data["jobs"]}
        self.assertTrue(by_identifier[self.completed]["trashed"])
        self.assertFalse(by_identifier[self.processing]["trashed"])

    def levels_message(self, **fields):
        message = {
            "schema_version": "1.0",
            "started_at": "2026-11-18T12:00:00+00:00",
            "samples": [0.1, 0.5, 0.9],
        }
        message.update(fields)
        return json.dumps(message).encode()

    def test_level_batches_require_device_token(self):
        capture = "f" * 32
        body = self.levels_message()
        status, _, _ = self.request("POST", "/v1/levels/" + capture, body=body)
        self.assertEqual(status, 401)  # the browser session alone may not push levels
        status, _, _ = self.request(
            "POST",
            "/v1/levels/" + capture,
            headers={"Authorization": "Bearer " + "0" * 64},
            body=body,
        )
        self.assertEqual(status, 401)
        self.assertEqual(self.processor.captures, {})

    def test_levels_stream_into_the_live_feed(self):
        capture = "e" * 32
        status, _, body = self.request(
            "POST",
            "/v1/levels/" + capture,
            headers={"Authorization": "Bearer " + read_token(self.state / "device.token")},
            body=self.levels_message(),
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "stored"})
        self.login()
        data = json.loads(self.request("GET", "/api/live")[2])
        self.assertEqual([entry["recording_id"] for entry in data["capturing"]], [capture])
        entry = data["capturing"][0]
        self.assertEqual(set(entry), {"recording_id", "started_at", "samples"})
        self.assertEqual(entry["started_at"], "2026-11-18T12:00:00+00:00")
        self.assertEqual(entry["samples"], [0.1, 0.5, 0.9])

    def test_levels_validate_and_stale_captures_drop_from_feed(self):
        capture = "e" * 32
        headers = {
            "Authorization": "Bearer " + read_token(self.state / "device.token")
        }
        status, _, _ = self.request(
            "POST", "/v1/levels/" + "z" * 32, headers=headers, body=self.levels_message()
        )
        self.assertEqual(status, 404)  # capture ids share the recording id shape
        for field, value in (
            ("schema_version", "9.9"),
            ("started_at", "not-a-time"),
            ("samples", []),
            ("samples", [1.5]),
            ("samples", [True]),
            ("samples", [0.5] * 65),
        ):
            status, _, body = self.request(
                "POST",
                "/v1/levels/" + capture,
                headers=headers,
                body=self.levels_message(**{field: value}),
            )
            self.assertEqual(status, 400, field)
            self.assertEqual(json.loads(body), {"error": "levels_rejected"})
        self.assertEqual(self.processor.captures, {})
        status, _, _ = self.request(
            "POST", "/v1/levels/" + capture, headers=headers, body=self.levels_message()
        )
        self.assertEqual(status, 200)
        # The recorder stopping posting (no heartbeat) ages the capture out.
        self.processor.captures[capture]["last_seen"] -= 60
        self.login()
        data = json.loads(self.request("GET", "/api/live")[2])
        self.assertEqual(data["capturing"], [])

    # --- recording started from the /live page (M7e) ---------------------

    def capture_post(self, csrf, body, path="/api/live/start"):
        return self.request(
            "POST",
            path,
            headers={
                "Origin": self.server.origin,
                "X-Review-CSRF": csrf,
                "Content-Type": "application/json",
            },
            body=json.dumps(body),
        )

    def test_page_capture_endpoints_require_session_and_csrf(self):
        no_csrf = {"Origin": self.server.origin, "Content-Type": "application/json"}
        status, _, _ = self.request(
            "POST", "/api/live/start", headers=no_csrf, body=b'{"seconds": 45}'
        )
        self.assertEqual(status, 401)  # no session cookie yet
        csrf = self.login()
        status, _, _ = self.request(
            "POST", "/api/live/start", headers=no_csrf, body=b'{"seconds": 45}'
        )
        self.assertEqual(status, 403)  # session alone may not start the mic
        status, _, _ = self.capture_post("0" * 64, {"seconds": 45})
        self.assertEqual(status, 403)  # wrong CSRF token
        status, _, _ = self.request(
            "POST",
            "/api/live/start",
            headers={
                "Origin": "http://evil.invalid",
                "X-Review-CSRF": csrf,
                "Content-Type": "application/json",
            },
            body=b'{"seconds": 45}',
        )
        self.assertEqual(status, 403)  # foreign Origin, even with a live session

    def test_page_capture_seconds_validated_before_any_process(self):
        csrf = self.login()
        with patch("review.launch_page_capture") as launch:
            for body in (
                {},
                {"seconds": 3},  # below the 5 s floor
                {"seconds": 601},  # above the 10 min budget
                {"seconds": "45"},
                {"seconds": 45.0},
                {"seconds": True},
                {"seconds": 45, "endpoint": "http://evil.invalid"},
            ):
                status, _, payload = self.capture_post(csrf, body)
                self.assertEqual(status, 400, str(body))
                self.assertIn("seconds", json.loads(payload)["error"])
            launch.assert_not_called()

    def test_page_capture_command_never_carries_token_contents(self):
        command = page_capture_command(
            45, self.state / "device.token", self.server.origin
        )
        self.assertEqual(command[0], sys.executable)
        self.assertTrue(command[1].endswith("device.py"))
        self.assertEqual(
            command[2:],
            [
                "record",
                "--seconds",
                "45",
                "--live",
                "--chunk",
                "4",
                "--endpoint",
                self.server.origin,
                "--token-file",
                str(self.state / "device.token"),
            ],
        )
        # Rule 5: the token crosses this boundary as a path only, never in
        # plaintext — and the body can influence no other part of the argv.
        self.assertNotIn(read_token(self.state / "device.token"), command)

    def test_page_capture_start_stop_and_feed_view(self):
        csrf = self.login()
        first = FakeProcess()
        with (
            patch("review.launch_page_capture", side_effect=[first]) as launch,
            patch("review.terminate_page_capture") as terminate,
        ):
            status, _, body = self.capture_post(csrf, {"seconds": 45})
            self.assertEqual(status, 202)
            self.assertEqual(json.loads(body), {"status": "recording", "seconds": 45})
            self.assertNotIn(
                read_token(self.state / "device.token"), launch.call_args.args[0]
            )
            # A second Record cannot double-book the microphone.
            status, _, body = self.capture_post(csrf, {"seconds": 10})
            self.assertEqual(status, 409)
            data = json.loads(self.request("GET", "/api/live")[2])
            self.assertEqual(set(data["page_capture"]), {"seconds", "started_at"})
            self.assertEqual(data["page_capture"]["seconds"], 45)
            first.exited = True  # the timer elapsed; recorder exited by itself
            data = json.loads(self.request("GET", "/api/live")[2])
            self.assertIsNone(data["page_capture"])
            second = FakeProcess()
            launch.side_effect = [second]
            status, _, _ = self.capture_post(csrf, {"seconds": 5})  # floor is legal
            self.assertEqual(status, 202)
            status, _, body = self.capture_post(csrf, {}, path="/api/live/stop")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {"status": "stopped"})
            terminate.assert_called_once_with(second)
            data = json.loads(self.request("GET", "/api/live")[2])
            self.assertIsNone(data["page_capture"])
        # Stop with nothing running says so instead of pretending.
        status, _, _ = self.capture_post(csrf, {}, path="/api/live/stop")
        self.assertEqual(status, 409)


if __name__ == "__main__":
    unittest.main()
