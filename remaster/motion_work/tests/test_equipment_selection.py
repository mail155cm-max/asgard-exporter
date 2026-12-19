"""Equipment name candidates for body and head selectors."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from skill_assets import equipment_choices, equipment_index


class EquipmentSelectionTests(unittest.TestCase):
    def test_names_keys_and_sex_for_both_parts(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "ItemDB.txt"
            db.write_text(
                "//MetaKey,Name,EquipPart,EquipTile,AllowedUserType\n"
                "coat,青い服,2,12,1\n"
                "coat2,別の服,20,12,1\n"
                "hat,青い帽子,4,3,2\n"
                "hat2,飾り,17,3,0\n"
                "other,対象外,1,12,1\n"
                "bad,無効,2,0,1\n", encoding="utf-8")
            index = equipment_index(db)
            self.assertEqual(set(index["mb012.dat"]), {("青い服", "coat"), ("別の服", "coat2")})
            self.assertNotIn("wb012.dat", index)
            self.assertEqual(set(index["wh003.dat"]), {("青い帽子", "hat"), ("飾り", "hat2")})
            self.assertEqual(index["mh003.dat"], [("飾り", "hat2")])
            choices = equipment_choices([Path(folder)/"mb012.dat", Path(folder)/"mh000.dat"], index=index)
            self.assertTrue(any("ほか1件" in label for label in choices))
            self.assertTrue(any("標準Head" in label for label in choices))

    def test_duplicate_filename_paths_remain_selectable(self):
        paths = [Path("one/mb001.dat"), Path("two/mb001.dat")]
        choices = equipment_choices(paths, index={"mb001.dat": [("服", "coat")]})
        self.assertEqual(set(choices.values()), set(map(str, paths)))

    def test_no_database_keeps_unmapped_files(self):
        self.assertEqual(equipment_index(None), {})
        choices = equipment_choices(["wb123.dat"], index={})
        self.assertEqual(list(choices.values()), ["wb123.dat"])


if __name__ == "__main__":
    unittest.main()
