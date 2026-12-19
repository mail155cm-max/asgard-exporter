import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app_settings import load_settings, save_settings, validate_folders


class SettingsTests(unittest.TestCase):
    def test_folder_setup_and_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            a, b = root / "Asgard", root / "Bifrost"
            a.mkdir()
            b.mkdir()
            config = validate_folders(a, b)
            path = root / "settings" / "settings.json"
            save_settings(config, path)
            self.assertEqual(load_settings(path), config)
            path.write_text("{broken", encoding="utf-8")
            self.assertEqual(load_settings(path), {})

    def test_zip_and_invalid_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            z = root / "Bifrost.zip"
            with zipfile.ZipFile(z, "w") as archive:
                archive.writestr("test", "x")
            self.assertEqual(validate_folders(root, z)["bifrost"], str(z.resolve()))
            with self.assertRaises(ValueError):
                validate_folders(root, root / "missing")
            with self.assertRaises(ValueError):
                validate_folders("", root)


if __name__ == "__main__":
    unittest.main()
