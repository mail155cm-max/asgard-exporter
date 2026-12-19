import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from export_dat_animations import soften_crystal_matte
from skill_browser_gui import SkillPanel


class CrystalAndCopyTests(unittest.TestCase):
    def test_dark_matte_removed_without_losing_bright_alpha(self):
        im = Image.new("RGBA", (4, 1))
        im.putdata([(0, 0, 0, 8), (8, 8, 8, 100), (28, 0, 0, 120), (30, 100, 240, 190)])
        out = soften_crystal_matte(im)
        self.assertEqual(out.getpixel((0, 0))[3], 0)
        self.assertEqual(out.getpixel((1, 0))[3], 0)
        self.assertTrue(0 < out.getpixel((2, 0))[3] < 120)
        self.assertEqual(out.getpixel((3, 0)), (30, 100, 240, 190))
        self.assertEqual(im.getpixel((0, 0))[3], 8)

    def test_copy_contains_spell_name_and_key(self):
        clipboard, status = [], []
        panel = SimpleNamespace(current=SimpleNamespace(name="クリスタルストーム", key="aCristalStorm"),
            root=SimpleNamespace(clipboard_clear=clipboard.clear, clipboard_append=clipboard.append),
            status=SimpleNamespace(set=status.append))
        self.assertEqual(SkillPanel.copy_name(panel), "break")
        self.assertEqual(clipboard, ["クリスタルストーム / aCristalStorm"])
