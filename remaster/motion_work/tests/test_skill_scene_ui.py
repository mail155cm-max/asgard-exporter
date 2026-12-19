"""Opt-in Tk scene smoke test."""
import os
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from skill_browser_gui import SkillPanel
from skill_assets import Skill, human_entry
from test_export_equipment_pngs import make_dat


@unittest.skipUnless(os.environ.get("ASGARD_GUI_SMOKE") == "1", "GUI display test is opt-in")
class SceneUiTests(unittest.TestCase):
    def test_scene_preview_window(self):
        class Browser:
            def submit(self, job, ready, unused):
                ready(job())
        with tempfile.TemporaryDirectory() as d:
            body = Path(d)/"mb000.dat"
            frames = [dict(flags=12, base=(0, 8)), dict(flags=12, base=(8, 8))]
            actions = [[(0, 100), (1, 100)] for _ in range(8)]
            body.write_bytes(make_dat([(frames, actions)]))
            root = tk.Tk()
            errors = []
            root.report_callback_exception = lambda *args: errors.append(args)
            panel = SkillPanel(root, Browser())
            panel.current = Skill("aTest", "試験", {})
            panel.human = human_entry(body)
            panel.scene_dialog()
            root.update()
            wins = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
            self.assertEqual(len(wins), 1)
            canvases = [w for w in wins[0].winfo_children() if isinstance(w, tk.Canvas)]
            self.assertTrue(canvases and canvases[0].find_all())
            self.assertFalse(errors)
            panel.close()
            root.destroy()
