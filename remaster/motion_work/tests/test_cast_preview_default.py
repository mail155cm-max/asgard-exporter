import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from skill_assets import skill_records, preview_cast_default


class CastPreviewDefaultTests(unittest.TestCase):
    def test_cast_time_and_server_application_delay_are_distinct(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            skills, visual = base / "SkillDB.txt", base / "SkillVisualDB.txt"
            skills.write_text("//SkillKey,Name,CastingTime\naTest,テスト,2000\naZero,即時,0\naMissing,不明,\naBad,範囲外,10001\naNegative,不正,-1\n", encoding="utf-8")
            visual.write_text("//SkillKey,EffectApplicationDelayMilliseconds\n"+ "".join(key+",1167\n" for key in ("aTest","aZero","aMissing","aBad","aNegative")), encoding="utf-8")
            records = {s.key:s for s in skill_records(skills,visual)}
            self.assertEqual(preview_cast_default(records["aTest"])[0],2000)
            self.assertIn("SkillDB.CastingTime",preview_cast_default(records["aZero"])[1])
            for key in ("aMissing","aBad","aNegative"):
                self.assertIsNone(records[key].casting_time_ms)
                self.assertEqual(preview_cast_default(records[key])[0],0)
                self.assertIn("仮",preview_cast_default(records[key])[1])
            self.assertEqual(records["aTest"].values["EffectApplicationDelayMilliseconds"],"1167")


if __name__ == "__main__":
    unittest.main()
