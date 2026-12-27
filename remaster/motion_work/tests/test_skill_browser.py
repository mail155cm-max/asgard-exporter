import io
import json
import sys
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asset_browser import (database_sources, discover, group_items, item_entries, monster_entries,
                           npc_entries, npc_graphic_ids, search_key)
from skill_assets import export_skill_set, human_entry, skill_records, sound_wave, visual_number
from test_export_equipment_pngs import make_dat
from test_item_icons import archive


def wav_bytes():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(bytes(100))
    return buffer.getvalue()


class SkillBrowserTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_npc_names_separate_from_mob_and_searchable(self):
        dat = self.root / "Monster00.dat"
        dat.write_bytes(archive([("M_00_0.ypf", make_dat()[44:])]))
        db = self.root / "NpcList.txt"
        db.write_text("//マップID,NPC名,グラフィックID,NpcKey,マップ名\n1,銀行員,16384,npc_bank,町\n2,倉庫番,16384,npc_store,町\n", encoding="utf-8")
        self.assertEqual(monster_entries([dat], npc_graphics=npc_graphic_ids(db)), [])
        npcs = npc_entries([dat], db)
        self.assertEqual([x.key for x in npcs], ["npc_bank", "npc_store"])
        self.assertIn("銀行員", npcs[0].label)

    def test_item_alias_group_retains_keys_and_colors(self):
        from asset_browser import Entry
        icon = self.root / "Icon.dat"
        entries = [Entry("剣", "sword", icon, index=4), Entry("長剣", "long_sword", icon, index=4, tint=(1,2,3))]
        groups = group_items(entries)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].variants[1].tint, (1,2,3))
        self.assertEqual(search_key(groups[0].variants[1].label), "長剣")

    def test_skill_database_sound_and_set_export(self):
        db = self.root / "SkillDB.txt"
        vis = self.root / "SkillVisualDB.txt"
        db.write_text("//SkillKey,Name\naTest,正拳\n", encoding="utf-8")
        vis.write_text("//SkillKey,CasterMotion,TargetSound,TargetEffect,EffectApplicationDelayMilliseconds\naTest,2,1,0,250\n", encoding="utf-8")
        sound = self.root / "Sound0.dat"
        sound.write_bytes(archive([("empty", b""), ("test.wav", wav_bytes())]))
        human = self.root / "mb000.dat"
        human.write_bytes(make_dat())
        skill = skill_records(db, vis)[0]
        self.assertEqual(visual_number(skill, "CasterMotion"), 2)
        self.assertEqual(sound_wave([sound], 1), wav_bytes())
        with self.assertRaises(ValueError):
            sound_wave([sound], 0)
        with self.assertRaises(ValueError):
            sound_wave([], 1)
        out, results = export_skill_set(skill, {"sounds": [sound]}, human_entry(human), self.root / "out", "PNG")
        self.assertEqual([r["status"] for r in results], ["ok", "ok"])
        self.assertTrue((out / "TargetSound_1.wav").exists())
        self.assertEqual(json.loads((out / "skill.json").read_text(encoding="utf-8"))["key"], "aTest")

    def test_windows_zip_members_keep_original_name_and_main_priority(self):
        archive_path = self.root / "Bifrost-0.3.9.zip"
        legacy = "Server/Worlds/aaa/Data/definitions/skills/SkillDB.txt"
        main = r"Server\Worlds\main\Data\definitions\skills\SkillDB.txt"
        visual = r"Server\Worlds\main\Data\definitions\skills\SkillVisualDB.txt"
        with zipfile.ZipFile(archive_path, "w") as z:
            z.writestr(legacy, "//SkillKey,Name\naWrong,wrong\n")
            # ZipInfo normally normalizes os.sep on Windows while creating an entry.
            # Explicitly preserve the on-disk backslash name to exercise the format.
            for member, text in ((main, "//SkillKey,Name\naTest,正拳\n"),
                                 (visual, "//SkillKey,CasterMotion\naTest,50\n"),
                                 (r"Server\Worlds\main\Data\legacy\SkillDB.txt", "ignored")):
                info = zipfile.ZipInfo(member)
                info.filename = member
                z.writestr(info, text)
        # When reading ZIPs Windows Python may expose slash-normalized names;
        # DatabaseMember must use the exact name accepted by that ZipFile.
        with zipfile.ZipFile(archive_path) as z:
            stored = {info.orig_filename: info.filename for info in z.infolist()}
        self.assertIn(main, stored)
        self.assertIn(visual, stored)
        sources = database_sources(archive_path)
        self.assertEqual([x.member for x in sources["skilldb"]], [stored[main], legacy])
        self.assertEqual(sources["skillvisual"][0].member, stored[visual])
        skill = skill_records(sources["skilldb"][0], sources["skillvisual"][0])[0]
        self.assertEqual(skill.key, "aTest")
        self.assertEqual(visual_number(skill, "CasterMotion"), 50)
        discovered = discover(self.root)
        self.assertIn(sources["skillvisual"][0], discovered["skillvisual"])

    def test_bifrost_zip_discovery(self):
        archive_path = self.root / "Bifrost.zip"
        with zipfile.ZipFile(archive_path, "w") as z:
            for name in ("NpcList.txt", "SkillDB.txt", "SkillVisualDB.txt"):
                z.writestr("Bifrost/Server/Data/definitions/" + name, "test")
        sources = database_sources(archive_path)
        self.assertEqual(len(sources["npcdb"]), 1)
        self.assertEqual(len(sources["skillvisual"]), 1)
        self.assertIn("humans", discover(self.root))


if __name__ == "__main__":
    unittest.main()
