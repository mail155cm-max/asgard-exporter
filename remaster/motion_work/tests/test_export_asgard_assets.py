import io
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image
from test_export_equipment_pngs import make_dat
from test_export_dat_animations import archive

SCRIPT = Path(__file__).resolve().parents[1] / "export_asgard_assets.py"


class UnifiedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, source, output, *args):
        return subprocess.run([sys.executable, str(SCRIPT), str(source), str(self.root / output), *args],
                              capture_output=True, text=True, encoding="utf-8")

    def report(self, output):
        return json.loads((self.root / output / "run_manifest.json").read_text(encoding="utf-8"))

    def test_equipment_static_by_default(self):
        source = self.root / "w001.dat"
        source.write_bytes(make_dat())
        r = self.run_cli(source, "static")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.report("static")["files"][0]["kind"], "static")
        self.assertEqual(len(list((self.root / "static").rglob("*.png"))), 2)
        self.assertFalse(list((self.root / "static").rglob("*.gif")))
        self.assertEqual(source.read_bytes(), make_dat())

    def test_motion_auto_and_override(self):
        source = self.root / "mb000.dat"
        source.write_bytes(make_dat())
        r = self.run_cli(source, "motion", "--format", "both", "--action", "0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.report("motion")["files"][0]["kind"], "motion")
        self.assertTrue(list((self.root / "motion").rglob("*.gif")))
        self.assertEqual(self.run_cli(source, "forced", "--kind", "static").returncode, 0)
        self.assertEqual(self.report("forced")["files"][0]["kind"], "static")

    def test_effect_auto(self):
        source = self.root / "EffectDAT.zip"
        with zipfile.ZipFile(source, "w") as z:
            z.writestr("Effect0.dat", archive("effect00.ypf", make_dat()[44:]))
        r = self.run_cli(source, "effect", "--visual-id", "0", "--action", "0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.report("effect")["files"][0]["kind"], "effect")
        self.assertTrue(list((self.root / "effect").rglob("visual_00000/action_000.png")))

    def test_bitmap_and_unknown_format(self):
        image = io.BytesIO()
        Image.new("RGB", (2, 2), "red").save(image, format="BMP")
        source = self.root / "Icon.dat"
        source.write_bytes(archive("icon.bmp", image.getvalue()))
        r = self.run_cli(source, "icons")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(list((self.root / "icons").rglob("image.png")))
        source.write_bytes(b"unknown")
        self.assertEqual(self.run_cli(source, "bad").returncode, 1)
        self.assertTrue(self.report("bad")["files"][0]["errors"])

    def test_alpha_only_layer_is_preserved_as_mask(self):
        alpha = struct.pack("<I", 0) + bytes([0xf8, 1, 0, 1])
        frames = [dict(flags=0, size=(2, 1), alpha=(0, len(alpha)))]
        source = self.root / "mask.dat"
        source.write_bytes(make_dat([(frames, [])], alpha))
        r = self.run_cli(source, "default_mask")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(list((self.root / "default_mask").rglob("*.png")))
        entry = self.report("default_mask")["files"][0]["entries"][0]
        self.assertEqual(entry["alpha_masks_skipped"], 1)
        r = self.run_cli(source, "mask", "--include-masks")
        self.assertEqual(r.returncode, 0, r.stderr)
        mask = next((self.root / "mask").rglob("mask_000/frame_000.png"))
        with Image.open(mask) as im:
            self.assertEqual(im.mode, "L")
            self.assertEqual(im.tobytes(), bytes([248, 0]))
        entry = self.report("mask")["files"][0]["entries"][0]
        self.assertEqual(entry["images"][0]["kind"], "alpha_mask")

    def test_color_alpha_preserved_when_masks_are_skipped(self):
        alpha = struct.pack("<I", 0) + bytes([0xf8, 1, 0, 1])
        frames = [dict(flags=4, size=(2, 1), alpha=(0, len(alpha)), base=(len(alpha), 2)),
                  dict(flags=0, size=(2, 1), alpha=(0, len(alpha)))]
        source = self.root / "color.dat"
        source.write_bytes(make_dat([(frames, [])], alpha + struct.pack("<H", 0xf800)))
        r = self.run_cli(source, "color", "--flat")
        self.assertEqual(r.returncode, 0, r.stderr)
        pngs = list((self.root / "color").glob("*.png"))
        self.assertEqual(len(pngs), 1)
        with Image.open(pngs[0]) as image:
            self.assertEqual(image.getpixel((0, 0)), (255, 0, 0, 248))
            self.assertEqual(image.getpixel((1, 0))[3], 0)

    def test_monster_layers_and_duplicate_upload_name(self):
        frame = [dict(flags=12, base=(0, 8))]
        data = make_dat([(frame, [[(0, 100)]]), (frame, [[(0, 100)]])])
        monster = self.root / "Monster00.dat"
        monster.write_bytes(data)
        r = self.run_cli(monster, "monster")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(list((self.root / "monster").rglob("layers/action_000.png")))
        equipment = self.root / "w001(1).dat"
        equipment.write_bytes(data)
        self.assertEqual(self.run_cli(equipment, "equipment").returncode, 0)
        self.assertTrue(list((self.root / "equipment").rglob("layers/frame_000.png")))

    def test_bink_video_is_reported(self):
        source = self.root / "Video.dat"
        source.write_bytes(archive("intro.bik", b"BIKi" + bytes(20)))
        r = self.run_cli(source, "video")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Bink", self.report("video")["files"][0]["errors"][0]["error"])

    def test_manifest_output_exists_for_empty_and_unsupported_inputs(self):
        empty = self.root / "empty.dat"
        empty.write_bytes(archive("empty.tbl", b"no images"))
        self.assertEqual(self.run_cli(empty, "empty_out").returncode, 1)
        video = self.root / "Video.dat"
        video.write_bytes(archive("intro.bik", b"BIKi" + bytes(20)))
        self.assertEqual(self.run_cli(video, "video_out").returncode, 1)
        for output in ("empty_out", "video_out"):
            row = self.report(output)["files"][0]
            self.assertTrue((self.root / output / row["output"]).is_dir())
            self.assertTrue(row["errors"])

    def test_flat_effect_animation_and_sequence_preview(self):
        source = self.root / "Effect8.dat"
        ypf = make_dat(sets=[([dict(flags=12, base=(0, 8)), dict(flags=12, base=(8, 8))],
                              [[(0, 100)], [(1, 120)]])])[44:]
        source.write_bytes(archive("effect08.ypf", ypf))
        r = self.run_cli(source, "flat_effect", "--flat", "--format", "both", "--sequence-preview")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        root = self.root / "flat_effect"
        self.assertFalse(any(p.is_dir() for p in root.iterdir()))
        entry = self.report("flat_effect")["files"][0]["entries"][0]["sets"][0]
        self.assertEqual(entry["visual_id"], 8000)
        self.assertEqual(entry["sequence_preview"]["actions"], [0, 1])
        preview = root / (entry["sequence_preview"]["stem"] + ".gif")
        with Image.open(preview) as im:
            self.assertEqual(im.n_frames, 2)
        for action in entry["actions"]:
            self.assertFalse(action["animated_source"])
            self.assertTrue(all((root / name).is_file() for name in action["files"]))

    def test_icon_selection_and_pixel_scale(self):
        source = self.root / "Icon.dat"
        source.write_bytes(archive("pitem.ko.ypf", make_dat()[44:]))
        r = self.run_cli(source, "pitem", "--flat", "--icon-set", "pitem", "--scale", "4")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        png = next((self.root / "pitem").glob("*.png"))
        with Image.open(png) as image:
            self.assertEqual(image.size, (8, 8))
            self.assertEqual(image.getpixel((0, 0)), image.getpixel((3, 3)))
        self.assertEqual(self.report("pitem")["scale"], 4)
        self.assertEqual(self.run_cli(source, "missing", "--icon-set", "item").returncode, 1)

    def test_icon_filter_does_not_block_motion_or_mixed_folder(self):
        source = self.root / "Monster00.dat"
        source.write_bytes(make_dat())
        r = self.run_cli(source, "motion_filter", "--icon-set", "pitem", "--action", "0")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        row = self.report("motion_filter")["files"][0]
        self.assertEqual(row["icon_set"], "all")
        self.assertTrue(row["warnings"])
        self.assertTrue(list((self.root / "motion_filter").rglob("action_000.png")))
        folder = self.root / "mixed"
        folder.mkdir()
        (folder / "Icon.dat").write_bytes(archive("pitem.ko.ypf", make_dat()[44:]))
        (folder / "w001.dat").write_bytes(make_dat())
        r = self.run_cli(folder, "mixed_out", "--icon-set", "pitem", "--flat")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        rows = self.report("mixed_out")["files"]
        self.assertEqual([x["icon_set"] for x in rows], ["pitem", "all"])

    def test_launcher_scopes_icon_filter(self):
        launcher_dir = SCRIPT.parent if (SCRIPT.parent / "launcher.py").exists() else SCRIPT.parent.parent
        sys.path.insert(0, str(launcher_dir))
        from launcher import build_command
        self.assertNotIn("--icon-set", build_command(self.root / "Effect0.dat", self.root / "out", icon_set="pitem"))
        self.assertIn("--icon-set", build_command(self.root / "Icon.dat", self.root / "out", icon_set="pitem"))

    def test_scaled_apng_preserves_alpha_and_timing(self):
        source = self.root / "Effect8.dat"
        source.write_bytes(archive("effect08.ypf", make_dat()[44:]))
        r = self.run_cli(source, "scaled", "--flat", "--scale", "4", "--format", "apng", "--action", "0")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        with Image.open(next((self.root / "scaled").glob("*.png"))) as image:
            self.assertEqual(image.size, (8, 8))
            self.assertEqual(image.n_frames, 2)
            self.assertEqual(image.info["duration"], 100)
            self.assertEqual(image.mode, "RGBA")

    def test_flat_static_multiple_inputs_and_manifest(self):
        inputs = self.root / "inputs"
        inputs.mkdir()
        for name in ("w001.dat", "w002.dat"):
            (inputs / name).write_bytes(make_dat())
        r = self.run_cli(inputs, "flat", "--flat")
        self.assertEqual(r.returncode, 0, r.stderr)
        root = self.root / "flat"
        rows = self.report("flat")["files"]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row["output"] == "." for row in rows))
        names = [image["file"] for row in rows for entry in row["entries"] for image in entry["images"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(Path(name).name == name and (root / name).is_file() for name in names))
        self.assertFalse(any(p.is_dir() for p in root.iterdir()))

    def test_reference_and_output_protection(self):
        (self.root / "w001.dat").write_bytes(make_dat())
        alias = self.root / "w002.dat"
        alias.write_bytes(struct.pack("<III", 1, 40, 8) + bytes(8)
                          + "w001.dat".encode("utf-16-le") + bytes(4))
        self.assertEqual(self.run_cli(alias, "alias").returncode, 0)
        self.assertEqual(self.report("alias")["files"][0]["resolved_source"], "w001.dat")
        (self.root / "alias/keep").write_text("keep")
        self.assertNotEqual(self.run_cli(alias, "alias").returncode, 0)


if __name__ == "__main__":
    unittest.main()
