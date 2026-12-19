import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from export_dat_animations import scale_animation
from ffmpeg_runtime import require_ffmpeg


class LiteTests(unittest.TestCase):
    def test_nearest_preserves_alpha_without_ffmpeg(self):
        image = Image.new("RGBA", (2, 1))
        image.putpixel((1, 0), (40, 50, 60, 123))
        with patch("shutil.which", return_value=None):
            scaled = scale_animation([image], 4)[0]
        self.assertEqual(scaled.size, (8, 4))
        self.assertEqual(scaled.getpixel((7, 3)), (40, 50, 60, 123))

    def test_remaster_is_unavailable(self):
        with self.assertRaises(ValueError):
            scale_animation([Image.new("RGBA", (1, 1))], 1, "hqx")

    def test_optional_ffmpeg_missing(self):
        with patch("ffmpeg_runtime.shutil.which", return_value=None):
            with self.assertRaisesRegex(ValueError, "MP4"):
                require_ffmpeg()
