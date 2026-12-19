import csv
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

SCRIPT = Path(__file__).resolve().parents[1] / "export_equipment_pngs.py"


def make_dat(sets=None, payload=None, palette=None):
    """Build a small DAT with independently configurable YPF image sets."""
    p = struct.pack
    if payload is None:
        payload = p("<H", 0xf800) * 4 + p("<H", 0x001f) * 4
    if sets is None:
        frames = [dict(flags=12, base=(0, 8)), dict(flags=12, base=(8, 8))]
        sets = [(frames, [[(0, 100), (1, 100)], [], [(1, 100)]])]
    meta = b""
    for frames, actions in sets:
        meta += p("<IH", 0, len(frames))
        for frame in frames:
            w, h = frame.get("size", (2, 2))
            flags = frame["flags"]
            meta += p("<hhhhI", 0, 0, h, w, flags)
            if not flags & 8:
                offset, size = frame["alpha"]
                meta += p("<II", size, offset)
            if flags & 4:
                meta += p("<II", *frame["base"])
            meta += p("<I", 0)
        meta += p("<H", len(actions))
        for action in actions:
            meta += p("<I", 0) + bytes(12) + p("<H", len(action))
            for frame, duration in action:
                meta += p("<HII", frame, duration, 1) + bytes(4)
        meta += p("<HH", 0, 0)
    ypf = p("<HHHII", 0, 2, 2, 16, int(palette is not None))
    if palette is not None:
        ypf += p("<256H", *palette)
    ypf += p("<IH", len(ypf) + 6 + len(meta), len(sets)) + meta + payload
    return p("<HHI", 2, 0, 44) + b"w001.ypf".ljust(32, b"\0") + p("<I", 44 + len(ypf)) + ypf


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.input = self.root / "Human"
        self.input.mkdir()
        self.dat = self.input / "w001.dat"
        self.dat.write_bytes(make_dat())
        self.output = self.root / "out"

    def tearDown(self):
        self.temp.cleanup()

    def run_export(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), str(self.input), str(self.output), *args],
                              capture_output=True, text=True, encoding="utf-8")

    def report(self):
        return json.loads((self.output / "run_manifest.json").read_text(encoding="utf-8"))

    def manifest(self):
        folder = next(p for p in self.output.iterdir() if p.is_dir())
        return folder, json.loads((folder / "manifest.json").read_text(encoding="utf-8"))

    def test_all_frames_and_sheets(self):
        original = self.dat.read_bytes()
        r = self.run_export("--per-page", "1")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        folder, m = self.manifest()
        self.assertEqual([a["action"] for a in m["actions"]], [0, 2])
        self.assertEqual(m["actions"][0]["frames"][1], {"frame_id": 1, "duration": 100})
        with Image.open(folder / "action_000/frame_000.png") as im:
            self.assertEqual(im.getpixel((0, 0)), (255, 0, 0, 255))
        with Image.open(folder / "action_000/frame_001.png") as im:
            self.assertEqual(im.getpixel((0, 0)), (0, 0, 255, 255))
        self.assertTrue((folder / "sheet_002.png").is_file())
        self.assertEqual(self.dat.read_bytes(), original)

    def test_late_corruption_in_both_modes(self):
        frames = [dict(flags=12, base=(0, 8)), dict(flags=12, base=(9999, 8))]
        self.dat.write_bytes(make_dat([(frames, [[(0, 1), (1, 1)]])]))
        for mode in ([], ["--sheets-only"]):
            with self.subTest(mode=mode):
                self.output = self.root / ("sheets" if mode else "full")
                r = self.run_export(*mode)
                self.assertEqual(r.returncode, 1, r.stderr)
                folder, m = self.manifest()
                self.assertFalse(m["all_referenced_frames_validated"])
                self.assertEqual(m["actions"][0]["status"], "error")
                self.assertTrue((folder / "sheet_001.png").exists())
                self.assertFalse((folder / "action_000").exists())
                self.assertFalse(list(folder.glob("*.tmp")))

    def test_multiple_sets_and_different_timelines(self):
        frame = [dict(flags=12, base=(0, 8))]
        self.dat.write_bytes(make_dat([(frame, [[(0, 10)]]),
                                      (frame, [[(0, 20)], [(0, 30)]])]))
        r = self.run_export("--sheets-only")
        self.assertEqual(r.returncode, 1, r.stderr)
        _, m = self.manifest()
        self.assertEqual(len(m["image_sets"]), 2)
        self.assertEqual([a["action"] for a in m["actions"]], [0, 1])
        self.assertEqual([a["status"] for a in m["actions"]], ["partial", "partial"])
        self.assertEqual(m["image_sets"][1]["action_count"], 2)

    def test_alpha_palette_and_colorless_layer(self):
        # Row table offset 0, one opaque RLE pixel and one transparent pixel.
        alpha = struct.pack("<I", 0) + bytes([0xf8, 1, 0, 1])
        palette = [0] * 256
        palette[1] = 0xf800
        frames = [dict(flags=4, size=(2, 1), alpha=(0, len(alpha)), base=(len(alpha), 1)),
                  dict(flags=0, size=(2, 1), alpha=(0, len(alpha)))]
        self.dat.write_bytes(make_dat([(frames, [[(0, 1)], [(1, 1)]])], alpha + bytes([1]), palette))
        r = self.run_export()
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        folder, m = self.manifest()
        with Image.open(folder / "action_000/frame_000.png") as im:
            self.assertEqual(im.getpixel((0, 0)), (255, 0, 0, 248))
            self.assertEqual(im.getpixel((1, 0))[3], 0)
        self.assertEqual(m["actions"][1]["status"], "empty")
        self.assertEqual(m["nonempty_actions"], 1)

    def test_empty_image_set_with_action_metadata(self):
        frame = [dict(flags=12, base=(0, 8))]
        self.dat.write_bytes(make_dat([(frame, [[(0, 10)]]), ([], [[(0, 10)]])]))
        r = self.run_export("--sheets-only")
        self.assertEqual(r.returncode, 0, r.stderr)
        _, m = self.manifest()
        self.assertFalse(m["image_sets"][1]["has_frames"])
        self.assertTrue(m["all_referenced_frames_validated"])

    def test_item_db_evidence_transparent_and_names_on_error(self):
        (self.input / "mb001.dat").write_bytes(b"bad")
        (self.input / "wb001.dat").write_bytes(make_dat())
        db = self.root / "ItemDB.txt"
        db.write_text("//MetaKey,Name,EquipPart,EquipTile,AllowedUserType,HeadUsesHair\n"
                      "body,=Body,2,1,0,0\nhair,透明帽,17,0,0,1\n", encoding="utf-8-sig")
        r = self.run_export("--item-db", str(db), "--sheets-only")
        self.assertEqual(r.returncode, 1, r.stderr)
        with (self.output / "items_index.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 3)
        self.assertEqual({x["sex"] for x in rows if x["MetaKey"] == "body"}, {"1", "2"})
        self.assertTrue(all(x["mapping_evidence"] for x in rows))
        self.assertEqual(next(x for x in rows if x["MetaKey"] == "hair")["status"], "no_dat")
        failed = next(x for x in rows if x["dat_candidate"] == "mb001.dat")
        self.assertEqual(failed["Name"], "'=Body")
        self.assertTrue(failed["output"])
        with (self.output / "index.csv").open(encoding="utf-8-sig", newline="") as f:
            self.assertEqual(next(x for x in csv.DictReader(f) if x["file"] == "mb001.dat")["MetaKey"], "body")

    def test_missing_catalog_and_skipped_input(self):
        (self.input / "unrelated.dat").write_bytes(make_dat())
        catalog = self.root / "catalog.csv"
        catalog.write_text("dat_candidate,Name,inventory_status\nw001.dat,Sword,inventory_present\n"
                           "missing.dat,Missing,not_in_inventory\nexpected.dat,Expected,inventory_present\n",
                           encoding="utf-8")
        r = self.run_export("--catalog", str(catalog), "--sheets-only")
        self.assertEqual(r.returncode, 0, r.stderr)
        report = self.report()
        self.assertEqual(report["expected_missing_from_input"], ["expected.dat"])
        self.assertEqual(report["skipped_count"], 1)
        self.output = self.root / "strict"
        self.assertEqual(self.run_export("--catalog", str(catalog), "--strict-catalog").returncode, 1)
        self.output = self.root / "single"
        self.input = self.dat
        self.assertEqual(self.run_export("--catalog", str(catalog), "--strict-catalog").returncode, 0)

    def test_reference_hyphen_padding_and_cycle(self):
        def ref(name):
            return struct.pack("<III", 1, 40, len(name)) + bytes(8) + name.encode("utf-16-le").ljust(20, b"\0")
        (self.input / "wb-107.dat").write_bytes(make_dat())
        (self.input / "alias.dat").write_bytes(ref("wb-107.dat"))
        r = self.run_export("--sheets-only")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.output = self.root / "cycle"
        (self.input / "alias.dat").write_bytes(ref("alias.dat"))
        self.assertEqual(self.run_export("--sheets-only").returncode, 1)
        self.assertIn("Circular", str(self.report()))
        self.output = self.root / "padding"
        bad = bytearray(ref("a.dat"))
        bad[-1] = 1
        (self.input / "alias.dat").write_bytes(bad)
        self.assertEqual(self.run_export("--sheets-only").returncode, 1)
        self.assertIn("padding", str(self.report()))

    def test_path_budget_git_guard_and_reserved_names(self):
        repo = self.root / "repo"
        (repo / ".git").mkdir(parents=True)
        (repo / ".git/HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        self.output = repo / "unsafe"
        self.assertNotEqual(self.run_export().returncode, 0)
        self.assertFalse(self.output.exists())
        self.output = repo / "local_data"
        catalog = self.root / "catalog.csv"
        catalog.write_text("dat_candidate,Name,MetaKey\nw001.dat," + "長" * 100 + ",key\n", encoding="utf-8")
        self.assertEqual(self.run_export("--catalog", str(catalog), "--sheets-only").returncode, 0)
        folder, _ = self.manifest()
        self.assertLessEqual(len(str(folder / "action_65535/frame_65535.png").encode("utf-16-le")) // 2, 240)
        sys.path.insert(0, str(SCRIPT.parent))
        from export_equipment_pngs import safe_component
        self.assertEqual(safe_component("CON.dat"), "_CON.dat")
        self.assertEqual(safe_component("a:b"), "a_b")

    def test_existing_output_preserved(self):
        self.output.mkdir()
        marker = self.output / "keep.txt"
        marker.write_text("keep", encoding="utf-8")
        self.assertNotEqual(self.run_export().returncode, 0)
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main()
