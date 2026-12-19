"""Opt-in Tk smoke test. Set ASGARD_GUI_SMOKE=1 with a display available."""
import os
import sys
import tempfile
import traceback
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@unittest.skipUnless(os.environ.get("ASGARD_GUI_SMOKE") == "1", "GUI display test is opt-in")
class ApplicationUiTests(unittest.TestCase):
    def test_setup_preview_and_tabs(self):
        import application
        from test_export_equipment_pngs import make_dat
        from test_item_icons import archive

        root = application.tk.Tk()
        errors, browsers, observed, panels = [], [], [], []
        original = application.Browser

        class Capture(original):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                browsers.append(self)

        original_panel = application.SkillPanel
        class CapturePanel(original_panel):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                panels.append(self)

        def widgets(widget):
            yield widget
            for child in widget.winfo_children():
                yield from widgets(child)

        def fail(*args):
            errors.append("".join(traceback.format_exception(*args)))
            root.destroy()

        root.report_callback_exception = fail
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            asgard, bifrost = base / "Asgard", base / "Bifrost"
            asgard.mkdir()
            bifrost.mkdir()
            (asgard / "Monster00.dat").write_bytes(archive([("M_00_0_test.ypf", make_dat()[44:])]))
            (bifrost / "MobDB.txt").write_text("//MobKey,Name,GraphicID\nmob_test,スライム,16384\nmob_blue,青スライム,16384\n", encoding="utf-8")

            (bifrost / "SkillDB.txt").write_text("//SkillKey,Name\naTest,正拳\n", encoding="utf-8")
            (bifrost / "SkillVisualDB.txt").write_text("//SkillKey,TargetSound\naTest,1\n", encoding="utf-8")

            def setup():
                picker = next(w for w in widgets(root) if isinstance(w, application.FolderPicker))
                picker.asgard.set(str(asgard))
                picker.bifrost.set(str(bifrost))
                picker.submit()
                root.after(100, select)

            def select():
                if not browsers or not browsers[0].data["MOB"]:
                    root.after(100, select)
                    return
                browser = browsers[0]
                browser.category.set("MOB")
                browser.refresh()
                browser.listbox.selection_set(0)
                browser.select()
                root.after(200, check)

            def check():
                browser = browsers[0]
                if not browser.frames:
                    root.after(100, check)
                    return
                panel = panels[0]
                self.assertEqual(len(panel.skills), 1)
                panel.listbox.selection_set(0)
                panel.select()
                self.assertEqual(panel.phase.get(), "命中サウンド")
                self.assertEqual(browser.listbox.size(), 1)
                self.assertEqual(len(browser.variant_box.cget("values")), 2)
                self.assertEqual(str(browser.all_save.cget("state")), "normal")
                browser.variant_box.current(1)
                browser.change_variant()
                self.assertEqual(browser.current.key, "mob_blue")
                notebook = next(w for w in widgets(root) if w.winfo_class() == "TNotebook")
                observed.append((browser.current.label, len(browser.frames),
                                 [notebook.tab(t, "text") for t in notebook.tabs()]))
                notebook.select(1)
                notebook.select(0)
                panel.close()
                browser.shutdown()
                root.destroy()

            def timeout():
                errors.append("GUI smoke test timed out")
                if browsers:
                    browsers[0].shutdown()
                root.destroy()

            root.after(50, setup)
            root.after(10000, timeout)
            with patch.object(application.tk, "Tk", return_value=root), \
                 patch.object(application, "Browser", Capture), \
                 patch.object(application, "SkillPanel", CapturePanel), \
                 patch.object(application, "load_settings", return_value={}), \
                 patch.object(application, "save_settings", return_value=None):
                application.main()
        self.assertFalse(errors, errors)
        self.assertEqual(len(observed), 1)
        self.assertIn("スライム", observed[0][0])
        self.assertIn(observed[0][1], (0, 2))
        self.assertEqual(observed[0][2], ["個別プレビュー", "スキル・スペル", "一括出力"])


if __name__ == "__main__":
    unittest.main()
