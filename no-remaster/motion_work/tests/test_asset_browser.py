import json
import shutil
import subprocess
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asset_browser import (discover, directory, monster_entries, item_entries, effect_banks,
    effect_ids, visual_ids, available_actions, preview_motion, preview_item, save_selection, reference_tint,
    database_sources, read_table, search_key, preferred_action)
from test_export_equipment_pngs import make_dat
from test_item_icons import archive


class BrowserTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_monster_names_actions_preview_and_save(self):
        mob = self.root / "Monster00.dat"
        mob.write_bytes(archive([("M_00_0_test.ypf", make_dat()[44:])]))
        db = self.root / "MobDB.txt"
        db.write_text("//MobKey,Name,GraphicID,ColorR,ColorG,ColorB\nmob_test,スライム,16384,255,0,255\n", encoding="utf-8")
        self.assertEqual(discover(self.root)["monsters"], [mob])
        self.assertEqual(len(directory(mob)), 1)
        entry = monster_entries([mob], db)[0]
        self.assertIn("スライム", entry.label)
        self.assertIn(0, available_actions(entry))
        frames, times = preview_motion(entry, 0)
        self.assertEqual(len(frames), 2)
        out = self.root / "out.png"
        save_selection(frames, times, out)
        with Image.open(out) as im:
            self.assertEqual(im.n_frames, 2)
        self.assertEqual(reference_tint(frames, (128, 255, 255))[0].getchannel("A").tobytes(),
                         frames[0].getchannel("A").tobytes())

    def test_item_and_effect_bank_discovery(self):
        icon = self.root / "Icon.dat"
        icon.write_bytes(archive([("pitem.ko.ypf", make_dat()[44:])]))
        db = self.root / "ItemDB.txt"
        db.write_text("//MetaKey,Name,IconTile,ColorR,ColorG,ColorB\nkey,剣,32768,255,0,255\n", encoding="utf-8")
        item = item_entries(icon, db)[0]
        self.assertEqual(item.index, 0)
        self.assertEqual(len(preview_item(item)[0]), 1)
        bank = self.root / "Effect0.dat"
        bank.write_bytes(archive([("effect00.ypf", make_dat()[44:]), ("Effect00001.eff", b"x")]))
        zpath = self.root / "EffectDAT.zip"
        with zipfile.ZipFile(zpath, "w") as z:
            z.write(bank, bank.name)
        banks = effect_banks([zpath])
        self.assertEqual(len(banks), 1)
        self.assertEqual(effect_ids([zpath]), [1])
        self.assertTrue(visual_ids(banks[0]))
        self.assertTrue(available_actions(banks[0], 0))

    def test_japanese_database_from_bifrost_zip_and_search(self):
        zpath = self.root / "Bifrost-0.3.3.zip"
        with zipfile.ZipFile(zpath, "w") as z:
            z.writestr("Bifrost/Server/Worlds/main/Data/definitions/monsters/MobDB.txt",
                       "//MobKey,Name,GraphicID\nmob_test,スライム,16384\n")
            z.writestr("Bifrost/Server/Worlds/main/Data/definitions/items/ItemDB.txt",
                       "//MetaKey,Name,IconTile,ColorR,ColorG,ColorB\nkey,剣,0,255,0,255\n")
        refs = database_sources(zpath)
        self.assertEqual(read_table(refs["mobdb"][0])[0]["Name"], "スライム")
        self.assertEqual(search_key("ｽﾗｲﾑ"), search_key("すらいむ"))
        self.assertEqual(preferred_action([32, 34, 35], "MOB"), 34)
        self.assertEqual(preferred_action([0, 1], "Visual ID"), 0)

    def test_explicit_png_and_animated_gif(self):
        frames = [Image.new("RGBA", (8, 8), c) for c in ("red", "blue")]
        png, gif = self.root / "out.png", self.root / "out.gif"
        save_selection(frames, [100, 120], png, fmt="png")
        save_selection(frames, [100, 120], gif, fmt="gif")
        with Image.open(png) as im:
            self.assertEqual(getattr(im, "n_frames", 1), 1)
        with Image.open(gif) as im:
            self.assertEqual(im.n_frames, 2)
            self.assertEqual(im.info["duration"], 100)
            im.seek(1)
            self.assertEqual(im.info["duration"], 120)
        with self.assertRaises(ValueError):
            save_selection(frames, [100, 120], png, fmt="gif")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe unavailable")
    def test_explicit_mp4(self):
        frames = [Image.new("RGBA", (8, 8), c) for c in ("red", "blue")]
        out = self.root / "out.mp4"
        save_selection(frames, [100, 120], out, fmt="mp4")
        info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,duration",
                               "-of", "json", str(out)], check=True, capture_output=True, text=True)
        stream = json.loads(info.stdout)["streams"][0]
        self.assertEqual(stream["codec_name"], "h264")
        self.assertAlmostEqual(float(stream["duration"]), .22, delta=.02)

    def test_invalid_folder(self):
        with self.assertRaises(ValueError):
            discover(self.root / "missing")
        with self.assertRaises(ValueError):
            directory(b"bad")


if __name__ == "__main__":
    unittest.main()
