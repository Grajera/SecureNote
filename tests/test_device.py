"""Live-capture adapter tests: dshow listing parse + command shape. No mic."""

import unittest

from device import DSHOW_LIST, dshow_audio_devices, dshow_command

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


if __name__ == "__main__":
    unittest.main()
