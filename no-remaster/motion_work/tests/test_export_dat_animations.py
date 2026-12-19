import json
import importlib.util
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image
from test_export_equipment_pngs import make_dat

SCRIPT = Path(__file__).resolve().parents[1] / "export_dat_animations.py"


def archive(name, data):
    start = 4 + 2 * 36
    return (struct.pack("<HHI", 2, 0, start) + name.encode().ljust(32, b"\0")
            + bytes(36) + data)


class AnimationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.dat = self.root / "w001.dat"
        self.dat.write_bytes(make_dat())

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, source, output, *args):
        return subprocess.run([sys.executable, str(SCRIPT), str(source), str(self.root / output), *args],
                              capture_output=True, text=True, encoding="utf-8")

    def test_motion_both_formats_and_timing(self):
        r = self.run_cli(self.dat, "out", "--action", "0", "--format", "both")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        png = next((self.root / "out").rglob("action_000.png"))
        with Image.open(png) as im:
            self.assertEqual(im.n_frames, 2)
            self.assertEqual(im.info["duration"], 100)
        self.assertTrue(png.with_suffix(".gif").is_file())
        m = json.loads((self.root / "out/run_manifest.json").read_text(encoding="utf-8"))
        self.assertTrue(m["finished"])
        self.assertEqual(m["files"][0]["entries"][0]["sets"][0]["actions"][0]["frames"][1]["frame_id"], 1)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg unavailable")
    def test_mp4_encodes_playable_video(self):
        sys.path.insert(0, str(SCRIPT.parent))
        from export_dat_animations import save_video
        target = self.root / "test.mp4"
        frames = [Image.new("RGBA", (3, 5), color) for color in ("red", "blue")]
        save_video(frames, [100, 120], target)
        self.assertGreater(target.stat().st_size, 100)
        self.assertIn(b"ftyp", target.read_bytes()[:32])
        if shutil.which("ffprobe"):
            result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,duration",
                                     "-of", "json", str(target)], capture_output=True, text=True, check=True)
            stream = json.loads(result.stdout)["streams"][0]
            self.assertEqual(stream["codec_name"], "h264")
            self.assertAlmostEqual(float(stream["duration"]), 0.22, delta=0.01)

    def test_inventory_does_not_decode_and_corruption_is_reported(self):
        frames = [dict(flags=12, base=(0, 8)), dict(flags=12, base=(99999, 8))]
        self.dat.write_bytes(make_dat([(frames, [[(0, 100), (1, 100)]])]))
        self.assertEqual(self.run_cli(self.dat, "inventory", "--inventory").returncode, 0)
        r = self.run_cli(self.dat, "broken")
        self.assertEqual(r.returncode, 1)
        self.assertFalse(list((self.root / "broken").rglob("*.png")))

    def test_effect_bank_and_graph(self):
        ypf = make_dat()[44:]
        bank = archive("effect00.ypf", ypf)
        zpath = self.root / "EffectDAT.zip"
        with zipfile.ZipFile(zpath, "w") as z:
            z.writestr("Effect0.dat", bank)
        r = self.run_cli(zpath, "bank", "--visual-id", "0", "--action", "0")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(list((self.root / "bank").rglob("visual_00000/action_000.png")))
        graph = self.root / "graphs.json"
        graph.write_text(json.dumps({"101": {"elements": [
            {"index": 0, "type": 2, "data_id": 0},
            {"index": 1, "type": 2, "data_id": 0}
        ]}}))
        r = self.run_cli(zpath, "graph", "--graphs", str(graph), "--effect-id", "101", "--format", "both")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue((self.root / "graph/effect_00101/preview.png").is_file())

    def test_graph_from_unpacked_directory_and_single_bank(self):
        sys.path.insert(0, str(SCRIPT.parent))
        from export_dat_animations import export_graphs
        folder = self.root / "EffectDAT"
        folder.mkdir()
        bank = folder / "Effect0.dat"
        bank.write_bytes(archive("effect00.ypf", make_dat()[44:]))
        graph = self.root / "graphs.json"
        graph.write_text(json.dumps({"101": {"elements": [{"index": 0, "type": 2, "data_id": 0}]}}))
        zipped = self.root / "EffectDAT.zip"
        with zipfile.ZipFile(zipped, "w") as z:
            z.write(bank, bank.name)
        outputs = []
        for i, source in enumerate((folder, bank, zipped)):
            out = self.root / ("graph" + str(i))
            result = export_graphs(source, graph, [101], out, {"apng"}, False, 100)
            self.assertEqual(result["effects"][0]["status"], "preview")
            self.assertIn("0", result["bank_sha256"])
            with Image.open(out / "effect_00101/preview.png") as image:
                outputs.append([image.seek(n) or image.convert("RGBA").tobytes() for n in range(image.n_frames)])
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0], outputs[2])
        self.assertEqual(self.run_cli(folder, "graph_cli", "--graphs", str(graph), "--effect-id", "101").returncode, 0)

    def test_independent_sets_and_missing_layer(self):
        frame = [dict(flags=12, base=(0, 8))]
        self.dat.write_bytes(make_dat([(frame, [[(0, 100)]]), (frame, [[], [(0, 100)]])]))
        self.assertEqual(self.run_cli(self.dat, "layers").returncode, 1)
        r = self.run_cli(self.dat, "sets", "--layout", "sets")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(list((self.root / "sets").rglob("set_001/action_001.png")))

    def test_reference_and_missing_visual(self):
        alias = self.root / "alias.dat"
        alias.write_bytes(struct.pack("<III", 1, 40, 8) + bytes(8)
                          + "w001.dat".encode("utf-16-le") + bytes(4))
        self.assertEqual(self.run_cli(alias, "alias_out", "--action", "0").returncode, 0)
        zpath = self.root / "EffectDAT.zip"
        with zipfile.ZipFile(zpath, "w") as z:
            z.writestr("Effect0.dat", archive("effect00.ypf", make_dat()[44:]))
        self.assertEqual(self.run_cli(zpath, "missing", "--visual-id", "999").returncode, 1)

    def test_git_guard_and_existing_output(self):
        repo = self.root / "repo"
        (repo / ".git").mkdir(parents=True)
        (repo / ".git/HEAD").write_text("ref: refs/heads/main")
        self.assertNotEqual(self.run_cli(self.dat, "repo/out").returncode, 0)
        self.assertFalse((repo / "out").exists())
        out = self.root / "existing"
        out.mkdir()
        (out / "keep").write_text("keep")
        self.assertNotEqual(self.run_cli(self.dat, "existing").returncode, 0)
        self.assertEqual((out / "keep").read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main()
