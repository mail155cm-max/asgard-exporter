import csv
import struct
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from export_item_icons import compose_icon, export_icons, modulate_channel, read_items
from test_export_equipment_pngs import make_dat


def archive(entries):
    start = 4 + 36 * (len(entries) + 1)
    table, payload = b"", b""
    for name, data in entries:
        table += struct.pack("<I", start + len(payload)) + name.encode().ljust(32, b"\0")
        payload += data
    return struct.pack("<HH", len(entries) + 1, 0) + table + bytes(36) + payload


class ItemIconTests(unittest.TestCase):
    def test_rgb555_modulation_and_sentinel(self):
        self.assertEqual(modulate_channel(255, 0, 31), 0)
        self.assertEqual(modulate_channel(255, 255, 31), 255)
        base = Image.new("RGBA", (2, 2), (255, 128, 64, 248))
        frame = dict(left=0, top=0, right=2, bottom=2)
        self.assertIs(compose_icon(base, frame, b"", 0, frame, (255, 0, 255)), base)
        mask = struct.pack("<II", 0, 2) + bytes([0xf8, 2, 0xf8, 2])
        mf = dict(frame, flags=0, alpha=(0, len(mask)))
        image = compose_icon(base, frame, mask, 0, mf, (0, 255, 0))
        self.assertEqual(image.getpixel((0, 0)), (0, 132, 0, 248))
        self.assertEqual(base.getpixel((0, 0)), (255, 128, 64, 248))

    def test_named_views_high_bit_and_errors(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            icon, db, out = root/"Icon.dat", root/"ItemDB.txt", root/"out"
            icon.write_bytes(archive([("item.ko.ypf", make_dat()[44:]), ("pitem.ko.ypf", make_dat()[44:])]))
            db.write_text("//MetaKey,Name,IconTile,ColorR,ColorG,ColorB\nSword,剣,32768,255,0,255\nBad,壊れ,32770,255,0,255\n", encoding="utf-8-sig")
            result = export_icons(icon, db, out, ("equip", "inventory"), 1)
            self.assertEqual(result["errors"], 2)
            with (out/"index.csv").open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([r["index"] for r in rows], ["0", "0", "2", "2"])
            self.assertTrue((out/rows[0]["file"]).is_file())
            self.assertIn("剣", rows[0]["file"])
            with self.assertRaises(ValueError):
                export_icons(icon, db, out)

    def test_cp932_and_query(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"db.txt"
            p.write_bytes("//MetaKey,Name,IconTile,ColorR,ColorG,ColorB\nA,剣,0,255,0,255\n".encode("cp932"))
            self.assertEqual(read_items(p)[0]["Name"], "剣")


if __name__ == "__main__":
    unittest.main()
