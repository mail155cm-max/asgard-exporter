import hashlib
import json
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asset_browser import (Entry, available_actions, effect_definition, effect_graph_preview, export_mob_actions,
                           group_monsters, monster_entries, simple_effect_graph, variant_labels)
from test_export_equipment_pngs import make_dat
from test_item_icons import archive


def simple_eff(visual=12, duration=2400):
    visual_block = bytearray(1967)
    visual_block[:5] = bytes.fromhex("0101000100")
    struct.pack_into("<H", visual_block, 54, visual)
    struct.pack_into("<H", visual_block, 57, duration)
    return bytes.fromhex("090000000300000100020064") + visual_block + bytes.fromhex("0700003e00")


class BrowserV14Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_group_identical_payload_and_hide_korean_fallback(self):
        dat = self.root / "Monster00.dat"
        raw = make_dat()[44:]
        dat.write_bytes(archive([("M_00_0_한글.ypf", raw), ("M_00_1_한글.ypf", raw)]))
        db = self.root / "MobDB.txt"
        db.write_text("//MobKey,Name,GraphicID\na,スライム,16384\nb,青スライム,16384\n", encoding="utf-8")
        entries = monster_entries([dat], db)
        groups = group_monsters(entries)
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0].variants), 3)
        self.assertNotIn("한글", " ".join(variant_labels(groups[0])))
        self.assertIn("青スライム", " ".join(variant_labels(groups[0])))

    def test_only_drawable_actions_and_full_duration_export(self):
        frames = [dict(flags=12, base=(0, 8)), dict(flags=12, base=(8, 8))]
        actions = [[] for _ in range(39)]
        actions[37], actions[38] = [(0, 1200), (1, 1500)], [(1, 300)]
        dat = self.root / "Monster00.dat"
        dat.write_bytes(archive([("M_00_0.ypf", make_dat([(frames, actions)])[44:])]))
        entry = monster_entries([dat])[0]
        self.assertEqual(available_actions(entry), [37, 38])
        out, results = export_mob_actions(entry, self.root / "out", "GIF")
        self.assertEqual([r["status"] for r in results], ["ok", "ok"])
        self.assertEqual(results[0]["duration_ms"], 2700)
        self.assertTrue((out / "action_037.gif").is_file())
        self.assertEqual(json.loads((out / "actions.json").read_text(encoding="utf-8"))["mob_key"], entry.key)
        out2, _ = export_mob_actions(entry, self.root / "out", "PNG")
        self.assertNotEqual(out, out2)

    def test_effect_from_dat_zip_and_sound_only(self):
        dat = self.root / "Effect0.dat"
        dat.write_bytes(archive([("Effect00005.eff", bytes.fromhex("0700000001000700000500")),
                                 ("Effect00123.eff", simple_eff())]))
        zpath = self.root / "EffectDAT.zip"
        with zipfile.ZipFile(zpath, "w") as z:
            z.write(dat, dat.name)
        graph, reason = effect_definition([zpath], 123)
        self.assertFalse(reason)
        self.assertEqual(graph["elements"][1]["data_id"], 12)
        self.assertEqual(graph["elements"][1]["duration_ms"], 2400)
        graph, reason = effect_definition([dat], 5)
        self.assertIsNone(graph)
        self.assertIn("音声", reason)
        with self.assertRaises(ValueError):
            effect_definition([dat], 999)

    def test_effect_preview_with_in_memory_graph(self):
        dat = self.root / "Effect0.dat"
        dat.write_bytes(archive([("effect00.ypf", make_dat()[44:]),
                                 ("Effect00123.eff", simple_eff(0, 200))]))
        graph, _ = effect_definition([dat], 123)
        frames, durations = effect_graph_preview([dat], {"123": graph}, 123)
        self.assertEqual(len(frames), 2)
        self.assertEqual(sum(durations), 200)

    def test_effect_preview_preserves_long_visual_timeline(self):
        frames = [dict(flags=12, base=(0, 8)), dict(flags=12, base=(8, 8))]
        dat = self.root / "Effect0.dat"
        dat.write_bytes(archive([("effect00.ypf", make_dat([(frames, [[(0, 3500), (1, 3000)]])])[44:])]))
        graph = {"123": {"elements": [{"index": 0, "type": 2, "data_id": 0}]}}
        pictures, durations = effect_graph_preview([dat], graph, 123)
        self.assertEqual(len(pictures), 2)
        self.assertEqual(sum(durations), 6500)

    def test_reference_requires_matching_hash_and_rejects_unknown(self):
        dat = self.root / "Effect0.dat"
        raw = b"unrecognized graph"
        dat.write_bytes(archive([("Effect00456.eff", raw)]))
        record = {"456": {"sha256": hashlib.sha256(raw).hexdigest(), "graph": {"elements": []}}}
        with patch("asset_browser.reference_graphs", return_value=record):
            self.assertEqual(effect_definition([dat], 456)[0], {"elements": []})
            dat.write_bytes(archive([("Effect00456.eff", b"changed")]))
            self.assertIsNone(effect_definition([dat], 456)[0])
        self.assertIsNone(simple_effect_graph(simple_eff()[:-1]))


if __name__ == "__main__":
    unittest.main()
