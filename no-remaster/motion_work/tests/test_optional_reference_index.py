import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import asset_browser


class OptionalReferenceIndexTests(unittest.TestCase):
    def test_missing_index_is_safe(self):
        with TemporaryDirectory() as folder:
            asset_browser.reference_graphs.cache_clear()
            try:
                with patch.object(asset_browser, "__file__", str(Path(folder) / "asset_browser.py")):
                    self.assertEqual(asset_browser.reference_graphs(), {})
            finally:
                asset_browser.reference_graphs.cache_clear()
