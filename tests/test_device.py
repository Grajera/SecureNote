"""Live-capture adapter tests: dshow listing parse, command shape,
level extraction and pre-declared recording ids. No mic, no network."""

import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import device
from device import (
    DSHOW_LIST,
    closed_chunks,
    dshow_audio_devices,
    dshow_chunk_command,
    dshow_command,
    enqueue,
    post_segment_levels,
    segment_levels,
    stream_chunks,
    wav_level,
    wav_payload_offset,
)

# Canned ffmpeg stderr, shaped like real `ffmpeg -list_devices -f dshow`
# output: video devices first, audio in the middle, crossbar after.
LISTING = """
ffmpeg version 7.1 Copyright (c) 2000-2024 the FFmpeg developers
  libavdevice    61.  3.100 / 61.  3.100
[dshow @ 000001d34f2ca540] DirectShow video devices (some may be incompatible with dshow)
[dshow @ 000001d34f2ca540] DirectShow audio devices
[dshow @ 000001d34f2ca540] 	"Stereo Mix (Realtek(R) Audio)"
[dshow @ 000001d34f2ca540] 	Alternative name '@audio=...':
[dshow @ 000001d34f2ca540] 	"Microphone (Realtek(R) Audio)"
[dshow @ 000001d34f2ca540] 	Alternative name '@audio=...':
[dshow @ 000001d34f2ca540] DirectShow crossbar devices
[dshow @ 000001d34f2ca540] 	"Audio Input jack"
"""


class DshowParseTests(unittest.TestCase):
    def test_audio_names_between_markers_only(self):
        self.assertEqual(
            dshow_audio_devices(LISTING),
            ["Stereo Mix (Realtek(R) Audio)", "Microphone (Realtek(R) Audio)"],
        )

    def test_crossbar_names_do_not_leak(self):
        self.assertNotIn("Audio Input jack", dshow_audio_devices(LISTING))

    def test_no_audio_section_is_empty(self):
        listing = '[dshow @ 0x1] DirectShow video devices\n[dshow @ 0x1] "Camera"\n'
        self.assertEqual(dshow_audio_devices(listing), [])

    def test_empty_output_is_empty(self):
        self.assertEqual(dshow_audio_devices(""), [])

    def test_ffmpeg9_line_suffix_layout(self):
        # Observed SEEN on this machine, FFmpeg 9.0.2 (2026-11-18).
        listing = """
ffmpeg version 9.0.2 Copyright (c) 2000-2025 the FFmpeg developers
[in#0 @ 0000022674504400] "ACER HD User Facing" (video)
[in#0 @ 0000022674504400]   Alternative name "@device_pnp_\\\\?\\usb#vid_0408&pid_403d#{65e8773d-8f56-11d0-a3b9-00a0c9223196}\\global"
[in#0 @ 0000022674504400] "Microphone Array (2- Intel® Smart Sound Technology for Digital Microphones)" (audio)
[in#0 @ 0000022674504400]   Alternative name "@device_cm_{33D9A762-90C8-11D0-BD43-00A0C911CE86}\\wave_{7A085701}"
Error opening input file dummy.
"""
        self.assertEqual(
            dshow_audio_devices(listing),
            [
                "Microphone Array (2- Intel® Smart Sound Technology "
                "for Digital Microphones)"
            ],
        )

    def test_ffmpeg9_no_audio_only_video(self):
        listing = '[in#0 @ 0x1] "ACER HD User Facing" (video)\n'
        self.assertEqual(dshow_audio_devices(listing), [])


class DshowCommandTests(unittest.TestCase):
    def test_command_targets_device_and_pcm_layout(self):
        command = dshow_command(
            "Microphone (Realtek(R) Audio)", "C:\\temp\\recording.wav", 12
        )
        self.assertEqual(command[0], "ffmpeg")
        self.assertIn("dshow", command)
        self.assertEqual(command[command.index("-i") + 1], "audio=Microphone (Realtek(R) Audio)")
        self.assertEqual(command[command.index("-t") + 1], "12")
        self.assertEqual(command[command.index("-ar") + 1], "16000")
        self.assertEqual(command[command.index("-ac") + 1], "1")
        self.assertEqual(command[command.index("-c:a") + 1], "pcm_s16le")
        self.assertEqual(command[-1], "C:\\temp\\recording.wav")

    def test_listing_command_shape(self):
        self.assertEqual(DSHOW_LIST[0], "ffmpeg")
        self.assertIn("-list_devices", DSHOW_LIST)
        self.assertIn("dshow", DSHOW_LIST)


class WavPayloadTests(unittest.TestCase):
    # Layouts mirrored from real files on this machine (2026-11-18):
    # arecord writes the canonical 44-byte header; ffmpeg inserts a
    # LIST/INFO chunk after fmt and patches the data length at close.
    def arecord_header(self):
        return (
            b"RIFF"
            + struct.pack("<I", 36 + 1600)
            + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16)
            + b"data"
            + struct.pack("<I", 1600)
        )

    def ffmpeg_header(self):
        info = b"INFO" + b"ISFT" + struct.pack("<I", 14) + b"Lavf61.7.103\x00\x00"
        return (
            b"RIFF"
            + struct.pack("<I", 0)  # patched at close; must be ignored
            + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16)
            + b"LIST"
            + struct.pack("<I", len(info))
            + info
            + b"data"
            + struct.pack("<I", 0)  # placeholder while streaming
        )

    def test_canonical_arecord_layout(self):
        self.assertEqual(wav_payload_offset(self.arecord_header()), 44)

    def test_ffmpeg_metadata_shifts_payload_to_78(self):
        self.assertEqual(wav_payload_offset(self.ffmpeg_header()), 78)

    def test_partial_header_polls_none(self):
        # Chunk table not yet fully arrived: poll again, do not guess.
        self.assertIsNone(wav_payload_offset(self.ffmpeg_header()[:30]))

    def test_non_riff_falls_back_to_canonical(self):
        self.assertEqual(wav_payload_offset(b"OggS" + b"\x00" * 60), 44)


class WavLevelTests(unittest.TestCase):
    def test_empty_and_partial_sample_are_quiet(self):
        self.assertEqual(wav_level(b""), 0.0)
        self.assertEqual(wav_level(b"\x00"), 0.0)  # lone odd byte, no full sample

    def test_silence_is_zero(self):
        self.assertEqual(wav_level(b"\x00\x00" * 1600), 0.0)

    def test_full_scale_is_one(self):
        self.assertEqual(wav_level(b"\xff\x7f" * 800), 1.0)  # 32767/32768 rounds up

    def test_half_amplitude_is_exact(self):
        self.assertEqual(wav_level(b"\x00\x40" * 800), 0.5)  # 16384/32768

    def test_odd_trailing_byte_does_not_distort(self):
        # The tail loop carries stray bytes; extraction must ignore them.
        self.assertEqual(wav_level(b"\x00\x40" * 800 + b"\xff"), 0.5)


class EnqueueIdTests(unittest.TestCase):
    def source(self, temporary):
        source = Path(temporary) / "take.wav"
        source.write_bytes(b"\x00" * 44)  # header-sized file, contents unused
        return source

    def test_predeclared_id_becomes_the_spool_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            final = enqueue(
                self.source(temporary),
                Path(temporary) / "spool",
                "test-recorder",
                recording_id="a" * 32,
            )
            self.assertEqual(final.name, "a" * 32)
            self.assertTrue((final / "manifest.json").is_file())

    def test_bad_predeclared_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            for bad in ("nope", "A" * 32, "a" * 31, "a" * 33):
                with self.assertRaises(ValueError):
                    enqueue(
                        self.source(temporary),
                        Path(temporary) / "spool",
                        "test-recorder",
                        recording_id=bad,
                    )
            self.assertEqual(
                [p.name for p in (Path(temporary) / "spool").iterdir()],
                [],  # rejections leave nothing behind, not even staging dirs
            )


class ChunkTests(unittest.TestCase):
    def test_running_capture_excludes_highest_segment(self):
        self.assertEqual(
            closed_chunks(["chunk002.wav", "chunk000.wav", "chunk001.wav"], False),
            ["chunk000.wav", "chunk001.wav"],
        )

    def test_final_pass_closes_every_segment(self):
        self.assertEqual(
            closed_chunks(["chunk000.wav", "chunk001.wav"], True),
            ["chunk000.wav", "chunk001.wav"],
        )

    def test_non_segment_names_and_empties(self):
        self.assertEqual(closed_chunks(["recording.wav"], False), [])
        self.assertEqual(closed_chunks(["recording.wav"], True), [])
        self.assertEqual(closed_chunks([], True), [])

    def test_padding_widens_past_999_in_order(self):
        # ffmpeg pads to only 3 digits: chunk999 sorts before chunk1000.
        self.assertEqual(
            closed_chunks(["chunk1000.wav", "chunk999.wav"], False), ["chunk999.wav"]
        )

    def test_chunk_command_writes_segments_only(self):
        # No master output: the segment muxer starves every other output
        # until ffmpeg exits (FINDINGS 2026-11-18), so it would be dead weight.
        command = dshow_chunk_command("Mic ®", Path("c%03d.wav"), 12, 4)
        self.assertEqual(command[0], "ffmpeg")
        self.assertIn("audio=Mic ®", command)
        self.assertEqual(command.count("-ar"), 1)
        self.assertEqual(command.count("-y"), 1)
        self.assertEqual(command[command.index("-segment_time") + 1], "4")
        self.assertEqual(command[command.index("-reset_timestamps") + 1], "1")
        self.assertEqual(command[-1], "c%03d.wav")
        # Exactly two muxers: dshow in, segment out — no master output file.
        self.assertEqual(command.count("-f"), 2)


class SegmentLevelTests(unittest.TestCase):
    def ffmpeg_wav(self, path, pcm):
        # ffmpeg-style closed segment: LIST/INFO chunk pushes the payload to
        # byte 78 (mirrors WavPayloadTests, SEEN on real files 2026-11-18).
        info = b"INFO" + b"ISFT" + struct.pack("<I", 14) + b"Lavf61.7.103\x00\x00"
        header = (
            b"RIFF"
            + struct.pack("<I", 36 + len(info) + 8 + len(pcm))
            + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16)
            + b"LIST"
            + struct.pack("<I", len(info))
            + info
            + b"data"
            + struct.pack("<I", len(pcm))
        )
        Path(path).write_bytes(header + pcm)

    def half_amplitude_pcm(self, seconds):
        return struct.pack("<h", 16384) * int(16000 * seconds)

    def test_windows_a_closed_segment(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "chunk000.wav"
            self.ffmpeg_wav(path, self.half_amplitude_pcm(0.5))
            # 0.5 s at 0.1 s windows: five exact half-amplitude levels.
            self.assertEqual(segment_levels(path), [0.5] * 5)

    def test_missing_file_yields_no_levels(self):
        with tempfile.TemporaryDirectory() as temporary:
            self.assertEqual(segment_levels(Path(temporary) / "gone.wav"), [])

    def test_post_batches_respect_the_receiver_cap(self):
        # Receiver accepts 1-64 samples per message; LEVEL_BATCH_MAX (48)
        # splits a 10 s segment (100 windows) into 48 + 48 + 4, never one
        # 100-sample message.
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "chunk009.wav"
            self.ffmpeg_wav(path, self.half_amplitude_pcm(10))
            with patch.object(device, "post_levels", return_value=True) as posts:
                self.assertTrue(
                    post_segment_levels(
                        path,
                        "f" * 32,
                        "2026-11-18T00:00:00+00:00",
                        "http://127.0.0.1:8787",
                        "t.token",
                    )
                )
            sizes = [len(call.args[3]) for call in posts.call_args_list]
            self.assertEqual(sizes, [48, 48, 4])
            self.assertTrue(all(size <= 64 for size in sizes))
            self.assertTrue(all(size <= device.LEVEL_BATCH_MAX for size in sizes))
            self.assertEqual(posts.call_args_list[0].args[1], "f" * 32)
            self.assertEqual(posts.call_args_list[0].args[2], "2026-11-18T00:00:00+00:00")

    def test_stream_chunks_posts_levels_per_closed_segment(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            for index in range(2):
                self.ffmpeg_wav(
                    temporary / ("chunk00%d.wav" % index),
                    self.half_amplitude_pcm(0.2),
                )
            with (
                patch.object(device, "enqueue"),
                patch.object(
                    device, "send_one", return_value={"status": "delivered"}
                ),
                patch.object(device, "post_levels", return_value=True) as posts,
            ):
                results = stream_chunks(
                    temporary,
                    temporary / "spool",
                    "test-recorder",
                    "http://127.0.0.1:8787",
                    "t.token",
                    capture_id="e" * 32,
                    started_at="2026-11-18T00:00:00+00:00",
                )
            self.assertEqual(
                [(name, status) for name, _, status in results],
                [("chunk000.wav", "delivered"), ("chunk001.wav", "delivered")],
            )
            self.assertEqual(
                [(call.args[1], call.args[3]) for call in posts.call_args_list],
                [("e" * 32, [0.5] * 2), ("e" * 32, [0.5] * 2)],
            )

    def test_without_capture_id_no_level_posts(self):
        # A segment run started from the CLI without --live bookkeeping must
        # not invent a capture; and levels never replace segment delivery.
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            self.ffmpeg_wav(temporary / "chunk000.wav", self.half_amplitude_pcm(0.2))
            with (
                patch.object(device, "enqueue"),
                patch.object(
                    device, "send_one", return_value={"status": "delivered"}
                ),
                patch.object(device, "post_levels") as posts,
            ):
                results = stream_chunks(
                    temporary, temporary / "spool", "test-recorder", "http://x", "t.token"
                )
            self.assertEqual(len(results), 1)
            posts.assert_not_called()

    def test_level_failures_are_capped_and_never_lose_a_segment(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            for index in range(7):  # past the LEVEL_FAILURE_MAX of 5
                self.ffmpeg_wav(
                    temporary / ("chunk00%d.wav" % index),
                    self.half_amplitude_pcm(0.2),
                )
            with (
                patch.object(device, "enqueue"),
                patch.object(
                    device, "send_one", return_value={"status": "delivered"}
                ),
                patch.object(device, "post_levels", return_value=False) as posts,
            ):
                results = stream_chunks(
                    temporary,
                    temporary / "spool",
                    "test-recorder",
                    "http://127.0.0.1:8787",
                    "t.token",
                    capture_id="e" * 32,
                    started_at="2026-11-18T00:00:00+00:00",
                )
            self.assertEqual(len(results), 7)
            self.assertTrue(all(status == "delivered" for _, _, status in results))
            self.assertEqual(posts.call_count, 5)  # posting gave up; delivery did not


if __name__ == "__main__":
    unittest.main()
