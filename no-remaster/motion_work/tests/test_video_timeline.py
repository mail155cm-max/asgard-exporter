"""Silent VFR MP4 export regressions; no game material required."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from export_dat_animations import save_video


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg/ffprobe not installed")
class VideoTimelineTests(unittest.TestCase):
    def check_timeline(self, durations):
        # Odd input dimensions exercise the existing even-size padding.
        frames = [Image.new("RGBA", (31, 25), ((i * 23) % 256, 90, 150, 255))
                  for i in range(len(durations))]
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "preview.mp4"
            save_video(frames, durations, target)
            result = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-show_streams", "-show_format",
                "-show_packets", "-of", "json", str(target)], text=True))
            self.assertEqual(len(result["streams"]), 1)
            stream = result["streams"][0]
            self.assertEqual(stream["codec_name"], "h264")
            self.assertEqual((stream["width"], stream["height"]), (32, 26))
            expected = sum(durations) / 1000
            self.assertAlmostEqual(float(stream["duration"]), expected, delta=.001)
            self.assertAlmostEqual(float(result["format"]["duration"]), expected, delta=.001)
            packets = result["packets"]
            ends = []
            previous_dts = -1.0
            for packet in packets:
                pts, dts, duration = (float(packet[key]) for key in
                                      ("pts_time", "dts_time", "duration_time"))
                self.assertGreater(dts, previous_dts)
                self.assertGreater(duration, 0)
                previous_dts = dts
                ends.append(pts + duration)
            self.assertAlmostEqual(max(ends), expected, delta=.001)
            # Use a millisecond output time base for a true VFR decode check.
            decode = subprocess.run(["ffmpeg", "-v", "error", "-i", str(target),
                                     "-fps_mode", "passthrough", "-enc_time_base",
                                     "1:1000", "-f", "null", "-"],
                                    capture_output=True, check=True)
            self.assertFalse(decode.stderr, decode.stderr)

    def test_vfr_long_tail(self):
        self.check_timeline([50, 100, 50, 70] * 6 + [100, 180])

    def test_one_ms_last_frame(self):
        self.check_timeline([57, 83, 1])

    def test_single_frame(self):
        self.check_timeline([150])


if __name__ == "__main__":
    unittest.main()
