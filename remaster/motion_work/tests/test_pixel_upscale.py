import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pixel_upscale import HqxWriter, hqx_executable, upscale_images

try:
    hqx_executable()
    HAS_HQX = True
except ValueError:
    HAS_HQX = False


@unittest.skipUnless(HAS_HQX, "FFmpeg hqx unavailable")
class HqxTests(unittest.TestCase):
    def test_alpha_edges_and_batch_isolation(self):
        red = Image.new("RGBA", (4, 4))
        red.putpixel((1, 1), (255, 0, 0, 128))
        green = Image.new("RGBA", (4, 4))
        green.putpixel((2, 2), (0, 255, 0, 255))
        a, b = upscale_images([red, green], 4)
        self.assertEqual(a.size, (16, 16))
        self.assertEqual(a.tobytes(), upscale_images([red], 4)[0].tobytes())
        pixels = list(a.getdata())
        self.assertTrue(any(r == 255 and g == b0 == 0 and 0 < alpha < 128
                            for r, g, b0, alpha in pixels))
        self.assertEqual(b.getchannel("A").getextrema(), (0, 255))

    def test_writer_and_eightfold(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "out.png"
            writer = HqxWriter(4)
            writer.add(Image.new("RGBA", (3, 2), (255, 0, 0, 128)), path)
            writer.flush()
            with Image.open(path) as im:
                self.assertEqual(im.size, (12, 8))
                self.assertEqual(im.mode, "RGBA")
            self.assertEqual(upscale_images([Image.new("RGBA", (2, 2))], 8)[0].size, (16, 16))


if __name__ == "__main__":
    unittest.main()
