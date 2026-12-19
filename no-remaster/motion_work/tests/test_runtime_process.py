import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime_process import gui_command, worker_command


class RuntimeProcessTests(unittest.TestCase):
    def test_source_worker_preserves_arguments(self):
        with patch.object(sys, "frozen", False, create=True):
            self.assertEqual(worker_command("export_asgard_assets", "script.py", "a b.dat"),
                             [sys.executable, "script.py", "a b.dat"])

    def test_frozen_worker_and_gui_use_sibling_executables(self):
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(Path("bundle") / "AsgardExporter")):
            command = worker_command("export_asgard_assets", "unused.py", "a b.dat")
            self.assertEqual(Path(command[0]).parent, Path("bundle"))
            self.assertTrue(Path(command[0]).name.startswith("AsgardExporterWorker"))
            self.assertEqual(command[1:], ["--worker", "export_asgard_assets", "a b.dat"])
            self.assertEqual(gui_command("icons", "unused.py")[1:], ["--ui", "icons"])

    def test_source_gui(self):
        with patch.object(sys, "frozen", False, create=True):
            self.assertEqual(gui_command("icons", "icons.py"), [sys.executable, "icons.py"])
