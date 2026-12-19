import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from human_scene import Track, motion_action, human_track, scene_tracks
from temp_actions import parse_temp, compare
from skill_assets import Skill, skill_sound_candidates, export_skill_set, human_entry
from test_export_equipment_pngs import make_dat
from test_browser_v14 import simple_eff
from test_item_icons import archive
from test_skill_browser import wav_bytes

def string(s):
    b = s.encode("cp932")
    assert len(b) < 128
    return bytes([len(b)]) + b

def temp_record(key, name, a, b):
    return string(key) + b"\0\x03\0" + string(name) + b"\0" + string(a) + b"\0" + string(b)

class SceneTests(unittest.TestCase):
    def test_temp_parser_and_numbering(self):
        fields = ["試験"] + ["0"] * 6 + ["4", "5", "6", "7"] + ["0"] * 148
        raw = zlib.compress(b"\0\1" + string("aTest") + b"\0" +
                            len(fields).to_bytes(2, "little") + b"\0".join(map(string, fields)))
        rows = parse_temp(raw)
        self.assertEqual(rows[0]["fields"][0], "試験")
        with tempfile.TemporaryDirectory() as d:
            db = Path(d)/"SkillVisualDB.txt"
            db.write_text("//SkillKey,CasterMotion,CasterEffect,AttackEffect,TargetEffect\naTest,4,5,6,7\n", encoding="utf-8")
            source = Path(d)/"temp1"
            source.write_bytes(raw)
            result = compare(source, db)
            self.assertEqual(result["matched_keys"], 1)
            self.assertEqual(result["all_four_equal_rows"], 1)
            import zipfile
            archive_path = Path(d)/"temps.zip"
            with zipfile.ZipFile(archive_path, "w") as z:
                z.writestr("temp/temp1", raw)
                z.writestr("temp/temp2", b"invalid")
            result = compare(archive_path, db)
            self.assertEqual((result["parsed_files"], result["failed_files"]), (1, 1))
        empty = zlib.compress(b"\0\1" + string("key") + b"\0\0")
        self.assertEqual(parse_temp(empty)[0]["fields"], [])
        for bad in (raw[:-2], raw + b"x", zlib.compress(b"\0\1"), b"invalid"):
            with self.assertRaises(ValueError):
                parse_temp(bad)

    def test_motion_and_head_composition(self):
        self.assertEqual(motion_action(4, 2), 34)
        with self.assertRaises(ValueError):
            motion_action(4, 8)
        with tempfile.TemporaryDirectory() as d:
            body, head = Path(d)/"mb000.dat", Path(d)/"mh000.dat"
            acts = [[] for _ in range(35)]
            acts[34] = [(0, 100), (1, 100)]
            frames = [dict(flags=12, base=(0,8)), dict(flags=12, base=(8,8))]
            body.write_bytes(make_dat([(frames, acts)]))
            head.write_bytes(make_dat([(frames, acts)], payload=b"\xe0\x07"*8))
            b = human_entry(body)
            h = human_entry(head)
            plain = human_track(b, None, 34)
            combined = human_track(b, h, 34)
            self.assertEqual(len(combined.frames), 2)
            self.assertNotEqual(plain.frames[0].tobytes(), combined.frames[0].tobytes())

    def test_scene_timing_and_flight(self):
        def track(color):
            return Track([Image.new("RGBA",(2,2),color)], [200], (0,0,2,2))
        frames, times = scene_tracks(track("red"), None, track("blue"), None,
            [("AttackEffect", track("green")), ("TargetEffect", track("yellow"))],
            100, 200, 10, True)
        self.assertEqual(sum(times), 1100)
        self.assertTrue(all(t > 0 for t in times))
        self.assertGreater(len(frames), 2)
        with self.assertRaises(ValueError):
            scene_tracks(track("red"), None, track("blue"), None, [], -1, 0)

    def test_embedded_sound_candidate_and_export(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            eff = root/"Effect0.dat"
            eff.write_bytes(archive([("Effect00001.eff", simple_eff()),
                                     ("Effect00002.eff", bytes.fromhex("0700000001000700003f00"))]))
            sound = root/"Sound0.dat"
            sound.write_bytes(archive([(str(i), wav_bytes()) for i in range(63)]))
            skill = Skill("aTest", "試験", {"AttackEffect": "1"})
            files = {"effects": [eff], "sounds": [sound]}
            self.assertEqual(skill_sound_candidates(skill, files), {62: ["AttackEffect"]})
            sound_only = Skill("aSound", "音声", {"TargetEffect": "2"})
            self.assertEqual(skill_sound_candidates(sound_only, files), {63: ["TargetEffect"]})
            output, records = export_skill_set(skill, files, None, root/"out", "PNG")
            self.assertTrue((output/"EffectSound_62.wav").exists())
            self.assertEqual(records[-1]["status"], "ok")
