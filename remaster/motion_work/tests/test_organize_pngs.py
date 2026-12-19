import csv
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from organize_pngs import organize


class OrganizeTests(unittest.TestCase):
    def test_flat_copy_and_sheets_preserve_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            for folder in ("a", "b"):
                (src / folder).mkdir(parents=True)
                Image.new("RGBA", (8, 8), (255, 0, 0, 128)).save(src / folder / "frame.png")
            output, count, failed = organize(src, root / "out")
            self.assertEqual((count, failed), (2, 0))
            self.assertEqual((output / "000001.png").read_bytes(), (src / "a/frame.png").read_bytes())
            self.assertTrue((output / "sheets/sheet_001.png").exists())
            with (output / "index.csv").open(encoding="utf-8-sig") as f:
                self.assertEqual(len(list(csv.DictReader(f))), 2)
            with self.assertRaises(ValueError):
                organize(src, src / "nested")
            with self.assertRaises(FileExistsError):
                organize(src, output)

    def test_sheet_boundary_and_invalid_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir()
            image = Image.new("RGBA", (1, 1), "red")
            for i in range(193):
                image.save(src / f"{i:03d}.png")
            (src / "bad.png").write_bytes(b"invalid")
            output, count, failed = organize(src, root / "out")
            self.assertEqual((count, failed), (193, 1))
            self.assertTrue((output / "sheets/sheet_002.png").exists())


if __name__ == "__main__":
    unittest.main()
